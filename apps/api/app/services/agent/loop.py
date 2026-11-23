"""Цикл тренера: модель → инструменты → модель, до max_steps шагов, поток событий для клиента.

События (по одному JSON на строку, см. routers/agent.py):
  start {run_id} · text {delta} · tool {name, label, status} · action {action}
  · retract {} (показанный текст забракован фильтром, идёт новый вариант)
  · done {message, usage} · error {message, retryable}

Запись в БД: запуск в agent_runs (токены, стоимость, шаги, имена инструментов, статус),
ответ в chat_messages. Если модель упала до первого слова, запуск не идёт в дневной лимит,
а сообщение пользователя удаляется (повтор не создаст дубль).
"""

import datetime as dt
import logging
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.core.agent_config import AgentConfig
from app.core.plans import PlansConfig
from app.core.security import AuthenticatedUser
from app.db.models import CHAT_MESSAGE_MAX_CHARS, AgentRun, ChatMessage
from app.services import jobs as jobs_service
from app.services.agent.guard import KnownRefs, PromiseFilter, check_links
from app.services.agent.limits import daily_usage
from app.services.agent.model import (
    CoachModel,
    Message,
    TextDelta,
    ToolResultsMessage,
    TurnEnd,
    TurnUsage,
    UserMessage,
)
from app.services.agent.prompts import CORRECTION_PROMISE, SAFE_FALLBACK
from app.services.agent.tools import TOOL_LABELS, TOOL_SPECS, ToolContext, run_tool
from app.services.external import ExternalServiceError

logger = logging.getLogger(__name__)

EMPTY_ANSWER = "Не получилось сформулировать ответ. Спроси ещё раз, пожалуйста."
INTERRUPTED_NOTE = "\n\n(Ответ прервался: тренер временно недоступен.)"
INTERNAL_ERROR = "Что-то пошло не так. Попробуй ещё раз"

Event = dict[str, Any]


@dataclass(frozen=True)
class CoachDeps:
    model: CoachModel
    config: AgentConfig
    plans: PlansConfig
    # forbidden_phrases из ai.yaml и agent.yaml вместе.
    promise_filter: PromiseFilter
    now: Callable[[], dt.datetime]


@dataclass
class AnswerSetup:
    run_id: uuid.UUID
    project_id: uuid.UUID | None
    report_id: uuid.UUID | None
    system: str
    history: list[Message]
    request_text: str
    # Сообщение пользователя (чат) или заготовка приветствия, которую нужно заполнить.
    user_message_id: uuid.UUID | None = None
    greeting_message_id: uuid.UUID | None = None
    refs: KnownRefs = field(default_factory=KnownRefs)


@dataclass
class _Totals:
    usage: TurnUsage = field(default_factory=TurnUsage)
    cost: float = 0.0
    steps: int = 0
    model: str | None = None
    tools: list[dict[str, Any]] = field(default_factory=list)

    def add(self, end: TurnEnd, config: AgentConfig) -> None:
        u = self.usage
        self.usage = TurnUsage(
            input_tokens=u.input_tokens + end.usage.input_tokens,
            output_tokens=u.output_tokens + end.usage.output_tokens,
            cache_read_tokens=u.cache_read_tokens + end.usage.cache_read_tokens,
            cache_write_tokens=u.cache_write_tokens + end.usage.cache_write_tokens,
        )
        self.cost += turn_cost(end.usage, end.model, config)
        self.steps += 1
        self.model = end.model

    @property
    def input_total(self) -> int:
        u = self.usage
        return u.input_tokens + u.cache_read_tokens + u.cache_write_tokens


def turn_cost(usage: TurnUsage, model: str, config: AgentConfig) -> float:
    price = config.prices.get(model)
    if price is None:
        logger.warning("Нет цены модели тренера в config/agent.yaml", extra={"model": model})
        return 0.0
    cache_read = price.cache_read if price.cache_read is not None else price.input
    cache_write = price.cache_write if price.cache_write is not None else price.input
    return (
        usage.input_tokens * price.input
        + usage.cache_read_tokens * cache_read
        + usage.cache_write_tokens * cache_write
        + usage.output_tokens * price.output
    ) / 1_000_000


def message_out(message: ChatMessage) -> dict[str, Any]:
    created = message.created_at
    if created is not None and created.tzinfo is None:
        created = created.replace(tzinfo=dt.UTC)
    return {
        "id": str(message.id),
        "role": message.role,
        "content": message.content,
        "meta": message.meta or {},
        "created_at": created.isoformat() if created else None,
    }


