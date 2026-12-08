"""Клиент Gemini с подменным SDK: формат запроса, повторы, запасные модели, удаление файла."""

import base64
import json
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest

from app.core.ai_config import AiReviewConfig, load_ai_config
from app.services.external import ExternalServiceError, ServiceOverloadedError
from app.services.gemini_client import GeminiVideoModel, google_error_details, make_sdk_client

REPO_CONFIG_DIR = Path(__file__).resolve().parents[3] / "config"


class SdkError(Exception):
    def __init__(self, status_code: int, status: str = "", message: str = "") -> None:
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code
        self.body = {"error": {"code": status_code, "status": status, "message": message}}


class SdkTimeout(Exception):
    """Как APITimeoutError в SDK: без кода HTTP, «Timeout» в имени класса."""


@dataclass
class FakeFiles:
    states: list[str]
    deleted: list[str] = field(default_factory=list)
    uploads: list[dict[str, Any]] = field(default_factory=list)
    fail_upload: list[Exception] = field(default_factory=list)
    fail_delete: BaseException | None = None

    def upload(self, *, file: str, config: dict[str, Any]) -> Any:
        if self.fail_upload:
            raise self.fail_upload.pop(0)
        self.uploads.append({"file": file, **config})
        return SimpleNamespace(
            name="files/abc",
            uri="https://files.test/abc",
            state=SimpleNamespace(name=self.states.pop(0)),
        )

    def get(self, *, name: str) -> Any:
        return SimpleNamespace(
            name=name, uri="https://files.test/abc", state=SimpleNamespace(name=self.states.pop(0))
        )

    def delete(self, *, name: str) -> None:
        if self.fail_delete is not None:
            raise self.fail_delete
        self.deleted.append(name)


@dataclass
class FakeInteractions:
    results: list[Any]
    requests: list[dict[str, Any]] = field(default_factory=list)

    def create(self, **kwargs: Any) -> Any:
        self.requests.append(kwargs)
        item = self.results.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


def interaction(
    text: str = '{"ok": true}', status: str = "completed", model: str | None = None
) -> Any:
    return SimpleNamespace(
        status=status,
        output_text=text,
        model=model,
        usage=SimpleNamespace(
            total_input_tokens=1200, total_output_tokens=300, total_thought_tokens=50
        ),
    )


@dataclass
class Clock:
    now: float = 0.0
    sleeps: list[float] = field(default_factory=list)

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


@pytest.fixture(scope="module")
def config() -> AiReviewConfig:
    return load_ai_config(REPO_CONFIG_DIR).ai_review


def _model(
    config: AiReviewConfig,
    files: FakeFiles,
    calls: FakeInteractions,
    *,
    fallbacks: tuple[str, ...] = (),
    clock: Clock | None = None,
) -> GeminiVideoModel:
    clock = clock or Clock()
    return GeminiVideoModel(
        api_key="k",
        model="gemini-3.8-flash",
        fallback_models=fallbacks,
        config=config,
        client=SimpleNamespace(files=files, interactions=calls),
        sleep=clock.sleep,
        clock=clock.time,
    )


def _generate(model: GeminiVideoModel, *, times: int = 1) -> list[Any]:
    with model.open_video(Path("c.mp4"), "video/mp4", response_schema={}) as session:
        return [session.generate(system_instruction="s", prompt="p") for _ in range(times)]


# ---------- формат запроса ----------


def test_request_uses_low_resolution_strict_json_and_no_storage(config: AiReviewConfig) -> None:
    files = FakeFiles(states=["PROCESSING", "PROCESSING", "ACTIVE"])
    calls = FakeInteractions([interaction(model="gemini-3.8-flash")])
    model = _model(config, files, calls)

    with model.open_video(
        Path("clip.mov"), "video/quicktime", response_schema={"type": "object"}
    ) as session:
        reply = session.generate(system_instruction="правила", prompt="проверь")

    request = calls.requests[0]
    video, text = request["input"]
    assert video == {
        "type": "video",
        "uri": "https://files.test/abc",
        "mime_type": "video/mov",
        "resolution": "low",
        "processing": {"type": "static", "fps": config.fps},
    }
    assert text == {"type": "text", "text": "проверь"}
    assert request["system_instruction"] == "правила"
    assert request["response_format"]["schema_"] == {"type": "object"}
    assert request["response_mime_type"] == "application/json"
    assert request["store"] is False
    assert request["timeout"] <= config.request_timeout_sec
    assert "temperature" not in request["generation_config"]
    assert files.uploads == [{"file": "clip.mov", "mime_type": "video/quicktime"}]
    assert files.deleted == ["files/abc"]
    assert reply.input_tokens == 1200
    assert reply.output_tokens == 350
    assert reply.model_version == "gemini-3.8-flash"


