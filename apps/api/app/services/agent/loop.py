"""Цикл тренера: модель → инструменты → модель, до max_steps шагов, поток событий для клиента.

События (по одному JSON на строку, см. routers/agent.py):
  start {run_id} · text {delta} · tool {name, label, status} · action {action}
  · retract {} (показанный текст забракован фильтром, идёт новый вариант)
  · rewriting {} (поток оборвался посреди ответа, ответ пишется заново; показанный
    текст остаётся на экране) · replace {text} (весь показанный текст заменяется этим)
  · done {message, usage} · error {message, retryable}

Обрыв потока после первого показанного слова: ответ один раз тихо пишется заново
(без инструментов, по тем же данным) и заменяет показанный текст событием replace.
Не вышло — ошибка с retryable=true: обрывок не сохраняется, запуск не идёт в дневной
лимит, сообщение пользователя удаляется, чтобы «Повторить» не создал дубль.

Запись в БД: запуск в agent_runs (токены, стоимость, шаги, имена инструментов, статус),
ответ в chat_messages. Если модель упала до первого слова, запуск не идёт в дневной лимит,
а сообщение пользователя удаляется (повтор не создаст дубль).
"""

import datetime as dt
import logging
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.core.agent_config import AgentConfig
from app.core.locale import Locale
from app.core.messages import translate
from app.core.plans import PlansConfig
from app.core.pricing import price_at, token_cost
from app.core.security import AuthenticatedUser
from app.db.models import CHAT_MESSAGE_MAX_CHARS, AgentRun, ChatMessage
from app.services import jobs as jobs_service
from app.services.agent import answer_format, highlights, labels, wordcheck
from app.services.agent.greeting import CODE_MODEL
from app.services.agent.guard import MIN_STRIPPED_CHARS, KnownRefs, PromiseFilter, check_links
from app.services.agent.hook_facts import HookVocabulary, build_vocabulary, invented_in_answer
from app.services.agent.limits import coach_usage, usage_payload
from app.services.agent.model import (
    CoachModel,
    Message,
    TextDelta,
    ToolResultsMessage,
    TurnEnd,
    TurnUsage,
    UserMessage,
)
from app.services.agent.prompts import (
    CORRECTION_PROMISE,
    PROMPT_VERSION,
    SAFE_FALLBACK,
    correction_text,
    prompt_version,
)
from app.services.agent.report_facts import numbers_in
from app.services.agent.tools import (
    TOOL_LABELS,
    TOOL_SPECS,
    ToolContext,
    hook_source,
    run_tool,
)
from app.services.external import ExternalServiceError

logger = logging.getLogger(__name__)

EMPTY_ANSWER = "Не получилось сформулировать ответ. Спроси ещё раз, пожалуйста."
# Пометка обрывка в ответах до 24.11.2026 (теперь обрывки не сохраняются): ищет coach_runs.py.
INTERRUPTED_NOTE = "\n\n(Ответ прервался: тренер временно недоступен.)"
INTERNAL_ERROR = "Что-то пошло не так. Попробуй ещё раз"
BROKEN_ANSWER = "Ответ прервался: тренер временно недоступен. Нажми «Повторить»"
DEADLINE_ANSWER = "Тренер не успел ответить вовремя. Нажми «Повторить»"
# Тексты сбоя провайдера для пользователя — по коду ошибки (08.12.2026): без названий моделей
# и ответов провайдера (они только в логе). Переводятся каталогом app/core/messages.py.
COACH_UNAVAILABLE = "AI-тренер временно недоступен. Попробуй ещё раз чуть позже"
COACH_LIMIT = "Слишком много запросов к AI-тренеру. Попробуй чуть позже"
COACH_NO_ANSWER = "Не удалось получить ответ. Попробуй повторить запрос"


def coach_error_message(exc: ExternalServiceError) -> str:
    """Текст для пользователя по коду ошибки; техническая причина остаётся в логе."""
    if exc.message == DEADLINE_ANSWER:
        return DEADLINE_ANSWER
    if exc.code == "interrupted":
        return BROKEN_ANSWER
    if exc.code in {"rate_limited", "quota_exceeded"}:
        return COACH_LIMIT
    if exc.code in {"invalid_response", "rejected"}:
        return COACH_NO_ANSWER
    return COACH_UNAVAILABLE


Event = dict[str, Any]


