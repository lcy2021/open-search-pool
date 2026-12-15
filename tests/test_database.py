from app.database import database_url


def test_postgresql_url_uses_psycopg3_driver(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(
        settings,
        "database_url",
        "postgresql://user:password@localhost:5432/search_pool",
    )

    url = database_url()
    assert url.drivername == "postgresql+psycopg"
    assert url.username == "user"
    assert url.password == "password"
