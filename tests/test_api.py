from __future__ import annotations

from fastapi.testclient import TestClient

from backend.api.deps import AppContext, get_context
from backend.api.main import app
from backend.brain_api import BrainAPIClient
from backend.database import FusionDB
from backend.domain import statuses
from backend.pipeline import PipelineService
from backend.settings import AppPaths


def _registry():
    return {
        "datasets": {
            "toy": {
                "fields": [
                    {"id": "toy_alpha", "type": "MATRIX", "semantic_family": "toy_signal"},
                    {"id": "toy_beta", "type": "MATRIX", "semantic_family": "toy_signal"},
                ]
            }
        }
    }


def _template():
    return {
        "template_id": "toy_template_v1",
        "template_version": "1.0",
        "pattern_id": "TEST-API",
        "category": "test",
        "stage": "first_order",
        "field_slots": {
            "signal": {
                "dataset": "toy",
                "semantic_family": ["toy_signal"],
            }
        },
        "param_slots": {
            "operator": {"values": ["ts_rank", "ts_mean"]},
            "window": {"values": [5, 10]},
        },
        "structural_slots": {
            "wrapper": {"values": ["none"]},
            "group": {"values": ["industry"]},
        },
        "default_profile": "default",
        "settings_profiles": {
            "default": {
                "region": "USA",
                "universe": "TOP3000",
                "delay": 1,
                "decay": 4,
                "neutralization": "SUBINDUSTRY",
                "truncation": 0.08,
            }
        },
    }


def _context(tmp_path) -> AppContext:
    project_root = tmp_path
    paths = AppPaths(
        project_root=project_root,
        config_dir=project_root / "config",
        data_dir=project_root / "data",
        logs_dir=project_root / "logs",
        reports_dir=project_root / "reports",
        db_path=project_root / "data" / "api_test.db",
        dataset_registry_path=project_root / "config" / "dataset_registry.sample.json",
        template_catalog_path=project_root / "config" / "templates.json",
    )
    paths.data_dir.mkdir(parents=True, exist_ok=True)
    paths.config_dir.mkdir(parents=True, exist_ok=True)
    paths.logs_dir.mkdir(parents=True, exist_ok=True)
    paths.reports_dir.mkdir(parents=True, exist_ok=True)
    db = FusionDB(paths.db_path)
    db.init_schema()
    registry = _registry()
    brain_client = BrainAPIClient(credentials=None)
    pipeline = PipelineService(db=db, brain_client=brain_client, dataset_registry=registry)
    return AppContext(
        paths=paths,
        db=db,
        brain_client=brain_client,
        dataset_registry=registry,
        pipeline=pipeline,
        candidates=pipeline.candidate_repo,
        results=pipeline.result_repo,
        jobs=pipeline.job_repo,
    )


def _client(ctx: AppContext) -> TestClient:
    app.dependency_overrides[get_context] = lambda: ctx
    return TestClient(app)


def test_api_health(tmp_path):
    ctx = _context(tmp_path)
    client = _client(ctx)
    try:
        resp = client.get("/health")
        assert resp.status_code == 200
        assert resp.json()["status"] == "ok"
    finally:
        app.dependency_overrides.clear()


def test_api_summary(tmp_path):
    ctx = _context(tmp_path)
    client = _client(ctx)
    try:
        resp = client.get("/summary")
        assert resp.status_code == 200
        assert resp.json()["alpha_candidates"] == 0
    finally:
        app.dependency_overrides.clear()


def test_api_batches(tmp_path):
    ctx = _context(tmp_path)
    result = ctx.pipeline.generate_candidates(_template(), max_candidates=2)
    client = _client(ctx)
    try:
        resp = client.get("/batches")
        assert resp.status_code == 200
        assert result["batch_id"] in resp.json()["batches"]
    finally:
        app.dependency_overrides.clear()


def test_api_templates_and_datasets(tmp_path):
    ctx = _context(tmp_path)
    ctx.db.upsert_templates([_template()])
    client = _client(ctx)
    try:
        templates_resp = client.get("/templates")
        assert templates_resp.status_code == 200
        assert templates_resp.json()[0]["template_id"] == "toy_template_v1"

        datasets_resp = client.get("/datasets")
        assert datasets_resp.status_code == 200
        body = datasets_resp.json()
        assert body["count"] == 1
        assert body["datasets"][0]["dataset_id"] == "toy"
    finally:
        app.dependency_overrides.clear()


def test_api_results_recent_filters_and_round_logs(tmp_path):
    ctx = _context(tmp_path)
    result = ctx.pipeline.generate_candidates(_template(), max_candidates=4)
    ctx.pipeline.stage1_prune_candidates(batch_id=result["batch_id"], keep_per_field=2, scan_limit=20)
    ctx.pipeline.stage1_run_backtest(batch_id=result["batch_id"], limit=10, dry_run=True)
    ctx.jobs.insert_round_run_log(1, "test", {}, {"ok": True})
    client = _client(ctx)
    try:
        results_resp = client.get(f"/results/recent?round_no=1&batch_id={result['batch_id']}&limit=10")
        assert results_resp.status_code == 200
        assert len(results_resp.json()) == 2

        logs_resp = client.get("/rounds/logs")
        assert logs_resp.status_code == 200
        assert logs_resp.json()[0]["action"] == "test"
    finally:
        app.dependency_overrides.clear()


