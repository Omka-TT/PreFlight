"""Сравнение двух версий ролика по отчётам: баллы с порогом шума и советы по постоянным id.

Разница меньше порога шума (config/scoring.yaml, раздел compare) — «без изменений».
Если отчёты получены разными моделями Gemini, рубриками или формулами, сравнение
приблизительное: порог умножается на different_model_factor (решение владельца
23.11.2026). Подсказка «оценка выросла» (этап 11) записывается только для точного
сравнения и только при росте итога больше порога.
"""

import datetime as dt
import uuid

from sqlalchemy.orm import Session

from app.core.errors import ServiceError
from app.core.scoring_config import ScoringConfig
from app.core.security import AuthenticatedUser
from app.db.models import Report, Video
from app.schemas.review import AdviceItem, ReviewReport
from app.schemas.versions import AdviceMove, Change, CompareOut, ScoreDelta
from app.services import entitlements
from app.services import jobs as jobs_service
from app.services import usage as usage_service
from app.services.reports import parse_report
from app.services.versions import own_review_project, own_video

NOISE_NOTE = (
    "Разница меньше {threshold} баллов показана как «без изменений»: столько оценка может "
    "меняться между проверками одного и того же ролика."
)
DISCLAIMER = "Диагностика на основе анализа видео. Не гарантирует результат"


def _report(db: Session, user_id: uuid.UUID, video: Video) -> Report:
    report = jobs_service.latest_report(db, user_id, video.id)
    if report is None or report.report is None:
        raise ServiceError(409, f"Версия {video.version_number} ещё не проверена")
    return report


def _change(delta: int, threshold: float) -> Change:
    if abs(delta) <= threshold:
        return "same"
    return "up" if delta > 0 else "down"


def _delta(key: str, title: str, before: int, after: int, threshold: float) -> ScoreDelta:
    delta = after - before
    return ScoreDelta(
        key=key,
        title=title,
        before=before,
        after=after,
        delta=delta,
        change=_change(delta, threshold),
        threshold=threshold,
    )


def _move(item: AdviceItem, before: AdviceItem | None, after: AdviceItem | None) -> AdviceMove:
    return AdviceMove(
        id=item.id,
        title=item.title,
        text=item.text,
        before_sec=before.evidence_sec if before else None,
        after_sec=after.evidence_sec if after else None,
        source=item.source,
    )


def approximate_reasons(before: Report, after: Report) -> list[str]:
    reasons: list[str] = []
    model_a = (before.model_versions or {}).get("gemini_model")
    model_b = (after.model_versions or {}).get("gemini_model")
    if model_a != model_b:
        reasons.append(
            f"Приблизительное сравнение: версии проверяли разные модели ({model_a or '—'} и "
            f"{model_b or '—'})"
        )
    if before.rubric_version != after.rubric_version:
        reasons.append("Приблизительное сравнение: версии проверены разными рубриками")
    if before.scoring_version != after.scoring_version:
        reasons.append("Приблизительное сравнение: баллы посчитаны разными формулами")
    return reasons


def compare_reports(
    before: ReviewReport,
    after: ReviewReport,
    config: ScoringConfig,
    *,
    approximate: bool,
) -> tuple[ScoreDelta, list[ScoreDelta], list[ScoreDelta], dict[str, list[AdviceMove]]]:
    factor = config.compare.different_model_factor if approximate else 1.0
    total = _delta("total", "Итог", before.score, after.score, config.compare.noise_total * factor)
    after_subscores = {item.key: item for item in after.subscores}
    subscores = [
        _delta(
            item.key,
            item.title,
            item.score,
            after_subscores[item.key].score,
            config.compare.noise_subscore * factor,
        )
        for item in before.subscores
        if item.key in after_subscores
    ]
    after_criteria = {item.key: item for item in after.criteria}
    criteria = [
        _delta(
            item.key,
            item.title,
            item.score,
            after_criteria[item.key].score,
            config.compare.noise_criterion * factor,
        )
        for item in before.criteria
        if item.key in after_criteria
    ]
    before_advice = {item.id: item for item in before.advice}
    after_advice = {item.id: item for item in after.advice}
    advice = {
        "gone": [
            _move(item, item, None)
            for key, item in before_advice.items()
            if key not in after_advice
        ],
        "remaining": [
            _move(after_advice[key], item, after_advice[key])
            for key, item in before_advice.items()
            if key in after_advice
        ],
        "new": [
            _move(item, None, item)
            for key, item in after_advice.items()
            if key not in before_advice
        ],
    }
    return total, subscores, criteria, advice