def test_sdk_client_uses_v1beta_without_internal_retries(config: AiReviewConfig) -> None:
    pytest.importorskip("google.genai")

    client = make_sdk_client("test-key-not-real", config)

    assert config.api_version == "v1beta"
    sdk_config = client.interactions.sdk_configuration
    assert sdk_config.globals.api_version == "v1beta"
    assert sdk_config.retry_config.max_retries == 0
    # Общий таймаут HTTP — для Files API; запрос к модели ограничен create(timeout=...).
    assert sdk_config.timeout_ms == int(config.files_timeout_sec * 1000)


def test_real_sdk_sends_request_to_v1beta_once(config: AiReviewConfig) -> None:
    """Настоящий SDK с подменённым транспортом: адрес, тело запроса, ни одного повтора."""
    httpx2 = pytest.importorskip("httpx2")
    from google import genai
    from google.genai import types

    seen: list[Any] = []

    def handle(request: Any) -> Any:
        seen.append(request)
        return httpx2.Response(
            503, json={"error": {"code": 503, "status": "UNAVAILABLE", "message": "high demand"}}
        )

    client = genai.Client(
        api_key="test-key-not-real",
        http_options=types.HttpOptions(
            api_version=config.api_version,
            timeout=5000,
            retry_options=types.HttpRetryOptions(attempts=1),
            httpx_client=httpx2.Client(transport=httpx2.MockTransport(handle)),
        ),
    )
    clock = Clock()
    model = GeminiVideoModel(
        api_key="k",
        model="gemini-3.8-flash",
        config=config,
        client=SimpleNamespace(
            files=FakeFiles(states=["ACTIVE"]), interactions=client.interactions
        ),
        sleep=clock.sleep,
        clock=clock.time,
    )

    with pytest.raises(ExternalServiceError) as error:
        _generate(model)

    attempts = len(config.retry_delays_sec) + 1
    assert len(seen) == attempts
    assert str(seen[0].url) == "https://generativelanguage.googleapis.com/v1beta/interactions"
    body = json.loads(seen[0].content)
    assert body["response_mime_type"] == "application/json"
    assert body["response_format"]["schema"] == {}
    # SDK заворачивает список частей в шаг user_input.
    video = body["input"][0]["content"][0]
    assert video["type"] == "video"
    assert video["resolution"] == "low"
    assert video["processing"] == {"type": "static", "fps": config.fps}
    assert body["store"] is False
    assert error.value.details["status"] == "UNAVAILABLE"
    assert clock.sleeps == list(config.retry_delays_sec)


# ---------- повторы и запасные модели ----------


def test_overload_gets_one_quick_retry(config: AiReviewConfig) -> None:
    assert len(config.retry_delays_sec) == 1
    clock = Clock()
    calls = FakeInteractions([SdkError(503, "UNAVAILABLE"), interaction()])
    model = _model(config, FakeFiles(states=["ACTIVE"]), calls, clock=clock)

    _generate(model)

    assert len(calls.requests) == 2
    assert clock.sleeps == list(config.retry_delays_sec)


def test_second_overload_goes_to_next_model_without_long_pauses(
    config: AiReviewConfig,
) -> None:
    clock = Clock()
    calls = FakeInteractions(
        [SdkError(503, "UNAVAILABLE"), SdkError(503, "UNAVAILABLE"), interaction()]
    )
    model = _model(
        config, FakeFiles(states=["ACTIVE"]), calls, fallbacks=("gemini-3.6-flash",), clock=clock
    )

    (reply,) = _generate(model)

    assert [request["model"] for request in calls.requests] == [
        "gemini-3.8-flash",
        "gemini-3.8-flash",
        "gemini-3.6-flash",
    ]
    assert sum(clock.sleeps) <= 5
    assert reply.model_version == "gemini-3.6-flash"


