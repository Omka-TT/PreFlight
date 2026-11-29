"""Первое сообщение тренера с планом по отчёту — кодом, без вызова модели.

Раньше план писала модель: это тратило суточную квоту (20 запросов у gemini-3.6-flash)
и падало при её исчерпании (24.11.2026: приветствие на 3.6-flash, 0 шагов). План — это
первые три пункта priorities из отчёта, поэтому код пишет его сам и одинаково с ответом
тренера на «что исправить в первую очередь» (главная слабость первой, громкость последней).
"""

from typing import Any

from app.schemas.review import ReviewReport
from app.services.agent.answer_format import polish
from app.services.agent.guard import KnownRefs
from app.services.agent.report_facts import strong_criteria
from app.services.agent.tools import report_priorities

PLAN_ITEMS = 3
CODE_MODEL = "code"
GREETING_OFFER = (
    "С чего начнём: перепишу первую фразу — дам 3 варианта — или разберём первый пункт подробно?"
)


def greeting_text(parsed: ReviewReport, threshold: int, refs: KnownRefs) -> str:
    priorities: list[dict[str, Any]] = report_priorities(parsed)[:PLAN_ITEMS]
    weakness = parsed.main_weakness
    if weakness is not None:
        head = f"Главная слабость — {weakness.criterion_title.lower()}. Что исправить по порядку:"
    elif priorities:
        head = "Критичных проблем нет. Что можно доработать по порядку:"
    else:
        strong = ", ".join(c.title.lower() for c in strong_criteria(parsed, threshold))
        tail = f" Сильные стороны: {strong}." if strong else ""
        return (
            f"Критичных проблем нет: замечаний в отчёте не осталось.{tail} Можно переписать "
            "хук или описание — нажми кнопку ниже."
        )
    lines = [head]
    for number, item in enumerate(priorities, start=1):
        lines.append(f"{number}) {item['text']} [совет:{item['advice_id']}]")
    # Как в ответах модели (промпт v10): последней строкой — предложение следующего шага.
    lines.append(GREETING_OFFER)
    return polish("\n".join(lines), refs).text
