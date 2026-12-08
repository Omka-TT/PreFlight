"""Загрузка и регистрация проектов: лимиты, проверка файла, владелец."""

import datetime as dt
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.plans import get_plans
from app.core.processing_config import get_processing_config
from app.db.models import FeatureInterest, FreeAllowance, Project, Report, Video
from app.services.cleanup import run_cleanup
from app.services.covers import cover_path_for
from app.services.entitlements import email_hash
from app.services.uploads import normalize_youtube_url, storage_path_for
from tests.conftest import AuthHeaders, FakeStorage, grant_pro

USER_A = uuid.uuid4()
USER_B = uuid.uuid4()
MB = 1024 * 1024


def _now() -> dt.datetime:
    return dt.datetime(2026, 11, 26, 12, 0, tzinfo=dt.UTC)


def _sign_body(**overrides: object) -> dict[str, object]:
    body: dict[str, object] = {
        "mode": "review",
        "filename": "clip.mp4",
        "size_bytes": 10 * MB,
        "content_type": "video/mp4",
    }
    body.update(overrides)
    return body


def _project_body(upload_id: uuid.UUID | str, **overrides: object) -> dict[str, object]:
    body: dict[str, object] = {
        "mode": "review",
        "source": {"type": "upload", "upload_id": str(upload_id), "filename": "Мой ролик.mp4"},
    }
    body.update(overrides)
    return body


def _youtube_body(**source_overrides: object) -> dict[str, object]:
    source: dict[str, object] = {
        "type": "youtube",
        "url": "https://www.youtube.com/watch?v=abc123",
        "rights_confirmed": True,
    }
    source.update(source_overrides)
    return {"mode": "clipping", "source": source}


def _upload(storage: FakeStorage, user_id: uuid.UUID, size_bytes: int = 10 * MB) -> uuid.UUID:
    """Имитирует файл, который пользователь уже загрузил по подписанной ссылке."""
    upload_id = uuid.uuid4()
    storage.put(storage_path_for(user_id, upload_id), size_bytes)
    return upload_id


# ---------- POST /uploads/sign ----------


def test_sign_returns_url_for_path_inside_own_folder(
    client: TestClient, storage: FakeStorage, auth_headers: AuthHeaders
) -> None:
    response = client.post("/api/v1/uploads/sign", json=_sign_body(), headers=auth_headers(USER_A))

    assert response.status_code == 200
    body = response.json()
    assert "token=" in body["upload_url"]
    assert storage.signed_paths == [f"{USER_A}/{body['upload_id']}/source"]


def test_sign_rejects_too_large_file_with_limit_in_message(
    client: TestClient, storage: FakeStorage, auth_headers: AuthHeaders
) -> None:
    max_mb = get_plans().upload.max_file_mb("review")

    response = client.post(
        "/api/v1/uploads/sign",
        json=_sign_body(size_bytes=(max_mb + 1) * MB),
        headers=auth_headers(USER_A),
    )

    assert response.status_code == 413
    assert f"{max_mb} МБ" in response.json()["detail"]
    assert storage.signed_paths == []


@pytest.mark.parametrize(
    "overrides",
    [
        {"content_type": "video/x-msvideo", "filename": "clip.avi"},
        {"content_type": "video/mp4", "filename": "clip.exe"},
        {"content_type": "application/pdf", "filename": "clip.mp4"},
    ],
)
def test_sign_rejects_unsupported_file_type(
    client: TestClient, auth_headers: AuthHeaders, overrides: dict[str, object]
) -> None:
    response = client.post(
        "/api/v1/uploads/sign", json=_sign_body(**overrides), headers=auth_headers(USER_A)
    )

    assert response.status_code == 415
    assert "MP4" in response.json()["detail"]


def test_sign_rejects_when_no_checks_are_left(
    client: TestClient, db: Session, storage: FakeStorage, auth_headers: AuthHeaders
) -> None:
    total = get_plans().billing.free.reviews_lifetime
    db.add(
        FreeAllowance(email_hash=email_hash(f"{USER_A.hex[:8]}@example.com"), reviews_used=total)
    )
    db.commit()

    response = client.post("/api/v1/uploads/sign", json=_sign_body(), headers=auth_headers(USER_A))

    assert response.status_code == 402
    assert "Оплати доступ" in response.json()["detail"]
    assert storage.signed_paths == []


