"""Configuration management using standard library dataclasses and environment variables."""

from dataclasses import dataclass, field
import os
from typing import Literal, cast

from netping_exporter import __app_name__

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
VALID_LOG_LEVELS: set[str] = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
ENV_PREFIX = "NPE_"


def _env_str(name: str, default: str) -> str:
    """Read a string setting from environment variable with NPE_ prefix."""
    return os.environ.get(f"{ENV_PREFIX}{name}", default)


def _env_bool(name: str, default: bool) -> bool:
    """Read a boolean setting from environment variable with NPE_ prefix."""
    raw = os.environ.get(f"{ENV_PREFIX}{name}")
    if raw is None:
        return default
    normalized = raw.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(
        f"Invalid boolean value for {ENV_PREFIX}{name}: {raw!r}. "
        "Expected one of: 1, true, yes, on, 0, false, no, off."
    )


def _env_int(name: str, default: int) -> int:
    """Read an integer setting from environment variable with NPE_ prefix."""
    raw = os.environ.get(f"{ENV_PREFIX}{name}")
    if raw is None:
        return default
    try:
        return int(raw.strip())
    except ValueError as exc:
        raise ValueError(f"Invalid integer value for {ENV_PREFIX}{name}: {raw!r}") from exc


def _env_float(name: str, default: float) -> float:
    """Read a float setting from environment variable with NPE_ prefix."""
    raw = os.environ.get(f"{ENV_PREFIX}{name}")
    if raw is None:
        return default
    try:
        return float(raw.strip())
    except ValueError as exc:
        raise ValueError(f"Invalid float value for {ENV_PREFIX}{name}: {raw!r}") from exc


def _env_log_level(name: str, default: LogLevel = "INFO") -> LogLevel:
    """Read and validate a LogLevel setting from environment variable with DTK_ prefix."""
    raw = os.environ.get(f"{ENV_PREFIX}{name}")
    level = default if raw is None else raw.strip().upper()
    if level not in VALID_LOG_LEVELS:
        raise ValueError(
            f"Invalid log level for {ENV_PREFIX}{name}: {raw!r}. "
            f"Must be one of {sorted(VALID_LOG_LEVELS)}."
        )
    return cast(LogLevel, level)


@dataclass(slots=True, frozen=True)
class Settings:
    """Application settings loaded from environment variables (prefix ``NPE_``).

    Priority order (highest to lowest):
        1. Constructor keyword arguments (CLI overrides)
        2. Environment variables (prefix ``NPE_``)
        3. Field defaults
    """

    # Core application & logging fields
    app_name: str = field(default_factory=lambda: _env_str("APP_NAME", __app_name__))
    environment: str = field(default_factory=lambda: _env_str("ENVIRONMENT", "dev"))
    debug: bool = field(default_factory=lambda: _env_bool("DEBUG", False))
    log_level: LogLevel = field(default_factory=lambda: _env_log_level("LOG_LEVEL", "INFO"))

    # NetPing connection fields
    host: str = field(default_factory=lambda: _env_str("HOST", "127.0.0.1"))
    port: int = field(default_factory=lambda: _env_int("PORT", 80))
    timeout: float = field(default_factory=lambda: _env_float("TIMEOUT", 10.0))
    poll_interval: float = field(default_factory=lambda: _env_float("POLL_INTERVAL", 90.0))

    # Prometheus metrics & HTTP probe server fields
    prometheus_port: int = field(default_factory=lambda: _env_int("PROMETHEUS_PORT", 9090))
    livez_max_update_age_seconds: float = field(
        default_factory=lambda: _env_float("LIVEZ_MAX_UPDATE_AGE_SECONDS", 15 * 60.0)
    )
    livez_unhealthy_seconds: float = field(
        default_factory=lambda: _env_float("LIVEZ_UNHEALTHY_SECONDS", 10 * 60.0)
    )
    status_ratio_threshold: float = field(
        default_factory=lambda: _env_float("STATUS_RATIO_THRESHOLD", 0.60)
    )

    def __post_init__(self) -> None:
        """Validate field values when passed directly via constructor kwargs."""
        level = self.log_level.strip().upper()
        if level not in VALID_LOG_LEVELS:
            raise ValueError(
                f"Invalid log_level: {self.log_level!r}. "
                f"Must be one of {sorted(VALID_LOG_LEVELS)}."
            )
        object.__setattr__(self, "log_level", cast(LogLevel, level))

        if self.livez_max_update_age_seconds <= 0:
            raise ValueError(
                f"livez_max_update_age_seconds must be > 0, got {self.livez_max_update_age_seconds}"
            )
        if self.livez_unhealthy_seconds <= 0:
            raise ValueError(
                f"livez_unhealthy_seconds must be > 0, got {self.livez_unhealthy_seconds}"
            )
        if not (0.0 <= self.status_ratio_threshold < 1.0):
            raise ValueError(
                "status_ratio_threshold must be in [0.0, 1.0), "
                f"got {self.status_ratio_threshold}"
            )


settings = Settings()
