from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class TemplateGenerationRequest(BaseModel):
    max_candidates: int = Field(default=120, ge=1, le=5000)


class DatasetGenerationRequest(BaseModel):
    max_fields: int = Field(default=40, ge=1, le=1000)
    basic_ops: List[str] = Field(default_factory=lambda: ["rank", "zscore", "normalize", "reverse", "inverse"])
    ts_ops: List[str] = Field(default_factory=lambda: ["ts_rank", "ts_mean", "ts_zscore", "ts_delta", "ts_std_dev"])
    windows: List[int] = Field(default_factory=lambda: [5, 10, 22, 66])
    max_candidates: int = Field(default=200, ge=1, le=10000)
    settings: Dict[str, Any] = Field(
        default_factory=lambda: {
            "region": "USA",
            "universe": "TOP3000",
            "delay": 1,
            "decay": 6,
            "neutralization": "SUBINDUSTRY",
            "truncation": 0.08,
        }
    )


class DatasetAPIGenerationRequest(DatasetGenerationRequest):
    max_api_records: int = Field(default=500, ge=1, le=5000)


class DatasetAPITemplateGenerationRequest(BaseModel):
    template_id: str
    max_fields: int = Field(default=40, ge=1, le=1000)
    max_candidates: int = Field(default=200, ge=1, le=10000)
    max_api_records: int = Field(default=500, ge=1, le=5000)
    settings: Dict[str, Any] = Field(
        default_factory=lambda: {
            "region": "USA",
            "universe": "TOP3000",
            "delay": 1,
            "decay": 6,
            "neutralization": "SUBINDUSTRY",
            "truncation": 0.08,
        }
    )


class Stage1PruneRequest(BaseModel):
    batch_id: str = ""
    keep_per_field: int = Field(default=5, ge=1, le=1000)
    scan_limit: int = Field(default=2000, ge=1, le=20000)


class Stage1PrefilterRequest(BaseModel):
    batch_id: str = ""
    scan_limit: int = Field(default=1200, ge=1, le=20000)
    allowed_operators: List[str] = Field(default_factory=list)
    allowed_windows: List[int] = Field(default_factory=list)


class Stage1BacktestRequest(BaseModel):
    batch_id: str = ""
    limit: int = Field(default=300, ge=1, le=5000)
    dry_run: bool = True


class RoundFilterPreviewRequest(BaseModel):
    sharpe_min: float = 1.1
    fitness_min: float = 0.8
    turnover_max: float = 0.75
    batch_id: str = ""
    independent_mode: bool = False
    include_reverse: bool = False
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    top_n: int = Field(default=100, ge=1, le=5000)
    max_per_pattern: int = Field(default=20, ge=1, le=1000)
    limit: int = Field(default=1000, ge=1, le=20000)


class RoundPromoteRequest(BaseModel):
    selected_ids: List[int] = Field(default_factory=list)
    strategy_options: Dict[str, Any] = Field(default_factory=dict)  # Supports profile_id (single) or profile_ids (list) for multi-strategy


class QueueGeneratedRequest(BaseModel):
    batch_id: str = ""
    limit: int = Field(default=80, ge=1, le=5000)
    mode: str = "single"


class QueueSelectedRequest(BaseModel):
    selected_ids: List[int] = Field(default_factory=list)
    mode: str = "single"


class RoundBacktestRequest(BaseModel):
    limit: int = Field(default=80, ge=1, le=5000)
    dry_run: bool = True


class ResultThresholdRequest(BaseModel):
    sharpe_min: float = 1.25
    fitness_min: float = 1.0
    turnover_max: float = 0.70
    source_status: str = "repair_needed"
    target_status: str = "check_ready"
    limit: int = Field(default=500, ge=1, le=10000)


class RepairBuildRequest(BaseModel):
    limit: int = Field(default=200, ge=1, le=5000)


class SubmissionChecksRunRequest(BaseModel):
    limit: int = Field(default=200, ge=1, le=2000)
    dry_run: bool = True


class QueueBumpRequest(BaseModel):
    candidate_ids: List[int] = Field(default_factory=list)


class BrainLoginRequest(BaseModel):
    username: str
    password: str
    verify_ssl: bool = True


class BrainSessionResponse(BaseModel):
    ready: bool
    message: str


class HealthResponse(BaseModel):
    status: str
    db_path: str


class SummaryResponse(BaseModel):
    templates: int
    alpha_candidates: int
    simulation_jobs: int
    backtest_results: int
    repair_queue: int
    submission_checks: int


class BatchesResponse(BaseModel):
    batches: List[str]


class BatchStatusResponse(BaseModel):
    batch_id: str
    round_no: int
    status_counts: Dict[str, int]


class TemplateSummary(BaseModel):
    template_id: str
    template_version: str
    pattern_id: str
    category: str


class DatasetSummary(BaseModel):
    dataset_id: str
    name_cn: str = ""
    field_count: int = 0
    type_dist: Dict[str, int] = Field(default_factory=dict)


class DatasetsResponse(BaseModel):
    count: int
    datasets: List[DatasetSummary]


class BacktestResultRow(BaseModel):
    candidate_id: int
    template_id: str
    pattern_id: str
    candidate_status: str
    round_no: int
    expression: str
    result_id: int
    brain_alpha_id: str = ""
    sharpe: Optional[float] = None
    fitness: Optional[float] = None
    turnover: Optional[float] = None
    margin: Optional[float] = None
    returns: Optional[float] = None
    drawdown: Optional[float] = None
    self_correlation: Optional[float] = None
    production_correlation: Optional[float] = None
    result_status: str
    dry_run: int = 0
    result_created_at: str


class CandidateRow(BaseModel):
    candidate_id: int
    expression: str
    template_id: str
    template_version: str
    pattern_id: str
    source_mode: str
    source_ref: str
    batch_id: str
    round_no: int
    promoted_from_round: int
    field_slots_json: Dict[str, Any]
    settings_json: Dict[str, Any]
    status: str
    reject_reason: str = ""
    parent_candidate_id: Optional[int] = None
    stage: str
    created_at: str
    updated_at: str


class RoundRunLogRow(BaseModel):
    run_id: int
    round_no: int
    action: str
    params_json: str
    result_json: str
    created_at: str


class DashboardOverviewResponse(BaseModel):
    summary: SummaryResponse
    status_counts: Dict[str, int]
    recent_batches: List[str]
    rejected_reasons: Dict[str, int]
    repair_reasons: Dict[str, int]


class DashboardStage1Response(BaseModel):
    batch_id: str
    round_no: int = 1
    total: int
    status_counts: Dict[str, int]
    candidates: List[Dict[str, Any]]


class DashboardJobsResponse(BaseModel):
    simulation_jobs: List[Dict[str, Any]]
    round_runs: List[RoundRunLogRow]


class DashboardRecentErrorsResponse(BaseModel):
    errors: List[Dict[str, Any]]
