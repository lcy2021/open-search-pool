from fastapi import FastAPI

from app.admin import ApiKeyAdmin, ApiKeyRecord, mount_admin
from app.config import settings


def test_admin_dashboard_is_disabled_without_credentials(monkeypatch):
    monkeypatch.setattr(settings, "admin_username", "")
    monkeypatch.setattr(settings, "admin_password", "")
    monkeypatch.setattr(settings, "admin_secret_key", "")

    assert mount_admin(FastAPI()) is None


def test_provider_secret_is_not_exposed_in_admin_view():
    assert ApiKeyRecord.key_value not in ApiKeyAdmin.column_list
    assert ApiKeyRecord.key_value not in ApiKeyAdmin.form_columns
