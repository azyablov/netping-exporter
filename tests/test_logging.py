"""Tests for RFC 5424 syslog logging setup."""

import logging
import sys

import pytest

from netping_exporter.logging import SyslogRFC5424Formatter, setup_logging
from netping_exporter.settings import Settings


def _record(level: int, msg: str = "hello") -> logging.LogRecord:
    return logging.LogRecord(
        name="netping_exporter.test",
        level=level,
        pathname=__file__,
        lineno=1,
        msg=msg,
        args=None,
        exc_info=None,
    )


@pytest.mark.parametrize(
    ("level", "pri"),
    [
        (logging.CRITICAL, 10),
        (logging.ERROR, 11),
        (logging.WARNING, 12),
        (logging.INFO, 14),
        (logging.DEBUG, 15),
        (25, 15),  # unknown level falls back to debug severity
    ],
)
def test_formatter_priority(level: int, pri: int) -> None:
    formatter = SyslogRFC5424Formatter(app_name="npe", environment="test")
    assert formatter.format(_record(level)).startswith(f"<{pri}>1 ")


def test_formatter_fields() -> None:
    formatter = SyslogRFC5424Formatter(app_name="npe", environment="staging")
    line = formatter.format(_record(logging.INFO, "sensor polled"))
    assert " npe " in line
    assert 'environment="staging"' in line
    assert 'logger="netping_exporter.test"' in line
    assert line.endswith("sensor polled")


def test_formatter_empty_app_name_uses_dash() -> None:
    formatter = SyslogRFC5424Formatter(app_name="", environment="test")
    assert " - " in formatter.format(_record(logging.INFO))


@pytest.mark.usefixtures("restore_root_logger")
def test_setup_logging_configures_root() -> None:
    setup_logging(Settings(log_level="WARNING"))  # type: ignore[arg-type]
    root = logging.getLogger()
    assert root.level == logging.WARNING
    assert len(root.handlers) == 1
    handler = root.handlers[0]
    assert isinstance(handler, logging.StreamHandler)
    assert handler.stream is sys.stdout
    assert isinstance(handler.formatter, SyslogRFC5424Formatter)


@pytest.mark.usefixtures("restore_root_logger")
def test_setup_logging_is_idempotent() -> None:
    cfg = Settings()
    setup_logging(cfg)
    setup_logging(cfg)
    assert len(logging.getLogger().handlers) == 1