def test_sign_requires_token(client: TestClient) -> None:
    assert client.post("/api/v1/uploads/sign", json=_sign_body()).status_code == 401


# ---------- POST /projects (файл) ----------


def test_project_is_created_from_uploaded_file(
    client: TestClient, db: Session, storage: FakeStorage, auth_headers: AuthHeaders
) -> None:
    upload_id = _upload(storage, USER_A, size_bytes=12 * MB)

    response = client.post(
        "/api/v1/projects",
        json=_project_body(upload_id, options={"language": "ru"}),
        headers=auth_headers(USER_A),
    )

    assert response.status_code == 201
    body = response.json()
    assert body["title"] == "Мой ролик"
    assert body["status"] == "uploaded"
    video = db.scalars(select(Video)).one()
    assert video.user_id == USER_A
    assert video.storage_path == storage_path_for(USER_A, upload_id)
    assert video.size_bytes == 12 * MB
    project = db.get(Project, uuid.UUID(body["id"]))
    assert project is not None
    assert project.options["language"] == "ru"


def test_user_cannot_register_file_uploaded_by_another_user(
    client: TestClient, db: Session, storage: FakeStorage, auth_headers: AuthHeaders
) -> None:
    """A знает upload_id пользователя B, но путь строится из user_id токена A."""
    foreign_upload_id = _upload(storage, USER_B)

    response = client.post(
        "/api/v1/projects", json=_project_body(foreign_upload_id), headers=auth_headers(USER_A)
    )

    assert response.status_code == 409
    assert db.scalars(select(Project)).all() == []
    assert storage.deleted_paths == []
    assert storage_path_for(USER_B, foreign_upload_id) in storage.objects


def test_project_is_rejected_when_file_was_not_uploaded(
    client: TestClient, db: Session, auth_headers: AuthHeaders
) -> None:
    response = client.post(
        "/api/v1/projects", json=_project_body(uuid.uuid4()), headers=auth_headers(USER_A)
    )

    assert response.status_code == 409
    assert db.scalars(select(Project)).all() == []


def test_real_file_size_is_checked_and_oversized_file_is_removed(
    client: TestClient, db: Session, storage: FakeStorage, auth_headers: AuthHeaders
) -> None:
    """Клиент мог назвать при подписи маленький размер, а загрузить большой файл."""
    max_mb = get_plans().upload.max_file_mb("review")
    upload_id = _upload(storage, USER_A, size_bytes=(max_mb + 5) * MB)

    response = client.post(
        "/api/v1/projects", json=_project_body(upload_id), headers=auth_headers(USER_A)
    )

    assert response.status_code == 413
    assert f"{max_mb} МБ" in response.json()["detail"]
    assert storage.deleted_paths == [storage_path_for(USER_A, upload_id)]
    assert db.scalars(select(Project)).all() == []


def test_same_upload_cannot_be_registered_twice(
    client: TestClient, db: Session, storage: FakeStorage, auth_headers: AuthHeaders
) -> None:
    upload_id = _upload(storage, USER_A)
    headers = auth_headers(USER_A)

    first = client.post("/api/v1/projects", json=_project_body(upload_id), headers=headers)
    second = client.post("/api/v1/projects", json=_project_body(upload_id), headers=headers)

    assert first.status_code == 201
    assert second.status_code == 409
    assert len(db.scalars(select(Project)).all()) == 1


def test_invalid_range_option_is_rejected(
    client: TestClient, storage: FakeStorage, auth_headers: AuthHeaders
) -> None:
    upload_id = _upload(storage, USER_A)

    response = client.post(
        "/api/v1/projects",
        json=_project_body(upload_id, options={"range_start_sec": 30, "range_end_sec": 10}),
        headers=auth_headers(USER_A),
    )

    assert response.status_code == 422


# ---------- POST /projects (ссылка YouTube) ----------


