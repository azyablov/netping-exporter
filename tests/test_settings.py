"""Tests for environment-driven ``Settings``."""

import dataclasses

import pytest

from netping_exporter import __app_name__
from netping_exporter.settings import Settings


def test_defaults() -> None:
    s = Settings()
    assert s.app_name == __app_name__
    assert s.environment == "dev"
    assert s.debug is False
    assert s.log_level == "INFO"
    assert s.host == "127.0.0.1"
    assert s.port == 80
    assert s.timeout == 10.0
    assert s.poll_interval == 90.0
    assert s.prometheus_port == 9090
    assert s.livez_max_update_age_seconds == 900.0
    assert s.livez_unhealthy_seconds == 600.0
    assert s.status_ratio_threshold == 0.60


def test_env_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NPE_APP_NAME", "custom")
    monkeypatch.setenv("NPE_ENVIRONMENT", "prod")
    monkeypatch.setenv("NPE_DEBUG", "yes")
    monkeypatch.setenv("NPE_LOG_LEVEL", " debug ")
    monkeypatch.setenv("NPE_HOST", "10.0.0.1")
    monkeypatch.setenv("NPE_PORT", " 8081 ")
    monkeypatch.setenv("NPE_TIMEOUT", "2.5")
    monkeypatch.setenv("NPE_POLL_INTERVAL", "30")
    monkeypatch.setenv("NPE_PROMETHEUS_PORT", "9100")
    monkeypatch.setenv("NPE_LIVEZ_MAX_UPDATE_AGE_SECONDS", "120")
    monkeypatch.setenv("NPE_LIVEZ_UNHEALTHY_SECONDS", "60")
    monkeypatch.setenv("NPE_STATUS_RATIO_THRESHOLD", "0.5")

    s = Settings()

    assert s.app_name == "custom"
    assert s.environment == "prod"
    assert s.debug is True
    assert s.log_level == "DEBUG"
    assert s.host == "10.0.0.1"
    assert s.port == 8081
    assert s.timeout == 2.5
    assert s.poll_interval == 30.0
    assert s.prometheus_port == 9100
    assert s.livez_max_update_age_seconds == 120.0
    assert s.livez_unhealthy_seconds == 60.0
    assert s.status_ratio_threshold == 0.5


@pytest.mark.parametrize("raw", ["1", "true", "TRUE", " Yes ", "on"])
def test_env_bool_true(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    monkeypatch.setenv("NPE_DEBUG", raw)
    assert Settings().debug is True


@pytest.mark.parametrize("raw", ["0", "false", "False", " no ", "off"])
def test_env_bool_false(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    monkeypatch.setenv("NPE_DEBUG", raw)
    assert Settings().debug is False


def test_env_bool_invalid(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NPE_DEBUG", "maybe")
    with pytest.raises(ValueError, match="NPE_DEBUG"):
        Settings()


def test_env_int_invalid(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NPE_PORT", "eighty")
    with pytest.raises(ValueError, match="Invalid integer value for NPE_PORT"):
        Settings()


def test_env_float_invalid(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NPE_TIMEOUT", "fast")
    with pytest.raises(ValueError, match="Invalid float value for NPE_TIMEOUT"):
        Settings()


def test_env_log_level_invalid(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NPE_LOG_LEVEL", "verbose")
    with pytest.raises(ValueError, match="Invalid log level for NPE_LOG_LEVEL"):
        Settings()


def test_kwarg_log_level_normalised() -> None:
    assert Settings(log_level=" warning ").log_level == "WARNING"  # type: ignore[arg-type]


def test_kwarg_log_level_invalid() -> None:
    with pytest.raises(ValueError, match="Invalid log_level"):
        Settings(log_level="nope")  # type: ignore[arg-type]


@pytest.mark.parametrize("value", [0.0, -1.0])
def test_livez_max_update_age_must_be_positive(value: float) -> None:
    with pytest.raises(ValueError, match="livez_max_update_age_seconds"):
        Settings(livez_max_update_age_seconds=value)


@pytest.mark.parametrize("value", [0.0, -1.0])
def test_livez_unhealthy_seconds_must_be_positive(value: float) -> None:
    with pytest.raises(ValueError, match="livez_unhealthy_seconds"):
        Settings(livez_unhealthy_seconds=value)


@pytest.mark.parametrize("value", [-0.1, 1.0, 1.5])
def test_status_ratio_threshold_out_of_range(value: float) -> None:
    with pytest.raises(ValueError, match="status_ratio_threshold"):
        Settings(status_ratio_threshold=value)


@pytest.mark.parametrize("value", [0.0, 0.99])
def test_status_ratio_threshold_in_range(value: float) -> None:
    assert Settings(status_ratio_threshold=value).status_ratio_threshold == value


def test_settings_are_frozen() -> None:
    s = Settings()
    with pytest.raises(dataclasses.FrozenInstanceError):
        s.host = "other"  # type: ignore[misc]
