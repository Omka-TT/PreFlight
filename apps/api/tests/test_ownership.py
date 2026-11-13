"""Пользователь A не получает данные пользователя B через API.

Бэкенд ходит в БД напрямую и обходит RLS, поэтому эти тесты проверяют фильтр по владельцу.
"""

import datetime as dt
import uuid

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.models import Project
from tests.conftest import AuthHeaders
from tests.jwt_helpers import generate_key, make_token

USER_A = uuid.uuid4()
USER_B = uuid.uuid4()


def _add_project(
    db: Session, user_id: uuid.UUID, title: str, *, deleted: bool = False
) -> uuid.UUID:
    project = Project(
        user_id=user_id,
        mode="review",
        source_type="upload",
        title=title,
        deleted_at=dt.datetime.now(dt.UTC) if deleted else None,
    )
    db.add(project)
    db.commit()
    return project.id


def test_list_returns_only_own_projects(
    client: TestClient, db: Session, auth_headers: AuthHeaders
) -> None:
    own_id = _add_project(db, USER_A, "Проект A")
    _add_project(db, USER_B, "Проект B")

    response = client.get("/api/v1/projects", headers=auth_headers(USER_A))

    assert response.status_code == 200
    items = response.json()["items"]
    assert [item["id"] for item in items] == [str(own_id)]
    assert "Проект B" not in response.text


def test_foreign_project_is_not_found(
    client: TestClient, db: Session, auth_headers: AuthHeaders
) -> None:
    foreign_id = _add_project(db, USER_B, "Секретный проект B")

    response = client.get(f"/api/v1/projects/{foreign_id}", headers=auth_headers(USER_A))

    assert response.status_code == 404
    assert "Секретный проект B" not in response.text


def test_owner_can_read_own_project(
    client: TestClient, db: Session, auth_headers: AuthHeaders
) -> None:
    project_id = _add_project(db, USER_B, "Проект B")

    response = client.get(f"/api/v1/projects/{project_id}", headers=auth_headers(USER_B))

    assert response.status_code == 200
    assert response.json()["title"] == "Проект B"


def test_deleted_project_is_not_returned(
    client: TestClient, db: Session, auth_headers: AuthHeaders
) -> None:
    deleted_id = _add_project(db, USER_A, "Удалённый", deleted=True)

    by_id = client.get(f"/api/v1/projects/{deleted_id}", headers=auth_headers(USER_A))
    listing = client.get("/api/v1/projects", headers=auth_headers(USER_A))

    assert by_id.status_code == 404
    assert listing.json()["items"] == []


def test_me_returns_profile_of_token_owner(client: TestClient, auth_headers: AuthHeaders) -> None:
    response_a = client.get("/api/v1/me", headers=auth_headers(USER_A))
    response_b = client.get("/api/v1/me", headers=auth_headers(USER_B))

    assert response_a.status_code == 200
    assert response_a.json()["id"] == str(USER_A)
    assert response_b.json()["id"] == str(USER_B)
    assert response_a.json()["plan"] == "free"
    assert response_a.json()["usage"]["minutes_limit"] == 60
    assert response_a.json()["usage"]["minutes_used"] == 0


def test_requests_without_token_are_rejected(client: TestClient) -> None:
    for path in ("/api/v1/me", "/api/v1/projects", f"/api/v1/projects/{uuid.uuid4()}"):
        response = client.get(path)
        assert response.status_code == 401, path


def test_token_signed_with_foreign_key_is_rejected(client: TestClient) -> None:
    forged = make_token(generate_key(), USER_A)

    response = client.get("/api/v1/me", headers={"Authorization": f"Bearer {forged}"})

    assert response.status_code == 401
