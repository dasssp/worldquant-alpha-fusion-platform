from __future__ import annotations

import itertools
import random
from typing import Any, Dict, List, Tuple


DEFAULT_BASIC_OPS = ["rank", "zscore", "normalize", "reverse", "inverse"]
DEFAULT_TS_OPS = ["ts_rank", "ts_mean", "ts_zscore", "ts_delta", "ts_std_dev"]


def _wrap_vector_field(field_id: str) -> List[str]:
    return [f"vec_avg({field_id})", f"vec_sum({field_id})"]


def _normalize_field_rows(dataset_fields: List[Any]) -> List[Dict[str, Any]]:
    """
    Normalize incoming field rows from API/local registry.
    Accepts dict rows and fallback string rows.
    """
    normalized: List[Dict[str, Any]] = []
    for item in dataset_fields:
        if isinstance(item, dict):
            field_id = item.get("id")
            if isinstance(field_id, str) and field_id.strip():
                normalized.append(
                    {
                        "id": field_id.strip(),
                        "type": item.get("type", "MATRIX"),
                    }
                )
        elif isinstance(item, str) and item.strip():
            normalized.append({"id": item.strip(), "type": "MATRIX"})
    return normalized


def _processed_fields(dataset_fields: List[Dict[str, Any]]) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    for f in dataset_fields:
        field_id = f.get("id")
        if not isinstance(field_id, str) or not field_id:
            continue
        ftype = f.get("type", "MATRIX")
        if ftype == "VECTOR":
            for wrapped in _wrap_vector_field(field_id):
                out.append((field_id, wrapped))
        else:
            out.append((field_id, field_id))
    # apply lightweight standard preprocessing consistent with current flow
    return [(raw, f"winsorize(ts_backfill({expr}, 120), std=4)") for raw, expr in out]


def generate_from_dataset(
    dataset_registry: Dict[str, Any],
    dataset_id: str,
    max_fields: int = 40,
    basic_ops: List[str] | None = None,
    ts_ops: List[str] | None = None,
    windows: List[int] | None = None,
    max_candidates: int = 300,
    seed: int = 42,
    settings: Dict[str, Any] | None = None,
) -> List[Dict[str, Any]]:
    basic_ops = basic_ops or DEFAULT_BASIC_OPS
    ts_ops = ts_ops or DEFAULT_TS_OPS
    windows = windows or [5, 10, 22, 66]
    settings = settings or {
        "region": "USA",
        "universe": "TOP3000",
        "delay": 1,
        "decay": 6,
        "neutralization": "SUBINDUSTRY",
        "truncation": 0.08,
    }

    ds = dataset_registry.get("datasets", {}).get(dataset_id, {})
    raw_fields = _normalize_field_rows(ds.get("fields", []))
    if not raw_fields:
        return []

    random.seed(seed)
    sampled = raw_fields[:]
    random.shuffle(sampled)
    sampled = sampled[:max_fields]

    fields = _processed_fields(sampled)
    candidates: List[Dict[str, Any]] = []

    # direct field + basic ops
    for raw_field, field in fields:
        candidates.append(
            {
                "expression": field,
                "field_slots": {"dataset_field": raw_field},
                "settings": settings,
                "template_id": "dataset_factory_v1",
                "template_version": "1.0",
                "pattern_id": "DS-FACTORY",
                "stage": "first_order",
                "source_mode": "dataset",
                "source_ref": f"dataset:{dataset_id}",
            }
        )
        for op in basic_ops:
            candidates.append(
                {
                    "expression": f"{op}({field})",
                    "field_slots": {"dataset_field": raw_field},
                    "settings": settings,
                    "template_id": "dataset_factory_v1",
                    "template_version": "1.0",
                    "pattern_id": "DS-FACTORY",
                    "stage": "first_order",
                    "source_mode": "dataset",
                    "source_ref": f"dataset:{dataset_id}",
                }
            )

    # ts ops with windows
    for (raw_field, field), op, w in itertools.product(fields, ts_ops, windows):
        candidates.append(
            {
                "expression": f"{op}({field}, {w})",
                "field_slots": {"dataset_field": raw_field},
                "settings": settings,
                "template_id": "dataset_factory_v1",
                "template_version": "1.0",
                "pattern_id": "DS-FACTORY",
                "stage": "first_order",
                "source_mode": "dataset",
                "source_ref": f"dataset:{dataset_id}",
            }
        )
        if len(candidates) >= max_candidates:
            break
    return candidates[:max_candidates]


def generate_from_datafields(
    datafields: List[Dict[str, Any]],
    dataset_id: str,
    max_fields: int = 40,
    basic_ops: List[str] | None = None,
    ts_ops: List[str] | None = None,
    windows: List[int] | None = None,
    max_candidates: int = 300,
    seed: int = 42,
    settings: Dict[str, Any] | None = None,
) -> List[Dict[str, Any]]:
    basic_ops = basic_ops or DEFAULT_BASIC_OPS
    ts_ops = ts_ops or DEFAULT_TS_OPS
    windows = windows or [5, 10, 22, 66]
    settings = settings or {
        "region": "USA",
        "universe": "TOP3000",
        "delay": 1,
        "decay": 6,
        "neutralization": "SUBINDUSTRY",
        "truncation": 0.08,
    }
    normalized_fields = _normalize_field_rows(datafields)
    if not normalized_fields:
        return []
    random.seed(seed)
    sampled = normalized_fields[:]
    random.shuffle(sampled)
    sampled = sampled[:max_fields]
    fields = _processed_fields(sampled)
    candidates: List[Dict[str, Any]] = []
    for raw_field, field in fields:
        candidates.append(
            {
                "expression": field,
                "field_slots": {"dataset_field": raw_field},
                "settings": settings,
                "template_id": "dataset_factory_v1",
                "template_version": "1.0",
                "pattern_id": "DS-FACTORY",
                "stage": "first_order",
                "source_mode": "dataset",
                "source_ref": f"dataset:{dataset_id}",
            }
        )
        for op in basic_ops:
            candidates.append(
                {
                    "expression": f"{op}({field})",
                    "field_slots": {"dataset_field": raw_field},
                    "settings": settings,
                    "template_id": "dataset_factory_v1",
                    "template_version": "1.0",
                    "pattern_id": "DS-FACTORY",
                    "stage": "first_order",
                    "source_mode": "dataset",
                    "source_ref": f"dataset:{dataset_id}",
                }
            )
    for (raw_field, field), op, w in itertools.product(fields, ts_ops, windows):
        candidates.append(
            {
                "expression": f"{op}({field}, {w})",
                "field_slots": {"dataset_field": raw_field},
                "settings": settings,
                "template_id": "dataset_factory_v1",
                "template_version": "1.0",
                "pattern_id": "DS-FACTORY",
                "stage": "first_order",
                "source_mode": "dataset",
                "source_ref": f"dataset:{dataset_id}",
            }
        )
        if len(candidates) >= max_candidates:
            break
    return candidates[:max_candidates]
