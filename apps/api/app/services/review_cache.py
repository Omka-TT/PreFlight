"""Кеш отчётов: тот же файл у того же пользователя с той же рубрикой, формулой и языком."""

import uuid

from sqlalchemy import ColumnElement, select
from sqlalchemy.orm import Session

from app.db.models import Report


def _cached_filters(
    user_id: uuid.UUID, sha: str, language: str | None, scoring_version: str, rubric: str
) -> tuple[ColumnElement[bool], ...]:
    return (
        Report.user_id == user_id,
        Report.content_sha256 == sha,
        Report.rubric_version == rubric,
        Report.scoring_version == scoring_version,
        Report.language.is_(None) if language is None else Report.language == language,
        Report.report.is_not(None),
    )


def find_cached_report(
    db: Session,
    user_id: uuid.UUID,
    sha: str,
    language: str | None,
    scoring_version: str,
    rubric: str,
) -> Report | None:
    return db.scalar(
        select(Report)
        .where(*_cached_filters(user_id, sha, language, scoring_version, rubric))
        .order_by(Report.created_at.desc())
        .limit(1)
    )


def has_cached_report(
    db: Session,
    user_id: uuid.UUID,
    sha: str,
    language: str | None,
    scoring_version: str,
    rubric: str,
) -> bool:
    """Есть ли отчёт для этого файла — без загрузки самого отчёта (для статуса)."""
    statement = (
        select(Report.id)
        .where(*_cached_filters(user_id, sha, language, scoring_version, rubric))
        .limit(1)
    )
    return db.scalar(statement) is not None


def project_language(options: dict[str, object] | None) -> str | None:
    language = (options or {}).get("language")
    return None if language in (None, "auto") else str(language)
