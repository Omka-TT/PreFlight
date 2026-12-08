"""Разбор вывода ffprobe и ffmpeg на сохранённых образцах (ffmpeg для этих тестов не нужен)."""

from pathlib import Path
from typing import Any

import pytest

from app.core.pipeline_config import load_pipeline_config
from app.services.ffmpeg_tools import (
    PipelineError,
    ProbeParseError,
    aspect_label,
    classify_orientation,
    parse_loudnorm,
    parse_probe,
    parse_silences,
)

REPO_CONFIG_DIR = Path(__file__).resolve().parents[3] / "config"


def _probe_json(**video_overrides: Any) -> dict[str, Any]:
    video: dict[str, Any] = {
        "codec_type": "video",
        "codec_name": "h264",
        "width": 1080,
        "height": 1920,
        "avg_frame_rate": "30000/1001",
        "disposition": {"attached_pic": 0},
    }
    video.update(video_overrides)
    return {
        "streams": [video, {"codec_type": "audio", "codec_name": "aac"}],
        "format": {
            "format_name": "mov,mp4,m4a,3gp,3g2,mj2",
            "duration": "12.500000",
            "bit_rate": "2500000",
        },
    }


def test_parse_probe_reads_vertical_video() -> None:
    probe = parse_probe(_probe_json(), square_tolerance=0.1)

    assert (probe.width, probe.height) == (1080, 1920)
    assert probe.orientation == "vertical"
    assert probe.duration_sec == 12.5
    assert probe.fps == pytest.approx(29.97, abs=0.01)
    assert probe.has_audio is True
    assert probe.audio_codec == "aac"
    assert "mp4" in probe.format_names
    assert probe.bit_rate == 2_500_000


@pytest.mark.parametrize(
    "rotation_fields",
    [
        {"tags": {"rotate": "90"}},
        {"side_data_list": [{"side_data_type": "Display Matrix", "rotation": -90}]},
        {"side_data_list": [{"side_data_type": "Display Matrix", "rotation": 270.0}]},
    ],
)
def test_rotation_swaps_width_and_height(rotation_fields: dict[str, Any]) -> None:
    """Телефон пишет вертикальное видео как 1920x1080 с поворотом на 90 градусов."""
    raw = _probe_json(width=1920, height=1080, **rotation_fields)

    probe = parse_probe(raw, square_tolerance=0.1)

    assert (probe.width, probe.height) == (1080, 1920)
    assert probe.orientation == "vertical"
    assert probe.rotation_deg in {90, 270}


def test_cover_image_is_not_treated_as_video() -> None:
    raw = _probe_json()
    cover = {"codec_type": "video", "width": 600, "height": 600, "disposition": {"attached_pic": 1}}
    raw["streams"].insert(0, cover)

    probe = parse_probe(raw, square_tolerance=0.1)

    assert (probe.width, probe.height) == (1080, 1920)


def test_file_without_video_stream_is_rejected() -> None:
    raw = _probe_json()
    raw["streams"] = [{"codec_type": "audio", "codec_name": "aac"}]

    with pytest.raises(ProbeParseError):
        parse_probe(raw, square_tolerance=0.1)


def test_missing_duration_is_rejected() -> None:
    raw = _probe_json()
    raw["format"].pop("duration")

    with pytest.raises(ProbeParseError):
        parse_probe(raw, square_tolerance=0.1)


@pytest.mark.parametrize(
    ("ratio", "expected"),
    [(0.5625, "vertical"), (1.0, "square"), (1.08, "square"), (1.7778, "horizontal")],
)
def test_classify_orientation(ratio: float, expected: str) -> None:
    assert classify_orientation(ratio, square_tolerance=0.1) == expected


LOUDNORM_STDERR = """
[silencedetect @ 0x55d] silence_start: 3.00002
[silencedetect @ 0x55d] silence_end: 6 | silence_duration: 2.99998
[Parsed_loudnorm_1 @ 0x55e]
{
\t"input_i" : "-21.75",
\t"input_tp" : "-18.06",
\t"input_lra" : "0.40",
\t"input_thresh" : "-31.75",
\t"output_i" : "-24.01",
\t"normalization_type" : "dynamic",
\t"target_offset" : "0.01"
}
"""


def test_parse_loudnorm_reads_measurements() -> None:
    loudness = parse_loudnorm(LOUDNORM_STDERR)

    assert loudness.integrated_lufs == -21.75
    assert loudness.true_peak_dbtp == -18.06
    assert loudness.loudness_range_lu == 0.4


def test_parse_loudnorm_treats_minus_infinity_as_missing() -> None:
    loudness = parse_loudnorm('{ "input_i" : "-inf", "input_tp" : "-inf", "input_lra" : "0.00" }')

    assert loudness.integrated_lufs is None
    assert loudness.true_peak_dbtp is None


def test_parse_loudnorm_fails_loudly_on_unexpected_output() -> None:
    with pytest.raises(PipelineError):
        parse_loudnorm("ffmpeg напечатал что-то совсем другое")


def test_parse_silences_reads_ranges() -> None:
    silences = parse_silences(LOUDNORM_STDERR, duration_sec=6.0)

    assert len(silences) == 1
    assert silences[0].start_sec == pytest.approx(3.0, abs=0.01)
    assert silences[0].end_sec == pytest.approx(6.0, abs=0.01)


def test_silence_until_end_of_file_uses_duration() -> None:
    silences = parse_silences("[silencedetect @ 0x1] silence_start: 4.5\n", duration_sec=10.0)

    assert [(item.start_sec, item.end_sec) for item in silences] == [(4.5, 10.0)]


def test_repo_pipeline_config_is_valid() -> None:
    config = load_pipeline_config(REPO_CONFIG_DIR)

    assert config.validation.review.max_duration_sec == 180
    assert config.metrics.scene_threshold == 22.0
    assert config.metrics.true_peak_limit_dbtp == -1.0
    assert config.extraction.frames_min <= config.extraction.frames_max
    assert config.timeouts.for_duration(10) > config.timeouts.base_sec


@pytest.mark.parametrize(
    ("width", "height", "label"),
    [
        (1080, 1920, "9:16"),
        (536, 954, "9:16"),
        (1920, 1080, "16:9"),
        (1440, 1080, "4:3"),
        (1180, 898, "4:3"),
        (1080, 1080, "1:1"),
        (576, 726, "4:5"),
        (576, 768, "3:4"),
        (862, 576, "3:2"),
        (2560, 1080, "21:9"),
        (1998, 1080, "1.85:1"),
        (500, 1200, "1:2.40"),
        (0, 100, "unknown"),
    ],
)
def test_aspect_label_names_the_frame_format(width: int, height: int, label: str) -> None:
    assert aspect_label(width, height) == label
