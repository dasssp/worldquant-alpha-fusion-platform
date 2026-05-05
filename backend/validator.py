from __future__ import annotations

from typing import Any, Dict, List, Tuple


def _has_dimensionless_log(expression: str) -> bool:
    """
    Conservative log check for MVP:
    if log(volume) appears directly, reject.
    if log(volume/adv20) or log(rank(volume)) appears, allow.
    """
    expr = expression.replace(" ", "").lower()
    if "log(volume)" in expr:
        return False
    return True


def validate_candidate(
    candidate: Dict[str, Any],
    dataset_registry: Dict[str, Any],
) -> Tuple[bool, str]:
    field = next(iter(candidate["field_slots"].values()))
    template_id = candidate["template_id"]
    expression = candidate["expression"]
    settings = candidate["settings"]

    if not _has_dimensionless_log(expression):
        return False, "unit_error_log_input"

    region = settings.get("region")
    universe = settings.get("universe")
    delay = settings.get("delay")

    dataset_found = False
    field_ok = False
    field_type = None
    for ds in dataset_registry.get("datasets", {}).values():
        ds_fields = ds.get("fields", [])
        normalized_fields = []
        for f in ds_fields:
            if isinstance(f, dict):
                fid = f.get("id")
                if isinstance(fid, str):
                    normalized_fields.append({"id": fid, "type": f.get("type")})
            elif isinstance(f, str):
                normalized_fields.append({"id": f, "type": "MATRIX"})
        if any(f["id"] == field for f in normalized_fields):
            dataset_found = True
            for f in normalized_fields:
                if f["id"] == field:
                    field_ok = True
                    field_type = f.get("type")
                    break
            break

    if not dataset_found or not field_ok:
        return False, "field_not_in_registry"

    if field_type == "VECTOR" and "vec_" not in expression:
        return False, "vector_without_vec_operator"

    if region not in ("USA", "EUR", "ASI", "CHN", "GLB", "JPN", "KOR", "TWN"):
        return False, "invalid_region"
    if universe not in ("TOP3000", "TOP2000", "TOP1000", "ALL"):
        return False, "invalid_universe"
    if not isinstance(delay, int) or delay < 0 or delay > 5:
        return False, "invalid_delay"

    if not template_id:
        return False, "missing_template_id"

    return True, ""


def validate_batch(
    candidates: List[Dict[str, Any]],
    dataset_registry: Dict[str, Any],
) -> Dict[str, Any]:
    valid: List[Dict[str, Any]] = []
    rejected: List[Dict[str, Any]] = []
    for c in candidates:
        ok, reason = validate_candidate(c, dataset_registry)
        if ok:
            valid.append(c)
        else:
            c = dict(c)
            c["status"] = "rejected"
            c["reject_reason"] = reason
            rejected.append(c)
    return {"valid": valid, "rejected": rejected}
