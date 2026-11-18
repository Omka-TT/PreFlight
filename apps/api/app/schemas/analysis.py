"""Результат видео-пайплайна: сведения о файле, извлечённые материалы, метрики."""

from pathlib import Path

from pydantic import BaseModel, Field

from app.core.pipeline_config import Orientation, PipelineMode


class VideoProbe(BaseModel):
    """Сведения о файле. Ширина и высота указаны с учётом поворота (как видит зритель)."""

    duration_sec: float
    width: int
    height: int
    rotation_deg: int
    aspect_ratio: float
    orientation: Orientation
    fps: float | None
    video_codec: str
    audio_codec: str | None
    has_audio: bool
    format_names: list[str]
    bit_rate: int | None


class TimeRange(BaseModel):
    start_sec: float
    end_sec: float


class FrameArtifact(BaseModel):
    time_sec: float
    path: Path


class AnalysisArtifacts(BaseModel):
    """Файлы во временном каталоге. Живут, пока вызывающий код не удалит каталог."""

    hook_clip_path: Path | None = None
    frames: list[FrameArtifact] = Field(default_factory=list)
    audio_path: Path | None = None


class CutMetrics(BaseModel):
    """Склейки по детектору PySceneDetect. Это оценка, а не точное число.

    Детектор пропускает склейки между похожими планами и может срабатывать на вспышках
    и быстром движении (см. CLAUDE.md), поэтому темп в отчёте показывается как оценка.
    """

    cut_count: int
    cut_times_sec: list[float]
    cuts_per_second: float
    avg_shot_length_sec: float


class AudioMetrics(BaseModel):
    """Объективные метрики звука: громкость, пик, перегруз и паузы.

    Качество звука на слух (глухо, шумно, пережато) здесь не оценивается: это делает
    Gemini на этапе 4, а в отчёте такая оценка подписывается «по оценке ИИ».
    """

    # None, если громкость измерить нельзя (например, дорожка целиком из тишины).
    integrated_lufs: float | None
    loudness_range_lu: float | None
    true_peak_dbtp: float | None
    # Перегруз: истинный пик выше порога из config/pipeline.yaml. None, если пик не измерен.
    true_peak_over_limit: bool | None
    silence_ratio: float
    silences: list[TimeRange]


class HookMetrics(BaseModel):
    duration_sec: float
    # Средняя разница соседних кадров, 0 (статичная картинка) .. 1.
    motion_score: float | None
    loudness_lufs: float | None
    # Насколько начало громче (плюс) или тише (минус) всего ролика.
    loudness_delta_lu: float | None
    cut_count: int | None


class VideoMetrics(BaseModel):
    cuts: CutMetrics | None = None
    audio: AudioMetrics | None = None
    hook: HookMetrics | None = None


class VideoAnalysis(BaseModel):
    mode: PipelineMode
    probe: VideoProbe
    artifacts: AnalysisArtifacts
    metrics: VideoMetrics
    # Версии инструментов: нужны, чтобы результаты были воспроизводимы.
    tool_versions: dict[str, str]