@dataclass(frozen=True)
class CoachDeps:
    model: CoachModel
    config: AgentConfig
    plans: PlansConfig
    # forbidden_phrases из ai.yaml и agent.yaml вместе.
    promise_filter: PromiseFilter
    now: Callable[[], dt.datetime]
    # Часы для жёсткого срока ответа (limits.answer_deadline_sec).
    monotonic: Callable[[], float] = time.monotonic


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
    # Советы, на которые тренер уже ссылался в диалоге, и вопрос про хук ли это.
    advised: list[str] = field(default_factory=list)
    hook_request: bool = False
    # Язык ответа (язык пользователя, этап 3).
    locale: Locale = "ru"
    # Тексты, которые тренер может цитировать без срабатывания фильтра обещаний: речь
    # ролика и вопрос автора (07.12.2026).
    quotable: tuple[str, ...] = ()


@dataclass
class _Totals:
    usage: TurnUsage = field(default_factory=TurnUsage)
    cost: float = 0.0
    steps: int = 0
    model: str | None = None
    tools: list[dict[str, Any]] = field(default_factory=list)
    # Модели без цены в config/agent.yaml: их расход не посчитан (cost_usd занижен).
    unpriced: set[str] = field(default_factory=set)
    # Хоть один шаг упёрся в предел выходных токенов: текст может оборваться на полуслове.
    cut_short: bool = False

    def add(self, end: TurnEnd, config: AgentConfig, moment: dt.datetime) -> None:
        u = self.usage
        self.usage = TurnUsage(
            input_tokens=u.input_tokens + end.usage.input_tokens,
            output_tokens=u.output_tokens + end.usage.output_tokens,
            cache_read_tokens=u.cache_read_tokens + end.usage.cache_read_tokens,
            cache_write_tokens=u.cache_write_tokens + end.usage.cache_write_tokens,
        )
        cost = turn_cost(end.usage, end.model, config, moment)
        if cost is None:
            self.unpriced.add(end.model)
        else:
            self.cost += cost
        self.steps += 1
        self.model = end.model
        self.cut_short = self.cut_short or end.stop_reason == "max_tokens"

    @property
    def input_total(self) -> int:
        u = self.usage
        return u.input_tokens + u.cache_read_tokens + u.cache_write_tokens


