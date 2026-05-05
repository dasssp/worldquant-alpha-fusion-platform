from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List


@dataclass(frozen=True)
class GenerationResult:
    expanded: int
    valid: int
    rejected: int
    valid_inserted: int
    valid_duplicated: int
    rejected_inserted: int
    rejected_duplicated: int
    reject_reasons: Dict[str, int]
    batch_id: str

    def as_dict(self) -> Dict[str, Any]:
        return {
            "expanded": self.expanded,
            "valid": self.valid,
            "rejected": self.rejected,
            "valid_inserted": self.valid_inserted,
            "valid_duplicated": self.valid_duplicated,
            "rejected_inserted": self.rejected_inserted,
            "rejected_duplicated": self.rejected_duplicated,
            "reject_reasons": self.reject_reasons,
            "batch_id": self.batch_id,
        }


@dataclass(frozen=True)
class RoundPreview:
    rows: List[Dict[str, Any]]

