# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.2.1] - 2026-12-20

### Added
- `README.md` documenting HTTP endpoints (`/metrics`, `/livez`, `/readyz`), `NPE_*` / `NETPING_*` environment variables, Docker Compose setup, Kubernetes `kpt` package rendering and deployment, and local development workflows.

### Fixed
- Pinned the monotonic clock in `/livez` and `/readyz` ASGI endpoint tests (`tests/test_web.py`) so relative timestamp offsets no longer go negative on freshly booted CI runners with less than 1,000 seconds of uptime.

## [0.2.0] - 2026-12-20

### Added
- `GET` / `HEAD` `/livez` JSON liveness probe endpoint (`Cache-Control: no-store`): returns `200 OK` when healthy, or `500 Internal Server Error` (reporting `reason`, `stale_counters`, `unhealthy_count`, and `total`) when any configured sensor has not had a successful update within `NPE_LIVEZ_MAX_UPDATE_AGE_SECONDS` or when more than `NPE_STATUS_RATIO_THRESHOLD` of sensors remain in `NOK` / `NOTSTARTED` state for longer than `NPE_LIVEZ_UNHEALTHY_SECONDS`.
- `GET` / `HEAD` `/readyz` JSON readiness probe endpoint (`Cache-Control: no-store`): returns `503 Service Unavailable` until the fraction of sensors in `OK` state exceeds `NPE_STATUS_RATIO_THRESHOLD`, then `200 OK` (reporting `ok_count` and `total`).
- Configurable health probe thresholds in `Settings` with startup range validation:
  - `NPE_LIVEZ_MAX_UPDATE_AGE_SECONDS` (default `900.0`s / 15 minutes; must be `> 0`).
  - `NPE_LIVEZ_UNHEALTHY_SECONDS` (default `600.0`s / 10 minutes; must be `> 0`).
  - `NPE_STATUS_RATIO_THRESHOLD` (default `0.60`; must be in `[0.0, 1.0)`).
- Per-sensor poll status tracking (`OK`, `NOK`, `NOTSTARTED`) and last-successful-poll monotonic timestamps (`SensorPollRecord`), updating timestamps on successful HTTP sensor fetches while preserving previous timestamps across failed polls.
- Catch-all HTTP `500` JSON exception handler logging unhandled server errors via the RFC 5424 syslog logger without leaking stack traces in HTTP responses.
- Automatic HTTP response GZip compression (`GZipMiddleware`) for payloads `>= 500` bytes (including `/metrics`).
- Fail-fast process termination (exit code `1`) when the background polling task aborts with an unexpected fatal error, triggering immediate Uvicorn shutdown instead of serving stale metrics.
- Static type-checking support with `pyright` configured in `standard` mode for `src`.
- Multi-stage `Dockerfile` (`python:3.14-slim`, `uv`, non-root `1000:1000` user) with all `NPE_*` and `NETPING_*` environment variable defaults documented, plus `.dockerignore`.
- `docker-compose.yml` and a `kpt` package under `k8s/` (`Kptfile`, `setters.yaml`, `ConfigMap`, `Secret`, `Deployment` with `/livez` and `/readyz` probes and non-root security context, and `Service`) parameterizing `namespace`, `netping-host`, `poll-interval`, `netping-user`, `netping-password`, and `image-version` (defaulting to `latest`) via `apply-setters`.
- GitHub Actions CI/CD workflow (`test-build-publish.yml`) running `flake8`, `black`, `pyright`, and `pytest` on pushes/PRs, and publishing multi-arch (`linux/amd64`, `linux/arm64`) container images to GHCR (`ghcr.io/<owner>/netping-exporter`) on `v*` version tags.

### Changed
- Migrated HTTP server from `prometheus_client.start_http_server()` (threaded WSGI) to an async **Starlette + Uvicorn** ASGI server (`starlette` and `uvicorn` runtime dependencies), managing background NetPing sensor polling via ASGI `lifespan` startup and bounded graceful shutdown while preserving RFC 5424 syslog formatting (`log_config=None`) and suppressing probe access-log noise (`access_log=False`).
- Scoped Prometheus metrics exposition strictly to `GET /metrics` (supporting Prometheus text and OpenMetrics content negotiation via `Accept`); unmapped paths (including `/`) now return `404 Not Found` instead of returning metrics on arbitrary paths.

### Fixed
- The installed `netping-exporter` console command now starts the exporter; it previously pointed to a non-existent `netping_exporter:main` entry point and failed on launch.

## [0.1.0] - 2026-12-20

### Added
- Asynchronous NetPing hardware sensor polling via `httpx` with HTTP Basic Authentication (`NETPING_USER`, `NETPING_PASSWORD`) for IO (`/io.cgi`), temperature (`/thermo.cgi`), and relative humidity (`/relhum.cgi`) CGI endpoints.
- Prometheus Gauge metrics exposition (`npe_up` and `npe_<sensor>_<unit>` gauges) via `prometheus-client`.
- Environment-based configuration with `NPE_` prefix (`.env` support via `python-dotenv`) and CLI flag overrides (`--host`, `--port`, `--prometheus-port`, `--poll-interval`, `--timeout`, `--version`).
- Structured RFC 5424 syslog logging to `stdout`.

[unreleased]: https://github.com/azyablov/netping-exporter/compare/v0.2.1...HEAD
[0.2.1]: https://github.com/azyablov/netping-exporter/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/azyablov/netping-exporter/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/azyablov/netping-exporter/releases/tag/v0.1.0