def test_project_is_created_from_youtube_link(
    client: TestClient, db: Session, auth_headers: AuthHeaders
) -> None:
    response = client.post("/api/v1/projects", json=_youtube_body(), headers=auth_headers(USER_A))

    assert response.status_code == 201
    body = response.json()
    assert body["source_type"] == "youtube"
    assert body["status"] == "pending_download"
    project = db.get(Project, uuid.UUID(body["id"]))
    assert project is not None
    assert project.rights_confirmed_at is not None
    assert db.scalars(select(Video)).all() == []


def test_youtube_link_requires_rights_confirmation(
    client: TestClient, db: Session, auth_headers: AuthHeaders
) -> None:
    response = client.post(
        "/api/v1/projects",
        json=_youtube_body(rights_confirmed=False),
        headers=auth_headers(USER_A),
    )

    assert response.status_code == 422
    assert "права" in response.json()["detail"]
    assert db.scalars(select(Project)).all() == []


def test_non_youtube_link_is_rejected(client: TestClient, auth_headers: AuthHeaders) -> None:
    response = client.post(
        "/api/v1/projects",
        json=_youtube_body(url="https://example.com/watch?v=abc123"),
        headers=auth_headers(USER_A),
    )

    assert response.status_code == 422


def test_youtube_link_is_only_for_clipping_mode(
    client: TestClient, auth_headers: AuthHeaders
) -> None:
    body = _youtube_body()
    body["mode"] = "review"

    response = client.post("/api/v1/projects", json=body, headers=auth_headers(USER_A))

    assert response.status_code == 422


@pytest.mark.parametrize(
    ("url", "is_valid"),
    [
        ("https://www.youtube.com/watch?v=abc123", True),
        ("https://youtu.be/abc123", True),
        ("https://m.youtube.com/shorts/abc123", True),
        ("https://www.youtube.com/watch", False),
        ("https://youtu.be/", False),
        ("https://youtube.com.evil.example/watch?v=abc123", False),
        ("javascript:alert(1)", False),
        ("ftp://youtube.com/watch?v=abc123", False),
    ],
)
def test_youtube_url_validation(url: str, is_valid: bool) -> None:
    assert (normalize_youtube_url(url) is not None) is is_valid


# ---------- DELETE /projects/{id} и поиск ----------


def _existing_project(db: Session, storage: FakeStorage, user_id: uuid.UUID, title: str) -> Project:
    upload_id = _upload(storage, user_id)
    project = Project(
        user_id=user_id, mode="review", source_type="upload", title=title, status="uploaded"
    )
    db.add(project)
    db.flush()
    db.add(
        Video(
            project_id=project.id,
            user_id=user_id,
            storage_path=storage_path_for(user_id, upload_id),
            status="uploaded",
        )
    )
    db.commit()
    return project


def test_user_cannot_delete_project_of_another_user(
    client: TestClient, db: Session, storage: FakeStorage, auth_headers: AuthHeaders
) -> None:
    foreign = _existing_project(db, storage, USER_B, "Проект B")

    response = client.delete(f"/api/v1/projects/{foreign.id}", headers=auth_headers(USER_A))

    assert response.status_code == 404
    assert storage.deleted_paths == []
    db.expire_all()
    remaining = db.get(Project, foreign.id)
    assert remaining is not None
    assert remaining.deleted_at is None


def test_owner_deletes_project_and_its_file(
    client: TestClient, db: Session, storage: FakeStorage, auth_headers: AuthHeaders
) -> None:
    project = _existing_project(db, storage, USER_A, "Проект A")
    headers = auth_headers(USER_A)

    response = client.delete(f"/api/v1/projects/{project.id}", headers=headers)

    assert response.status_code == 204
    assert len(storage.deleted_paths) == 1
    assert storage.objects == {}
    assert client.get(f"/api/v1/projects/{project.id}", headers=headers).status_code == 404
    db.expire_all()
    video = db.scalars(select(Video)).one()
    assert video.storage_path is None
    assert video.deleted_at is not None


