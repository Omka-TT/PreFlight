"""Первое сообщение тренера с планом по отчёту — кодом, без вызова модели.

Раньше план писала модель: это тратило суточную квоту (20 запросов у gemini-3.6-flash)
и падало при её исчерпании (24.11.2026: приветствие на 3.6-flash, 0 шагов). План — это
первые три пункта priorities из отчёта, поэтому код пишет его сам и одинаково с ответом
тренера на «что исправить в первую очередь» (главная слабость первой, громкость последней).
"""

from typing import Any

from app.core.locale import Locale
from app.schemas.review import ReviewReport
from app.services.agent.answer_format import polish
from app.services.agent.coach_texts import coach_texts
from app.services.agent.guard import KnownRefs
from app.services.agent.report_facts import strong_criteria
from app.services.agent.tools import report_priorities

PLAN_ITEMS = 3
CODE_MODEL = "code"
GREETING_OFFER = coach_texts("ru").greeting_offer


def greeting_text(
    parsed: ReviewReport, threshold: int, refs: KnownRefs, locale: Locale = "ru"
) -> str:
    t = coach_texts(locale)
    priorities: list[dict[str, Any]] = report_priorities(parsed)[:PLAN_ITEMS]
    weakness = parsed.main_weakness
    if weakness is not None:
        head = t.greeting_weakness.format(criterion=weakness.criterion_title.lower())
    elif priorities:
        head = t.greeting_minor
    else:
        strong = ", ".join(c.title.lower() for c in strong_criteria(parsed, threshold))
        tail = t.strong_tail.format(strong=strong) if strong else ""
        return t.greeting_clear.format(strong=tail)
    lines = [head]
    for number, item in enumerate(priorities, start=1):
        lines.append(f"{number}) {item['text']} [совет:{item['advice_id']}]")
    # Как в ответах модели (промпт v10): последней строкой — предложение следующего шага.
    lines.append(t.greeting_offer)
    return polish("\n".join(lines), refs, locale=locale).text
