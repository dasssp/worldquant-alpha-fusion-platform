from __future__ import annotations

from pathlib import Path
from typing import Protocol


class ReportExporter(Protocol):
    def export_markdown_report(self, report_dir: Path) -> Path:
        ...


class ReportService:
    def __init__(self, exporter: ReportExporter) -> None:
        self.exporter = exporter

    def generate_report(self, report_dir: Path) -> Path:
        return self.exporter.export_markdown_report(report_dir)

