"""ИИ-тренер: поток ответа (NDJSON, читается fetch-ом с токеном в заголовке), диалог, карточки.

Поток — одна JSON-строка на событие (см. services/agent/loop.py). Проверки лимитов и
владельца выполняются до начала потока: ошибка приходит обычным ответом 4xx с detail.
"""

import json
import uuid
from collections.abc import Iterator
from functools import lru_cache
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from app.core.agent_config import get_agent_config
from app.core.ai_config import get_ai_config
from app.core.locale import Locale, RequestLocale
from app.core.messages import translate
from app.core.plans import get_plans
from app.core.security import CurrentUser
from app.db.models import ChatMessage
from app.db.session import DbFactory, DbSession
from app.schemas.agent import ActionResultOut, ChatRequest, ConversationOut, GreetingRequest
from app.services import jobs as jobs_service
from app.services.agent import actions as actions_service
from app.services.agent import conversation as conversation_service
from app.services.agent.clients import build_coach_model
from app.services.agent.guard import PromiseFilter
from app.services.agent.limits import daily_usage
from app.services.agent.loop import CoachDeps, message_out, run_answer

router = APIRouter(prefix="/agent", tags=["agent"])

NDJSON = "application/x-ndjson"
STREAM_HEADERS = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}


@lru_cache
def _coach_model() -> Any:
    return build_coach_model(get_agent_config())


def get_coach_deps() -> CoachDeps:
    agent_config = get_agent_config()
    patterns = (*get_ai_config().forbidden_phrases, *agent_config.forbidden_phrases)
    return CoachDeps(
        model=_coach_model(),
        config=agent_config,
        plans=get_plans(),
        promise_filter=PromiseFilter(patterns),
        now=jobs_service.utc_now,
    )


CoachDepsDep = Annotated[CoachDeps, Depends(get_coach_deps)]
ClockDep = Annotated[jobs_service.Clock, Depends(jobs_service.get_clock)]


def _localized(event: dict[str, Any], locale: Locale) -> dict[str, Any]:
    """Постоянные тексты событий (ошибки, подписи инструментов, безопасный ответ) — на языке
    пользователя. Текст модели уже на нём (правило языка промпта)."""
    if locale == "ru":
        return event
    out = dict(event)
    for key in ("message", "label", "text"):
        if isinstance(out.get(key), str):
            out[key] = translate(out[key], locale)
    return out


def _ndjson(
    events: Iterator[dict[str, Any]], session: Session, locale: Locale = "ru"
) -> Iterator[str]:
    try:
        for event in events:
            yield json.dumps(_localized(event, locale), ensure_ascii=False) + "\n"
    finally:
        close = getattr(events, "close", None)
        if callable(close):
            close()
        session.close()


def _finish_stream(events: Iterator[dict[str, Any]], session: Session) -> None:
    """После ответа, в том числе при обрыве соединения клиентом: генератор закрывается
    (запуск помечается отменённым) и сессия возвращает соединение в пул."""
    close = getattr(events, "close", None)
    try:
        if callable(close):
            close()
    except ValueError:
        # Генератор ещё выполняется в другом потоке: его закроет _ndjson.
        pass
    finally:
        session.close()


def _stream(
    events: Iterator[dict[str, Any]], session: Session, locale: Locale = "ru"
) -> StreamingResponse:
    return StreamingResponse(
        _ndjson(events, session, locale),
        media_type=NDJSON,
        headers=STREAM_HEADERS,
        background=BackgroundTask(_finish_stream, events, session),
    )


@router.post("/chat", responses={200: {"content": {NDJSON: {}}, "description": "Поток событий"}})
def chat(
    request: ChatRequest,
    user: CurrentUser,
    factory: DbFactory,
    deps: CoachDepsDep,
    locale: RequestLocale,
) -> StreamingResponse:
    """Сообщение тренеру. Дневной лимит проверяется до потока (429)."""
    session = factory()
    try:
        setup = conversation_service.prepare_chat(session, user, deps, request, locale)
    except Exception:
        session.close()
        raise
    return _stream(run_answer(session, user, deps, setup), session, locale)


@router.post(
    "/greeting", responses={200: {"content": {NDJSON: {}}, "description": "Поток событий"}}
)
def greeting(
    request: GreetingRequest,
    user: CurrentUser,
    factory: DbFactory,
    deps: CoachDepsDep,
    locale: RequestLocale,
) -> StreamingResponse:
    """Первое сообщение с планом по отчёту. Не идёт в дневной лимит; одно на отчёт."""
    session = factory()
    try:
        prepared = conversation_service.prepare_greeting(
            session, user, deps, request.project_id, locale
        )
    except Exception:
        session.close()
        raise
    # Приветствие пишет код по отчёту (без модели): сразу готовое сообщение.
    return _stream(iter([_ready_event(session, user, deps, prepared)]), session, locale)


def _ready_event(
    session: Session, user: Any, deps: CoachDeps, message: ChatMessage
) -> dict[str, Any]:
    if (message.meta or {}).get("status") == conversation_service.PENDING:
        # Приветствие пишет параллельный запрос: клиент заберёт его из /agent/conversation.
        return {"type": "pending"}
    usage = daily_usage(session, user, deps.plans, deps.now())
    return {
        "type": "done",
        "message": message_out(message),
        "usage": {
            "used_today": usage.used,
            "limit_today": usage.limit,
            "left_today": usage.left,
            "unlimited": usage.unlimited,
        },
    }


@router.get("/conversation")
def get_conversation(
    user: CurrentUser,
    db: DbSession,
    deps: CoachDepsDep,
    project_id: Annotated[uuid.UUID | None, Query()] = None,
) -> ConversationOut:
    """Сообщения диалога (проект или общий чат), остаток лимита, состояние приветствия."""
    return conversation_service.conversation(db, user, deps, project_id)


@router.delete("/conversation", status_code=status.HTTP_204_NO_CONTENT)
def clear_conversation(
    user: CurrentUser,
    db: DbSession,
    project_id: Annotated[uuid.UUID | None, Query()] = None,
) -> Response:
    """«Новый диалог»: сообщения удаляются (учёт расходов в agent_runs остаётся)."""
    conversation_service.clear_conversation(db, user, project_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/actions/{action_id}/confirm")
def confirm_action(
    action_id: uuid.UUID,
    user: CurrentUser,
    db: DbSession,
    clock: ClockDep,
    locale: RequestLocale,
) -> ActionResultOut:
    """Кнопка «Подтвердить» на карточке. Повторное нажатие — 409, чужая карточка — 404."""
    return actions_service.confirm_action(
        db, user, get_plans(), action_id, now=clock, report_language=locale
    )


@router.post("/actions/{action_id}/decline")
def decline_action(
    action_id: uuid.UUID, user: CurrentUser, db: DbSession, clock: ClockDep
) -> ActionResultOut:
    return actions_service.decline_action(db, user, action_id, now=clock)
