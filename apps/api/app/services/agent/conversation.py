"""Диалог с тренером: история, подготовка ответа, приветствие, очистка. Владелец — из сессии."""

import datetime as dt
import logging
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import ColumnElement, delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import ServiceError
from app.core.locale import Locale
from app.core.scoring_config import get_scoring_config
from app.core.security import AuthenticatedUser
from app.db.models import AgentRun, ChatMessage, Project, Report, Transcript, UserNote, Video
from app.schemas.agent import (
    ChatMessageOut,
    ChatRequest,
    CoachUsage,
    ConversationOut,
    GreetingState,
)
from app.services import brand as brand_service
from app.services import jobs as jobs_service
from app.services import projects as projects_service
from app.services.agent.coach_texts import coach_texts
from app.services.agent.greeting import CODE_MODEL, greeting_text
from app.services.agent.guard import KnownRefs, check_links, clean_data, clean_text
from app.services.agent.hook_facts import is_hook_request
from app.services.agent.limits import coach_usage, conversation_tokens, reserve_run
from app.services.agent.loop import AnswerSetup, CoachDeps
from app.services.agent.model import AssistantMessage, Message, UserMessage
from app.services.agent.prompts import (
    QUICK_ACTIONS,
    build_system_prompt,
)
from app.services.agent.tools import (
    DATA_MAX_CHARS,
    history_items,
    report_payload,
    speech_refs,
    speech_segments,
)
from app.services.reports import parse_report

logger = logging.getLogger(__name__)

GREETING = "greeting"
PENDING = "pending"


@dataclass(frozen=True)
class ProjectContext:
    project: Project | None
    report: Report | None
    refs: KnownRefs
    # Отчёт и вся речь ролика — в системный промпт сразу (с 29.11.2026, промпт v10): модель
    # видит всё без вызова инструментов, ответ глубже и на один запрос короче.
    data: dict[str, Any] | None = None


def _project_context(
    db: Session, user: AuthenticatedUser, project_id: uuid.UUID | None
) -> ProjectContext:
    if project_id is None:
        return ProjectContext(project=None, report=None, refs=KnownRefs())
    project = projects_service.get_project(db, user.id, project_id)
    if project is None:
        raise ServiceError(404, "Проект не найден")
    video = jobs_service.current_video(db, user.id, project.id)
    report = jobs_service.latest_report(db, user.id, video.id) if video is not None else None
    refs = KnownRefs()
    data: dict[str, Any] | None = None
    if video is not None and report is not None and report.report is not None:
        duration = float(video.duration) if video.duration is not None else None
        payload, refs = report_payload(project, video, report)
        words = db.get(Transcript, video.id)
        segments = (
            speech_segments(list(words.words or []))
            if words is not None and words.user_id == user.id
            else []
        )
        refs.merge(speech_refs(segments, duration))
        # Та же чистка, что у результатов инструментов: без управляющих и невидимых символов
        # (название проекта и речь — данные пользователя).
        data = clean_data({"report": payload, "speech": segments}, DATA_MAX_CHARS)
    return ProjectContext(project=project, report=report, refs=refs, data=data)


def _speech_texts(context: ProjectContext) -> tuple[str, ...]:
    """Речь ролика фразами (её тренер может цитировать, см. PromiseFilter.allowing)."""
    if not context.data:
        return ()
    speech = context.data.get("speech") or []
    return tuple(str(item.get("text", "")) for item in speech if isinstance(item, dict))


def _conversation_filter(
    user_id: uuid.UUID, project_id: uuid.UUID | None
) -> list[ColumnElement[bool]]:
    return [
        ChatMessage.user_id == user_id,
        ChatMessage.project_id.is_(None)
        if project_id is None
        else ChatMessage.project_id == project_id,
    ]


def load_history(
    db: Session, user_id: uuid.UUID, project_id: uuid.UUID | None, limit: int
) -> list[Message]:
    """Последние limit сообщений диалога, старые первыми. Заготовки приветствия пропускаются."""
    rows = db.scalars(
        select(ChatMessage)
        .where(*_conversation_filter(user_id, project_id))
        .order_by(ChatMessage.created_at.desc())
        .limit(limit)
    ).all()
    history: list[Message] = []
    for row in reversed(rows):
        if (row.meta or {}).get("status") == PENDING or not row.content.strip():
            continue
        if row.role == "user":
            history.append(UserMessage(row.content))
        elif row.role == "assistant":
            history.append(AssistantMessage(text=row.content))
    return history


