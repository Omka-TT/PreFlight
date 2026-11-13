from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.plans import PLAN_NAMES, load_plans

REPO_CONFIG_DIR = Path(__file__).resolve().parents[3] / "config"


def test_repo_plans_file_is_valid() -> None:
    config = load_plans(REPO_CONFIG_DIR)

    assert set(config.plans) == set(PLAN_NAMES)
    assert config.limits_for("free").watermark is True
    assert config.limits_for("pro").minutes_per_month == 300


def test_unknown_plan_falls_back_to_free() -> None:
    config = load_plans(REPO_CONFIG_DIR)

    assert config.limits_for("enterprise") == config.limits_for("free")


def test_missing_plan_is_an_error(tmp_path: Path) -> None:
    (tmp_path / "plans.yaml").write_text("plans: {}\n", encoding="utf-8")

    with pytest.raises(ValidationError):
        load_plans(tmp_path)