def test_fallback_model_answers_when_primary_is_overloaded(config: AiReviewConfig) -> None:
    overloaded = [SdkError(503, "UNAVAILABLE")] * (len(config.retry_delays_sec) + 1)
    calls = FakeInteractions([*overloaded, interaction(), interaction()])
    model = _model(
        config,
        FakeFiles(states=["ACTIVE"]),
        calls,
        fallbacks=("gemini-3.6-flash", "gemini-3.5-flash-lite"),
    )

    first, second = _generate(model, times=2)

    used = [request["model"] for request in calls.requests]
    assert used[: len(overloaded)] == ["gemini-3.8-flash"] * len(overloaded)
    assert used[len(overloaded)] == "gemini-3.6-flash"
    # Следующий запрос сразу идёт в модель, которая ответила.
    assert used[-1] == "gemini-3.6-flash"
    assert first.model_version == "gemini-3.6-flash"
    assert second.model_version == "gemini-3.6-flash"


def test_all_models_overloaded_gives_clear_error(config: AiReviewConfig) -> None:
    attempts = len(config.retry_delays_sec) + 1
    calls = FakeInteractions([SdkError(503, "UNAVAILABLE", "high demand")] * (attempts * 2))
    files = FakeFiles(states=["ACTIVE"])
    model = _model(config, files, calls, fallbacks=("gemini-3.6-flash",))

    with pytest.raises(ExternalServiceError) as error:
        _generate(model)

    assert "gemini-3.8-flash, gemini-3.6-flash" in error.value.message
    assert error.value.details["status"] == "UNAVAILABLE"
    assert files.deleted == ["files/abc"]


def test_bad_request_does_not_switch_models(config: AiReviewConfig) -> None:
    calls = FakeInteractions([SdkError(400, "INVALID_ARGUMENT", "bad field")])
    model = _model(config, FakeFiles(states=["ACTIVE"]), calls, fallbacks=("gemini-3.6-flash",))

    with pytest.raises(ExternalServiceError) as error:
        _generate(model)

    assert len(calls.requests) == 1
    assert error.value.retryable is False
    assert error.value.details["message"] == "bad field"


def test_timeout_goes_straight_to_next_model(config: AiReviewConfig) -> None:
    """Зависший запрос не повторяется на той же модели: это ещё request_timeout_sec."""
    clock = Clock()
    calls = FakeInteractions([SdkTimeout("timed out"), interaction()])
    model = _model(
        config, FakeFiles(states=["ACTIVE"]), calls, fallbacks=("gemini-3.6-flash",), clock=clock
    )

    _generate(model)

    assert [request["model"] for request in calls.requests] == [
        "gemini-3.8-flash",
        "gemini-3.6-flash",
    ]
    assert clock.sleeps == []
    assert calls.requests[0]["timeout"] == config.request_timeout_sec


def test_timeout_of_only_model_is_an_overload_error(config: AiReviewConfig) -> None:
    calls = FakeInteractions([SdkTimeout("timed out")])
    model = _model(config, FakeFiles(states=["ACTIVE"]), calls)

    with pytest.raises(ExternalServiceError) as error:
        _generate(model)

    assert error.value.retryable is True


def test_model_time_budget_limits_retries(config: AiReviewConfig) -> None:
    clock = Clock()

    class SlowInteractions(FakeInteractions):
        def create(self, **kwargs: Any) -> Any:
            clock.now += config.model_time_budget_sec  # каждый запрос съедает весь лимит
            return super().create(**kwargs)

    calls = SlowInteractions([SdkError(503)] * 10)
    model = _model(config, FakeFiles(states=["ACTIVE"]), calls, clock=clock)

    with pytest.raises(ExternalServiceError):
        _generate(model)

    assert len(calls.requests) == 1
    assert clock.sleeps == []


# ---------- файл в Files API ----------


def test_file_is_deleted_when_generation_fails(config: AiReviewConfig) -> None:
    files = FakeFiles(states=["ACTIVE"])
    model = _model(config, files, FakeInteractions([SdkError(400)]))

    with pytest.raises(ExternalServiceError):
        _generate(model)

    assert files.deleted == ["files/abc"]
    assert model.undeleted_files == []


def test_file_is_deleted_on_ctrl_c(config: AiReviewConfig) -> None:
    files = FakeFiles(states=["ACTIVE"])
    model = _model(config, files, FakeInteractions([KeyboardInterrupt()]))

    with pytest.raises(KeyboardInterrupt):
        _generate(model)

    assert files.deleted == ["files/abc"]


