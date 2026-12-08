"""Оценка ролика моделью Gemini по рубрике: запрос, проверка ответа, фильтр обещаний.

SDK Gemini спрятан за интерфейсом VideoModel (см. services/gemini_client.py), поэтому
логика повторов и проверки тестируется без сети.
"""

import json
import logging
import re
from collections.abc import Iterator, Sequence
from contextlib import AbstractContextManager, ExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel, ValidationError

from app.core.ai_config import AiConfig
from app.core.locale import Locale
from app.schemas.analysis import VideoAnalysis
from app.schemas.review import AiReviewResult, SpeechMetrics, Transcript
from app.services.ai_prompts import build_prompt, system_instruction
from app.services.external import ExternalServiceError
from app.services.ffmpeg_tools import aspect_label
from app.services.report_texts import texts
from app.services.transcription import transcript_lines

logger = logging.getLogger(__name__)

SERVICE = "Gemini"
NEUTRAL_TEXT = "Формулировка скрыта: в ней было обещание результата."

# Ключевые слова JSON Schema, которые понимает Gemini (ai.google.dev, «Structured output»).
_SCHEMA_KEYS = {
    "type",
    "title",
    "description",
    "properties",
    "required",
    "additionalProperties",
    "enum",
    "format",
    "minimum",
    "maximum",
    "items",
    "prefixItems",
    "minItems",
    "maxItems",
}


@dataclass(frozen=True)
class FrameImage:
    """Кадр, который модель получает отдельным изображением (номер с 1)."""

    number: int
    time_sec: float
    path: Path


@dataclass(frozen=True)
class ModelReply:
    text: str
    input_tokens: int | None
    output_tokens: int | None
    model_version: str


class VideoSession(Protocol):
    """Один загруженный ролик, к которому можно обратиться несколько раз."""

    def generate(
        self,
        *,
        system_instruction: str,
        prompt: str,
        frames: Sequence[FrameImage] | None = None,
    ) -> ModelReply:
        """frames — кадры к этому запросу; None — кадры, переданные в open_video."""
        ...


class VideoModel(Protocol):
    @property
    def model(self) -> str: ...

    def ensure_available(self) -> None:
        """ServiceOverloadedError, если заведомо нечем ответить (квоты исчерпаны)."""
        ...

    def open_video(
        self,
        video_path: Path,
        mime_type: str,
        *,
        response_schema: dict[str, Any],
        frames: Sequence[FrameImage] = (),
    ) -> AbstractContextManager[VideoSession]:
        """Загружает ролик (и прикладывает кадры); при выходе файл удаляется из сервиса."""
        ...


@dataclass
class AiReviewOutcome:
    result: AiReviewResult
    calls: int
    input_tokens: int | None
    output_tokens: int | None
    model_version: str
    sanitized_texts: int = 0
    rejections: list[str] = field(default_factory=list)


