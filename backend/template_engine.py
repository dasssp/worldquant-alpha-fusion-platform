from __future__ import annotations

import itertools
import json
from pathlib import Path
from typing import Any, Dict, List


def load_templates(path: Path) -> List[Dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return payload["templates"]


def load_dataset_registry(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def expand_template(
    template: Dict[str, Any],
    dataset_registry: Dict[str, Any],
    max_candidates: int = 200,
) -> List[Dict[str, Any]]:
    """
    Expand a template into candidate expressions.

    For MVP we support single-slot field expansion + operator/window + optional group wrapper.
    """
    slots = template["field_slots"]
    if len(slots) != 1:
        raise ValueError("MVP supports exactly one field slot per template")

    slot_name, slot_cfg = next(iter(slots.items()))
    dataset_id = slot_cfg["dataset"]
    family = slot_cfg["semantic_family"]
    dataset_fields = dataset_registry["datasets"].get(dataset_id, {}).get("fields", [])
    allowed_fields = [
        f["id"] for f in dataset_fields if f.get("semantic_family") in family
    ]

    if not allowed_fields:
        return []

    operators = template["param_slots"]["operator"]["values"]
    windows = template["param_slots"]["window"]["values"]
    wrappers = template["structural_slots"]["wrapper"]["values"]
    groups = template["structural_slots"]["group"]["values"]

    settings_profile = template["settings_profiles"][template["default_profile"]]

    candidates: List[Dict[str, Any]] = []
    for field, op, window, wrapper, group in itertools.product(
        allowed_fields, operators, windows, wrappers, groups
    ):
        signal = f"{op}({field}, {window})"
        if wrapper == "none":
            expression = signal
        else:
            expression = f"{wrapper}({signal}, {group})"

        candidates.append(
            {
                "expression": expression,
                "field_slots": {slot_name: field},
                "settings": settings_profile,
                "template_id": template["template_id"],
                "template_version": template["template_version"],
                "pattern_id": template["pattern_id"],
                "stage": template.get("stage", "first_order"),
            }
        )
        if len(candidates) >= max_candidates:
            break
    return candidates

