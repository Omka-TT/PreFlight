"""Этап 7: версии, сравнение (порог шума, разные модели), результаты, личная точность,
публичные ссылки, журнал учёта, инструменты тренера. Владелец проверяется везде."""

import copy
import datetime as dt
import json
import uuid
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.rate_limit import RateLimiter
from app.db.models import AgentAction, Job, Project, Report, Result, UpsellEvent, UsageEvent, Video
from app.main import app
from app.routers.public import get_public_limiter
from app.services import jobs as jobs_service
from app.services.ai_prompts import RUBRIC_VERSION
from app.services.uploads import storage_path_for
from tests.agent_fakes import NOW, Turn, _call
from tests.conftest import AuthHeaders, FakeStorage, grant_pro
from tests.test_agent import _chat, _done, _events, _report_payload

USER_A = uuid.UUID("aaaaaaaa-0000-4000-8000-0000000000a1")
USER_B = uuid.UUID("bbbbbbbb-0000-4000-8000-0000000000b2")
SHA_1 = "a" * 64
SHA_2 = "b" * 64


@pytest.fixture(autouse=True)
def _clock() -> Any:
    app.dependency_overrides[jobs_service.get_clock] = lambda: lambda: NOW
    yield
    app.dependency_overrides.pop(jobs_service.get_clock, None)


def _payload(
    *, hook: int = 25, sound: int = 70, total: int = 58, advice: list[str] | None = None
) -> dict[str, Any]:
    payload = copy.deepcopy(_report_payload())
    payload["score"] = total
    for criterion in payload["criteria"]:
        if criterion["key"] == "hook":
            criterion["score"] = hook
        if criterion["key"] == "sound":
            criterion["score"] = sound
    if advice is not None:
        payload["advice"] = [item for item in payload["advice"] if item["id"] in advice]
    return payload


def _project(db: Session, user_id: uuid.UUID = USER_A, title: str = "Ролик") -> Project:
    project = Project(
        user_id=user_id,
        mode="review",
        source_type="upload",
        title=title,
        status="ready",
        options={},
    )
    db.add(project)
    db.flush()
    return project


def _version(
    db: Session,
    project: Project,
    number: int,
    payload: dict[str, Any] | None,
    *,
    model: str = "gemini-3.6-flash",
    sha: str | None = None,
    previous: Video | None = None,
) -> Video:
    video = Video(
        project_id=project.id,
        user_id=project.user_id,
        storage_path=f"{project.user_id}/{uuid.uuid4()}/source",
        status="reviewed" if payload else "uploaded",
        duration=Decimal("54.000"),
        version_number=number,
        version_of=previous.id if previous else None,
        content_sha256=sha,
    )
    db.add(video)
    db.flush()
    if payload is not None:
        db.add(
            Report(
                video_id=video.id,
                user_id=project.user_id,
                score=payload["score"],
                verdict="low",
                subscores={},
                model_versions={"gemini_model": model},
                report=payload,
                content_sha256=sha,
                rubric_version=RUBRIC_VERSION,
                scoring_version="scoring-2026-11-v3",
                language=None,
                created_at=NOW - dt.timedelta(hours=10 - number),
            )
        )
    db.commit()
    return video


def _get(
    client: TestClient,
    auth_headers: AuthHeaders,
    path: str,
    user: uuid.UUID = USER_A,
    **params: Any,
) -> Any:
    return client.get(f"/api/v1{path}", headers=auth_headers(user), params=params)


# ---------- Версии ----------