def compare_versions(
    db: Session,
    user: AuthenticatedUser,
    config: ScoringConfig,
    project_id: uuid.UUID,
    before_video_id: uuid.UUID | None = None,
    after_video_id: uuid.UUID | None = None,
) -> CompareOut:
    """По умолчанию — предпоследняя и последняя проверенные версии."""
    project = own_review_project(db, user.id, project_id)
    if before_video_id is None or after_video_id is None:
        before_video, after_video = _last_two_checked(db, user.id, project.id)
    else:
        before_video = own_video(db, user.id, project, before_video_id)
        after_video = own_video(db, user.id, project, after_video_id)
    if before_video.id == after_video.id:
        raise ServiceError(422, "Выбери две разные версии")
    if before_video.version_number > after_video.version_number:
        before_video, after_video = after_video, before_video
    before_report = _report(db, user.id, before_video)
    after_report = _report(db, user.id, after_video)
    reasons = approximate_reasons(before_report, after_report)
    total, subscores, criteria, advice = compare_reports(
        parse_report(before_report), parse_report(after_report), config, approximate=bool(reasons)
    )

    pair = f"{before_report.id}:{after_report.id}"
    # Первое сравнение бесплатно (и повторный просмотр той же пары), дальше — Pro.
    compared = usage_service.subject_keys(db, user.id, "compare_versions")
    billed = bool(compared)
    if compared and pair not in compared:
        entitlements.require_pro(db, user.id, "compare", dt.datetime.now(dt.UTC))
    usage_service.record_usage(
        db, user.id, "compare_versions", billed=billed, project_id=project.id, subject_key=pair
    )
    if not reasons and total.change == "up":
        usage_service.record_upsell(
            db, user.id, "score_improved", dedupe_key=pair, context={"delta": total.delta}
        )
    db.commit()

    threshold = config.compare.noise_total * (
        config.compare.different_model_factor if reasons else 1.0
    )
    return CompareOut(
        project_id=project.id,
        before_video_id=before_video.id,
        after_video_id=after_video.id,
        before_version=before_video.version_number,
        after_version=after_video.version_number,
        total=total,
        subscores=subscores,
        criteria=criteria,
        advice_gone=advice["gone"],
        advice_remaining=advice["remaining"],
        advice_new=advice["new"],
        approximate=bool(reasons),
        approximate_reasons=reasons,
        models=(
            (before_report.model_versions or {}).get("gemini_model"),
            (after_report.model_versions or {}).get("gemini_model"),
        ),
        noise_note=NOISE_NOTE.format(threshold=f"{threshold:g}"),
        disclaimer=DISCLAIMER,
    )


def _last_two_checked(
    db: Session, user_id: uuid.UUID, project_id: uuid.UUID
) -> tuple[Video, Video]:
    from sqlalchemy import select

    videos = db.scalars(
        select(Video)
        .where(Video.project_id == project_id, Video.user_id == user_id, Video.deleted_at.is_(None))
        .order_by(Video.version_number.desc())
    ).all()
    checked = [video for video in videos if jobs_service.latest_report(db, user_id, video.id)]
    if len(checked) < 2:
        raise ServiceError(409, "Для сравнения нужны две проверенные версии")
    return checked[1], checked[0]
