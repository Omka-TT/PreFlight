"""Замер времени шагов: запись, вложенные шаги, без замера — без эффекта, попытки Gemini."""

import contextvars
import threading
from dataclasses import dataclass

import pytest

from app.services.timings import (
    Timings,
    current,
    format_timings,
    measuring,
    record_gemini_attempt,
    step,
)


@dataclass
class FakeClock:
    now: float = 0.0

    def __call__(self) -> float:
        return self.now


def test_steps_are_recorded_with_start_and_duration() -> None:
    clock = FakeClock()
    timings = Timings(clock=clock)
    with measuring(timings):
        clock.now = 1.0
        with step("analyze"):
            clock.now = 1.5
            with step("analyze.frames"):
                clock.now = 4.0
            clock.now = 6.0
        record_gemini_attempt(model="m", attempt=1, sec=2.0, result="503", google_status="X")
    clock.now = 7.0
    data = timings.as_dict()

    assert data["total_sec"] == 7.0
    assert [(s["name"], s["start_sec"], s["sec"]) for s in data["steps"]] == [
        ("analyze.frames", 1.5, 2.5),
        ("analyze", 1.0, 5.0),
    ]
    assert data["gemini_attempts"] == [
        {"model": "m", "attempt": 1, "sec": 2.0, "result": "503", "google_status": "X"}
    ]


def test_failed_step_is_marked_and_error_propagates() -> None:
    timings = Timings(clock=FakeClock())
    with measuring(timings), pytest.raises(ValueError), step("transcribe"):
        raise ValueError("сбой")
    assert timings.as_dict()["steps"][0]["failed"] is True


def test_without_measuring_steps_do_nothing() -> None:
    assert current() is None
    with step("analyze"):
        pass
    record_gemini_attempt(model="m", attempt=1, sec=1.0, result="ok")
    assert current() is None


def test_measuring_is_restored_after_exit() -> None:
    with measuring(Timings()):
        assert current() is not None
    assert current() is None


def test_other_thread_records_only_with_copied_context() -> None:
    timings = Timings()
    with measuring(timings):
        context = contextvars.copy_context()

        def work() -> None:
            with step("in_thread"):
                pass

        plain = threading.Thread(target=work)
        plain.start()
        plain.join()
        copied = threading.Thread(target=lambda: context.run(work))
        copied.start()
        copied.join()
    assert [item["name"] for item in timings.as_dict()["steps"]] == ["in_thread"]


def test_format_groups_repeated_steps_and_indents_nested() -> None:
    data = {
        "total_sec": 10.0,
        "steps": [
            {"name": "gemini", "start_sec": 2.0, "sec": 8.0},
            {"name": "gemini.retry_sleep", "start_sec": 3.0, "sec": 2.0},
            {"name": "gemini.retry_sleep", "start_sec": 6.0, "sec": 2.0},
            {"name": "download", "start_sec": 0.0, "sec": 2.0},
        ],
        "gemini_attempts": [{"model": "m", "attempt": 1, "sec": 1.0, "result": "503"}],
    }
    text = format_timings(data, video_sec=15.0)

    lines = text.splitlines()
    assert lines[0] == "Всего: 10.0 с на ролик 15.0 с"
    assert lines[2].startswith("download")
    assert lines[3].startswith("gemini")
    assert lines[4].startswith("  retry_sleep ×2")
    assert "4.0" in lines[4]
    assert "m #1: 503, 1.0 с" in text