def test_new_version_links_previous_and_hints_free_check(
    client: TestClient, auth_headers: AuthHeaders, storage: FakeStorage, db: Session
) -> None:
    from app.core.scoring_config import get_scoring_config

    project = _project(db)
    first = _version(db, project, 1, _payload(), sha=SHA_1)
    report = db.scalars(select(Report)).one()
    report.scoring_version = get_scoring_config().version
    db.commit()
    upload_id = uuid.uuid4()
    storage.put(storage_path_for(USER_A, upload_id), 1000)

    response = client.post(
        f"/api/v1/projects/{project.id}/versions",
        headers=auth_headers(USER_A),
        json={"upload_id": str(upload_id), "filename": "v2.mp4", "declared_sha256": SHA_1},
    )

    assert response.status_code == 201, response.text
    items = response.json()["items"]
    assert [item["version_number"] for item in items] == [1, 2]
    second = db.scalars(select(Video).where(Video.version_number == 2)).one()
    assert second.version_of == first.id
    status = _get(client, auth_headers, f"/projects/{project.id}/status").json()
    assert status["version_number"] == 2
    assert status["first_check_free"] is True
    assert status["recheck"] is None


def test_version_upload_is_owner_only_and_blocked_while_checking(
    client: TestClient, auth_headers: AuthHeaders, storage: FakeStorage, db: Session
) -> None:
    project = _project(db)
    video = _version(db, project, 1, _payload())
    upload_id = uuid.uuid4()
    storage.put(storage_path_for(USER_B, upload_id), 1000)
    body = {"upload_id": str(upload_id), "filename": "v2.mp4"}

    foreign = client.post(
        f"/api/v1/projects/{project.id}/versions", headers=auth_headers(USER_B), json=body
    )
    assert foreign.status_code == 404

    db.add(
        Job(
            project_id=project.id,
            user_id=USER_A,
            video_id=video.id,
            step="queued",
            status="queued",
            progress=0,
        )
    )
    db.commit()
    storage.put(storage_path_for(USER_A, upload_id), 1000)
    busy = client.post(
        f"/api/v1/projects/{project.id}/versions", headers=auth_headers(USER_A), json=body
    )
    assert busy.status_code == 409


def test_report_of_selected_version_and_foreign_version_is_404(
    client: TestClient, auth_headers: AuthHeaders, db: Session
) -> None:
    project = _project(db)
    first = _version(db, project, 1, _payload(total=40))
    _version(db, project, 2, _payload(total=70), previous=first)
    other = _version(db, _project(db, title="Другой"), 1, _payload(total=99))

    latest = _get(client, auth_headers, f"/projects/{project.id}/report").json()
    old = _get(
        client, auth_headers, f"/projects/{project.id}/report", video_id=str(first.id)
    ).json()

    assert (latest["version_number"], latest["report"]["score"]) == (2, 70)
    assert (old["version_number"], old["report"]["score"]) == (1, 40)
    assert (
        _get(
            client, auth_headers, f"/projects/{project.id}/report", video_id=str(other.id)
        ).status_code
        == 404
    )
    assert _get(client, auth_headers, f"/projects/{project.id}/versions", USER_B).status_code == 404


# ---------- Сравнение ----------


def test_compare_uses_noise_threshold_and_tracks_advice(
    client: TestClient, auth_headers: AuthHeaders, db: Session
) -> None:
    project = _project(db)
    first = _version(db, project, 1, _payload(hook=25, sound=70, total=58))
    _version(
        db,
        project,
        2,
        _payload(hook=60, sound=74, total=60, advice=["measured-loudness"]),
        previous=first,
    )

    body = _get(client, auth_headers, f"/projects/{project.id}/compare").json()

    criteria = {item["key"]: item for item in body["criteria"]}
    assert criteria["hook"]["change"] == "up" and criteria["hook"]["delta"] == 35
    # +4 при пороге 5 — шум.
    assert criteria["sound"]["change"] == "same" and criteria["sound"]["threshold"] == 5
    # Итог +2 при пороге 3 — шум.
    assert body["total"]["change"] == "same"
    assert body["approximate"] is False
    assert [item["id"] for item in body["advice_gone"]] == ["ai-hook"]
    assert [item["id"] for item in body["advice_remaining"]] == ["measured-loudness"]
    assert body["advice_new"] == []
    assert body["disclaimer"].startswith("Диагностика")
    assert db.scalars(select(UpsellEvent)).all() == []