def already_advised(
    db: Session, user_id: uuid.UUID, project_id: uuid.UUID | None, limit: int
) -> list[str]:
    """Советы отчёта, на которые тренер уже ссылался в этом диалоге (по порядку).

    После «Новый диалог» сообщения удаляются — список начинается заново.
    """
    rows = db.scalars(
        select(ChatMessage)
        .where(*_conversation_filter(user_id, project_id), ChatMessage.role == "assistant")
        .order_by(ChatMessage.created_at.desc())
        .limit(limit)
    ).all()
    advised: list[str] = []
    for row in reversed(rows):
        for advice_id in (row.meta or {}).get("advice_ids") or []:
            if isinstance(advice_id, str) and advice_id not in advised:
                advised.append(advice_id)
    return advised


def user_notes(db: Session, user_id: uuid.UUID) -> dict[str, str]:
    rows = db.scalars(select(UserNote).where(UserNote.user_id == user_id)).all()
    return {row.key: clean_text(row.value, 500) for row in rows}


CHANNEL_NOTE_KEYS = frozenset({"niche", "goal", "platform"})
# Последних проверок в контексте общего чата (тема, балл, слабые критерии).
RECENT_PROJECTS = 5


def _system(
    db: Session,
    user: AuthenticatedUser,
    context: ProjectContext,
    deps: CoachDeps,
    locale: Locale = "ru",
) -> str:
    channel = brand_service.brand_context(brand_service.get_brand(db, user.id))
    notes = user_notes(db, user.id)
    if channel:
        # Профиль канала новее ответов онбординга: ниша, цель и платформы — из него.
        notes = {key: value for key, value in notes.items() if key not in CHANNEL_NOTE_KEYS}
    return build_system_prompt(
        project_id=context.project.id if context.project else None,
        project_title=clean_text(context.project.title, 200) if context.project else None,
        notes=notes,
        channel=clean_data(channel, 400) if channel else None,
        recent_projects=(
            clean_data(history_items(db, user.id, RECENT_PROJECTS, deps.now), 300)
            if context.project is None
            else None
        ),
        today=deps.now().date().isoformat(),
        advised=already_advised(
            db,
            user.id,
            context.project.id if context.project else None,
            deps.config.limits.history_messages,
        ),
        project_data=context.data,
        locale=locale,
    )


def prepare_chat(
    db: Session,
    user: AuthenticatedUser,
    deps: CoachDeps,
    request: ChatRequest,
    locale: Locale = "ru",
) -> AnswerSetup:
    """Проверки, резерв запуска в лимите и сообщение пользователя — одна транзакция."""
    context = _project_context(db, user, request.project_id)
    text = clean_text((request.message or "").strip(), deps.config.limits.message_max_chars)
    shown, for_model = text, text
    if request.quick_action is not None:
        shown = coach_texts(locale).quick_titles[request.quick_action] + (
            f"\n{text}" if text else ""
        )
        for_model = QUICK_ACTIONS[request.quick_action] + (f"\n{text}" if text else "")
    if request.advice_id is not None:
        if context.report is None or context.report.report is None:
            raise ServiceError(409, "Отчёта по этому проекту пока нет")
        advice = next(
            (item for item in parse_report(context.report).advice if item.id == request.advice_id),
            None,
        )
        if advice is None:
            raise ServiceError(404, "Совет не найден в отчёте")
        shown = coach_texts(locale).how_to_fix.format(title=advice.title) + (
            f"\n{text}" if text else ""
        )
        for_model = (
            f"Как исправить совет [совет:{advice.id}] «{advice.title}» "
            f"({advice.source}): {advice.text}" + (f"\nМой вопрос: {text}" if text else "")
        )
    history = load_history(db, user.id, request.project_id, deps.config.limits.history_messages)
    run = reserve_run(
        db,
        user,
        plans=deps.plans,
        config=deps.config,
        provider=deps.model.provider,
        model=deps.model.model,
        project_id=request.project_id,
        kind="chat",
        now=deps.now,
    )
    message = ChatMessage(
        user_id=user.id,
        project_id=request.project_id,
        report_id=context.report.id if context.report else None,
        agent_run_id=run.id,
        role="user",
        content=shown,
        meta={
            "kind": "user",
            **({"quick_action": request.quick_action} if request.quick_action else {}),
            **({"advice_id": request.advice_id} if request.advice_id else {}),
        },
        # Реальное время с микросекундами: порядок сообщений в истории однозначен.
        created_at=jobs_service.utc_now(),
    )
    db.add(message)
    db.commit()
    return AnswerSetup(
        run_id=run.id,
        project_id=request.project_id,
        report_id=context.report.id if context.report else None,
        system=_system(db, user, context, deps, locale),
        history=history,
        request_text=for_model,
        user_message_id=message.id,
        refs=context.refs,
        advised=already_advised(
            db, user.id, request.project_id, deps.config.limits.history_messages
        ),
        hook_request=request.quick_action == "rewrite_hook" or is_hook_request(text),
        locale=locale,
        quotable=(*_speech_texts(context), text),
    )


