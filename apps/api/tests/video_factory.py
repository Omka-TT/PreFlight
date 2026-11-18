"""Генерация тестовых видео через ffmpeg: бинарные файлы в репозитории не хранятся."""

from collections.abc import Sequence
from pathlib import Path

from app.services.ffmpeg_tools import FFMPEG, run_tool

Segment = tuple[str, float]


def make_video(
    path: Path,
    *,
    size: str = "270x480",
    segments: Sequence[Segment] = (("red", 2.0), ("blue", 2.0), ("green", 2.0)),
    tone_sec: float | None = 3.0,
    fps: int = 30,
    moving: bool = False,
    tone_gain_db: float = 0.0,
) -> Path:
    """Создаёт видео с известными свойствами.

    segments: одноцветные планы (цвет, длительность); между ними получаются склейки.
    tone_sec: сколько секунд от начала звучит тон, дальше тишина; None — без звука.
    moving: вместо цветных планов движущаяся тестовая картинка той же длительности.
    tone_gain_db: усиление тона; тон по умолчанию звучит на −18 дБ от полной шкалы.
    """
    duration = sum(length for _color, length in segments)
    args: list[str] = [FFMPEG, "-nostdin", "-hide_banner", "-loglevel", "error", "-y"]

    if moving:
        args += ["-f", "lavfi", "-i", f"testsrc2=s={size}:r={fps}:d={duration}"]
        video_inputs = 1
        video_filter = "[0:v]null[v]"
    else:
        for color, length in segments:
            args += ["-f", "lavfi", "-i", f"color=c={color}:s={size}:r={fps}:d={length}"]
        video_inputs = len(segments)
        labels = "".join(f"[{index}:v]" for index in range(video_inputs))
        video_filter = f"{labels}concat=n={video_inputs}:v=1:a=0[v]"

    if tone_sec is None:
        args += ["-filter_complex", video_filter, "-map", "[v]", "-an"]
    else:
        args += ["-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=44100:duration={tone_sec}"]
        gain = f"volume={tone_gain_db}dB," if tone_gain_db else ""
        audio_filter = f"[{video_inputs}:a]{gain}apad=whole_dur={duration}[a]"
        args += ["-filter_complex", f"{video_filter};{audio_filter}", "-map", "[v]", "-map", "[a]"]
        args += ["-c:a", "aac"]

    args += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
    args += ["-t", str(duration), str(path)]
    run_tool(args, timeout_sec=120)
    return path