def test_compare_with_different_models_is_approximate_with_doubled_threshold(
    client: TestClient, auth_headers: AuthHeaders, db: Session
) -> None:
    project = _project(db)
    first = _version(
        db, project, 1, _payload(hook=25, sound=70, total=58), model="gemini-3.8-flash"
    )
    _version(
        db,
        project,
        2,
        _payload(hook=33, sound=70, total=63),
        model="gemini-3.6-flash",
        previous=first,
    )

    body = _get(client, auth_headers, f"/projects/{project.id}/compare").json()

    assert body["approximate"] is True
    assert any("разные модели" in reason for reason in body["approximate_reasons"])
    assert body["models"] == ["gemini-3.8-flash", "gemini-3.6-flash"]
    hook = next(item for item in body["criteria"] if item["key"] == "hook")
    # +8: на одной модели было бы улучшением (порог 5), на разных порог 10 — шум.
    assert hook["delta"] == 8 and hook["threshold"] == 10 and hook["change"] == "same"
    # Итог +5 при удвоенном пороге 6 — шум; подсказка «оценка выросла» не пишется.
    assert body["total"]["change"] == "same"
    assert db.scalars(select(UpsellEvent)).all() == []


def test_compare_same_model_growth_records_upsell_and_usage(
    client: TestClient, auth_headers: AuthHeaders, db: Session
) -> None:
    project = _project(db)
    first = _version(db, project, 1, _payload(total=50))
    _version(db, project, 2, _payload(total=70), previous=first)

    assert (
        _get(client, auth_headers, f"/projects/{project.id}/compare").json()["total"]["change"]
        == "up"
    )
    _get(client, auth_headers, f"/projects/{project.id}/compare")

    upsell = db.scalars(select(UpsellEvent)).all()
    assert [(item.kind, item.context) for item in upsell] == [("score_improved", {"delta": 20})]
    events = db.scalars(select(UsageEvent).where(UsageEvent.kind == "compare_versions")).all()
    # Повторное сравнение той же пары — одно событие; первое сравнение не засчитано.
    assert [(event.billed, event.plan) for event in events] == [(False, "free")]


def test_compare_needs_two_checked_versions_of_own_project(
    client: TestClient, auth_headers: AuthHeaders, db: Session
) -> None:
    project = _project(db)
    first = _version(db, project, 1, _payload())
    _version(db, project, 2, None, previous=first)

    assert _get(client, auth_headers, f"/projects/{project.id}/compare").status_code == 409
    assert _get(client, auth_headers, f"/projects/{project.id}/compare", USER_B).status_code == 404


# ---------- Результаты и личная точность ----------


def test_result_is_upserted_per_version_and_platform(
    client: TestClient, auth_headers: AuthHeaders, db: Session
) -> None:
    project = _project(db)
    _version(db, project, 1, _payload())
    path = f"/api/v1/projects/{project.id}/results"

    first = client.put(
        path, headers=auth_headers(USER_A), json={"platform": "tiktok", "views_48h": 1200}
    )
    again = client.put(
        path,
        headers=auth_headers(USER_A),
        json={"platform": "tiktok", "views_48h": 1500, "views_7d": 4000},
    )
    empty = client.put(path, headers=auth_headers(USER_A), json={"platform": "tiktok"})
    foreign = client.put(
        path, headers=auth_headers(USER_B), json={"platform": "tiktok", "views_48h": 1}
    )

    assert first.status_code == 200 and again.status_code == 200
    assert again.json()["id"] == first.json()["id"] and again.json()["views_7d"] == 4000
    assert again.json()["score"] == 58
    assert empty.status_code == 422 and foreign.status_code == 404
    listed = _get(client, auth_headers, f"/projects/{project.id}/results").json()["items"]
    assert len(listed) == 1
    deleted = client.delete(f"{path}/{first.json()['id']}", headers=auth_headers(USER_B))
    assert deleted.status_code == 404
    assert (
        client.delete(f"{path}/{first.json()['id']}", headers=auth_headers(USER_A)).status_code
        == 204
    )


