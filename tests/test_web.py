"""ASGI endpoint tests for ``/livez``, ``/readyz``, ``/metrics`` and the 500 handler."""

import logging
from collections.abc import AsyncIterator

import httpx
import pytest
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from netping_exporter.counters import PollStatus, SensorPollRecord
from netping_exporter.settings import Settings
from netping_exporter.web import create_app

WEB_LOGGER = "netping_exporter.web"
NAMES = [f"sensor{i}" for i in range(7)]
FAKE_NOW = 10_000.0


def make_records(specs: list[tuple[PollStatus, float]]) -> list[SensorPollRecord]:
    """Build poll records from ``(status, last_success_ts)`` pairs."""
    return [
        {"name": NAMES[i], "status": status, "last_success_ts": ts}
        for i, (status, ts) in enumerate(specs)
    ]


@pytest.fixture
def now(monkeypatch: pytest.MonkeyPatch) -> float:
    """Pin ``time.monotonic`` in ``web`` so ``now - 1000`` stays positive on fresh CI VMs."""
    monkeypatch.setattr("netping_exporter.web.time.monotonic", lambda: FAKE_NOW)
    return FAKE_NOW


@pytest.fixture
def app(now: float) -> Starlette:
    application = create_app()
    application.state.cfg = Settings()  # defaults: 900s / 600s / 0.60
    application.state.started_at = now
    application.state.poll_statuses = []
    return application


@pytest.fixture
async def client(app: Starlette) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


# ---------------------------------------------------------------- /readyz


async def test_readyz_no_counters(client: httpx.AsyncClient) -> None:
    resp = await client.get("/readyz")
    assert resp.status_code == 503
    assert resp.json() == {"status": "not_ready", "ok_count": 0, "total": 0}
    assert resp.headers["cache-control"] == "no-store"


async def test_readyz_below_threshold(app: Starlette, client: httpx.AsyncClient) -> None:
    # 4/7 = 0.571 <= 0.60
    app.state.poll_statuses = make_records([(PollStatus.OK, 1.0)] * 4 + [(PollStatus.NOK, 0.0)] * 3)
    resp = await client.get("/readyz")
    assert resp.status_code == 503
    assert resp.json() == {"status": "not_ready", "ok_count": 4, "total": 7}


async def test_readyz_above_threshold(app: Starlette, client: httpx.AsyncClient) -> None:
    # 5/7 = 0.714 > 0.60
    app.state.poll_statuses = make_records(
        [(PollStatus.OK, 1.0)] * 5 + [(PollStatus.NOTSTARTED, 0.0)] * 2
    )
    resp = await client.get("/readyz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ready", "ok_count": 5, "total": 7}
    assert resp.headers["cache-control"] == "no-store"


# ---------------------------------------------------------------- /livez


async def test_livez_no_counters(client: httpx.AsyncClient) -> None:
    resp = await client.get("/livez")
    assert resp.status_code == 500
    assert resp.json() == {"status": "unhealthy", "reason": "no_counters_configured"}
    assert resp.headers["cache-control"] == "no-store"


async def test_livez_healthy(app: Starlette, client: httpx.AsyncClient, now: float) -> None:
    app.state.poll_statuses = make_records([(PollStatus.OK, now - 10)] * 7)
    resp = await client.get("/livez")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "total": 7}
    assert resp.headers["cache-control"] == "no-store"


async def test_livez_stale_counter(app: Starlette, client: httpx.AsyncClient, now: float) -> None:
    app.state.poll_statuses = make_records(
        [(PollStatus.OK, now - 1000)] + [(PollStatus.OK, now - 10)] * 6
    )
    resp = await client.get("/livez")
    assert resp.status_code == 500
    body = resp.json()
    assert body["reason"] == "counters_not_updated_in_window"
    assert body["stale_counters"] == ["sensor0"]
    assert body["total"] == 7


