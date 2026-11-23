"""Пошаговая диагностика запроса к Gemini: какое поле или условие отклоняет Google.

Запуск из каталога apps/api (venv активирован, ключ и модель в корневом .env):
    python ../../scripts/gemini_check.py

Видео пользователей не используется: скрипт создаёт синтетический ролик на 3 секунды
(цветные кадры и тон) во временном каталоге и удаляет его, а файл в Google — после проверки.
Каждый шаг — отдельный маленький запрос без повторов; печатается код HTTP, статус и текст
ошибки Google. Каждый запрос ограничен по времени (request_timeout_sec в config/ai.yaml),
ожидание обработки файла — file_ready_timeout_sec. Ctrl+C прерывает проверку, загруженный
файл при этом удаляется. Ключ и содержимое запросов не печатаются. Стоимость — меньше $0.01.
"""

import argparse
import copy
import sys
import tempfile
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "apps" / "api"))

from app.core.ai_config import load_ai_config  # noqa: E402
from app.core.config import ConfigurationError, get_settings  # noqa: E402
from app.core.logging import configure_console_logging  # noqa: E402
from app.db.session import dispose_engines  # noqa: E402
from app.schemas.review import AiReviewResult  # noqa: E402
from app.services.ai_review import gemini_schema  # noqa: E402
from app.services.external import ExternalServiceError  # noqa: E402
from app.services.ffmpeg_tools import FFMPEG, PipelineError, run_tool  # noqa: E402
from app.services.gemini_client import (  # noqa: E402
    GeminiVideoModel,
    _is_timeout,
    build_interaction_request,
    google_error_details,
)

PROMPT = 'Ответь строго JSON: {"ok": true}.'
SIMPLE_SCHEMA = {
    "type": "object",
    "properties": {"ok": {"type": "boolean"}},
    "required": ["ok"],
}


def make_clip(path: Path) -> None:
    """Синтетический вертикальный ролик 3 с: красный и синий план, тон 440 Гц."""
    run_tool(
        [
            FFMPEG,
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=red:s=360x640:r=30:d=1.5",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=360x640:r=30:d=1.5",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=3",
            "-filter_complex",
            "[0:v][1:v]concat=n=2:v=1:a=0[v]",
            "-map",
            "[v]",
            "-map",
            "2:a",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-t",
            "3",
            str(path),
        ],
        timeout_sec=60,
    )