def _with_result(
    db: Session, user_id: uuid.UUID, score: int, views: int, platform: str = "tiktok"
) -> None:
    project = _project(db, user_id)
    video = _version(db, project, 1, _payload(total=score))
    report = db.scalars(select(Report).where(Report.video_id == video.id)).one()
    db.add(
        Result(
            video_id=video.id,
            user_id=user_id,
            platform=platform,
            report_id=report.id,
            views_48h=views,
        )
    )
    db.commit()


def test_accuracy_says_too_little_data_without_numbers(
    client: TestClient, auth_headers: AuthHeaders, db: Session
) -> None:
    grant_pro(db, USER_A)
    for score, views in [(40, 100), (60, 300), (80, 900)]:
        _with_result(db, USER_A, score, views)

    body = _get(client, auth_headers, "/me/accuracy").json()

    assert body["enough_data"] is False
    assert body["matches"] is None
    assert body["summary"].startswith("Данных пока мало")
    assert all(item["matches"] is None for item in body["by_platform"])
    assert "половине" in body["baseline_note"]


def test_accuracy_uses_per_platform_medians_and_only_own_videos(
    client: TestClient, auth_headers: AuthHeaders, db: Session
) -> None:
    grant_pro(db, USER_A)
    # TikTok: 7 видео, медианы 50 и 500; видео (50, 500) на медиане не считается;
    # не совпадают (40, 600) и (90, 300) — итого 4 из 6.
    tiktok = [(20, 100), (30, 200), (40, 600), (50, 500), (70, 700), (80, 800), (90, 300)]
    for score, views in tiktok:
        _with_result(db, USER_A, score, views)
    # Shorts: 5 видео, просмотры в другом масштабе; медианы 60 и 50 000; 4 из 4.
    for score, views in [(40, 10_000), (50, 20_000), (60, 50_000), (70, 80_000), (80, 90_000)]:
        _with_result(db, USER_A, score, views, "youtube_shorts")
    # Чужие видео не влияют.
    for score, views in [(10, 1_000_000), (99, 1)]:
        _with_result(db, USER_B, score, views)

    body = _get(client, auth_headers, "/me/accuracy").json()

    platforms = {item["platform"]: item for item in body["by_platform"]}
    assert platforms["tiktok"] == {"platform": "tiktok", "videos": 6, "matches": 4}
    assert platforms["youtube_shorts"] == {"platform": "youtube_shorts", "videos": 4, "matches": 4}
    assert body["videos"] == 10 and body["matches"] == 8
    assert body["enough_data"] is True
    assert body["summary"] == "Из 10 видео оценка совпала в 8."


# ---------- Публичные ссылки ----------


def _share(
    client: TestClient, auth_headers: AuthHeaders, project: Project, days: int = 7
) -> dict[str, Any]:
    response = client.post(
        f"/api/v1/projects/{project.id}/shares", headers=auth_headers(USER_A), json={"days": days}
    )
    assert response.status_code == 201, response.text
    body: dict[str, Any] = response.json()
    return body