def run_answer(
    db: Session, user: AuthenticatedUser, deps: CoachDeps, setup: AnswerSetup
) -> Iterator[Event]:
    config = deps.config
    limits = config.limits
    run = db.get(AgentRun, setup.run_id)
    if run is None or run.user_id != user.id:
        yield {"type": "error", "message": INTERNAL_ERROR, "retryable": True}
        return
    ctx = ToolContext(
        db=db,
        user=user,
        config=config,
        plans=deps.plans,
        agent_run_id=run.id,
        now=deps.now,
        refs=setup.refs,
    )
    totals = _Totals()
    messages: list[Message] = [*setup.history, UserMessage(setup.request_text)]
    texts: list[str] = []
    # Текст текущего шага, уже показанный пользователю (на случай обрыва посреди шага).
    live_parts: list[str] = []
    shown = False
    replaced = False
    finished = False
    try:
        yield {"type": "start", "run_id": str(run.id)}
        system = setup.system
        for step in range(limits.max_steps):
            last = (
                step == limits.max_steps - 1
                or totals.input_total >= limits.max_input_tokens_per_answer
            )
            end: TurnEnd | None = None
            live = ""
            live_parts.clear()
            violated = False
            # Завершаем транзакцию до вызова модели: соединение возвращается в пул и не
            # занято секундами, пока модель отвечает (лимит клиентов пулера Supabase).
            release_connection(db)
            for event in deps.model.stream_turn(
                system=system,
                history=messages,
                tools=() if last else TOOL_SPECS,
                max_output_tokens=limits.max_output_tokens,
            ):
                if isinstance(event, TextDelta):
                    live += event.text
                    if violated:
                        continue
                    if deps.promise_filter.violates("".join(texts) + live):
                        # Дочитываем поток молча: нужен итог с расходом токенов.
                        violated = True
                        if shown:
                            yield {"type": "retract"}
                        continue
                    shown = True
                    live_parts.append(event.text)
                    yield {"type": "text", "delta": event.text}
                else:
                    end = event
            if end is None:
                raise ExternalServiceError("Тренер", "Ответ оборвался", retryable=True)
            totals.add(end, config)
            # Диагностика обрывов: почему модель закончила шаг (без текста ответа).
            logger.info(
                "Шаг тренера",
                extra={
                    "run_id": str(run.id),
                    "step": step + 1,
                    "model": end.model,
                    "stop_reason": end.stop_reason,
                    "output_tokens": end.usage.output_tokens,
                    "max_output_tokens": limits.max_output_tokens,
                },
            )
            live_parts.clear()
            if violated:
                replaced = True
                release_connection(db)
                texts = [_regenerate(deps, system, messages, totals)]
                break
            if end.message.text.strip():
                texts.append(end.message.text.strip())
            if end.message.tool_calls and not last:
                messages.append(end.message)
                known_actions = len(ctx.actions)
                results = []
                for call in end.message.tool_calls:
                    label = TOOL_LABELS.get(call.name, "Работаю с данными")
                    yield {"type": "tool", "name": call.name, "label": label, "status": "start"}
                    result = run_tool(ctx, call)
                    totals.tools.append({"name": call.name, "ok": not result.is_error})
                    yield {"type": "tool", "name": call.name, "label": label, "status": "done"}
                    results.append(result)
                for card in ctx.actions[known_actions:]:
                    yield {"type": "action", "action": card}
                messages.append(ToolResultsMessage(tuple(results)))
                continue
            break

        final_text = "\n\n".join(texts).strip() or EMPTY_ANSWER
        if deps.promise_filter.violates(final_text):
            replaced = True
            final_text = SAFE_FALLBACK
        links = check_links(final_text, ctx.refs)
        if links.unverified:
            logger.info("Ссылки тренера без опоры в данных", extra={"count": links.unverified})
        status = "blocked" if final_text == SAFE_FALLBACK else "completed"
        saved = _save_answer(db, run, setup, links.text, links, ctx.actions, replaced)
        _finish_run(run, totals, status, None, deps.now())
        db.commit()
        finished = True
        yield {
            "type": "done",
            "message": message_out(saved),
            "usage": _usage_event(db, user, deps),
        }
    except ExternalServiceError as exc:
        db.rollback()
        logger.warning(
            "Тренер не ответил",
            extra={"service": exc.service, "status": exc.details.get("http_status")},
        )
        _fail(db, run, setup, totals, [*texts, "".join(live_parts)], shown, exc.service, deps)
        finished = True
        yield {"type": "error", "message": exc.message, "retryable": exc.retryable}
    except Exception:
        db.rollback()
        logger.exception("Сбой цикла тренера")
        _fail(db, run, setup, totals, [*texts, "".join(live_parts)], shown, "internal", deps)
        finished = True
        yield {"type": "error", "message": INTERNAL_ERROR, "retryable": True}
    finally:
        if not finished:
            # Клиент закрыл соединение: запуск отменён, показанный текст не сохраняется.
            db.rollback()
            _finish_run(run, totals, "cancelled", "client_closed", deps.now())
            if not shown:
                run.counted = False
            _drop_placeholders(db, setup, drop_user=not shown)
            db.commit()