def turn_cost(
    usage: TurnUsage, model: str, config: AgentConfig, moment: dt.datetime
) -> float | None:
    """Стоимость шага по модели, которая ответила, и цене на день запроса; None — цены нет."""
    price = price_at(config.prices, model, moment)
    if price is None:
        logger.warning("Нет цены модели тренера в config/agent.yaml", extra={"model": model})
        return None
    return token_cost(
        price,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cache_read_tokens=usage.cache_read_tokens,
        cache_write_tokens=usage.cache_write_tokens,
    )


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
        yield {"type": "error", "code": "internal", "message": INTERNAL_ERROR, "retryable": True}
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
    # Цитаты из речи ролика и вопроса автора обещанием не считаются (07.12.2026).
    promises = deps.promise_filter.allowing(*setup.quotable)
    totals = _Totals()
    messages: list[Message] = [*setup.history, UserMessage(setup.request_text)]
    texts: list[str] = []
    # Текст текущего шага, уже показанный пользователю (на случай обрыва посреди шага).
    live_parts: list[str] = []
    shown = False
    replaced = False
    rewritten = False
    finished = False
    quality: dict[str, Any] = {}
    started = deps.monotonic()

    def left() -> float:
        return limits.answer_deadline_sec - (deps.monotonic() - started)

    def overdue() -> bool:
        return left() <= 0

    def deadline_error() -> ExternalServiceError:
        logger.warning(
            "Тренер не уложился в срок ответа",
            extra={"run_id": str(run.id), "deadline_sec": limits.answer_deadline_sec},
        )
        return ExternalServiceError("Тренер", DEADLINE_ANSWER, retryable=True, code="timeout")

    try:
        yield {"type": "start", "run_id": str(run.id)}
        # Какая версия промпта и какая модель отвечает: видно в логе API (и в meta ответа).
        logger.info(
            "Запуск тренера",
            extra={"run_id": str(run.id), "prompt": PROMPT_VERSION, "model": deps.model.model},
        )
        system = setup.system
        coded = _code_answer(setup)
        if coded is not None:
            # Все советы отчёта уже названы: отвечает код, запрос к модели не тратится.
            run.model = CODE_MODEL
            # Ответ без модели ничего не стоит: в лимит сообщений не идёт.
            run.counted = False
            quality["source"] = CODE_MODEL
            shown = True
            yield {"type": "text", "delta": coded}
        for step in range(limits.max_steps if coded is None else 0):
            last = (
                step == limits.max_steps - 1
                or totals.input_total >= limits.max_input_tokens_per_answer
            )
            if overdue():
                if texts:
                    break  # срок вышел: отдаём то, что модель уже написала
                raise deadline_error()
            end: TurnEnd | None = None
            live = ""
            live_parts.clear()
            violated = False
            # Завершаем транзакцию до вызова модели: соединение возвращается в пул и не
            # занято секундами, пока модель отвечает (лимит клиентов пулера Supabase).
            release_connection(db)
            try:
                for event in deps.model.stream_turn(
                    system=system,
                    history=messages,
                    tools=() if last else TOOL_SPECS,
                    max_output_tokens=limits.max_output_tokens,
                    budget_sec=left(),
                ):
                    if overdue():
                        raise deadline_error()
                    if isinstance(event, TextDelta):
                        live += event.text
                        if violated:
                            continue
                        if promises.violates_so_far("".join(texts) + live):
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
                    raise ExternalServiceError(
                        "Тренер", "Ответ оборвался", retryable=True, code="interrupted"
                    )
            except ExternalServiceError as exc:
                # До первого слова повторы и запасные модели уже были (retry.py). Обрыв
                # посреди показанного текста — один раз пишем ответ заново целиком.
                if not live_parts or rewritten or overdue():
                    raise
                rewritten = True
                log_provider_error("Обрыв ответа тренера, пишем заново", exc, run.id, step + 1)
                yield {"type": "rewriting"}
                release_connection(db)
                text = _rewrite(deps, system, messages, totals, left())
                if promises.violates("\n\n".join([*texts, text])):
                    replaced = True
                    text = _regenerate(deps, system, messages, totals, promises)
                texts.append(text)
                live_parts.clear()
                yield {"type": "replace", "text": "\n\n".join(texts)}
                break
            totals.add(end, config, deps.now())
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
                texts = [_regenerate(deps, system, messages, totals, promises)]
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

        final_text = coded or "\n\n".join(texts).strip() or EMPTY_ANSWER
        # Выделения ==фраза== снимаются до проверок и возвращаются к тем же фразам в конце
        # (highlights.py); у ответов кода выделений нет.
        final_text, marks = highlights.extract(final_text)
        if coded is not None:
            marks = []
        if promises.violates(final_text):
            replaced = True
            final_text = SAFE_FALLBACK
        known_numbers = _known_numbers(setup, ctx, messages)
        hook = _hook_vocabulary(ctx, setup)
        release_connection(db)
        # Нарушения, которые исправит только модель: один повтор на все сразу.
        problems = (
            _problems(final_text, config, ctx.refs, known_numbers, hook) if coded is None else {}
        )
        if problems and final_text != SAFE_FALLBACK and not overdue():
            logger.warning(
                "Ответ тренера переписывается по проверкам",
                extra={
                    "run_id": str(run.id),
                    "model": totals.model,
                    **{f"{name}_count": len(found) for name, found in problems.items()},
                },
            )
            quality["problems"] = problems
            yield {"type": "rewriting"}
            try:
                fixed = _rewrite(
                    deps, system + "\n" + correction_text(problems), messages, totals, left()
                )
            except ExternalServiceError as exc:
                log_provider_error("Не удалось переписать ответ", exc, run.id, 0)
                fixed = ""
            fixed, fixed_marks = highlights.extract(fixed)
            if fixed and not promises.violates(fixed):
                final_text = fixed
                marks = fixed_marks
                quality["rewritten"] = True
                yield {"type": "replace", "text": final_text}
            remains = _problems(final_text, config, ctx.refs, known_numbers, hook)
            if remains:
                quality["problems_left"] = remains
        if totals.cut_short and final_text != SAFE_FALLBACK and coded is None:
            # Модель упёрлась в предел токенов (аудит 01.12.2026: ответ кончался на
            # «Чтобы ролик удержи»): хвост без конца предложения не показываем.
            trimmed = answer_format.trim_unfinished(final_text)
            if trimmed != final_text:
                quality["cut_short"] = True
                final_text = trimmed
        if final_text != SAFE_FALLBACK and coded is None:
            polished = answer_format.polish(
                check_links(final_text, ctx.refs).text,
                ctx.refs,
                question=setup.request_text,
                advised=setup.advised,
                known_numbers=known_numbers,
                drop_item=hook.rejects if hook is not None else None,
                locale=setup.locale,
            )
            final_text = polished.text
            fixes = {name: count for name, count in polished.changes.items() if count}
            if polished.removed_numbers:
                quality["removed_numbers"] = polished.removed_numbers
            if fixes:
                quality["fixes"] = fixes
                logger.info(
                    "Ответ тренера приведён к отчёту",
                    extra={"run_id": str(run.id), "model": totals.model, "fixes": fixes},
                )
        links = check_links(final_text, ctx.refs)
        if links.unverified:
            logger.info("Ссылки тренера без опоры в данных", extra={"count": links.unverified})
        status = "blocked" if final_text == SAFE_FALLBACK else "completed"
        quality["prompt"] = prompt_version(setup.locale)
        if is_lite_model(totals.model) and not is_lite_model(deps.model.model):
            # Основную модель подменила облегчённая: пометка в ответе. Если облегчённая и есть
            # основная (AGENT_MODEL), пометки нет.
            quality["lite_substitute"] = totals.model
        # Постоянные тексты кода (безопасный ответ, «нет данных») — на языке пользователя.
        shown_text = translate(links.text, setup.locale)
        if status == "completed" and marks:
            shown_text = highlights.apply(shown_text, marks)
        saved = _save_answer(db, run, setup, shown_text, links, ctx.actions, replaced)
        saved.meta = {**(saved.meta or {}), **quality}
        if setup.locale == "ru":
            # Словарь pymorphy3 — только русский.
            _mark_quality(saved, run, totals)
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
        log_provider_error("Тренер не ответил", exc, run.id, totals.steps + 1)
        _fail(db, run, setup, totals, exc.service, deps)
        finished = True
        message = (
            BROKEN_ANSWER if shown and exc.message != DEADLINE_ANSWER else coach_error_message(exc)
        )
        yield {
            "type": "error",
            "code": "interrupted" if message == BROKEN_ANSWER else exc.code,
            "message": message,
            "retryable": exc.retryable or shown,
        }
    except Exception:
        db.rollback()
        logger.exception("Сбой цикла тренера")
        _fail(db, run, setup, totals, "internal", deps)
        finished = True
        yield {"type": "error", "code": "internal", "message": INTERNAL_ERROR, "retryable": True}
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