def test_public_link_shows_report_without_video_costs_or_models(
    client: TestClient, auth_headers: AuthHeaders, db: Session
) -> None:
    project = _project(db, title="Обзор")
    _version(db, project, 1, _payload())
    created = _share(client, auth_headers, project)
    token = created["token"]
    # Маркеры по ссылке — Pro-функция автора.
    assert client.get(f"/api/v1/public/reports/{token}").json()["markers_available"] is False
    assert client.get(f"/api/v1/public/reports/{token}/markers.csv").status_code == 402
    grant_pro(db, USER_A)

    public = client.get(f"/api/v1/public/reports/{token}")
    markers = client.get(f"/api/v1/public/reports/{token}/markers.csv")

    assert public.status_code == 200
    body = public.json()
    assert body["title"] == "Обзор" and body["markers_available"] is True
    assert body["report"]["usage"] is None and body["report"]["model_versions"] == {}
    assert "storage" not in json.dumps(body) and "token" not in body
    assert markers.status_code == 200 and markers.text.startswith("﻿Таймкод")
    share = db.scalars(select(Report)).one()
    assert share is not None
    assert db.execute(select(UsageEvent.kind)).scalars().all() == ["share_link"]
    listed = _get(client, auth_headers, f"/projects/{project.id}/shares").json()["items"]
    assert listed[0]["view_count"] == 2 and "token" not in listed[0]


def test_revoked_expired_wrong_and_deleted_links_are_404(
    client: TestClient, auth_headers: AuthHeaders, db: Session
) -> None:
    project = _project(db)
    _version(db, project, 1, _payload())
    revoked = _share(client, auth_headers, project)
    short = _share(client, auth_headers, project, days=1)
    deleted_project = _project(db, title="Удалим")
    _version(db, deleted_project, 1, _payload())
    gone = _share(client, auth_headers, deleted_project)

    assert (
        client.delete(
            f"/api/v1/projects/{project.id}/shares/{revoked['id']}", headers=auth_headers(USER_B)
        ).status_code
        == 404
    )
    assert (
        client.delete(
            f"/api/v1/projects/{project.id}/shares/{revoked['id']}", headers=auth_headers(USER_A)
        ).status_code
        == 204
    )
    assert (
        client.delete(
            f"/api/v1/projects/{deleted_project.id}", headers=auth_headers(USER_A)
        ).status_code
        == 204
    )
    app.dependency_overrides[jobs_service.get_clock] = lambda: lambda: NOW + dt.timedelta(days=2)

    for token in (revoked["token"], short["token"], gone["token"], "не-тот-токен"):
        response = client.get(f"/api/v1/public/reports/{token}")
        assert response.status_code == 404
        assert response.json()["detail"] == "Ссылка недействительна или срок её действия истёк"


def test_public_link_is_rate_limited(
    client: TestClient, auth_headers: AuthHeaders, db: Session
) -> None:
    project = _project(db)
    _version(db, project, 1, _payload())
    token = _share(client, auth_headers, project)["token"]
    limiter = RateLimiter(limit=2, window_sec=60)
    app.dependency_overrides[get_public_limiter] = lambda: limiter
    try:
        codes = [client.get(f"/api/v1/public/reports/{token}").status_code for _ in range(3)]
    finally:
        app.dependency_overrides.pop(get_public_limiter, None)
    assert codes == [200, 200, 429]


# ---------- Инструменты тренера ----------


def test_coach_compare_and_log_result_card(
    client: TestClient, auth_headers: AuthHeaders, db: Session, use_model: Any
) -> None:
    project = _project(db)
    first = _version(db, project, 1, _payload(total=50))
    _version(db, project, 2, _payload(total=70), previous=first)
    foreign = _project(db, USER_B)
    _version(db, foreign, 1, _payload())
    model = use_model(
        Turn(
            calls=(
                _call("compare_versions", project_id=str(project.id)),
                _call("compare_versions", project_id=str(foreign.id)),
                _call("log_result", project_id=str(project.id), platform="tiktok", views_48h=1200),
            )
        ),
        Turn(text="Итог вырос. Подтверди запись просмотров."),
    )

    events = _events(
        _chat(client, auth_headers, project_id=project.id, message="Сравни и запиши 1200 в тикток")
    )

    results = model.tool_results()
    assert results[0]["data"]["total"]["change"] == "up"
    assert results[1] == {"name": "compare_versions", "error": "Проект не найден"}
    assert results[2]["data"]["status"] == "waiting_for_user"
    cards = [event["action"] for event in events if event["type"] == "action"]
    assert cards[0]["kind"] == "log_result" and cards[0]["views_48h"] == 1200
    _done(events)
    assert db.scalars(select(Result)).all() == []

    confirm = client.post(
        f"/api/v1/agent/actions/{cards[0]['id']}/confirm", headers=auth_headers(USER_A)
    )
    again = client.post(
        f"/api/v1/agent/actions/{cards[0]['id']}/confirm", headers=auth_headers(USER_A)
    )

    assert confirm.status_code == 200 and again.status_code == 409
    saved = db.scalars(select(Result)).one()
    assert (saved.platform, saved.views_48h, saved.user_id) == ("tiktok", 1200, USER_A)
    assert db.scalars(select(AgentAction)).one().status == "confirmed"


