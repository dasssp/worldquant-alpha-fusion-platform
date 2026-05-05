from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Tuple

from backend.domain import statuses
from backend.repositories.candidate_repository import CandidateRepository


class RepairEngine:
    """Generate variant candidates from repair_needed items based on action_plan."""

    def __init__(self, candidates: CandidateRepository) -> None:
        self.candidates = candidates

    def repair_and_queue(self, limit: int = 50) -> Dict[str, Any]:
        """Process repair_needed candidates, generate variants, auto-queue."""
        rows = self.candidates.fetch_by_status(statuses.REPAIR_NEEDED, limit=limit)
        if not rows:
            return {"repaired": 0, "generated": 0, "queued": 0, "details": []}

        all_generated: List[Dict[str, Any]] = []
        details: List[Dict[str, Any]] = []

        for row in rows:
            cid = int(row["candidate_id"])
            expr = str(row["expression"] or "")
            settings = json.loads(row["settings_json"])

            # Determine action plan from reject_reason or simulate it
            reason = str(row["reject_reason"] or "")
            action_plan = self._action_plan_from_reason(reason)

            variants = self._generate_variants(cid, expr, settings, reason, action_plan)
            all_generated.extend(variants)

            details.append({
                "candidate_id": cid,
                "reason": reason,
                "actions": action_plan,
                "variants": len(variants),
            })

        if all_generated:
            insert_result = self.candidates.insert_candidates(all_generated)
            inserted_ids = [int(x) for x in (insert_result.get("inserted_ids", []) or []) if int(x) > 0]
            if inserted_ids:
                self.candidates.update_status(inserted_ids, statuses.QUEUED)
            # Mark originals as repaired
            origin_ids = [int(r["candidate_id"]) for r in rows]
            self.candidates.update_status(origin_ids, statuses.CHECK_READY)
        else:
            inserted_ids = []

        return {
            "repaired": len(rows),
            "generated": len(all_generated),
            "inserted": insert_result.get("inserted", 0) if all_generated else 0,
            "duplicated": insert_result.get("duplicated", 0) if all_generated else 0,
            "queued": len(inserted_ids),
            "details": details,
        }

    @staticmethod
    def _action_plan_from_reason(reason: str) -> List[str]:
        """Map a repair reason to action plan."""
        mapping: Dict[str, List[str]] = {
            "HIGH_TURNOVER": ["increase_decay", "longer_window", "lower_truncation"],
            "LOW_TURNOVER": ["decrease_decay", "shorter_window"],
            "LOW_FITNESS": ["add_group_rank", "increase_decay"],
            "NEAR_MISS_FITNESS": ["mild_increase_decay", "slight_window_expand"],
            "LOW_SHARPE": ["change_window", "adjust_decay"],
            "NEAR_MISS_SHARPE": ["small_window_tune", "small_decay_tune"],
            "OTHER": ["adjust_decay", "change_window"],
        }
        return mapping.get(reason, ["adjust_decay"])

    @staticmethod
    def _extract_core_window(expr: str) -> Tuple[str, int | None]:
        """Extract the core operator and its window from an expression."""
        wrappers = {"winsorize", "ts_backfill", "vec_avg", "vec_sum", "group_rank", "group_neutralize", "group_zscore"}
        all_ops = re.findall(r"([a-zA-Z_][a-zA-Z0-9_]*)\s*\(", expr)
        core_op = all_ops[0] if all_ops else ""
        for op in all_ops:
            if op not in wrappers:
                core_op = op
                break
        window = None
        core_pos = expr.find(f"{core_op}(") if core_op else -1
        if core_pos >= 0:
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
        return core_op, window

    @staticmethod
    def _replace_window(expr: str, core_op: str, old_window: int | None, new_window: int) -> str:
        """Replace the window parameter of core_op in expression."""
        if old_window is None:
            # op without window → add window: op(expr) → op(expr, new_window)
            return expr.replace(f"{core_op}(", f"{core_op}(", 1).replace(
                expr.split(f"{core_op}(")[1].split(")")[0],
                expr.split(f"{core_op}(")[1].split(")")[0] + f", {new_window}"
            )
        return expr.replace(f", {old_window})", f", {new_window})")

    @staticmethod
    def _change_window_in_expr(expr: str, core_op: str, old_window: int | None, new_window: int) -> str:
        """Change the window in a complex expression (handles nesting)."""
        if old_window is None:
            return expr + f", {new_window}"
        # Only replace the window belonging to core_op, not nested ones.
        # Strategy: find the LAST occurrence of ", {old_window})" which is core_op's window.
        idx = expr.rfind(f", {old_window})")
        if idx >= 0:
            return expr[:idx] + f", {new_window})"
        return expr

    @staticmethod
    def _adjacent_windows(w: int) -> List[int]:
        """Return adjacent window values for tuning."""
        candidates = [5, 10, 22, 66]
        if w in candidates:
            return [x for x in candidates if x != w]
        # If not a standard window, try +- 50%
        return [max(1, int(w * 0.5)), int(w * 1.5)]

    def _generate_variants(
        self,
        parent_id: int,
        expr: str,
        settings: Dict[str, Any],
        reason: str,
        action_plan: List[str],
    ) -> List[Dict[str, Any]]:
        """Generate variant candidates from a repair item."""
        core_op, window = self._extract_core_window(expr)
        variants: List[Dict[str, Any]] = []
        decay = int(settings.get("decay", 6))
        truncation = float(settings.get("truncation", 0.08))

        for action in action_plan:
            new_expr = expr
            new_settings = dict(settings)

            if action == "increase_decay":
                new_settings["decay"] = min(20, decay + 3)
            elif action == "decrease_decay":
                new_settings["decay"] = max(1, decay - 2)
            elif action == "mild_increase_decay":
                new_settings["decay"] = min(20, decay + 1)
            elif action == "adjust_decay":
                for delta in [1, -1, 2]:
                    d = max(1, min(20, decay + delta))
                    if d != decay:
                        s = dict(settings)
                        s["decay"] = d
                        variants.append(self._make_variant(parent_id, expr, s, f"fix_decay_{delta:+d}"))
                continue
            elif action == "small_decay_tune":
                new_settings["decay"] = max(1, min(20, decay + 1))

            if action == "longer_window":
                if window and window in [5, 10, 22, 66]:
                    for bigger in [w for w in [10, 22, 66] if w > window]:
                        new_expr2 = self._change_window_in_expr(expr, core_op, window, bigger)
                        s2 = dict(new_settings)
                        variants.append(self._make_variant(parent_id, new_expr2, s2, f"fix_win_{window}→{bigger}"))
                    continue
                elif window:
                    new_expr2 = self._change_window_in_expr(expr, core_op, window, min(66, window * 2))
                    s2 = dict(new_settings)
                    variants.append(self._make_variant(parent_id, new_expr2, s2, f"fix_win_×2"))
                    continue
            elif action == "shorter_window":
                if window and window in [5, 10, 22, 66]:
                    for smaller in [w for w in [5, 10, 22] if w < window]:
                        new_expr2 = self._change_window_in_expr(expr, core_op, window, smaller)
                        s2 = dict(new_settings)
                        variants.append(self._make_variant(parent_id, new_expr2, s2, f"fix_win_{window}→{smaller}"))
                    continue
                elif window:
                    new_expr2 = self._change_window_in_expr(expr, core_op, window, max(1, int(window / 2)))
                    s2 = dict(new_settings)
                    variants.append(self._make_variant(parent_id, new_expr2, s2, f"fix_win_÷2"))
                    continue
            elif action == "change_window":
                if window:
                    for alt in self._adjacent_windows(window):
                        new_expr2 = self._change_window_in_expr(expr, core_op, window, alt)
                        s2 = dict(new_settings)
                        variants.append(self._make_variant(parent_id, new_expr2, s2, f"fix_win_{window}→{alt}"))
                    continue
            elif action == "slight_window_expand":
                if window and window < 66:
                    new_expr2 = self._change_window_in_expr(expr, core_op, window, min(66, window + 5))
                    s2 = dict(new_settings)
                    variants.append(self._make_variant(parent_id, new_expr2, s2, f"fix_win_+5"))
                    continue
            elif action == "small_window_tune":
                if window:
                    s2 = dict(new_settings)
                    new_expr2 = self._change_window_in_expr(expr, core_op, window, min(66, window + 5))
                    variants.append(self._make_variant(parent_id, new_expr2, s2, f"fix_win_+5"))
                    if window > 5:
                        new_expr3 = self._change_window_in_expr(expr, core_op, window, max(1, window - 5))
                        s3 = dict(settings)
                        s3["decay"] = new_settings.get("decay", decay)
                        variants.append(self._make_variant(parent_id, new_expr3, s3, f"fix_win_-5"))
                    continue

            if action == "lower_truncation":
                new_settings["truncation"] = max(0.03, truncation - 0.02)
            elif action == "add_group_rank":
                new_expr = f"group_rank({expr}, densify(sector))"
                new_settings["decay"] = min(20, decay + 2)

            variants.append(self._make_variant(parent_id, new_expr, new_settings, f"fix_{action}"))

        return variants

    @staticmethod
    def _make_variant(parent_id: int, expr: str, settings: Dict[str, Any], tag: str) -> Dict[str, Any]:
        return {
            "expression": expr,
            "template_id": "repair_engine_v1",
            "template_version": "1.0",
            "pattern_id": "REPAIR-AUTO",
            "source_mode": "repair",
            "source_ref": f"repair:{parent_id}|{tag}",
            "batch_id": f"repair_{parent_id}",
            "round_no": 1,
            "promoted_from_round": 0,
            "field_slots": {},
            "settings": settings,
            "status": "generated",
            "parent_candidate_id": parent_id,
            "stage": "first_order",
        }
