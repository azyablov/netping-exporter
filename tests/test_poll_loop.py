"""Tests for ``poll_netping_loop`` (response parsing, gauges, lifecycle)."""

import asyncio
import dataclasses
import logging

import httpx
import pytest
from prometheus_client import REGISTRY, CollectorRegistry, Gauge

import netping_exporter.__main__ as main_mod
from netping_exporter.__main__ import NetPingError, poll_netping_loop
from netping_exporter.counters import COUNTERS_MAP, PollStatus, SensorPollRecord
from netping_exporter.prom import get_prom_metric_name
from netping_exporter.settings import Settings

MAIN_LOGGER = "netping_exporter.__main__"

Effect = str | BaseException


def install_fake_fetch(
    monkeypatch: pytest.MonkeyPatch,
    stop_event: asyncio.Event,
    effects: dict[str, Effect],
    *,
    stop_after_first: bool = True,
) -> list[str]:
    """Replace ``fetch_netping_sensor``; sensors not in ``effects`` fail with NetPingError.

    A string effect is returned as the HTTP body; an exception effect is raised.
    Returns the list of sensor names fetched (in call order).
    """
    calls: list[str] = []

    async def fake_fetch(
        cfg: Settings,
        poll_status: SensorPollRecord,
        name: str,
        p_type: object,
        id: int,
        unit: str,
    ) -> tuple[str, httpx.Response]:
        calls.append(name)
        if stop_after_first:
            stop_event.set()
        effect = effects.get(name, NetPingError("down"))
        if isinstance(effect, BaseException):
            poll_status["status"] = PollStatus.NOK
            raise effect
        poll_status["status"] = PollStatus.OK
        return get_prom_metric_name(name, unit), httpx.Response(200, text=effect)

    monkeypatch.setattr(main_mod, "fetch_netping_sensor", fake_fetch)
    return calls


def up_value() -> float | None:
    return REGISTRY.get_sample_value("npe_up")


async def run_once(
    cfg: Settings,
    gauges: dict[str, Gauge],
    poll_statuses: list[SensorPollRecord],
    stop_event: asyncio.Event,
) -> None:
    await asyncio.wait_for(poll_netping_loop(cfg, gauges, poll_statuses, stop_event), 5.0)


