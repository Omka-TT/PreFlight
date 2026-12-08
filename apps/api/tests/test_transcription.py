import base64
import json
from pathlib import Path

import httpx
import pytest

from app.core.ai_config import TranscriptionConfig
from app.schemas.review import Transcript, Word
from app.services.external import ExternalServiceError
from app.services.transcription import (
    CloudflareTranscriber,
    GroqTranscriber,
    speech_metrics,
    transcript_lines,
)

CONFIG = TranscriptionConfig(
    endpoint="https://api.groq.test/openai/v1/audio/transcriptions",
    cloudflare_endpoint="https://api.cloudflare.test/accounts/{account_id}/ai/run/{model}",
    max_file_mb=1,
    timeout_sec=5,
    max_attempts=3,
    backoff_sec=0.5,
    max_retry_after_sec=10,
)

GROQ_BODY = {
    "text": "Привет, это тест",
    "language": "Russian",
    "duration": 3.2,
    "segments": [{"id": 0, "start": 0.0, "end": 3.2, "text": "Привет, это тест"}],
    "words": [
        {"word": "тест", "start": 1.6, "end": 2.0},
        {"word": "Привет,", "start": 0.4, "end": 0.9},
        {"word": "это", "start": 1.1, "end": 1.4},
    ],
}


@pytest.fixture
def audio(tmp_path: Path) -> Path:
    path = tmp_path / "audio.wav"
    path.write_bytes(b"RIFF" + b"\0" * 2000)
    return path


def _transcriber(handler: httpx.MockTransport, sleeps: list[float]) -> GroqTranscriber:
    return GroqTranscriber(
        api_key="test-key",
        model="whisper-large-v3",
        config=CONFIG,
        client=httpx.Client(transport=handler),
        sleep=sleeps.append,
    )


def test_request_and_response_are_mapped(audio: Path) -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=GROQ_BODY)

    transcript = _transcriber(httpx.MockTransport(handle), []).transcribe(audio, "ru")

    request = seen[0]
    body = request.content.decode("utf-8", errors="replace")
    assert request.headers["authorization"] == "Bearer test-key"
    assert 'name="model"\r\n\r\nwhisper-large-v3' in body
    assert 'name="response_format"\r\n\r\nverbose_json' in body
    assert body.count('name="timestamp_granularities[]"') == 2
    assert 'name="language"\r\n\r\nru' in body
    assert [word.word for word in transcript.words] == ["Привет,", "это", "тест"]
    assert transcript.words[0].start == 0.4
    assert transcript.duration_sec == 3.2


def test_language_is_omitted_for_auto_detection(audio: Path) -> None:
    seen: list[bytes] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request.content)
        return httpx.Response(200, json=GROQ_BODY)

    _transcriber(httpx.MockTransport(handle), []).transcribe(audio, None)

    assert b'name="language"' not in seen[0]


def test_rate_limit_is_retried_with_retry_after(audio: Path) -> None:
    responses = iter(
        [
            httpx.Response(429, headers={"retry-after": "3"}, json={"error": "rate"}),
            httpx.Response(503, json={"error": "busy"}),
            httpx.Response(200, json=GROQ_BODY),
        ]
    )
    sleeps: list[float] = []

    transcript = _transcriber(httpx.MockTransport(lambda _r: next(responses)), sleeps).transcribe(
        audio, "ru"
    )

    assert len(transcript.words) == 3
    assert sleeps == [3.0, 1.0]