def test_failed_delete_is_remembered(config: AiReviewConfig) -> None:
    files = FakeFiles(states=["ACTIVE"], fail_delete=SdkError(503))
    model = _model(config, files, FakeInteractions([interaction()]))

    _generate(model)

    assert model.uploaded_files == ["files/abc"]
    assert model.undeleted_files == ["files/abc"]


def test_file_processing_timeout(config: AiReviewConfig) -> None:
    clock = Clock()
    files = FakeFiles(states=["PROCESSING"] * 1000)
    model = _model(config, files, FakeInteractions([]), clock=clock)

    with pytest.raises(ExternalServiceError) as error:
        _generate(model)

    assert f"{config.file_ready_timeout_sec:.0f} с" in error.value.message
    assert clock.now <= config.file_ready_timeout_sec + 5
    assert files.deleted == ["files/abc"]


def test_failed_file_processing_is_an_error(config: AiReviewConfig) -> None:
    files = FakeFiles(states=["PROCESSING", "FAILED"])
    model = _model(config, files, FakeInteractions([]))

    with pytest.raises(ExternalServiceError):
        _generate(model)

    assert files.deleted == ["files/abc"]


def test_bad_key_is_reported_without_retry(config: AiReviewConfig) -> None:
    files = FakeFiles(states=["ACTIVE"], fail_upload=[SdkError(403)])
    model = _model(config, files, FakeInteractions([]))

    with pytest.raises(ExternalServiceError) as error:
        _generate(model)

    assert "GEMINI_API_KEY" in error.value.message
    assert files.deleted == []


def test_incomplete_interaction_is_an_error(config: AiReviewConfig) -> None:
    calls = FakeInteractions([interaction(status="incomplete")])
    model = _model(config, FakeFiles(states=["ACTIVE"]), calls, fallbacks=("gemini-3.6-flash",))

    with pytest.raises(ExternalServiceError) as error:
        _generate(model)

    assert "incomplete" in error.value.message
    assert len(calls.requests) == 1


# ---------- подробности ошибок ----------


def test_google_error_text_is_reported_without_key(config: AiReviewConfig) -> None:
    class InteractionsError(Exception):
        status_code = 400
        body: ClassVar[dict[str, Any]] = {
            "error": {
                "code": 400,
                "status": "INVALID_ARGUMENT",
                "message": "The field 'response_mime_type' is only available in v1beta "
                "(key AIzaSyA1234567890abcdefghijklmnop)",
            }
        }

    model = _model(config, FakeFiles(states=["ACTIVE"]), FakeInteractions([InteractionsError()]))

    with (
        pytest.raises(ExternalServiceError) as error,
        model.open_video(Path("c.mp4"), "video/mp4", response_schema={}) as session,
    ):
        session.generate(system_instruction="s", prompt="секретный транскрипт")

    details = error.value.details
    assert details["http_status"] == 400
    assert details["status"] == "INVALID_ARGUMENT"
    assert "response_mime_type" in str(details["message"])
    assert "AIza" not in str(details["message"])
    described = error.value.describe()
    assert "HTTP 400, INVALID_ARGUMENT" in described
    assert "секретный транскрипт" not in described


def test_files_api_error_details_are_read() -> None:
    class FilesError(Exception):
        code = 403
        status = "PERMISSION_DENIED"
        message = "API key not valid"
        details = None

    info = google_error_details(FilesError())

    assert info == {
        "http_status": 403,
        "status": "PERMISSION_DENIED",
        "message": "API key not valid",
    }


# ---------- срок повтора, который назвал Google ----------


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("Rate limit exceeded ... Please retry in 2h22m53s or upgrade", 2 * 3600 + 22 * 60 + 53),
        ("Please retry in 41.5s.", 41.5),
        ("limit: 20 requests per day on Free Tier", float("inf")),
        ("high demand, please try again later", None),
    ],
)
def test_server_retry_after_from_message(message: str, expected: float | None) -> None:
    from app.services.gemini_client import server_retry_after

    assert server_retry_after(SdkError(429, message=message)) == expected


def test_server_retry_after_from_retry_info() -> None:
    from app.services.gemini_client import server_retry_after

    error = SdkError(429)
    error.body["error"]["details"] = [
        {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "30s"}
    ]

    assert server_retry_after(error) == 30.0


