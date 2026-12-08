"""Видео-пайплайн на сгенерированных роликах с известными свойствами. Нужен ffmpeg в PATH."""

import math
import wave
from pathlib import Path

import pytest

from app.core.pipeline_config import PipelineConfig, load_pipeline_config
from app.services.ffmpeg_tools import PipelineError
from app.services.video_pipeline import (
    VideoValidationError,
    analyze_video,
    extract_hook_clip,
    frame_timestamps,
    measure_audio,
    measure_motion,
    probe_video,
    validate_probe,
)
from tests.video_factory import make_video

REPO_CONFIG_DIR = Path(__file__).resolve().parents[3] / "config"


@pytest.fixture(scope="session")
def config() -> PipelineConfig:
    return load_pipeline_config(REPO_CONFIG_DIR)


@pytest.fixture(scope="session")
def videos_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("videos")


@pytest.fixture(scope="session")
def vertical_video(videos_dir: Path) -> Path:
    """6 секунд, 270x480: три цветных плана по 2 с (склейки на 2 и 4 с), тон 3 с и тишина 3 с."""
    return make_video(videos_dir / "vertical.mp4")


@pytest.fixture(scope="session")
def static_video(videos_dir: Path) -> Path:
    return make_video(videos_dir / "static.mp4", segments=[("gray", 4.0)], tone_sec=4.0)


@pytest.fixture(scope="session")
def moving_video(videos_dir: Path) -> Path:
    return make_video(videos_dir / "moving.mp4", segments=[("gray", 4.0)], moving=True)


@pytest.fixture(scope="session")
def landscape_video(videos_dir: Path) -> Path:
    return make_video(videos_dir / "landscape.mp4", size="480x270", segments=[("red", 3.0)])


@pytest.fixture(scope="session")
def silent_video(videos_dir: Path) -> Path:
    return make_video(videos_dir / "no_audio.mp4", segments=[("red", 4.0)], tone_sec=None)


@pytest.fixture(scope="session")
def loud_video(videos_dir: Path) -> Path:
    """Тон усилен до перегруза: истинный пик выше −1 dBTP."""
    return make_video(
        videos_dir / "loud.mp4", segments=[("red", 4.0)], tone_sec=4.0, tone_gain_db=20.0
    )


@pytest.fixture(scope="session")
def long_video(videos_dir: Path) -> Path:
    """Чуть длиннее лимита режима проверки (3 минуты) и длиннее минимума нарезки."""
    return make_video(
        videos_dir / "long.mp4", size="90x160", segments=[("blue", 181.0)], tone_sec=5.0, fps=2
    )


# ---------- сведения о файле и валидация ----------


def test_probe_reads_generated_video(vertical_video: Path, config: PipelineConfig) -> None:
    probe = probe_video(vertical_video, config)

    assert (probe.width, probe.height) == (270, 480)
    assert probe.orientation == "vertical"
    assert probe.duration_sec == pytest.approx(6.0, abs=0.2)
    assert probe.fps == pytest.approx(30, abs=0.1)
    assert probe.video_codec == "h264"
    assert probe.has_audio is True
    validate_probe(probe, "review", config)


def test_landscape_video_is_accepted_in_review_mode(
    landscape_video: Path, config: PipelineConfig, tmp_path: Path
) -> None:
    """С 05.12.2026 проверка принимает любой формат кадра: 16:9, 4:3, 1:1, 9:16."""
    probe = probe_video(landscape_video, config)

    assert probe.orientation == "horizontal"
    assert (probe.width, probe.height) == (480, 270)
    validate_probe(probe, "review", config)
    assert set(config.validation.review.allowed_orientations) == {
        "vertical",
        "square",
        "horizontal",
    }


def test_orientation_rule_still_rejects_when_configured(
    landscape_video: Path, config: PipelineConfig
) -> None:
    """Правило ориентации осталось в коде: режим с ограничением в конфиге отклоняет ролик."""
    review = config.validation.review.model_copy(
        update={"allowed_orientations": ("vertical", "square")}
    )
    strict = config.model_copy(
        update={"validation": config.validation.model_copy(update={"review": review})}
    )
    probe = probe_video(landscape_video, strict)

    with pytest.raises(VideoValidationError) as error:
        validate_probe(probe, "review", strict)

    assert error.value.code == "wrong_orientation"
    assert "480×270" in error.value.message


