"""Время шагов последних проверок (jobs.payload["timings"]) и доля ответов запасной модели.

Запуск из каталога apps/api (venv активирован, база из .env):
    python ../../scripts/job_timings.py              # последняя проверка
    python ../../scripts/job_timings.py --last 3     # три последние
    python ../../scripts/job_timings.py --fallback 50  # доля запасной модели по 50 отчётам

В конце — суточные квоты Gemini по моделям (файл tmp/model_quota.json): сколько ответов
ушло и какая модель исчерпана до сброса.

Только чтение. Печатает имена шагов, секунды, модели и коды ответов Gemini — без
содержимого видео, речи и ответов модели. Смотрит задачи всех пользователей базы
разработки: числа времени, без данных людей.
"""

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "apps" / "api"))

from sqlalchemy import select  # noqa: E402

from app.db.models import Job, Report  # noqa: E402
from app.db.session import dispose_engines, get_session_factory  # noqa: E402
from app.services.timings import format_timings  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Время шагов последних проверок PreFlight")
    parser.add_argument("--last", type=int, default=1, help="сколько последних задач показать")
    parser.add_argument(
        "--fallback", type=int, default=50, help="по скольким последним отчётам считать модели"
    )
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    factory = get_session_factory("script")
    with factory() as db:
        jobs = db.scalars(
            select(Job)
            .where(Job.kind == "review", Job.status.in_(["succeeded", "failed", "queued"]))
            .order_by(Job.created_at.desc())
            .limit(max(args.last * 5, 20))
        ).all()
        shown = 0
        for job in jobs:
            timings = (job.payload or {}).get("timings")
            if not isinstance(timings, dict):
                continue
            shown += 1
            print(
                f"\nЗадача {str(job.id)[:8]} · {job.status} · попытка {timings.get('attempt')}"
                f" · {job.created_at:%d.%m %H:%M}"
                + (" · из кеша" if timings.get("from_cache") else "")
            )
            model = timings.get("gemini_model")
            if model:
                primary = timings.get("gemini_primary_model")
                note = "" if model == primary else f" (запасная, основная {primary})"
                print(f"Ответила модель: {model}{note}")
            print(format_timings(timings, video_sec=timings.get("video_sec")))
            if shown >= args.last:
                break
        if shown == 0:
            print("Замеров пока нет: они пишутся начиная с ветки feedback-round-1.")

        reports = db.scalars(
            select(Report).order_by(Report.created_at.desc()).limit(args.fallback)
        ).all()
        own = [
            report.model_versions or {}
            for report in reports
            if "cache_of" not in (report.model_versions or {})
        ]
        fallback = [
            versions
            for versions in own
            if versions.get("gemini_primary_model")
            and versions.get("gemini_model") != versions.get("gemini_primary_model")
        ]
        print(
            f"\nЗапасная модель Gemini: {len(fallback)} из {len(own)} последних отчётов "
            "(копии из кеша не считаются)"
        )
        counts: dict[str, int] = {}
        for versions in own:
            name = str(versions.get("gemini_model"))
            counts[name] = counts.get(name, 0) + 1
        for name, count in sorted(counts.items(), key=lambda item: -item[1]):
            print(f"  {name}: {count}")
    _print_quota()
    return 0


def _print_quota() -> None:
    """Суточные квоты Gemini по моделям из файла состояния (tmp/model_quota.json)."""
    import datetime as dt

    from app.core.ai_config import load_ai_config
    from app.services.model_quota import ModelQuota

    config = load_ai_config(REPO_ROOT / "config").quotas
    quota = ModelQuota(config, REPO_ROOT / config.state_file)
    reset = dt.datetime.fromtimestamp(quota.next_reset()).astimezone()
    print(f"\nКвоты Gemini за сутки {quota.day_key()} (сброс {reset:%d.%m %H:%M} по местному):")
    for model, limits in config.models.items():
        state = quota.state(model)
        note = " — исчерпана до сброса" if state.exhausted_until is not None else ""
        print(f"  {model}: успешных ответов {state.requests_today} из {limits.rpd}{note}")


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    finally:
        dispose_engines()