def _cover(db: Session, covers: FakeStorage, project: Project, version: int) -> Video:
    """Ещё одна версия проекта с обложкой в бакете covers."""
    video = Video(
        project_id=project.id, user_id=project.user_id, status="reviewed", version_number=version
    )
    db.add(video)
    db.flush()
    video.cover_path = cover_path_for(project.user_id, project.id, video.id)
    covers.upload_bytes(video.cover_path, b"\xff\xd8jpeg", "image/jpeg")
    db.commit()
    return video


def test_deleting_project_removes_covers_of_all_versions(
    client: TestClient,
    db: Session,
    storage: FakeStorage,
    covers: FakeStorage,
    auth_headers: AuthHeaders,
) -> None:
    project = _existing_project(db, storage, USER_A, "Проект A")
    for version in (2, 3):
        _cover(db, covers, project, version)
    foreign = _existing_project(db, storage, USER_B, "Проект B")
    foreign_cover = _cover(db, covers, foreign, 2)

    response = client.delete(f"/api/v1/projects/{project.id}", headers=auth_headers(USER_A))

    assert response.status_code == 204
    # Обе обложки проекта удалены одним запросом, обложка чужого проекта на месте.
    assert set(covers.objects) == {foreign_cover.cover_path}
    db.expire_all()
    own = db.scalars(select(Video).where(Video.project_id == project.id)).all()
    assert [video.cover_path for video in own] == [None, None, None]


def test_covers_of_deleted_project_are_removed_later_if_storage_was_down(
    client: TestClient,
    db: Session,
    storage: FakeStorage,
    covers: FakeStorage,
    auth_headers: AuthHeaders,
) -> None:
    project = _existing_project(db, storage, USER_A, "Проект A")
    _cover(db, covers, project, 2)
    covers.fail_delete = True

    assert (
        client.delete(f"/api/v1/projects/{project.id}", headers=auth_headers(USER_A)).status_code
        == 204
    )
    db.expire_all()
    assert db.scalars(select(Video).where(Video.cover_path.is_not(None))).one() is not None

    covers.fail_delete = False
    result = run_cleanup(
        db, storage, get_processing_config().retention, orphan_finder=None, now=_now, covers=covers
    )

    assert result.covers == 1
    assert covers.objects == {}
    db.expire_all()
    assert db.scalars(select(Video).where(Video.cover_path.is_not(None))).all() == []


def test_project_list_has_score_verdict_and_signed_cover(
    client: TestClient,
    db: Session,
    storage: FakeStorage,
    covers: FakeStorage,
    auth_headers: AuthHeaders,
) -> None:
    project = _existing_project(db, storage, USER_A, "С отчётом")
    video = _cover(db, covers, project, 2)
    db.add(Report(video_id=video.id, user_id=USER_A, score=81, verdict="medium", report={}))
    _existing_project(db, storage, USER_A, "Без проверки")
    foreign = _existing_project(db, storage, USER_B, "Чужой")
    _cover(db, covers, foreign, 2)
    db.commit()

    response = client.get("/api/v1/projects", headers=auth_headers(USER_A))

    assert response.status_code == 200
    items = {item["title"]: item for item in response.json()["items"]}
    assert set(items) == {"С отчётом", "Без проверки"}
    checked = items["С отчётом"]
    assert (checked["score"], checked["verdict"]) == (81, "medium")
    assert checked["checked_at"] is not None
    assert checked["cover_url"].startswith("https://storage.test/object/sign/covers/")
    empty = items["Без проверки"]
    assert (empty["score"], empty["verdict"], empty["cover_url"]) == (None, None, None)
    # Ссылки подписаны одним запросом и только на свои обложки.
    assert covers.sign_batches == [[video.cover_path]]


def test_feature_interest_is_counted_once_per_user(
    client: TestClient, db: Session, auth_headers: AuthHeaders
) -> None:
    headers = auth_headers(USER_A)
    assert client.get("/api/v1/me/interest", headers=headers).json() == {"features": []}

    for _ in range(2):
        response = client.post("/api/v1/me/interest", headers=headers, json={"feature": "brand"})
        assert response.status_code == 200
        assert response.json() == {"features": ["brand"]}
    assert (
        client.post("/api/v1/me/interest", headers=headers, json={"feature": "unknown"}).status_code
        == 422
    )

    other = client.get("/api/v1/me/interest", headers=auth_headers(USER_B)).json()
    assert other == {"features": []}
    assert len(db.scalars(select(FeatureInterest)).all()) == 1