def _code_answer(setup: AnswerSetup) -> str | None:
    """Ответ без модели: «что ещё?», когда все советы отчёта уже названы в диалоге."""
    facts = setup.refs.facts
    if facts is None or setup.hook_request or not answer_format.is_what_else(setup.request_text):
        return None
    if any(advice not in setup.advised for advice in facts.priority):
        return None
    return answer_format.what_else_answer(facts, setup.advised, setup.locale)


def is_lite_model(model: str | None) -> bool:
    """Облегчённый вариант модели (gemini-…-flash-lite, claude-haiku-…)."""
    name = (model or "").lower()
    return name.endswith("-lite") or "-lite-" in name or "haiku" in name


def _known_numbers(
    setup: AnswerSetup, ctx: ToolContext, messages: list[Message]
) -> set[str] | None:
    """Числа, которые тренер может называть: отчёт, данные инструментов, слова автора.

    None — ответ не про один отчёт (общий чат): числа не проверяются.
    """
    if ctx.refs.facts is None:
        return None
    known = set(ctx.refs.numbers) | numbers_in(setup.request_text)
    for message in messages:
        if isinstance(message, UserMessage):
            known |= numbers_in(message.text)
        elif isinstance(message, ToolResultsMessage):
            for result in message.results:
                known |= numbers_in(result.content)
    return known


@dataclass(frozen=True)
class _Hook:
    vocabulary: HookVocabulary
    morph: Any
    # Просьба переписать хук: проверяются варианты (и пункты списка), иначе — тексты в «».
    hook: bool

    def invented(self, text: str) -> list[str]:
        return invented_in_answer(text, self.vocabulary, self.morph, hook=self.hook)

    def rejects(self, text: str) -> bool:
        return bool(self.invented(text))


def _hook_vocabulary(ctx: ToolContext, setup: AnswerSetup) -> _Hook | None:
    """Словарь речи и темы ролика для проверки новых формулировок (хук, текст на экране,
    призыв): выдуманные названия и бренды. None — разговор не о проекте или нет отчёта."""
    if setup.project_id is None:
        return None
    source = hook_source(ctx, setup.project_id)
    if source is None:
        return None
    morph = wordcheck.analyzer() if setup.locale == "ru" else None
    return _Hook(build_vocabulary(source[0], source[1], morph), morph, setup.hook_request)


def _problems(
    text: str,
    config: AgentConfig,
    refs: KnownRefs,
    known_numbers: set[str] | None,
    hook: _Hook | None,
) -> dict[str, list[str]]:
    found = {
        "steps": answer_format.step_violations(text, config.forbidden_step_verbs),
        # Предложения про громкость всё равно заменит шаг из отчёта: их числа не проверяем.
        "numbers": (
            answer_format.unknown_numbers(
                answer_format.without_loudness(text) if _has_loudness(refs) else text,
                known_numbers,
            )
            if known_numbers is not None
            else []
        ),
        "hook_nouns": hook.invented(text) if hook is not None else [],
    }
    return {name: values for name, values in found.items() if values}


