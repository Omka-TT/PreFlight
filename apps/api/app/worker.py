"""Воркер очереди проверок. Запуск в отдельном окне из каталога apps/api (venv активирован):

    python -m app.worker

Берёт задачи из таблицы jobs по одной, отмечается каждые heartbeat_interval_sec и раз в
cleanup_interval_sec чистит хранилище. Ctrl+C: текущая задача возвращается в очередь,
файлы в Gemini удаляются (см. GeminiVideoModel), воркер завершается.
"""

import argparse
import logging
import sys
import threading
import time
import types
import uuid
from collections.abc import Callable
from typing import Self

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.ai_config import load_ai_config
from app.core.config import ConfigurationError, get_settings
from app.core.logging import configure_console_logging
from app.core.pipeline_config import load_pipeline_config
from app.core.plans import get_plans
from app.core.processing_config import load_processing_config
from app.core.scoring_config import load_scoring_config
from app.services import jobs as jobs_service
from app.services.cleanup import OrphanFinder, PostgresOrphanFinder, run_cleanup
from app.services.processing import (
    JobOutcome,
    OutcomeNotSaved,
    ProcessingDeps,
    apply_outcome,
    process_job,
)

logger = logging.getLogger("app.worker")

OrphanFinderFactory = Callable[[Session], OrphanFinder | None]


class _Heartbeat:
    """Фоновая отметка «задача жива», пока основной поток ждёт ответа Groq или Gemini."""

    def __init__(
        self, session_factory: sessionmaker[Session], job_id: uuid.UUID, interval_sec: float
    ) -> None:
        self._session_factory = session_factory
        self._job_id = job_id
        self._interval = interval_sec
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="heartbeat", daemon=True)

    def __enter__(self) -> Self:
        self._thread.start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: types.TracebackType | None,
    ) -> None:
        self._stop.set()
        self._thread.join(timeout=5)

    def _run(self) -> None:
        while not self._stop.wait(self._interval):
            try:
                with self._session_factory() as db:
                    jobs_service.heartbeat(db, self._job_id)
            except SQLAlchemyError as exc:
                logger.warning("Не удалось отметить задачу", extra={"error": type(exc).__name__})


class Worker:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        deps: ProcessingDeps,
        *,
        orphan_finder_factory: OrphanFinderFactory | None = None,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._session_factory = session_factory
        self._deps = deps
        self._orphan_finder_factory = orphan_finder_factory
        self._sleep = sleep
        self._monotonic = monotonic
        self._last_cleanup: float | None = None
        # Итоги, которые не удалось записать из-за обрыва связи с базой: дописываются
        # перед следующей задачей, чтобы задача не висела «в работе» до stale_after_sec.
        self._unsaved: list[JobOutcome] = []

    def run_once(self) -> bool:
        """Обрабатывает одну задачу. False, если очередь пуста."""
        config = self._deps.processing_config.worker
        self._save_pending_outcomes()
        with self._session_factory() as db:
            jobs_service.recover_stale(db, config, now=self._deps.now)
            job = jobs_service.claim_next(db, now=self._deps.now)
            if job is None:
                return False
            logger.info(
                "Задача взята в работу", extra={"job_id": str(job.id), "attempt": job.attempt}
            )
            job_id = job.id
            try:
                with _Heartbeat(self._session_factory, job_id, config.heartbeat_interval_sec):
                    process_job(db, job, self._deps)
            except OutcomeNotSaved as exc:
                self._unsaved.append(exc.outcome)
                logger.error(
                    "Итог задачи запишется, когда база вернётся", extra={"job_id": str(job_id)}
                )
            else:
                logger.info("Задача завершена", extra={"job_id": str(job_id)})
        self._report_undeleted_files()
        return True

    def _save_pending_outcomes(self) -> None:
        while self._unsaved:
            outcome = self._unsaved[0]
            with self._session_factory() as db:
                apply_outcome(db, outcome, now=self._deps.now)
            self._unsaved.pop(0)
            logger.info("Итог задачи дописан", extra={"job_id": str(outcome.job_id)})

    def cleanup_if_due(self) -> None:
        interval = self._deps.processing_config.worker.cleanup_interval_sec
        moment = self._monotonic()
        if self._last_cleanup is not None and moment - self._last_cleanup < interval:
            return
        self._last_cleanup = moment
        try:
            with self._session_factory() as db:
                finder = self._orphan_finder_factory(db) if self._orphan_finder_factory else None
                run_cleanup(
                    db,
                    self._deps.storage,
                    self._deps.processing_config.retention,
                    orphan_finder=finder,
                    now=self._deps.now,
                    covers=self._deps.covers,
                )
        except SQLAlchemyError as exc:
            # Очистка не должна останавливать проверки: попробуем в следующий раз.
            logger.error("Очистка хранилища не удалась", extra={"error": type(exc).__name__})

    def run_forever(self) -> None:
        poll = self._deps.processing_config.worker.poll_interval_sec
        while True:
            self.cleanup_if_due()
            try:
                processed = self.run_once()
            except SQLAlchemyError as exc:
                logger.error("База недоступна, повтор позже", extra={"error": type(exc).__name__})
                processed = False
            if not processed:
                self._sleep(poll)

    def _report_undeleted_files(self) -> None:
        for name in getattr(self._deps.review_deps.video_model, "undeleted_files", []):
            logger.warning(
                "Файл не удалён из Gemini, Google удалит его сам через 48 часов",
                extra={"file": name},
            )


def build_worker() -> Worker:
    from app.db.session import get_session_factory
    from app.services.clients import build_review_deps
    from app.services.storage import get_cover_storage, get_storage

    settings = get_settings()  # проверяет и переключатель LIMITS_DISABLED
    from app.core.observability import init_sentry

    if init_sentry(settings, "worker"):
        logger.info("Sentry включён")
    config_dir = settings.config_dir
    if settings.limits_disabled:
        logger.warning("Лимиты выключены (LIMITS_DISABLED, только для разработки)")
    ai_config = load_ai_config(config_dir)
    deps = ProcessingDeps(
        storage=get_storage(),
        review_deps=build_review_deps(ai_config),
        plans=get_plans(),
        pipeline_config=load_pipeline_config(config_dir),
        ai_config=ai_config,
        scoring_config=load_scoring_config(config_dir),
        processing_config=load_processing_config(config_dir),
        covers=get_cover_storage(),
    )
    bucket = settings.storage_bucket
    return Worker(
        get_session_factory("worker"),
        deps,
        orphan_finder_factory=lambda db: PostgresOrphanFinder(db, bucket),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Воркер очереди проверок PreFlight")
    parser.add_argument(
        "--once", action="store_true", help="обработать одну задачу из очереди и выйти"
    )
    args = parser.parse_args(argv)

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    configure_console_logging("INFO")

    try:
        worker = build_worker()
    except ConfigurationError as exc:
        print(f"Воркер не запущен: {exc}", file=sys.stderr)
        return 1

    print("Воркер PreFlight запущен. Остановка: Ctrl+C", file=sys.stderr)
    from app.db.session import dispose_engines

    try:
        if args.once:
            worker.cleanup_if_due()
            if not worker.run_once():
                print("Очередь пуста.", file=sys.stderr)
            return 0
        worker.run_forever()
    except KeyboardInterrupt:
        print("Воркер остановлен.", file=sys.stderr)
        return 130
    finally:
        # Соединения возвращаются пулеру Supabase сразу, а не по таймауту.
        dispose_engines()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
