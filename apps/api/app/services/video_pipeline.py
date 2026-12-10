"""Видео-пайплайн: проверка файла, извлечение материалов, детерминированные метрики.

Работает с локальным файлом и не знает про БД, хранилище и очередь: их подключит этап 5.
Метрики, которым нужен ИИ (субтитры и лица в кадре), считает этап 4 и подписывает
«по оценке ИИ».
"""

import contextvars
import importlib
import logging
import math
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path
from types import ModuleType

from app.core.pipeline_config import PipelineConfig, PipelineMode, get_pipeline_config
from app.schemas.analysis import (
    AnalysisArtifacts,
    AudioMetrics,
    CutMetrics,
    FrameArtifact,
    HookMetrics,
    VideoAnalysis,
    VideoMetrics,
    VideoProbe,
)
from app.services.ffmpeg_tools import (
    FFMPEG,
    Loudness,
    PipelineError,
    ProbeParseError,
    ToolFailedError,
    parse_loudnorm,
    parse_probe,
    parse_silences,
    probe_raw,
    run_tool,
    tool_version,
)
from app.services.timings import step as timed

logger = logging.getLogger(__name__)

ORIENTATION_NAMES = {
    "vertical": "вертикальное",
    "square": "квадратное",
    "horizontal": "горизонтальное",
}


