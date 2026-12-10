"""Полный путь проверки ролика с подменными Groq и Gemini. Нужен ffmpeg в PATH."""

from pathlib import Path

import pytest

from app.core.ai_config import AiConfig, load_ai_config
from app.core.pipeline_config import PipelineConfig, load_pipeline_config
from app.core.scoring_config import ScoringConfig, load_scoring_config
from app.schemas.review import CostEstimate
from app.services.ffmpeg_tools import FFMPEG, run_tool
from app.services.review import ReviewCancelled, ReviewDeps, estimate_cost, run_review
from app.services.video_pipeline import VideoValidationError, probe_video
from tests.review_fakes import FakeTranscriber, FakeVideoModel, ai_payload, replies
from tests.video_factory import make_video

REPO_CONFIG_DIR = Path(__file__).resolve().parents[3] / "config"


@pytest.fixture(scope="module")
def configs() -> tuple[PipelineConfig, AiConfig, ScoringConfig]:
    return (
        load_pipeline_config(REPO_CONFIG_DIR),
        load_ai_config(REPO_CONFIG_DIR),
        load_scoring_config(REPO_CONFIG_DIR),
    )


@pytest.fixture(scope="module")
def clip(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return make_video(tmp_path_factory.mktemp("review") / "clip.mp4")


def _deps(model: FakeVideoModel, transcriber: FakeTranscriber) -> ReviewDeps:
    return ReviewDeps(transcriber=transcriber, whisper_model="whisper-test", video_model=model)


def test_cost_estimate_grows_with_duration(
    configs: tuple[PipelineConfig, AiConfig, ScoringConfig],
) -> None:
    _pipeline, ai, _scoring = configs
    short = estimate_cost(5.0, ai)
    long = estimate_cost(180.0, ai)

    assert short.whisper_billed_sec == ai.cost.whisper_min_billed_sec
    assert long.gemini_input_tokens > short.gemini_input_tokens
    assert long.total_usd == pytest.approx(long.whisper_usd + long.gemini_usd, abs=1e-4)
    assert 0 < long.total_usd < 1

    with_images = estimate_cost(60.0, ai, image_count=12)
    without_images = estimate_cost(60.0, ai)
    assert (
        with_images.gemini_input_tokens - without_images.gemini_input_tokens
        == 12 * ai.cost.gemini_tokens_per_image_low
    )


def test_cancel_stops_before_any_paid_call(
    configs: tuple[PipelineConfig, AiConfig, ScoringConfig], clip: Path, tmp_path: Path
) -> None:
    pipeline, ai, scoring = configs
    model = FakeVideoModel(replies(ai_payload()))
    transcriber = FakeTranscriber([("привет", 0.2, 0.6)])
    seen: list[CostEstimate] = []

    def decline(estimate: CostEstimate) -> bool:
        seen.append(estimate)
        return False

    with pytest.raises(ReviewCancelled):
        run_review(
            clip,
            tmp_path,
            deps=_deps(model, transcriber),
            pipeline_config=pipeline,
            ai_config=ai,
            scoring_config=scoring,
            confirm=decline,
        )

    assert len(seen) == 1
    assert transcriber.calls == 0
    assert model.opened == []
    assert list(tmp_path.iterdir()) == []


def test_too_long_video_is_refused_before_paid_calls(
    configs: tuple[PipelineConfig, AiConfig, ScoringConfig], tmp_path: Path
) -> None:
    pipeline, ai, scoring = configs
    long_video = make_video(
        tmp_path / "long.mp4", size="90x160", segments=[("blue", 181.0)], tone_sec=1.0, fps=2
    )
    model = FakeVideoModel(replies(ai_payload()))
    transcriber = FakeTranscriber([])

    with pytest.raises(VideoValidationError) as error:
        run_review(
            long_video,
            tmp_path / "work",
            deps=_deps(model, transcriber),
            pipeline_config=pipeline,
            ai_config=ai,
            scoring_config=scoring,
            confirm=lambda _estimate: True,
        )

    assert "3 мин" in error.value.message
    assert transcriber.calls == 0
    assert model.opened == []


def test_full_review_with_fakes(
    configs: tuple[PipelineConfig, AiConfig, ScoringConfig], clip: Path, tmp_path: Path
) -> None:
    pytest.importorskip("scenedetect")
    pipeline, ai, scoring = configs
    model = FakeVideoModel(replies(ai_payload(65)))
    transcriber = FakeTranscriber([("Привет", 0.3, 0.7), ("друзья", 0.8, 1.2)])

    report = run_review(
        clip,
        tmp_path,
        deps=_deps(model, transcriber),
        pipeline_config=pipeline,
        ai_config=ai,
        scoring_config=scoring,
        language="ru",
        confirm=lambda _estimate: True,
    )

    assert transcriber.calls == 1
    assert model.opened == [clip]
    assert model.closed == 1
    assert 0 <= report.score <= 100
    assert report.calibrated is False
    assert report.model_versions["whisper_model"] == "whisper-test"
    assert report.model_versions["gemini_model"] == "fake-1"
    assert report.model_versions["rubric"].startswith("rubric-")
    assert report.usage is not None
    assert report.usage.gemini_calls == 1
    assert any(item.key == "wpm" for item in report.measured)
    assert len(model.frames) == pipeline.extraction.frames_min


def test_uploaded_video_is_deleted_when_analysis_fails(
    configs: tuple[PipelineConfig, AiConfig, ScoringConfig],
    clip: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ролик грузится в Gemini параллельно с анализом; сбой анализа не оставляет файл."""
    from app.services import review as review_module
    from app.services.ffmpeg_tools import PipelineError

    def broken(*_args: object, **_kwargs: object) -> None:
        raise PipelineError("сбой ffmpeg")

    monkeypatch.setattr(review_module, "analyze_video", broken)
    pipeline, ai, scoring = configs
    model = FakeVideoModel(replies(ai_payload()))

    with pytest.raises(PipelineError):
        run_review(
            clip,
            tmp_path,
            deps=_deps(model, FakeTranscriber([("привет", 0.1, 0.4)])),
            pipeline_config=pipeline,
            ai_config=ai,
            scoring_config=scoring,
        )

    assert model.opened == [clip]
    assert model.closed == 1
    assert model.session is not None and model.session.prompts == []


def test_landscape_video_is_reviewed_with_its_aspect_ratio(
    configs: tuple[PipelineConfig, AiConfig, ScoringConfig], tmp_path: Path
) -> None:
    """Горизонтальный ролик проверяется; Gemini получает формат кадра 16:9 (правило 13)."""
    landscape = make_video(tmp_path / "wide.mp4", size="480x270", segments=[("red", 3.0)])
    pipeline, ai, scoring = configs
    model = FakeVideoModel(replies(ai_payload()))

    report = run_review(
        landscape,
        tmp_path / "work",
        deps=_deps(model, FakeTranscriber([])),
        pipeline_config=pipeline,
        ai_config=ai,
        scoring_config=scoring,
    )

    assert model.opened == [landscape]
    assert model.session is not None
    assert '"aspect_ratio": "16:9"' in model.session.prompts[0]
    assert '"orientation": "horizontal"' in model.session.prompts[0]
    assert report.score >= 0


@pytest.mark.parametrize("codec", ["hevc", "h264"])
@pytest.mark.parametrize("suffix", [".mov", ".mp4"])
def test_model_always_gets_h264_mp4(
    codec: str,
    suffix: str,
    configs: tuple[PipelineConfig, AiConfig, ScoringConfig],
    clip: Path,
    tmp_path: Path,
) -> None:
    """iPhone снимает в MOV (HEVC, 10 бит, кадр повёрнут меткой): Gemini отвечал на него 400."""
    pytest.importorskip("scenedetect")
    pipeline, ai, scoring = configs
    flat = tmp_path / f"flat{suffix}"
    encoder = (
        [
            "-c:v",
            "libx265",
            "-x265-params",
            "log-level=error",
            "-tag:v",
            "hvc1",
            "-pix_fmt",
            "yuv420p10le",
        ]
        if codec == "hevc"
        else ["-c:v", "libx264", "-pix_fmt", "yuv420p"]
    )
    base = [FFMPEG, "-nostdin", "-y", "-loglevel", "error"]
    size = ["-vf", "scale=1920:1080,setsar=1", "-preset", "ultrafast"]
    run_tool([*base, "-i", str(clip), *size, *encoder, str(flat)], timeout_sec=120)
    source = tmp_path / f"IMG_0890{suffix}"
    run_tool(
        [*base, "-display_rotation", "-90", "-i", str(flat), "-c", "copy", str(source)],
        timeout_sec=60,
    )
    model = FakeVideoModel(replies(ai_payload(65)))

    report = run_review(
        source,
        tmp_path / "work",
        deps=_deps(model, FakeTranscriber([("Привет", 0.3, 0.7)])),
        pipeline_config=pipeline,
        ai_config=ai,
        scoring_config=scoring,
    )

    (sent,) = model.opened
    assert model.mime_types == ["video/mp4"]
    assert sent.suffix == ".mp4"
    assert (sent == source) == (codec == "h264" and suffix == ".mp4")
    original, copy = probe_video(source, pipeline), probe_video(sent, pipeline)
    assert copy.video_codec == "h264"
    assert copy.has_audio
    assert copy.orientation == original.orientation == "vertical"
    assert copy.duration_sec == pytest.approx(original.duration_sec, abs=0.15)
    if codec == "hevc":
        assert (copy.width, copy.height) == (720, 1280)
    # Измерения в отчёте — по исходнику, а не по уменьшенной копии.
    assert any("1080" in item.value for item in report.measured)
