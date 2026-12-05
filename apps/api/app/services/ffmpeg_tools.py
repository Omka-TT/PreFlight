"""Запуск ffmpeg/ffprobe и разбор их вывода.

Команды запускаются без shell, списком аргументов, с таймаутом. Формат вывода ffmpeg
меняется между версиями, поэтому разбор терпим к лишним строкам, а при неудаче
в ошибку попадает хвост реального вывода.
"""

import json
import logging
import math
import re
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any

from app.core.pipeline_config import Orientation
from app.schemas.analysis import TimeRange, VideoProbe

logger = logging.getLogger(__name__)

FFMPEG = "ffmpeg"
FFPROBE = "ffprobe"
STDERR_TAIL_CHARS = 1500

_VERSION_RE = re.compile(r"^(?:ffmpeg|ffprobe) version (\S+)")
_LOUDNORM_JSON_RE = re.compile(r"\{[^{}]*\"input_i\"[^{}]*\}", re.DOTALL)
_SILENCE_START_RE = re.compile(r"silence_start:\s*(-?\d+(?:\.\d+)?)")
_SILENCE_END_RE = re.compile(r"silence_end:\s*(-?\d+(?:\.\d+)?)")


class PipelineError(Exception):
    """Внутренний сбой обработки (инструмент не найден, упал или завис)."""


class ToolFailedError(PipelineError):
    def __init__(self, tool: str, returncode: int, stderr: str) -> None:
        self.tool = tool
        self.returncode = returncode
        self.stderr_tail = stderr[-STDERR_TAIL_CHARS:]
        super().__init__(f"{tool} завершился с кодом {returncode}: {self.stderr_tail}")


class ProbeParseError(PipelineError):
    """ffprobe отработал, но в его ответе нет нужных данных."""


@dataclass(frozen=True)
class ToolOutput:
    stdout: str
    stderr: str


@dataclass(frozen=True)
class Loudness:
    integrated_lufs: float | None
    loudness_range_lu: float | None
    true_peak_dbtp: float | None


