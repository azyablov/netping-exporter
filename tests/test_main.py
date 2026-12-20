"""Tests for the CLI entrypoint: ``main``, ``run`` and the console script."""

import sys
from collections.abc import Awaitable, Callable
from importlib.metadata import entry_points
from typing import Any

import pytest
import uvicorn

import netping_exporter.__main__ as main_mod
from netping_exporter import __version__
from netping_exporter.settings import Settings

ServeHook = Callable[["FakeServer"], Awaitable[None]]


class FakeServer:
    """Stand-in for ``uvicorn.Server`` that never binds a socket."""

    instances: list["FakeServer"] = []
    hook: ServeHook | None = None

    def __init__(self, config: uvicorn.Config) -> None:
        self.config = config
        self.should_exit = False
        FakeServer.instances.append(self)

    async def serve(self) -> None:
        if FakeServer.hook is not None:
            await FakeServer.hook(self)


@pytest.fixture
def captured(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Patch side-effecting collaborators of ``main`` and capture their inputs."""
    data: dict[str, Any] = {}

    def fake_create_lifespan(cfg: Settings, gauges: object, on_fatal_error: Any = None) -> None:
        data["cfg"] = cfg
        data["on_fatal_error"] = on_fatal_error
        return None

    FakeServer.instances = []
    FakeServer.hook = None
    monkeypatch.setattr(main_mod, "setup_logging", lambda config: None)
    monkeypatch.setattr(main_mod, "create_gauges", lambda counters: {})
    monkeypatch.setattr(main_mod, "create_lifespan", fake_create_lifespan)
    monkeypatch.setattr(uvicorn, "Server", FakeServer)
    return data


async def test_main_applies_cli_overrides(
    monkeypatch: pytest.MonkeyPatch, captured: dict[str, Any]
) -> None:
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "netping-exporter",
            "--host",
            "netping.test",
            "--port",
            "8080",
            "--prometheus-port",
            "9555",
            "--poll-interval",
            "15",
            "--timeout",
            "3.5",
        ],
    )

    rc = await main_mod.main()

    assert rc == 0
    cfg: Settings = captured["cfg"]
    assert cfg.host == "netping.test"
    assert cfg.port == 8080
    assert cfg.prometheus_port == 9555
    assert cfg.poll_interval == 15.0
    assert cfg.timeout == 3.5
    (server,) = FakeServer.instances
    assert server.config.port == 9555
    assert server.config.host == "0.0.0.0"


async def test_main_uses_settings_without_overrides(
    monkeypatch: pytest.MonkeyPatch, captured: dict[str, Any]
) -> None:
    monkeypatch.setenv("NPE_HOST", "10.1.2.3")
    monkeypatch.setattr(sys, "argv", ["netping-exporter"])

    assert await main_mod.main() == 0

    cfg: Settings = captured["cfg"]
    assert cfg.host == "10.1.2.3"
    assert cfg.port == 80
    assert cfg.prometheus_port == 9090


async def test_main_returns_1_on_fatal_error(
    monkeypatch: pytest.MonkeyPatch, captured: dict[str, Any]
) -> None:
    monkeypatch.setattr(sys, "argv", ["netping-exporter"])

    async def fatal_serve(server: FakeServer) -> None:
        server.config.app.state.fatal_error = RuntimeError("poll crashed")
        captured["on_fatal_error"]()

    FakeServer.hook = fatal_serve

    rc = await main_mod.main()

    assert rc == 1
    (server,) = FakeServer.instances
    assert server.should_exit is True


async def test_main_version(
    monkeypatch: pytest.MonkeyPatch,
    captured: dict[str, Any],
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(sys, "argv", ["netping-exporter", "--version"])

    with pytest.raises(SystemExit) as exc_info:
        await main_mod.main()

    assert exc_info.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_run_exits_with_main_return_code(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_main() -> int:
        return 3

    monkeypatch.setattr(main_mod, "main", fake_main)

    with pytest.raises(SystemExit) as exc_info:
        main_mod.run()

    assert exc_info.value.code == 3


def test_console_script_points_to_run() -> None:
    (ep,) = entry_points(group="console_scripts", name="netping-exporter")
    assert ep.value == "netping_exporter.__main__:run"
    assert ep.load() is main_mod.run