def test_bad_key_is_not_retried(audio: Path) -> None:
    calls: list[int] = []

    def handle(_request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(401, json={"error": "invalid key"})

    with pytest.raises(ExternalServiceError) as error:
        _transcriber(httpx.MockTransport(handle), []).transcribe(audio, "ru")

    assert len(calls) == 1
    assert "GROQ_API_KEY" in error.value.message
    assert error.value.retryable is False


def test_forbidden_keeps_groq_reason_for_the_log(audio: Path) -> None:
    body = {
        "error": {
            "message": "Organization  restricted for key gsk_abcdefghijklmnop1234",
            "type": "permissions_error",
        }
    }

    with pytest.raises(ExternalServiceError) as error:
        _transcriber(httpx.MockTransport(lambda _r: httpx.Response(403, json=body)), []).transcribe(
            audio, "ru"
        )

    fields = error.value.log_fields()
    assert error.value.code == "configuration" and not error.value.retryable
    assert fields["http_status"] == 403
    assert fields["provider_status"] == "permissions_error"
    assert fields["reason"] == "Organization restricted for key [ключ скрыт]"
    assert "403" in error.value.message


def test_forbidden_html_page_is_shortened(audio: Path) -> None:
    page = "<html>Access denied " + "x" * 1000 + "</html>"

    with pytest.raises(ExternalServiceError) as error:
        _transcriber(httpx.MockTransport(lambda _r: httpx.Response(403, text=page)), []).transcribe(
            audio, "ru"
        )

    reason = error.value.log_fields()["reason"]
    assert isinstance(reason, str) and reason.startswith("<html>Access denied")
    assert len(reason) == 300


def test_network_failure_gives_up_after_attempts(audio: Path) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("нет сети", request=request)

    sleeps: list[float] = []
    with pytest.raises(ExternalServiceError) as error:
        _transcriber(httpx.MockTransport(handle), sleeps).transcribe(audio, "ru")

    assert error.value.retryable is True
    assert sleeps == [0.5, 1.0]


def test_too_large_audio_is_rejected_before_upload(tmp_path: Path) -> None:
    big = tmp_path / "big.wav"
    big.write_bytes(b"\0" * (2 * 1024 * 1024))

    def handle(_request: httpx.Request) -> httpx.Response:
        raise AssertionError("запрос не должен уходить")

    with pytest.raises(ExternalServiceError) as error:
        _transcriber(httpx.MockTransport(handle), []).transcribe(big, "ru")

    assert "предел 1 МБ" in error.value.message


def test_unparseable_response_is_an_error(audio: Path) -> None:
    body = {"text": "x", "words": [{"word": "x", "start": "abc", "end": 1}]}

    with pytest.raises(ExternalServiceError):
        _transcriber(
            httpx.MockTransport(lambda _r: httpx.Response(200, content=json.dumps(body))), []
        ).transcribe(audio, "ru")


def _transcript(words: list[tuple[str, float, float]]) -> Transcript:
    return Transcript(
        language="ru",
        text="",
        words=[Word(word=w, start=s, end=e) for w, s, e in words],
    )


def test_speech_metrics() -> None:
    transcript = _transcript(
        [("раз", 0.5, 1.0), ("два", 0.9, 1.5), ("три", 2.5, 3.0), ("четыре", 10.0, 11.0)]
    )

    metrics = speech_metrics(transcript, duration_sec=30.0, hook_seconds=3.0)

    assert metrics.word_count == 4
    assert metrics.words_per_minute == 8.0
    assert metrics.first_word_sec == 0.5
    # Речь: 0.5-1.5, 2.5-3.0, 10-11 => 2.5 с из 30.
    assert metrics.speech_ratio == pytest.approx(2.5 / 30, abs=0.001)
    assert metrics.words_in_hook == 3


def test_speech_metrics_without_speech() -> None:
    metrics = speech_metrics(None, duration_sec=10.0, hook_seconds=3.0)

    assert metrics.word_count == 0
    assert metrics.words_per_minute is None
    assert metrics.first_word_sec is None


def test_transcript_lines_break_on_pauses() -> None:
    transcript = _transcript([("Привет", 0.0, 0.4), ("всем", 0.5, 0.8), ("Итак", 2.0, 2.3)])

    assert transcript_lines(transcript) == ["[0.0] Привет всем", "[2.0] Итак"]
    assert transcript_lines(None) == []


# --- Cloudflare Workers AI ---------------------------------------------------------


CF_MODEL = "@cf/openai/whisper-large-v3-turbo"
CF_BODY = {
    "success": True,
    "errors": [],
    "result": {
        "text": "Привет, это тест",
        "transcription_info": {"language": "ru", "duration": 3.2},
        "segments": [
            {
                "start": 0.4,
                "end": 1.4,
                "text": "Привет, это",
                "words": [
                    {"word": " это", "start": 1.1, "end": 1.4},
                    {"word": " Привет,", "start": 0.4, "end": 0.9},
                ],
            },
            {
                "start": 1.6,
                "end": 2.0,
                "text": "тест",
                "words": [{"word": "тест", "start": 1.6, "end": 2.0}],
            },
        ],
    },
}


def _cloudflare(handler: httpx.MockTransport, sleeps: list[float]) -> CloudflareTranscriber:
    return CloudflareTranscriber(
        account_id="acc123",
        api_key="cf-token",
        model=CF_MODEL,
        config=CONFIG,
        client=httpx.Client(transport=handler),
        sleep=sleeps.append,
    )


def test_cloudflare_request_and_words_from_segments(audio: Path) -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=CF_BODY)

    transcriber = _cloudflare(httpx.MockTransport(handle), [])
    transcript = transcriber.transcribe(audio, "ru")

    request = seen[0]
    assert str(request.url) == f"https://api.cloudflare.test/accounts/acc123/ai/run/{CF_MODEL}"
    assert request.headers["authorization"] == "Bearer cf-token"
    payload = json.loads(request.content)
    assert payload["language"] == "ru" and payload["task"] == "transcribe"
    assert base64.b64decode(payload["audio"]) == audio.read_bytes()
    assert [word.word for word in transcript.words] == ["Привет,", "это", "тест"]
    assert transcript.duration_sec == 3.2 and transcript.language == "ru"
    assert transcriber.model == CF_MODEL


