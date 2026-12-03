"""Сбор роликов для слепого теста (blind_test.py): скачать по ссылкам и собрать labels.csv.

Только для своего внутреннего теста точности: ролики лежат в tmp/ (не в Git), никуда не
публикуются и после теста удаляются вручную.

Файл ссылок (по умолчанию tmp/blind/links.txt), одна строка — один ролик:
    ссылка | hit/flop | обычные_просмотры_автора
    https://www.tiktok.com/@user/video/7300000000000000000 | hit | 12000
    https://youtube.com/shorts/AbCdEfGhIjk | flop | 8 500
    https://www.instagram.com/reel/C0dEfGhIjKl/ | hit | 15k
Пустые строки и строки с «#» пропускаются. Обычные просмотры автора можно писать как
12000, 12 000, 12k, 1.2M; без них — пусто (тогда в итогах только hit/flop).

Что делает:
- платформу узнаёт по адресу (tiktok.com, youtube.com/shorts и youtu.be, instagram.com);
- скачивает MP4 до 180 с в tmp/blind/ (TikTok — вариант без водяного знака, если он есть),
  имена по порядку платформы: tt_01.mp4, yt_01.mp4, ig_01.mp4;
- из метаданных берёт просмотры, длительность и возраст ролика в днях;
- пишет tmp/blind/labels.csv для blind_test.py (file;platform;label;views;author_median_views
  плюс справочные age_days;duration_sec;url).
Повторный запуск продолжает: уже скачанные ролики не качает заново, номера закреплены за
ссылками в tmp/blind/manifest.json (новые ссылки получают следующие номера).

Запуск из корня репозитория (yt-dlp — во временном окружении tmp/yt-venv, не в проекте):
    tmp\\yt-venv\\Scripts\\python scripts\\collect_blind.py
    tmp\\yt-venv\\Scripts\\python scripts\\collect_blind.py --dry-run          # без скачивания
    tmp\\yt-venv\\Scripts\\python scripts\\collect_blind.py --cookies-from-browser chrome
Instagram часто отдаёт ролики только вошедшим: тогда --cookies-from-browser chrome (или
edge, firefox) — yt-dlp возьмёт cookies из вашего браузера; сами cookies никуда не пишутся.
Нужен ffmpeg в PATH (склейка видео и звука YouTube).

Важно про просмотры: в метаданных — просмотры на сегодня за всё время, а не за 48 часов.
Поэтому в таблице есть age_days: ролики возрастом меньше 2-3 дней сравнивать осторожно.
У Instagram число просмотров yt-dlp часто не получает — тогда колонка пустая, и её можно
дописать вручную в labels.csv.
"""

import argparse
import csv
import datetime as dt
import json
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DIR = REPO_ROOT / "tmp" / "blind"
MAX_DURATION_SEC = 180
PREFIX = {"tiktok": "tt", "youtube": "yt", "instagram": "ig"}
HIT_WORDS = {"hit", "залёт", "залет", "1", "yes", "да"}
FLOP_WORDS = {"flop", "провал", "0", "no", "нет"}
# Пауза между роликами: платформы режут частые запросы.
PAUSE_SEC = 3.0


@dataclass(frozen=True)
class Link:
    line: int
    url: str
    platform: str
    hit: bool
    author_median: float | None


def detect_platform(url: str) -> str | None:
    host = re.sub(r"^https?://", "", url.strip().lower()).split("/")[0]
    if host.endswith("tiktok.com"):
        return "tiktok"
    if host.endswith("youtube.com") or host.endswith("youtu.be"):
        return "youtube"
    if host.endswith("instagram.com"):
        return "instagram"
    return None


def parse_number(value: str) -> float | None:
    """12000, 12 000, 12k, 1.2M, 1,5К — в число; пусто — None."""
    text = value.strip().lower().replace(" ", "").replace(" ", "").replace(",", ".")
    if not text:
        return None
    multiplier = 1.0
    if text[-1] in "kк":
        multiplier, text = 1_000.0, text[:-1]
    elif text[-1] in "mм":
        multiplier, text = 1_000_000.0, text[:-1]
    try:
        return float(text) * multiplier
    except ValueError as exc:
        raise ValueError(f"не число: «{value}»") from exc


