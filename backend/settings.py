from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class AppPaths:
    project_root: Path
    config_dir: Path
    data_dir: Path
    logs_dir: Path
    reports_dir: Path
    db_path: Path
    dataset_registry_path: Path
    template_catalog_path: Path


def build_paths() -> AppPaths:
    project_root = Path(__file__).resolve().parents[1]
    config_dir = project_root / "config"
    data_dir = project_root / "data"
    logs_dir = project_root / "logs"
    reports_dir = project_root / "reports"

    data_dir.mkdir(parents=True, exist_ok=True)
    logs_dir.mkdir(parents=True, exist_ok=True)
    reports_dir.mkdir(parents=True, exist_ok=True)

    return AppPaths(
        project_root=project_root,
        config_dir=config_dir,
        data_dir=data_dir,
        logs_dir=logs_dir,
        reports_dir=reports_dir,
        db_path=data_dir / "alpha_fusion.db",
        dataset_registry_path=config_dir / "dataset_registry.sample.json",
        template_catalog_path=config_dir / "templates.json",
    )

