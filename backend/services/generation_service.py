from __future__ import annotations

from collections import Counter
from datetime import datetime
from typing import Any, Dict, List

from backend.brain_api import BrainAPIClient
from backend.dataset_factory import generate_from_datafields, generate_from_dataset
from backend.repositories.candidate_repository import CandidateRepository
from backend.template_engine import expand_template
from backend.validator import validate_batch


class GenerationService:
    def __init__(
        self,
        candidates: CandidateRepository,
        brain_client: BrainAPIClient,
        dataset_registry: Dict[str, Any],
    ) -> None:
        self.candidates = candidates
        self.brain_client = brain_client
        self.dataset_registry = dataset_registry

    @staticmethod
    def new_batch_id(prefix: str) -> str:
        return f"{prefix}_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}"

    def _insert_validated(self, expanded: List[Dict[str, Any]], registry: Dict[str, Any]) -> Dict[str, Any]:
        validated = validate_batch(expanded, registry)
        valid_rows = validated["valid"]
        rejected_rows = validated["rejected"]
        valid_insert = self.candidates.insert_candidates(valid_rows) if valid_rows else {"inserted": 0, "duplicated": 0}
        rejected_insert = self.candidates.insert_candidates(rejected_rows) if rejected_rows else {"inserted": 0, "duplicated": 0}
        reason_counts = Counter(r["reject_reason"] for r in rejected_rows)
        return {
            "expanded": len(expanded),
            "valid": len(valid_rows),
            "rejected": len(rejected_rows),
            "valid_inserted": valid_insert["inserted"],
            "valid_duplicated": valid_insert["duplicated"],
            "rejected_inserted": rejected_insert["inserted"],
            "rejected_duplicated": rejected_insert["duplicated"],
            "reject_reasons": dict(reason_counts),
        }

    def _validate_with_runtime_fields(
        self,
        candidates: List[Dict[str, Any]],
        dataset_id: str,
        runtime_fields: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        reg = dict(self.dataset_registry)
        datasets = dict(reg.get("datasets", {}))
        ds = dict(datasets.get(dataset_id, {}))
        ds["dataset_id"] = dataset_id
        ds["fields"] = runtime_fields
        datasets[dataset_id] = ds
        reg["datasets"] = datasets
        return reg

    def generate_candidates(self, template: Dict[str, Any], max_candidates: int) -> Dict[str, Any]:
        batch_id = self.new_batch_id("tpl")
        expanded = expand_template(template, self.dataset_registry, max_candidates=max_candidates)
        for row in expanded:
            row["batch_id"] = batch_id
        result = self._insert_validated(expanded, self.dataset_registry)
        result["batch_id"] = batch_id
        return result

    def generate_candidates_from_dataset(
        self,
        dataset_id: str,
        max_fields: int,
        basic_ops: List[str],
        ts_ops: List[str],
        windows: List[int],
        max_candidates: int,
        settings: Dict[str, Any],
    ) -> Dict[str, Any]:
        batch_id = self.new_batch_id("dataset")
        expanded = generate_from_dataset(
            dataset_registry=self.dataset_registry,
            dataset_id=dataset_id,
            max_fields=max_fields,
            basic_ops=basic_ops,
            ts_ops=ts_ops,
            windows=windows,
            max_candidates=max_candidates,
            settings=settings,
        )
        for row in expanded:
            row["batch_id"] = batch_id
        result = self._insert_validated(expanded, self.dataset_registry)
        result.update({"source_mode": "dataset", "dataset_id": dataset_id, "batch_id": batch_id})
        return result

    def generate_candidates_from_dataset_api(
        self,
        dataset_id: str,
        max_fields: int,
        basic_ops: List[str],
        ts_ops: List[str],
        windows: List[int],
        max_candidates: int,
        settings: Dict[str, Any],
        max_api_records: int = 500,
    ) -> Dict[str, Any]:
        batch_id = self.new_batch_id("dataset_api")
        if not self.brain_client.is_ready():
            raise RuntimeError("API mode requires logged-in BRAIN session")
        datafields = self.brain_client.fetch_datafields(
            dataset_id=dataset_id,
            region=settings.get("region", "USA"),
            universe=settings.get("universe", "TOP3000"),
            delay=settings.get("delay", 1),
            max_records=max_api_records,
        )
        expanded = generate_from_datafields(
            datafields=datafields,
            dataset_id=dataset_id,
            max_fields=max_fields,
            basic_ops=basic_ops,
            ts_ops=ts_ops,
            windows=windows,
            max_candidates=max_candidates,
            settings=settings,
        )
        for row in expanded:
            row["batch_id"] = batch_id
        runtime_registry = self._validate_with_runtime_fields(expanded, dataset_id, datafields)
        result = self._insert_validated(expanded, runtime_registry)
        result.update(
            {
                "source_mode": "dataset_api",
                "dataset_id": dataset_id,
                "api_fields_loaded": len(datafields),
                "batch_id": batch_id,
            }
        )
        return result

    def generate_candidates_from_dataset_api_template(
        self,
        dataset_id: str,
        template: Dict[str, Any],
        max_fields: int,
        max_candidates: int,
        settings: Dict[str, Any],
        max_api_records: int = 500,
    ) -> Dict[str, Any]:
        batch_id = self.new_batch_id("dataset_api_tpl")
        if not self.brain_client.is_ready():
            raise RuntimeError("API mode requires logged-in BRAIN session")
        datafields = self.brain_client.fetch_datafields(
            dataset_id=dataset_id,
            region=settings.get("region", "USA"),
            universe=settings.get("universe", "TOP3000"),
            delay=settings.get("delay", 1),
            max_records=max_api_records,
        )
        runtime_fields: List[Dict[str, Any]] = []
        for item in datafields:
            if not isinstance(item, dict):
                continue
            field_id = item.get("id")
            if isinstance(field_id, str) and field_id.strip():
                runtime_fields.append({"id": field_id.strip(), "type": item.get("type", "MATRIX")})
        runtime_fields = runtime_fields[:max_fields]
        if not runtime_fields:
            return {
                "expanded": 0,
                "valid": 0,
                "rejected": 0,
                "valid_inserted": 0,
                "valid_duplicated": 0,
                "rejected_inserted": 0,
                "rejected_duplicated": 0,
                "reject_reasons": {},
                "source_mode": "dataset_api_template",
                "dataset_id": dataset_id,
                "api_fields_loaded": len(datafields),
                "batch_id": batch_id,
            }

        slot_name = next(iter(template["field_slots"].keys()))
        operators = template["param_slots"]["operator"]["values"]
        windows = template["param_slots"]["window"]["values"]
        wrappers = template["structural_slots"]["wrapper"]["values"]
        groups = template["structural_slots"]["group"]["values"]
        candidates: List[Dict[str, Any]] = []
        for f in runtime_fields:
            raw_field = f["id"]
            base_expr = raw_field if f.get("type") != "VECTOR" else f"vec_avg({raw_field})"
            for op in operators:
                for w in windows:
                    signal = f"{op}({base_expr}, {w})"
                    for wrapper in wrappers:
                        for group in groups:
                            expr = signal if wrapper == "none" else f"{wrapper}({signal}, {group})"
                            candidates.append(
                                {
                                    "expression": expr,
                                    "field_slots": {slot_name: raw_field},
                                    "settings": settings,
                                    "template_id": template["template_id"],
                                    "template_version": template["template_version"],
                                    "pattern_id": template["pattern_id"],
                                    "stage": template.get("stage", "first_order"),
                                    "source_mode": "dataset_api_template",
                                    "source_ref": f"dataset:{dataset_id}|template:{template['template_id']}",
                                    "batch_id": batch_id,
                                }
                            )
                            if len(candidates) >= max_candidates:
                                break
                        if len(candidates) >= max_candidates:
                            break
                    if len(candidates) >= max_candidates:
                        break
                if len(candidates) >= max_candidates:
                    break
            if len(candidates) >= max_candidates:
                break

        runtime_registry = self._validate_with_runtime_fields(candidates, dataset_id, runtime_fields)
        result = self._insert_validated(candidates, runtime_registry)
        result.update(
            {
                "source_mode": "dataset_api_template",
                "dataset_id": dataset_id,
                "api_fields_loaded": len(datafields),
                "template_id": template["template_id"],
                "batch_id": batch_id,
            }
        )
        return result

