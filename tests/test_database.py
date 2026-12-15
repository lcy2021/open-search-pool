from app.database import _ConnectionAdapter, _ResultAdapter, _database_url


class FakeResult:
    rowcount = 1

    def mappings(self):
        return self

    def first(self):
        return {"id": 7}

    def all(self):
        return [{"id": 7}]


class FakeConnection:
    def __init__(self):
        self.statement = None
        self.parameters = None

    def exec_driver_sql(self, statement, parameters):
        self.statement = statement
        self.parameters = parameters
        return FakeResult()


def test_connection_adapter_keeps_values_out_of_sql_text():
    connection = FakeConnection()
    adapter = _ConnectionAdapter(connection)
    hostile_value = "'; DROP TABLE api_clients; --"

    result = adapter.execute(
        "SELECT id FROM api_clients WHERE name=%s",
        (hostile_value,),
    )

    assert connection.statement == "SELECT id FROM api_clients WHERE name=%s"
    assert connection.parameters == (hostile_value,)
    assert result.fetchone() == {"id": 7}


def test_result_adapter_supports_mapping_rows_and_rowcount():
    result = _ResultAdapter(FakeResult())

    assert result.fetchone() == {"id": 7}
    assert result.fetchall() == [{"id": 7}]
    assert result.rowcount == 1


def test_postgresql_url_uses_psycopg3_driver(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(
        settings,
        "database_url",
        "postgresql://user:password@localhost:5432/search_pool",
    )

    assert _database_url().drivername == "postgresql+psycopg"
