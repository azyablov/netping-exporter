from collections.abc import AsyncGenerator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import replace
from logging import getLogger
import argparse
import asyncio
import os
import re
import time

from dotenv import load_dotenv
import httpx
from prometheus_client import Gauge
from starlette.applications import Starlette
import uvicorn

from netping_exporter import __version__
from netping_exporter.counters import (
    COUNTERS_MAP,
    PollStatus,
    SensorPollRecord,
    SensorURIPathType,
)
from netping_exporter.logging import setup_logging
from netping_exporter.prom import UP_GAUGE, create_gauges, get_prom_metric_name
from netping_exporter.settings import Settings
from netping_exporter.web import create_app

load_dotenv()  # loads .env into os.environ

# Getting logger for this module
logger = getLogger(__spec__.name if __spec__ else __name__)

# NetPing response text
SENSOR_RESULT_RE = re.compile(
    r"(io|thermo|relhum)_result\(\s*'(ok|error)'"
    r"(?:,\s*(-?\d+))?"
    r"(?:,\s*(-?\d+))?"
    r"(?:,\s*(-?\d+))?\s*\);"
)


class NetPingError(Exception):
    pass


async def fetch_netping_sensor(
    cfg: Settings,
    poll_status: SensorPollRecord,
    name: str,
    p_type: SensorURIPathType,
    id: int,
    unit: str,
) -> tuple[
    str,
    httpx.Response,
]:
    url = f"http://{cfg.host}:{cfg.port}{p_type}{id}"
    bauth = httpx.BasicAuth(
        os.getenv("NETPING_USER") or "admin", os.getenv("NETPING_PASSWORD") or "password"
    )
    async with httpx.AsyncClient(auth=bauth) as client:
        try:
            response = await client.get(
                url,
                timeout=cfg.timeout,
                headers={"Connection": "close"},
            )
            response.raise_for_status()
        except httpx.TimeoutException as e:
            poll_status["status"] = PollStatus.NOK
            logger.warning("Timeout fetching %s %d from %s: %s", p_type, id, url, e)
            raise NetPingError(f"Timeout fetching {p_type} {id}: {e}") from e
        except httpx.HTTPStatusError as e:
            poll_status["status"] = PollStatus.NOK
            status = e.response.status_code
            if status in (401, 403):
                logger.error(
                    "Authentication/authorization failed (HTTP %d) fetching %s %d from %s",
                    status,
                    p_type,
                    id,
                    url,
                )
            else:
                logger.error("HTTP %d error fetching %s %d from %s: %s", status, p_type, id, url, e)
            raise NetPingError(f"HTTP {status} fetching {p_type} {id}: {e}") from e
        except httpx.NetworkError as e:
            poll_status["status"] = PollStatus.NOK
            logger.warning("Network error fetching %s %d from %s: %s", p_type, id, url, e)
            raise NetPingError(f"Network error fetching {p_type} {id}: {e}") from e
        except httpx.ProtocolError as e:
            poll_status["status"] = PollStatus.NOK
            logger.warning("Protocol error fetching %s %d from %s: %s", p_type, id, url, e)
            raise NetPingError(f"Protocol error fetching {p_type} {id}: {e}") from e
        except httpx.RequestError as e:
            poll_status["status"] = PollStatus.NOK
            logger.error("Request error fetching %s %d from %s: %s", p_type, id, url, e)
            raise NetPingError(f"Request error fetching {p_type} {id}: {e}") from e
        except httpx.InvalidURL as e:
            poll_status["status"] = PollStatus.NOK
            logger.error("Invalid URL for %s %d (%s): %s", p_type, id, url, e)
            raise NetPingError(f"Invalid URL for {p_type} {id}: {e}") from e
        except Exception:
            poll_status["status"] = PollStatus.NOK
            raise

    poll_status["status"] = PollStatus.OK
    poll_status["last_success_ts"] = time.monotonic()
    return get_prom_metric_name(name, unit), response


async def poll_netping_loop(
    cfg: Settings,
    gauges: dict[str, Gauge],
    poll_statuses: list[SensorPollRecord],
    stop_event: asyncio.Event,
) -> None:
    poll_interval = cfg.poll_interval
    try:
        while not stop_event.is_set():
            start_ts = time.monotonic()
            logger.info("Polling NetPing sensors...")

            io_tasks: list[asyncio.Task[tuple[str, httpx.Response]]] = []
            try:
                for c, sensor_status in zip(COUNTERS_MAP, poll_statuses, strict=True):
                    t = asyncio.create_task(fetch_netping_sensor(cfg, sensor_status, *c))
                    io_tasks.append(t)
            except ValueError as exc:
                for t in io_tasks:
                    t.cancel()
                if io_tasks:
                    await asyncio.gather(*io_tasks, return_exceptions=True)
                logger.critical(
                    "Unexpected COUNTERS_MAP and poll_statuses length mismatch (%d vs %d): %s",
                    len(COUNTERS_MAP),
                    len(poll_statuses),
                    exc,
                )
                raise

            io_responses: list[tuple[str, httpx.Response] | BaseException] = await asyncio.gather(
                *io_tasks, return_exceptions=True
            )

            up_gauge_set = False
            for res in io_responses:
                if isinstance(res, NetPingError):
                    continue
                if isinstance(res, asyncio.CancelledError):
                    raise res
                if isinstance(res, BaseException):
                    logger.error("Unexpected error fetching sensor: %s", res, exc_info=res)
                    continue
                # Update Prometheus metrics with the response data
                if not up_gauge_set:
                    UP_GAUGE.set(1)  # Assuming the sensor is up if we get a valid response
                    up_gauge_set = True

                logger.debug(f"Raw text: {res[1].text[:300]}")
                m = SENSOR_RESULT_RE.search(res[1].text)
                if not m:
                    logger.warning("Unexpected response for %s: %r", res[0], res[1].text[:100])
                    continue

                sensor_type, status, v1, v2, _ = m.groups()
                if status == "error":
                    logger.warning("NetPing internal error %s: %r", res[0], res[1].text[:100])
                    continue
                if status != "ok":
                    logger.error(
                        "Unexpected status value from NetPing %s: %r", res[0], res[1].text[:100]
                    )
                    continue

                raw_value = (
                    v2
                    if sensor_type == "io"
                    else v1 if sensor_type in ("relhum", "thermo") else None
                )
                if raw_value is None:
                    logger.error(
                        "Missing OR unexpected value from NetPing %s: %r", res[0], res[1].text[:100]
                    )
                    continue

                try:
                    gauges[res[0]].set(float(raw_value))
                except (ValueError, TypeError, KeyError) as exc:
                    logger.error("Failed to update gauge %s: %s", res[0], exc)
            if not up_gauge_set:
                UP_GAUGE.set(0)

            elapsed = min(time.monotonic() - start_ts, poll_interval / 2)
            wait_time = max(0.0, poll_interval - elapsed)
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=wait_time)
            except TimeoutError:
                pass
    except asyncio.CancelledError as exc:
        logger.info(f"Cancelled, exiting polling loop: {exc}")