def read_links(path: Path) -> list[Link]:
    links: list[Link] = []
    errors: list[str] = []
    for number, raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = [part.strip() for part in line.split("|")]
        if len(parts) < 2:
            errors.append(f"строка {number}: нужно «ссылка | hit/flop | просмотры_автора»")
            continue
        url, mark = parts[0], parts[1].lower()
        platform = detect_platform(url)
        if platform is None:
            errors.append(f"строка {number}: не TikTok, YouTube или Instagram — {url}")
            continue
        if mark not in HIT_WORDS | FLOP_WORDS:
            errors.append(f"строка {number}: метка hit/flop, а не «{parts[1]}»")
            continue
        try:
            median = parse_number(parts[2]) if len(parts) > 2 else None
        except ValueError as exc:
            errors.append(f"строка {number}: {exc}")
            continue
        links.append(Link(number, url, platform, mark in HIT_WORDS, median))
    if errors:
        raise ValueError("Ошибки в файле ссылок:\n  " + "\n  ".join(errors))
    seen: set[str] = set()
    for link in links:
        if link.url in seen:
            raise ValueError(f"строка {link.line}: ссылка повторяется — {link.url}")
        seen.add(link.url)
    return links


def assign_names(links: list[Link], manifest: dict[str, str]) -> dict[str, str]:
    """Имя файла за ссылкой: из manifest, новым — следующий номер платформы."""
    names = dict(manifest)
    used: dict[str, int] = {}
    for name in names.values():
        match = re.match(r"([a-z]+)_(\d+)\.mp4$", name)
        if match:
            used[match.group(1)] = max(used.get(match.group(1), 0), int(match.group(2)))
    for link in links:
        if link.url in names:
            continue
        prefix = PREFIX[link.platform]
        used[prefix] = used.get(prefix, 0) + 1
        names[link.url] = f"{prefix}_{used[prefix]:02d}.mp4"
    return names


def age_days(info: dict[str, Any], now: dt.datetime) -> float | None:
    stamp = info.get("timestamp")
    if isinstance(stamp, int | float):
        moment = dt.datetime.fromtimestamp(stamp, tz=dt.UTC)
    elif isinstance(info.get("upload_date"), str) and len(info["upload_date"]) == 8:
        moment = dt.datetime.strptime(info["upload_date"], "%Y%m%d").replace(tzinfo=dt.UTC)
    else:
        return None
    return round(max((now - moment).total_seconds(), 0) / 86400, 1)


def ydl_options(target: Path, cookies_browser: str | None, download: bool) -> dict[str, Any]:
    options: dict[str, Any] = {
        "outtmpl": str(target.with_suffix("")) + ".%(ext)s",
        # MP4 (H.264 + AAC, чтобы открывался везде); у TikTok yt-dlp сам предпочитает вариант
        # без водяного знака, вариант «download» (с водяным знаком) — последним.
        "format": (
            "bv*[ext=mp4][vcodec^=avc1]+ba[ext=m4a]/b[ext=mp4][vcodec^=avc1]"
            "/bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b"
        ),
        "merge_output_format": "mp4",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "retries": 3,
        "skip_download": not download,
        "overwrites": False,
    }
    if cookies_browser:
        options["cookiesfrombrowser"] = (cookies_browser,)
    return options


def fetch(link: Link, target: Path, cookies_browser: str | None, download: bool) -> dict[str, Any]:
    import yt_dlp  # во временном окружении tmp/yt-venv

    # Сначала только метаданные: длинный ролик не качаем.
    with yt_dlp.YoutubeDL(ydl_options(target, cookies_browser, download=False)) as ydl:
        info = ydl.extract_info(link.url, download=False)
    if info is None:
        raise RuntimeError("нет данных о ролике")
    duration = info.get("duration")
    if isinstance(duration, int | float) and duration > MAX_DURATION_SEC:
        raise RuntimeError(f"длиннее {MAX_DURATION_SEC} с ({duration:.0f} с) — пропущен")
    if download and not target.is_file():
        with yt_dlp.YoutubeDL(ydl_options(target, cookies_browser, download=True)) as ydl:
            ydl.download([link.url])
        if not target.is_file():
            raise RuntimeError("файл MP4 не появился (нужен ffmpeg в PATH?)")
    return info


def write_labels(path: Path, rows: list[dict[str, Any]]) -> None:
    fields = [
        "file",
        "platform",
        "label",
        "views",
        "author_median_views",
        "age_days",
        "duration_sec",
        "url",
    ]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, delimiter=";")
        writer.writeheader()
        for row in sorted(rows, key=lambda item: item["file"]):
            writer.writerow(row)


