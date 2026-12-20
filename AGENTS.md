# AGENTS.md

## Repository Purpose

`netping-exporter` is an asynchronous Python (`>=3.14`) Prometheus exporter for NetPing monitoring hardware. It periodically polls NetPing CGI sensor endpoints (`/io.cgi`, `/thermo.cgi`, `/relhum.cgi`) over HTTP Basic Auth, parses sensor readings, and exposes them as Prometheus gauges (`npe_*`) alongside `/livez` and `/readyz` health probe endpoints via an ASGI server (Starlette + Uvicorn).

## Architecture & Module Layout

- `src/netping_exporter/__init__.py` — Package version (`__version__`) and metadata (`__app_name__`) resolved via `importlib.metadata`.
- `src/netping_exporter/__main__.py` — CLI entrypoint, async NetPing polling loop (`poll_netping_loop`), sensor HTTP fetcher (`fetch_netping_sensor`), Starlette lifespan manager (`create_lifespan`), and Uvicorn runner.
- `src/netping_exporter/web.py` — Starlette ASGI application (`create_app`) providing `GET /metrics`, `GET /livez`, and `GET /readyz`, `GZipMiddleware`, and a catch-all `500` JSON exception handler.
- `src/netping_exporter/counters.py` — Sensor URI types (`SensorURIPathType`), poll health states (`PollStatus`, `SensorPollRecord`), and static sensor mapping (`COUNTERS_MAP`).
- `src/netping_exporter/prom.py` — Prometheus metric naming (`npe_<sensor>_<unit>`) and `Gauge` registration (`UP_GAUGE` / `npe_up` and per-sensor gauges).
- `src/netping_exporter/settings.py` — Immutable `Settings` dataclass loaded from `NPE_`-prefixed environment variables with validation in `__post_init__`. Device Basic Auth credentials are read from `NETPING_USER` and `NETPING_PASSWORD`.
- `src/netping_exporter/logging.py` — Idempotent `setup_logging()` writing RFC 5424 syslog-formatted log records (`SyslogRFC5424Formatter`) to `stdout`.

## Tooling & Common Commands

This project uses **`uv`** (`>=0.11.2`, `uv_build` backend) and targets **Python 3.14+**. Always run tools through `uv` rather than invoking global binaries or `pip`.

- **Install / sync dependencies**: `uv sync`
- **Run exporter locally**: `uv run python -m netping_exporter`
- **Format code**: `uv run black .` (line length `100`, target `py314`)
- **Check formatting**: `uv run black --check src`
- **Lint code**: `uv run flake8 src` (`max-line-length = 100`, `flake8-bugbear` `B` rules enabled)
- **Type-check code**: `uv run pyright src` (`typeCheckingMode = "standard"`)
- **Run tests**: `uv run pytest` (use `pytest-asyncio` for async tests and `respx` to mock outbound `httpx` requests)

## Test Strategy

Every change must pass all static quality gates and tests (executed via `uv run`) before completion:

1. **Formatting (`black`)**: Enforce `100`-character line length (`target-version = ["py314"]`) with `uv run black --check src` (and `tests` once added). Run `uv run black .` to auto-format.
2. **Linting (`flake8` + `flake8-bugbear`)**: Check style and bugbear (`B`) rules with `uv run flake8 src` (and `tests` once added).
3. **Static Type Checking (`pyright`)**: Verify type annotations in `standard` mode (`[tool.pyright]`) with `uv run pyright src`.
4. **Automated Tests (`pytest`)**: Run unit and ASGI endpoint tests with `uv run pytest` (using `pytest-asyncio` for async loops/tasks, `respx` to mock outbound NetPing `httpx` calls, and in-memory ASGI clients for `/metrics`, `/livez`, and `/readyz` without real network I/O).

Full verification command:
```zsh
uv run black --check src && uv run flake8 src && uv run pyright src && uv run pytest
```

## Coding Conventions

- **Async-first**: Keep all network and sensor I/O asynchronous (`asyncio` + `httpx.AsyncClient`). Never block the event loop.
- **Configuration**: Add new runtime options to the frozen `Settings` dataclass in `src/netping_exporter/settings.py` using the `NPE_` prefix helpers (`_env_str`, `_env_int`, `_env_float`, `_env_bool`) and validate invariants in `__post_init__`. Never commit real credentials or device IPs (keep local overrides in `.env`).
- **Metrics**: Prefix all Prometheus metrics with `npe_` and include units in sensor metric names via `get_prom_metric_name()`.
- **Style & types**: Add type annotations to all functions and data structures; ensure changes pass `black`, `flake8`, and `pyright` cleanly.

## Changelog & Release Guidelines

All notable changes **must** be tracked in `CHANGELOG.md` at the repository root following **[Keep a Changelog 1.1.0](https://keepachangelog.com/en/1.1.0/)** and **[Semantic Versioning 2.0.0](https://semver.org/spec/v2.0.0.html)**.

### Day-to-Day Rules for Contributors & Agents

1. **Update `## [Unreleased]` with every user-visible change**: Any change affecting Prometheus metrics, HTTP endpoints (`/metrics`, `/livez`, `/readyz`), `NPE_*` / `NETPING_*` environment variables, CLI flags, runtime behavior, dependencies, bug fixes, or security fixes must add an entry under `## [Unreleased]` in the same task or PR.
2. **Use only the six standard headings** (in this exact order, omitting empty sections):
   - `### Added` — new features, endpoints, metrics, or configuration options
   - `### Changed` — changes to existing behavior, defaults, or runtime stack
   - `### Deprecated` — soon-to-be removed options, endpoints, or metrics
   - `### Removed` — removed features, options, or metrics
   - `### Fixed` — bug fixes
   - `### Security` — vulnerability fixes or security hardening
3. **Write for operators, not git history**: Describe observable impact concisely in plain language. Do not paste raw git commit messages or list purely internal refactors that have no operational or developer-facing effect.
4. **Reverse chronological order & ISO dates**: Keep `## [Unreleased]` at the very top, followed by released versions from newest to oldest formatted as `## [X.Y.Z] - YYYY-MM-DD` (ISO 8601). Append `[YANKED]` to the header if a release is ever pulled due to a critical issue.

### Release Checklist

When cutting a new release (`X.Y.Z`):

1. Bump the package version and lockfile:
   ```zsh
   uv version --bump patch   # or: minor / major
   ```
2. In `CHANGELOG.md`, move all entries from `## [Unreleased]` into a new `## [X.Y.Z] - YYYY-MM-DD` section directly below an empty `## [Unreleased]`.
3. Once a Git remote URL is configured, maintain reference-style comparison links (`[unreleased]` and `[X.Y.Z]`) at the bottom of `CHANGELOG.md` pointing to tag diffs (`vA.B.C...vX.Y.Z` and `vX.Y.Z...HEAD`).
4. Commit `pyproject.toml`, `uv.lock`, and `CHANGELOG.md`, then create an annotated Git tag matching the version (`git tag -a vX.Y.Z -m "Release vX.Y.Z"`).
