from __future__ import annotations

from collections import Counter
from datetime import datetime
import json
import re
from pathlib import Path
from typing import Any, Dict, List

from .brain_api import BrainAPIClient
from .database import FusionDB
from .dataset_factory import generate_from_datafields, generate_from_dataset
from .repositories.candidate_repository import CandidateRepository
from .repositories.job_repository import JobRepository
from .repositories.result_repository import ResultRepository
from .services.backtest_service import BacktestService
from .services.generation_service import GenerationService
from .services.round_service import RoundService
from .template_engine import expand_template
from .validator import validate_batch


class PipelineService:
    PIPELINE_VERSION = 5
    def __init__(self, db: FusionDB, brain_client: BrainAPIClient, dataset_registry: Dict[str, Any]) -> None:
        self.db = db
        self.brain_client = brain_client
        self.dataset_registry = dataset_registry
        self.strategy_catalog = self._load_strategy_catalog()
        self.candidate_repo = CandidateRepository(db)
        self.result_repo = ResultRepository(db)
        self.job_repo = JobRepository(db)
        self.generation_service = GenerationService(
            candidates=self.candidate_repo,
            brain_client=brain_client,
            dataset_registry=dataset_registry,
        )
        self.backtest_service = BacktestService(
            candidates=self.candidate_repo,
            results=self.result_repo,
            jobs=self.job_repo,
            brain_client=brain_client,
        )
        self.round_service = RoundService(
            candidates=self.candidate_repo,
            results=self.result_repo,
            jobs=self.job_repo,
            brain_client=brain_client,
            strategy_catalog=self.strategy_catalog,
        )

    def _sync_service_clients(self) -> None:
        self.generation_service.brain_client = self.brain_client
        self.backtest_service.brain_client = self.brain_client
        self.round_service.brain_client = self.brain_client

    @staticmethod
    def _default_strategy_catalog() -> Dict[str, Any]:
        return {
            "2": {
                "default": "factory_group_full",
                "profiles": {
                    "factory_group_full": {
                        "label": "工厂二阶全量分组",
                        "desc": "group_neutralize/group_rank/group_zscore × 行业/市值/波动率/流动性分组",
                        "group_ops": ["group_neutralize", "group_rank", "group_zscore"],
                        "groups": [
                            "sector",
                            "industry",
                            "subindustry",
                            "bucket(rank(cap), range='0.1, 1, 0.1')",
                            "bucket(rank(assets), range='0.1, 1, 0.1')",
                            "bucket(group_rank(cap, sector), range='0.1, 1, 0.1')",
                            "bucket(group_rank(assets, sector), range='0.1, 1, 0.1')",
                            "bucket(rank(ts_std_dev(returns,20)), range='0.1, 1, 0.1')",
                            "bucket(rank(close*volume), range='0.1, 1, 0.1')",
                        ],
                        "max_groups": 8,
                    },
                    "factory_group_core": {
                        "label": "工厂二阶核心分组",
                        "desc": "group_* × sector/industry/subindustry",
                        "group_ops": ["group_neutralize", "group_rank", "group_zscore"],
                        "groups": ["sector", "industry", "subindustry"],
                        "max_groups": 3,
                    },
                    "factory_group_cap_focus": {
                        "label": "工厂二阶市值/资产焦点",
                        "desc": "group_* × 市值/资产/行业市值分组",
                        "group_ops": ["group_neutralize", "group_rank", "group_zscore"],
                        "groups": [
                            "bucket(rank(cap), range='0.1, 1, 0.1')",
                            "bucket(rank(assets), range='0.1, 1, 0.1')",
                            "bucket(group_rank(cap, sector), range='0.1, 1, 0.1')",
                            "bucket(group_rank(assets, sector), range='0.1, 1, 0.1')",
                        ],
                        "max_groups": 4,
                    },
                    "factory_group_liquidity_focus": {
                        "label": "工厂二阶波动/流动性焦点",
                        "desc": "group_* × 波动率/流动性分组",
                        "group_ops": ["group_neutralize", "group_rank", "group_zscore"],
                        "groups": [
                            "bucket(rank(ts_std_dev(returns,20)), range='0.1, 1, 0.1')",
                            "bucket(rank(close*volume), range='0.1, 1, 0.1')",
                            "sector",
                            "industry",
                        ],
                        "max_groups": 4,
                    },
                },
            },
            "3": {
                "default": "factory_trade_when_core",
                "profiles": {
                    "factory_trade_when_core": {
                        "label": "工厂三阶择时核心",
                        "desc": "trade_when 核心入场/出场组合",
                        "open_events": [
                            "ts_mean(volume,10)>ts_mean(volume,60)",
                            "ts_corr(close, volume, 5) > 0",
                            "ts_corr(close, volume, 5) > 0.3",
                            "ts_corr(close, volume, 20) > 0",
                            "ts_arg_max(close, 5) == 0",
                            "ts_arg_max(close, 20) == 0",
                        ],
                        "exit_events": ["abs(returns) > 0.1", "abs(returns) > 0.05", "-1"],
                        "max_open": 6,
                        "max_exit": 2,
                    },
                    "factory_trade_when_extended": {
                        "label": "工厂三阶择时扩展",
                        "desc": "更多入场事件组合，探索更广",
                        "open_events": [
                            "ts_arg_max(volume, 5) == 0",
                            "ts_corr(close, volume, 20) < 0",
                            "ts_corr(close, volume, 5) < 0",
                            "ts_mean(volume,10)>ts_mean(volume,60)",
                            "group_rank(ts_std_dev(returns,60), sector) > 0.7",
                            "ts_zscore(returns,60) > 2",
                            "ts_arg_max(close, 20) == 0",
                            "ts_corr(close, volume, 20) > 0.3",
                            "ts_corr(close, volume, 20) > 0.5",
                            "ts_std_dev(returns, 5) > ts_std_dev(returns, 20)",
                            "ts_arg_min(volume, 5) > 3",
                        ],
                        "exit_events": ["abs(returns) > 0.1", "abs(returns) > 0.05", "-1"],
                        "max_open": 10,
                        "max_exit": 2,
                    },
                    "factory_trade_when_reversal": {
                        "label": "工厂三阶反转择时",
                        "desc": "偏反转/极值回归方向的 trade_when 组合",
                        "open_events": [
                            "ts_corr(close, volume, 5) < 0",
                            "ts_corr(close, volume, 20) < 0",
                            "ts_arg_max(volume, 5) == 0",
                            "ts_arg_min(volume, 5) > 3",
                            "ts_std_dev(returns, 5) > ts_std_dev(returns, 20)",
                            "ts_zscore(returns,60) > 2",
                        ],
                        "exit_events": ["abs(returns) > 0.1", "-1"],
                        "max_open": 6,
                        "max_exit": 2,
                    },
                },
            },
            "4": {
                "default": "factory_tune_basic",
                "profiles": {
                    "factory_tune_basic": {
                        "label": "工厂四阶基础微调",
                        "desc": "decay 增强 + winsorize + 中性化候选",
                        "decay_add": 2,
                        "truncation_delta": -0.01,
                        "neutralizations": ["SUBINDUSTRY", "SECTOR", "MARKET"],
                        "wrappers": ["winsorize({expr}, std=4)", "{expr}"],
                        "max_neutralizations": 2,
                    },
                    "factory_tune_strict": {
                        "label": "工厂四阶严格微调",
                        "desc": "更强收敛，强调稳健提交",
                        "decay_add": 3,
                        "truncation_delta": -0.02,
                        "neutralizations": ["SUBINDUSTRY", "SECTOR"],
                        "wrappers": ["winsorize(ts_decay_linear({expr}, 5), std=4)", "ts_decay_linear({expr}, 5)"],
                        "max_neutralizations": 2,
                    },
                    "factory_tune_growth": {
                        "label": "工厂四阶成长微调",
                        "desc": "更强调持续性和更长持有周期",
                        "decay_add": 4,
                        "truncation_delta": -0.01,
                        "neutralizations": ["SECTOR", "MARKET"],
                        "wrappers": [
                            "ts_decay_linear({expr}, 10)",
                            "winsorize(ts_decay_linear({expr}, 10), std=4)",
                            "{expr}",
                        ],
                        "max_neutralizations": 2,
                    },
                    "factory_tune_defensive": {
                        "label": "工厂四阶防守微调",
                        "desc": "更稳健、更保守的提交方向",
                        "decay_add": 1,
                        "truncation_delta": -0.02,
                        "neutralizations": ["SUBINDUSTRY", "SECTOR", "MARKET"],
                        "wrappers": [
                            "winsorize({expr}, std=3)",
                            "winsorize(ts_decay_linear({expr}, 5), std=4)",
                        ],
                        "max_neutralizations": 3,
                    },
                },
            },
        }

    def _load_strategy_catalog(self) -> Dict[str, Any]:
        catalog = self._default_strategy_catalog()
        try:
            p = Path(__file__).resolve().parents[1] / "config" / "round_strategy_profiles.json"
            if p.exists():
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    for stage_key, stage_val in data.items():
                        if isinstance(stage_val, dict):
                            catalog[stage_key] = stage_val
        except Exception:
            pass
        return catalog

    def get_stage_strategy_profiles(self, stage_no: int) -> Dict[str, Any]:
        stage = self.strategy_catalog.get(str(stage_no), {})
        profiles = stage.get("profiles", {}) if isinstance(stage, dict) else {}
        default_id = stage.get("default", "") if isinstance(stage, dict) else ""
        return {"default": default_id, "profiles": profiles}

    @staticmethod
    def _new_batch_id(prefix: str) -> str:
        return f"{prefix}_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}"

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
        return validate_batch(candidates, reg)

    def generate_candidates(self, template: Dict[str, Any], max_candidates: int) -> Dict[str, Any]:
        batch_id = self._new_batch_id("tpl")
        expanded = expand_template(template, self.dataset_registry, max_candidates=max_candidates)
        for row in expanded:
            row["batch_id"] = batch_id
        validated = validate_batch(expanded, self.dataset_registry)
        valid_rows = validated["valid"]
        rejected_rows = validated["rejected"]

        valid_insert = self.db.insert_candidates(valid_rows) if valid_rows else {"inserted": 0, "duplicated": 0}
        rejected_insert = self.db.insert_candidates(rejected_rows) if rejected_rows else {"inserted": 0, "duplicated": 0}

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
            "batch_id": batch_id,
        }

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
        batch_id = self._new_batch_id("dataset")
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
        validated = validate_batch(expanded, self.dataset_registry)
        valid_rows = validated["valid"]
        rejected_rows = validated["rejected"]

        valid_insert = self.db.insert_candidates(valid_rows) if valid_rows else {"inserted": 0, "duplicated": 0}
        rejected_insert = self.db.insert_candidates(rejected_rows) if rejected_rows else {"inserted": 0, "duplicated": 0}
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
            "source_mode": "dataset",
            "dataset_id": dataset_id,
            "batch_id": batch_id,
        }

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
        batch_id = self._new_batch_id("dataset_api")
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
        validated = self._validate_with_runtime_fields(expanded, dataset_id, datafields)
        valid_rows = validated["valid"]
        rejected_rows = validated["rejected"]
        valid_insert = self.db.insert_candidates(valid_rows) if valid_rows else {"inserted": 0, "duplicated": 0}
        rejected_insert = self.db.insert_candidates(rejected_rows) if rejected_rows else {"inserted": 0, "duplicated": 0}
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
            "source_mode": "dataset_api",
            "dataset_id": dataset_id,
            "api_fields_loaded": len(datafields),
            "batch_id": batch_id,
        }

    def generate_candidates_from_dataset_api_template(
        self,
        dataset_id: str,
        template: Dict[str, Any],
        max_fields: int,
        max_candidates: int,
        settings: Dict[str, Any],
        max_api_records: int = 500,
    ) -> Dict[str, Any]:
        batch_id = self._new_batch_id("dataset_api_tpl")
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

        validated = self._validate_with_runtime_fields(candidates, dataset_id, runtime_fields)
        valid_rows = validated["valid"]
        rejected_rows = validated["rejected"]
        valid_insert = self.db.insert_candidates(valid_rows) if valid_rows else {"inserted": 0, "duplicated": 0}
        rejected_insert = self.db.insert_candidates(rejected_rows) if rejected_rows else {"inserted": 0, "duplicated": 0}
        reason_counts = Counter(r["reject_reason"] for r in rejected_rows)
        return {
            "expanded": len(candidates),
            "valid": len(valid_rows),
            "rejected": len(rejected_rows),
            "valid_inserted": valid_insert["inserted"],
            "valid_duplicated": valid_insert["duplicated"],
            "rejected_inserted": rejected_insert["inserted"],
            "rejected_duplicated": rejected_insert["duplicated"],
            "reject_reasons": dict(reason_counts),
            "source_mode": "dataset_api_template",
            "dataset_id": dataset_id,
            "api_fields_loaded": len(datafields),
            "template_id": template["template_id"],
            "batch_id": batch_id,
        }

    def monitor_snapshot(self) -> Dict[str, Any]:
        status_counts = self.db.candidate_status_counts()
        rejected_reasons = self.db.rejected_reason_counts()
        repair_rows = self.db.list_repair_queue(limit=300)
        repair_reasons = Counter(r["reason"] for r in repair_rows)
        return {
            "status_counts": status_counts,
            "rejected_reasons": rejected_reasons,
            "repair_reasons": dict(repair_reasons),
        }

    def apply_result_thresholds(
        self,
        sharpe_min: float,
        fitness_min: float,
        turnover_max: float,
        source_status: str = "repair_needed",
        target_status: str = "check_ready",
        limit: int = 500,
    ) -> Dict[str, Any]:
        rows = self.db.latest_results_view(limit=limit)
        promote_ids: List[int] = []
        inspected = 0
        for r in rows:
            if r["candidate_status"] != source_status:
                continue
            inspected += 1
            sharpe = r["sharpe"] or 0
            fitness = r["fitness"] or 0
            turnover = r["turnover"] or 999
            if sharpe >= sharpe_min and fitness >= fitness_min and turnover <= turnover_max:
                promote_ids.append(int(r["candidate_id"]))
        changed = self.db.update_candidates_status_by_ids(promote_ids, target_status) if promote_ids else 0
        return {
            "inspected": inspected,
            "promoted": len(promote_ids),
            "updated_rows": changed,
            "source_status": source_status,
            "target_status": target_status,
        }

    def build_repair_queue(self, limit: int = 200) -> Dict[str, Any]:
        rows = self.db.list_repair_needed_candidates(limit=limit)
        created = 0
        reason_stats = Counter()
        for row in rows:
            cid = int(row["candidate_id"])
            latest = self.db.latest_result_for_candidate(cid)
            if not latest:
                continue
            sharpe = latest["sharpe"] or 0
            fitness = latest["fitness"] or 0
            turnover = latest["turnover"] or 0

            if turnover > 0.75:
                reason = "HIGH_TURNOVER"
                actions = ["increase_decay", "longer_window", "lower_truncation", "add_smoothing"]
            elif turnover < 0.2:
                reason = "LOW_TURNOVER"
                actions = ["decrease_decay", "shorter_window", "loosen_truncation", "increase_reactivity"]
            elif fitness < 0.9:
                reason = "LOW_FITNESS"
                actions = ["add_group_rank", "increase_decay", "standardize_signal", "tune_neutralization"]
            elif fitness < 1.0:
                reason = "NEAR_MISS_FITNESS"
                actions = ["mild_increase_decay", "slight_window_expand", "switch_neutralization_level"]
            elif sharpe < 1.25:
                reason = "LOW_SHARPE"
                actions = ["change_window", "change_field_same_family", "adjust_decay", "change_group"]
            elif sharpe < 1.35:
                reason = "NEAR_MISS_SHARPE"
                actions = ["small_window_tune", "small_decay_tune", "group_refine"]
            else:
                reason = "OTHER"
                actions = ["manual_review"]

            self.db.insert_repair_item(cid, reason, actions, status="pending")
            reason_stats[reason] += 1
            created += 1
        return {"queued_repairs": created, "reason_stats": dict(reason_stats)}

    def run_submission_checks(self, limit: int = 200, dry_run: bool = True) -> Dict[str, Any]:
        rows = self.db.list_check_ready_candidates(limit=limit)
        checked = 0
        passed = 0
        failed = 0
        for row in rows:
            cid = int(row["candidate_id"])
            latest = self.db.latest_result_for_candidate(cid)
            if not latest:
                continue
            alpha_id = latest["brain_alpha_id"] or f"LOCAL_{cid}"
            out = self.brain_client.check_submission(alpha_id, dry_run=dry_run)
            self.db.insert_submission_check(
                candidate_id=cid,
                check_status=out["check_status"],
                self_correlation=out.get("self_correlation"),
                production_correlation=out.get("production_correlation"),
                payload=out.get("payload", {}),
            )
            checked += 1
            if out["check_status"] == "PASS":
                passed += 1
                self.db.update_candidate_status([cid], "gold")
            else:
                failed += 1
                self.db.update_candidate_status([cid], "check_failed")
        return {"checked": checked, "passed": passed, "failed": failed}

    def submission_ranking(self, limit: int = 300) -> List[Dict[str, Any]]:
        rows = self.db.latest_results_view(limit=limit)
        out: List[Dict[str, Any]] = []
        for r in rows:
            if r["candidate_status"] not in ("gold", "check_ready", "check_failed"):
                continue
            cid = int(r["candidate_id"])
            check = self.db.latest_submission_check_by_candidate(cid)
            check_status = check["check_status"] if check else "UNKNOWN"
            self_corr = check["self_correlation"] if check else None
            prod_corr = check["production_correlation"] if check else None

            sharpe = float(r["sharpe"] or 0)
            fitness = float(r["fitness"] or 0)
            turnover = float(r["turnover"] or 1)
            margin = float(r["margin"] or 0)
            corr_penalty = 0.0
            if self_corr is not None:
                corr_penalty += max(0.0, float(self_corr) - 0.6) * 1.5
            if prod_corr is not None:
                corr_penalty += max(0.0, float(prod_corr) - 0.6) * 1.2
            turnover_penalty = max(0.0, turnover - 0.65) * 1.0
            score = (1.8 * sharpe) + (1.2 * fitness) + (25.0 * margin) - corr_penalty - turnover_penalty

            if check_status == "PASS" and score >= 3.5:
                action = "submit"
            elif check_status == "PASS":
                action = "watch"
            elif check_status == "FAIL":
                action = "repair"
            else:
                action = "check"

            out.append(
                {
                    "candidate_id": cid,
                    "template_id": r["template_id"],
                    "pattern_id": r["pattern_id"],
                    "brain_alpha_id": r["brain_alpha_id"],
                    "sharpe": sharpe,
                    "fitness": fitness,
                    "turnover": turnover,
                    "margin": margin,
                    "self_correlation": self_corr,
                    "production_correlation": prod_corr,
                    "check_status": check_status,
                    "score": round(score, 4),
                    "recommended_action": action,
                }
            )
        out.sort(key=lambda x: x["score"], reverse=True)
        return out

    def export_markdown_report(self, report_dir: Path) -> Path:
        report_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out = report_dir / f"fusion_report_{stamp}.md"

        summary = self.db.summary_counts()
        results = self.db.list_backtest_results(limit=500)
        checks = self.db.list_submission_checks(limit=200)
        repair = self.db.list_repair_queue(limit=200)
        snapshot = self.monitor_snapshot()
        ranking = self.submission_ranking(limit=200)[:20]

        if results:
            sharpe_vals = [r["sharpe"] for r in results if r["sharpe"] is not None]
            fitness_vals = [r["fitness"] for r in results if r["fitness"] is not None]
            turnover_vals = [r["turnover"] for r in results if r["turnover"] is not None]
            avg_sharpe = sum(sharpe_vals) / len(sharpe_vals) if sharpe_vals else 0
            avg_fitness = sum(fitness_vals) / len(fitness_vals) if fitness_vals else 0
            avg_turnover = sum(turnover_vals) / len(turnover_vals) if turnover_vals else 0
        else:
            avg_sharpe = avg_fitness = avg_turnover = 0

        pass_count = sum(1 for c in checks if c["check_status"] == "PASS")
        fail_count = sum(1 for c in checks if c["check_status"] == "FAIL")

        reason_counter = Counter()
        for r in repair:
            reason_counter[r["reason"]] += 1

        text = [
            "# Alpha Fusion Report",
            "",
            f"- Generated at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            "",
            "## Summary",
            f"- Templates: {summary.get('templates', 0)}",
            f"- Candidates: {summary.get('alpha_candidates', 0)}",
            f"- Jobs: {summary.get('simulation_jobs', 0)}",
            f"- Backtest Results: {summary.get('backtest_results', 0)}",
            f"- Repair Queue: {summary.get('repair_queue', 0)}",
            f"- Submission Checks: {summary.get('submission_checks', 0)}",
            "",
            "## Candidate Status Counts",
        ]
        if snapshot["status_counts"]:
            for status, cnt in snapshot["status_counts"].items():
                text.append(f"- {status}: {cnt}")
        else:
            text.append("- none")

        text += [
            "",
            "## Metrics",
            f"- Avg Sharpe: {avg_sharpe:.3f}",
            f"- Avg Fitness: {avg_fitness:.3f}",
            f"- Avg Turnover: {avg_turnover:.3f}",
            "",
            "## Submission Checks",
            f"- PASS: {pass_count}",
            f"- FAIL: {fail_count}",
            "",
            "## Repair Reasons",
        ]
        if reason_counter:
            for reason, cnt in reason_counter.items():
                text.append(f"- {reason}: {cnt}")
        else:
            text.append("- none")

        text += ["", "## Submission Ranking Top 20"]
        if ranking:
            for item in ranking:
                text.append(
                    f"- candidate={item['candidate_id']} template={item['template_id']} "
                    f"score={item['score']:.3f} action={item['recommended_action']} "
                    f"sharpe={item['sharpe']:.3f} fitness={item['fitness']:.3f}"
                )
        else:
            text.append("- none")

        # Knowledge-writeback oriented suggestions
        text += ["", "## 建议回写到知识库"]
        action_counter = Counter(i["recommended_action"] for i in ranking)
        if action_counter.get("submit", 0) > 0:
            text.append("- 本轮出现可提交候选，建议更新 `Alpha模式知识` 的强模式证据。")
        if action_counter.get("repair", 0) > 0:
            text.append("- 本轮有检查失败候选，建议更新 `Alpha修复策略` 的失败分类与修复动作。")
        if avg_turnover > 0.65:
            text.append("- 全局换手偏高，建议在 `Alpha写作检查清单` 增强换手与平滑约束。")
        if avg_fitness < 1.0:
            text.append("- 全局 Fitness 偏低，建议在 `Alpha模板扩展路线图` 优先推进稳健模板。")
        if not any([
            action_counter.get("submit", 0) > 0,
            action_counter.get("repair", 0) > 0,
            avg_turnover > 0.65,
            avg_fitness < 1.0,
        ]):
            text.append("- 当前表现平稳，建议按既有强模式继续小步扩展。")

        out.write_text("\n".join(text), encoding="utf-8")
        return out

    # Step 1 refactor compatibility layer. These definitions intentionally sit
    # at the end of the class so legacy method names now flow through services.
    def get_stage_strategy_profiles(self, stage_no: int) -> Dict[str, Any]:
        return self.round_service.get_stage_strategy_profiles(stage_no)

    def generate_candidates(self, template: Dict[str, Any], max_candidates: int) -> Dict[str, Any]:
        self._sync_service_clients()
        return self.generation_service.generate_candidates(template, max_candidates=max_candidates)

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
        self._sync_service_clients()
        return self.generation_service.generate_candidates_from_dataset(
            dataset_id=dataset_id,
            max_fields=max_fields,
            basic_ops=basic_ops,
            ts_ops=ts_ops,
            windows=windows,
            max_candidates=max_candidates,
            settings=settings,
        )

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
        self._sync_service_clients()
        return self.generation_service.generate_candidates_from_dataset_api(
            dataset_id=dataset_id,
            max_fields=max_fields,
            basic_ops=basic_ops,
            ts_ops=ts_ops,
            windows=windows,
            max_candidates=max_candidates,
            settings=settings,
            max_api_records=max_api_records,
        )

    def generate_candidates_from_dataset_api_template(
        self,
        dataset_id: str,
        template: Dict[str, Any],
        max_fields: int,
        max_candidates: int,
        settings: Dict[str, Any],
        max_api_records: int = 500,
    ) -> Dict[str, Any]:
        self._sync_service_clients()
        return self.generation_service.generate_candidates_from_dataset_api_template(
            dataset_id=dataset_id,
            template=template,
            max_fields=max_fields,
            max_candidates=max_candidates,
            settings=settings,
            max_api_records=max_api_records,
        )

    def queue_validated_candidates(self, limit: int, mode: str = "single") -> Dict[str, Any]:
        self._sync_service_clients()
        return self.backtest_service.queue_validated_candidates(limit=limit, mode=mode)

    def queue_validated_candidates_by_batch(self, batch_id: str, limit: int, mode: str = "single") -> Dict[str, Any]:
        self._sync_service_clients()
        return self.backtest_service.queue_validated_candidates_by_batch(batch_id=batch_id, limit=limit, mode=mode)

    def queue_round_candidates(self, round_no: int, limit: int, mode: str = "single") -> Dict[str, Any]:
        self._sync_service_clients()
        return self.backtest_service.queue_round_candidates(round_no=round_no, limit=limit, mode=mode)

    def queue_selected_candidates(self, selected_ids: List[int], mode: str = "single") -> Dict[str, Any]:
        self._sync_service_clients()
        return self.backtest_service.queue_selected_candidates(selected_ids=selected_ids, mode=mode)

    def run_backtest_batch(self, limit: int = 50, dry_run: bool = True) -> Dict[str, Any]:
        self._sync_service_clients()
        return self.backtest_service.run_backtest_batch(limit=limit, dry_run=dry_run)

    def run_round_backtest(self, round_no: int, limit: int = 80, dry_run: bool = True) -> Dict[str, Any]:
        self._sync_service_clients()
        return self.backtest_service.run_round_backtest(round_no=round_no, limit=limit, dry_run=dry_run)

    def stage1_prefilter_candidates(
        self,
        batch_id: str = "",
        scan_limit: int = 1200,
        allowed_operators: List[str] | None = None,
        allowed_windows: List[int] | None = None,
    ) -> Dict[str, Any]:
        self._sync_service_clients()
        return self.round_service.stage1_prefilter_candidates(
            batch_id=batch_id,
            scan_limit=scan_limit,
            allowed_operators=allowed_operators,
            allowed_windows=allowed_windows,
        )

    def stage1_prune_candidates(self, batch_id: str = "", keep_per_field: int = 5, scan_limit: int = 2000) -> Dict[str, Any]:
        self._sync_service_clients()
        return self.round_service.stage1_prune_candidates(
            batch_id=batch_id,
            keep_per_field=keep_per_field,
            scan_limit=scan_limit,
        )

    def stage1_run_backtest(self, batch_id: str = "", limit: int = 300, dry_run: bool = True) -> Dict[str, Any]:
        self._sync_service_clients()
        return self.round_service.stage1_run_backtest(batch_id=batch_id, limit=limit, dry_run=dry_run)

    def filter_prune_from_round_results(
        self,
        round_no: int,
        start_date: str,
        end_date: str,
        sharpe_th: float,
        fitness_th: float,
        include_reverse: bool,
        limit: int,
        field_prefix: str,
        keep_num: int,
    ) -> Dict[str, Any]:
        return self.round_service.filter_prune_from_round_results(
            round_no=round_no,
            start_date=start_date,
            end_date=end_date,
            sharpe_th=sharpe_th,
            fitness_th=fitness_th,
            include_reverse=include_reverse,
            limit=limit,
            field_prefix=field_prefix,
            keep_num=keep_num,
        )

    def filter_round_results(
        self,
        round_no: int,
        sharpe_min: float,
        fitness_min: float,
        turnover_max: float,
        batch_id: str = "",
        independent_mode: bool = False,
        include_reverse: bool = False,
        start_date: str | None = None,
        end_date: str | None = None,
        limit: int = 1000,
    ) -> Dict[str, Any]:
        return self.round_service.filter_round_results(
            round_no=round_no,
            sharpe_min=sharpe_min,
            fitness_min=fitness_min,
            turnover_max=turnover_max,
            batch_id=batch_id,
            independent_mode=independent_mode,
            include_reverse=include_reverse,
            start_date=start_date,
            end_date=end_date,
            limit=limit,
        )

    def preview_round_filter(
        self,
        round_no: int,
        sharpe_min: float,
        fitness_min: float,
        turnover_max: float,
        batch_id: str = "",
        independent_mode: bool = False,
        include_reverse: bool = False,
        start_date: str | None = None,
        end_date: str | None = None,
        top_n: int = 100,
        max_per_pattern: int = 20,
        limit: int = 1000,
    ) -> List[Dict[str, Any]]:
        return self.round_service.preview_round_filter(
            round_no=round_no,
            sharpe_min=sharpe_min,
            fitness_min=fitness_min,
            turnover_max=turnover_max,
            batch_id=batch_id,
            independent_mode=independent_mode,
            include_reverse=include_reverse,
            start_date=start_date,
            end_date=end_date,
            top_n=top_n,
            max_per_pattern=max_per_pattern,
            limit=limit,
        )

    def promote_round_to_next(self, round_no: int, limit: int = 300) -> Dict[str, Any]:
        return self.round_service.promote_round_to_next(round_no=round_no, limit=limit)

    def promote_selected_round_candidates(
        self,
        round_no: int,
        selected_ids: List[int],
        strategy_options: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        return self.round_service.promote_selected_round_candidates(
            round_no=round_no,
            selected_ids=selected_ids,
            strategy_options=strategy_options,
        )
