"""Переключатель разработки LIMITS_DISABLED (DEV_NO_LIMITS): только при APP_ENV=development."""

import pytest

from app.core.config import ConfigurationError, Settings, get_settings


def _settings(**values: object) -> Settings:
    return Settings(_env_file=None, **values)  # type: ignore[arg-type]


def test_switch_is_off_by_default() -> None:
    assert _settings().limits_disabled is False


@pytest.mark.parametrize("env", ["production", "test"])
def test_switch_outside_development_stops_startup(env: str) -> None:
    settings = _settings(app_env=env, limits_disabled=True)

    with pytest.raises(ConfigurationError, match="только при APP_ENV=development"):
        settings.check_limits_switch()


def test_switch_works_in_development() -> None:
    _settings(app_env="development", limits_disabled=True).check_limits_switch()


@pytest.mark.parametrize("name", ["LIMITS_DISABLED", "DEV_NO_LIMITS"])
def test_both_variable_names_turn_it_on(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LIMITS_DISABLED", raising=False)
    monkeypatch.delenv("DEV_NO_LIMITS", raising=False)
    monkeypatch.setenv(name, "1")

    assert Settings(_env_file=None).limits_disabled is True


def test_api_and_worker_refuse_to_start_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.main import create_app
    from app.worker import build_worker

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("LIMITS_DISABLED", "true")
    get_settings.cache_clear()

    with pytest.raises(ConfigurationError):
        create_app()
    get_settings.cache_clear()
    with pytest.raises(ConfigurationError):
        build_worker()
