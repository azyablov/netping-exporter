"""Tests for ``fetch_netping_sensor`` using respx-mocked HTTP."""

import base64
import logging

import httpx
import pytest
import respx

from netping_exporter.__main__ import NetPingError, fetch_netping_sensor
from netping_exporter.counters import PollStatus, SensorPollRecord, SensorURIPathType
from netping_exporter.settings import Settings

IO_URL = "http://netping.test:8080/io.cgi?io1"
MAIN_LOGGER = "netping_exporter.__main__"


def _record(ts: float = 0.0) -> SensorPollRecord:
    return {"name": "Lock Container 1", "status": PollStatus.NOTSTARTED, "last_success_ts": ts}


def _route(respx_mock: respx.MockRouter) -> respx.Route:
    return respx_mock.route(method="GET", host="netping.test", port=8080, path="/io.cgi")


def _basic(user: str, password: str) -> str:
    return "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()


async def test_success_updates_status_and_returns_metric(
    cfg: Settings, respx_mock: respx.MockRouter, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("NETPING_USER", "operator")
    monkeypatch.setenv("NETPING_PASSWORD", "s3cret")
    route = _route(respx_mock).mock(
        return_value=httpx.Response(200, text="io_result('ok', -1, 1, 339);")
    )
    record = _record()

    name, response = await fetch_netping_sensor(
        cfg, record, "Lock Container 1", SensorURIPathType.IO, 1, "lock"
    )

    assert name == "npe_lock_container_1_lock"
    assert response.text == "io_result('ok', -1, 1, 339);"
    assert record["status"] == PollStatus.OK
    assert record["last_success_ts"] > 0.0

    request = route.calls.last.request
    assert str(request.url) == IO_URL
    assert request.headers["Authorization"] == _basic("operator", "s3cret")
    assert request.headers["Connection"] == "close"


async def test_default_credentials(cfg: Settings, respx_mock: respx.MockRouter) -> None:
    route = _route(respx_mock).mock(return_value=httpx.Response(200, text=""))
    await fetch_netping_sensor(cfg, _record(), "s", SensorURIPathType.IO, 1, "lock")
    assert route.calls.last.request.headers["Authorization"] == _basic("admin", "password")


@pytest.mark.parametrize(
    ("side_effect", "message"),
    [
        (httpx.ReadTimeout, "Timeout fetching"),
        (httpx.ConnectError, "Network error fetching"),
        (httpx.RemoteProtocolError, "Protocol error fetching"),
        (httpx.DecodingError, "Request error fetching"),
        (httpx.InvalidURL("bad url"), "Invalid URL for"),
    ],
)
async def test_transport_errors_raise_netping_error(
    cfg: Settings,
    respx_mock: respx.MockRouter,
    side_effect: type[Exception] | Exception,
    message: str,
) -> None:
    _route(respx_mock).mock(side_effect=side_effect)
    record = _record(ts=123.0)

    with pytest.raises(NetPingError, match=message):
        await fetch_netping_sensor(cfg, record, "s", SensorURIPathType.IO, 1, "lock")

    assert record["status"] == PollStatus.NOK
    assert record["last_success_ts"] == 123.0  # previous success timestamp preserved


async def test_http_error_status(
    cfg: Settings, respx_mock: respx.MockRouter, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.ERROR, logger=MAIN_LOGGER)
    _route(respx_mock).mock(return_value=httpx.Response(500))
    record = _record(ts=5.0)

    with pytest.raises(NetPingError, match="HTTP 500"):
        await fetch_netping_sensor(cfg, record, "s", SensorURIPathType.IO, 1, "lock")

    assert record["status"] == PollStatus.NOK
    assert record["last_success_ts"] == 5.0
    assert "HTTP 500 error fetching" in caplog.text


@pytest.mark.parametrize("status", [401, 403])
async def test_auth_failure_logged(
    cfg: Settings,
    respx_mock: respx.MockRouter,
    caplog: pytest.LogCaptureFixture,
    status: int,
) -> None:
    caplog.set_level(logging.ERROR, logger=MAIN_LOGGER)
    _route(respx_mock).mock(return_value=httpx.Response(status))
    record = _record()

    with pytest.raises(NetPingError, match=f"HTTP {status}"):
        await fetch_netping_sensor(cfg, record, "s", SensorURIPathType.IO, 1, "lock")

    assert record["status"] == PollStatus.NOK
    assert "Authentication/authorization failed" in caplog.text


async def test_unexpected_error_is_reraised(cfg: Settings, respx_mock: respx.MockRouter) -> None:
    _route(respx_mock).mock(side_effect=RuntimeError("boom"))
    record = _record()

    with pytest.raises(RuntimeError, match="boom"):
        await fetch_netping_sensor(cfg, record, "s", SensorURIPathType.IO, 1, "lock")

    assert record["status"] == PollStatus.NOK
