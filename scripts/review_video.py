"""Ручная проверка готового видео целиком: пайплайн → Groq → Gemini → отчёт в JSON.

Запуск из каталога apps/api (venv активирован, ключи в корневом .env):
    python ../../scripts/review_video.py ../../tmp/test1.mp4
    python ../../scripts/review_video.py ../../tmp/test1.mp4 --language ru
    python ../../scripts/review_video.py ../../tmp/test1.mp4 --out ../../tmp/report.json
    python ../../scripts/review_video.py ../../tmp/test1.mp4 --timings   # время шагов

Защита от расходов: видео длиннее 3 минут не обрабатывается, а оценка стоимости
печатается до первого платного запроса и требует подтверждения (или флага --yes).
Кадры, хук и аудио создаются во временном каталоге и удаляются после прогона;
видео, аудио и текст речи в файлы и в лог не попадают.
"""

import argparse
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "apps" / "api"))

from app.core.ai_config import AiConfig, load_ai_config  # noqa: E402
from app.core.config import ConfigurationError  # noqa: E402
from app.core.logging import configure_console_logging  # noqa: E402
from app.core.pipeline_config import load_pipeline_config  # noqa: E402
from app.core.scoring_config import load_scoring_config  # noqa: E402
from app.db.session import dispose_engines  # noqa: E402
from app.schemas.review import CostEstimate  # noqa: E402
from app.services.clients import build_review_deps  # noqa: E402
from app.services.external import ExternalServiceError  # noqa: E402
from app.services.ffmpeg_tools import PipelineError  # noqa: E402
from app.services.review import ReviewCancelled, ReviewDeps, run_review  # noqa: E402
from app.services.timings import Timings, format_timings, measuring  # noqa: E402
from app.services.video_pipeline import VideoValidationError  # noqa: E402

LANGUAGES = ["auto", "ru", "en", "es", "de", "fr", "it", "pt", "tr", "uk", "kk"]


def _print_estimate(estimate: CostEstimate) -> None:
    print("Оценка стоимости прогона (до вызова платных сервисов):", file=sys.stderr)
    print(
        f"  Groq: {estimate.whisper_billed_sec:.0f} с аудио ≈ ${estimate.whisper_usd:.4f}",
        file=sys.stderr,
    )
    print(
        f"  Gemini: ≈{estimate.gemini_input_tokens} токенов на вход, "
        f"≈{estimate.gemini_output_tokens} на выход ≈ ${estimate.gemini_usd:.4f}",
        file=sys.stderr,
    )
    print(
        f"  Итого ≈ ${estimate.total_usd:.4f} за один запрос к Gemini; при повторах "
        "(невалидный ответ, обещания в тексте) до 3 раз больше по Gemini.",
        file=sys.stderr,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Проверка готового видео PreFlight")
    parser.add_argument("video", type=Path, help="путь к файлу MP4 или MOV, до 3 минут")
    parser.add_argument(
        "--language", choices=LANGUAGES, default="auto", help="язык речи"
    )
    parser.add_argument(
        "--report-language",
        choices=("ru", "en", "ky"),
        default="ru",
        help="язык отчёта (язык интерфейса пользователя)",
    )
    parser.add_argument(
        "--yes", action="store_true", help="не спрашивать подтверждение"
    )
    parser.add_argument("--out", type=Path, help="сохранить отчёт JSON в файл")
    parser.add_argument(
        "--timings",
        action="store_true",
        help="напечатать время каждого шага (в stderr)",
    )
    args = parser.parse_args()

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    configure_console_logging()

    config_dir = REPO_ROOT / "config"
    pipeline_config = load_pipeline_config(config_dir)
    ai_config = load_ai_config(config_dir)
    scoring_config = load_scoring_config(config_dir)
    language = None if args.language == "auto" else args.language

    def confirm(estimate: CostEstimate) -> bool:
        _print_estimate(estimate)
        if args.yes:
            return True
        answer = input("Продолжить? [y/N]: ").strip().lower()
        return answer in {"y", "yes", "д", "да"}

    try:
        deps = build_deps(ai_config)
    except ConfigurationError as exc:
        print(f"Сбой: {exc}", file=sys.stderr)
        return 1
    video_model = deps.video_model
    print(
        f"Модели Gemini по порядку: {', '.join(getattr(video_model, 'models', []))}",
        file=sys.stderr,
    )

    timings = Timings()
    try:
        with (
            measuring(timings),
            tempfile.TemporaryDirectory(prefix="preflight-review-") as workdir,
        ):
            report = run_review(
                args.video.resolve(),
                Path(workdir),
                deps=deps,
                pipeline_config=pipeline_config,
                ai_config=ai_config,
                scoring_config=scoring_config,
                language=language,
                confirm=confirm,
                report_language=args.report_language,
            )
    except KeyboardInterrupt:
        print("Прервано (Ctrl+C).", file=sys.stderr)
        _report_undeleted(video_model)
        return 130
    except ReviewCancelled:
        print("Отменено: платные сервисы не вызывались.", file=sys.stderr)
        return 3
    except VideoValidationError as exc:
        print(f"Видео не прошло проверку [{exc.code}]: {exc.message}", file=sys.stderr)
        return 2
    except ExternalServiceError as exc:
        # Код HTTP, статус и текст ошибки сервиса; ключа и содержимого запроса здесь нет.
        print(f"Сбой {exc.service}: {exc.describe()}", file=sys.stderr)
        _report_undeleted(video_model)
        return 1
    except (ConfigurationError, PipelineError) as exc:
        print(f"Сбой: {exc}", file=sys.stderr)
        return 1
    finally:
        if args.timings:
            # В общее время входит и ожидание ответа на вопрос о стоимости (без --yes).
            print("\nВремя шагов:", file=sys.stderr)
            print(format_timings(timings.as_dict()), file=sys.stderr)

    _report_undeleted(video_model)
    text = report.model_dump_json(indent=2)
    if args.out is not None:
        args.out.write_text(text + "\n", encoding="utf-8")
        print(f"Отчёт сохранён: {args.out}", file=sys.stderr)
    print(text)
    if report.usage is not None:
        primary = report.model_versions.get("gemini_primary_model")
        answered = report.usage.gemini_model
        note = (
            f" (запасная, основная {primary} была недоступна)"
            if answered != primary
            else ""
        )
        print(f"Ответила модель: {answered}{note}", file=sys.stderr)
        print(
            f"Фактический расход: Gemini {report.usage.gemini_calls} запрос(ов), "
            f"{report.usage.gemini_input_tokens} / {report.usage.gemini_output_tokens} токенов, "
            f"≈ ${report.usage.estimated_cost_usd:.4f}",
            file=sys.stderr,
        )
    return 0


def _report_undeleted(video_model: object) -> None:
    for name in getattr(video_model, "undeleted_files", []):
        print(
            f"Внимание: не удалось удалить файл {name} из Gemini. Google удаляет такие файлы "
            "сам через 48 часов; удалить раньше можно повторным запуском или в Google AI Studio.",
            file=sys.stderr,
        )


def build_deps(ai_config: AiConfig) -> ReviewDeps:
    """Настоящие клиенты Groq и Gemini с ключами и моделями из .env."""
    return build_review_deps(ai_config)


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
