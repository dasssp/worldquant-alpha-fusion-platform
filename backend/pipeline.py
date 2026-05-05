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

    def queue_validated_candidates(self, limit: int, mode: str = "single") -> Dict[str, Any]:
        rows = self.db.fetch_candidates_by_status("generated", limit=limit)
        ids = [int(r["candidate_id"]) for r in rows]
        if not ids:
            return {"queued": 0, "job_id": None}
        self.db.update_candidate_status(ids, "queued")
        job_id = self.db.queue_simulation_job(mode=mode, candidate_ids=ids)
        return {"queued": len(ids), "job_id": job_id}

    @staticmethod
    def _parse_expression_meta(expr: str) -> Dict[str, Any]:
        expr = expr or ""
        wrappers = {"winsorize", "ts_backfill", "vec_avg", "vec_sum"}
        all_ops = re.findall(r"([a-zA-Z_][a-zA-Z0-9_]*)\s*\(", expr)
        top_op = all_ops[0] if all_ops else ""
        core_op = top_op
        if top_op in wrappers:
            for op in all_ops[1:]:
                if op not in wrappers:
                    core_op = op
                    break
        window = None
        core_pos = expr.find(f"{core_op}(") if core_op else -1
        if core_pos >= 0:
            # Find the matching closing parenthesis for core_op(...)
            # by counting paren depth from the opening paren of core_op.
            open_idx = core_pos + len(core_op)  # position of '(' after core_op
            depth = 0
            close_idx = -1
            for i in range(open_idx, len(expr)):
                if expr[i] == "(":
                    depth += 1
                elif expr[i] == ")":
                    depth -= 1
                    if depth == 0:
                        close_idx = i
                        break
            if close_idx >= 0:
                # Extract the last argument: text between the last comma and close_idx
                inner = expr[open_idx + 1 : close_idx]
                last_comma = inner.rfind(",")
                if last_comma >= 0:
                    last_arg = inner[last_comma + 1:].strip()
                    if last_arg.isdigit():
                        window = int(last_arg)
        return {"operator": core_op, "top_operator": top_op, "window": window}

    def stage1_prefilter_candidates(
        self,
        batch_id: str = "",
        scan_limit: int = 1200,
        allowed_operators: List[str] | None = None,
        allowed_windows: List[int] | None = None,
    ) -> Dict[str, Any]:
        with self.db.connect() as conn:
            if batch_id:
                rows = conn.execute(
                    """
                    SELECT *
                    FROM alpha_candidates
                    WHERE status='generated' AND round_no=1 AND batch_id=?
                    ORDER BY candidate_id DESC
                    LIMIT ?
                    """,
                    (batch_id, scan_limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT *
                    FROM alpha_candidates
                    WHERE status='generated' AND round_no=1
                    ORDER BY candidate_id DESC
                    LIMIT ?
                    """,
                    (scan_limit,),
                ).fetchall()
        keep_ids: List[int] = []
        drop_ids: List[int] = []
        allowed_ops = set((allowed_operators or []))
        allowed_wins = set((allowed_windows or []))
        drop_reasons: Dict[str, int] = {}
        sample_drop_exprs: List[Dict[str, Any]] = []
        for r in rows:
            cid = int(r["candidate_id"])
            expr = r["expression"] or ""
            meta = self._parse_expression_meta(expr)
            op_ok = (not allowed_ops) or (meta["operator"] in allowed_ops)
            win_val = meta["window"]
            win_ok = (not allowed_wins) or (win_val is None) or (win_val in allowed_wins)
            if not op_ok:
                reason = f"op_not_allowed: {meta['operator']}"
                drop_reasons[reason] = drop_reasons.get(reason, 0) + 1
                if len(sample_drop_exprs) < 5:
                    sample_drop_exprs.append({"candidate_id": cid, "expression": expr[:120], "parsed_op": meta["operator"], "parsed_window": meta["window"]})
            elif not win_ok:
                reason = f"window_not_allowed: {meta['operator']} win={win_val}"
                drop_reasons[reason] = drop_reasons.get(reason, 0) + 1
                if len(sample_drop_exprs) < 5:
                    sample_drop_exprs.append({"candidate_id": cid, "expression": expr[:120], "parsed_op": meta["operator"], "parsed_window": meta["window"]})
            if op_ok and win_ok:
                keep_ids.append(cid)
            else:
                drop_ids.append(cid)
        if keep_ids:
            self.db.update_candidates_status_by_ids(keep_ids, "stage1_prefiltered")
        if drop_ids:
            self.db.update_candidates_status_by_ids(drop_ids, "stage1_filtered_out")
        top_reasons = dict(sorted(drop_reasons.items(), key=lambda x: -x[1])[:10])
        return {
            "batch_id": batch_id,
            "scanned": len(rows),
            "prefilter_kept": len(keep_ids),
            "prefilter_dropped": len(drop_ids),
            "allowed_ops": sorted(allowed_ops),
            "allowed_wins": sorted(allowed_wins),
            "drop_reasons": top_reasons,
            "sample_drop_exprs": sample_drop_exprs[:5],
        }

    def stage1_prune_candidates(self, batch_id: str = "", keep_per_field: int = 5, scan_limit: int = 2000) -> Dict[str, Any]:
        round_stats: Dict[int, int] = {}
        with self.db.connect() as conn:
            if batch_id:
                rs = conn.execute(
                    """
                    SELECT round_no, COUNT(*) AS cnt
                    FROM alpha_candidates
                    WHERE batch_id = ? AND status IN ('generated', 'stage1_prefiltered')
                    GROUP BY round_no
                    ORDER BY round_no
                    """,
                    (batch_id,),
                ).fetchall()
            else:
                rs = conn.execute(
                    """
                    SELECT round_no, COUNT(*) AS cnt
                    FROM alpha_candidates
                    WHERE status IN ('generated', 'stage1_prefiltered')
                    GROUP BY round_no
                    ORDER BY round_no
                    """
                ).fetchall()
        for r in rs:
            round_stats[int(r["round_no"])] = int(r["cnt"])

        scanned_source = "stage1_prefiltered"
        with self.db.connect() as conn:
            if batch_id:
                rows = conn.execute(
                    """
                    SELECT *
                    FROM alpha_candidates
                    WHERE status='stage1_prefiltered' AND round_no=1 AND batch_id=?
                    ORDER BY candidate_id DESC
                    LIMIT ?
                    """,
                    (batch_id, scan_limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT *
                    FROM alpha_candidates
                    WHERE status='stage1_prefiltered' AND round_no=1
                    ORDER BY candidate_id DESC
                    LIMIT ?
                    """,
                    (scan_limit,),
                ).fetchall()
            # Fallback 1: if no stage1_prefiltered, try generated (prefilter was skipped)
            if not rows:
                scanned_source = "generated_round1"
                if batch_id:
                    rows = conn.execute(
                        """
                        SELECT *
                        FROM alpha_candidates
                        WHERE status='generated' AND round_no=1 AND batch_id=?
                        ORDER BY candidate_id DESC
                        LIMIT ?
                        """,
                        (batch_id, scan_limit),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        """
                        SELECT *
                        FROM alpha_candidates
                        WHERE status='generated' AND round_no=1
                        ORDER BY candidate_id DESC
                        LIMIT ?
                        """,
                        (scan_limit,),
                    ).fetchall()
            # Fallback 2: scan generated any round (historical batches)
            if batch_id and not rows:
                rows = conn.execute(
                    """
                    SELECT *
                    FROM alpha_candidates
                    WHERE status='generated' AND batch_id=?
                    ORDER BY candidate_id DESC
                    LIMIT ?
                    """,
                    (batch_id, scan_limit),
                ).fetchall()
                scanned_source = "generated_any_round"
        keep_ids: List[int] = []
        drop_ids: List[int] = []
        cnt: Dict[str, int] = {}
        for r in rows:
            cid = int(r["candidate_id"])
            field_slots = json.loads(r["field_slots_json"])
            field = ""
            if isinstance(field_slots, dict) and field_slots:
                field = str(next(iter(field_slots.values())))
            if not field:
                field = "UNKNOWN"
            used = cnt.get(field, 0)
            if used < keep_per_field:
                keep_ids.append(cid)
                cnt[field] = used + 1
            else:
                drop_ids.append(cid)
        if keep_ids:
            self.db.update_candidates_status_by_ids(keep_ids, "stage1_ready")
        if drop_ids:
            self.db.update_candidates_status_by_ids(drop_ids, "stage1_pruned_out")
        return {
            "batch_id": batch_id,
            "scanned": len(rows),
            "scanned_source": scanned_source,
            "pruned_kept": len(keep_ids),
            "pruned_out": len(drop_ids),
            "groups": len(cnt),
            "keep_per_field": keep_per_field,
            "generated_round_stats": round_stats,
        }

    def stage1_run_backtest(self, batch_id: str = "", limit: int = 300, dry_run: bool = True) -> Dict[str, Any]:
        with self.db.connect() as conn:
            if batch_id:
                rows = conn.execute(
                    """
                    SELECT *
                    FROM alpha_candidates
                    WHERE status='stage1_ready' AND round_no=1 AND batch_id=?
                    ORDER BY candidate_id DESC
                    LIMIT ?
                    """,
                    (batch_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT *
                    FROM alpha_candidates
                    WHERE status='stage1_ready' AND round_no=1
                    ORDER BY candidate_id DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        if not rows:
            return {"processed": 0, "batch_id": batch_id}
        processed = 0
        failed = 0
        ids = [int(r["candidate_id"]) for r in rows]
        self.db.update_candidates_status_by_ids(ids, "queued")
        for row in rows:
            cid = int(row["candidate_id"])
            expression = row["expression"]
            settings = json.loads(row["settings_json"])
            try:
                result = self.brain_client.submit_simulation(expression, settings, dry_run=dry_run)
                self.db.upsert_backtest_result(cid, result, status="completed")
                self.db.update_candidate_status([cid], "round_done")
                processed += 1
            except Exception as e:
                self.db.update_candidate_status([cid], "failed", reason=f"stage1_backtest_error:{str(e)[:120]}")
                failed += 1
        return {"processed": processed, "failed": failed, "batch_id": batch_id}

    @staticmethod
    def _extract_field_key(expr: str, field_prefix: str) -> str:
        if not expr:
            return "UNKNOWN"
        i = expr.find(field_prefix)
        if i < 0:
            return "OTHER"
        sub = expr[i:]
        key = sub.split(",")[0]
        key = key.split(")")[0]
        return key.strip()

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
        rows = self.db.latest_results_by_round(round_no=round_no, limit=max(limit * 5, 500))
        tracker: List[Dict[str, Any]] = []
        for r in rows:
            ts = str(r["result_created_at"] or "")
            day = ts[:10] if len(ts) >= 10 else ""
            if day and (day < start_date or day > end_date):
                continue
            sharpe = float(r["sharpe"] or 0)
            fitness = float(r["fitness"] or 0)
            turnover = float(r["turnover"] or 0)
            ok_long = sharpe >= sharpe_th and fitness >= fitness_th
            ok_rev = include_reverse and sharpe <= -sharpe_th and fitness <= -fitness_th
            if not (ok_long or ok_rev):
                continue
            expr = str(r["expression"] or "")
            if ok_rev:
                expr = f"-({expr})"
            tracker.append(
                {
                    "candidate_id": int(r["candidate_id"]),
                    "expression": expr,
                    "sharpe": sharpe,
                    "fitness": fitness,
                    "turnover": turnover,
                    "margin": float(r["margin"] or 0),
                    "result_date": day,
                    "decay": int(json.loads(self.db.latest_result_for_candidate(int(r["candidate_id"]))["payload_json"]).get("settings", {}).get("decay", 6)) if self.db.latest_result_for_candidate(int(r["candidate_id"])) else 6,
                }
            )
            if len(tracker) >= limit:
                break

        # prune like factory: keep top-N per field key (already ordered by latest_results_by_round result_id desc;
        # here we sort by sharpe desc before pruning)
        tracker.sort(key=lambda x: x["sharpe"], reverse=True)
        kept: List[Dict[str, Any]] = []
        cnt: Dict[str, int] = {}
        for rec in tracker:
            key = self._extract_field_key(rec["expression"], field_prefix)
            used = cnt.get(key, 0)
            if used < keep_num:
                cnt[key] = used + 1
                kept.append(rec)
        return {
            "round_no": round_no,
            "tracker_total": len(tracker),
            "pruned_total": len(kept),
            "groups": len(cnt),
            "tracker": tracker,
            "pruned": kept,
        }

    def queue_validated_candidates_by_batch(self, batch_id: str, limit: int, mode: str = "single") -> Dict[str, Any]:
        rows = self.db.fetch_candidates_by_status_batch("generated", batch_id=batch_id, limit=limit)
        ids = [int(r["candidate_id"]) for r in rows]
        if not ids:
            return {"queued": 0, "job_id": None, "batch_id": batch_id}
        self.db.update_candidate_status(ids, "queued")
        job_id = self.db.queue_simulation_job(mode=mode, candidate_ids=ids)
        return {"queued": len(ids), "job_id": job_id, "batch_id": batch_id}

    def queue_round_candidates(self, round_no: int, limit: int, mode: str = "single") -> Dict[str, Any]:
        rows = self.db.fetch_candidates_by_round_status(round_no=round_no, status="generated", limit=limit)
        ids = [int(r["candidate_id"]) for r in rows]
        if not ids:
            result = {"queued": 0, "job_id": None, "round_no": round_no}
            self.db.insert_round_run_log(round_no, "queue", {"limit": limit, "mode": mode}, result)
            return result
        self.db.update_candidate_status(ids, "queued")
        job_id = self.db.queue_simulation_job(mode=mode, candidate_ids=ids)
        result = {"queued": len(ids), "job_id": job_id, "round_no": round_no}
        self.db.insert_round_run_log(round_no, "queue", {"limit": limit, "mode": mode}, result)
        return result

    def queue_selected_candidates(self, selected_ids: List[int], mode: str = "single") -> Dict[str, Any]:
        ids = [int(x) for x in selected_ids if int(x) > 0]
        if not ids:
            return {"queued": 0, "job_id": None}
        placeholders = ",".join(["?"] * len(ids))
        with self.db.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT candidate_id
                FROM alpha_candidates
                WHERE candidate_id IN ({placeholders})
                """,
                ids,
            ).fetchall()
        picked = [int(r["candidate_id"]) for r in rows]
        if not picked:
            return {"queued": 0, "job_id": None}
        self.db.update_candidate_status(picked, "queued")
        job_id = self.db.queue_simulation_job(mode=mode, candidate_ids=picked)
        return {"queued": len(picked), "job_id": job_id}

    def run_backtest_batch(self, limit: int = 50, dry_run: bool = True) -> Dict[str, Any]:
        rows = self.db.fetch_candidates_by_status("queued", limit=limit)
        if not rows:
            return {"processed": 0}

        processed = 0
        passed_ids: List[int] = []
        repair_ids: List[int] = []
        errors: List[Dict[str, Any]] = []
        for row in rows:
            cid = int(row["candidate_id"])
            expression = row["expression"]
            settings = __import__("json").loads(row["settings_json"])
            try:
                result = self.brain_client.submit_simulation(expression, settings, dry_run=dry_run)
                self.db.upsert_backtest_result(cid, result, status="completed")
                processed += 1

                # Minimal scoring gate for MVP
                sharpe = float(result.get("sharpe", 0))
                fitness = float(result.get("fitness", 0))
                turnover = float(result.get("turnover", 0))
                if sharpe >= 1.25 and fitness >= 1.0 and turnover <= 0.7:
                    passed_ids.append(cid)
                else:
                    repair_ids.append(cid)
            except Exception as e:
                errors.append({"candidate_id": cid, "error": str(e)})
                self.db.update_candidate_status([cid], "failed", reason=f"backtest_error:{str(e)[:120]}")

        if passed_ids:
            self.db.update_candidate_status(passed_ids, "check_ready")
        if repair_ids:
            self.db.update_candidate_status(repair_ids, "repair_needed")
        return {
            "processed": processed,
            "check_ready": len(passed_ids),
            "repair_needed": len(repair_ids),
            "errors": errors,
        }

    def run_round_backtest(self, round_no: int, limit: int = 80, dry_run: bool = True) -> Dict[str, Any]:
        rows = self.db.fetch_candidates_by_round_status(round_no=round_no, status="queued", limit=limit)
        if not rows:
            result = {"processed": 0, "round_no": round_no}
            self.db.insert_round_run_log(round_no, "run_backtest", {"limit": limit, "dry_run": dry_run}, result)
            return result
        processed = 0
        failed = 0
        for row in rows:
            cid = int(row["candidate_id"])
            expression = row["expression"]
            settings = json.loads(row["settings_json"])
            try:
                result = self.brain_client.submit_simulation(expression, settings, dry_run=dry_run)
                self.db.upsert_backtest_result(cid, result, status="completed")
                self.db.update_candidate_status([cid], "round_done")
                processed += 1
            except Exception as e:
                self.db.update_candidate_status([cid], "failed", reason=f"round_backtest_error:{str(e)[:120]}")
                failed += 1
        result = {"processed": processed, "failed": failed, "round_no": round_no}
        self.db.insert_round_run_log(round_no, "run_backtest", {"limit": limit, "dry_run": dry_run}, result)
        return result

    def filter_round_results(
        self,
        round_no: int,
        sharpe_min: float,
        fitness_min: float,
        turnover_max: float,
        batch_id: str = "",
        independent_mode: bool = False,
        start_date: str | None = None,
        end_date: str | None = None,
        limit: int = 1000,
    ) -> Dict[str, Any]:
        rows = self.db.latest_results_view(limit=limit) if independent_mode else self.db.latest_results_by_round(round_no=round_no, limit=limit, batch_id=batch_id)
        if start_date or end_date:
            filt = []
            for r in rows:
                ts = str(r["result_created_at"] or "")
                day = ts[:10] if len(ts) >= 10 else ""
                if start_date and day and day < start_date:
                    continue
                if end_date and day and day > end_date:
                    continue
                filt.append(r)
            rows = filt
        pass_ids: List[int] = []
        drop_ids: List[int] = []
        for r in rows:
            cid = int(r["candidate_id"])
            sharpe = float(r["sharpe"] or 0)
            fitness = float(r["fitness"] or 0)
            turnover = float(r["turnover"] or 999)
            if sharpe >= sharpe_min and fitness >= fitness_min and turnover <= turnover_max:
                pass_ids.append(cid)
            else:
                drop_ids.append(cid)
        result = {
            "round_no": round_no,
            "inspected": len(rows),
            "passed": len(pass_ids),
            "dropped": len(drop_ids),
            "status_written": False,
            "thresholds": {
                "sharpe_min": sharpe_min,
                "fitness_min": fitness_min,
                "turnover_max": turnover_max,
                "batch_id": batch_id,
                "independent_mode": independent_mode,
                "start_date": start_date,
                "end_date": end_date,
            },
        }
        self.db.insert_round_run_log(round_no, "filter", result["thresholds"], result)
        return result

    def preview_round_filter(
        self,
        round_no: int,
        sharpe_min: float,
        fitness_min: float,
        turnover_max: float,
        batch_id: str = "",
        independent_mode: bool = False,
        start_date: str | None = None,
        end_date: str | None = None,
        top_n: int = 100,
        max_per_pattern: int = 20,
        limit: int = 1000,
    ) -> List[Dict[str, Any]]:
        rows = self.db.latest_results_view(limit=limit) if independent_mode else self.db.latest_results_by_round(round_no=round_no, limit=limit, batch_id=batch_id)
        out: List[Dict[str, Any]] = []
        for r in rows:
            if not independent_mode and r["candidate_status"] not in ("round_done", "round_filtered", "round_dropped"):
                continue
            sharpe = float(r["sharpe"] or 0)
            fitness = float(r["fitness"] or 0)
            turnover = float(r["turnover"] or 999)
            ts = str(r["result_created_at"] or "")
            day = ts[:10] if len(ts) >= 10 else ""
            if start_date and day and day < start_date:
                continue
            if end_date and day and day > end_date:
                continue
            score = sharpe * 0.5 + fitness * 0.35 + max(0.0, 1.0 - turnover) * 0.15
            out.append(
                {
                    "candidate_id": int(r["candidate_id"]),
                    "template_id": r["template_id"],
                    "pattern_id": r["pattern_id"],
                    "round_no": int(r["round_no"] or round_no),
                    "expression": r["expression"],
                    "brain_alpha_id": r["brain_alpha_id"],
                    "sharpe": sharpe,
                    "fitness": fitness,
                    "turnover": turnover,
                    "margin": r["margin"],
                    "returns": r["returns"],
                    "drawdown": r["drawdown"],
                    "self_correlation": r["self_correlation"],
                    "production_correlation": r["production_correlation"],
                    "candidate_status": r["candidate_status"],
                    "pass_by_rule": bool(
                        sharpe >= sharpe_min and fitness >= fitness_min and turnover <= turnover_max
                    ),
                    "result_date": day,
                    "score": round(score, 6),
                }
            )
        out.sort(key=lambda x: (x["pass_by_rule"], x["score"], x["sharpe"], x["fitness"]), reverse=True)
        rank = 0
        pattern_kept: Dict[str, int] = {}
        for item in out:
            suggested = False
            if item["pass_by_rule"]:
                rank += 1
                pid = item.get("pattern_id") or "UNKNOWN"
                used = pattern_kept.get(pid, 0)
                if rank <= top_n and used < max_per_pattern:
                    suggested = True
                    pattern_kept[pid] = used + 1
            item["suggested_keep"] = suggested
        return out

    @staticmethod
    def _promote_expression(expr: str, next_round: int) -> str:
        # backward-compatible fallback
        if next_round == 2:
            return f"group_rank({expr}, densify(industry))"
        if next_round == 3:
            return f"trade_when(ts_mean(volume,10)>ts_mean(volume,60), {expr}, -1)"
        if next_round == 4:
            return f"winsorize({expr}, std=4)"
        return expr

    def _round_adjust_variants(self, expr: str, from_round: int, strategy_options: Dict[str, Any] | None = None) -> List[Dict[str, str]]:
        """
        Factory-style stage transforms:
        2: second-order group ops
        3: third-order trade_when timing wrappers
        4: pre-submit stabilization wrappers
        """
        strategy_options = strategy_options or {}
        profile_id = str(strategy_options.get("profile_id", "") or "")
        stage_no = from_round
        stage = self.strategy_catalog.get(str(stage_no), {})
        profiles = stage.get("profiles", {}) if isinstance(stage, dict) else {}
        if not profile_id:
            profile_id = str(stage.get("default", "") or "")
        profile = profiles.get(profile_id, {}) if isinstance(profiles, dict) else {}
        if not isinstance(profile, dict):
            profile = {}
        profile_label = str(profile.get("label", profile_id) or profile_id)

        if from_round == 2:
            group_ops = profile.get("group_ops") or ["group_neutralize", "group_rank", "group_zscore"]
            groups = profile.get("groups") or ["sector", "industry", "subindustry"]
            max_groups = int(profile.get("max_groups", len(groups)) or len(groups))
            out: List[Dict[str, str]] = []
            for g in groups[:max_groups]:
                for op in group_ops:
                    out.append({"expr": f"{op}({expr}, densify({g}))", "tag": f"R2:{op}:{g}"})
            return out or [{"expr": expr, "tag": "R2:noop"}]

        if from_round == 3:
            open_events = profile.get("open_events") or ["ts_mean(volume,10)>ts_mean(volume,60)"]
            exit_events = profile.get("exit_events") or ["-1"]
            max_open = int(profile.get("max_open", len(open_events)) or len(open_events))
            max_exit = int(profile.get("max_exit", len(exit_events)) or len(exit_events))
            out: List[Dict[str, str]] = []
            for oe in open_events[:max_open]:
                for xe in exit_events[:max_exit]:
                    out.append({"expr": f"trade_when({oe}, {expr}, {xe})", "tag": f"R3:tw:{oe[:24]}|{xe[:20]}"})
            return out or [{"expr": expr, "tag": "R3:noop"}]

        if from_round == 4:
            wrappers = profile.get("wrappers") or ["{expr}"]
            neutralizations = profile.get("neutralizations") or []
            max_neuts = int(profile.get("max_neutralizations", len(neutralizations)) or len(neutralizations))
            if neutralizations:
                neutralizations = neutralizations[:max_neuts]
            else:
                neutralizations = [None]
            out: List[Dict[str, str]] = []
            for neut in neutralizations:
                for w in wrappers:
                    expr_wrapped = str(w).replace("{expr}", expr)
                    tag = f"R3:tune:{neut or 'none'}:{w}"
                    item: Dict[str, str] = {"expr": expr_wrapped, "tag": tag}
                    if neut:
                        item["settings_patch"] = {"neutralization": str(neut)}
                    out.append(item)
            return out or [{"expr": expr, "tag": "R4:noop"}]
        return [{"expr": expr, "tag": "R?:default"}]

    def promote_round_to_next(self, round_no: int, limit: int = 300) -> Dict[str, Any]:
        if round_no >= 4:
            return {"promoted": 0, "message": "round 4 is final round"}
        rows = self.db.fetch_candidates_by_round_status(round_no=round_no, status="round_filtered", limit=limit)
        if not rows:
            result = {"promoted": 0, "from_round": round_no, "to_round": round_no + 1}
            self.db.insert_round_run_log(round_no, "promote", {"limit": limit}, result)
            return result
        next_round = round_no + 1
        next_rows: List[Dict[str, Any]] = []
        for r in rows:
            cid = int(r["candidate_id"])
            expr = self._promote_expression(r["expression"], next_round)
            settings = json.loads(r["settings_json"])
            settings["decay"] = int(settings.get("decay", 6)) + 2
            next_rows.append(
                {
                    "expression": expr,
                    "template_id": r["template_id"],
                    "template_version": r["template_version"],
                    "pattern_id": r["pattern_id"],
                    "source_mode": r["source_mode"],
                    "source_ref": r["source_ref"],
                    "round_no": next_round,
                    "promoted_from_round": round_no,
                    "field_slots": json.loads(r["field_slots_json"]),
                    "settings": settings,
                    "status": "generated",
                    "parent_candidate_id": cid,
                    "stage": f"round_{next_round}",
                }
            )
        insert = self.db.insert_candidates(next_rows)
        self.db.update_candidates_status_by_ids([int(r["candidate_id"]) for r in rows], "round_promoted")
        result = {
            "from_round": round_no,
            "to_round": next_round,
            "generated": len(next_rows),
            "inserted": insert["inserted"],
            "duplicated": insert["duplicated"],
        }
        self.db.insert_round_run_log(round_no, "promote", {"limit": limit}, result)
        return result

    def promote_selected_round_candidates(self, round_no: int, selected_ids: List[int], strategy_options: Dict[str, Any] | None = None) -> Dict[str, Any]:
        if round_no >= 4:
            return {"promoted": 0, "message": "round 4 is final round"}
        picked = [int(x) for x in selected_ids if int(x) > 0]
        if not picked:
            return {"promoted": 0, "from_round": round_no, "to_round": round_no + 1}
        placeholders = ",".join(["?"] * len(picked))
        with self.db.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT *
                FROM alpha_candidates
                WHERE round_no = ? AND candidate_id IN ({placeholders})
                ORDER BY candidate_id
                """,
                [round_no] + picked,
            ).fetchall()
        if not rows:
            return {"promoted": 0, "from_round": round_no, "to_round": round_no + 1}
        next_round = round_no + 1
        next_rows: List[Dict[str, Any]] = []
        for r in rows:
            cid = int(r["candidate_id"])
            settings = json.loads(r["settings_json"])
            # Stage-specific settings adjustment (aligned with factory spirit)
            profile_id = str((strategy_options or {}).get("profile_id", "") or "")
            stage_no = round_no
            stage = self.strategy_catalog.get(str(stage_no), {})
            profiles = stage.get("profiles", {}) if isinstance(stage, dict) else {}
            if not profile_id:
                profile_id = str(stage.get("default", "") or "")
            profile = profiles.get(profile_id, {}) if isinstance(profiles, dict) else {}
            if not isinstance(profile, dict):
                profile = {}

            if round_no == 1:
                settings["decay"] = max(2, int(settings.get("decay", 6)))
            elif round_no == 2:
                settings["decay"] = min(20, int(settings.get("decay", 6)) + int(profile.get("decay_add", 1)))
            elif round_no == 3:
                settings["decay"] = min(25, int(settings.get("decay", 6)) + int(profile.get("decay_add", 2)))
                settings["truncation"] = max(0.03, float(settings.get("truncation", 0.08)) + float(profile.get("truncation_delta", -0.01)))
                neuts = profile.get("neutralizations") or []
                if neuts:
                    settings["neutralization"] = str(neuts[0])

            variants = self._round_adjust_variants(r["expression"], round_no, strategy_options=strategy_options)
            for variant in variants:
                expr = variant["expr"]
                tag = variant["tag"]
                settings_variant = dict(settings)
                if variant.get("settings_patch"):
                    settings_variant.update(variant["settings_patch"])
                next_rows.append(
                    {
                        "expression": expr,
                        "template_id": r["template_id"],
                        "template_version": r["template_version"],
                        "pattern_id": r["pattern_id"],
                        "source_mode": r["source_mode"],
                        "source_ref": f"{r['source_ref']}|{tag}",
                        "batch_id": r["batch_id"],
                        "round_no": next_round,
                        "promoted_from_round": round_no,
                        "strategy_profile_id": profile_id,
                        "strategy_profile_label": profile_label,
                        "field_slots": json.loads(r["field_slots_json"]),
                        "settings": settings_variant,
                        "status": "generated",
                        "parent_candidate_id": cid,
                        "stage": f"round_{next_round}",
                    }
                )
        insert = self.db.insert_candidates(next_rows)
        self.db.update_candidates_status_by_ids([int(r["candidate_id"]) for r in rows], "round_promoted")
        result = {
            "from_round": round_no,
            "to_round": next_round,
            "selected": len(picked),
            "generated": len(next_rows),
            "inserted": insert["inserted"],
            "duplicated": insert["duplicated"],
            "inserted_candidate_ids": insert.get("inserted_ids", []),
            "generated_preview": [
                {
                    "expression": row["expression"],
                    "tag": row["source_ref"].split("|")[-1] if row.get("source_ref") else "",
                    "strategy_profile_id": row.get("strategy_profile_id", ""),
                    "strategy_profile_label": row.get("strategy_profile_label", ""),
                    "settings": row["settings"],
                    "parent_candidate_id": row["parent_candidate_id"],
                }
                for row in next_rows[:100]
            ],
            "stage_strategy": profile_label,
            "selected_strategy_label": profile_label,
            "selected_strategy_id": profile_id,
            "strategy_options": strategy_options or {},
        }
        self.db.insert_round_run_log(round_no, "promote_selected", {"selected_ids": picked[:200]}, result)
        return result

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
