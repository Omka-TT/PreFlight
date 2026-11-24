"""Задержка до базы и хранилища Supabase: сколько стоит одно обращение и скачивание файла.

Запуск из каталога apps/api (venv активирован, ключи в .env):
    python ../../scripts/latency_check.py
    python ../../scripts/latency_check.py --no-download   # без скачивания файла

Только чтение. SELECT 1 к базе (первое соединение отдельно, затем 10 запросов), пустая
транзакция, запрос сведений о несуществующем файле в хранилище (чистая задержка API) и
скачивание самого маленького и самого большого (до 60 МБ) исходника из бакета videos во
временный каталог, который сразу удаляется. Содержимое файлов не читается и не печатается.
"""

import argparse
import statistics
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "apps" / "api"))

from sqlalchemy import text  # noqa: E402

from app.db.session import dispose_engines, get_engine  # noqa: E402
from app.services.storage import get_storage  # noqa: E402

MAX_DOWNLOAD_BYTES = 60 * 1024 * 1024


def _ms(seconds: float) -> str:
    return f"{seconds * 1000:.0f} мс"


def main() -> int:
    parser = argparse.ArgumentParser(description="Задержка до базы и хранилища Supabase")
    parser.add_argument("--no-download", action="store_true", help="не скачивать файлы")
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    engine = get_engine("script")
    started = time.perf_counter()
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
        first = time.perf_counter() - started
        timings = []
        for _ in range(10):
            moment = time.perf_counter()
            connection.execute(text("SELECT 1"))
            timings.append(time.perf_counter() - moment)
        connection.commit()
        moment = time.perf_counter()
        with connection.begin():
            pass
        empty_transaction = time.perf_counter() - moment
        objects = connection.execute(
            text(
                "SELECT name, (metadata->>'size')::bigint AS size FROM storage.objects "
                "WHERE bucket_id = 'videos' AND (metadata->>'size')::bigint <= :limit "
                "ORDER BY size"
            ),
            {"limit": MAX_DOWNLOAD_BYTES},
        ).all()
    print("База (Session pooler):")
    print(f"  первое соединение + SELECT 1: {_ms(first)}")
    print(
        f"  SELECT 1 ×10: медиана {_ms(statistics.median(timings))}, "
        f"мин {_ms(min(timings))}, макс {_ms(max(timings))}"
    )
    print(f"  пустая транзакция (BEGIN + COMMIT): {_ms(empty_transaction)}")

    storage = get_storage()
    api = []
    for _ in range(3):
        moment = time.perf_counter()
        storage.get_object_info("latency-check/none/source")
        api.append(time.perf_counter() - moment)
    print("Хранилище (Storage API):")
    print(f"  сведения о несуществующем файле ×3: медиана {_ms(statistics.median(api))}")

    if args.no_download:
        return 0
    if not objects:
        print("  исходников в бакете videos нет: скачивание не измерено")
        return 0
    chosen = [objects[0]] if len(objects) == 1 else [objects[0], objects[-1]]
    with tempfile.TemporaryDirectory(prefix="preflight-latency-") as tmp:
        for index, row in enumerate(chosen):
            target = Path(tmp) / f"file{index}"
            moment = time.perf_counter()
            size = storage.download_to(str(row.name), target, MAX_DOWNLOAD_BYTES)
            spent = time.perf_counter() - moment
            target.unlink(missing_ok=True)
            speed = size / spent / 1024 / 1024 if spent else 0.0
            print(f"  скачивание {size / 1024 / 1024:.1f} МБ: {spent:.1f} с ({speed:.1f} МБ/с)")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    finally:
        dispose_engines()
