from __future__ import annotations

import json
import re
from typing import Any, Dict, List

from backend.brain_api import BrainAPIClient
from backend.domain import statuses
from backend.repositories.candidate_repository import CandidateRepository
from backend.repositories.job_repository import JobRepository
from backend.repositories.result_repository import ResultRepository


class RoundService:
    def __init__(
        self,
        candidates: CandidateRepository,
        results: ResultRepository,
        jobs: JobRepository,
        brain_client: BrainAPIClient,
        strategy_catalog: Dict[str, Any],
    ) -> None:
        self.candidates = candidates
        self.results = results
        self.jobs = jobs
        self.brain_client = brain_client
        self.strategy_catalog = strategy_catalog

    def get_stage_strategy_profiles(self, stage_no: int) -> Dict[str, Any]:
        stage = self.strategy_catalog.get(str(stage_no), {})
        profiles = stage.get("profiles", {}) if isinstance(stage, dict) else {}
        default_id = stage.get("default", "") if isinstance(stage, dict) else ""
        return {"default": default_id, "profiles": profiles}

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
            open_idx = core_pos + len(core_op)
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
        rows = self.candidates.list_generated_round1(batch_id=batch_id, limit=scan_limit)
        keep_ids: List[int] = []
        drop_ids: List[int] = []
        allowed_ops = set((allowed_operators or []))
        allowed_wins = set((allowed_windows or []))
        drop_reasons: Dict[str, int] = {}
        sample_drop_exprs: List[Dict[str, Any]] = []
        for r in rows:
            cid = int(r["candidate_id"])
            meta = self._parse_expression_meta(r["expression"] or "")
            op_ok = (not allowed_ops) or (meta["operator"] in allowed_ops)
            win_val = meta["window"]
            win_ok = (not allowed_wins) or (win_val is None) or (win_val in allowed_wins)
            if not op_ok:
                reason = f"op_not_allowed: {meta['operator']}"
                drop_reasons[reason] = drop_reasons.get(reason, 0) + 1
                if len(sample_drop_exprs) < 5:
                    sample_drop_exprs.append({"candidate_id": cid, "expression": str(r["expression"])[:120], "parsed_op": meta["operator"], "parsed_window": meta["window"]})
            elif not win_ok:
                reason = f"window_not_allowed: {meta['operator']} win={win_val}"
                drop_reasons[reason] = drop_reasons.get(reason, 0) + 1
                if len(sample_drop_exprs) < 5:
                    sample_drop_exprs.append({"candidate_id": cid, "expression": str(r["expression"])[:120], "parsed_op": meta["operator"], "parsed_window": meta["window"]})
            if op_ok and win_ok:
                keep_ids.append(cid)
            else:
                drop_ids.append(cid)
        if keep_ids:
            self.candidates.update_status_by_ids(keep_ids, statuses.STAGE1_PREFILTERED)
        if drop_ids:
            self.candidates.update_status_by_ids(drop_ids, statuses.STAGE1_FILTERED_OUT)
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
        round_stats = self.candidates.generated_round_counts(batch_id=batch_id)
        # Primary: scan stage1_prefiltered (candidates that passed prefilter).
        # Fallback: scan queued round1 (for batches that skip prefilter).
        rows = self.candidates.list_stage1_prefiltered(batch_id=batch_id, limit=scan_limit)
        scanned_source = "stage1_prefiltered"
        if not rows:
            rows = self.candidates.list_queued_round1(batch_id=batch_id, limit=scan_limit)
            scanned_source = "queued_round1"
        if batch_id and not rows:
            rows = self.candidates.list_generated_by_batch_any_round(batch_id=batch_id, limit=scan_limit)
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
            self.candidates.update_status_by_ids(keep_ids, statuses.STAGE1_READY)
        if drop_ids:
            self.candidates.update_status_by_ids(drop_ids, statuses.STAGE1_PRUNED_OUT)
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
        rows = self.candidates.list_stage1_ready(batch_id=batch_id, limit=limit)
        if not rows:
            result = {"processed": 0, "batch_id": batch_id}
            self.jobs.insert_round_run_log(1, "stage1_backtest", {"batch_id": batch_id, "limit": limit, "dry_run": dry_run}, result)
            return result
        processed = 0
        failed = 0
        ids = [int(r["candidate_id"]) for r in rows]
        self.candidates.update_status_by_ids(ids, statuses.QUEUED)
        for row in rows:
            cid = int(row["candidate_id"])
            expression = row["expression"]
            settings = json.loads(row["settings_json"])
            try:
                result = self.brain_client.submit_simulation(expression, settings, dry_run=dry_run)
                self.results.upsert_backtest_result(cid, result, status=statuses.COMPLETED, dry_run=dry_run)
                self.candidates.update_status([cid], statuses.ROUND_DONE)
                processed += 1
            except Exception as e:
                self.candidates.update_status([cid], statuses.FAILED, reason=f"stage1_backtest_error:{str(e)[:120]}")
                failed += 1
        result = {"processed": processed, "failed": failed, "batch_id": batch_id}
        self.jobs.insert_round_run_log(1, "stage1_backtest", {"batch_id": batch_id, "limit": limit, "dry_run": dry_run}, result)
        return result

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
        rows = self.results.latest_results_by_round(round_no=round_no, limit=max(limit * 5, 500))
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
            latest = self.results.latest_for_candidate(int(r["candidate_id"]))
            decay = 6
            if latest:
                decay = int(json.loads(latest["payload_json"]).get("settings", {}).get("decay", 6))
            tracker.append(
                {
                    "candidate_id": int(r["candidate_id"]),
                    "expression": expr,
                    "sharpe": sharpe,
                    "fitness": fitness,
                    "turnover": turnover,
                    "margin": float(r["margin"] or 0),
                    "result_date": day,
                    "decay": decay,
                }
            )
            if len(tracker) >= limit:
                break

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

    @staticmethod
    def _ts_compare(ts: str, filter_str: str, is_start: bool) -> bool:
        """Compare timestamp against a date/datetime filter string.
        Supports both "2026-05-04" (date-only) and "2026-05-04 13:00" (with time).
        ISO format sorts lexicographically, so prefix comparison works correctly."""
        n = len(filter_str)
        ts_part = ts[:n] if len(ts) >= n else ts
        return ts_part >= filter_str if is_start else ts_part <= filter_str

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
        rows = self.results.latest_results_view(limit=limit) if independent_mode else self.results.latest_results_by_round(round_no=round_no, limit=limit, batch_id=batch_id)

        if start_date or end_date:
            filt = []
            for r in rows:
                ts = str(r["result_created_at"] or "")
                if start_date and not self._ts_compare(ts, start_date, is_start=True):
                    continue
                if end_date and not self._ts_compare(ts, end_date, is_start=False):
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
            ok_long = sharpe >= sharpe_min and fitness >= fitness_min
            ok_rev = include_reverse and sharpe <= -sharpe_min and fitness <= -fitness_min
            if (ok_long or ok_rev) and turnover <= turnover_max:
                pass_ids.append(cid)
            else:
                drop_ids.append(cid)
        if pass_ids:
            self.candidates.update_status_by_ids(pass_ids, statuses.ROUND_FILTERED)
        if drop_ids:
            self.candidates.update_status_by_ids(drop_ids, statuses.ROUND_DROPPED)
        result = {
            "round_no": round_no,
            "inspected": len(rows),
            "passed": len(pass_ids),
            "dropped": len(drop_ids),
            "status_written": True,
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
        self.jobs.insert_round_run_log(round_no, "filter", result["thresholds"], result)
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
        include_reverse: bool = False,
    ) -> List[Dict[str, Any]]:
        rows = self.results.latest_results_view(limit=limit) if independent_mode else self.results.latest_results_by_round(round_no=round_no, limit=limit, batch_id=batch_id)
        out: List[Dict[str, Any]] = []
        for r in rows:
            if not independent_mode and r["candidate_status"] not in (statuses.ROUND_DONE, statuses.ROUND_FILTERED, statuses.ROUND_DROPPED, statuses.CHECK_READY, statuses.REPAIR_NEEDED, statuses.CHECK_FAILED, statuses.GOLD):
                continue
            sharpe = float(r["sharpe"] or 0)
            fitness = float(r["fitness"] or 0)
            turnover = float(r["turnover"] or 999)
            ts = str(r["result_created_at"] or "")
            day = ts[:10] if len(ts) >= 10 else ""
            if start_date and not _ts_compare(ts, start_date, is_start=True):
                continue
            if end_date and not _ts_compare(ts, end_date, is_start=False):
                continue
            ok_long = sharpe >= sharpe_min and fitness >= fitness_min
            ok_rev = include_reverse and sharpe <= -sharpe_min and fitness <= -fitness_min
            pass_rule = (ok_long or ok_rev) and turnover <= turnover_max
            display_sharpe = -sharpe if ok_rev and not ok_long else sharpe
            display_fitness = -fitness if ok_rev and not ok_long else fitness
            display_expr = f"-({r['expression']})" if ok_rev and not ok_long else r["expression"]
            score = abs(sharpe) * 0.5 + abs(fitness) * 0.35 + max(0.0, 1.0 - turnover) * 0.15
            out.append(
                {
                    "candidate_id": int(r["candidate_id"]),
                    "template_id": r["template_id"],
                    "pattern_id": r["pattern_id"],
                    "round_no": int(r["round_no"] or round_no),
                    "expression": display_expr,
                    "brain_alpha_id": r["brain_alpha_id"],
                    "sharpe": display_sharpe,
                    "fitness": display_fitness,
                    "turnover": turnover,
                    "margin": r["margin"],
                    "returns": r["returns"],
                    "drawdown": r["drawdown"],
                    "self_correlation": r["self_correlation"],
                    "production_correlation": r["production_correlation"],
                    "candidate_status": r["candidate_status"],
                    "pass_by_rule": pass_rule,
                    "is_reversed": bool(ok_rev and not ok_long),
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
        if next_round == 2:
            return f"group_rank({expr}, densify(industry))"
        if next_round == 3:
            return f"trade_when(ts_mean(volume,10)>ts_mean(volume,60), {expr}, -1)"
        if next_round == 4:
            return f"winsorize({expr}, std=4)"
        return expr

    def _strategy_profile(self, from_round: int, strategy_options: Dict[str, Any] | None = None) -> tuple[str, Dict[str, Any], str]:
        strategy_options = strategy_options or {}
        profile_id = str(strategy_options.get("profile_id", "") or "")
        stage = self.strategy_catalog.get(str(from_round), {})
        profiles = stage.get("profiles", {}) if isinstance(stage, dict) else {}
        if not profile_id:
            profile_id = str(stage.get("default", "") or "")
        profile = profiles.get(profile_id, {}) if isinstance(profiles, dict) else {}
        if not isinstance(profile, dict):
            profile = {}
        profile_label = str(profile.get("label", profile_id) or profile_id)
        return profile_id, profile, profile_label

    def _round_adjust_variants_for_profile(self, expr: str, from_round: int, profile: Dict[str, Any], profile_label: str) -> List[Dict[str, Any]]:
        """Generate variants for a single strategy profile."""
        if from_round == 2:
            group_ops = profile.get("group_ops") or ["group_neutralize", "group_rank", "group_zscore"]
            groups = profile.get("groups") or ["sector", "industry", "subindustry"]
            max_groups = int(profile.get("max_groups", len(groups)) or len(groups))
            out: List[Dict[str, Any]] = []
            for g in groups[:max_groups]:
                for op in group_ops:
                    out.append({"expr": f"{op}({expr}, densify({g}))", "tag": f"R2:{op}:{g}", "profile_label": profile_label})
            return out or [{"expr": expr, "tag": "R2:noop", "profile_label": profile_label}]
        if from_round == 3:
            open_events = profile.get("open_events") or ["ts_mean(volume,10)>ts_mean(volume,60)"]
            exit_events = profile.get("exit_events") or ["-1"]
            max_open = int(profile.get("max_open", len(open_events)) or len(open_events))
            max_exit = int(profile.get("max_exit", len(exit_events)) or len(exit_events))
            out = []
            for oe in open_events[:max_open]:
                for xe in exit_events[:max_exit]:
                    out.append({"expr": f"trade_when({oe}, {expr}, {xe})", "tag": f"R3:tw:{oe[:24]}|{xe[:20]}", "profile_label": profile_label})
            return out or [{"expr": expr, "tag": "R3:noop", "profile_label": profile_label}]
        if from_round == 4:
            wrappers = profile.get("wrappers") or ["{expr}"]
            neutralizations = profile.get("neutralizations") or []
            max_neuts = int(profile.get("max_neutralizations", len(neutralizations)) or len(neutralizations))
            neutralizations = neutralizations[:max_neuts] if neutralizations else [None]
            out = []
            for neut in neutralizations:
                for w in wrappers:
                    expr_wrapped = str(w).replace("{expr}", expr)
                    item: Dict[str, Any] = {"expr": expr_wrapped, "tag": f"R4:tune:{neut or 'none'}:{w}", "profile_label": profile_label}
                    if neut:
                        item["settings_patch"] = {"neutralization": str(neut)}
                    out.append(item)
            return out or [{"expr": expr, "tag": "R4:noop", "profile_label": profile_label}]
        return [{"expr": expr, "tag": "R?:default", "profile_label": profile_label}]

    def _round_adjust_variants(self, expr: str, from_round: int, strategy_options: Dict[str, Any] | None = None) -> List[Dict[str, Any]]:
        """Generate variants for one or more strategy profiles. Supports multi-strategy via profile_ids list."""
        strategy_options = strategy_options or {}
        profile_ids: List[str] = []
        # Support both single profile_id and multi profile_ids
        pid = str(strategy_options.get("profile_id", "") or "")
        pids = strategy_options.get("profile_ids")
        if isinstance(pids, list) and pids:
            profile_ids = [str(x) for x in pids if str(x)]
        elif pid:
            profile_ids = [pid]

        if not profile_ids:
            # Default: use the stage's default profile
            _pid, _profile, _label = self._strategy_profile(from_round, {})
            profile_ids = [_pid] if _pid else []

        stage = self.strategy_catalog.get(str(from_round), {})
        profiles = stage.get("profiles", {}) if isinstance(stage, dict) else {}

        all_variants: List[Dict[str, Any]] = []
        seen_exprs: set = set()
        for pid in profile_ids:
            profile = profiles.get(pid, {}) if isinstance(profiles, dict) else {}
            if not isinstance(profile, dict):
                profile = {}
            plabel = str(profile.get("label", pid) or pid)
            variants = self._round_adjust_variants_for_profile(expr, from_round, profile, plabel)
            for v in variants:
                if v["expr"] not in seen_exprs:
                    seen_exprs.add(v["expr"])
                    all_variants.append(v)
        return all_variants or [{"expr": expr, "tag": "R?:default", "profile_label": "default"}]

    def _round_adjust_variants_legacy(self, expr: str, from_round: int, strategy_options: Dict[str, Any] | None = None) -> List[Dict[str, Any]]:
        """Legacy single-profile wrapper kept for backward compat."""
        _profile_id, profile, _profile_label = self._strategy_profile(from_round, strategy_options)
        if from_round == 2:
            group_ops = profile.get("group_ops") or ["group_neutralize", "group_rank", "group_zscore"]
            groups = profile.get("groups") or ["sector", "industry", "subindustry"]
            max_groups = int(profile.get("max_groups", len(groups)) or len(groups))
            out: List[Dict[str, Any]] = []
            for g in groups[:max_groups]:
                for op in group_ops:
                    out.append({"expr": f"{op}({expr}, densify({g}))", "tag": f"R2:{op}:{g}"})
            return out or [{"expr": expr, "tag": "R2:noop"}]
        if from_round == 3:
            open_events = profile.get("open_events") or ["ts_mean(volume,10)>ts_mean(volume,60)"]
            exit_events = profile.get("exit_events") or ["-1"]
            max_open = int(profile.get("max_open", len(open_events)) or len(open_events))
            max_exit = int(profile.get("max_exit", len(exit_events)) or len(exit_events))
            out = []
            for oe in open_events[:max_open]:
                for xe in exit_events[:max_exit]:
                    out.append({"expr": f"trade_when({oe}, {expr}, {xe})", "tag": f"R3:tw:{oe[:24]}|{xe[:20]}"})
            return out or [{"expr": expr, "tag": "R3:noop"}]
        if from_round == 4:
            wrappers = profile.get("wrappers") or ["{expr}"]
            neutralizations = profile.get("neutralizations") or []
            max_neuts = int(profile.get("max_neutralizations", len(neutralizations)) or len(neutralizations))
            neutralizations = neutralizations[:max_neuts] if neutralizations else [None]
            out = []
            for neut in neutralizations:
                for w in wrappers:
                    expr_wrapped = str(w).replace("{expr}", expr)
                    item: Dict[str, Any] = {"expr": expr_wrapped, "tag": f"R4:tune:{neut or 'none'}:{w}"}
                    if neut:
                        item["settings_patch"] = {"neutralization": str(neut)}
                    out.append(item)
            return out or [{"expr": expr, "tag": "R4:noop"}]
        return [{"expr": expr, "tag": "R?:default"}]

    def promote_round_to_next(self, round_no: int, limit: int = 300) -> Dict[str, Any]:
        if round_no >= 4:
            return {"promoted": 0, "message": "round 4 is final round"}
        rows = self.candidates.fetch_by_round_status(round_no=round_no, status=statuses.ROUND_FILTERED, limit=limit)
        if not rows:
            result = {"promoted": 0, "from_round": round_no, "to_round": round_no + 1}
            self.jobs.insert_round_run_log(round_no, "promote", {"limit": limit}, result)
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
                    "status": statuses.GENERATED,
                    "parent_candidate_id": cid,
                    "stage": f"round_{next_round}",
                }
            )
        insert = self.candidates.insert_candidates(next_rows)
        self.candidates.update_status_by_ids([int(r["candidate_id"]) for r in rows], statuses.ROUND_PROMOTED)
        result = {
            "from_round": round_no,
            "to_round": next_round,
            "generated": len(next_rows),
            "inserted": insert["inserted"],
            "duplicated": insert["duplicated"],
        }
        self.jobs.insert_round_run_log(round_no, "promote", {"limit": limit}, result)
        return result

    def promote_selected_round_candidates(self, round_no: int, selected_ids: List[int], strategy_options: Dict[str, Any] | None = None) -> Dict[str, Any]:
        if round_no >= 4:
            return {"promoted": 0, "message": "round 4 is final round"}
        picked = [int(x) for x in selected_ids if int(x) > 0]
        if not picked:
            return {"promoted": 0, "from_round": round_no, "to_round": round_no + 1}
        rows = self.candidates.list_by_round_and_ids(round_no, picked)
        if not rows:
            return {"promoted": 0, "from_round": round_no, "to_round": round_no + 1}
        next_round = round_no + 1
        next_rows: List[Dict[str, Any]] = []
        profile_id, profile, profile_label = self._strategy_profile(next_round, strategy_options)
        for r in rows:
            cid = int(r["candidate_id"])
            source_round = int(r["round_no"])
            settings = json.loads(r["settings_json"])
            if next_round == 2:
                settings["decay"] = max(2, int(settings.get("decay", 6)))
            elif next_round == 3:
                settings["decay"] = min(20, int(settings.get("decay", 6)) + int(profile.get("decay_add", 1)))
            elif next_round == 4:
                settings["decay"] = min(25, int(settings.get("decay", 6)) + int(profile.get("decay_add", 2)))
                settings["truncation"] = max(0.03, float(settings.get("truncation", 0.08)) + float(profile.get("truncation_delta", -0.01)))
                neuts = profile.get("neutralizations") or []
                if neuts:
                    settings["neutralization"] = str(neuts[0])

            variants = self._round_adjust_variants(r["expression"], next_round, strategy_options=strategy_options)
            for variant in variants:
                settings_variant = dict(settings)
                if variant.get("settings_patch"):
                    settings_variant.update(variant["settings_patch"])
                next_rows.append(
                    {
                        "expression": variant["expr"],
                        "template_id": r["template_id"],
                        "template_version": r["template_version"],
                        "pattern_id": r["pattern_id"],
                        "source_mode": r["source_mode"],
                        "source_ref": f"{r['source_ref']}|{variant['tag']}",
                        "batch_id": r["batch_id"],
                        "round_no": next_round,
                        "promoted_from_round": source_round,
                        "strategy_profile_id": profile_id,
                        "strategy_profile_label": profile_label,
                        "field_slots": json.loads(r["field_slots_json"]),
                        "settings": settings_variant,
                        "status": statuses.GENERATED,
                        "parent_candidate_id": cid,
                        "stage": f"round_{next_round}",
                    }
                )
        insert = self.candidates.insert_candidates(next_rows)
        self.candidates.update_status_by_ids([int(r["candidate_id"]) for r in rows], statuses.ROUND_PROMOTED)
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
        self.jobs.insert_round_run_log(round_no, "promote_selected", {"selected_ids": picked[:200]}, result)
        return result

