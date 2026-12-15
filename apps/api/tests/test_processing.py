"""Очередь, воркер, кеш, минуты, очистка и отчёт (этап 5). Нужен ffmpeg в PATH.

Groq и Gemini подменены, хранилище в памяти, база — SQLite.
"""

import dataclasses
import datetime as dt
import uuid
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from app.core.ai_config import load_ai_config
from app.core.pipeline_config import load_pipeline_config
from app.core.plans import PlansConfig, get_plans
from app.core.processing_config import ProcessingConfig, load_processing_config
from app.core.scoring_config import load_scoring_config
from app.db.models import (
    AccessPeriod,
    FreeAllowance,
    Job,
    Report,
    Transcript,
    UsageCounter,
    Video,
)
from app.main import app
from app.schemas.review import Transcript as SpeechTranscript
from app.services import jobs as jobs_service
from app.services import reports as reports_service
from app.services.cleanup import run_cleanup
from app.services.covers import _brightness, extract_cover
from app.services.entitlements import email_hash
from app.services.external import ExternalServiceError, ServiceOverloadedError
from app.services.processing import ProcessingDeps
from app.services.profiles import billed_minutes, current_period
from app.services.review import ReviewDeps
from app.services.uploads import storage_path_for
from app.worker import Worker
from tests.conftest import AuthHeaders, FakeStorage, grant_pro
from tests.review_fakes import FakeTranscriber, FakeVideoModel, ai_payload, replies
from tests.video_factory import make_video

REPO_CONFIG_DIR = Path(__file__).resolve().parents[3] / "config"
USER_A = uuid.UUID("aaaaaaaa-0000-4000-8000-000000000001")
USER_B = uuid.UUID("bbbbbbbb-0000-4000-8000-000000000002")
START = dt.datetime(2026, 11, 19, 10, 0, tzinfo=dt.UTC)


class Clock:
    def __init__(self) -> None:
        self.moment = START

    def __call__(self) -> dt.datetime:
        return self.moment

    def advance(self, **delta: float) -> None:
        self.moment = self.moment + dt.timedelta(**delta)


class FailingTranscriber:
    def __init__(self, error: Exception) -> None:
        self.error = error
        self.calls = 0

    def transcribe(self, audio_path: Path, language: str | None) -> object:
        self.calls += 1
        raise self.error


