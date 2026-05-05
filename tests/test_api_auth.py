from __future__ import annotations

from backend.api.main import app
from backend.api.deps import get_context
from backend.brain_api import BrainAPIClient
from tests.test_api import _client, _context


def test_brain_status_default_not_ready(tmp_path):
    ctx = _context(tmp_path)
    client = _client(ctx)
    try:
        resp = client.get("/auth/brain/status")
        assert resp.status_code == 200
        assert resp.json()["ready"] is False
    finally:
        app.dependency_overrides.clear()


def test_brain_login_success_fake(monkeypatch, tmp_path):
    ctx = _context(tmp_path)
    client = _client(ctx)

    def fake_login(self):
        self.session = object()
        return True

    monkeypatch.setattr(BrainAPIClient, "login", fake_login)
    try:
        resp = client.post(
            "/auth/brain/login",
            json={"username": "user", "password": "secret", "verify_ssl": True},
        )
        assert resp.status_code == 200
        assert resp.json() == {"ready": True, "message": "BRAIN session ready"}
        assert ctx.brain_client.is_ready()
        assert ctx.pipeline.brain_client.is_ready()
    finally:
        app.dependency_overrides.clear()


def test_brain_login_failure_fake(monkeypatch, tmp_path):
    ctx = _context(tmp_path)
    client = _client(ctx)

    def fake_login(self):
        return False

    monkeypatch.setattr(BrainAPIClient, "login", fake_login)
    try:
        resp = client.post(
            "/auth/brain/login",
            json={"username": "user", "password": "secret", "verify_ssl": True},
        )
        assert resp.status_code == 401
        assert resp.json()["detail"]["error_code"] == "BRAIN_LOGIN_FAILED"
        assert not ctx.brain_client.is_ready()
    finally:
        app.dependency_overrides.clear()


def test_brain_logout_clears_session(monkeypatch, tmp_path):
    ctx = _context(tmp_path)
    client = _client(ctx)
    ctx.brain_client.session = object()
    ctx.pipeline.brain_client = ctx.brain_client
    ctx.pipeline._sync_service_clients()
    try:
        resp = client.post("/auth/brain/logout")
        assert resp.status_code == 200
        assert resp.json() == {"ready": False, "message": "BRAIN session cleared"}
        assert not ctx.brain_client.is_ready()
        assert not ctx.pipeline.brain_client.is_ready()
    finally:
        app.dependency_overrides.clear()