def test_daily_quota_switches_to_fallback_without_waiting(config: AiReviewConfig) -> None:
    clock = Clock()
    quota = SdkError(
        429,
        message="Rate limit exceeded for model gemini-3.8-flash (limit: 20 requests per day "
        "on Free Tier). Please retry in 2h22m53s",
    )
    calls = FakeInteractions([quota, interaction()])
    model = _model(
        config,
        FakeFiles(states=["ACTIVE"]),
        calls,
        fallbacks=("gemini-3.5-flash-lite",),
        clock=clock,
    )

    (reply,) = _generate(model)

    assert [request["model"] for request in calls.requests] == [
        "gemini-3.8-flash",
        "gemini-3.5-flash-lite",
    ]
    assert clock.sleeps == []
    assert reply.model_version == "gemini-3.5-flash-lite"


def test_server_delay_longer_than_quick_retry_switches_model(config: AiReviewConfig) -> None:
    clock = Clock()
    calls = FakeInteractions([SdkError(429, message="Please retry in 20s."), interaction()])
    model = _model(
        config, FakeFiles(states=["ACTIVE"]), calls, fallbacks=("gemini-3.6-flash",), clock=clock
    )

    _generate(model)

    assert clock.sleeps == []
    assert calls.requests[-1]["model"] == "gemini-3.6-flash"


def test_short_server_delay_uses_quick_retry(config: AiReviewConfig) -> None:
    clock = Clock()
    calls = FakeInteractions([SdkError(429, message="Please retry in 1s."), interaction()])
    model = _model(config, FakeFiles(states=["ACTIVE"]), calls, clock=clock)

    _generate(model)

    assert clock.sleeps == [config.retry_delays_sec[0]]
    assert len(calls.requests) == 2


# ---------- память о доступности моделей ----------


def test_failed_model_is_skipped_for_cooldown_then_tried_again(config: AiReviewConfig) -> None:
    clock = Clock()
    overloaded = [SdkError(503, "UNAVAILABLE")] * (len(config.retry_delays_sec) + 1)
    calls = FakeInteractions([*overloaded, interaction(), interaction(), interaction()])
    model = _model(
        config, FakeFiles(states=["ACTIVE"]), calls, fallbacks=("gemini-3.6-flash",), clock=clock
    )

    with model.open_video(Path("c.mp4"), "video/mp4", response_schema={}) as session:
        session.generate(system_instruction="s", prompt="p")  # основная отказала
        assert "gemini-3.8-flash" in model.unavailable_models()
        clock.now += 60
        session.generate(system_instruction="s", prompt="p")  # основная пропускается
        clock.now += config.unavailable_cooldown_sec + config.sticky_model_sec
        session.generate(system_instruction="s", prompt="p")  # снова порядок из .env

    used = [request["model"] for request in calls.requests]
    assert used[len(overloaded) :] == ["gemini-3.6-flash", "gemini-3.6-flash", "gemini-3.8-flash"]
    assert model.unavailable_models() == {}


def test_last_successful_model_goes_first_only_for_a_while(config: AiReviewConfig) -> None:
    clock = Clock()
    model = _model(
        config,
        FakeFiles(states=["ACTIVE"]),
        FakeInteractions([]),
        fallbacks=("gemini-3.6-flash", "gemini-3.5-flash-lite"),
        clock=clock,
    )
    model._last_success = ("gemini-3.5-flash-lite", clock.now)

    assert model.model_order() == ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-3.6-flash"]
    clock.now += config.sticky_model_sec + 1
    assert model.model_order() == ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite"]


def test_all_models_cooling_gives_one_short_attempt(config: AiReviewConfig) -> None:
    clock = Clock()
    calls = FakeInteractions([SdkError(503)])
    model = _model(
        config, FakeFiles(states=["ACTIVE"]), calls, fallbacks=("gemini-3.6-flash",), clock=clock
    )
    model._unavailable_until = {"gemini-3.8-flash": 100.0, "gemini-3.6-flash": 50.0}

    with pytest.raises(ServiceOverloadedError):
        _generate(model)

    # Только та, чей пропуск кончается раньше, один раз и с коротким таймаутом.
    assert [request["model"] for request in calls.requests] == ["gemini-3.6-flash"]
    assert calls.requests[0]["timeout"] == config.cooling_request_timeout_sec
    assert clock.sleeps == []


