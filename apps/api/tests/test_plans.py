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
    source = (REPO_CONFIG_DIR / "plans.yaml").read_text(encoding="utf-8")
    without_pro = source.replace("  pro:", "  enterprise:")
    (tmp_path / "plans.yaml").write_text(without_pro, encoding="utf-8")

    with pytest.raises(ValidationError):
        load_plans(tmp_path)


def test_effective_upload_limit_is_capped_by_storage() -> None:
    upload = load_plans(REPO_CONFIG_DIR).upload

    assert upload.max_file_mb("review") == min(
        upload.review_max_file_mb, upload.storage_max_file_mb
    )
    assert upload.max_file_mb("clipping") <= upload.storage_max_file_mb
    assert upload.max_file_bytes("review") == upload.max_file_mb("review") * 1024 * 1024
