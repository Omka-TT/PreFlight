"""Последние ответы тренера: статус, ошибка, токены, шаги — чтобы понять причину обрывов.

Запуск из каталога apps/api (venv активирован, база из .env):
    python ../../scripts/coach_runs.py             # 30 последних запусков
    python ../../scripts/coach_runs.py --last 100

Только чтение. Текст сообщений не печатается (кроме слов не из словаря, найденных
проверкой wordcheck): по ответу видно лишь, есть ли в нём пометка
«Ответ прервался», заканчивается ли он знаком конца фразы и его длина в символах.

stop_reason в agent_runs не хранится. До этой ветки он нигде не записывался; теперь цикл
тренера пишет его в лог API на каждом шаге («Шаг тренера», поле stop_reason). Косвенный
признак упора в потолок: выходных токенов на шаг около limits.max_output_tokens
(у Gemini в них входят и рассуждения).
"""

import argparse
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "apps" / "api"))

from sqlalchemy import select  # noqa: E402

from app.core.agent_config import load_agent_config  # noqa: E402
from app.db.models import AgentRun, ChatMessage  # noqa: E402
from app.db.session import dispose_engines, get_session_factory  # noqa: E402
from app.services.agent.loop import INTERRUPTED_NOTE  # noqa: E402

SENTENCE_END = tuple('.!?…»)"')
ADVICE_TAIL = re.compile(r"(?:\s*\[совет:[^\]]+\])+$")


def main() -> int:
    parser = argparse.ArgumentParser(description="Последние ответы тренера PreFlight")
    parser.add_argument("--last", type=int, default=30)
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    ceiling = load_agent_config(REPO_ROOT / "config").limits.max_output_tokens
    print(f"Потолок ответа за один вызов (agent.yaml): {ceiling} токенов\n")
    header = (
        f"{'время':<12}{'вид':<9}{'статус':<10}{'ошибка':<14}{'модель':<24}"
        f"{'шагов':>6}{'вход':>8}{'выход':>7}{'вых/шаг':>8}  ответ"
    )
    print(header)
    factory = get_session_factory("script")
    stats = {
        "runs": 0,
        "near_ceiling": 0,
        "interrupted": 0,
        "no_end": 0,
        "failed": 0,
        "unknown": 0,
    }
    with factory() as db:
        runs = db.scalars(
            select(AgentRun).order_by(AgentRun.created_at.desc()).limit(args.last)
        ).all()
        for run in runs:
            stats["runs"] += 1
            message = db.scalars(
                select(ChatMessage).where(
                    ChatMessage.agent_run_id == run.id, ChatMessage.role == "assistant"
                )
            ).first()
            per_step = run.output_tokens / run.steps if run.steps else 0
            near = run.steps > 0 and per_step >= ceiling * 0.9
            stats["near_ceiling"] += 1 if near else 0
            stats["failed"] += 1 if run.status == "failed" else 0
            answer = "нет сообщения"
            if message is not None:
                text = message.content.rstrip()
                interrupted = text.endswith(INTERRUPTED_NOTE.strip())
                # Ссылки [совет:id] в конце ответа — после точки (с v8), это не обрыв.
                clean_end = ADVICE_TAIL.sub("", text).endswith(SENTENCE_END)
                stats["interrupted"] += 1 if interrupted else 0
                stats["no_end"] += 0 if clean_end or interrupted else 1
                flags = []
                if interrupted:
                    flags.append("ПРЕРВАН")
                elif not clean_end:
                    flags.append("без конца фразы")
                strange = (message.meta or {}).get("unknown_words") or []
                if strange:
                    stats["unknown"] += 1
                    flags.append(f"не из словаря: {', '.join(map(str, strange))}")
                meta = message.meta or {}
                # v8: что нашли проверки и что исправил код (слова и числа — в meta сообщения).
                if meta.get("problems"):
                    found = ", ".join(f"{k} {v}" for k, v in meta["problems"].items())
                    flags.append(f"переписан: {found}" if meta.get("rewritten") else found)
                if meta.get("problems_left"):
                    flags.append(f"осталось: {meta['problems_left']}")
                if meta.get("removed_numbers"):
                    flags.append(f"убраны числа: {', '.join(meta['removed_numbers'])}")
                if meta.get("fixes"):
                    flags.append(
                        "правки: " + ", ".join(f"{k} {v}" for k, v in meta["fixes"].items())
                    )
                if meta.get("step_rewrite"):
                    flags.append("шаги переписаны")
                if meta.get("step_violations"):
                    flags.append(f"шаг без действия: {', '.join(meta['step_violations'])}")
                if meta.get("label_fixes"):
                    flags.append(f"меток исправлено: {meta['label_fixes']}")
                # Версия промпта пишется с 24.11.2026 (v7); у старых ответов её нет.
                prompt = str(
                    meta.get("prompt", "кодом" if meta.get("source") == "code" else "до v7")
                )
                answer = f"{prompt}, {len(text)} симв." + (
                    f" ({', '.join(flags)})" if flags else ""
                )
            print(
                f"{run.created_at:%d.%m %H:%M} {run.kind:<9}{run.status:<10}"
                f"{(run.error or '-')[:13]:<14}{run.model[:23]:<24}{run.steps:>6}"
                f"{run.input_tokens:>8}{run.output_tokens:>7}{per_step:>8.0f}"
                f"{' !' if near else '  '}{answer}"
            )
    print(
        f"\nЗапусков: {stats['runs']}, со сбоем: {stats['failed']}, с пометкой «прервался»: "
        f"{stats['interrupted']}, без конца фразы: {stats['no_end']}, "
        f"выход на шаг ≥90% потолка: {stats['near_ceiling']}, "
        f"со словами не из словаря: {stats['unknown']}"
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    finally:
        dispose_engines()
