"""Shared fixtures for the netping-exporter test suite."""

import os
from collections.abc import Iterator

import dotenv

# ``netping_exporter.__main__`` calls ``load_dotenv()`` at import time, which would pull the
# developer's local ``.env`` (real device IP and credentials) into the test process. Replace it
# with a no-op *before* any ``netping_exporter`` module is imported.
dotenv.load_dotenv = lambda *args, **kwargs: False  # type: ignore[assignment]

import pytest  # noqa: E402
from prometheus_client import CollectorRegistry, Gauge  # noqa: E402

from netping_exporter.counters import COUNTERS_MAP, PollStatus, SensorPollRecord  # noqa: E402
from netping_exporter.prom import get_prom_metric_name  # noqa: E402
from netping_exporter.settings import Settings  # noqa: E402

ISOLATED_ENV_VARS = ("NETPING_USER", "NETPING_PASSWORD")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove every exporter-related environment variable for test isolation."""
    for key in list(os.environ):
        if key.startswith("NPE_") or key in ISOLATED_ENV_VARS:
            monkeypatch.delenv(key, raising=False)


@pytest.fixture
def cfg() -> Settings:
    """Settings pointing at a fake NetPing host with short timings."""
    return Settings(host="netping.test", port=8080, timeout=1.0, poll_interval=0.05)


@pytest.fixture
def poll_statuses() -> list[SensorPollRecord]:
    """One NOTSTARTED poll record per configured counter."""
    return [
        {"name": name, "status": PollStatus.NOTSTARTED, "last_success_ts": 0.0}
        for name, _, _, _ in COUNTERS_MAP
    ]


@pytest.fixture
def registry() -> CollectorRegistry:
    """A fresh, isolated Prometheus registry."""
    return CollectorRegistry()


@pytest.fixture
def gauges(registry: CollectorRegistry) -> dict[str, Gauge]:
    """Per-sensor gauges registered in an isolated registry (avoids duplicate timeseries)."""
    return {
        get_prom_metric_name(name, unit): Gauge(
            get_prom_metric_name(name, unit), f"{name} ({unit})", registry=registry
        )
        for name, _, _, unit in COUNTERS_MAP
    }


@pytest.fixture
def restore_root_logger() -> Iterator[None]:
    """Restore root logger handlers and level after tests that reconfigure logging."""
    import logging

    root = logging.getLogger()
    handlers = root.handlers[:]
    level = root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)
