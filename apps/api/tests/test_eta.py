"""Оценка оставшегося времени проверки: модель, поправка по замерам, отсчёт по ходу задачи."""

import datetime as dt
import statistics
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.core.processing_config import EtaConfig, load_processing_config
from app.services.eta import estimate_total_sec, remaining_sec

REPO_CONFIG_DIR = Path(__file__).resolve().parents[3] / "config"
START = dt.datetime(2026, 11, 24, 10, 0, tzinfo=dt.UTC)


@pytest.fixture(scope="module")
def config() -> EtaConfig:
    return load_processing_config(REPO_CONFIG_DIR).eta


def _job(status: str) -> Any:
    return SimpleNamespace(status=status)


def test_without_samples_uses_configured_model(config: EtaConfig) -> None:
    total = estimate_total_sec(15.0, [], config)

    assert total == pytest.approx(config.base_sec + config.per_video_sec * 15.0)


def test_longer_video_takes_longer(config: EtaConfig) -> None:
    assert estimate_total_sec(54.0, [], config) > estimate_total_sec(15.0, [], config)


def test_enough_timings_give_their_median(config: EtaConfig) -> None:
    samples = [(15.0, 107.0), (54.0, 99.0), (30.0, 120.0)][: max(config.min_samples, 3)]

    assert estimate_total_sec(15.0, samples, config) == pytest.approx(107.0)


def test_too_few_samples_do_not_change_the_model(config: EtaConfig) -> None:
    model = config.base_sec + config.per_video_sec * 30.0
    few = [(30.0, 300.0)] * (config.min_samples - 1)

    assert estimate_total_sec(30.0, few, config) == pytest.approx(model)


def test_unknown_length_uses_typical_length(config: EtaConfig) -> None:
    samples = [(20.0, 60.0), (40.0, 80.0)][: config.min_samples - 1]

    assert estimate_total_sec(None, samples, config) == estimate_total_sec(
        statistics.median(video for video, _total in samples), samples, config
    )


def test_remaining_counts_down_and_stops_at_zero() -> None:
    running = _job("running")

    assert remaining_sec(_job("queued"), 70.0, START, None) == 70
    assert remaining_sec(running, 70.0, START + dt.timedelta(seconds=30), START) == 40
    assert remaining_sec(running, 70.0, START + dt.timedelta(seconds=95), START) == 0
    assert remaining_sec(_job("succeeded"), 70.0, START, START) is None
