"""Повтор потокового вызова модели: паузы, запасные модели, общий предел времени.

Повтор возможен только до первого показанного пользователю слова: после него ошибка
отдаётся наверх, и цикл тренера сообщает о сбое (текст не дублируется).
"""

import logging
import math
import time
from collections.abc import Callable, Iterator, Sequence

from app.core.agent_config import RequestsConfig
from app.services.agent.model import ModelEvent, TextDelta
from app.services.external import ExternalServiceError
from app.services.model_quota import ModelQuota

logger = logging.getLogger(__name__)

# Открыть поток для модели: (имя модели, таймаут) → события.
StreamOpener = Callable[[str, float], Iterator[ModelEvent]]
ErrorMapper = Callable[[Exception, str], ExternalServiceError]
RetryAfter = Callable[[Exception], float | None]


def is_timeout(exc: BaseException) -> bool:
    """Модель не ответила за отведённое время (httpx, SDK или своё TimeoutError)."""
    if isinstance(exc, TimeoutError):
        return True
    name = type(exc).__name__.lower()
    text = str(exc).lower()
    return "timeout" in name or "timed out" in text or "deadline" in text


def stream_with_retries(
    *,
    service: str,
    models: Sequence[str],
    open_stream: StreamOpener,
    to_error: ErrorMapper,
    retry_after: RetryAfter,
    config: RequestsConfig,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    quota: ModelQuota | None = None,
    daily_quota: Callable[[Exception], bool] | None = None,
    budget_sec: float | None = None,
) -> Iterator[ModelEvent]:
    """quota — лимиты бесплатного уровня: модель с исчерпанной суточной квотой
    пропускается, место в минутном лимите ждём не дольше quota.max_wait_sec.
    daily_quota(exc) — признак 429 из-за суточной квоты: модель отмечается до сброса."""
    budget = config.total_time_budget_sec
    deadline = clock() + (budget if budget_sec is None else min(budget, budget_sec))
    delays = config.retry_delays_sec
    last_error: ExternalServiceError | None = None
    for model in models:
        if quota is not None and quota.is_exhausted(model):
            logger.info("Модель тренера пропущена: суточная квота", extra={"model": model})
            continue
        for attempt in range(len(delays) + 1):
            remaining = deadline - clock()
            if remaining <= 0:
                break
            if quota is not None and not quota.acquire(
                model, min(quota.max_wait_sec, max(remaining - 1.0, 0.0))
            ):
                # Минутный лимит занят дольше допустимого ожидания: следующая модель.
                break
            emitted = False
            try:
                for event in open_stream(model, min(config.request_timeout_sec, remaining)):
                    if isinstance(event, TextDelta) and event.text:
                        emitted = True
                    yield event
                if quota is not None:
                    quota.record_success(model)
                return
            except ExternalServiceError as service_error:
                if emitted or not service_error.retryable:
                    raise
                last_error = service_error
                delay_hint = None
                timed_out = False
            except Exception as exc:  # SDK бросают разные классы ошибок
                mapped = to_error(exc, model)
                logger.warning(
                    "Сбой запроса к модели тренера",
                    extra={
                        "service": service,
                        "model": model,
                        "attempt": attempt + 1,
                        "error": type(exc).__name__,
                        "status": mapped.details.get("http_status"),
                        "provider_status": mapped.details.get("status"),
                        "reason": mapped.details.get("message"),
                        "emitted": emitted,
                    },
                )
                if quota is not None and daily_quota is not None and daily_quota(exc):
                    quota.mark_daily_exhausted(model)
                    last_error = mapped
                    break
                if emitted or not mapped.retryable:
                    raise mapped from exc
                last_error = mapped
                delay_hint = retry_after(exc)
                timed_out = is_timeout(exc)
            if attempt == len(delays) or timed_out:
                # Таймаут не повторяется на той же модели: она зависла или перегружена, а
                # ответ должен уложиться в 30 с (02.12.2026) — сразу следующая модель.
                break
            delay = max(delays[attempt], delay_hint or 0.0)
            if math.isinf(delay) or clock() + delay >= deadline:
                # Дневной лимит или срок за пределами бюджета: сразу следующая модель.
                break
            sleep(delay)
        logger.warning("Модель тренера недоступна, пробуем следующую", extra={"model": model})
    tried = ", ".join(models)
    raise ExternalServiceError(
        service,
        f"Тренер сейчас недоступен (модели: {tried}). Попробуй через пару минут",
        retryable=True,
        details=last_error.details if last_error else None,
    )