def test_accuracy_needs_paid_access(
    client: TestClient, auth_headers: AuthHeaders, db: Session
) -> None:
    response = _get(client, auth_headers, "/me/accuracy")
    assert response.status_code == 402
    assert "Личная точность" in response.json()["detail"]


def test_first_compare_is_free_and_others_need_paid_access(
    client: TestClient, auth_headers: AuthHeaders, db: Session
) -> None:
    first = _project(db, title="Первый")
    for number in (1, 2):
        _version(db, first, number, _payload())
    second = _project(db, title="Второй")
    for number in (1, 2):
        _version(db, second, number, _payload())

    assert _get(client, auth_headers, f"/projects/{first.id}/compare").status_code == 200
    # Повторный просмотр того же сравнения — бесплатно.
    assert _get(client, auth_headers, f"/projects/{first.id}/compare").status_code == 200
    refused = _get(client, auth_headers, f"/projects/{second.id}/compare")
    assert refused.status_code == 402
    assert "Первое сравнение версий бесплатно" in refused.json()["detail"]
    grant_pro(db, USER_A)
    assert _get(client, auth_headers, f"/projects/{second.id}/compare").status_code == 200


def test_upsell_hint_is_shown_once_only_to_owner_and_not_to_paid_users(
    client: TestClient, auth_headers: AuthHeaders, db: Session
) -> None:
    hint = UpsellEvent(
        user_id=USER_A, kind="score_improved", dedupe_key="a:b", context={"delta": 7}
    )
    analytics = UpsellEvent(user_id=USER_A, kind="paywall")
    db.add_all([hint, analytics])
    db.commit()

    body = _get(client, auth_headers, "/me/upsell").json()["upsell"]
    assert body == {"id": str(hint.id), "kind": "score_improved", "delta": 7.0}
    assert _get(client, auth_headers, "/me/upsell", USER_B).json()["upsell"] is None
    # Чужую подсказку отметить нельзя.
    foreign = client.post(
        f"/api/v1/me/upsell/{hint.id}", json={"action": "shown"}, headers=auth_headers(USER_B)
    )
    assert foreign.status_code == 404
    shown = client.post(
        f"/api/v1/me/upsell/{hint.id}", json={"action": "shown"}, headers=auth_headers(USER_A)
    )
    assert shown.status_code == 204
    assert _get(client, auth_headers, "/me/upsell").json()["upsell"] is None

    other = UpsellEvent(user_id=USER_A, kind="first_report")
    db.add(other)
    db.commit()
    grant_pro(db, USER_A)
    assert _get(client, auth_headers, "/me/upsell").json()["upsell"] is None


def test_public_plans_come_from_config_without_login(client: TestClient) -> None:
    from app.core.plans import get_plans

    billing = get_plans().billing
    body = client.get("/api/v1/public/plans").json()
    assert body["price"] == billing.offer.price and body["currency"] == billing.offer.currency
    assert body["free_reviews"] == billing.free.reviews_lifetime
    assert body["paid_max_video_sec"] == billing.paid_max_video_sec
