"""Полная проверка готового видео (режим A): пайплайн → речь → Gemini → балл → отчёт.

Работает с локальным файлом и временным каталогом. Запись в БД, кеш и очередь —
services/processing.py. Видео и аудио не копируются за пределы workdir и не пишутся в лог.
"""

import contextvars
import datetime as dt
import logging
import math
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from app.core.ai_config import AiConfig
from app.core.locale import Locale
from app.core.pipeline_config import PipelineConfig
from app.core.pricing import price_at, token_cost
from app.core.scoring_config import ScoringConfig
from app.schemas.analysis import VideoAnalysis, VideoProbe
from app.schemas.review import (
    AiReviewResult,
    CostEstimate,
    ReviewReport,
    SpeechMetrics,
    Transcript,
    Usage,
)
from app.services.ai_prompts import rubric_version
from app.services.ai_review import AiReviewOutcome, VideoModel, gemini_schema, review_with_ai
from app.services.scoring import build_report
from app.services.timings import step as timed
from app.services.transcription import Transcriber, speech_metrics
from app.services.video_pipeline import (
    VideoValidationError,
    analyze_video,
    frame_timestamps,
    make_model_copy,
    needs_model_copy,
    probe_video,
    validate_probe,
)

logger = logging.getLogger(__name__)

MIME_TYPES = {".mp4": "video/mp4", ".mov": "video/quicktime"}

# Шаги для экрана обработки: воркер показывает их пользователю.
ReviewStep = Literal["probe", "analyze", "transcribe", "ai_review", "report"]


class ReviewCancelled(Exception):
    """Пользователь отказался от прогона после оценки стоимости."""


@dataclass(frozen=True)
class ReviewRun:
    """Отчёт и всё, что нужно сохранить: слова речи и входы для пересчёта формулы."""

    report: ReviewReport
    transcript: Transcript | None
    analysis: VideoAnalysis
    speech: SpeechMetrics
    ai_result: AiReviewResult
    duration_sec: float

    def inputs(self, language: str | None) -> dict[str, Any]:
        """Входы формулы без путей к временным файлам и без слов речи."""
        return {
            "analysis": self.analysis.model_dump(mode="json", exclude={"artifacts"}),
            "speech": self.speech.model_dump(mode="json"),
            "ai_result": self.ai_result.model_dump(mode="json"),
            "language": language,
        }


@dataclass(frozen=True)
class ReviewDeps:
    transcriber: Transcriber
    whisper_model: str
    video_model: VideoModel
    # TRANSCRIPTION_PROVIDER: по нему считается цена распознавания речи.
    transcription_provider: str = "groq"


def estimate_cost(duration_sec: float, config: AiConfig, image_count: int = 0) -> CostEstimate:
    """Оценка стоимости до вызова платных API (цены и токены — из config/ai.yaml)."""
    cost = config.cost
    billed = max(duration_sec, cost.whisper_min_billed_sec)
    whisper_usd = billed / 3600 * cost.whisper_usd_per_hour

    frames = math.ceil(duration_sec * config.ai_review.fps)
    video_tokens = frames * cost.gemini_tokens_per_frame_low
    audio_tokens = math.ceil(duration_sec * cost.gemini_audio_tokens_per_sec)
    image_tokens = image_count * cost.gemini_tokens_per_image_low
    # Один запрос; при повторах (невалидный ответ, обещания) расход растёт кратно.
    input_tokens = video_tokens + audio_tokens + image_tokens + cost.gemini_prompt_tokens_estimate
    output_tokens = cost.gemini_output_tokens_estimate
    gemini_usd = (
        input_tokens * cost.gemini_input_usd_per_million
        + output_tokens * cost.gemini_output_usd_per_million
    ) / 1_000_000
    return CostEstimate(
        duration_sec=round(duration_sec, 2),
        whisper_billed_sec=round(billed, 2),
        whisper_usd=round(whisper_usd, 5),
        gemini_input_tokens=input_tokens,
        gemini_output_tokens=output_tokens,
        gemini_usd=round(gemini_usd, 5),
        total_usd=round(whisper_usd + gemini_usd, 5),
    )


@dataclass(frozen=True)
class ActualCost:
    transcription_usd: float | None
    gemini_usd: float | None

    @property
    def total_usd(self) -> float | None:
        if self.transcription_usd is None or self.gemini_usd is None:
            return None
        return round(self.transcription_usd + self.gemini_usd, 5)