async def test_parses_io_thermo_relhum_values(
    cfg: Settings,
    gauges: dict[str, Gauge],
    registry: CollectorRegistry,
    poll_statuses: list[SensorPollRecord],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stop = asyncio.Event()
    install_fake_fetch(
        monkeypatch,
        stop,
        {
            "Lock Container 1": "io_result('ok', -1, 1, 339);",
            "Temperature 2": "thermo_result('ok', -5, 2);",
            "Rel Humidity 1": "relhum_result( 'ok', 45, 22, 1 );",
        },
    )

    await run_once(cfg, gauges, poll_statuses, stop)

    # io -> second value, thermo / relhum -> first value
    assert registry.get_sample_value("npe_lock_container_1_lock") == 1.0
    assert registry.get_sample_value("npe_temperature_2_celsius") == -5.0
    assert registry.get_sample_value("npe_rel_humidity_1_percent") == 45.0
    # failed sensors are left untouched
    assert registry.get_sample_value("npe_phase1_3_ph") == 0.0
    assert up_value() == 1.0


async def test_up_gauge_zero_when_all_fail(
    cfg: Settings,
    gauges: dict[str, Gauge],
    poll_statuses: list[SensorPollRecord],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    main_mod.UP_GAUGE.set(1)
    stop = asyncio.Event()
    calls = install_fake_fetch(monkeypatch, stop, {})

    await run_once(cfg, gauges, poll_statuses, stop)

    assert up_value() == 0.0
    assert calls == [name for name, _, _, _ in COUNTERS_MAP]


@pytest.mark.parametrize(
    ("body", "log_fragment"),
    [
        ("thermo_result('error');", "NetPing internal error"),
        ("<html>garbage</html>", "Unexpected response"),
        ("thermo_result('ok');", "Missing OR unexpected value"),
    ],
)
async def test_bad_bodies_leave_gauge_unchanged(
    cfg: Settings,
    gauges: dict[str, Gauge],
    registry: CollectorRegistry,
    poll_statuses: list[SensorPollRecord],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    body: str,
    log_fragment: str,
) -> None:
    caplog.set_level(logging.WARNING, logger=MAIN_LOGGER)
    gauges["npe_temperature_2_celsius"].set(21.0)
    stop = asyncio.Event()
    install_fake_fetch(monkeypatch, stop, {"Temperature 2": body})

    await run_once(cfg, gauges, poll_statuses, stop)

    assert registry.get_sample_value("npe_temperature_2_celsius") == 21.0
    assert log_fragment in caplog.text
    # A valid HTTP response (even with bad content) still marks the device up.
    assert up_value() == 1.0


async def test_io_missing_second_value(
    cfg: Settings,
    gauges: dict[str, Gauge],
    registry: CollectorRegistry,
    poll_statuses: list[SensorPollRecord],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.ERROR, logger=MAIN_LOGGER)
    stop = asyncio.Event()
    install_fake_fetch(monkeypatch, stop, {"Lock Container 1": "io_result('ok', 1);"})

    await run_once(cfg, gauges, poll_statuses, stop)

    assert registry.get_sample_value("npe_lock_container_1_lock") == 0.0
    assert "Missing OR unexpected value" in caplog.text


async def test_unknown_gauge_is_logged(
    cfg: Settings,
    poll_statuses: list[SensorPollRecord],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.ERROR, logger=MAIN_LOGGER)
    stop = asyncio.Event()
    install_fake_fetch(monkeypatch, stop, {"Temperature 2": "thermo_result('ok', 20, 2);"})

    await run_once(cfg, {}, poll_statuses, stop)

    assert "Failed to update gauge npe_temperature_2_celsius" in caplog.text


async def test_unexpected_task_exception_is_logged(
    cfg: Settings,
    gauges: dict[str, Gauge],
    poll_statuses: list[SensorPollRecord],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.ERROR, logger=MAIN_LOGGER)
    stop = asyncio.Event()
    install_fake_fetch(monkeypatch, stop, {"Temperature 2": RuntimeError("kaboom")})

    await run_once(cfg, gauges, poll_statuses, stop)

    assert "Unexpected error fetching sensor: kaboom" in caplog.text
    assert up_value() == 0.0


async def test_cancelled_sensor_task_exits_loop(
    cfg: Settings,
    gauges: dict[str, Gauge],
    poll_statuses: list[SensorPollRecord],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stop = asyncio.Event()
    calls = install_fake_fetch(
        monkeypatch,
        stop,
        {"Temperature 2": asyncio.CancelledError()},
        stop_after_first=False,
    )

    # Without the CancelledError branch this would loop forever (stop is never set).
    await run_once(cfg, gauges, poll_statuses, stop)

    assert len(calls) == len(COUNTERS_MAP)


async def test_length_mismatch_raises_value_error(
    cfg: Settings,
    gauges: dict[str, Gauge],
    poll_statuses: list[SensorPollRecord],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.CRITICAL, logger=MAIN_LOGGER)
    stop = asyncio.Event()
    calls = install_fake_fetch(monkeypatch, stop, {})

    with pytest.raises(ValueError):
        await run_once(cfg, gauges, poll_statuses[:-1], stop)

    # Tasks created before the mismatch was detected are cancelled before they run.
    assert calls == []
    assert "length mismatch" in caplog.text


async def test_cancelling_loop_returns_cleanly(
    cfg: Settings,
    gauges: dict[str, Gauge],
    poll_statuses: list[SensorPollRecord],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = asyncio.Event()

    async def hanging_fetch(*args: object) -> tuple[str, httpx.Response]:
        started.set()
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    monkeypatch.setattr(main_mod, "fetch_netping_sensor", hanging_fetch)
    task = asyncio.create_task(poll_netping_loop(cfg, gauges, poll_statuses, asyncio.Event()))
    await asyncio.wait_for(started.wait(), 1.0)

    task.cancel()
    result = await asyncio.wait_for(task, 1.0)

    assert result is None


async def test_stop_event_interrupts_wait(
    cfg: Settings,
    gauges: dict[str, Gauge],
    poll_statuses: list[SensorPollRecord],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    slow_cfg = dataclasses.replace(cfg, poll_interval=60.0)
    stop = asyncio.Event()
    calls = install_fake_fetch(monkeypatch, stop, {}, stop_after_first=False)

    task = asyncio.create_task(poll_netping_loop(slow_cfg, gauges, poll_statuses, stop))
    while len(calls) < len(COUNTERS_MAP):
        await asyncio.sleep(0.01)
    stop.set()
    await asyncio.wait_for(task, 1.0)

    # Exactly one poll round despite a 60s interval: the wait was interrupted by stop.
    assert len(calls) == len(COUNTERS_MAP)
