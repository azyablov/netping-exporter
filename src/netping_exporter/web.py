from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from logging import getLogger
import time

from prometheus_client import REGISTRY
from prometheus_client.exposition import choose_encoder
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.gzip import GZipMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from netping_exporter.counters import PollStatus, SensorPollRecord
from netping_exporter.settings import Settings, settings

logger = getLogger(__spec__.name if __spec__ else __name__)

NO_STORE_HEADERS = {"Cache-Control": "no-store"}


def _elapsed_since_last_ok(record: SensorPollRecord, started_at: float, now: float) -> float:
    baseline = record["last_success_ts"] if record["last_success_ts"] > 0.0 else started_at
    return now - baseline


async def livez(request: Request) -> JSONResponse:
    """Liveness probe endpoint.

    Returns 500 Internal Server Error when:
    - not all counters have been updated within ``cfg.livez_max_update_age_seconds``
      (regardless of status), or
    - more than ``cfg.status_ratio_threshold`` of counters have been in NOK or NOTSTARTED
      state for ``cfg.livez_unhealthy_seconds``.
    """
    now = time.monotonic()
    cfg: Settings = getattr(request.app.state, "cfg", settings)
    started_at: float = request.app.state.started_at
    poll_statuses: list[SensorPollRecord] = request.app.state.poll_statuses
    total = len(poll_statuses)

    if total == 0:
        return JSONResponse(
            {"status": "unhealthy", "reason": "no_counters_configured"},
            status_code=500,
            headers=NO_STORE_HEADERS,
        )

    stale_counters = [
        r["name"]
        for r in poll_statuses
        if _elapsed_since_last_ok(r, started_at, now) > cfg.livez_max_update_age_seconds
    ]

    unhealthy_count = sum(
        1
        for r in poll_statuses
        if r["status"] in (PollStatus.NOK, PollStatus.NOTSTARTED)
        and _elapsed_since_last_ok(r, started_at, now) > cfg.livez_unhealthy_seconds
    )

    if stale_counters or (unhealthy_count / total) > cfg.status_ratio_threshold:
        reason = (
            "counters_not_updated_in_window"
            if stale_counters
            else "unhealthy_counters_threshold_exceeded"
        )
        return JSONResponse(
            {
                "status": "unhealthy",
                "reason": reason,
                "stale_counters": stale_counters,
                "unhealthy_count": unhealthy_count,
                "total": total,
            },
            status_code=500,
            headers=NO_STORE_HEADERS,
        )

    return JSONResponse(
        {"status": "ok", "total": total},
        status_code=200,
        headers=NO_STORE_HEADERS,
    )


async def readyz(request: Request) -> JSONResponse:
    """Readiness probe endpoint.

    Returns 503 Service Unavailable until the ratio of OK poll statuses exceeds
    ``cfg.status_ratio_threshold``.
    """
    cfg: Settings = getattr(request.app.state, "cfg", settings)
    poll_statuses: list[SensorPollRecord] = request.app.state.poll_statuses
    total = len(poll_statuses)
    ok_count = sum(1 for r in poll_statuses if r["status"] == PollStatus.OK)
    ok_ratio = (ok_count / total) if total > 0 else 0.0

    if ok_ratio <= cfg.status_ratio_threshold:
        return JSONResponse(
            {"status": "not_ready", "ok_count": ok_count, "total": total},
            status_code=503,
            headers=NO_STORE_HEADERS,
        )

    return JSONResponse(
        {"status": "ready", "ok_count": ok_count, "total": total},
        status_code=200,
        headers=NO_STORE_HEADERS,
    )


async def metrics(request: Request) -> Response:
    """Prometheus metrics exposition endpoint."""
    encoder, content_type = choose_encoder(request.headers.get("accept", ""))
    return Response(content=encoder(REGISTRY), headers={"Content-Type": content_type})


async def internal_server_error(request: Request, exc: Exception) -> JSONResponse:
    """Catch-all 500 handler for unhandled exceptions in server logic."""
    logger.error(
        "Unhandled server error on %s %s: %s",
        request.method,
        request.url.path,
        exc,
        exc_info=exc,
    )
    return JSONResponse(
        {"status": "error", "detail": "Internal server error"},
        status_code=500,
        headers=NO_STORE_HEADERS,
    )


def create_app(
    *,
    lifespan: Callable[[Starlette], AbstractAsyncContextManager[None]] | None = None,
) -> Starlette:
    """Create the Starlette ASGI application."""
    routes = [
        Route("/livez", livez, methods=["GET"]),
        Route("/readyz", readyz, methods=["GET"]),
        Route("/metrics", metrics, methods=["GET"]),
    ]
    return Starlette(
        routes=routes,
        middleware=[Middleware(GZipMiddleware, minimum_size=500)],
        exception_handlers={500: internal_server_error},
        lifespan=lifespan,
    )
