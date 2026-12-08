"""Слепой тест точности оценки на своих роликах (залётные и провальные вперемешку).

Ролики проверяются тем же пайплайном, что в приложении (Groq + Gemini), но без базы,
аккаунтов, лимитов и хранилища. Слепой: разметка (залёт/провал, просмотры) в модель не
попадает — она читается только в итогах, после всех проверок.

Подготовка (папка с роликами до 3 минут и файл разметки, по умолчанию <папка>/labels.csv):
    file;platform;label;views;author_median_views
    tt_01.mp4;tiktok;hit;250000;12000
    yt_03.mp4;youtube;hit;48000;9000
    ig_07.mp4;instagram;flop;900;15000
platform — tiktok, youtube или instagram (синонимы: tt, yt, shorts, youtube_shorts, ig, reels,
instagram_reels). Готовую разметку собирает scripts/collect_blind.py по списку ссылок.
label — hit/flop (или залёт/провал); views и author_median_views — по желанию (тогда в итогах
ещё и связь балла с «просмотры / обычные просмотры автора»). Разделитель «;» или «,».

Запуск из каталога apps/api (venv активирован, ключи в корневом .env):
    python ../../scripts/blind_test.py ../../tmp/blind
    python ../../scripts/blind_test.py ../../tmp/blind --summary     # только итоги

Лимиты и продолжение:
- Между роликами пауза (--pause, по умолчанию 20 с): бесплатный уровень Gemini — 5 запросов
  в минуту на модель, на ролик обычно 1 запрос (до 3 при невалидном ответе).
- Результат каждого ролика сохраняется сразу (<папка>/results/<файл>.json); повторный запуск
  пропускает готовые и продолжает с места остановки.
- Кончилась суточная квота у всех моделей — скрипт останавливается и пишет, когда
  продолжить (сброс в полночь по Калифорнии, около 14:00 по Бишкеку). На бесплатном уровне
  2 модели × 20 запросов = до 40 роликов в сутки, надёжнее — за 2 дня или на платном уровне.
- Перед первым платным запросом печатается оценка стоимости на все оставшиеся ролики.
В результатах только баллы и критерии: текст речи, советы и сами ролики не сохраняются.
"""

import argparse
import csv
import json
import math
import statistics
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "apps" / "api"))

from app.core.ai_config import load_ai_config  # noqa: E402
from app.core.config import ConfigurationError  # noqa: E402
from app.core.logging import configure_console_logging  # noqa: E402
from app.core.pipeline_config import load_pipeline_config  # noqa: E402
from app.core.scoring_config import load_scoring_config  # noqa: E402
from app.db.session import dispose_engines  # noqa: E402
from app.schemas.review import CostEstimate  # noqa: E402
from app.services.clients import build_review_deps  # noqa: E402
from app.services.external import ExternalServiceError, ServiceOverloadedError  # noqa: E402
from app.services.ffmpeg_tools import PipelineError  # noqa: E402
from app.services.review import ReviewCancelled, run_review  # noqa: E402
from app.services.video_pipeline import VideoValidationError  # noqa: E402

VIDEO_SUFFIXES = {".mp4", ".mov"}
HIT_WORDS = {"hit", "залёт", "залет", "1", "yes", "да"}
FLOP_WORDS = {"flop", "провал", "0", "no", "нет"}
# Подряд столько сбоев сервиса (не квоты) — остановка: что-то не так с ключом или сетью.
MAX_FAILURES_IN_ROW = 3
# Платформы итогов и их синонимы в разметке; порядок групп в итогах — как здесь.
PLATFORM_ORDER = ("tiktok", "youtube", "instagram")
PLATFORM_ALIASES = {
    "tt": "tiktok",
    "tiktok": "tiktok",
    "yt": "youtube",
    "youtube": "youtube",
    "shorts": "youtube",
    "youtube_shorts": "youtube",
    "youtube shorts": "youtube",
    "ig": "instagram",
    "instagram": "instagram",
    "reels": "instagram",
    "instagram_reels": "instagram",
    "instagram reels": "instagram",
}


def normalize_platform(value: str) -> str:
    """Платформа разметки к одному имени (yt, Shorts → youtube); незнакомая — как есть."""
    key = value.strip().lower()
    return PLATFORM_ALIASES.get(key, key) or "—"


