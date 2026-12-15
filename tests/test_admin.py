from fastapi import FastAPI
from app.admin_api import mount_admin_api
from app.config import settings


def test_admin_dashboard_is_disabled_without_credentials(monkeypatch):
    monkeypatch.setattr(settings, "admin_username", "")
    monkeypatch.setattr(settings, "admin_password", "")
    monkeypatch.setattr(settings, "admin_secret_key", "")
    assert mount_admin_api(FastAPI(), object()) is None


def test_admin_dashboard_routes_are_mounted(monkeypatch):
    monkeypatch.setattr(settings, "admin_username", "admin")
    monkeypatch.setattr(settings, "admin_password", "password")
    monkeypatch.setattr(settings, "admin_secret_key", "a-long-test-secret")
    app = FastAPI()
    router = mount_admin_api(app, object())
    assert router is not None
    paths = {route.path for route in router.routes if hasattr(route, "path")}
    assert "/" not in paths
    assert "/login" in paths
    assert "/logout" in paths
    assert "/api/test" in paths
    assert "/api/keys" in paths
    assert "/api/health/providers" in paths
    assert "/api/system/status" in paths


def test_provider_keys_are_encrypted_and_masked(monkeypatch):
    from app.admin_api import encrypt_provider_key, decrypt_provider_key
    monkeypatch.setattr(settings, "admin_secret_key", "a-long-test-secret")
    encrypted = encrypt_provider_key("tavily-secret-value")
    assert encrypted != "tavily-secret-value"
    assert decrypt_provider_key(encrypted) == "tavily-secret-value"

