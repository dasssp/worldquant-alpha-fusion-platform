from backend.brain_api import BrainAPIClient
from backend.database import FusionDB
from backend.domain import statuses
from backend.pipeline import PipelineService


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
        "pattern_id": "TEST-01",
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


def _service(tmp_path):
    db = FusionDB(tmp_path / "alpha_fusion_test.db")
    db.init_schema()
    return db, PipelineService(db=db, brain_client=BrainAPIClient(credentials=None), dataset_registry=_registry())


def test_schema_init(tmp_path):
    db = FusionDB(tmp_path / "schema.db")
    db.init_schema()
    assert db.db_path.exists()


def test_generate_candidates_and_insert(tmp_path):
    _db, pipeline = _service(tmp_path)
    result = pipeline.generate_candidates(_template(), max_candidates=4)
    assert result["expanded"] == 4
    assert result["valid_inserted"] == 4
    assert result["rejected"] == 0


def test_duplicate_expression_not_inserted_twice(tmp_path):
    _db, pipeline = _service(tmp_path)
    first = pipeline.generate_candidates(_template(), max_candidates=2)
    second = pipeline.generate_candidates(_template(), max_candidates=2)
    assert first["valid_inserted"] == 2
    assert second["valid_inserted"] == 0
    assert second["valid_duplicated"] == 2


def test_stage1_prune_status_flow(tmp_path):
    db, pipeline = _service(tmp_path)
    result = pipeline.generate_candidates(_template(), max_candidates=8)
    out = pipeline.stage1_prune_candidates(batch_id=result["batch_id"], keep_per_field=1, scan_limit=20)
    counts = db.candidate_status_counts()
    assert out["scanned"] == 8
    assert counts[statuses.STAGE1_READY] == 2
    assert counts[statuses.STAGE1_PRUNED_OUT] == 6


def test_stage1_dry_run_backtest_status_flow(tmp_path):
    db, pipeline = _service(tmp_path)
    result = pipeline.generate_candidates(_template(), max_candidates=4)
    pipeline.stage1_prune_candidates(batch_id=result["batch_id"], keep_per_field=2, scan_limit=20)
    out = pipeline.stage1_run_backtest(batch_id=result["batch_id"], limit=10, dry_run=True)
    counts = db.candidate_status_counts()
    assert out["processed"] == 2
    assert counts[statuses.ROUND_DONE] == 2
    assert db.summary_counts()["backtest_results"] == 2


def test_batch_status_counts_query(tmp_path):
    _db, pipeline = _service(tmp_path)
    result = pipeline.generate_candidates(_template(), max_candidates=3)
    counts = pipeline.candidate_repo.status_counts_for_batch_round(result["batch_id"], round_no=1)
    assert counts == {statuses.GENERATED: 3}