def _has_loudness(refs: KnownRefs) -> bool:
    return refs.facts is not None and refs.facts.loudness_text is not None


def _mark_quality(saved: ChatMessage, run: AgentRun, totals: _Totals) -> None:
    """Проверки текста без перегенерации: отметки в meta сообщения, в лог — только числа."""
    marks: dict[str, Any] = {}
    strange = wordcheck.unknown_words(saved.content)
    if strange:
        marks["unknown_words"] = strange
    grammar = labels.verb_mismatches(saved.content, wordcheck.analyzer())
    if grammar:
        marks["grammar"] = grammar
    if not marks:
        return
    saved.meta = {**(saved.meta or {}), **marks}
    logger.warning(
        "Проверка текста ответа тренера",
        extra={
            "run_id": str(run.id),
            "model": totals.model,
            "unknown_words": len(strange),
            "grammar": len(grammar),
        },
    )


def log_provider_error(
    message: str, exc: ExternalServiceError, run_id: uuid.UUID, step: int
) -> None:
    """Код и причина ошибки провайдера. В details только ответ сервиса (код, статус и
    текст ошибки без ключа), а не содержимое запроса: речи и отчёта в логе нет."""
    details = exc.details or {}
    logger.warning(
        message,
        extra={
            "run_id": str(run_id),
            "step": step,
            "service": exc.service,
            "http_status": details.get("http_status"),
            "provider_status": details.get("status"),
            "reason": details.get("message"),
            "retryable": exc.retryable,
        },
    )


def _rewrite(
    deps: CoachDeps,
    system: str,
    messages: list[Message],
    totals: _Totals,
    budget_sec: float,
) -> str:
    """Ответ заново после обрыва: без инструментов, текст собирается целиком, а не
    потоком (на экране пока остаётся прежний текст). Ошибка — ExternalServiceError."""
    end: TurnEnd | None = None
    for event in deps.model.stream_turn(
        system=system,
        history=messages,
        tools=(),
        max_output_tokens=deps.config.limits.max_output_tokens,
        budget_sec=budget_sec,
    ):
        if isinstance(event, TurnEnd):
            end = event
    if end is None:
        raise ExternalServiceError("Тренер", "Ответ оборвался", retryable=True, code="interrupted")
    totals.add(end, deps.config, deps.now())
    logger.info(
        "Ответ тренера написан заново",
        extra={"stop_reason": end.stop_reason, "output_tokens": end.usage.output_tokens},
    )
    text = end.message.text.strip()
    if not text:
        raise ExternalServiceError(
            "Тренер", "Пустой ответ после обрыва", retryable=True, code="invalid_response"
        )
    return text


def _regenerate(
    deps: CoachDeps,
    system: str,
    messages: list[Message],
    totals: _Totals,
    promises: PromiseFilter,
) -> str:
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
    totals.add(end, deps.config, deps.now())
    text = end.message.text.strip()
    if not text:
        return SAFE_FALLBACK
    if promises.violates(text):
        # Второй вариант тоже с обещанием: убираем только такие предложения (с v10 цепкие
        # формулировки хука чаще съезжают в «точно залетит»), а не весь ответ.
        stripped, removed = promises.strip(text)
        logger.info("Из ответа тренера убраны обещания", extra={"sentences": removed})
        if len(stripped) < MIN_STRIPPED_CHARS or promises.violates(stripped):
            return SAFE_FALLBACK
        return stripped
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
    # Цены нет — расход неизвестен, а не нулевой: явная отметка рядом с токенами.
    run.tool_calls = list(totals.tools) + [
        {"name": "cost_unknown", "ok": False, "model": model} for model in sorted(totals.unpriced)
    ]
    if totals.model:
        run.model = totals.model
    run.finished_at = moment


def _fail(
    db: Session,
    run: AgentRun,
    setup: AnswerSetup,
    totals: _Totals,
    error: str,
    deps: CoachDeps,
) -> None:
    """Ответа нет: обрывок не сохраняется, в лимит не идёт, сообщение пользователя
    удаляется — «Повторить» отправит тот же вопрос без дубля в истории."""
    _finish_run(run, totals, "failed", error[:100], deps.now())
    run.counted = False
    _drop_placeholders(db, setup, drop_user=True)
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


def _usage_event(db: Session, user: AuthenticatedUser, deps: CoachDeps) -> dict[str, object]:
    return usage_payload(coach_usage(db, user, deps.plans, deps.now()))
