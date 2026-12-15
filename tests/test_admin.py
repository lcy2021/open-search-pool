from fastapi import FastAPI

from app.admin import ApiKeyAdmin, ApiKeyRecord, mount_admin
from app.config import settings


def test_admin_dashboard_is_disabled_without_credentials(monkeypatch):
    monkeypatch.setattr(settings, "admin_username", "")
    monkeypatch.setattr(settings, "admin_password", "")
    monkeypatch.setattr(settings, "admin_secret_key", "")

    assert mount_admin(FastAPI()) is None


def test_provider_secret_is_not_exposed_in_admin_view():
    assert all(column.key != "key_value" for column in ApiKeyAdmin.column_list)
    assert all(column.key != "key_value" for column in ApiKeyAdmin.form_columns)
    assert all(column.key != "key_value" for column in ApiKeyAdmin.column_details_list)
    assert all(column.key != "key_value" for column in ApiKeyAdmin.column_export_list)