def test_cooling_models_are_skipped_while_another_is_ready(config: AiReviewConfig) -> None:
    clock = Clock()
    calls = FakeInteractions([interaction()])
    model = _model(
        config,
        FakeFiles(states=["ACTIVE"]),
        calls,
        fallbacks=("gemini-3.6-flash", "gemini-3.5-flash-lite"),
        clock=clock,
    )
    model._unavailable_until = {"gemini-3.8-flash": 100.0, "gemini-3.6-flash": 50.0}

    _generate(model)

    # Обе сильные недавно отказали: ни одного ожидания, сразу третья.
    assert [request["model"] for request in calls.requests] == ["gemini-3.5-flash-lite"]


def test_daily_quota_skips_model_for_longer(config: AiReviewConfig) -> None:
    clock = Clock()
    quota = SdkError(429, message="Quota exceeded: 20 requests per day")
    calls = FakeInteractions([quota, interaction()])
    model = _model(
        config, FakeFiles(states=["ACTIVE"]), calls, fallbacks=("gemini-3.6-flash",), clock=clock
    )

    _generate(model)

    assert model.unavailable_models()["gemini-3.8-flash"] == config.quota_cooldown_sec


def test_error_description_has_no_empty_status() -> None:
    error = ExternalServiceError(
        "Gemini",
        "превышен лимит",
        retryable=True,
        details={"http_status": 429, "status": None, "message": "quota"},
    )

    assert error.describe() == "превышен лимит. HTTP 429. ответ сервиса: quota"


def test_frames_are_sent_as_low_resolution_images(config: AiReviewConfig, tmp_path: Path) -> None:
    from app.services.ai_review import FrameImage

    frame_path = tmp_path / "frame_01.jpg"
    frame_path.write_bytes(b"\xff\xd8\xff\xe0fake-jpeg")
    calls = FakeInteractions([interaction()])
    model = _model(config, FakeFiles(states=["ACTIVE"]), calls)

    with model.open_video(
        Path("c.mp4"),
        "video/mp4",
        response_schema={},
        frames=[FrameImage(number=1, time_sec=2.5, path=frame_path)],
    ) as session:
        session.generate(system_instruction="s", prompt="p")

    parts = calls.requests[0]["input"]
    assert [part["type"] for part in parts] == ["video", "text", "image", "text"]
    assert parts[1]["text"] == "Кадр 1: 2.5 с"
    assert parts[2]["mime_type"] == "image/jpeg"
    assert parts[2]["resolution"] == "low"
    assert base64.b64decode(parts[2]["data"]) == frame_path.read_bytes()

    interactions = pytest.importorskip("google.genai.interactions")
    request = {key: value for key, value in calls.requests[0].items() if key != "timeout"}
    interactions.CreateModelInteraction.model_validate(request)


def test_attempts_and_retry_pauses_are_measured(config: AiReviewConfig) -> None:
    from app.services.timings import Timings, measuring

    clock = Clock()
    calls = FakeInteractions([SdkError(503, "UNAVAILABLE"), interaction()])
    model = _model(config, FakeFiles(states=["ACTIVE"]), calls, clock=clock)
    timings = Timings(clock=clock.time)

    with measuring(timings):
        _generate(model)

    data = timings.as_dict()
    assert [(a["model"], a["attempt"], a["result"]) for a in data["gemini_attempts"]] == [
        ("gemini-3.8-flash", 1, "503"),
        ("gemini-3.8-flash", 2, "ok"),
    ]
    assert data["gemini_attempts"][0]["google_status"] == "UNAVAILABLE"
    names = [item["name"] for item in data["steps"]]
    assert names.count("gemini.generate") == 2
    assert "gemini.retry_sleep" in names
    assert {"gemini.upload", "gemini.wait_active", "gemini.delete"} <= set(names)
    sleep = next(item for item in data["steps"] if item["name"] == "gemini.retry_sleep")
    assert sleep["sec"] == config.retry_delays_sec[0]


# ---------- лимиты бесплатного уровня (model_quota) ----------


def _quota(tmp_path: Path, clock: Clock, *, rpm: int = 5, rpd: int = 20) -> Any:
    import datetime as dt
    from zoneinfo import ZoneInfo

    from app.core.ai_config import ModelLimit, QuotaConfig
    from app.services.model_quota import ModelQuota

    # Часы квоты — «настенные»: 24.11.2026 10:00 по Лос-Анджелесу плюс время теста.
    base = dt.datetime(2026, 11, 24, 10, 0, tzinfo=ZoneInfo("America/Los_Angeles")).timestamp()
    config = QuotaConfig(
        reset_timezone="America/Los_Angeles",
        state_file="tmp/q.json",
        rpm_max_wait_sec=15,
        models={
            "gemini-3.6-flash": ModelLimit(rpm=rpm, rpd=rpd),
            "gemini-3.8-flash": ModelLimit(rpm=rpm, rpd=rpd),
        },
    )
    return ModelQuota(
        config, tmp_path / "q.json", clock=lambda: base + clock.now, sleep=clock.sleep
    )


