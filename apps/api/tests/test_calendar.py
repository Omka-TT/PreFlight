"""Контент-план: свои пункты, чужой пункт и чужой проект — 404, проверка периода."""

import uuid

from fastapi.testclient import TestClient

from tests.conftest import AuthHeaders

USER_A = uuid.UUID("aaaaaaaa-0000-4000-8000-0000000000a1")
USER_B = uuid.UUID("bbbbbbbb-0000-4000-8000-0000000000b2")
IDEA = {"title": "Идея про ОРТ", "platform": "tiktok", "planned_date": "2026-12-03"}
RANGE = {"from": "2026-12-01", "to": "2026-12-31"}


def test_idea_lifecycle_and_ownership(client: TestClient, auth_headers: AuthHeaders) -> None:
    a, b = auth_headers(USER_A), auth_headers(USER_B)
    created = client.post("/api/v1/calendar", headers=a, json=IDEA)
    assert created.status_code == 201, created.text
    post_id = created.json()["id"]
    assert [
        i["id"] for i in client.get("/api/v1/calendar", headers=a, params=RANGE).json()["items"]
    ] == [post_id]
    assert client.get("/api/v1/calendar", headers=b, params=RANGE).json()["items"] == []
    assert (
        client.patch(
            f"/api/v1/calendar/{post_id}", headers=b, json={"status": "published"}
        ).status_code
        == 404
    )
    assert client.delete(f"/api/v1/calendar/{post_id}", headers=b).status_code == 404
    moved = client.patch(
        f"/api/v1/calendar/{post_id}",
        headers=a,
        json={"status": "published", "planned_date": "2026-12-05"},
    )
    assert moved.status_code == 200 and moved.json()["status"] == "published"
    assert client.delete(f"/api/v1/calendar/{post_id}", headers=a).status_code == 204


def test_foreign_project_empty_subject_and_long_range(
    client: TestClient, auth_headers: AuthHeaders
) -> None:
    a = auth_headers(USER_A)
    foreign = {**IDEA, "title": "", "project_id": str(uuid.uuid4())}
    assert client.post("/api/v1/calendar", headers=a, json=foreign).status_code == 404
    assert (
        client.post("/api/v1/calendar", headers=a, json={**IDEA, "title": " "}).status_code == 422
    )
    long = {"from": "2026-01-01", "to": "2026-12-31"}
    assert client.get("/api/v1/calendar", headers=a, params=long).status_code == 422


def test_too_many_posts_is_409_and_message_follows_language(
    client: TestClient, auth_headers: AuthHeaders, monkeypatch: object
) -> None:
    from app.services import calendar as calendar_service

    monkeypatch.setattr(calendar_service, "MAX_POSTS", 1)  # type: ignore[attr-defined]
    a = auth_headers(USER_A)
    assert client.post("/api/v1/calendar", headers=a, json=IDEA).status_code == 201
    second = client.post("/api/v1/calendar", headers={**a, "Accept-Language": "en"}, json=IDEA)
    assert second.status_code == 409
    assert second.json()["detail"].startswith("There are too many calendar entries")
