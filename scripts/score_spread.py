"""Разброс оценок: один ролик проверяется N раз, печатается разброс по критериям и итогу.

Нужен для порога «шум» при сравнении версий (этап 7): разница меньше разброса не
показывается как улучшение.

Запуск из каталога apps/api (venv активирован, ключи в корневом .env):
    python ../../scripts/score_spread.py ../../tmp/test1.mp4 --runs 3 --language ru
    # разброс между моделями: по одному прогону на каждой, без запасных моделей
    python ../../scripts/score_spread.py ../../tmp/test1.mp4 --language ru \
        --model gemini-3.8-flash --model gemini-3.6-flash --model gemini-3.5-flash-lite

Пайплайн и распознавание речи выполняются один раз, к Gemini — N раз (каждый прогон —
от 1 до 3 запросов). Перед первым платным запросом печатается оценка стоимости и
спрашивается подтверждение. Видео, аудио и текст речи никуда не сохраняются; файл --out
содержит только баллы.
"""

import argparse
import json
import statistics
import sys
import tempfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "apps" / "api"))

from app.core.ai_config import load_ai_config  # noqa: E402
from app.core.config import ConfigurationError  # noqa: E402
from app.core.logging import configure_console_logging  # noqa: E402
from app.core.pipeline_config import load_pipeline_config  # noqa: E402
from app.core.scoring_config import CRITERIA, load_scoring_config  # noqa: E402
from app.db.session import dispose_engines  # noqa: E402
from app.services.ai_review import review_with_ai  # noqa: E402
from app.services.external import ExternalServiceError  # noqa: E402
from app.services.ffmpeg_tools import PipelineError  # noqa: E402
from app.services.review import MIME_TYPES, estimate_cost  # noqa: E402
from app.services.scoring import build_report  # noqa: E402
from app.services.transcription import speech_metrics  # noqa: E402
from app.services.video_pipeline import (  # noqa: E402
    VideoValidationError,
    analyze_video,
    frame_timestamps,
    probe_video,
)

MAX_RUNS = 10