def test_too_long_video_is_rejected_in_review_mode(
    long_video: Path, config: PipelineConfig, tmp_path: Path
) -> None:
    with pytest.raises(VideoValidationError) as error:
        analyze_video(long_video, "review", tmp_path, config)

    assert error.value.code == "too_long"
    assert "3 мин" in error.value.message


def test_too_short_video_is_rejected_in_clipping_mode(
    vertical_video: Path, config: PipelineConfig, tmp_path: Path
) -> None:
    with pytest.raises(VideoValidationError) as error:
        analyze_video(vertical_video, "clipping", tmp_path, config)

    assert error.value.code == "too_short"


def test_corrupt_file_is_a_validation_error(config: PipelineConfig, tmp_path: Path) -> None:
    broken = tmp_path / "broken.mp4"
    broken.write_bytes(b"this is not a video" * 100)

    with pytest.raises(VideoValidationError) as error:
        probe_video(broken, config)

    assert error.value.code == "unreadable"


def test_missing_file_is_a_pipeline_error(config: PipelineConfig, tmp_path: Path) -> None:
    with pytest.raises(PipelineError):
        probe_video(tmp_path / "missing.mp4", config)


@pytest.mark.parametrize(("duration", "expected_count"), [(6.0, 8), (50.0, 10), (180.0, 12)])
def test_frame_timestamps_are_spread_inside_video(
    config: PipelineConfig, duration: float, expected_count: int
) -> None:
    timestamps = frame_timestamps(duration, config)

    assert len(timestamps) == expected_count
    assert timestamps == sorted(timestamps)
    assert all(0 < time < duration for time in timestamps)


# ---------- режим нарезки: только аудио ----------


def test_clipping_mode_extracts_audio_and_silence_only(
    long_video: Path, config: PipelineConfig, tmp_path: Path
) -> None:
    result = analyze_video(long_video, "clipping", tmp_path, config)

    assert result.artifacts.frames == []
    assert result.artifacts.hook_clip_path is None
    assert result.metrics.cuts is None
    assert result.metrics.hook is None
    assert result.metrics.audio is not None
    # Тон звучит первые 5 секунд из 181: почти весь ролик — тишина.
    assert result.metrics.audio.silence_ratio > 0.9
    assert result.artifacts.audio_path is not None
    with wave.open(str(result.artifacts.audio_path), "rb") as audio:
        assert audio.getframerate() == config.extraction.audio_sample_rate
        assert audio.getnchannels() == 1
    assert result.tool_versions["ffmpeg"]


# ---------- громкость, пик, перегруз ----------


def test_overloaded_audio_is_flagged(
    loud_video: Path, vertical_video: Path, config: PipelineConfig
) -> None:
    loud = measure_audio(loud_video, probe_video(loud_video, config), config)
    normal = measure_audio(vertical_video, probe_video(vertical_video, config), config)

    assert loud.true_peak_dbtp is not None
    assert loud.true_peak_dbtp > config.metrics.true_peak_limit_dbtp
    assert loud.true_peak_over_limit is True
    assert normal.true_peak_over_limit is False
    assert normal.integrated_lufs is not None
    assert loud.integrated_lufs is not None
    assert loud.integrated_lufs > normal.integrated_lufs


# ---------- движение в хуке (OpenCV) ----------


def test_motion_is_higher_for_moving_picture(
    static_video: Path, moving_video: Path, config: PipelineConfig, tmp_path: Path
) -> None:
    pytest.importorskip("cv2")
    scores: dict[str, float | None] = {}
    for name, source in (("static", static_video), ("moving", moving_video)):
        hook = tmp_path / f"{name}_hook.mp4"
        extract_hook_clip(source, hook, probe_video(source, config), config)
        scores[name] = measure_motion(hook, config)

    static, moving = scores["static"], scores["moving"]
    assert static is not None
    assert moving is not None
    assert static < 0.005
    assert moving > static
    assert 0 <= moving <= 1


# ---------- полный проход режима проверки (PySceneDetect) ----------


