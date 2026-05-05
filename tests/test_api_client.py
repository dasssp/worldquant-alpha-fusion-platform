from __future__ import annotations

import sys
from pathlib import Path

import pytest
import requests

APP_DIR = Path(__file__).resolve().parents[1] / "apps" / "alpha_dashboard"
sys.path.insert(0, str(APP_DIR))

from api_client import AlphaFusionAPIClient, AlphaFusionAPIError  # noqa: E402


class FakeResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload
        self.text = str(payload)

    def json(self):
        return self._payload


def test_api_client_get_summary(monkeypatch):
    def fake_get(url, params, timeout):
        assert url == "http://api.test/summary"
        assert timeout == 10.0
        return FakeResponse(200, {"alpha_candidates": 1})

    monkeypatch.setattr(requests, "get", fake_get)
    client = AlphaFusionAPIClient(base_url="http://api.test")
    assert client.get_summary()["alpha_candidates"] == 1


def test_api_client_read_endpoints(monkeypatch):
    calls = []

    def fake_get(url, params, timeout):
        calls.append((url, params, timeout))
        if url.endswith("/candidates"):
            return FakeResponse(200, [{"candidate_id": 1}])
        if url.endswith("/repair/queue"):
            return FakeResponse(200, [{"repair_id": 1}])
        if url.endswith("/dashboard/jobs"):
            return FakeResponse(200, {"simulation_jobs": [], "round_runs": []})
        if url.endswith("/dashboard/recent-errors"):
            return FakeResponse(200, {"errors": [{"candidate_id": 2}]})
        raise AssertionError(url)

    monkeypatch.setattr(requests, "get", fake_get)
    client = AlphaFusionAPIClient(base_url="http://api.test")

    assert client.get_candidates(status="generated", batch_id="b1", limit=3) == [{"candidate_id": 1}]
    assert client.get_repair_queue(limit=4) == [{"repair_id": 1}]
    assert client.get_dashboard_jobs(limit=5)["simulation_jobs"] == []
    assert client.get_recent_errors(limit=6) == [{"candidate_id": 2}]
    assert calls[0][1] == {"status": "generated", "batch_id": "b1", "limit": 3}
    assert calls[1][1] == {"limit": 4}


def test_api_client_post_actions(monkeypatch):
    calls = []

    def fake_post(url, json, timeout):
        calls.append((url, json, timeout))
        return FakeResponse(200, {"ok": True})

    monkeypatch.setattr(requests, "post", fake_post)
    client = AlphaFusionAPIClient(base_url="http://api.test")

    assert client.stage1_prune("batch-1", 5, 100)["ok"] is True
    assert client.queue_round(2, 10)["ok"] is True
    assert client.run_submission_checks(20, True)["ok"] is True
    assert client.generate_report()["ok"] is True
    assert calls[0][0] == "http://api.test/rounds/stage1/prune"
    assert calls[0][1]["batch_id"] == "batch-1"
    assert calls[1][0] == "http://api.test/rounds/2/queue"
    assert calls[2][0] == "http://api.test/submission/checks/run"
    assert calls[3][0] == "http://api.test/reports/generate"


def test_api_client_connection_error(monkeypatch):
    def fake_get(url, params, timeout):
        raise requests.ConnectionError("no server")

    monkeypatch.setattr(requests, "get", fake_get)
    client = AlphaFusionAPIClient(base_url="http://api.test")
    with pytest.raises(AlphaFusionAPIError, match="FastAPI 不可用"):
        client.get_summary()
