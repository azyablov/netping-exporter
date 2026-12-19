from netping_exporter import __version__
from netping_exporter.logging import setup_logging
from netping_exporter.settings import Settings
from netping_exporter.prom import UP_GAUGE, create_gauges, get_prom_metric_name
from logging import getLogger
from dataclasses import replace
from netping_exporter.counters import SensorURIPathType, COUNTERS_MAP
import argparse
import asyncio
import httpx
import os
import re
import time
import signal
from dotenv import load_dotenv

# prometheus imports
from prometheus_client import start_http_server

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
    cfg: Settings, name: str, p_type: SensorURIPathType, id: int, unit: str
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
            logger.warning("Timeout fetching %s %d from %s: %s", p_type, id, url, e)
            raise NetPingError(f"Timeout fetching {p_type} {id}: {e}") from e
        except httpx.HTTPStatusError as e:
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
            logger.warning("Network error fetching %s %d from %s: %s", p_type, id, url, e)
            raise NetPingError(f"Network error fetching {p_type} {id}: {e}") from e
        except httpx.ProtocolError as e:
            logger.warning("Protocol error fetching %s %d from %s: %s", p_type, id, url, e)
            raise NetPingError(f"Protocol error fetching {p_type} {id}: {e}") from e
        except httpx.RequestError as e:
            logger.error("Request error fetching %s %d from %s: %s", p_type, id, url, e)
            raise NetPingError(f"Request error fetching {p_type} {id}: {e}") from e
        except httpx.InvalidURL as e:
            logger.error("Invalid URL for %s %d (%s): %s", p_type, id, url, e)
            raise NetPingError(f"Invalid URL for {p_type} {id}: {e}") from e
    return get_prom_metric_name(name, unit), response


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

    # Setup logging and Prometheus metrics server
    setup_logging(config=cfg)

    logger.info(
        "Running netping-exporter with config: \n"
        + f"  host: {cfg.host}, port: {cfg.port}"
        + f"\n  prometheus_port: {cfg.prometheus_port}, poll_interval: {cfg.poll_interval}"
    )

    server, server_thread = start_http_server(port=cfg.prometheus_port)
    GAUGES = create_gauges(COUNTERS_MAP)

    logger.info(
        f"Prometheus metrics server started on {server.server_address[0]}:{server.server_port} "
        f"(thread={server_thread.name}, alive={server_thread.is_alive()})"
    )

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop_event.set)
    poll_interval = cfg.poll_interval

    try:
        while not stop_event.is_set():
            start_ts = time.monotonic()
            logger.info("Polling NetPing sensors...")

            io_tasks: list[asyncio.Task[tuple[str, httpx.Response]]] = []
            for c in COUNTERS_MAP:
                t = asyncio.create_task(fetch_netping_sensor(cfg, *c))
                io_tasks.append(t)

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
                    GAUGES[res[0]].set(float(raw_value))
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
        logger.info(f"Cancelled, exiting main loop: {exc}")

    finally:
        logger.info("Shutting down exporter...")
        # 1. Tell serve_forever() loop to stop
        server.shutdown()
        # 2. Release the bound TCP socket
        server.server_close()
        # 3. Wait for the background thread to finish
        server_thread.join(timeout=5.0)
        logger.info("Prometheus metrics server stopped.")
    return 0


def run() -> None:
    raise SystemExit(asyncio.run(main()))


if __name__ == "__main__":
    run()