def _report_undeleted(gemini: GeminiVideoModel) -> None:
    if gemini.uploaded_files and not gemini.undeleted_files:
        print("  Загруженный файл удалён из Gemini.")
    for name in gemini.undeleted_files:
        print(
            f"  Внимание: не удалось удалить файл {name} из Gemini. Google удаляет такие "
            "файлы сам через 48 часов."
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Диагностика запроса к Gemini")
    parser.add_argument("--yes", action="store_true", help="не спрашивать подтверждение")
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    configure_console_logging()

    ai_config = load_ai_config(REPO_ROOT / "config").ai_review
    settings = get_settings()
    try:
        api_key = settings.require_secret("gemini_api_key")
        model_name = settings.require_model("gemini_model")
    except ConfigurationError as exc:
        print(f"Сбой: {exc}")
        return 1
    fallbacks = settings.gemini_fallback_model_list

    print(f"Модель из .env: {model_name}; запасные: {', '.join(fallbacks) or 'не заданы'}")
    print(
        f"Версия API: {ai_config.api_version}; "
        f"таймаут запроса {ai_config.request_timeout_sec:.0f} с, "
        f"ожидания файла {ai_config.file_ready_timeout_sec:.0f} с"
    )
    print("Будет до 12 маленьких запросов к Gemini (синтетический ролик 3 с), меньше $0.01.")
    if not args.yes and input("Продолжить? [y/N]: ").strip().lower() not in {"y", "yes", "д", "да"}:
        print("Отменено.")
        return 3

    gemini = GeminiVideoModel(
        api_key=api_key, model=model_name, fallback_models=fallbacks, config=ai_config
    )
    client = gemini.client
    results: list[tuple[str, str]] = []

    def step(title: str, call: Callable[[], Any]) -> bool:
        try:
            interaction = call()
        except Exception as exc:  # нужен любой отказ SDK, чтобы показать ответ Google
            info = google_error_details(exc)
            if info.get("http_status") is None and _is_timeout(exc):
                verdict = f"ТАЙМАУТ: нет ответа за {ai_config.request_timeout_sec:.0f} с"
            else:
                code = ", ".join(
                    str(item)
                    for item in (f"HTTP {info.get('http_status')}", info.get("status"))
                    if item
                )
                verdict = f"ОШИБКА: {code}: {info.get('message')}"
            print(f"  {title}\n    {verdict}")
            results.append((title, verdict))
            return False
        status = getattr(interaction, "status", None)
        verdict = f"OK (статус {status})" if status == "completed" else f"НЕ ЗАВЕРШЁН: {status}"
        print(f"  {title}\n    {verdict}")
        results.append((title, verdict))
        return status == "completed"

    def create(**request: Any) -> Any:
        return client.interactions.create(**request, timeout=ai_config.request_timeout_sec)

    print("\nШаги без видео:")
    available: list[str] = []
    if step(
        "1. Только текст (ключ, модель, доступ)", lambda: create(model=model_name, input=PROMPT)
    ):
        available.append(model_name)
    for index, fallback in enumerate(fallbacks, start=1):
        if step(
            f"1.{index}. Только текст, запасная модель {fallback}",
            partial(create, model=fallback, input=PROMPT),
        ):
            available.append(fallback)
    if not available:
        print("\nНи одна модель не ответила на простой запрос: дальше проверять нечего.")
        return 1
    # Поля запроса проверяются на первой ответившей модели, чтобы не упираться в лимиты.
    model_name = available[0]
    print(f"\nШаги 2-9 выполняются на модели {model_name}.")
    step(
        "2. + generation_config (max_output_tokens, seed, thinking_level)",
        lambda: create(
            model=model_name,
            input=PROMPT,
            generation_config={
                "max_output_tokens": ai_config.max_output_tokens,
                "seed": ai_config.seed,
                "thinking_level": ai_config.thinking_level,
            },
        ),
    )
    json_format = {"type": "text", "mime_type": "application/json", "schema_": SIMPLE_SCHEMA}
    step(
        "3. + JSON-ответ по простой схеме",
        lambda: create(
            model=model_name,
            input=PROMPT,
            response_format=json_format,
            response_mime_type="application/json",
        ),
    )
    full_format = {
        "type": "text",
        "mime_type": "application/json",
        "schema_": gemini_schema(AiReviewResult),
    }
    step(
        "4. + полная схема отчёта PreFlight",
        lambda: create(
            model=model_name,
            input="Оцени воображаемый ролик и заполни схему.",
            response_format=full_format,
            response_mime_type="application/json",
        ),
    )
    step("5. + store=False", lambda: create(model=model_name, input=PROMPT, store=False))

    print("\nШаги с синтетическим видео:")
    try:
        with tempfile.TemporaryDirectory(prefix="preflight-gemini-check-") as workdir:
            clip = Path(workdir) / "check.mp4"
            make_clip(clip)
            with gemini.open_video(clip, "video/mp4", response_schema=SIMPLE_SCHEMA) as session:
                uri = session.file_uri
                print("  Загрузка в Files API: OK")
                full = build_interaction_request(
                    model=model_name,
                    file_uri=uri,
                    mime_type="video/mp4",
                    prompt=PROMPT,
                    system_instruction="Ты проверяешь доступ к API.",
                    response_schema=SIMPLE_SCHEMA,
                    config=ai_config,
                )
                plain = copy.deepcopy(full)
                plain["input"][0] = {"type": "video", "uri": uri, "mime_type": "video/mp4"}
                for key in ("generation_config", "response_format", "response_mime_type", "store"):
                    plain.pop(key)
                plain.pop("system_instruction")
                step("6. Видео без resolution и processing", lambda: create(**plain))

                low = copy.deepcopy(plain)
                low["input"][0]["resolution"] = "low"
                step('7. + resolution: "low"', lambda: create(**low))

                fps = copy.deepcopy(low)
                fps["input"][0]["processing"] = {"type": "static", "fps": ai_config.fps}
                step("8. + processing static fps", lambda: create(**fps))

                step("9. Полный запрос, как в боевом клиенте", lambda: create(**full))

                def with_fallback() -> Any:
                    reply = session.generate(
                        system_instruction="Ты проверяешь доступ к API.", prompt=PROMPT
                    )
                    print(f"    ответила модель: {reply.model_version}")
                    return type("Done", (), {"status": "completed"})()

                step("10. Полный запрос с повторами и запасными моделями", with_fallback)
    except KeyboardInterrupt:
        print("\nПрервано (Ctrl+C).")
        _report_undeleted(gemini)
        return 130
    except ExternalServiceError as exc:
        print(f"  Видео: {exc.describe()}")
        results.append(("Видео", exc.describe()))
    except PipelineError as exc:
        print(f"  Не удалось создать тестовый ролик: {exc}")
    _report_undeleted(gemini)

    print("\nИтог:")
    for title, verdict in results:
        mark = "✓" if verdict.startswith("OK") else "✗"
        print(f"  {mark} {title.split(' (')[0]}")
    return 0 if all(verdict.startswith("OK") for _t, verdict in results) else 1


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