def _greeting_of(db: Session, user_id: uuid.UUID, report_id: uuid.UUID) -> ChatMessage | None:
    rows = db.scalars(
        select(ChatMessage).where(
            ChatMessage.user_id == user_id,
            ChatMessage.report_id == report_id,
            ChatMessage.role == "assistant",
        )
    ).all()
    return next((row for row in rows if (row.meta or {}).get("kind") == GREETING), None)


def greeting_was_written(db: Session, user_id: uuid.UUID, report: Report) -> bool:
    """Приветствие по этому отчёту уже писалось (даже если диалог потом очистили).

    Приветствие не идёт в дневной лимит, поэтому повторно после «Новый диалог» оно не
    пишется: иначе очистка давала бы бесплатные вызовы модели.
    """
    run_id = db.scalar(
        select(AgentRun.id)
        .where(
            AgentRun.user_id == user_id,
            AgentRun.project_id == report_project_id(db, report),
            AgentRun.kind == "greeting",
            AgentRun.status.in_(("completed", "blocked")),
            AgentRun.created_at >= report.created_at,
        )
        .limit(1)
    )
    return run_id is not None


def report_project_id(db: Session, report: Report) -> uuid.UUID | None:
    video = db.get(Video, report.video_id)
    return video.project_id if video is not None else None


def prepare_greeting(
    db: Session,
    user: AuthenticatedUser,
    deps: CoachDeps,
    project_id: uuid.UUID,
    locale: Locale = "ru",
) -> ChatMessage:
    """Первое сообщение с планом — кодом по отчёту, без вызова модели (greeting.py).

    Уже есть — возвращается как есть. Параллельный второй запрос упирается в уникальный
    индекс uq_chat_messages_greeting_report и получает первое сообщение. Запуск в
    agent_runs (модель «code», без токенов, не в лимите) отмечает, что приветствие по
    отчёту было: после «Новый диалог» оно повторно не пишется (решение этапа 6).
    """
    context = _project_context(db, user, project_id)
    if context.report is None or context.report.report is None:
        raise ServiceError(409, "Отчёта по этому проекту пока нет")
    existing = _greeting_of(db, user.id, context.report.id)
    if existing is not None:
        return existing
    if greeting_was_written(db, user.id, context.report):
        raise ServiceError(409, "Первое сообщение по этому отчёту уже было. Задай вопрос тренеру")
    parsed = parse_report(context.report)
    text = greeting_text(parsed, get_scoring_config().advice.max_score, context.refs, locale)
    links = check_links(text, context.refs)
    moment = deps.now()
    run = AgentRun(
        user_id=user.id,
        project_id=project_id,
        provider=deps.model.provider,
        kind="greeting",
        model=CODE_MODEL,
        status="completed",
        counted=False,
        tool_calls=[],
        created_at=moment,
        finished_at=moment,
    )
    db.add(run)
    db.flush()
    message = ChatMessage(
        user_id=user.id,
        project_id=project_id,
        report_id=context.report.id,
        agent_run_id=run.id,
        role="assistant",
        content=links.text,
        meta={
            "kind": GREETING,
            "status": "ready",
            "advice_ids": links.advice_ids,
            "timecodes": links.timecodes,
            "actions": [],
            "source": CODE_MODEL,
        },
        # Реальное время с микросекундами: порядок сообщений в истории однозначен.
        created_at=jobs_service.utc_now(),
    )
    db.add(message)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raced = _greeting_of(db, user.id, context.report.id)
        if raced is None:
            raise
        logger.info("Приветствие уже создано параллельным запросом")
        return raced
    return message