OVERLOAD_WAIT_SEC = 300


@dataclass(frozen=True)
class Label:
    file: str
    platform: str
    hit: bool
    views: float | None
    author_median: float | None


def read_labels(path: Path) -> dict[str, Label]:
    text = path.read_text(encoding="utf-8-sig")
    dialect = ";" if text.count(";") >= text.count(",") else ","
    labels: dict[str, Label] = {}
    for row in csv.DictReader(text.splitlines(), delimiter=dialect):
        row = {(key or "").strip().lower(): (value or "").strip() for key, value in row.items()}
        name, mark = row.get("file", ""), row.get("label", "").lower()
        if not name:
            continue
        if mark not in HIT_WORDS | FLOP_WORDS:
            raise ValueError(f"{name}: label должен быть hit/flop (залёт/провал), а не «{mark}»")
        labels[name] = Label(
            file=name,
            platform=normalize_platform(row.get("platform", "")),
            hit=mark in HIT_WORDS,
            views=_number(row.get("views")),
            author_median=_number(row.get("author_median_views")),
        )
    return labels


def _number(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return float(value.replace(" ", "").replace(",", "."))
    except ValueError:
        return None


def result_path(results: Path, video: Path) -> Path:
    return results / f"{video.name}.json"


def compact(report: Any, video: Path) -> dict[str, Any]:
    """Только оценки: без речи, советов и путей (правило проекта о данных роликов)."""
    usage = report.usage
    return {
        "file": video.name,
        "score": report.score,
        "verdict": report.verdict,
        "subscores": {item.key: item.score for item in report.subscores},
        "criteria": {item.key: item.score for item in report.criteria},
        "model": usage.gemini_model if usage is not None else None,
        "cost_usd": usage.estimated_cost_usd if usage is not None else None,
        "checked_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


def all_exhausted(video_model: object) -> bool:
    """Суточная квота кончилась у всех моделей (а не временная перегрузка)."""
    quota = getattr(video_model, "quota", None)
    models = getattr(video_model, "models", None) or []
    return quota is not None and bool(models) and all(quota.is_exhausted(m) for m in models)


def auc(hits: list[float], flops: list[float]) -> float | None:
    """Доля пар «залёт–провал», где у залёта балл выше (ничья — половина). 0,5 — угадывание."""
    if not hits or not flops:
        return None
    wins = sum(1.0 if h > f else 0.5 if h == f else 0.0 for h in hits for f in flops)
    return wins / (len(hits) * len(flops))


def spearman(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) < 3:
        return None

    def ranks(values: list[float]) -> list[float]:
        order = sorted(range(len(values)), key=lambda i: values[i])
        result = [0.0] * len(values)
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
                j += 1
            for k in range(i, j + 1):
                result[order[k]] = (i + j) / 2 + 1
            i = j + 1
        return result

    rx, ry = ranks(xs), ranks(ys)
    mx, my = statistics.fmean(rx), statistics.fmean(ry)
    cov = sum((a - mx) * (b - my) for a, b in zip(rx, ry, strict=True))
    norm = math.sqrt(sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry))
    return cov / norm if norm else None


def summarize(results: Path, labels: dict[str, Label]) -> dict[str, Any]:
    rows: list[tuple[Label, dict[str, Any]]] = []
    for label in labels.values():
        path = results / f"{label.file}.json"
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            if "score" in data:
                rows.append((label, data))
    summary: dict[str, Any] = {"checked": len(rows), "labelled": len(labels), "groups": {}}
    groups: dict[str, list[tuple[Label, dict[str, Any]]]] = {"все": rows}
    present = {label.platform for label, _ in rows}
    ordered = [p for p in PLATFORM_ORDER if p in present] + sorted(present - set(PLATFORM_ORDER))
    for platform in ordered:
        groups[platform] = [row for row in rows if row[0].platform == platform]
    for name, group in groups.items():
        hits = [float(data["score"]) for label, data in group if label.hit]
        flops = [float(data["score"]) for label, data in group if not label.hit]
        threshold = statistics.median(hits + flops) if hits + flops else None
        correct = (
            sum(
                1
                for label, data in group
                if (float(data["score"]) > threshold) == label.hit
                and float(data["score"]) != threshold
            )
            if threshold is not None
            else 0
        )
        decided = sum(
            1 for _, data in group if threshold is not None and data["score"] != threshold
        )
        ratio = [
            (float(data["score"]), math.log10(label.views / label.author_median))
            for label, data in group
            if label.views and label.author_median and label.views > 0 and label.author_median > 0
        ]
        criteria = sorted({key for _, data in group for key in data.get("criteria", {})})
        summary["groups"][name] = {
            "videos": len(group),
            "hits": len(hits),
            "flops": len(flops),
            "median_hit": statistics.median(hits) if hits else None,
            "median_flop": statistics.median(flops) if flops else None,
            "auc": auc(hits, flops),
            "median_split_correct": correct,
            "median_split_decided": decided,
            "spearman_score_vs_views_ratio": spearman([x for x, _ in ratio], [y for _, y in ratio]),
            "criteria_auc": {
                key: auc(
                    [
                        float(d["criteria"][key])
                        for lab, d in group
                        if lab.hit and key in d["criteria"]
                    ],
                    [
                        float(d["criteria"][key])
                        for lab, d in group
                        if not lab.hit and key in d["criteria"]
                    ],
                )
                for key in criteria
            },
        }
    return summary


def print_summary(summary: dict[str, Any]) -> None:
    def fmt(value: float | None, digits: int = 2) -> str:
        return "—" if value is None else f"{value:.{digits}f}"

    print(f"\nПроверено {summary['checked']} из {summary['labelled']} размеченных роликов.")
    for name, group in summary["groups"].items():
        print(
            f"\n[{name}] роликов {group['videos']} (залётов {group['hits']}, провалов "
            f"{group['flops']})\n"
            f"  медиана балла: залёты {fmt(group['median_hit'], 1)}, "
            f"провалы {fmt(group['median_flop'], 1)}\n"
            f"  AUC (доля пар, где у залёта балл выше; 0,50 — угадывание): {fmt(group['auc'])}\n"
            f"  выше/ниже общей медианы балла угадано: {group['median_split_correct']} из "
            f"{group['median_split_decided']}"
        )
        if group["spearman_score_vs_views_ratio"] is not None:
            print(
                "  связь балла с «просмотры / обычные просмотры автора» (Спирмен, -1…1): "
                f"{fmt(group['spearman_score_vs_views_ratio'])}"
            )
        parts = [f"{key} {fmt(value)}" for key, value in group["criteria_auc"].items()]
        if parts:
            print("  AUC по критериям: " + ", ".join(parts))
    print(
        "\nКак читать: на 20 роликах AUC плавает примерно на ±0,13, а балл одного ролика между "
        "прогонами — на несколько баллов (scripts/score_spread.py). Это проверка на здравый "
        "смысл, а не точное измерение."
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Слепой тест точности оценки PreFlight")
    parser.add_argument("folder", type=Path, help="папка с роликами и labels.csv")
    parser.add_argument("--labels", type=Path, help="файл разметки (по умолчанию labels.csv)")
    parser.add_argument("--results", type=Path, help="куда сохранять (по умолчанию results/)")
    parser.add_argument("--language", default=None, help="язык речи (по умолчанию — авто)")
    parser.add_argument("--pause", type=float, default=20.0, help="пауза между роликами, с")
    parser.add_argument("--limit", type=int, help="не больше стольких роликов за запуск")
    parser.add_argument("--yes", action="store_true", help="не спрашивать подтверждение")
    parser.add_argument("--summary", action="store_true", help="только итоги по готовым")
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    configure_console_logging()

    folder = args.folder.resolve()
    labels_path = args.labels or folder / "labels.csv"
    results = args.results or folder / "results"
    try:
        labels = read_labels(labels_path)
    except (OSError, ValueError) as exc:
        print(f"Разметка не прочитана ({labels_path}): {exc}", file=sys.stderr)
        return 2
    results.mkdir(parents=True, exist_ok=True)
    if args.summary:
        summary = summarize(results, labels)
        print_summary(summary)
        return 0

    videos = [
        folder / name
        for name in labels
        if (folder / name).suffix.lower() in VIDEO_SUFFIXES and (folder / name).is_file()
    ]
    missing = [name for name in labels if not (folder / name).is_file()]
    if missing:
        print(f"Нет файлов из разметки: {', '.join(missing[:10])}", file=sys.stderr)
    pending = [video for video in videos if not result_path(results, video).is_file()]
    if args.limit is not None:
        pending = pending[: args.limit]
    print(
        f"Роликов в разметке: {len(labels)}, готово: {len(videos) - len(pending)}, "
        f"в этом запуске: {len(pending)}.",
        file=sys.stderr,
    )

    config_dir = REPO_ROOT / "config"
    pipeline_config = load_pipeline_config(config_dir)
    ai_config = load_ai_config(config_dir)
    scoring_config = load_scoring_config(config_dir)
    try:
        deps = build_review_deps(ai_config)
    except ConfigurationError as exc:
        print(f"Сбой настройки: {exc}", file=sys.stderr)
        return 1
    video_model = deps.video_model
    asked = args.yes

    def confirm(estimate: CostEstimate) -> bool:
        nonlocal asked
        if asked:
            return True
        left = len(pending)
        print(
            f"Оценка: ≈ ${estimate.total_usd:.4f} за ролик, на {left} роликов ≈ "
            f"${estimate.total_usd * left:.2f} (при повторах Gemini до 3 раз больше).",
            file=sys.stderr,
        )
        asked = input("Продолжить? [y/N]: ").strip().lower() in {"y", "yes", "д", "да"}
        return asked

    failures = 0
    done = 0
    for index, video in enumerate(pending):
        if index:
            time.sleep(args.pause)
        print(f"[{index + 1}/{len(pending)}] {video.name}", file=sys.stderr)
        try:
            with tempfile.TemporaryDirectory(prefix="preflight-blind-") as workdir:
                report = run_review(
                    video,
                    Path(workdir),
                    deps=deps,
                    pipeline_config=pipeline_config,
                    ai_config=ai_config,
                    scoring_config=scoring_config,
                    language=args.language,
                    confirm=confirm,
                )
        except ReviewCancelled:
            print("Отменено: платные сервисы не вызывались.", file=sys.stderr)
            return 3
        except VideoValidationError as exc:
            # Ролик не подходит (длина, формат): запоминаем, чтобы не пробовать снова.
            print(f"  пропущен [{exc.code}]: {exc.message}", file=sys.stderr)
            result_path(results, video).write_text(
                json.dumps({"file": video.name, "error": exc.code}, ensure_ascii=False),
                encoding="utf-8",
            )
            continue
        except ServiceOverloadedError:
            if all_exhausted(video_model):
                print(
                    "Суточная квота Gemini кончилась у всех моделей. Готово в этом запуске: "
                    f"{done}. Запусти снова после сброса (полночь по Калифорнии, около 14:00 "
                    "по Бишкеку) — скрипт продолжит с места остановки.",
                    file=sys.stderr,
                )
                break
            print(
                f"  Gemini перегружен: жду {OVERLOAD_WAIT_SEC // 60} мин и пробую следующий.",
                file=sys.stderr,
            )
            failures += 1
            if failures >= MAX_FAILURES_IN_ROW:
                print("Подряд несколько сбоев — остановка, продолжи позже.", file=sys.stderr)
                break
            time.sleep(OVERLOAD_WAIT_SEC)
            continue
        except (ExternalServiceError, PipelineError) as exc:
            failures += 1
            detail = exc.describe() if isinstance(exc, ExternalServiceError) else str(exc)
            print(f"  сбой: {detail}", file=sys.stderr)
            if failures >= MAX_FAILURES_IN_ROW:
                print("Подряд несколько сбоев — остановка, продолжи позже.", file=sys.stderr)
                break
            continue
        failures = 0
        done += 1
        data = compact(report, video)
        result_path(results, video).write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"  балл {data['score']} ({data['model']})", file=sys.stderr)
        for name in getattr(video_model, "undeleted_files", []):
            print(f"  внимание: файл {name} не удалён из Gemini (Google удалит за 48 ч)")

    print_summary(summarize(results, labels))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nПрервано (Ctrl+C): готовые результаты сохранены, повторный запуск продолжит.")
        raise SystemExit(130) from None
    finally:
        dispose_engines()
