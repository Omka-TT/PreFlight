"""Клиент Gemini с подменным SDK: формат запроса, ожидание файла, удаление, ошибки."""

from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest

from app.core.ai_config import AiReviewConfig, load_ai_config
from app.services.external import ExternalServiceError
from app.services.gemini_client import GeminiVideoModel, google_error_details

REPO_CONFIG_DIR = Path(__file__).resolve().parents[3] / "config"


class SdkError(Exception):
    def __init__(self, status_code: int) -> None:
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code


@dataclass
class FakeFiles:
    states: list[str]
    deleted: list[str] = field(default_factory=list)
    uploads: list[dict[str, Any]] = field(default_factory=list)
    fail_upload: list[Exception] = field(default_factory=list)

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
        self.deleted.append(name)


@dataclass
class FakeInteractions:
    results: list[Any]
    requests: list[dict[str, Any]] = field(default_factory=list)

    def create(self, **kwargs: Any) -> Any:
        self.requests.append(kwargs)
        item = self.results.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def interaction(text: str = '{"ok": true}', status: str = "completed") -> Any:
    return SimpleNamespace(
        status=status,
        output_text=text,
        model="gemini-3.8-flash",
        usage=SimpleNamespace(
            total_input_tokens=1200, total_output_tokens=300, total_thought_tokens=50
        ),
    )


@pytest.fixture(scope="module")
def config() -> AiReviewConfig:
    return load_ai_config(REPO_CONFIG_DIR).ai_review


def _model(config: AiReviewConfig, files: FakeFiles, calls: FakeInteractions) -> GeminiVideoModel:
    client = SimpleNamespace(files=files, interactions=calls)
    clock = iter(float(i) for i in range(1000))
    return GeminiVideoModel(
        api_key="k",
        model="gemini-3.8-flash",
        config=config,
        client=client,
        sleep=lambda _s: None,
        clock=lambda: next(clock),
    )


def test_request_uses_low_resolution_strict_json_and_no_storage(config: AiReviewConfig) -> None:
    files = FakeFiles(states=["PROCESSING", "PROCESSING", "ACTIVE"])
    calls = FakeInteractions([interaction()])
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
    assert "temperature" not in request["generation_config"]
    assert request["generation_config"]["thinking_level"] == config.thinking_level
    assert files.uploads == [{"file": "clip.mov", "mime_type": "video/quicktime"}]
    assert files.deleted == ["files/abc"]
    assert reply.input_tokens == 1200
    assert reply.output_tokens == 350
    assert reply.model_version == "gemini-3.8-flash"


def test_file_is_deleted_when_generation_fails(config: AiReviewConfig) -> None:
    files = FakeFiles(states=["ACTIVE"])
    calls = FakeInteractions([SdkError(400)])
    model = _model(config, files, calls)

    with (
        pytest.raises(ExternalServiceError) as error,
        model.open_video(Path("c.mp4"), "video/mp4", response_schema={}) as session,
    ):
        session.generate(system_instruction="s", prompt="p")

    assert error.value.retryable is False
    assert files.deleted == ["files/abc"]


def test_server_errors_are_retried(config: AiReviewConfig) -> None:
    files = FakeFiles(states=["ACTIVE"])
    calls = FakeInteractions([SdkError(503), SdkError(429), interaction()])
    model = _model(config, files, calls)

    with model.open_video(Path("c.mp4"), "video/mp4", response_schema={}) as session:
        session.generate(system_instruction="s", prompt="p")

    assert len(calls.requests) == 3


def test_bad_key_is_reported_without_retry(config: AiReviewConfig) -> None:
    files = FakeFiles(states=["ACTIVE"], fail_upload=[SdkError(403)])
    model = _model(config, files, FakeInteractions([]))

    with (
        pytest.raises(ExternalServiceError) as error,
        model.open_video(Path("c.mp4"), "video/mp4", response_schema={}),
    ):
        pass

    assert "GEMINI_API_KEY" in error.value.message
    assert files.deleted == []


def test_failed_file_processing_is_an_error(config: AiReviewConfig) -> None:
    files = FakeFiles(states=["PROCESSING", "FAILED"])
    model = _model(config, files, FakeInteractions([]))

    with (
        pytest.raises(ExternalServiceError),
        model.open_video(Path("c.mp4"), "video/mp4", response_schema={}),
    ):
        pass

    assert files.deleted == ["files/abc"]


def test_incomplete_interaction_is_an_error(config: AiReviewConfig) -> None:
    files = FakeFiles(states=["ACTIVE"])
    calls = FakeInteractions([interaction(status="incomplete")])
    model = _model(config, files, calls)

    with (
        pytest.raises(ExternalServiceError) as error,
        model.open_video(Path("c.mp4"), "video/mp4", response_schema={}) as session,
    ):
        session.generate(system_instruction="s", prompt="p")

    assert error.value.retryable is True


def test_request_shape_is_accepted_by_sdk_models(config: AiReviewConfig) -> None:
    """Запрос проходит проверку моделями самого google-genai (если пакет установлен)."""
    interactions = pytest.importorskip("google.genai.interactions")
    files = FakeFiles(states=["ACTIVE"])
    calls = FakeInteractions([interaction()])
    model = _model(config, files, calls)

    with model.open_video(
        Path("c.mp4"), "video/mp4", response_schema={"type": "object"}
    ) as session:
        session.generate(system_instruction="s", prompt="p")

    request = {key: value for key, value in calls.requests[0].items() if key != "timeout"}
    parsed = interactions.CreateModelInteraction.model_validate(request)
    dumped = parsed.model_dump(by_alias=True, exclude_none=True)
    assert dumped["response_format"]["schema"] == {"type": "object"}
    assert dumped["input"][0]["resolution"] == "low"


def test_google_error_text_is_reported_without_key(config: AiReviewConfig) -> None:
    class InteractionsError(Exception):
        status_code = 400
        body: ClassVar[dict[str, Any]] = {
            "error": {
                "code": 400,
                "status": "INVALID_ARGUMENT",
                "message": "Invalid value at 'generation_config.thinking_level' "
                "(key AIzaSyA1234567890abcdefghijklmnop)",
            }
        }

    files = FakeFiles(states=["ACTIVE"])
    calls = FakeInteractions([InteractionsError("bad")])
    model = _model(config, files, calls)

    with (
        pytest.raises(ExternalServiceError) as error,
        model.open_video(Path("c.mp4"), "video/mp4", response_schema={}) as session,
    ):
        session.generate(system_instruction="s", prompt="секретный транскрипт")

    details = error.value.details
    assert details["http_status"] == 400
    assert details["status"] == "INVALID_ARGUMENT"
    assert "thinking_level" in str(details["message"])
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