def test_project_is_deleted_even_if_storage_is_down(
    client: TestClient, db: Session, storage: FakeStorage, auth_headers: AuthHeaders
) -> None:
    project = _existing_project(db, storage, USER_A, "Проект A")
    storage.fail_delete = True

    response = client.delete(f"/api/v1/projects/{project.id}", headers=auth_headers(USER_A))

    assert response.status_code == 204
    db.expire_all()
    video = db.scalars(select(Video)).one()
    # Путь сохранён, чтобы файл можно было доудалить позже.
    assert video.storage_path is not None
    assert video.deleted_at is not None


def test_search_filters_own_projects_by_title(
    client: TestClient, db: Session, storage: FakeStorage, auth_headers: AuthHeaders
) -> None:
    _existing_project(db, storage, USER_A, "Podcast episode")
    _existing_project(db, storage, USER_A, "Tutorial 100%")
    _existing_project(db, storage, USER_B, "Podcast of user B")

    found = client.get("/api/v1/projects", params={"q": "podcast"}, headers=auth_headers(USER_A))
    literal = client.get("/api/v1/projects", params={"q": "%"}, headers=auth_headers(USER_A))

    assert [item["title"] for item in found.json()["items"]] == ["Podcast episode"]
    assert [item["title"] for item in literal.json()["items"]] == ["Tutorial 100%"]


def test_me_reports_effective_upload_limits(client: TestClient, auth_headers: AuthHeaders) -> None:
    response = client.get("/api/v1/me", headers=auth_headers(USER_A))

    limits = response.json()["upload_limits"]
    plans = get_plans()
    # Без оплаты — бесплатный лимит файла, с подсказкой платного.
    assert limits["review_max_file_mb"] == plans.billing.free.max_file_mb
    assert limits["paid_max_file_mb"] == plans.upload.max_file_mb("review")
    assert "video/mp4" in limits["allowed_content_types"]


def test_free_file_limit_is_lower_and_paid_access_lifts_it(
    client: TestClient, db: Session, storage: FakeStorage, auth_headers: AuthHeaders
) -> None:
    plans = get_plans()
    free_mb = plans.billing.free.max_file_mb
    paid_mb = plans.upload.max_file_mb("review")
    assert free_mb < paid_mb
    body = _sign_body(size_bytes=(free_mb + 1) * MB)

    refused = client.post("/api/v1/uploads/sign", json=body, headers=auth_headers(USER_A))
    assert refused.status_code == 402
    assert f"до {free_mb} МБ" in refused.json()["detail"]
    assert f"до {paid_mb} МБ" in refused.json()["detail"]
    me = client.get("/api/v1/me", headers=auth_headers(USER_A)).json()["upload_limits"]
    assert me["review_max_file_mb"] == free_mb and me["paid_max_file_mb"] == paid_mb

    grant_pro(db, USER_A)
    signed = client.post("/api/v1/uploads/sign", json=body, headers=auth_headers(USER_A))
    assert signed.status_code == 200
    assert signed.json()["max_size_bytes"] == paid_mb * MB
    me = client.get("/api/v1/me", headers=auth_headers(USER_A)).json()["upload_limits"]
    assert me["review_max_file_mb"] == paid_mb


def test_real_size_over_free_limit_is_refused_for_free_user(
    client: TestClient, db: Session, storage: FakeStorage, auth_headers: AuthHeaders
) -> None:
    free_mb = get_plans().billing.free.max_file_mb
    upload_id = _upload(storage, USER_A, size_bytes=(free_mb + 3) * MB)

    response = client.post(
        "/api/v1/projects", json=_project_body(upload_id), headers=auth_headers(USER_A)
    )

    assert response.status_code == 402
    assert storage.deleted_paths == [storage_path_for(USER_A, upload_id)]
    assert db.scalars(select(Project)).all() == []
