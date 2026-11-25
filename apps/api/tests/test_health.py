from fastapi.testclient import TestClient

from app import __version__
from app.main import app

client = TestClient(app)


def test_health_returns_ok() -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["version"] == __version__
    assert body["environment"] in {"development", "test", "production"}


def test_openapi_schema_is_served() -> None:
    response = client.get("/api/openapi.json")

    assert response.status_code == 200
    assert "/api/v1/health" in response.json()["paths"]


def test_api_answers_are_not_cached_and_preflight_is(client: TestClient) -> None:
    """Cache-Control ставит сервер: fetch(cache: "no-store") отключал кеш OPTIONS в браузере."""
    assert client.get("/api/v1/health").headers["cache-control"] == "no-store"

    preflight = client.options(
        "/api/v1/health",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    assert preflight.headers["access-control-max-age"] == "7200"