def release_connection(db: Session) -> None:
    """Коммит без изменений: транзакция закрывается, соединение уходит в пул.

    expire_on_commit=False у фабрики сессий: загруженные объекты остаются доступны.
    """
    if db.in_transaction():
        db.commit()


def _regenerate(deps: CoachDeps, system: str, messages: list[Message], totals: _Totals) -> str:
    """Один новый вариант без инструментов, с поправкой. Не прошёл — безопасный текст."""
    end: TurnEnd | None = None
    for event in deps.model.stream_turn(
        system=system + "\n" + CORRECTION_PROMISE,
        history=messages,
        tools=(),
        max_output_tokens=deps.config.limits.max_output_tokens,
    ):
        if isinstance(event, TurnEnd):
            end = event
    if end is None:
        return SAFE_FALLBACK
    totals.add(end, deps.config)
    text = end.message.text.strip()
    if not text or deps.promise_filter.violates(text):
        return SAFE_FALLBACK
    return text


def _save_answer(
    db: Session,
    run: AgentRun,
    setup: AnswerSetup,
    text: str,
    links: Any,
    actions: list[dict[str, Any]],
    replaced: bool,
) -> ChatMessage:
    meta: dict[str, Any] = {
        "kind": "greeting" if setup.greeting_message_id else "answer",
        "advice_ids": links.advice_ids,
        "timecodes": links.timecodes,
        "actions": actions,
    }
    if replaced:
        meta["replaced"] = True
    content = text[:CHAT_MESSAGE_MAX_CHARS]
    if setup.greeting_message_id is not None:
        message = db.get(ChatMessage, setup.greeting_message_id)
        if message is not None and message.user_id == run.user_id:
            message.content = content
            message.meta = {**meta, "status": "ready"}
            message.agent_run_id = run.id
            return message
    message = ChatMessage(
        user_id=run.user_id,
        project_id=setup.project_id,
        report_id=setup.report_id,
        agent_run_id=run.id,
        role="assistant",
        content=content,
        meta=meta,
        # Реальное время, как у сообщения пользователя (conversation.py): порядок однозначен.
        created_at=jobs_service.utc_now(),
    )
    db.add(message)
    db.flush()
    db.refresh(message)
    if setup.user_message_id is not None:
        user_message = db.get(ChatMessage, setup.user_message_id)
        if user_message is not None and user_message.user_id == run.user_id:
            user_message.agent_run_id = run.id
    return message


def _finish_run(
    run: AgentRun, totals: _Totals, status: str, error: str | None, moment: dt.datetime
) -> None:
    run.status = status
    run.error = error
    run.steps = totals.steps
    run.input_tokens = totals.input_total
    run.output_tokens = totals.usage.output_tokens
    run.cost_usd = Decimal(str(round(totals.cost, 6)))
    run.tool_calls = list(totals.tools)
    if totals.model:
        run.model = totals.model
    run.finished_at = moment


def _fail(
    db: Session,
    run: AgentRun,
    setup: AnswerSetup,
    totals: _Totals,
    texts: list[str],
    shown: bool,
    error: str,
    deps: CoachDeps,
) -> None:
    _finish_run(run, totals, "failed", error[:100], deps.now())
    if not shown:
        # Ничего не показано: не считаем в лимит, и повтор не создаст дубль сообщения.
        run.counted = False
        _drop_placeholders(db, setup, drop_user=True)
    else:
        partial = ("\n\n".join(t.strip() for t in texts if t.strip()) + INTERRUPTED_NOTE).strip()
        _save_answer(db, run, setup, partial, check_links(partial, setup.refs), [], False)
    db.commit()


def _drop_placeholders(db: Session, setup: AnswerSetup, *, drop_user: bool) -> None:
    if setup.greeting_message_id is not None:
        greeting = db.get(ChatMessage, setup.greeting_message_id)
        if greeting is not None and (greeting.meta or {}).get("status") == "pending":
            db.delete(greeting)
    if drop_user and setup.user_message_id is not None:
        message = db.get(ChatMessage, setup.user_message_id)
        if message is not None:
            db.delete(message)


def _usage_event(db: Session, user: AuthenticatedUser, deps: CoachDeps) -> dict[str, int]:
    usage = daily_usage(db, user, deps.plans, deps.now())
    return {"used_today": usage.used, "limit_today": usage.limit, "left_today": usage.left}
