"""Tests for the Starlette lifespan that owns the background polling task."""

import asyncio
import dataclasses
import logging
from unittest.mock import Mock

import pytest
from prometheus_client import Gauge
from starlette.applications import Starlette

import netping_exporter.__main__ as main_mod
from netping_exporter.__main__ import create_lifespan
from netping_exporter.counters import COUNTERS_MAP, PollStatus, SensorPollRecord
from netping_exporter.settings import Settings

MAIN_LOGGER = "netping_exporter.__main__"


async def _yield_to_loop(times: int = 5) -> None:
    for _ in range(times):
        await asyncio.sleep(0)


async def test_startup_populates_state_and_shuts_down_cleanly(
    cfg: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, object] = {}

    async def fake_loop(
        cfg: Settings,
        gauges: dict[str, Gauge],
        poll_statuses: list[SensorPollRecord],
        stop_event: asyncio.Event,
    ) -> None:
        seen["poll_statuses"] = poll_statuses
        await stop_event.wait()

    monkeypatch.setattr(main_mod, "poll_netping_loop", fake_loop)
    on_fatal = Mock()
    app = Starlette()

    async with create_lifespan(cfg, {}, on_fatal_error=on_fatal)(app):
        await _yield_to_loop()
        assert app.state.cfg is cfg
        assert isinstance(app.state.stop_event, asyncio.Event)
        assert not app.state.stop_event.is_set()
        assert app.state.started_at > 0.0
        assert app.state.fatal_error is None
        statuses = app.state.poll_statuses
        assert seen["poll_statuses"] is statuses
        assert [r["name"] for r in statuses] == [name for name, _, _, _ in COUNTERS_MAP]
        assert all(r["status"] == PollStatus.NOTSTARTED for r in statuses)
        assert all(r["last_success_ts"] == 0.0 for r in statuses)

    assert app.state.stop_event.is_set()
    assert app.state.fatal_error is None
    on_fatal.assert_not_called()


async def test_fatal_poll_error_triggers_callback(
    cfg: Settings, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.CRITICAL, logger=MAIN_LOGGER)
    boom = RuntimeError("poll crashed")

    async def failing_loop(*args: object) -> None:
        raise boom

    monkeypatch.setattr(main_mod, "poll_netping_loop", failing_loop)
    on_fatal = Mock()
    app = Starlette()

    async with create_lifespan(cfg, {}, on_fatal_error=on_fatal)(app):
        await _yield_to_loop()
        on_fatal.assert_called_once_with()
        assert app.state.fatal_error is boom
        assert "Polling task terminated with unexpected error" in caplog.text

    assert app.state.fatal_error is boom


async def test_fatal_poll_error_without_callback(
    cfg: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def failing_loop(*args: object) -> None:
        raise RuntimeError("poll crashed")

    monkeypatch.setattr(main_mod, "poll_netping_loop", failing_loop)
    app = Starlette()

    async with create_lifespan(cfg, {})(app):
        await _yield_to_loop()
        assert isinstance(app.state.fatal_error, RuntimeError)


async def test_hanging_poll_task_is_cancelled_on_shutdown(
    cfg: Settings, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING, logger=MAIN_LOGGER)
    cancelled = asyncio.Event()

    async def hanging_loop(*args: object) -> None:
        try:
            await asyncio.Event().wait()  # ignores stop_event
        except asyncio.CancelledError:
            cancelled.set()
            raise

    monkeypatch.setattr(main_mod, "poll_netping_loop", hanging_loop)
    # Shutdown waits ``cfg.timeout + 2.0`` seconds; make that 0.01s to keep the test fast.
    fast_cfg = dataclasses.replace(cfg, timeout=-1.99)
    on_fatal = Mock()
    app = Starlette()

    async with create_lifespan(fast_cfg, {}, on_fatal_error=on_fatal)(app):
        await _yield_to_loop()

    assert cancelled.is_set()
    assert "did not stop within timeout" in caplog.text
    assert app.state.fatal_error is None
    on_fatal.assert_not_called()