def actual_cost(
    *,
    provider: str,
    audio_sec: float,
    model: str | None,
    input_tokens: int | None,
    output_tokens: int | None,
    config: AiConfig,
    moment: dt.datetime,
) -> ActualCost:
    """Расход проверки по фактическим данным.

    Токены — сумма всех вызовов Gemini проверки (повторы при невалидном ответе включены);
    ответы 503/429 и таймауты токенов не возвращают и здесь не считаются. Цена — модели,
    которая ответила (запасной, если основная была перегружена), на день проверки."""
    cost = config.cost
    speech = cost.transcription_prices.get(provider)
    transcription: float | None
    if audio_sec <= 0:
        transcription = 0.0
    elif speech is None:
        logger.warning("Нет цены распознавания речи", extra={"provider": provider})
        transcription = None
    else:
        transcription = round(max(audio_sec, speech.min_billed_sec) / 60 * speech.usd_per_minute, 6)
    price = price_at(cost.gemini_prices, model, moment)
    gemini: float | None
    if not input_tokens and not output_tokens:
        gemini = 0.0
    elif price is None:
        logger.warning("Нет цены модели Gemini в config/ai.yaml", extra={"model": model})
        gemini = None
    else:
        gemini = round(
            token_cost(price, input_tokens=input_tokens or 0, output_tokens=output_tokens or 0),
            6,
        )
    return ActualCost(transcription_usd=transcription, gemini_usd=gemini)


def _analyze_and_review(
    source: Path,
    workdir: Path,
    *,
    probe: VideoProbe,
    model_source: Path,
    deps: ReviewDeps,
    pipeline_config: PipelineConfig,
    ai_config: AiConfig,
    language: str | None,
    mime_type: str,
    step: Callable[[ReviewStep], None],
    report_language: Locale = "ru",
    channel: dict[str, str] | None = None,
) -> tuple[Transcript | None, VideoAnalysis, SpeechMetrics, AiReviewOutcome]:
    """Анализ, речь и загрузка ролика в Gemini идут одновременно, затем запрос к модели.

    Основной поток загружает ролик в Gemini и ждёт его обработки; пайплайн (ffmpeg,
    склейки) идёт в отдельном потоке, распознавание речи — в третьем, как только готово
    аудио. Запрос к модели тот же, что и при последовательной работе: он отправляется,
    когда готовы кадры, метрики и речь. model_source — файл для Gemini: сам ролик или его
    копия в MP4; анализ всегда идёт по исходнику. on_step вызывается только из основного потока
    (сессия БД воркера не потокобезопасна). При ошибке пул дожидается запущенных шагов,
    затем ролик удаляется из Gemini и ошибка пробрасывается.
    """
    transcripts: list[Future[Transcript]] = []

    def transcribe(audio_path: Path) -> Transcript:
        with timed("transcribe"):
            return deps.transcriber.transcribe(audio_path, language)

    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="review") as pool:

        def audio_ready(audio_path: Path) -> None:
            transcripts.append(pool.submit(contextvars.copy_context().run, transcribe, audio_path))

        def analyze() -> VideoAnalysis:
            with timed("analyze"):
                return analyze_video(
                    source,
                    "review",
                    workdir,
                    pipeline_config,
                    probe=probe,
                    parallel=True,
                    on_audio_ready=audio_ready,
                )

        analysis_future = pool.submit(contextvars.copy_context().run, analyze)
        with deps.video_model.open_video(
            model_source, mime_type, response_schema=gemini_schema(AiReviewResult)
        ) as session:
            analysis = analysis_future.result()
            transcript = transcripts[0].result() if transcripts else None
            if transcript is not None:
                logger.info(
                    "Речь распознана",
                    extra={"words": len(transcript.words), "language": transcript.language},
                )
            speech = speech_metrics(
                transcript, analysis.probe.duration_sec, pipeline_config.extraction.hook_seconds
            )
            step("ai_review")
            with timed("gemini"):
                outcome = review_with_ai(
                    model_source,
                    analysis,
                    transcript,
                    speech,
                    video_model=deps.video_model,
                    config=ai_config,
                    language=language,
                    mime_type=mime_type,
                    session=session,
                    report_language=report_language,
                    channel=channel,
                )
    return transcript, analysis, speech, outcome


def run_review(
    source: Path,
    workdir: Path,
    *,
    deps: ReviewDeps,
    pipeline_config: PipelineConfig,
    ai_config: AiConfig,
    scoring_config: ScoringConfig,
    language: str | None = None,
    confirm: Callable[[CostEstimate], bool] | None = None,
    report_language: Locale = "ru",
    channel: dict[str, str] | None = None,
) -> ReviewReport:
    """Проверяет ролик. confirm вызывается до первого платного запроса."""
    return run_review_full(
        source,
        workdir,
        deps=deps,
        pipeline_config=pipeline_config,
        ai_config=ai_config,
        scoring_config=scoring_config,
        language=language,
        confirm=confirm,
        report_language=report_language,
        channel=channel,
    ).report