@pytest.fixture(scope="module")
def clip(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return make_video(tmp_path_factory.mktemp("processing") / "clip.mp4")


@pytest.fixture
def processing_config() -> ProcessingConfig:
    return load_processing_config(REPO_CONFIG_DIR)


@pytest.fixture
def clock() -> Iterator[Clock]:
    """Одни часы для воркера и API: результат не зависит от даты запуска тестов."""
    value = Clock()
    app.dependency_overrides[jobs_service.get_clock] = lambda: value
    yield value
    app.dependency_overrides.pop(jobs_service.get_clock, None)


def _deps(
    storage: FakeStorage,
    clock: Clock,
    processing_config: ProcessingConfig,
    *,
    model: FakeVideoModel | None = None,
    transcriber: object | None = None,
    covers: FakeStorage | None = None,
) -> ProcessingDeps:
    # Пайплайн режима проверки считает склейки через PySceneDetect.
    pytest.importorskip("scenedetect")
    return ProcessingDeps(
        storage=storage,
        review_deps=ReviewDeps(
            transcriber=transcriber or FakeTranscriber([("привет", 0.2, 0.6)]),  # type: ignore[arg-type]
            whisper_model="whisper-test",
            video_model=model or FakeVideoModel(replies(ai_payload())),
        ),
        plans=get_plans(),
        pipeline_config=load_pipeline_config(REPO_CONFIG_DIR),
        ai_config=load_ai_config(REPO_CONFIG_DIR),
        scoring_config=load_scoring_config(REPO_CONFIG_DIR),
        processing_config=processing_config,
        now=clock,
        covers=covers,
    )


def _email(user_id: uuid.UUID) -> str:
    """Почта в тестовом токене (tests/conftest.py, auth_headers)."""
    return f"{user_id.hex[:8]}@example.com"


def _project(
    client: TestClient,
    auth_headers: AuthHeaders,
    storage: FakeStorage,
    clip: Path,
    user_id: uuid.UUID = USER_A,
    *,
    mode: str = "review",
) -> str:
    upload_id = uuid.uuid4()
    storage.put_file(storage_path_for(user_id, upload_id), clip)
    response = client.post(
        "/api/v1/projects",
        headers=auth_headers(user_id),
        json={
            "mode": mode,
            "options": {"language": "ru"},
            "source": {"type": "upload", "upload_id": str(upload_id), "filename": "ролик.mp4"},
        },
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def _start(client: TestClient, auth_headers: AuthHeaders, project_id: str) -> dict[str, object]:
    response = client.post(f"/api/v1/projects/{project_id}/review", headers=auth_headers(USER_A))
    assert response.status_code == 202, response.text
    body: dict[str, object] = response.json()
    return body


def _status(client: TestClient, auth_headers: AuthHeaders, project_id: str) -> dict[str, object]:
    response = client.get(f"/api/v1/projects/{project_id}/status", headers=auth_headers(USER_A))
    assert response.status_code == 200, response.text
    body: dict[str, object] = response.json()
    return body


def _job(status: dict[str, object]) -> dict[str, object]:
    job = status["job"]
    assert isinstance(job, dict)
    return job


# ---------- Кнопка «Проверить» и статус ----------


def test_review_is_queued_once_even_on_double_click(
    client: TestClient, auth_headers: AuthHeaders, storage: FakeStorage, clip: Path, db: Session
) -> None:
    project_id = _project(client, auth_headers, storage, clip)
    before = _status(client, auth_headers, project_id)
    assert before["job"] is None
    assert before["can_start"] is True

    first = _start(client, auth_headers, project_id)
    second = _start(client, auth_headers, project_id)

    assert _job(first)["id"] == _job(second)["id"]
    assert _job(first)["status"] == "queued"
    assert first["can_start"] is False
    assert first["project_status"] == "queued"
    assert len(db.scalars(select(Job)).all()) == 1
    # Оценка оставшегося времени есть, пока задача активна.
    eta = _job(first)["eta_sec"]
    assert isinstance(eta, int) and eta > 0


def test_other_user_cannot_start_or_see_review(
    client: TestClient, auth_headers: AuthHeaders, storage: FakeStorage, clip: Path
) -> None:
    project_id = _project(client, auth_headers, storage, clip)
    for method, path in (
        ("POST", "review"),
        ("GET", "status"),
        ("GET", "report"),
        ("GET", "playback"),
        ("GET", "report/markers.csv"),
    ):
        response = client.request(
            method, f"/api/v1/projects/{project_id}/{path}", headers=auth_headers(USER_B)
        )
        assert response.status_code == 404, (method, path)


def test_clipping_project_cannot_be_reviewed(
    client: TestClient, auth_headers: AuthHeaders, storage: FakeStorage, clip: Path
) -> None:
    project_id = _project(client, auth_headers, storage, clip, mode="clipping")
    response = client.post(f"/api/v1/projects/{project_id}/review", headers=auth_headers(USER_A))
    assert response.status_code == 409


def test_review_is_refused_when_free_checks_are_used_up(
    client: TestClient, auth_headers: AuthHeaders, storage: FakeStorage, clip: Path, db: Session
) -> None:
    project_id = _project(client, auth_headers, storage, clip)
    total = get_plans().billing.free.reviews_lifetime
    db.add(FreeAllowance(email_hash=email_hash(_email(USER_A)), reviews_used=total))
    db.commit()

    response = client.post(f"/api/v1/projects/{project_id}/review", headers=auth_headers(USER_A))

    assert response.status_code == 402
    assert "Бесплатные проверки закончились" in response.json()["detail"]


def test_queued_reviews_reserve_checks(
    client: TestClient, auth_headers: AuthHeaders, storage: FakeStorage, clip: Path, db: Session
) -> None:
    """Осталась одна проверка: второй проект не встанет в очередь, пока идёт первый."""
    total = get_plans().billing.free.reviews_lifetime
    db.add(FreeAllowance(email_hash=email_hash(_email(USER_A)), reviews_used=total - 1))
    db.commit()
    first = _project(client, auth_headers, storage, clip)
    second = _project(client, auth_headers, storage, clip)
    _start(client, auth_headers, first)

    response = client.post(f"/api/v1/projects/{second}/review", headers=auth_headers(USER_A))

    assert response.status_code == 402
    assert "Дождись окончания" in response.json()["detail"]


def _worker(session_factory: sessionmaker[Session], deps: ProcessingDeps) -> Worker:
    return Worker(session_factory, deps, sleep=lambda _sec: None)


def test_worker_builds_report_saves_words_and_charges_minutes(
    client: TestClient,
    auth_headers: AuthHeaders,
    storage: FakeStorage,
    clip: Path,
    session_factory: sessionmaker[Session],
    processing_config: ProcessingConfig,
    clock: Clock,
    db: Session,
) -> None:
    project_id = _project(client, auth_headers, storage, clip)
    _start(client, auth_headers, project_id)
    model = FakeVideoModel(replies(ai_payload()))
    deps = _deps(storage, clock, processing_config, model=model)

    assert _worker(session_factory, deps).run_once() is True

    status = _status(client, auth_headers, project_id)
    job = _job(status)
    assert job["status"] == "succeeded"
    assert job["progress"] == 100
    assert job["eta_sec"] is None
    assert status["project_status"] == "ready"
    assert status["report_id"] is not None
    assert status["can_start"] is True

    report = db.scalars(select(Report)).one()
    assert report.rubric_version is not None
    assert report.content_sha256 is not None and len(report.content_sha256) == 64
    assert report.report is not None and report.inputs is not None
    assert "artifacts" not in report.inputs["analysis"]
    assert report.inputs["language"] == "ru"
    assert len(model.opened) == 1

    words = db.scalars(select(Transcript)).one()
    assert words.user_id == USER_A
    assert words.words[0]["word"] == "привет"

    video = db.scalars(select(Video)).one()
    assert video.status == "reviewed"
    assert video.source_delete_after is not None
    delete_after = jobs_service._aware(video.source_delete_after)
    assert delete_after == START + dt.timedelta(hours=48)

    counter = db.get(UsageCounter, (USER_A, current_period(START.date())))
    assert counter is not None
    assert counter.minutes_used == billed_minutes(float(video.duration or 0))
    assert counter.minutes_used > 0

    # Время шагов попытки сохраняется в задаче; пользователю в статусе не отдаётся.
    stored = db.scalars(select(Job)).one()
    timings = stored.payload["timings"]
    names = {item["name"] for item in timings["steps"]}
    assert {"download", "hash", "probe", "analyze", "transcribe", "gemini", "save"} <= names
    assert {"analyze.frames", "analyze.cuts", "analyze.loudness"} <= names
    assert timings["attempt"] == 1
    assert timings["video_sec"] > 0
    assert timings["gemini_primary_model"] == "fake-model"
    assert "timings" not in str(job)


def test_report_endpoint_hides_internal_costs_and_has_disclaimer(
    client: TestClient,
    auth_headers: AuthHeaders,
    storage: FakeStorage,
    clip: Path,
    session_factory: sessionmaker[Session],
    processing_config: ProcessingConfig,
    clock: Clock,
) -> None:
    project_id = _project(client, auth_headers, storage, clip)
    _start(client, auth_headers, project_id)
    _worker(session_factory, _deps(storage, clock, processing_config)).run_once()

    response = client.get(f"/api/v1/projects/{project_id}/report", headers=auth_headers(USER_A))

    assert response.status_code == 200, response.text
    body = response.json()
    report = body["report"]
    assert report["usage"] is None
    assert report["disclaimer"] == "Диагностика на основе анализа видео. Не гарантирует результат"
    assert body["from_cache"] is False
    assert body["source_available"] is True
    assert all(item["id"] for item in report["advice"])

    playback = client.get(f"/api/v1/projects/{project_id}/playback", headers=auth_headers(USER_A))
    assert playback.status_code == 200
    assert "token=read" in playback.json()["url"]


def test_review_saves_cover_in_covers_bucket_also_from_cache(
    client: TestClient,
    auth_headers: AuthHeaders,
    storage: FakeStorage,
    covers: FakeStorage,
    clip: Path,
    session_factory: sessionmaker[Session],
    processing_config: ProcessingConfig,
    clock: Clock,
    db: Session,
) -> None:
    first = _project(client, auth_headers, storage, clip)
    _start(client, auth_headers, first)
    deps = _deps(storage, clock, processing_config, covers=covers)
    _worker(session_factory, deps).run_once()
    second = _project(client, auth_headers, storage, clip)
    _start(client, auth_headers, second)
    _worker(session_factory, deps).run_once()

    db.expire_all()
    videos = db.scalars(select(Video).order_by(Video.created_at)).all()
    assert len(videos) == 2
    for video in videos:
        assert video.cover_path == f"{USER_A}/{video.project_id}/{video.id}.jpg"
        data = covers.contents[video.cover_path]
        assert data.startswith(bytes([0xFF, 0xD8]))  # JPEG
        assert len(data) <= processing_config.cover.max_bytes
        # Обложка — в своём бакете, не рядом с исходником.
        assert video.cover_path not in storage.objects
    listed = client.get("/api/v1/projects", headers=auth_headers(USER_A)).json()["items"]
    assert all(item["cover_url"] for item in listed)
    # На публичную ссылку обложка не попадает.
    public = client.post(
        f"/api/v1/projects/{first}/shares", headers=auth_headers(USER_A), json={"days": 1}
    )
    assert public.status_code == 201, public.text
    body = client.get(f"/api/v1/public/reports/{public.json()['token']}")
    assert body.status_code == 200
    assert "cover" not in body.text


def test_review_succeeds_without_cover_if_cover_upload_fails(
    client: TestClient,
    auth_headers: AuthHeaders,
    storage: FakeStorage,
    covers: FakeStorage,
    clip: Path,
    session_factory: sessionmaker[Session],
    processing_config: ProcessingConfig,
    clock: Clock,
    db: Session,
) -> None:
    covers.fail_upload = True
    project_id = _project(client, auth_headers, storage, clip)
    _start(client, auth_headers, project_id)
    _worker(session_factory, _deps(storage, clock, processing_config, covers=covers)).run_once()

    assert _job(_status(client, auth_headers, project_id))["status"] == "succeeded"
    db.expire_all()
    assert db.scalars(select(Video)).one().cover_path is None


def test_cover_skips_dark_opening_frame(
    tmp_path: Path, processing_config: ProcessingConfig
) -> None:
    video = make_video(tmp_path / "dark.mp4", segments=(("black", 1.0), ("white", 3.0)))

    data = extract_cover(video, tmp_path / "work", processing_config.cover)

    assert data is not None
    image = tmp_path / "cover.jpg"
    image.write_bytes(data)
    level = _brightness(image, 0.0, tmp_path, processing_config.cover)
    assert level is not None and level > processing_config.cover.min_brightness


def test_same_file_again_uses_cache_without_paid_calls_or_minutes(
    client: TestClient,
    auth_headers: AuthHeaders,
    storage: FakeStorage,
    clip: Path,
    session_factory: sessionmaker[Session],
    processing_config: ProcessingConfig,
    clock: Clock,
    db: Session,
) -> None:
    first = _project(client, auth_headers, storage, clip)
    _start(client, auth_headers, first)
    _worker(session_factory, _deps(storage, clock, processing_config)).run_once()
    used_after_first = db.get(UsageCounter, (USER_A, current_period(START.date())))
    assert used_after_first is not None
    minutes = used_after_first.minutes_used

    second = _project(client, auth_headers, storage, clip)
    _start(client, auth_headers, second)
    model = FakeVideoModel(replies(ai_payload()))
    transcriber = FakeTranscriber([])
    deps = _deps(storage, clock, processing_config, model=model, transcriber=transcriber)
    _worker(session_factory, deps).run_once()

    assert model.opened == []
    assert transcriber.calls == 0
    db.expire_all()
    counter = db.get(UsageCounter, (USER_A, current_period(START.date())))
    assert counter is not None and counter.minutes_used == minutes
    body = client.get(f"/api/v1/projects/{second}/report", headers=auth_headers(USER_A)).json()
    assert body["from_cache"] is True
    assert len(db.scalars(select(Transcript)).all()) == 2


def test_recheck_of_same_file_in_same_project_is_shown_as_cache(
    client: TestClient,
    auth_headers: AuthHeaders,
    storage: FakeStorage,
    clip: Path,
    session_factory: sessionmaker[Session],
    processing_config: ProcessingConfig,
    clock: Clock,
    db: Session,
) -> None:
    project_id = _project(client, auth_headers, storage, clip)
    _start(client, auth_headers, project_id)
    _worker(session_factory, _deps(storage, clock, processing_config)).run_once()
    first = client.get(f"/api/v1/projects/{project_id}/report", headers=auth_headers(USER_A))
    assert first.json()["from_cache"] is False
    counter = db.get(UsageCounter, (USER_A, current_period(START.date())))
    assert counter is not None
    minutes = counter.minutes_used

    _start(client, auth_headers, project_id)
    model = FakeVideoModel(replies(ai_payload()))
    _worker(session_factory, _deps(storage, clock, processing_config, model=model)).run_once()

    again = client.get(f"/api/v1/projects/{project_id}/report", headers=auth_headers(USER_A))
    assert again.json()["from_cache"] is True
    assert again.json()["id"] == first.json()["id"]
    assert model.opened == []
    db.expire_all()
    counter = db.get(UsageCounter, (USER_A, current_period(START.date())))
    assert counter is not None and counter.minutes_used == minutes
    assert len(db.scalars(select(Report)).all()) == 1


def test_status_tells_if_recheck_is_free_and_how_many_checks_are_left(
    client: TestClient,
    auth_headers: AuthHeaders,
    storage: FakeStorage,
    clip: Path,
    session_factory: sessionmaker[Session],
    processing_config: ProcessingConfig,
    clock: Clock,
    db: Session,
) -> None:
    project_id = _project(client, auth_headers, storage, clip)
    assert _status(client, auth_headers, project_id)["recheck"] is None
    _start(client, auth_headers, project_id)
    _worker(session_factory, _deps(storage, clock, processing_config)).run_once()

    total = get_plans().billing.free.reviews_lifetime
    free = _status(client, auth_headers, project_id)["recheck"]
    assert free == {"free": True, "checks_left": total - 1}

    # Рубрика сменилась: кеш не подходит, повтор спишет одну проверку.
    report = db.scalars(select(Report)).one()
    report.rubric_version = "rubric-old"
    db.commit()
    paid = _status(client, auth_headers, project_id)["recheck"]
    assert paid == {"free": False, "checks_left": total - 1}


def test_free_check_is_charged_by_email_hash_and_not_from_cache(
    client: TestClient,
    auth_headers: AuthHeaders,
    storage: FakeStorage,
    clip: Path,
    session_factory: sessionmaker[Session],
    processing_config: ProcessingConfig,
    clock: Clock,
    db: Session,
) -> None:
    deps = _deps(storage, clock, processing_config)
    for _ in range(2):  # второй раз тот же файл — из кеша
        project_id = _project(client, auth_headers, storage, clip)
        _start(client, auth_headers, project_id)
        _worker(session_factory, deps).run_once()

    db.expire_all()
    allowance = db.get(FreeAllowance, email_hash(_email(USER_A)))
    assert allowance is not None and allowance.reviews_used == 1
    # В задаче нет почты — только хеш.
    job = db.scalars(select(Job)).first()
    assert job is not None and _email(USER_A) not in str(job.payload)


def test_usage_journal_records_billed_cached_and_first_report(
    client: TestClient,
    auth_headers: AuthHeaders,
    storage: FakeStorage,
    clip: Path,
    session_factory: sessionmaker[Session],
    processing_config: ProcessingConfig,
    clock: Clock,
    db: Session,
) -> None:
    from app.db.models import UpsellEvent, UsageEvent

    first = _project(client, auth_headers, storage, clip)
    _start(client, auth_headers, first)
    _worker(session_factory, _deps(storage, clock, processing_config)).run_once()
    second = _project(client, auth_headers, storage, clip)
    _start(client, auth_headers, second)
    _worker(session_factory, _deps(storage, clock, processing_config)).run_once()

    events = db.scalars(select(UsageEvent).order_by(UsageEvent.created_at)).all()
    assert [(event.kind, event.billed, event.plan) for event in events] == [
        ("review", True, "free"),
        ("review_cached", False, "free"),
    ]
    assert all(event.job_id is not None for event in events)
    assert [item.kind for item in db.scalars(select(UpsellEvent)).all()] == ["first_report"]


def test_cache_is_not_shared_between_users(
    client: TestClient,
    auth_headers: AuthHeaders,
    storage: FakeStorage,
    clip: Path,
    session_factory: sessionmaker[Session],
    processing_config: ProcessingConfig,
    clock: Clock,
) -> None:
    mine = _project(client, auth_headers, storage, clip)
    _start(client, auth_headers, mine)
    _worker(session_factory, _deps(storage, clock, processing_config)).run_once()

    theirs = _project(client, auth_headers, storage, clip, user_id=USER_B)
    response = client.post(f"/api/v1/projects/{theirs}/review", headers=auth_headers(USER_B))
    assert response.status_code == 202
    model = FakeVideoModel(replies(ai_payload()))
    _worker(session_factory, _deps(storage, clock, processing_config, model=model)).run_once()

    assert len(model.opened) == 1


def test_service_failure_is_retried_then_reported(
    client: TestClient,
    auth_headers: AuthHeaders,
    storage: FakeStorage,
    clip: Path,
    session_factory: sessionmaker[Session],
    processing_config: ProcessingConfig,
    clock: Clock,
    db: Session,
) -> None:
    project_id = _project(client, auth_headers, storage, clip)
    _start(client, auth_headers, project_id)
    transcriber = FailingTranscriber(
        ExternalServiceError("Groq", "Сервис распознавания речи недоступен", retryable=True)
    )
    worker = _worker(
        session_factory, _deps(storage, clock, processing_config, transcriber=transcriber)
    )

    assert worker.run_once() is True
    assert _job(_status(client, auth_headers, project_id))["status"] == "queued"
    assert worker.run_once() is True

    job = _job(_status(client, auth_headers, project_id))
    assert transcriber.calls == processing_config.worker.max_attempts
    assert job["status"] == "failed"
    assert job["retryable"] is True
    # Текст по коду ошибки: без названия сервиса и модели, проверка не списана.
    assert (
        job["error"] == "AI-анализ временно недоступен. Проверка не списана. Попробуй немного позже"
    )
    assert job["reason"] == "ai_unavailable"
    assert db.scalars(select(Report)).all() == []
    assert db.scalars(select(UsageCounter)).all() == []
    assert _status(client, auth_headers, project_id)["can_start"] is True
    failed = db.scalars(select(Job)).one()
    transcribe = [i for i in failed.payload["timings"]["steps"] if i["name"] == "transcribe"]
    assert transcribe and transcribe[0]["failed"] is True
    assert failed.payload["timings"]["attempt"] == processing_config.worker.max_attempts


def test_invalid_video_fails_without_retry_or_charge(
    client: TestClient,
    auth_headers: AuthHeaders,
    storage: FakeStorage,
    tmp_path: Path,
    session_factory: sessionmaker[Session],
    processing_config: ProcessingConfig,
    clock: Clock,
    db: Session,
) -> None:
    # Ошибка в самом файле: ролик короче секунды (горизонтальные с 05.12.2026 принимаются).
    too_short = make_video(tmp_path / "short.mp4", segments=[("red", 0.5)], tone_sec=None)
    project_id = _project(client, auth_headers, storage, too_short)
    _start(client, auth_headers, project_id)
    model = FakeVideoModel(replies(ai_payload()))

    _worker(session_factory, _deps(storage, clock, processing_config, model=model)).run_once()

    status = _status(client, auth_headers, project_id)
    job = _job(status)
    assert job["status"] == "failed"
    assert job["retryable"] is False
    assert job["attempt"] == 1
    assert status["can_start"] is False
    assert model.opened == []
    assert db.scalars(select(UsageCounter)).all() == []


def _plans_with_free_max(seconds: int) -> PlansConfig:
    plans = get_plans()
    free = plans.billing.free.model_copy(update={"max_video_sec": seconds})
    return plans.model_copy(update={"billing": plans.billing.model_copy(update={"free": free})})


def test_video_longer_than_free_limit_needs_payment_before_paid_calls(
    client: TestClient,
    auth_headers: AuthHeaders,
    storage: FakeStorage,
    clip: Path,
    session_factory: sessionmaker[Session],
    processing_config: ProcessingConfig,
    clock: Clock,
) -> None:
    project_id = _project(client, auth_headers, storage, clip)
    _start(client, auth_headers, project_id)
    model = FakeVideoModel(replies(ai_payload()))
    deps = dataclasses.replace(
        _deps(storage, clock, processing_config, model=model), plans=_plans_with_free_max(2)
    )

    _worker(session_factory, deps).run_once()

    job = _job(_status(client, auth_headers, project_id))
    assert job["status"] == "failed"
    assert job["reason"] == "paywall"
    assert "бесплатно проверяются ролики до 2 секунд" in str(job["error"])
    assert job["retryable"] is True
    assert model.opened == []


def test_paid_period_covers_longer_video_and_is_charged(
    client: TestClient,
    auth_headers: AuthHeaders,
    storage: FakeStorage,
    clip: Path,
    session_factory: sessionmaker[Session],
    processing_config: ProcessingConfig,
    clock: Clock,
    db: Session,
) -> None:
    now = clock()
    db.add(
        AccessPeriod(
            user_id=USER_A,
            plan="pro",
            starts_at=now - dt.timedelta(days=1),
            ends_at=now + dt.timedelta(days=29),
            reviews_limit=30,
            granted_by="script",
        )
    )
    db.commit()
    project_id = _project(client, auth_headers, storage, clip)
    _start(client, auth_headers, project_id)
    deps = dataclasses.replace(
        _deps(storage, clock, processing_config), plans=_plans_with_free_max(2)
    )

    _worker(session_factory, deps).run_once()

    assert _job(_status(client, auth_headers, project_id))["status"] == "succeeded"
    db.expire_all()
    period = db.scalars(select(AccessPeriod)).one()
    assert period.reviews_used == 1
    assert db.get(FreeAllowance, email_hash(_email(USER_A))) is None


def test_paid_plans_go_first_in_the_queue(
    client: TestClient,
    auth_headers: AuthHeaders,
    storage: FakeStorage,
    clip: Path,
    clock: Clock,
    db: Session,
) -> None:
    """Pro (priority 2) раньше бесплатной задачи, поставленной раньше; старые задачи без
    поля priority считаются бесплатными."""
    free_project = _project(client, auth_headers, storage, clip, USER_B)
    response = client.post(f"/api/v1/projects/{free_project}/review", headers=auth_headers(USER_B))
    assert response.status_code == 202, response.text
    clock.advance(seconds=5)
    grant_pro(db, USER_A)
    pro_project = _project(client, auth_headers, storage, clip)
    _start(client, auth_headers, pro_project)

    first = jobs_service.claim_next(db, now=clock)
    second = jobs_service.claim_next(db, now=clock)
    assert first is not None and second is not None
    assert (str(first.project_id), first.payload["priority"]) == (pro_project, 2)
    assert (str(second.project_id), second.payload["priority"]) == (free_project, 0)
    assert second.created_at < first.created_at


def test_stale_running_job_is_requeued_then_failed(
    client: TestClient,
    auth_headers: AuthHeaders,
    storage: FakeStorage,
    clip: Path,
    processing_config: ProcessingConfig,
    clock: Clock,
    db: Session,
) -> None:
    project_id = _project(client, auth_headers, storage, clip)
    _start(client, auth_headers, project_id)
    config = processing_config.worker

    for _attempt in range(config.max_attempts):
        claimed = jobs_service.claim_next(db, now=clock)
        assert claimed is not None
        clock.advance(seconds=config.stale_after_sec + 1)
        jobs_service.recover_stale(db, config, now=clock)

    job = _job(_status(client, auth_headers, project_id))
    assert job["status"] == "failed"
    assert job["retryable"] is True
    assert jobs_service.claim_next(db, now=clock) is None


def test_deleted_project_job_is_cancelled(
    client: TestClient,
    auth_headers: AuthHeaders,
    storage: FakeStorage,
    clip: Path,
    session_factory: sessionmaker[Session],
    processing_config: ProcessingConfig,
    clock: Clock,
    db: Session,
) -> None:
    project_id = _project(client, auth_headers, storage, clip)
    _start(client, auth_headers, project_id)
    deleted = client.delete(f"/api/v1/projects/{project_id}", headers=auth_headers(USER_A))
    assert deleted.status_code == 204

    assert _worker(session_factory, _deps(storage, clock, processing_config)).run_once() is False
    assert db.scalars(select(Job)).one().status == "cancelled"


# ---------- Очистка ----------


def test_source_is_deleted_after_48_hours_and_report_stays(
    client: TestClient,
    auth_headers: AuthHeaders,
    storage: FakeStorage,
    clip: Path,
    session_factory: sessionmaker[Session],
    processing_config: ProcessingConfig,
    clock: Clock,
    db: Session,
) -> None:
    project_id = _project(client, auth_headers, storage, clip)
    _start(client, auth_headers, project_id)
    _worker(session_factory, _deps(storage, clock, processing_config)).run_once()
    retention = processing_config.retention

    clock.advance(hours=47)
    run_cleanup(db, storage, retention, orphan_finder=None, now=clock)
    assert storage.deleted_paths == []

    clock.advance(hours=2)
    result = run_cleanup(db, storage, retention, orphan_finder=None, now=clock)

    assert result.expired_sources == 1
    assert len(storage.deleted_paths) == 1
    status = _status(client, auth_headers, project_id)
    assert status["source_available"] is False
    assert status["can_start"] is False
    report = client.get(f"/api/v1/projects/{project_id}/report", headers=auth_headers(USER_A))
    assert report.status_code == 200
    assert report.json()["source_available"] is False
    playback = client.get(f"/api/v1/projects/{project_id}/playback", headers=auth_headers(USER_A))
    assert playback.status_code == 410
    again = client.post(f"/api/v1/projects/{project_id}/review", headers=auth_headers(USER_A))
    assert again.status_code == 410


class FakeOrphans:
    def __init__(self, paths: list[str]) -> None:
        self.paths = paths
        self.cutoffs: list[dt.datetime] = []

    def find(self, older_than: dt.datetime, limit: int) -> list[str]:
        self.cutoffs.append(older_than)
        return self.paths[:limit]


def test_orphan_uploads_are_deleted_but_foreign_paths_are_kept(
    client: TestClient,
    auth_headers: AuthHeaders,
    storage: FakeStorage,
    clip: Path,
    processing_config: ProcessingConfig,
    clock: Clock,
    db: Session,
) -> None:
    project_id = _project(client, auth_headers, storage, clip)
    registered = db.scalars(select(Video.storage_path)).one()
    assert registered is not None and project_id
    orphan = storage_path_for(USER_A, uuid.uuid4())
    storage.put(orphan, 10)
    finder = FakeOrphans([orphan, registered, "manual/notes.txt"])

    result = run_cleanup(db, storage, processing_config.retention, orphan_finder=finder, now=clock)

    assert result.orphans == 1
    assert storage.deleted_paths == [orphan]
    assert finder.cutoffs == [START - dt.timedelta(hours=24)]


def test_cleanup_retries_files_of_deleted_projects(
    client: TestClient,
    auth_headers: AuthHeaders,
    storage: FakeStorage,
    clip: Path,
    processing_config: ProcessingConfig,
    clock: Clock,
    db: Session,
) -> None:
    project_id = _project(client, auth_headers, storage, clip)
    storage.fail_delete = True
    assert (
        client.delete(f"/api/v1/projects/{project_id}", headers=auth_headers(USER_A)).status_code
        == 204
    )
    storage.fail_delete = False

    result = run_cleanup(db, storage, processing_config.retention, orphan_finder=None, now=clock)

    assert result.deleted_projects == 1
    db.expire_all()
    assert db.scalars(select(Video)).one().storage_path is None


# ---------- Маркеры ----------


def test_markers_csv_has_header_bom_and_advice_rows(
    client: TestClient,
    auth_headers: AuthHeaders,
    storage: FakeStorage,
    clip: Path,
    session_factory: sessionmaker[Session],
    processing_config: ProcessingConfig,
    clock: Clock,
) -> None:
    project_id = _project(client, auth_headers, storage, clip)
    _start(client, auth_headers, project_id)
    payload = ai_payload(
        score=50,
        hook={"score": 20, "evidence_sec": 1.0, "fix": "Сразу покажи результат"},
    )
    model = FakeVideoModel(replies(payload))
    _worker(session_factory, _deps(storage, clock, processing_config, model=model)).run_once()
    url = f"/api/v1/projects/{project_id}/report/markers.csv"

    # Без оплаченного доступа маркеры не выгружаются.
    refused = client.get(url, headers=auth_headers(USER_A))
    assert refused.status_code == 402 and "Экспорт маркеров" in refused.json()["detail"]
    with session_factory() as db:
        grant_pro(db, USER_A)
    response = client.get(url, headers=auth_headers(USER_A))

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    text = response.content.decode("utf-8")
    assert text.startswith("﻿Таймкод;Секунда;Тип;Критерий;Текст;Источник")
    lines = text.strip().splitlines()
    assert len(lines) >= 2
    assert any(";Совет;" in line for line in lines)
    assert "Сразу покажи результат" in text


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("=1+1", "'=1+1"),
        ("-громче", "'-громче"),
        ("@x", "'@x"),
        ("На 0:01 — текст", "На 0:01 — текст"),
    ],
)
def test_csv_cells_cannot_start_a_formula(value: str, expected: str) -> None:
    assert reports_service._cell(value) == expected