def create_lifespan(
    cfg: Settings,
    gauges: dict[str, Gauge],
    on_fatal_error: Callable[[], None] | None = None,
) -> Callable[[Starlette], AbstractAsyncContextManager[None]]:
    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncGenerator[None]:
        stop_event = asyncio.Event()
        poll_statuses: list[SensorPollRecord] = [
            {
                "name": name,
                "status": PollStatus.NOTSTARTED,
                "last_success_ts": 0.0,
            }
            for name, _, _, _ in COUNTERS_MAP
        ]
        app.state.cfg = cfg
        app.state.stop_event = stop_event
        app.state.started_at = time.monotonic()
        app.state.poll_statuses = poll_statuses
        app.state.fatal_error = None

        def _on_poll_task_done(task: asyncio.Task[None]) -> None:
            if stop_event.is_set() or task.cancelled():
                return
            exc = task.exception()
            if exc is not None:
                app.state.fatal_error = exc
                logger.critical(
                    "Polling task terminated with unexpected error; shutting down server: %s",
                    exc,
                    exc_info=exc,
                )
                if on_fatal_error is not None:
                    on_fatal_error()

        logger.info("Starting NetPing polling task...")
        poll_task = asyncio.create_task(poll_netping_loop(cfg, gauges, poll_statuses, stop_event))
        poll_task.add_done_callback(_on_poll_task_done)
        try:
            yield
        finally:
            logger.info("Shutting down NetPing polling task...")
            stop_event.set()
            try:
                await asyncio.wait_for(poll_task, timeout=cfg.timeout + 2.0)
            except TimeoutError:
                logger.warning("Polling task did not stop within timeout; cancelling...")
                poll_task.cancel()
                await asyncio.gather(poll_task, return_exceptions=True)
            except Exception as exc:
                app.state.fatal_error = exc
            logger.info("Exporter shutdown complete.")

    return lifespan


async def main() -> int:
    parser = argparse.ArgumentParser(description="NetPing Exporter")

    parser.add_argument(
        "--version",
        action="version",
        version=__version__,
        help="Show the version of netping-exporter and exit",
    )
    parser.add_argument(
        "--host",
        type=str,
        default=None,
        help="NetPing IP address to bind (overrides config)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="NetPing bind port (overrides config)",
    )
    parser.add_argument(
        "--prometheus-port",
        type=int,
        default=None,
        help="Prometheus metrics port (overrides config)",
    )
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=None,
        help="Polling interval in seconds (overrides config)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=None,
        help="Timeout interval in seconds (overrides config)",
    )
    args = parser.parse_args()

    base = Settings()
    cfg = replace(
        base,
        host=args.host if args.host is not None else base.host,
        port=args.port if args.port is not None else base.port,
        prometheus_port=(
            args.prometheus_port if args.prometheus_port is not None else base.prometheus_port
        ),
        poll_interval=args.poll_interval if args.poll_interval is not None else base.poll_interval,
        timeout=args.timeout if args.timeout is not None else base.timeout,
    )

    setup_logging(config=cfg)

    logger.info(
        "Running netping-exporter with config: \n"
        + f"  host: {cfg.host}, port: {cfg.port}"
        + f"\n  prometheus_port: {cfg.prometheus_port}, poll_interval: {cfg.poll_interval}"
    )

    gauges = create_gauges(COUNTERS_MAP)
    server: uvicorn.Server | None = None

    def trigger_shutdown() -> None:
        if server is not None:
            server.should_exit = True

    app = create_app(lifespan=create_lifespan(cfg, gauges, on_fatal_error=trigger_shutdown))
    config = uvicorn.Config(
        app=app,
        host="0.0.0.0",
        port=cfg.prometheus_port,
        log_config=None,
        access_log=False,
    )
    server = uvicorn.Server(config)
    logger.info(f"Starting HTTP server on 0.0.0.0:{cfg.prometheus_port}")
    await server.serve()
    return 1 if getattr(app.state, "fatal_error", None) is not None else 0


def run() -> None:
    raise SystemExit(asyncio.run(main()))


if __name__ == "__main__":
    run()