def _message_out(row: ChatMessage) -> ChatMessageOut:
    created = row.created_at
    if created is not None and created.tzinfo is None:
        created = created.replace(tzinfo=dt.UTC)
    return ChatMessageOut.model_validate(
        {
            "id": row.id,
            "role": row.role,
            "content": row.content,
            "meta": row.meta or {},
            "created_at": created,
        }
    )


def conversation(
    db: Session, user: AuthenticatedUser, deps: CoachDeps, project_id: uuid.UUID | None
) -> ConversationOut:
    context = _project_context(db, user, project_id)
    rows = db.scalars(
        select(ChatMessage)
        .where(*_conversation_filter(user.id, project_id))
        .order_by(ChatMessage.created_at.desc())
        .limit(100)
    ).all()
    greeting: GreetingState = "none"
    has_report = context.report is not None and context.report.report is not None
    if has_report and context.report is not None:
        existing = _greeting_of(db, user.id, context.report.id)
        if existing is None:
            greeting = "none" if greeting_was_written(db, user.id, context.report) else "needed"
        else:
            greeting = "pending" if (existing.meta or {}).get("status") == PENDING else "ready"
    usage = coach_usage(db, user, deps.plans, deps.now())
    items = [_message_out(row) for row in reversed(rows) if row.content.strip()]
    _sync_action_statuses(db, user.id, items, deps.now())
    return ConversationOut(
        items=items,
        usage=CoachUsage(
            used=usage.used,
            limit=usage.limit,
            left=usage.left,
            window=usage.window,
            resets_at=usage.resets_at,
            unlimited=usage.unlimited,
            conversation_tokens=conversation_tokens(db, user.id, project_id),
            conversation_limit=deps.config.limits.max_tokens_per_conversation,
        ),
        greeting=greeting,
        has_report=has_report,
    )


def _sync_action_statuses(
    db: Session, user_id: uuid.UUID, items: list[ChatMessageOut], now: dt.datetime
) -> None:
    """Карточки в сообщениях показываются с текущим статусом (подтверждена, просрочена)."""
    from app.db.models import AgentAction

    ids: list[uuid.UUID] = []
    for item in items:
        for card in item.meta.get("actions") or []:
            try:
                ids.append(uuid.UUID(str(card.get("id"))))
            except (ValueError, AttributeError):
                continue
    if not ids:
        return
    actions = {
        row.id: row
        for row in db.scalars(
            select(AgentAction).where(AgentAction.user_id == user_id, AgentAction.id.in_(ids))
        ).all()
    }
    for item in items:
        cards = []
        for card in item.meta.get("actions") or []:
            try:
                row = actions.get(uuid.UUID(str(card.get("id"))))
            except (ValueError, AttributeError):
                row = None
            status = row.status if row is not None else "expired"
            expires = jobs_service._aware(row.expires_at) if row is not None else None
            if status == "pending" and expires is not None and expires <= now:
                status = "expired"
            cards.append({**card, "status": status})
        item.meta = {**item.meta, "actions": cards}


def clear_conversation(db: Session, user: AuthenticatedUser, project_id: uuid.UUID | None) -> None:
    """«Новый диалог»: сообщения удаляются, запуски в agent_runs остаются для учёта расходов."""
    if project_id is not None and projects_service.get_project(db, user.id, project_id) is None:
        raise ServiceError(404, "Проект не найден")
    db.execute(delete(ChatMessage).where(*_conversation_filter(user.id, project_id)))
    db.commit()