def run_tool(args: Sequence[str], *, timeout_sec: float) -> ToolOutput:
    """Запускает инструмент и возвращает его вывод. Ненулевой код завершения — ошибка."""
    tool = args[0]
    try:
        # Список аргументов без shell: подстановка в командную строку невозможна.
        completed = subprocess.run(
            list(args),
            capture_output=True,
            timeout=timeout_sec,
            check=False,
            stdin=subprocess.DEVNULL,
        )
    except FileNotFoundError as exc:
        raise PipelineError(
            f"Не найден {tool}. Установи ffmpeg и убедись, что он доступен в PATH"
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise PipelineError(f"{tool} не уложился в {timeout_sec:.0f} с") from exc

    stdout = completed.stdout.decode("utf-8", errors="replace")
    stderr = completed.stderr.decode("utf-8", errors="replace")
    if completed.returncode != 0:
        raise ToolFailedError(tool, completed.returncode, stderr)
    return ToolOutput(stdout=stdout, stderr=stderr)


def tool_version(tool: str = FFMPEG) -> str:
    output = run_tool([tool, "-version"], timeout_sec=15)
    first_line = output.stdout.splitlines()[0] if output.stdout else ""
    match = _VERSION_RE.match(first_line)
    return match.group(1) if match else first_line.strip() or "unknown"


def probe_raw(path: Path, *, timeout_sec: float) -> dict[str, Any]:
    output = run_tool(
        [
            FFPROBE,
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ],
        timeout_sec=timeout_sec,
    )
    try:
        data = json.loads(output.stdout)
    except ValueError as exc:
        raise ProbeParseError("ffprobe вернул не JSON") from exc
    if not isinstance(data, dict):
        raise ProbeParseError("ffprobe вернул неожиданный ответ")
    return data


def _to_float(value: object) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _parse_rate(value: object) -> float | None:
    """Частота кадров вида «30000/1001» или «30»."""
    if not isinstance(value, str) or not value:
        return None
    try:
        rate = float(Fraction(value))
    except (ValueError, ZeroDivisionError):
        return None
    return rate if rate > 0 else None


def _rotation(stream: dict[str, Any]) -> int:
    """Поворот в градусах. Старые ffmpeg пишут его в tags.rotate, новые в side_data_list."""
    candidates: list[object] = []
    tags = stream.get("tags")
    if isinstance(tags, dict):
        candidates.append(tags.get("rotate"))
    side_data = stream.get("side_data_list")
    if isinstance(side_data, list):
        candidates.extend(item.get("rotation") for item in side_data if isinstance(item, dict))
    for candidate in candidates:
        value = _to_float(candidate)
        if value is not None:
            return round(value) % 360
    return 0


# Привычные форматы кадра: ширина и высота. Ближайший в пределах 3 % — его подпись.
KNOWN_ASPECTS: tuple[tuple[int, int], ...] = (
    (9, 16),
    (16, 9),
    (1, 1),
    (4, 5),
    (5, 4),
    (3, 4),
    (4, 3),
    (2, 3),
    (3, 2),
    (21, 9),
)
ASPECT_TOLERANCE = 0.03


def aspect_label(width: int, height: int) -> str:
    """Формат кадра словами для ИИ и тренера: «9:16», «16:9», «4:3»; необычный — «1.85:1»."""
    if width <= 0 or height <= 0:
        return "unknown"
    ratio = width / height
    best = min(KNOWN_ASPECTS, key=lambda item: abs(math.log(ratio * item[1] / item[0])))
    if abs(ratio * best[1] / best[0] - 1) <= ASPECT_TOLERANCE:
        return f"{best[0]}:{best[1]}"
    return f"{ratio:.2f}:1" if ratio >= 1 else f"1:{1 / ratio:.2f}"


def classify_orientation(aspect_ratio: float, square_tolerance: float) -> Orientation:
    if abs(aspect_ratio - 1) <= square_tolerance:
        return "square"
    return "vertical" if aspect_ratio < 1 else "horizontal"


def parse_probe(data: dict[str, Any], *, square_tolerance: float) -> VideoProbe:
    """Преобразует JSON ffprobe в VideoProbe. Обложки (attached_pic) видео не считаются."""
    raw_streams = data.get("streams")
    streams = (
        [s for s in raw_streams if isinstance(s, dict)] if isinstance(raw_streams, list) else []
    )
    raw_format = data.get("format")
    container: dict[str, Any] = raw_format if isinstance(raw_format, dict) else {}

    def is_real_video(stream: dict[str, Any]) -> bool:
        disposition = stream.get("disposition")
        is_cover = isinstance(disposition, dict) and disposition.get("attached_pic") == 1
        return stream.get("codec_type") == "video" and not is_cover

    video = next((s for s in streams if is_real_video(s)), None)
    if video is None:
        raise ProbeParseError("В файле нет видеодорожки")
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)

    coded_width = video.get("width")
    coded_height = video.get("height")
    if (
        not isinstance(coded_width, int)
        or not isinstance(coded_height, int)
        or coded_width <= 0
        or coded_height <= 0
    ):
        raise ProbeParseError("Не удалось определить размер кадра")

    duration = _to_float(container.get("duration")) or _to_float(video.get("duration"))
    if duration is None or duration <= 0:
        raise ProbeParseError("Не удалось определить длительность")

    rotation = _rotation(video)
    width, height = (
        (coded_height, coded_width) if rotation % 180 == 90 else (coded_width, coded_height)
    )
    aspect_ratio = width / height
    bit_rate = _to_float(container.get("bit_rate"))
    format_name = container.get("format_name")

    return VideoProbe(
        duration_sec=duration,
        width=width,
        height=height,
        rotation_deg=rotation,
        aspect_ratio=round(aspect_ratio, 4),
        orientation=classify_orientation(aspect_ratio, square_tolerance),
        fps=_parse_rate(video.get("avg_frame_rate")) or _parse_rate(video.get("r_frame_rate")),
        video_codec=str(video.get("codec_name") or "unknown"),
        audio_codec=str(audio["codec_name"]) if audio and audio.get("codec_name") else None,
        has_audio=audio is not None,
        format_names=format_name.split(",") if isinstance(format_name, str) else [],
        bit_rate=round(bit_rate) if bit_rate is not None else None,
    )


def parse_loudnorm(stderr: str) -> Loudness:
    """Достаёт измерения из JSON-блока фильтра loudnorm (последний блок в выводе)."""
    blocks = _LOUDNORM_JSON_RE.findall(stderr)
    if not blocks:
        raise PipelineError(
            f"В выводе ffmpeg нет измерений громкости: {stderr[-STDERR_TAIL_CHARS:]}"
        )
    try:
        data = json.loads(blocks[-1])
    except ValueError as exc:
        raise PipelineError("Не удалось разобрать измерения громкости") from exc
    return Loudness(
        # Для полной тишины ffmpeg пишет «-inf»: такое значение считаем отсутствующим.
        integrated_lufs=_to_float(data.get("input_i")),
        loudness_range_lu=_to_float(data.get("input_lra")),
        true_peak_dbtp=_to_float(data.get("input_tp")),
    )


def parse_silences(stderr: str, *, duration_sec: float) -> list[TimeRange]:
    """Участки тишины из вывода фильтра silencedetect."""
    starts = [float(value) for value in _SILENCE_START_RE.findall(stderr)]
    ends = [float(value) for value in _SILENCE_END_RE.findall(stderr)]
    silences: list[TimeRange] = []
    for index, start in enumerate(starts):
        # Если тишина длится до конца файла, строки silence_end может не быть.
        end = ends[index] if index < len(ends) else duration_sec
        start = min(max(start, 0.0), duration_sec)
        end = min(max(end, start), duration_sec)
        if end > start:
            silences.append(TimeRange(start_sec=round(start, 3), end_sec=round(end, 3)))
    return silences