class _WatchingTranscriber(FakeTranscriber):
    """Запоминает, была ли открыта транзакция у сессий воркера во время распознавания."""

    sessions: list[Session]
    seen: list[bool]

    def transcribe(self, audio_path: Path, language: str | None) -> SpeechTranscript:
        self.seen.append(any(session.in_transaction() for session in self.sessions))
        return super().transcribe(audio_path, language)


def test_worker_holds_no_connection_during_paid_calls(
    client: TestClient,
    auth_headers: AuthHeaders,
    storage: FakeStorage,
    clip: Path,
    session_factory: sessionmaker[Session],
    processing_config: ProcessingConfig,
    clock: Clock,
) -> None:
    project_id = _project(client, auth_headers, storage, clip)
    _start(client, auth_headers, project_id)
    sessions: list[Session] = []

    def factory() -> Session:
        session = session_factory()
        sessions.append(session)
        return session

    transcriber = _WatchingTranscriber([("привет", 0.2, 0.6)])
    transcriber.sessions = sessions
    transcriber.seen = []
    deps = _deps(storage, clock, processing_config, transcriber=transcriber)

    assert Worker(factory, deps, sleep=lambda _sec: None).run_once() is True  # type: ignore[arg-type]

    # Пока идёт долгий вызов Groq, соединение с базой возвращено в пул.
    assert transcriber.seen == [False]