def _quota_model(config: AiReviewConfig, calls: FakeInteractions, quota: Any, clock: Clock) -> Any:
    return GeminiVideoModel(
        api_key="k",
        model="gemini-3.6-flash",
        fallback_models=("gemini-3.8-flash",),
        config=config,
        client=SimpleNamespace(files=FakeFiles(states=["ACTIVE"]), interactions=calls),
        sleep=clock.sleep,
        clock=clock.time,
        quota=quota,
    )


def test_daily_quota_429_blocks_model_until_reset_and_after_restart(
    config: AiReviewConfig, tmp_path: Path
) -> None:
    clock = Clock()
    quota = _quota(tmp_path, clock)
    daily = SdkError(
        429,
        "RESOURCE_EXHAUSTED",
        "Quota exceeded for metric generate_content_free_tier_requests, limit: 20, "
        "quotaId: GenerateRequestsPerDayPerProjectPerModel-FreeTier. Please retry in 41s.",
    )
    calls = FakeInteractions([daily, interaction(), interaction()])

    _generate(_quota_model(config, calls, quota, clock))

    assert [r["model"] for r in calls.requests] == ["gemini-3.6-flash", "gemini-3.8-flash"]
    # Не «подождать 41 с», а до полуночи по Лос-Анджелесу.
    assert quota.state("gemini-3.6-flash").exhausted_until is not None
    assert quota.state("gemini-3.6-flash").exhausted_until - quota._clock() > 3600
    # Перезапуск воркера: новый клиент и новая квота читают тот же файл.
    restarted = _quota(tmp_path, clock)
    second = FakeInteractions([interaction()])
    _generate(_quota_model(config, second, restarted, clock))
    assert [r["model"] for r in second.requests] == ["gemini-3.8-flash"]


def test_full_minute_limit_sends_request_to_next_model_and_is_measured(
    config: AiReviewConfig, tmp_path: Path
) -> None:
    from app.services.timings import Timings, measuring

    clock = Clock()
    quota = _quota(tmp_path, clock, rpm=1)
    assert quota.acquire("gemini-3.6-flash", max_wait=0)  # минута занята другим запросом
    calls = FakeInteractions([interaction()])
    timings = Timings(clock=clock.time)

    with measuring(timings):
        _generate(_quota_model(config, calls, quota, clock))

    assert [r["model"] for r in calls.requests] == ["gemini-3.8-flash"]
    attempts = timings.as_dict()["gemini_attempts"]
    assert attempts[0]["model"] == "gemini-3.6-flash" and attempts[0]["result"] == "rpm_full"
    assert attempts[-1] == {
        "model": "gemini-3.8-flash",
        "attempt": 1,
        "sec": 0.0,
        "result": "ok",
        "minute_requests": 1,
    }
    assert quota.state("gemini-3.8-flash").requests_today == 1


def test_local_daily_counter_stops_requests_at_rpd(config: AiReviewConfig, tmp_path: Path) -> None:
    clock = Clock()
    quota = _quota(tmp_path, clock, rpd=1)
    calls = FakeInteractions([interaction(), interaction()])
    model = _quota_model(config, calls, quota, clock)

    _generate(model, times=2)

    # Первый ответ исчерпал rpd=1 у основной: второй запрос сразу к запасной.
    assert [r["model"] for r in calls.requests] == ["gemini-3.6-flash", "gemini-3.8-flash"]


def test_review_does_not_start_when_all_daily_quotas_are_used(
    config: AiReviewConfig, tmp_path: Path
) -> None:
    clock = Clock()
    quota = _quota(tmp_path, clock)
    model = _quota_model(config, FakeInteractions([]), quota, clock)
    model.ensure_available()

    quota.mark_daily_exhausted("gemini-3.6-flash")
    model.ensure_available()  # вторая ещё есть
    quota.mark_daily_exhausted("gemini-3.8-flash")

    with pytest.raises(ServiceOverloadedError):
        model.ensure_available()