def _int_or_empty(value: Any) -> Any:
    return int(value) if isinstance(value, int | float) else ""


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Сбор роликов и labels.csv для blind_test.py")
    parser.add_argument("--links", type=Path, help="файл ссылок (по умолчанию <папка>/links.txt)")
    parser.add_argument("--dir", type=Path, default=DEFAULT_DIR, help="папка (tmp/blind)")
    parser.add_argument("--dry-run", action="store_true", help="только метаданные, без скачивания")
    parser.add_argument(
        "--cookies-from-browser",
        metavar="БРАУЗЕР",
        help="взять cookies из браузера (chrome, edge, firefox) — для Instagram",
    )
    args = parser.parse_args()
    try:
        import yt_dlp  # noqa: F401
    except ImportError:
        print(
            "Нет yt-dlp. Запусти через временное окружение: tmp\\yt-venv\\Scripts\\python "
            "scripts\\collect_blind.py (создать: python -m venv tmp\\yt-venv и "
            "tmp\\yt-venv\\Scripts\\pip install yt-dlp)",
            file=sys.stderr,
        )
        return 2

    folder: Path = args.dir
    folder.mkdir(parents=True, exist_ok=True)
    links_path = args.links or folder / "links.txt"
    if not links_path.is_file():
        print(f"Нет файла ссылок: {links_path}", file=sys.stderr)
        return 2
    try:
        links = read_links(links_path)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    manifest_path = folder / "manifest.json"
    manifest = (
        json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
    )
    names = assign_names(links, manifest.get("files", {}))
    manifest_path.write_text(
        json.dumps({"files": names}, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    counts = {p: sum(1 for link in links if link.platform == p) for p in PREFIX}
    print(
        f"Ссылок: {len(links)} (TikTok {counts['tiktok']}, YouTube {counts['youtube']}, "
        f"Instagram {counts['instagram']}). Папка: {folder}",
        file=sys.stderr,
    )

    now = dt.datetime.now(dt.UTC)
    rows: list[dict[str, Any]] = []
    failed: list[str] = []
    no_views: list[str] = []
    for index, link in enumerate(links):
        name = names[link.url]
        target = folder / name
        try:
            info = fetch(link, target, args.cookies_from_browser, download=not args.dry_run)
        except Exception as exc:  # yt-dlp бросает разные ошибки: сеть, вход, удалённый ролик
            message = str(exc).splitlines()[0][:200] if str(exc) else type(exc).__name__
            failed.append(f"{name} (строка {link.line}): {message}")
            print(f"[ОШИБКА] {name}: {message}", file=sys.stderr)
            continue
        views = info.get("view_count")
        if not isinstance(views, int | float):
            no_views.append(name)
        row = {
            "file": name,
            "platform": link.platform,
            "label": "hit" if link.hit else "flop",
            "views": _int_or_empty(views),
            "author_median_views": _int_or_empty(link.author_median),
            "age_days": age_days(info, now) if age_days(info, now) is not None else "",
            "duration_sec": round(info["duration"], 1)
            if isinstance(info.get("duration"), int | float)
            else "",
            "url": link.url,
        }
        rows.append(row)
        print(
            f"[ok] {name}: {row['label']}, просмотры {row['views'] or '—'}, "
            f"возраст {row['age_days'] or '—'} дн., {row['duration_sec'] or '—'} с",
            file=sys.stderr,
        )
        if index + 1 < len(links):
            time.sleep(PAUSE_SEC)

    labels_path = folder / "labels.csv"
    write_labels(labels_path, rows)
    print(f"\nГотово: {len(rows)} из {len(links)} → {labels_path}", file=sys.stderr)
    young = [
        row["file"] for row in rows if isinstance(row["age_days"], float) and row["age_days"] < 3
    ]
    if young:
        print(f"Моложе 3 дней (просмотры ещё растут): {', '.join(young)}", file=sys.stderr)
    if no_views:
        print(
            f"Без числа просмотров (дописать вручную в labels.csv): {', '.join(no_views)}",
            file=sys.stderr,
        )
    if failed:
        print("Не получилось:\n  " + "\n  ".join(failed), file=sys.stderr)
        print(
            "Для Instagram обычно помогает --cookies-from-browser chrome; удалённые и закрытые "
            "ролики замените другими ссылками.",
            file=sys.stderr,
        )
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