class VideoValidationError(Exception):
    """Файл не подходит для обработки. Текст показывается пользователю."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _format_duration(seconds: float) -> str:
    total = round(seconds)
    minutes, rest = divmod(total, 60)
    if minutes == 0:
        return f"{rest} с"
    return f"{minutes} мин {rest} с" if rest else f"{minutes} мин"


def probe_video(path: Path, config: PipelineConfig) -> VideoProbe:
    """Читает сведения о файле. Нечитаемый файл — ошибка валидации, а не сбой сервиса."""
    if not path.is_file():
        raise PipelineError(f"Файл не найден: {path}")
    try:
        raw = probe_raw(path, timeout_sec=config.timeouts.probe_sec)
        return parse_probe(raw, square_tolerance=config.validation.square_tolerance)
    except (ToolFailedError, ProbeParseError) as exc:
        logger.info("Файл не прочитан", extra={"reason": str(exc)[:300]})
        raise VideoValidationError(
            "unreadable",
            "Не удалось прочитать видео. Возможно, файл повреждён или это не видео",
        ) from exc


def validate_probe(probe: VideoProbe, mode: PipelineMode, config: PipelineConfig) -> None:
    """Проверяет формат, длительность и ориентацию по правилам режима."""
    rules = config.validation.for_mode(mode)

    if not set(probe.format_names) & set(config.validation.allowed_formats):
        raise VideoValidationError(
            "unsupported_format", "Поддерживаются только видео в форматах MP4 и MOV"
        )
    if probe.duration_sec < rules.min_duration_sec:
        raise VideoValidationError(
            "too_short",
            f"Видео слишком короткое: {_format_duration(probe.duration_sec)}. "
            f"Минимальная длительность — {_format_duration(rules.min_duration_sec)}",
        )
    if probe.duration_sec > rules.max_duration_sec:
        raise VideoValidationError(
            "too_long",
            f"Видео слишком длинное: {_format_duration(probe.duration_sec)}. "
            f"Максимальная длительность — {_format_duration(rules.max_duration_sec)}",
        )
    if probe.orientation not in rules.allowed_orientations:
        allowed = " или ".join(ORIENTATION_NAMES[item] for item in rules.allowed_orientations)
        raise VideoValidationError(
            "wrong_orientation",
            f"Видео {ORIENTATION_NAMES[probe.orientation]} ({probe.width}×{probe.height}). "
            f"Для этого режима нужно {allowed} видео",
        )


def frame_timestamps(duration_sec: float, config: PipelineConfig) -> list[float]:
    """Моменты для кадров: равномерно по ролику, не на самых границах."""
    extraction = config.extraction
    wanted = math.ceil(duration_sec / extraction.seconds_per_frame)
    count = min(max(wanted, extraction.frames_min), extraction.frames_max)
    return [round(duration_sec * (index + 0.5) / count, 3) for index in range(count)]


def _base_args() -> list[str]:
    return [FFMPEG, "-nostdin", "-hide_banner", "-nostats", "-y"]


def extract_hook_clip(
    source: Path, target: Path, probe: VideoProbe, config: PipelineConfig
) -> None:
    hook_seconds = min(config.extraction.hook_seconds, probe.duration_sec)
    run_tool(
        [
            *_base_args(),
            "-loglevel",
            "error",
            "-t",
            f"{hook_seconds:.3f}",
            "-i",
            str(source),
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-movflags",
            "+faststart",
            str(target),
        ],
        timeout_sec=config.timeouts.for_duration(hook_seconds),
    )


def extract_frames(
    source: Path, target_dir: Path, probe: VideoProbe, config: PipelineConfig
) -> list[FrameArtifact]:
    side = config.extraction.frame_max_side_px
    # Длинная сторона не больше side, пропорции сохраняются, размеры чётные.
    scale = f"scale=w='if(gt(iw,ih),min({side},iw),-2)':h='if(gt(iw,ih),-2,min({side},ih))'"
    frames: list[FrameArtifact] = []
    for index, time_sec in enumerate(frame_timestamps(probe.duration_sec, config), start=1):
        path = target_dir / f"frame_{index:02d}.jpg"
        run_tool(
            [
                *_base_args(),
                "-loglevel",
                "error",
                "-ss",
                f"{time_sec:.3f}",
                "-i",
                str(source),
                "-frames:v",
                "1",
                "-vf",
                scale,
                "-q:v",
                "3",
                str(path),
            ],
            timeout_sec=config.timeouts.base_sec,
        )
        if not path.is_file():
            raise PipelineError(f"ffmpeg не создал кадр для момента {time_sec} с")
        frames.append(FrameArtifact(time_sec=time_sec, path=path))
    return frames


def extract_audio(source: Path, target: Path, probe: VideoProbe, config: PipelineConfig) -> None:
    run_tool(
        [
            *_base_args(),
            "-loglevel",
            "error",
            "-i",
            str(source),
            "-map",
            "0:a:0",
            "-vn",
            "-ac",
            "1",
            "-ar",
            str(config.extraction.audio_sample_rate),
            "-c:a",
            "pcm_s16le",
            str(target),
        ],
        timeout_sec=config.timeouts.for_duration(probe.duration_sec),
    )


def measure_audio(source: Path, probe: VideoProbe, config: PipelineConfig) -> AudioMetrics:
    """Громкость и тишина за один проход по звуковой дорожке."""
    metrics = config.metrics
    filters = (
        f"silencedetect=noise={metrics.silence_noise_db}dB:d={metrics.silence_min_duration_sec},"
        "loudnorm=print_format=json"
    )
    # Уровень info нужен: оба фильтра печатают результаты в лог.
    output = run_tool(
        [
            *_base_args(),
            "-loglevel",
            "info",
            "-i",
            str(source),
            "-map",
            "0:a:0",
            "-vn",
            "-af",
            filters,
            "-f",
            "null",
            "-",
        ],
        timeout_sec=config.timeouts.for_duration(probe.duration_sec),
    )
    loudness = parse_loudnorm(output.stderr)
    silences = parse_silences(output.stderr, duration_sec=probe.duration_sec)
    silent_seconds = sum(item.end_sec - item.start_sec for item in silences)
    true_peak = loudness.true_peak_dbtp
    return AudioMetrics(
        integrated_lufs=loudness.integrated_lufs,
        loudness_range_lu=loudness.loudness_range_lu,
        true_peak_dbtp=true_peak,
        true_peak_over_limit=(
            true_peak > metrics.true_peak_limit_dbtp if true_peak is not None else None
        ),
        silence_ratio=round(min(silent_seconds / probe.duration_sec, 1.0), 4),
        silences=silences,
    )


def measure_hook_loudness(source: Path, hook_seconds: float, config: PipelineConfig) -> Loudness:
    output = run_tool(
        [
            *_base_args(),
            "-loglevel",
            "info",
            "-t",
            f"{hook_seconds:.3f}",
            "-i",
            str(source),
            "-map",
            "0:a:0",
            "-vn",
            "-af",
            "loudnorm=print_format=json",
            "-f",
            "null",
            "-",
        ],
        timeout_sec=config.timeouts.for_duration(hook_seconds),
    )
    return parse_loudnorm(output.stderr)


def detect_cuts(
    source: Path, probe: VideoProbe, config: PipelineConfig, *, workdir: Path | None = None
) -> CutMetrics:
    """Склейки по PySceneDetect. Склейка — начало каждого плана, кроме первого.

    Если задан metrics.cuts_proxy_width и есть workdir, детектор читает уменьшенную копию
    той же частоты кадров (ffmpeg декодирует исходник в несколько потоков быстрее, чем
    OpenCV в одном). Порог тот же; сверка с полным размером — в CLAUDE.md.
    """
    scenedetect = _optional_module("scenedetect")
    target = source
    width = config.metrics.cuts_proxy_width
    if width and workdir is not None and probe.width > width:
        target = workdir / "cuts_proxy.mp4"
        with timed("analyze.cuts_proxy"):
            make_cuts_proxy(source, target, width, probe, config)
    try:
        detector = scenedetect.ContentDetector(threshold=config.metrics.scene_threshold)
        with timed("analyze.cuts_detect"):
            scenes = scenedetect.detect(str(target), detector)
    except Exception as exc:  # библиотека бросает разные исключения в зависимости от бэкенда
        raise PipelineError(f"Не удалось определить склейки: {exc}") from exc

    cut_times = sorted(
        round(seconds, 3)
        for seconds in (_timecode_seconds(start) for start, _end in scenes[1:])
        if 0 < seconds < probe.duration_sec
    )
    shot_count = len(cut_times) + 1
    return CutMetrics(
        cut_count=len(cut_times),
        cut_times_sec=cut_times,
        cuts_per_second=round(len(cut_times) / probe.duration_sec, 4),
        avg_shot_length_sec=round(probe.duration_sec / shot_count, 3),
    )


def make_cuts_proxy(
    source: Path, target: Path, width: int, probe: VideoProbe, config: PipelineConfig
) -> None:
    """Копия без звука шириной width, все кадры исходника, почти без потерь (crf 18)."""
    run_tool(
        [
            *_base_args(),
            "-loglevel",
            "error",
            "-i",
            str(source),
            "-an",
            "-vf",
            f"scale={width}:-2",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-crf",
            "18",
            str(target),
        ],
        timeout_sec=config.timeouts.for_duration(probe.duration_sec),
    )


def needs_model_copy(source: Path, probe: VideoProbe) -> bool:
    """Нужна ли ИИ копия ролика: без неё уходит только MP4 с H.264."""
    return source.suffix.lower() != ".mp4" or probe.video_codec != "h264"


def make_model_copy(source: Path, target: Path, probe: VideoProbe, config: PipelineConfig) -> None:
    """Копия ролика для ИИ: MP4, H.264, первая звуковая дорожка в AAC.

    MOV с iPhone (обычно HEVC, 10 бит, служебные дорожки) Gemini принимал в Files API, но
    отклонял запрос оценки с кодом 400 (10.12.2026, 3 из 3). H.264 переносится без
    перекодирования. Остальное кодируется с короткой стороной не больше model_copy_side_px:
    ИИ смотрит видео в низком разрешении, а измерения идут по исходнику.
    """
    if probe.video_codec == "h264":
        video_args = ["-c:v", "copy"]
    else:
        side = config.extraction.model_copy_side_px
        # Поворот ffmpeg применяет до фильтра: iw и ih — размеры кадра, как его видит зритель.
        scale = (
            f"scale=w='if(gt(iw,ih),-2,trunc(min({side},iw)/2)*2)'"
            f":h='if(gt(iw,ih),trunc(min({side},ih)/2)*2,-2)'"
        )
        video_args = ["-vf", scale, "-c:v", "libx264", "-preset", "veryfast"]
        video_args += ["-crf", "23", "-pix_fmt", "yuv420p"]
    run_tool(
        [
            *_base_args(),
            "-loglevel",
            "error",
            "-i",
            str(source),
            # V — видео без обложек; служебные дорожки (данные камеры) не берутся.
            "-map",
            "0:V:0",
            "-map",
            "0:a:0?",
            *video_args,
            "-c:a",
            "aac",
            "-movflags",
            "+faststart",
            str(target),
        ],
        timeout_sec=config.timeouts.for_duration(probe.duration_sec),
    )


def _optional_module(name: str) -> ModuleType:
    """Импортирует тяжёлую библиотеку в момент использования.

    Через importlib, а не обычным import: заглушки типов numpy (их тянут cv2 и scenedetect)
    используют синтаксис Python 3.12 и ломают проверку mypy для целевой версии 3.11.
    """
    try:
        return importlib.import_module(name)
    except ImportError as exc:
        raise PipelineError(f"Не установлен пакет {name}") from exc


def _timecode_seconds(timecode: object) -> float:
    """Секунды из FrameTimecode: свойство seconds (0.7+) или метод get_seconds() (0.6)."""
    seconds = getattr(timecode, "seconds", None)
    if isinstance(seconds, int | float):
        return float(seconds)
    getter = getattr(timecode, "get_seconds", None)
    if callable(getter):
        return float(getter())
    raise PipelineError("Неизвестный формат тайм-кода PySceneDetect")


def measure_motion(hook_clip: Path, config: PipelineConfig) -> float | None:
    """Движение в кадре: средняя разница соседних уменьшенных кадров, 0..1."""
    cv2 = _optional_module("cv2")
    capture = cv2.VideoCapture(str(hook_clip))
    try:
        if not capture.isOpened():
            raise PipelineError("OpenCV не смог открыть фрагмент хука")
        fps = capture.get(cv2.CAP_PROP_FPS) or 0.0
        step = max(round(fps / config.metrics.motion_sample_fps), 1) if fps > 0 else 1
        width = config.metrics.motion_frame_width_px

        differences: list[float] = []
        previous = None
        index = 0
        while True:
            ok, frame = capture.read()
            if not ok:
                break
            if index % step == 0:
                height = max(round(frame.shape[0] * width / frame.shape[1]), 1)
                small = cv2.cvtColor(cv2.resize(frame, (width, height)), cv2.COLOR_BGR2GRAY)
                if previous is not None:
                    differences.append(float(cv2.absdiff(small, previous).mean()) / 255.0)
                previous = small
            index += 1
    finally:
        capture.release()

    if not differences:
        return None
    return round(sum(differences) / len(differences), 4)


AudioReady = Callable[[Path], None]


def analyze_video(
    source: Path,
    mode: PipelineMode,
    workdir: Path,
    config: PipelineConfig | None = None,
    *,
    probe: VideoProbe | None = None,
    parallel: bool = False,
    on_audio_ready: AudioReady | None = None,
) -> VideoAnalysis:
    """Полный проход по файлу.

    Материалы (фрагмент хука, кадры, аудио) складываются в workdir; каталог создаёт
    и удаляет вызывающий код. Для режима нарезки считаются только сведения о файле,
    аудио и тишина: кадры, хук и склейки нужны каждому клипу отдельно (этап 8).

    Шаги независимы друг от друга (каждый читает исходник сам), поэтому при parallel=True
    они идут в отдельных потоках: ffmpeg и OpenCV работают вне GIL. Результат тот же, что
    и при последовательном проходе. on_audio_ready вызывается сразу после извлечения
    аудио (из потока шага), чтобы распознавание речи началось, не дожидаясь остального.
    probe — уже прочитанные сведения о файле, чтобы не запускать ffprobe ещё раз.
    """
    config = config or get_pipeline_config()
    if probe is None:
        with timed("analyze.probe"):
            probe = probe_video(source, config)
    validate_probe(probe, mode, config)
    workdir.mkdir(parents=True, exist_ok=True)
    known = probe

    artifacts = AnalysisArtifacts()
    metrics = VideoMetrics()
    versions = {"ffmpeg": tool_version()}
    hook_seconds = min(config.extraction.hook_seconds, known.duration_sec)
    audio_path = workdir / "audio.wav"
    hook_path = workdir / "hook.mp4"
    frames_dir = workdir / "frames"

    def audio() -> None:
        with timed("analyze.audio_extract"):
            extract_audio(source, audio_path, known, config)
        artifacts.audio_path = audio_path
        if on_audio_ready is not None:
            on_audio_ready(audio_path)

    def loudness() -> None:
        with timed("analyze.loudness"):
            metrics.audio = measure_audio(source, known, config)

    def hook() -> float | None:
        with timed("analyze.hook_clip"):
            extract_hook_clip(source, hook_path, known, config)
        artifacts.hook_clip_path = hook_path
        with timed("analyze.motion"):
            return measure_motion(hook_path, config)

    def frames() -> None:
        frames_dir.mkdir(exist_ok=True)
        with timed("analyze.frames"):
            artifacts.frames = extract_frames(source, frames_dir, known, config)

    def cuts() -> None:
        with timed("analyze.cuts"):
            metrics.cuts = detect_cuts(source, known, config, workdir=workdir)

    def hook_loudness() -> float | None:
        with timed("analyze.hook_loudness"):
            return measure_hook_loudness(source, hook_seconds, config).integrated_lufs

    tasks: dict[str, Callable[[], object]] = {}
    if known.has_audio:
        tasks["audio"] = audio
        tasks["loudness"] = loudness
    if mode == "review":
        # Самые долгие шаги первыми: в последовательном режиме порядок не важен.
        tasks["cuts"] = cuts
        tasks["hook"] = hook
        tasks["frames"] = frames
        if known.has_audio:
            tasks["hook_loudness"] = hook_loudness
    results = _run_tasks(tasks, parallel=parallel)

    if mode == "review":
        assert metrics.cuts is not None
        lufs = results.get("hook_loudness")
        hook_lufs = lufs if isinstance(lufs, int | float) else None
        motion = results.get("hook")
        overall = metrics.audio.integrated_lufs if metrics.audio else None
        metrics.hook = HookMetrics(
            duration_sec=round(hook_seconds, 3),
            motion_score=motion if isinstance(motion, int | float) else None,
            loudness_lufs=hook_lufs,
            loudness_delta_lu=(
                round(hook_lufs - overall, 2)
                if hook_lufs is not None and overall is not None
                else None
            ),
            cut_count=sum(1 for time in metrics.cuts.cut_times_sec if time < hook_seconds),
        )
        versions["scenedetect"] = _package_version("scenedetect")
        versions["opencv"] = _package_version("opencv-python")

    return VideoAnalysis(
        mode=mode,
        probe=known,
        artifacts=artifacts,
        metrics=metrics,
        tool_versions=versions,
    )


def _run_tasks(tasks: dict[str, Callable[[], object]], *, parallel: bool) -> dict[str, object]:
    """Выполняет шаги по очереди или в потоках. Ошибка шага пробрасывается после того,
    как закончатся остальные (запущенный ffmpeg не прервать), — временный каталог
    вызывающего кода удаляется уже без работающих процессов."""
    if not parallel or len(tasks) < 2:
        return {name: task() for name, task in tasks.items()}
    results: dict[str, object] = {}
    with ThreadPoolExecutor(max_workers=len(tasks), thread_name_prefix="analyze") as pool:
        # Замер времени (contextvars) передаётся в каждый поток.
        futures = {
            name: pool.submit(contextvars.copy_context().run, task) for name, task in tasks.items()
        }
        wait(futures.values())
    for name, future in futures.items():
        results[name] = future.result()
    return results


def _package_version(name: str) -> str:
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version(name)
    except PackageNotFoundError:
        return "unknown"