def test_api_dashboard_read_models(tmp_path):
    ctx = _context(tmp_path)
    result = ctx.pipeline.generate_candidates(_template(), max_candidates=4)
    ctx.pipeline.stage1_prune_candidates(batch_id=result["batch_id"], keep_per_field=2, scan_limit=20)
    client = _client(ctx)
    try:
        overview = client.get("/dashboard/overview")
        assert overview.status_code == 200
        assert overview.json()["summary"]["alpha_candidates"] == 4

        stage1 = client.get(f"/dashboard/stage1?batch_id={result['batch_id']}")
        assert stage1.status_code == 200
        assert stage1.json()["total"] == 4

        jobs = client.get("/dashboard/jobs")
        assert jobs.status_code == 200
        assert "simulation_jobs" in jobs.json()

        errors = client.get("/dashboard/recent-errors")
        assert errors.status_code == 200
        assert "errors" in errors.json()
    finally:
        app.dependency_overrides.clear()


def test_api_repair_queue(tmp_path):
    ctx = _context(tmp_path)
    result = ctx.pipeline.generate_candidates(_template(), max_candidates=1)
    rows = ctx.candidates.fetch_by_status_batch(statuses.GENERATED, batch_id=result["batch_id"], limit=1)
    ctx.db.insert_repair_item(rows[0]["candidate_id"], "LOW_SHARPE", ["increase_window"])
    client = _client(ctx)
    try:
        resp = client.get("/repair/queue")
        assert resp.status_code == 200
        body = resp.json()
        assert body[0]["reason"] == "LOW_SHARPE"
        assert body[0]["status"] == statuses.PENDING
    finally:
        app.dependency_overrides.clear()


def test_api_error_shape(tmp_path):
    ctx = _context(tmp_path)
    client = _client(ctx)
    try:
        resp = client.get("/batches/missing-batch/status")
        assert resp.status_code == 404
        assert resp.json()["detail"]["error_code"] == "BATCH_NOT_FOUND"
        assert "message" in resp.json()["detail"]
        assert "details" in resp.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_api_stage1_prune_dry_path(tmp_path):
    ctx = _context(tmp_path)
    result = ctx.pipeline.generate_candidates(_template(), max_candidates=8)
    client = _client(ctx)
    try:
        resp = client.post(
            "/rounds/stage1/prune",
            json={"batch_id": result["batch_id"], "keep_per_field": 1, "scan_limit": 20},
        )
        assert resp.status_code == 200
        assert resp.json()["pruned_kept"] == 2
        counts = ctx.candidates.status_counts_for_batch_round(result["batch_id"], round_no=1)
        assert counts[statuses.STAGE1_READY] == 2
    finally:
        app.dependency_overrides.clear()


def test_api_stage1_backtest_dry_path(tmp_path):
    ctx = _context(tmp_path)
    result = ctx.pipeline.generate_candidates(_template(), max_candidates=4)
    ctx.pipeline.stage1_prune_candidates(batch_id=result["batch_id"], keep_per_field=2, scan_limit=20)
    client = _client(ctx)
    try:
        resp = client.post(
            "/rounds/stage1/backtest",
            json={"batch_id": result["batch_id"], "limit": 10, "dry_run": True},
        )
        assert resp.status_code == 200
        assert resp.json()["processed"] == 2
        assert ctx.db.summary_counts()["backtest_results"] == 2
    finally:
        app.dependency_overrides.clear()


def test_api_http_action_contracts(tmp_path):
    ctx = _context(tmp_path)
    result = ctx.pipeline.generate_candidates(_template(), max_candidates=4)
    client = _client(ctx)
    try:
        prefilter = client.post(
            "/rounds/stage1/prefilter",
            json={
                "batch_id": result["batch_id"],
                "scan_limit": 20,
                "allowed_operators": ["ts_rank", "ts_mean"],
                "allowed_windows": [5, 10],
            },
        )
        assert prefilter.status_code == 200
        assert "prefilter_kept" in prefilter.json()

        prune = client.post(
            "/rounds/stage1/prune",
            json={"batch_id": result["batch_id"], "keep_per_field": 2, "scan_limit": 20},
        )
        assert prune.status_code == 200

        queue = client.post("/rounds/queue/generated", json={"batch_id": result["batch_id"], "limit": 2})
        assert queue.status_code == 200
        assert "queued" in queue.json()

        run = client.post("/rounds/backtest", json={"limit": 2, "dry_run": True})
        assert run.status_code == 200
        assert "processed" in run.json()

        thresholds = client.post(
            "/results/thresholds",
            json={
                "sharpe_min": 0.0,
                "fitness_min": 0.0,
                "turnover_max": 1.0,
                "source_status": statuses.REPAIR_NEEDED,
                "target_status": statuses.CHECK_READY,
                "limit": 50,
            },
        )
        assert thresholds.status_code == 200
        assert "updated_rows" in thresholds.json()

        repair = client.post("/repair/build", json={"limit": 10})
        assert repair.status_code == 200
        assert "queued_repairs" in repair.json()

        ranking = client.get("/submission/ranking")
        assert ranking.status_code == 200
        assert isinstance(ranking.json(), list)
    finally:
        app.dependency_overrides.clear()
