"""Обложка проекта: кадр ролика около 0,5 с, не чёрный, примерно 360×640, JPEG 30-50 КБ.

Кадр делает воркер при проверке, кладёт в приватный бакет covers отдельно от исходника:
обложка живёт после удаления исходника (48 часов) и удаляется вместе с проектом. На
публичную ссылку обложка не попадает. Обложка не обязательна: любая ошибка здесь
пишется в лог и не мешает проверке.
"""

import logging
import uuid
from pathlib import Path

from app.core.processing_config import CoverConfig
from app.services.ffmpeg_tools import FFMPEG, PipelineError, run_tool
from app.services.storage import CoverStorage, StorageError

logger = logging.getLogger(__name__)

COVER_CONTENT_TYPE = "image/jpeg"


def cover_path_for(user_id: uuid.UUID, project_id: uuid.UUID, video_id: uuid.UUID) -> str:
    """Путь формирует только бэкенд: {user_id}/{project_id}/{video_id}.jpg."""
    return f"{user_id}/{project_id}/{video_id}.jpg"


def _scale(config: CoverConfig) -> str:
    side = config.max_side_px
    # Длинная сторона не больше side, пропорции сохраняются, размеры чётные.
    return f"scale=w='if(gt(iw,ih),min({side},iw),-2)':h='if(gt(iw,ih),-2,min({side},ih))'"


def _brightness(source: Path, at_sec: float, workdir: Path, config: CoverConfig) -> float | None:
    """Средняя яркость кадра 0-255 по уменьшенной серой копии 16×16; None — кадра нет."""
    gray = workdir / f"cover_probe_{at_sec:.2f}.gray"
    run_tool(
        [
            FFMPEG,
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-ss",
            f"{at_sec:.3f}",
            "-i",
            str(source),
            "-frames:v",
            "1",
            "-vf",
            "scale=16:16,format=gray",
            "-f",
            "rawvideo",
            str(gray),
        ],
        timeout_sec=config.timeout_sec,
    )
    data = gray.read_bytes() if gray.is_file() else b""
    return sum(data) / len(data) if data else None


def _render(source: Path, at_sec: float, target: Path, quality: int, config: CoverConfig) -> None:
    run_tool(
        [
            FFMPEG,
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-ss",
            f"{at_sec:.3f}",
            "-i",
            str(source),
            "-frames:v",
            "1",
            "-vf",
            _scale(config),
            "-q:v",
            str(quality),
            str(target),
        ],
        timeout_sec=config.timeout_sec,
    )


def extract_cover(source: Path, workdir: Path, config: CoverConfig) -> bytes | None:
    """Первый не тёмный кадр из config.times_sec (иначе самый светлый); None — кадров нет."""
    workdir.mkdir(parents=True, exist_ok=True)
    best: tuple[float, float] | None = None
    for at_sec in config.times_sec:
        level = _brightness(source, at_sec, workdir, config)
        if level is None:
            continue  # ролик короче этой секунды
        if best is None or level > best[1]:
            best = (at_sec, level)
        if level >= config.min_brightness:
            break
    if best is None:
        return None
    target = workdir / "cover.jpg"
    for quality in config.qualities:
        _render(source, best[0], target, quality, config)
        if not target.is_file():
            return None
        data = target.read_bytes()
        if len(data) <= config.max_bytes:
            return data
    return None


def make_cover(
    source: Path,
    workdir: Path,
    covers: CoverStorage,
    path: str,
    config: CoverConfig,
) -> str | None:
    """Делает и загружает обложку. Путь — при успехе, None — обложки не будет."""
    try:
        data = extract_cover(source, workdir, config)
        if data is None:
            logger.info("Обложка не сделана: подходящего кадра нет")
            return None
        covers.upload_bytes(path, data, COVER_CONTENT_TYPE)
    except (PipelineError, StorageError, OSError) as exc:
        logger.warning("Обложка не сделана", extra={"error": type(exc).__name__})
        return None
    return path


def delete_covers(covers: CoverStorage, paths: list[str]) -> bool:
    """Удаляет обложки одним запросом. False — хранилище не ответило (доудалит очистка)."""
    if not paths:
        return True
    try:
        covers.delete_objects(paths)
    except StorageError:
        logger.warning("Не удалось удалить обложки", extra={"count": len(paths)})
        return False
    return True


def sign_covers(covers: CoverStorage, paths: list[str], ttl_sec: int) -> dict[str, str]:
    """Подписанные ссылки одним запросом. Хранилище не ответило — без обложек, список работает."""
    if not paths:
        return {}
    try:
        return covers.create_signed_download_urls(paths, ttl_sec)
    except StorageError:
        logger.warning("Не удалось подписать обложки", extra={"count": len(paths)})
        return {}