def run_review_full(
    source: Path,
    workdir: Path,
    *,
    deps: ReviewDeps,
    pipeline_config: PipelineConfig,
    ai_config: AiConfig,
    scoring_config: ScoringConfig,
    language: str | None = None,
    confirm: Callable[[CostEstimate], bool] | None = None,
    on_step: Callable[[ReviewStep], None] | None = None,
    report_language: Locale = "ru",
    channel: dict[str, str] | None = None,
) -> ReviewRun:
    """Как run_review, но возвращает и данные для сохранения. on_step — отметки шагов."""

    def step(name: ReviewStep) -> None:
        if on_step is not None:
            on_step(name)

    step("probe")
    mime_type = MIME_TYPES.get(source.suffix.lower())
    if mime_type is None:
        raise VideoValidationError(
            "unsupported_format", "Поддерживаются только видео в форматах MP4 и MOV"
        )

    with timed("probe_review"):
        probe = probe_video(source, pipeline_config)
    limit = ai_config.ai_review.max_video_sec
    if probe.duration_sec > limit:
        raise VideoValidationError(
            "too_long",
            f"Видео длиннее {limit / 60:g} мин на оценку не отправляется "
            f"(сейчас {probe.duration_sec:.0f} с)",
        )

    image_count = len(frame_timestamps(probe.duration_sec, pipeline_config))
    estimate = estimate_cost(probe.duration_sec, ai_config, image_count)
    if confirm is not None and not confirm(estimate):
        raise ReviewCancelled

    step("analyze")
    # Файл проверяется до загрузки в Gemini: неподходящий ролик никуда не отправляется.
    validate_probe(probe, "review", pipeline_config)
    deps.video_model.ensure_available()
    model_source = source
    if needs_model_copy(source, probe):
        # До анализа, а не вместе с ним: ещё один декодер 4K не помещается в память воркера.
        workdir.mkdir(parents=True, exist_ok=True)
        model_source = workdir / "model.mp4"
        with timed("model_copy"):
            make_model_copy(source, model_source, probe, pipeline_config)
        mime_type = MIME_TYPES[model_source.suffix]
    transcript, analysis, speech, outcome = _analyze_and_review(
        source,
        workdir,
        probe=probe,
        model_source=model_source,
        deps=deps,
        pipeline_config=pipeline_config,
        ai_config=ai_config,
        language=language,
        mime_type=mime_type,
        step=step,
        report_language=report_language,
        channel=channel,
    )
    audio_sec = analysis.probe.duration_sec if transcript is not None else 0.0
    logger.info(
        "Оценка ИИ получена",
        extra={
            "calls": outcome.calls,
            "sanitized": outcome.sanitized_texts,
            "rejections": len(outcome.rejections),
        },
    )

    speech_price = ai_config.cost.transcription_prices.get(deps.transcription_provider)
    min_billed = speech_price.min_billed_sec if speech_price is not None else 0.0
    spent = actual_cost(
        provider=deps.transcription_provider,
        audio_sec=audio_sec,
        model=outcome.model_version,
        input_tokens=outcome.input_tokens,
        output_tokens=outcome.output_tokens,
        config=ai_config,
        moment=dt.datetime.now(dt.UTC),
    )
    usage = Usage(
        gemini_model=outcome.model_version,
        audio_sec=round(audio_sec, 2),
        whisper_billed_sec=round(max(audio_sec, min_billed), 2) if audio_sec else 0.0,
        gemini_calls=outcome.calls,
        gemini_input_tokens=outcome.input_tokens,
        gemini_output_tokens=outcome.output_tokens,
        estimated_cost_usd=spent.total_usd,
        gemini_cost_usd=spent.gemini_usd,
        transcription_cost_usd=spent.transcription_usd,
        transcription_provider=deps.transcription_provider,
        cost_known=spent.total_usd is not None,
    )
    versions = {
        "rubric": rubric_version(report_language),
        "scoring": scoring_config.version,
        "whisper_model": deps.whisper_model,
        # Модель, которая реально ответила, и основная из .env (различаются, если
        # основная была перегружена и ответила запасная).
        "gemini_model": outcome.model_version,
        "gemini_primary_model": deps.video_model.model,
        **analysis.tool_versions,
    }
    step("report")
    with timed("scoring"):
        report = build_report(
            analysis,
            speech,
            outcome.result,
            scoring_config,
            model_versions=versions,
            usage=usage,
            language=report_language,
        )
    return ReviewRun(
        report=report,
        transcript=transcript,
        analysis=analysis,
        speech=speech,
        ai_result=outcome.result,
        duration_sec=analysis.probe.duration_sec,
    )