def _spread_row(name: str, values: list[int]) -> dict[str, Any]:
    return {
        "name": name,
        "values": values,
        "min": min(values),
        "max": max(values),
        "spread": max(values) - min(values),
        "stdev": round(statistics.pstdev(values), 1) if len(values) > 1 else 0.0,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Разброс оценок PreFlight между прогонами")
    parser.add_argument("video", type=Path, help="путь к файлу MP4 или MOV, до 3 минут")
    parser.add_argument("--runs", type=int, default=3, help=f"сколько прогонов, до {MAX_RUNS}")
    parser.add_argument("--language", default="auto", help="язык речи (ru, en, ... или auto)")
    parser.add_argument("--yes", action="store_true", help="не спрашивать подтверждение")
    parser.add_argument("--out", type=Path, help="сохранить баллы прогонов в JSON")
    parser.add_argument(
        "--model",
        action="append",
        help="модель Gemini для отдельного прогона (ключ повторяется); без запасных моделей",
    )
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    configure_console_logging()

    models: list[str] = list(dict.fromkeys(args.model or []))
    if models:
        if not 2 <= len(models) <= MAX_RUNS:
            print(f"--model: нужно от 2 до {MAX_RUNS} разных моделей", file=sys.stderr)
            return 2
        args.runs = len(models)
    elif not 2 <= args.runs <= MAX_RUNS:
        print(f"--runs должно быть от 2 до {MAX_RUNS}", file=sys.stderr)
        return 2

    # Импорт здесь, чтобы --help работал без настроек и SDK.
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    from review_video import _report_undeleted, build_deps

    config_dir = REPO_ROOT / "config"
    pipeline_config = load_pipeline_config(config_dir)
    ai_config = load_ai_config(config_dir)
    scoring_config = load_scoring_config(config_dir)
    language = None if args.language == "auto" else args.language
    source = args.video.resolve()
    mime_type = MIME_TYPES.get(source.suffix.lower())

    try:
        deps = build_deps(ai_config)
    except ConfigurationError as exc:
        print(f"Сбой: {exc}", file=sys.stderr)
        return 1
    video_model = deps.video_model
    # Прогон → модель. С --model у каждой своя модель без запасных: иначе при 503
    # ответила бы другая модель и замер «между моделями» потерял бы смысл.
    plan: list[tuple[str | None, Any]] = [(None, video_model)] * args.runs
    if models:
        from app.core.config import get_settings
        from app.services.gemini_client import GeminiVideoModel

        settings = get_settings()
        plan = [
            (
                name,
                GeminiVideoModel(
                    api_key=settings.require_secret("gemini_api_key"),
                    model=name,
                    fallback_models=[],
                    config=ai_config.ai_review,
                ),
            )
            for name in models
        ]
        print(f"Модели по прогонам: {', '.join(models)} (запасные отключены)", file=sys.stderr)

    try:
        if mime_type is None:
            raise VideoValidationError("unsupported_format", "Поддерживаются только MP4 и MOV")
        probe = probe_video(source, pipeline_config)
        if probe.duration_sec > ai_config.ai_review.max_video_sec:
            raise VideoValidationError("too_long", "Видео длиннее 3 минут не обрабатывается")

        images = len(frame_timestamps(probe.duration_sec, pipeline_config))
        once = estimate_cost(probe.duration_sec, ai_config, images)
        total = once.whisper_usd + once.gemini_usd * args.runs
        print(
            f"Оценка стоимости: Groq один раз ≈ ${once.whisper_usd:.4f}, Gemini {args.runs} × "
            f"≈ ${once.gemini_usd:.4f}; итого ≈ ${total:.4f} (при повторах внутри прогона — "
            "до 3 раз больше по Gemini).",
            file=sys.stderr,
        )
        print(
            f"Запросов к Gemini: от {args.runs} до {args.runs * ai_config.ai_review.max_attempts}"
            " — учитывай дневной лимит бесплатного уровня.",
            file=sys.stderr,
        )
        if not args.yes and input("Продолжить? [y/N]: ").strip().lower() not in {
            "y",
            "yes",
            "д",
            "да",
        }:
            print("Отменено: платные сервисы не вызывались.", file=sys.stderr)
            return 3

        runs: list[dict[str, Any]] = []
        with tempfile.TemporaryDirectory(prefix="preflight-spread-") as workdir:
            analysis = analyze_video(source, "review", Path(workdir), pipeline_config)
            transcript = (
                deps.transcriber.transcribe(analysis.artifacts.audio_path, language)
                if analysis.artifacts.audio_path is not None
                else None
            )
            speech = speech_metrics(
                transcript, analysis.probe.duration_sec, pipeline_config.extraction.hook_seconds
            )
            for number, (requested, run_model) in enumerate(plan, start=1):
                try:
                    outcome = review_with_ai(
                        source,
                        analysis,
                        transcript,
                        speech,
                        video_model=run_model,
                        config=ai_config,
                        language=language,
                        mime_type=mime_type,
                    )
                except ExternalServiceError as exc:
                    if requested is None:
                        raise
                    # Одна модель недоступна — продолжаем с остальными.
                    print(
                        f"  прогон {number}: {requested} недоступна — {exc.describe()}",
                        file=sys.stderr,
                    )
                    _report_undeleted(run_model)
                    continue
                report = build_report(
                    analysis, speech, outcome.result, scoring_config, model_versions={}
                )
                runs.append(
                    {
                        "run": number,
                        "model": outcome.model_version,
                        "calls": outcome.calls,
                        "score": report.score,
                        "verdict": report.verdict,
                        "criteria": {item.key: item.score for item in report.criteria},
                        "subscores": {item.key: item.score for item in report.subscores},
                        "topic": outcome.result.observations.topic,
                    }
                )
                print(
                    f"  прогон {number}: итог {report.score}, модель {outcome.model_version}",
                    file=sys.stderr,
                )
    except KeyboardInterrupt:
        print("Прервано (Ctrl+C).", file=sys.stderr)
        _report_undeleted(video_model)
        return 130
    except VideoValidationError as exc:
        print(f"Видео не прошло проверку [{exc.code}]: {exc.message}", file=sys.stderr)
        return 2
    except ExternalServiceError as exc:
        print(f"Сбой {exc.service}: {exc.describe()}", file=sys.stderr)
        _report_undeleted(video_model)
        return 1
    except PipelineError as exc:
        print(f"Сбой: {exc}", file=sys.stderr)
        return 1
    for _name, run_model in plan:
        _report_undeleted(run_model)
    if len(runs) < 2:
        print("Меньше двух успешных прогонов: разброс не посчитать.", file=sys.stderr)
        return 1

    rows = [_spread_row(key, [run["criteria"][key] for run in runs]) for key in CRITERIA]
    rows.append(_spread_row("ИТОГ", [run["score"] for run in runs]))

    header = " | ".join(f"{'#' + str(run['run']):>3}" for run in runs)
    print(f"\nКритерий     | {header} | разброс |  СКО")
    for row in rows:
        values = " | ".join(f"{value:>3}" for value in row["values"])
        print(f"{row['name']:<12} | {values} | {row['spread']:>7} | {row['stdev']:>4}")
    verdicts = {run["verdict"] for run in runs}
    print(f"\nВердикты: {', '.join(run['verdict'] for run in runs)}")
    if len(verdicts) > 1:
        print("Внимание: вердикт менялся между прогонами.")
    answered = {run["model"] for run in runs}
    if models:
        print(f"\nЗамер между моделями: {', '.join(run['model'] for run in runs)}.")
    elif len(answered) > 1:
        print(
            f"Внимание: отвечали разные модели ({', '.join(sorted(answered))}); "
            "разброс завышен, для порога шума лучше повторить на одной модели."
        )
    print("Темы по прогонам:")
    for run in runs:
        print(f"  #{run['run']}: {run['topic']}")

    if args.out is not None:
        payload = {"video": source.name, "runs": runs, "spread": rows}
        args.out.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"Баллы сохранены: {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("Прервано (Ctrl+C)", file=sys.stderr)
        raise SystemExit(130) from None
    finally:
        # Скрипт сейчас не ходит в базу, но если начнёт — соединения вернутся пулеру
        # сразу, а не по таймауту (лимит клиентов Supabase Session pooler).
        dispose_engines()