async def test_livez_unhealthy_ratio_exceeded(
    app: Starlette, client: httpx.AsyncClient, now: float
) -> None:
    # Started 700s ago: never-polled counters exceed 600s unhealthy window but not 900s stale.
    app.state.started_at = now - 700
    app.state.poll_statuses = make_records(
        [(PollStatus.NOTSTARTED, 0.0)] * 3
        + [(PollStatus.NOK, 0.0)] * 2
        + [(PollStatus.OK, now - 10)] * 2
    )
    resp = await client.get("/livez")
    assert resp.status_code == 500
    body = resp.json()
    assert body["reason"] == "unhealthy_counters_threshold_exceeded"
    assert body["stale_counters"] == []
    assert body["unhealthy_count"] == 5
    assert body["total"] == 7


async def test_livez_recent_start_is_healthy(
    app: Starlette, client: httpx.AsyncClient, now: float
) -> None:
    # Never-polled counters use ``started_at`` as the baseline, so a fresh start is healthy.
    app.state.started_at = now - 10
    app.state.poll_statuses = make_records([(PollStatus.NOTSTARTED, 0.0)] * 7)
    resp = await client.get("/livez")
    assert resp.status_code == 200


async def test_livez_long_start_without_success_is_stale(
    app: Starlette, client: httpx.AsyncClient, now: float
) -> None:
    app.state.started_at = now - 1000
    app.state.poll_statuses = make_records([(PollStatus.NOTSTARTED, 0.0)] * 2)
    resp = await client.get("/livez")
    assert resp.status_code == 500
    assert resp.json()["stale_counters"] == ["sensor0", "sensor1"]


async def test_livez_falls_back_to_module_settings(
    app: Starlette, client: httpx.AsyncClient, now: float
) -> None:
    del app.state.cfg
    app.state.poll_statuses = make_records([(PollStatus.OK, now - 10)] * 3)
    assert (await client.get("/livez")).status_code == 200
    assert (await client.get("/readyz")).status_code == 200


# ---------------------------------------------------------------- methods


@pytest.mark.parametrize("path", ["/livez", "/readyz", "/metrics"])
async def test_head_allowed(
    app: Starlette, client: httpx.AsyncClient, now: float, path: str
) -> None:
    app.state.poll_statuses = make_records([(PollStatus.OK, now)] * 7)
    resp = await client.head(path)
    assert resp.status_code == 200


@pytest.mark.parametrize("path", ["/livez", "/readyz", "/metrics"])
async def test_post_not_allowed(client: httpx.AsyncClient, path: str) -> None:
    resp = await client.post(path)
    assert resp.status_code == 405


async def test_unknown_path_404(client: httpx.AsyncClient) -> None:
    assert (await client.get("/")).status_code == 404


# ---------------------------------------------------------------- /metrics


async def test_metrics_prometheus_text(client: httpx.AsyncClient) -> None:
    resp = await client.get("/metrics")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/plain")
    assert "npe_up" in resp.text


async def test_metrics_openmetrics_negotiation(client: httpx.AsyncClient) -> None:
    resp = await client.get(
        "/metrics", headers={"Accept": "application/openmetrics-text; version=1.0.0"}
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/openmetrics-text")
    assert resp.text.rstrip().endswith("# EOF")


async def test_metrics_gzip(client: httpx.AsyncClient) -> None:
    resp = await client.get("/metrics", headers={"Accept-Encoding": "gzip"})
    assert resp.status_code == 200
    assert resp.headers["content-encoding"] == "gzip"
    assert "npe_up" in resp.text  # httpx transparently decompresses


# ---------------------------------------------------------------- 500 handler


async def test_unhandled_exception_returns_json_500(
    app: Starlette, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.ERROR, logger=WEB_LOGGER)

    async def boom(request: Request) -> Response:
        raise RuntimeError("secret internal detail")

    app.router.routes.append(Route("/boom", boom))
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        resp = await c.get("/boom")

    assert resp.status_code == 500
    assert resp.json() == {"status": "error", "detail": "Internal server error"}
    assert resp.headers["cache-control"] == "no-store"
    assert "secret internal detail" not in resp.text
    assert "Traceback" not in resp.text
    assert "Unhandled server error on GET /boom" in caplog.text