def test_review_analysis_produces_artifacts_and_metrics(
    vertical_video: Path, config: PipelineConfig, tmp_path: Path
) -> None:
    pytest.importorskip("scenedetect")

    result = analyze_video(vertical_video, "review", tmp_path, config)

    # Материалы
    assert result.artifacts.hook_clip_path is not None
    hook_probe = probe_video(result.artifacts.hook_clip_path, config)
    assert hook_probe.duration_sec == pytest.approx(3.0, abs=0.3)
    assert len(result.artifacts.frames) == config.extraction.frames_min
    assert all(frame.path.stat().st_size > 0 for frame in result.artifacts.frames)
    assert result.artifacts.audio_path is not None
    assert result.artifacts.audio_path.stat().st_size > 0

    # Склейки: на 2-й и 4-й секундах
    cuts = result.metrics.cuts
    assert cuts is not None
    assert cuts.cut_count == 2
    assert cuts.cut_times_sec == pytest.approx([2.0, 4.0], abs=0.2)
    assert cuts.avg_shot_length_sec == pytest.approx(2.0, abs=0.1)
    assert cuts.cuts_per_second == pytest.approx(2 / 6, abs=0.02)

    # Звук: тон 3 секунды, затем тишина
    audio = result.metrics.audio
    assert audio is not None
    assert audio.integrated_lufs is not None
    assert math.isfinite(audio.integrated_lufs)
    assert audio.silence_ratio == pytest.approx(0.5, abs=0.1)
    assert audio.silences[0].start_sec == pytest.approx(3.0, abs=0.3)

    # Хук: первые 3 секунды, одна склейка, звук есть
    hook = result.metrics.hook
    assert hook is not None
    assert hook.cut_count == 1
    assert hook.loudness_lufs is not None
    assert hook.motion_score is not None
    assert 0 <= hook.motion_score <= 1
    assert set(result.tool_versions) == {"ffmpeg", "scenedetect", "opencv"}


def test_review_analysis_of_video_without_audio(
    silent_video: Path, config: PipelineConfig, tmp_path: Path
) -> None:
    pytest.importorskip("scenedetect")

    result = analyze_video(silent_video, "review", tmp_path, config)

    assert result.probe.has_audio is False
    assert result.metrics.audio is None
    assert result.artifacts.audio_path is None
    assert result.metrics.hook is not None
    assert result.metrics.hook.loudness_lufs is None
    assert result.metrics.hook.loudness_delta_lu is None
    assert result.metrics.cuts is not None
    assert result.metrics.cuts.cut_count == 0


# ---------- параллельный проход и уменьшенная копия для склеек ----------


def test_parallel_analysis_matches_sequential(
    vertical_video: Path, config: PipelineConfig, tmp_path: Path
) -> None:
    pytest.importorskip("scenedetect")
    ready: list[Path] = []

    sequential = analyze_video(vertical_video, "review", tmp_path / "seq", config)
    parallel = analyze_video(
        vertical_video,
        "review",
        tmp_path / "par",
        config,
        parallel=True,
        on_audio_ready=ready.append,
    )

    assert parallel.metrics == sequential.metrics
    assert len(parallel.artifacts.frames) == len(sequential.artifacts.frames)
    assert parallel.artifacts.audio_path is not None
    # Распознавание речи может стартовать сразу после извлечения аудио.
    assert ready == [parallel.artifacts.audio_path]


def test_step_error_in_parallel_analysis_is_raised(
    vertical_video: Path, config: PipelineConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import video_pipeline

    def broken(*_args: object, **_kwargs: object) -> None:
        raise PipelineError("сбой кадров")

    monkeypatch.setattr(video_pipeline, "extract_frames", broken)
    with pytest.raises(PipelineError, match="сбой кадров"):
        analyze_video(vertical_video, "review", tmp_path, config, parallel=True)


def test_cuts_are_found_on_downscaled_copy(
    vertical_video: Path, config: PipelineConfig, tmp_path: Path
) -> None:
    pytest.importorskip("scenedetect")
    small = config.model_copy(
        update={"metrics": config.metrics.model_copy(update={"cuts_proxy_width": 160})}
    )

    result = analyze_video(vertical_video, "review", tmp_path, small)

    assert (tmp_path / "cuts_proxy.mp4").is_file()
    assert result.metrics.cuts is not None
    assert result.metrics.cuts.cut_times_sec == pytest.approx([2.0, 4.0], abs=0.2)
