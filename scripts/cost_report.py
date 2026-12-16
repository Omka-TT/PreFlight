"""Расход ИИ по месяцам и тарифам: проверки, сообщения тренера, токены, стоимость.

Запуск из каталога apps/api (venv активирован, база из .env):
    python ../../scripts/cost_report.py              # последние 3 месяца
    python ../../scripts/cost_report.py --months 6

Только чтение (SELECT). Печатаются только агрегаты: без почты, идентификаторов и текстов.

Стоимость пересчитывается из токенов по ценам config/ai.yaml и config/agent.yaml на день
события и по модели, которая ответила, поэтому годится и для старых записей, где
estimated_cost_usd считался по одной цене. Копии отчётов из кеша (model_versions.cache_of)
расходом не считаются. Тариф события — оплаченный период, действовавший в момент события
(самый высокий), иначе free.
"""

import argparse
import datetime as dt
import statistics
import sys
import uuid
from collections import defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "apps" / "api"))

from sqlalchemy import select  # noqa: E402

from app.core.agent_config import load_agent_config  # noqa: E402
from app.core.ai_config import load_ai_config  # noqa: E402
from app.core.plans import PLAN_RANK  # noqa: E402
from app.core.pricing import price_at, token_cost  # noqa: E402
from app.db.models import AccessPeriod, AgentRun, Report  # noqa: E402
from app.db.session import dispose_engines, get_session_factory  # noqa: E402

TITLES = {"free": "Free", "starter": "Creator", "pro": "Pro"}


def _utc(value: dt.datetime) -> dt.datetime:
    return value.replace(tzinfo=dt.UTC) if value.tzinfo is None else value.astimezone(dt.UTC)


class PlanAt:
    """Тариф пользователя в момент события по периодам доступа."""

    def __init__(self, periods: list[AccessPeriod]) -> None:
        self.by_user: dict[uuid.UUID, list[tuple[dt.datetime, dt.datetime, str]]] = defaultdict(
            list
        )
        for p in periods:
            self.by_user[p.user_id].append((_utc(p.starts_at), _utc(p.ends_at), p.plan))

    def __call__(self, user_id: uuid.UUID, moment: dt.datetime) -> str:
        active = [
            plan for start, end, plan in self.by_user.get(user_id, []) if start <= moment < end
        ]
        return max(active, key=lambda plan: PLAN_RANK.get(plan, 0), default="free")


def main() -> int:
    parser = argparse.ArgumentParser(description="Расход ИИ PreFlight по месяцам и тарифам")
    parser.add_argument("--months", type=int, default=3)
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    config_dir = REPO_ROOT / "config"
    ai_prices = load_ai_config(config_dir).cost
    agent_prices = load_agent_config(config_dir).prices
    now = dt.datetime.now(dt.UTC)
    since = (
        now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        - dt.timedelta(days=31 * (args.months - 1))
    ).replace(day=1)

    # (месяц, тариф) -> счётчики; пользователь -> стоимость за месяц.
    rows: dict[tuple[str, str], dict[str, float]] = defaultdict(lambda: defaultdict(float))
    per_user: dict[tuple[str, str, uuid.UUID], float] = defaultdict(float)
    models: dict[tuple[str, str], dict[str, float]] = defaultdict(lambda: defaultdict(float))
    unpriced: set[str] = set()

    factory = get_session_factory("script")
    try:
        with factory() as db:
            plan_at = PlanAt(list(db.scalars(select(AccessPeriod)).all()))
            for report in db.scalars(select(Report).where(Report.created_at >= since)):
                if (report.model_versions or {}).get("cache_of"):
                    continue
                usage = (report.report or {}).get("usage") or {}
                moment = _utc(report.created_at)
                month, plan = f"{moment:%Y-%m}", plan_at(report.user_id, moment)
                model = usage.get("gemini_model")
                tokens_in = int(usage.get("gemini_input_tokens") or 0)
                tokens_out = int(usage.get("gemini_output_tokens") or 0)
                price = price_at(ai_prices.gemini_prices, model, moment)
                provider = usage.get("transcription_provider") or "groq"
                speech = ai_prices.transcription_prices.get(provider)
                audio = float(usage.get("audio_sec") or 0)
                cost = 0.0
                if price is None and (tokens_in or tokens_out):
                    unpriced.add(str(model))
                elif price is not None:
                    cost += token_cost(price, input_tokens=tokens_in, output_tokens=tokens_out)
                if speech is not None and audio > 0:
                    cost += max(audio, speech.min_billed_sec) / 60 * speech.usd_per_minute
                bucket = rows[(month, plan)]
                bucket["checks"] += 1
                bucket["check_usd"] += cost
                per_user[(month, plan, report.user_id)] += cost
                m = models[(month, f"проверка {model}")]
                m["n"] += 1
                m["in"] += tokens_in
                m["out"] += tokens_out
                m["usd"] += cost

            for run in db.scalars(select(AgentRun).where(AgentRun.created_at >= since)):
                moment = _utc(run.created_at)
                month, plan = f"{moment:%Y-%m}", plan_at(run.user_id, moment)
                price = price_at(agent_prices, run.model, moment)
                cost = 0.0
                if price is None and (run.input_tokens or run.output_tokens):
                    unpriced.add(run.model)
                elif price is not None:
                    cost = token_cost(
                        price, input_tokens=run.input_tokens, output_tokens=run.output_tokens
                    )
                bucket = rows[(month, plan)]
                bucket["coach_messages"] += 1 if run.counted else 0
                bucket["coach_runs"] += 1
                bucket["coach_usd"] += cost
                per_user[(month, plan, run.user_id)] += cost
                m = models[(month, f"тренер {run.model}")]
                m["n"] += 1
                m["in"] += run.input_tokens
                m["out"] += run.output_tokens
                m["usd"] += cost
    finally:
        dispose_engines()

    print(f"Расход ИИ с {since:%d.%m.%Y} (цены на день события, USD)\n")
    print(
        f"{'месяц':<9}{'тариф':<9}{'польз.':>7}{'проверок':>9}{'$ проверки':>11}"
        f"{'сообщ.':>8}{'запусков':>9}{'$ тренер':>10}{'$ на польз. сред/медиана/макс':>32}"
    )
    for (month, plan), bucket in sorted(rows.items()):
        users = [v for (mo, pl, _u), v in per_user.items() if mo == month and pl == plan]
        spread = (
            f"{statistics.mean(users):.4f} / {statistics.median(users):.4f} / {max(users):.4f}"
            if users
            else "—"
        )
        print(
            f"{month:<9}{TITLES.get(plan, plan):<9}{len(users):>7}{int(bucket['checks']):>9}"
            f"{bucket['check_usd']:>11.4f}{int(bucket['coach_messages']):>8}"
            f"{int(bucket['coach_runs']):>9}{bucket['coach_usd']:>10.4f}{spread:>32}"
        )
    print(f"\n{'месяц':<9}{'модель':<36}{'вызовов':>8}{'вход сред':>10}{'выход сред':>11}{'$':>10}")
    for (month, name), m in sorted(models.items()):
        n = m["n"] or 1
        print(
            f"{month:<9}{name:<36}{int(m['n']):>8}{m['in'] / n:>10.0f}{m['out'] / n:>11.0f}"
            f"{m['usd']:>10.4f}"
        )
    if unpriced:
        print(f"\nНет цены (расход не посчитан): {', '.join(sorted(unpriced))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
