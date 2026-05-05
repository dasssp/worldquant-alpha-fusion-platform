from __future__ import annotations

from typing import Any, Dict, List

from .database import FusionDB
from .template_engine import load_templates


def bootstrap_templates(db: FusionDB, template_catalog_path) -> List[Dict[str, Any]]:
    templates = load_templates(template_catalog_path)
    db.upsert_templates(templates)
    return templates

