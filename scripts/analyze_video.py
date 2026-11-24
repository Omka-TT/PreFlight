"""Ручная проверка видео-пайплайна: печатает результат анализа в JSON.

Запуск из каталога apps/api (venv активирован):
    python ../../scripts/analyze_video.py ../../tmp/clip.mp4
    python ../../scripts/analyze_video.py ../../tmp/long.mp4 --mode clipping
    python ../../scripts/analyze_video.py ../../tmp/clip.mp4 --keep ../../tmp/analysis
    python ../../scripts/analyze_video.py ../../tmp/clip.mp4 --timings   # время шагов

Без --keep кадры, фрагмент хука и аудио создаются во временном каталоге и удаляются.
"""

import argparse
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "apps" / "api"))

from app.core.pipeline_config import (  # noqa: E402
    PipelineConfig,
    PipelineMode,
    load_pipeline_config,
)
from app.schemas.analysis import VideoAnalysis  # noqa: E402
from app.services.ffmpeg_tools import PipelineError  # noqa: E402
from app.services.timings import Timings, format_timings, measuring  # noqa: E402
from app.services.video_pipeline import VideoValidationError, analyze_video  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Анализ видео пайплайном PreFlight")
    parser.add_argument("video", type=Path, help="путь к файлу MP4 или MOV")
    parser.add_argument("--mode", choices=["review", "clipping"], default="review")
    parser.add_argument("--keep", type=Path, help="каталог, в котором оставить кадры, хук и аудио")
    parser.add_argument(
        "--timings", action="store_true", help="напечатать время каждого шага (в stderr)"
    )
    args = parser.parse_args()

    # Windows-консоль по умолчанию не в UTF-8: без этого кириллица в выводе ломается.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    config = load_pipeline_config(REPO_ROOT / "config")
    source = args.video.resolve()

    timings = Timings()
    try:
        with measuring(timings):
            result = _run(source, args.mode, args.keep, config)
    except VideoValidationError as exc:
        print(f"Видео не прошло проверку [{exc.code}]: {exc.message}", file=sys.stderr)
        return 2
    except PipelineError as exc:
        print(f"Сбой обработки: {exc}", file=sys.stderr)
        return 1

    print(result.model_dump_json(indent=2))
    if args.timings:
        print(
            format_timings(timings.as_dict(), video_sec=result.probe.duration_sec), file=sys.stderr
        )
        if result.metrics.cuts is not None:
            print(f"Склеек найдено: {result.metrics.cuts.cut_count}", file=sys.stderr)
    return 0


def _run(
    source: Path, mode: PipelineMode, keep: Path | None, config: PipelineConfig
) -> VideoAnalysis:
    if keep is not None:
        return analyze_video(source, mode, keep.resolve(), config)
    with tempfile.TemporaryDirectory(prefix="preflight-") as workdir:
        return analyze_video(source, mode, Path(workdir), config)


if __name__ == "__main__":
    raise SystemExit(main())
