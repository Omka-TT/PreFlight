"""Лимиты бесплатного уровня по моделям: минута в памяти, сутки в файле до сброса по LA."""

import datetime as dt
import json
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from app.core.ai_config import ModelLimit, QuotaConfig
from app.services.model_quota import ModelQuota

LA = ZoneInfo("America/Los_Angeles")
# 24.11.2026 10:00 по Лос-Анджелесу (18:00 UTC).
START = dt.datetime(2026, 11, 24, 10, 0, tzinfo=LA).timestamp()


@dataclass
class Clock:
    now: float = START
    sleeps: list[float] = field(default_factory=list)

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def _config(rpm: int = 2, rpd: int = 3) -> QuotaConfig:
    return QuotaConfig(
        reset_timezone="America/Los_Angeles",
        state_file="tmp/model_quota.json",
        rpm_max_wait_sec=15,
        models={"m": ModelLimit(rpm=rpm, rpd=rpd)},
    )


def _quota(path: Path | None, clock: Clock, **limits: int) -> ModelQuota:
    return ModelQuota(_config(**limits), path, clock=clock.time, sleep=clock.sleep)


def test_requests_per_minute_wait_for_free_slot_or_give_up(tmp_path: Path) -> None:
    clock = Clock()
    quota = _quota(tmp_path / "q.json", clock, rpm=2)

    assert quota.acquire("m", max_wait=0)
    clock.now += 10
    assert quota.acquire("m", max_wait=0)
    assert quota.minute_count("m") == 2
    # Третий запрос в ту же минуту: ждать 50 с дольше допустимого — к следующей модели.
    assert quota.acquire("m", max_wait=15) is False
    assert clock.sleeps == []
    # С ожиданием в пределах окна — ждём, пока место освободится.
    clock.now += 45
    assert quota.acquire("m", max_wait=15)
    assert 0 < clock.sleeps[0] <= 15
    # Модели без лимитов в конфиге не ограничиваются.
    assert all(quota.acquire("other", max_wait=0) for _ in range(10))


def test_daily_quota_blocks_model_until_midnight_in_los_angeles(tmp_path: Path) -> None:
    clock = Clock()
    quota = _quota(tmp_path / "q.json", clock)

    until = quota.mark_daily_exhausted("m")

    assert until == dt.datetime(2026, 11, 25, 0, 0, tzinfo=LA).timestamp()
    assert quota.is_exhausted("m")
    clock.now = until - 1
    assert quota.is_exhausted("m")
    clock.now = until + 1
    assert not quota.is_exhausted("m")


def test_exhausted_model_stays_blocked_after_restart(tmp_path: Path) -> None:
    path = tmp_path / "q.json"
    clock = Clock()
    _quota(path, clock).mark_daily_exhausted("m")

    # Новый процесс (перезапуск воркера или API) читает то же состояние из файла.
    restarted = _quota(path, clock)

    assert restarted.is_exhausted("m")
    assert json.loads(path.read_text(encoding="utf-8"))["day"] == "2026-11-24"


def test_local_counter_marks_model_at_daily_limit_and_survives_restart(tmp_path: Path) -> None:
    path = tmp_path / "q.json"
    clock = Clock()
    quota = _quota(path, clock, rpd=3)

    assert [quota.record_success("m") for _ in range(2)] == [1, 2]
    assert not quota.is_exhausted("m")
    assert _quota(path, clock, rpd=3).record_success("m") == 3

    assert quota.is_exhausted("m")
    assert quota.state("m").requests_today == 3


def test_new_day_resets_counters(tmp_path: Path) -> None:
    path = tmp_path / "q.json"
    clock = Clock()
    quota = _quota(path, clock, rpd=3)
    for _ in range(3):
        quota.record_success("m")

    clock.now = dt.datetime(2026, 11, 25, 0, 1, tzinfo=LA).timestamp()

    assert not quota.is_exhausted("m")
    assert quota.state("m").requests_today == 0


def test_broken_state_file_does_not_stop_work(tmp_path: Path) -> None:
    path = tmp_path / "q.json"
    path.write_text("не json", encoding="utf-8")
    quota = _quota(path, Clock())

    assert not quota.is_exhausted("m")
    quota.mark_daily_exhausted("m")
    assert quota.is_exhausted("m")


def test_unknown_timezone_is_rejected() -> None:
    with pytest.raises(ValueError):
        QuotaConfig(
            reset_timezone="Mars/Olympus",
            state_file="tmp/q.json",
            rpm_max_wait_sec=1,
            models={},
        )
