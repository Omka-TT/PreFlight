"""Кеш отчётов: тот же файл у того же пользователя с той же рубрикой, формулой и языком."""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Report
from app.services.ai_prompts import RUBRIC_VERSION


def find_cached_report(
    db: Session, user_id: uuid.UUID, sha: str, language: str | None, scoring_version: str
) -> Report | None:
    language_filter = Report.language.is_(None) if language is None else Report.language == language
    return db.scalar(
        select(Report)
        .where(
            Report.user_id == user_id,
            Report.content_sha256 == sha,
            Report.rubric_version == RUBRIC_VERSION,
            Report.scoring_version == scoring_version,
            language_filter,
            Report.report.is_not(None),
        )
        .order_by(Report.created_at.desc())
        .limit(1)
    )


def project_language(options: dict[str, object] | None) -> str | None:
    language = (options or {}).get("language")
    return None if language in (None, "auto") else str(language)
