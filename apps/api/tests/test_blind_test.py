"""Слепой тест (scripts/blind_test.py): разметка, итоги и продолжение — без платных вызовов."""

import importlib
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
blind = importlib.import_module("blind_test")


def _folder(tmp_path: Path) -> Path:
    (tmp_path / "labels.csv").write_text(
        "file;platform;label;views;author_median_views\n"
        "a.mp4;TikTok;hit;250000;10000\n"
        "b.mp4;tiktok;провал;900;10000\n"
        "c.mp4;instagram;залёт;50000;5000\n"
        "d.mp4;instagram;flop;1000;5000\n",
        encoding="utf-8",
    )
    results = tmp_path / "results"
    results.mkdir()
    for name, score in (("a.mp4", 80), ("b.mp4", 40), ("c.mp4", 55), ("d.mp4", 60)):
        (results / f"{name}.json").write_text(
            json.dumps({"file": name, "score": score, "criteria": {"hook": score}}),
            encoding="utf-8",
        )
    return tmp_path


def test_labels_accept_russian_words_and_semicolons(tmp_path: Path) -> None:
    labels = blind.read_labels(_folder(tmp_path) / "labels.csv")

    assert [label.hit for label in labels.values()] == [True, False, True, False]
    assert labels["a.mp4"].platform == "tiktok" and labels["a.mp4"].author_median == 10000


def test_wrong_label_is_reported(tmp_path: Path) -> None:
    path = tmp_path / "labels.csv"
    path.write_text("file,label\na.mp4,может\n", encoding="utf-8")

    with pytest.raises(ValueError, match="hit/flop"):
        blind.read_labels(path)


def test_summary_per_platform_and_auc(tmp_path: Path) -> None:
    folder = _folder(tmp_path)
    summary = blind.summarize(folder / "results", blind.read_labels(folder / "labels.csv"))

    assert summary["checked"] == 4
    assert summary["groups"]["tiktok"]["auc"] == 1.0
    assert summary["groups"]["instagram"]["auc"] == 0.0
    # Залёты 80 и 55, провалы 40 и 60: залёт выше в 3 парах из 4.
    assert summary["groups"]["все"]["auc"] == 0.75
    assert summary["groups"]["все"]["spearman_score_vs_views_ratio"] is not None


def test_auc_counts_ties_as_half() -> None:
    assert blind.auc([50.0], [50.0]) == 0.5
    assert blind.auc([], [1.0]) is None


def test_summary_only_mode_runs_without_models(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = _folder(tmp_path)
    sys.argv = ["blind_test.py", str(folder), "--summary"]

    assert blind.main() == 0
    assert "AUC" in capsys.readouterr().out