def test_cloudflare_language_omitted_for_auto_detection(audio: Path) -> None:
    seen: list[bytes] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request.content)
        return httpx.Response(200, json=CF_BODY)

    _cloudflare(httpx.MockTransport(handle), []).transcribe(audio, None)
    assert "language" not in json.loads(seen[0])


def test_cloudflare_daily_allocation_is_quota_and_not_retried(audio: Path) -> None:
    calls: list[int] = []
    body = {
        "success": False,
        "errors": [
            {
                "code": 4006,
                "message": "you have used up your daily free allocation of 10,000 neurons",
            }
        ],
    }

    def handle(_request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(429, json=body)

    with pytest.raises(ExternalServiceError) as error:
        _cloudflare(httpx.MockTransport(handle), []).transcribe(audio, "ru")

    assert len(calls) == 1
    assert error.value.code == "quota_exceeded" and not error.value.retryable
    assert error.value.log_fields()["provider_status"] == "4006"
    assert error.value.service == "Cloudflare"


def test_cloudflare_busy_is_retried(audio: Path) -> None:
    responses = iter(
        [
            httpx.Response(503, json={"errors": [{"code": 3040, "message": "busy"}]}),
            httpx.Response(200, json=CF_BODY),
        ]
    )
    sleeps: list[float] = []
    transcript = _cloudflare(httpx.MockTransport(lambda _r: next(responses)), sleeps).transcribe(
        audio, "ru"
    )
    assert len(transcript.words) == 3 and sleeps == [0.5]


def test_cloudflare_bad_token(audio: Path) -> None:
    body = {"success": False, "errors": [{"code": 10000, "message": "Authentication error"}]}
    with pytest.raises(ExternalServiceError) as error:
        _cloudflare(httpx.MockTransport(lambda _r: httpx.Response(401, json=body)), []).transcribe(
            audio, "ru"
        )
    assert "CLOUDFLARE_AI_TOKEN" in error.value.message
    assert error.value.code == "configuration"


def test_cloudflare_unsuccessful_envelope_is_invalid(audio: Path) -> None:
    body = {"success": False, "errors": [], "result": None}
    with pytest.raises(ExternalServiceError) as error:
        _cloudflare(httpx.MockTransport(lambda _r: httpx.Response(200, json=body)), []).transcribe(
            audio, "ru"
        )
    assert error.value.code == "invalid_response"