def gemini_schema(model: type[BaseModel]) -> dict[str, Any]:
    """JSON Schema модели Pydantic без $ref и без ключей, которые Gemini не понимает."""
    raw = model.model_json_schema()
    defs: dict[str, Any] = raw.get("$defs", {})

    def convert(node: Any) -> Any:
        if isinstance(node, list):
            return [convert(item) for item in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            return convert(defs[node["$ref"].rsplit("/", 1)[-1]])
        if "anyOf" in node:
            variants = [convert(item) for item in node["anyOf"]]
            types = [item.get("type") for item in variants]
            non_null = [item for item in variants if item.get("type") != "null"]
            if len(non_null) == 1 and "null" in types:
                merged = dict(non_null[0])
                merged["type"] = [merged["type"], "null"]
                if "description" in node:
                    merged["description"] = node["description"]
                return merged
        result: dict[str, Any] = {}
        for key, value in node.items():
            if key not in _SCHEMA_KEYS:
                continue
            if key == "properties":
                result[key] = {name: convert(prop) for name, prop in value.items()}
            else:
                result[key] = convert(value)
        return result

    return dict(convert(raw))


def _postprocess(
    result: AiReviewResult, frame_count: int, loudness_patterns: tuple[str, ...]
) -> AiReviewResult:
    """Проверки, которые схема не выражает.

    - Положение субтитров должно опираться на существующие номера кадров, иначе «не уверен».
    - Из проблем звука на слух убираются выводы о громкости: её измеряет код.
    """
    obs = result.observations
    frames = sorted({n for n in obs.subtitles_position_frames if 1 <= n <= frame_count})
    position = obs.subtitles_position
    if obs.burned_subtitles == "no":
        position, frames = "none", []
    elif position in {"top", "center", "bottom", "mixed"} and not frames:
        position = "unsure"
    compiled = [re.compile(pattern, re.IGNORECASE) for pattern in loudness_patterns]
    issues = [
        issue for issue in obs.audio_issues if not any(regex.search(issue) for regex in compiled)
    ]
    updated = obs.model_copy(
        update={
            "subtitles_position": position,
            "subtitles_position_frames": frames,
            "audio_issues": issues,
        }
    )
    return result.model_copy(update={"observations": updated})


def frame_images(analysis: VideoAnalysis) -> list[FrameImage]:
    return [
        FrameImage(number=index, time_sec=frame.time_sec, path=frame.path)
        for index, frame in enumerate(analysis.artifacts.frames, start=1)
    ]


def find_promises(texts: list[str], patterns: tuple[str, ...]) -> list[str]:
    compiled = [re.compile(pattern, re.IGNORECASE) for pattern in patterns]
    return [text for text in texts if any(regex.search(text) for regex in compiled)]


def _sanitize(
    result: AiReviewResult, patterns: tuple[str, ...], neutral: str = NEUTRAL_TEXT
) -> tuple[AiReviewResult, int]:
    """Последняя линия защиты: заменяет тексты с обещаниями нейтральной фразой."""
    compiled = [re.compile(pattern, re.IGNORECASE) for pattern in patterns]
    replaced = 0

    def clean(value: Any) -> Any:
        nonlocal replaced
        if isinstance(value, str) and any(regex.search(value) for regex in compiled):
            replaced += 1
            return neutral
        if isinstance(value, list):
            return [clean(item) for item in value]
        if isinstance(value, dict):
            return {key: clean(item) for key, item in value.items()}
        return value

    cleaned = clean(result.model_dump())
    return AiReviewResult.model_validate(cleaned), replaced


def metrics_for_prompt(analysis: VideoAnalysis, speech: SpeechMetrics, language: str | None) -> str:
    """Измеренные метрики в компактном JSON для модели (без путей к файлам)."""
    probe = analysis.probe
    metrics = analysis.metrics
    data: dict[str, Any] = {
        "duration_sec": round(probe.duration_sec, 2),
        "resolution": f"{probe.width}x{probe.height}",
        # Формат кадра (правило 13 рубрики): советы по композиции и тексту — под него.
        "aspect_ratio": aspect_label(probe.width, probe.height),
        "orientation": probe.orientation,
        "has_audio": probe.has_audio,
        "language_hint": language or "auto",
        "speech": speech.model_dump(),
    }
    if metrics.cuts is not None:
        data["cuts_estimate"] = {
            "count": metrics.cuts.cut_count,
            "times_sec": metrics.cuts.cut_times_sec,
            "avg_shot_length_sec": metrics.cuts.avg_shot_length_sec,
        }
    if metrics.audio is not None:
        data["audio"] = metrics.audio.model_dump(exclude={"silences"}) | {
            "silences_sec": [[item.start_sec, item.end_sec] for item in metrics.audio.silences]
        }
    if metrics.hook is not None:
        data["hook"] = metrics.hook.model_dump()
    return json.dumps(data, ensure_ascii=False)


def review_with_ai(
    video_path: Path,
    analysis: VideoAnalysis,
    transcript: Transcript | None,
    speech: SpeechMetrics,
    *,
    video_model: VideoModel,
    config: AiConfig,
    language: str | None,
    mime_type: str = "video/mp4",
    session: VideoSession | None = None,
    report_language: Locale = "ru",
    channel: dict[str, str] | None = None,
) -> AiReviewOutcome:
    """Запрашивает оценку; при невалидном JSON или обещаниях просит переделать.

    session — уже загруженный ролик (загрузка шла параллельно с анализом); без него
    ролик загружается здесь. Запрос к модели в обоих случаях одинаковый.
    """
    if analysis.probe.duration_sec > config.ai_review.max_video_sec:
        raise ExternalServiceError(
            SERVICE,
            f"Видео длиннее {config.ai_review.max_video_sec:g} с не отправляется на оценку",
            retryable=False,
            code="input_rejected",
        )

    metrics_json = metrics_for_prompt(analysis, speech, language)
    lines = transcript_lines(transcript)
    frames = frame_images(analysis)
    frame_lines = [f"Кадр {frame.number}: {frame.time_sec:.1f} с" for frame in frames]
    patterns = config.forbidden_phrases
    attempts = config.ai_review.max_attempts

    calls = 0
    input_tokens: int | None = 0
    output_tokens: int | None = 0
    rejections: list[str] = []
    correction: str | None = None
    last_valid: AiReviewResult | None = None
    model_version = video_model.model

    with ExitStack() as stack:
        if session is None:
            session = stack.enter_context(
                video_model.open_video(
                    video_path,
                    mime_type,
                    response_schema=gemini_schema(AiReviewResult),
                    frames=frames,
                )
            )
        for _attempt in _range(attempts):
            reply = session.generate(
                system_instruction=system_instruction(report_language),
                prompt=build_prompt(metrics_json, lines, frame_lines, correction, channel),
                frames=frames,
            )
            calls += 1
            model_version = reply.model_version or model_version
            input_tokens = _add(input_tokens, reply.input_tokens)
            output_tokens = _add(output_tokens, reply.output_tokens)

            try:
                result = _postprocess(
                    AiReviewResult.model_validate_json(_strip_fences(reply.text)),
                    len(frames),
                    config.loudness_patterns,
                )
            except ValidationError as exc:
                reason = _short_validation_error(exc)
                rejections.append(f"невалидный ответ: {reason}")
                logger.warning("Ответ Gemini не прошёл проверку", extra={"reason": reason})
                correction = f"ответ не соответствует схеме ({reason})"
                continue

            last_valid = result
            promises = find_promises(result.texts(), patterns)
            if not promises:
                return AiReviewOutcome(
                    result=result,
                    calls=calls,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    model_version=model_version,
                    rejections=rejections,
                )
            rejections.append(f"обещания результата: {len(promises)}")
            logger.warning("В ответе Gemini есть обещания", extra={"count": len(promises)})
            correction = (
                "в тексте есть обещания результата или просмотров, это запрещено; перепиши без них"
            )

    if last_valid is None:
        raise ExternalServiceError(
            SERVICE,
            "Модель не вернула корректный ответ. Попробуй ещё раз",
            retryable=True,
            code="invalid_response",
        )
    sanitized, replaced = _sanitize(last_valid, patterns, texts(report_language).hidden_promise)
    return AiReviewOutcome(
        result=sanitized,
        calls=calls,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        model_version=model_version,
        sanitized_texts=replaced,
        rejections=rejections,
    )


def _range(count: int) -> Iterator[int]:
    return iter(range(count))


def _add(total: int | None, value: int | None) -> int | None:
    if total is None or value is None:
        return None
    return total + value


def _strip_fences(text: str) -> str:
    """Убирает обёртку ```json ... ```, если модель её добавила."""
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = stripped.split("\n", 1)[1] if "\n" in stripped else ""
        if stripped.rstrip().endswith("```"):
            stripped = stripped.rstrip()[:-3]
    return stripped.strip()


def _short_validation_error(exc: ValidationError) -> str:
    errors = exc.errors()
    if not errors:
        return "неизвестная ошибка"
    first = errors[0]
    location = ".".join(str(part) for part in first.get("loc", ())) or "ответ"
    return f"{location}: {first.get('msg', 'ошибка')}"[:200]