def test_database_round_trips_of_a_review_are_few(
    client: TestClient,
    auth_headers: AuthHeaders,
    storage: FakeStorage,
    clip: Path,
    session_factory: sessionmaker[Session],
    processing_config: ProcessingConfig,
    clock: Clock,
    engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """База далеко (около 440 мс на обращение, замер 24.11.2026): каждое обращение на счету.

    Считаются SQL-команды за всю задачу и за сохранение отчёта (BEGIN не виден в SQLite,
    в PostgreSQL он добавляет по одному обращению на транзакцию).
    """
    from app.services import processing as processing_module

    project_id = _project(client, auth_headers, storage, clip)
    _start(client, auth_headers, project_id)
    statements: list[str] = []
    in_save: list[str] = []
    saving = False

    def count(_conn: Any, _cursor: Any, statement: str, *_args: Any) -> None:
        statements.append(statement)
        if saving:
            in_save.append(statement)

    original = processing_module._save_new

    def save(*args: Any, **kwargs: Any) -> None:
        nonlocal saving
        saving = True
        try:
            original(*args, **kwargs)
        finally:
            saving = False

    monkeypatch.setattr(processing_module, "_save_new", save)
    event.listen(engine, "before_cursor_execute", count)
    try:
        assert _worker(session_factory, _deps(storage, clock, processing_config)).run_once()
    finally:
        event.remove(engine, "before_cursor_execute", count)

    # До 24.11.2026: 17 команд при сохранении и 36 за задачу. Сейчас при сохранении одно
    # чтение и записи; первая проверка автора добавляет SAVEPOINT для подсказки о тарифе,
    # списание проверки (с 29.11.2026) — одну команду.
    assert len(in_save) <= 13
    assert sum(statement.startswith("SELECT") for statement in in_save) == 1
    assert len(statements) <= 28


def test_dev_switch_lifts_minutes_limit_but_minutes_are_still_counted(
    client: TestClient,
    auth_headers: AuthHeaders,
    storage: FakeStorage,
    clip: Path,
    session_factory: sessionmaker[Session],
    processing_config: ProcessingConfig,
    clock: Clock,
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core.config import get_settings

    project_id = _project(client, auth_headers, storage, clip)
    limit = get_plans().limits_for("free").minutes_per_month
    db.add(
        UsageCounter(
            user_id=USER_A, period=current_period(START.date()), minutes_used=Decimal(limit)
        )
    )
    db.commit()
    monkeypatch.setenv("LIMITS_DISABLED", "true")
    get_settings.cache_clear()

    # Постановка в очередь при исчерпанных минутах и сама проверка проходят.
    _start(client, auth_headers, project_id)
    assert _worker(session_factory, _deps(storage, clock, processing_config)).run_once()

    assert _job(_status(client, auth_headers, project_id))["status"] == "succeeded"
    counter = db.get(UsageCounter, (USER_A, current_period(START.date())))
    assert counter is not None
    db.refresh(counter)
    assert counter.minutes_used > limit
    me = client.get("/api/v1/me", headers=auth_headers(USER_A)).json()
    assert me["limits_disabled"] is True


# ---------- Перегрузка Gemini и обрывы связи с базой (25.11.2026) ----------


def _overloaded() -> ServiceOverloadedError:
    # Настоящие details из ответа Google: ключ «message» раньше ронял logging с KeyError.
    return ServiceOverloadedError(
        "Gemini",
        "Все модели Gemini недоступны или перегружены (a, b). Попробуй позже",
        details={"http_status": 503, "status": "UNAVAILABLE", "message": "The model is overloaded"},
    )


def test_overload_is_expected_outcome_with_retry_and_no_charge(
    client: TestClient,
    auth_headers: AuthHeaders,
    storage: FakeStorage,
    clip: Path,
    session_factory: sessionmaker[Session],
    processing_config: ProcessingConfig,
    clock: Clock,
    db: Session,
    caplog: pytest.LogCaptureFixture,
) -> None:
    project_id = _project(client, auth_headers, storage, clip)
    _start(client, auth_headers, project_id)
    model = FakeVideoModel(replies(ai_payload()), unavailable=_overloaded())
    transcriber = FakeTranscriber([("привет", 0.2, 0.6)])
    deps = _deps(storage, clock, processing_config, model=model, transcriber=transcriber)

    with caplog.at_level("WARNING"):
        _worker(session_factory, deps).run_once()

    status = _status(client, auth_headers, project_id)
    job = _job(status)
    # С первой попытки, без возврата в очередь и без «Непредвиденного сбоя».
    assert job["status"] == "failed" and job["attempt"] == 1
    assert job["reason"] == "overloaded" and job["retryable"] is True
    assert "Проверка не списана" in str(job["error"]) and "gemini" not in str(job["error"]).lower()
    assert status["can_start"] is True
    assert db.scalars(select(UsageCounter)).all() == []
    assert "Непредвиденный" not in caplog.text
    record = next(r for r in caplog.records if r.getMessage() == "Сервис анализа перегружен")
    assert record.__dict__["http_status"] == 503
    assert record.__dict__["reason"] == "The model is overloaded"
    # До Groq и загрузки ролика дело не дошло.
    assert transcriber.calls == 0 and model.opened == []


def test_overload_during_request_is_the_same_outcome(
    client: TestClient,
    auth_headers: AuthHeaders,
    storage: FakeStorage,
    clip: Path,
    session_factory: sessionmaker[Session],
    processing_config: ProcessingConfig,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import review as review_module

    def busy(*_args: object, **_kwargs: object) -> None:
        raise _overloaded()

    monkeypatch.setattr(review_module, "review_with_ai", busy)
    project_id = _project(client, auth_headers, storage, clip)
    _start(client, auth_headers, project_id)

    _worker(session_factory, _deps(storage, clock, processing_config)).run_once()

    job = _job(_status(client, auth_headers, project_id))
    assert job["status"] == "failed" and job["reason"] == "overloaded"


def _db_down() -> OperationalError:
    return OperationalError("SELECT 1", {}, Exception("failed to resolve host"))


def test_lost_connection_while_saving_is_retried_without_second_charge(
    client: TestClient,
    auth_headers: AuthHeaders,
    storage: FakeStorage,
    clip: Path,
    session_factory: sessionmaker[Session],
    processing_config: ProcessingConfig,
    clock: Clock,
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import processing as processing_module

    project_id = _project(client, auth_headers, storage, clip)
    _start(client, auth_headers, project_id)
    original = processing_module._save_new
    calls: list[str] = []

    def flaky(*args: Any, **kwargs: Any) -> None:
        calls.append("save")
        if len(calls) == 1:
            raise _db_down()  # обрыв до записи
        original(*args, **kwargs)
        if len(calls) == 2:
            raise _db_down()  # записано, но ответ сервера потерян

    monkeypatch.setattr(processing_module, "_save_new", flaky)
    model = FakeVideoModel(replies(ai_payload()))
    pauses: list[float] = []
    deps = dataclasses.replace(
        _deps(storage, clock, processing_config, model=model), sleep=pauses.append
    )

    _worker(session_factory, deps).run_once()

    assert _job(_status(client, auth_headers, project_id))["status"] == "succeeded"
    assert len(calls) == 2 and len(pauses) == 2
    # Один отчёт, одно списание, модель вызвана один раз.
    assert len(db.scalars(select(Report)).all()) == 1
    counter = db.scalars(select(UsageCounter)).one()
    video = db.scalars(select(Video)).one()
    assert counter.minutes_used == billed_minutes(float(video.duration or 0))
    assert len(model.opened) == 1


def test_failed_step_mark_does_not_stop_paid_review(
    client: TestClient,
    auth_headers: AuthHeaders,
    storage: FakeStorage,
    clip: Path,
    session_factory: sessionmaker[Session],
    processing_config: ProcessingConfig,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def down(*_args: object, **_kwargs: object) -> None:
        raise _db_down()

    project_id = _project(client, auth_headers, storage, clip)
    _start(client, auth_headers, project_id)
    monkeypatch.setattr(jobs_service, "mark_step", down)

    _worker(session_factory, _deps(storage, clock, processing_config)).run_once()

    assert _job(_status(client, auth_headers, project_id))["status"] == "succeeded"


def test_outcome_lost_with_database_is_written_when_it_returns(
    client: TestClient,
    auth_headers: AuthHeaders,
    storage: FakeStorage,
    clip: Path,
    session_factory: sessionmaker[Session],
    processing_config: ProcessingConfig,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import processing as processing_module

    project_id = _project(client, auth_headers, storage, clip)
    _start(client, auth_headers, project_id)
    original = processing_module.apply_outcome

    def down(*_args: object, **_kwargs: object) -> None:
        raise _db_down()

    monkeypatch.setattr(processing_module, "apply_outcome", down)
    pauses: list[float] = []
    model = FakeVideoModel(replies(ai_payload()), unavailable=_overloaded())
    deps = dataclasses.replace(
        _deps(storage, clock, processing_config, model=model), sleep=pauses.append
    )
    worker = _worker(session_factory, deps)

    assert worker.run_once() is True
    assert _job(_status(client, auth_headers, project_id))["status"] == "running"
    assert pauses == list(processing_config.worker.persist_retry_delays_sec)

    # База вернулась: итог дописывается сразу, а не через stale_after_sec.
    monkeypatch.setattr(processing_module, "apply_outcome", original)
    assert worker.run_once() is False
    job = _job(_status(client, auth_headers, project_id))
    assert job["status"] == "failed" and job["reason"] == "overloaded"


def test_status_poll_of_active_job_is_one_query_without_report_body(
    client: TestClient,
    auth_headers: AuthHeaders,
    storage: FakeStorage,
    clip: Path,
    session_factory: sessionmaker[Session],
    processing_config: ProcessingConfig,
    clock: Clock,
    engine: Engine,
) -> None:
    project_id = _project(client, auth_headers, storage, clip)
    _start(client, auth_headers, project_id)
    _worker(session_factory, _deps(storage, clock, processing_config)).run_once()
    _start(client, auth_headers, project_id)
    _status(client, auth_headers, project_id)  # выборка замеров для оценки времени — в памяти
    statements: list[str] = []

    def count(_conn: Any, _cursor: Any, statement: str, *_args: Any) -> None:
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", count)
    try:
        status = _status(client, auth_headers, project_id)
    finally:
        event.remove(engine, "before_cursor_execute", count)

    assert _job(status)["status"] == "queued" and status["report_id"] is not None
    assert len(statements) == 1
    assert "reports.report" not in statements[0]


def test_second_free_check_records_one_free_left_hint(
    client: TestClient,
    auth_headers: AuthHeaders,
    storage: FakeStorage,
    clip: Path,
    session_factory: sessionmaker[Session],
    processing_config: ProcessingConfig,
    clock: Clock,
    db: Session,
) -> None:
    from app.db.models import UpsellEvent

    db.add(FreeAllowance(email_hash=email_hash(_email(USER_A)), reviews_used=1))
    db.commit()
    project_id = _project(client, auth_headers, storage, clip)
    _start(client, auth_headers, project_id)
    _worker(session_factory, _deps(storage, clock, processing_config)).run_once()

    kinds = sorted(item.kind for item in db.scalars(select(UpsellEvent)).all())
    assert kinds == ["first_report", "one_free_left"]


def test_report_language_follows_user_and_cache_is_per_language(
    client: TestClient,
    auth_headers: AuthHeaders,
    storage: FakeStorage,
    clip: Path,
    session_factory: sessionmaker[Session],
    processing_config: ProcessingConfig,
    clock: Clock,
    db: Session,
) -> None:
    english = _project(client, auth_headers, storage, clip)
    response = client.post(
        f"/api/v1/projects/{english}/review",
        headers={**auth_headers(USER_A), "Accept-Language": "en"},
    )
    assert response.status_code == 202
    job = db.scalars(select(Job)).one()
    assert job.payload["report_language"] == "en"
    _worker(session_factory, _deps(storage, clock, processing_config)).run_once()
    report = db.scalars(select(Report)).one()
    assert report.rubric_version is not None and report.rubric_version.endswith("-en")
    assert report.report is not None and report.report["disclaimer"].startswith("A diagnosis")

    # Тот же файл по-русски — не из кеша английского отчёта: нужен разбор на другом языке.
    russian = _project(client, auth_headers, storage, clip)
    _start(client, auth_headers, russian)
    model = FakeVideoModel(replies(ai_payload()))
    _worker(session_factory, _deps(storage, clock, processing_config, model=model)).run_once()
    assert len(model.opened) == 1
    body = client.get(f"/api/v1/projects/{russian}/report", headers=auth_headers(USER_A)).json()
    assert body["from_cache"] is False
    assert body["report"]["disclaimer"].startswith("Диагностика")


def test_channel_profile_goes_to_gemini_and_separates_cache(
    client: TestClient,
    auth_headers: AuthHeaders,
    storage: FakeStorage,
    clip: Path,
    session_factory: sessionmaker[Session],
    processing_config: ProcessingConfig,
    clock: Clock,
    db: Session,
) -> None:
    profile = {"niche": "education", "audience": "школьники 14-17", "goal": "sales"}
    response = client.put("/api/v1/me/brand", headers=auth_headers(USER_A), json=profile)
    assert response.status_code == 200
    first = _project(client, auth_headers, storage, clip)
    _start(client, auth_headers, first)
    job = db.scalars(select(Job)).one()
    assert job.payload["channel"] == {
        "niche": "образование",
        "audience": "школьники 14-17",
        "goal": "продажи и заявки",
    }
    model = FakeVideoModel(replies(ai_payload()))
    _worker(session_factory, _deps(storage, clock, processing_config, model=model)).run_once()
    assert model.session is not None
    prompt = model.session.prompts[0]
    assert "<channel>" in prompt and "школьники 14-17" in prompt
    report = db.scalars(select(Report)).one()
    assert report.context_hash is not None

    # Тот же файл с тем же профилем — из кеша; профиль поменялся — новый разбор.
    same = _project(client, auth_headers, storage, clip)
    _start(client, auth_headers, same)
    cached_model = FakeVideoModel(replies(ai_payload()))
    _worker(
        session_factory, _deps(storage, clock, processing_config, model=cached_model)
    ).run_once()
    assert cached_model.opened == []
    client.put("/api/v1/me/brand", headers=auth_headers(USER_A), json={"niche": "humor"})
    changed = _project(client, auth_headers, storage, clip)
    _start(client, auth_headers, changed)
    fresh_model = FakeVideoModel(replies(ai_payload()))
    _worker(session_factory, _deps(storage, clock, processing_config, model=fresh_model)).run_once()
    assert len(fresh_model.opened) == 1


def test_orphan_check_is_one_query_per_batch(
    storage: FakeStorage,
    processing_config: ProcessingConfig,
    clock: Clock,
    db: Session,
) -> None:
    # Аудит 01.12.2026: раньше — запрос в базу на каждый найденный файл (N+1).
    orphans = [storage_path_for(USER_A, uuid.uuid4()) for _ in range(5)]
    for path in orphans:
        storage.put(path, 10)
    statements: list[str] = []
    bind = db.get_bind()

    def count(_conn: Any, _cursor: Any, statement: str, *_args: Any) -> None:
        if "storage_path IN" in statement or "storage_path =" in statement:
            statements.append(statement)

    event.listen(bind, "before_cursor_execute", count)
    try:
        result = run_cleanup(
            db, storage, processing_config.retention, orphan_finder=FakeOrphans(orphans), now=clock
        )
    finally:
        event.remove(bind, "before_cursor_execute", count)
    assert result.orphans == 5
    assert len(statements) == 1
