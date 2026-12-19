import logging
import socket
import sys

from netping_exporter.settings import Settings


# Syslog RFC 5424 formatter
class SyslogRFC5424Formatter(logging.Formatter):
    """Classic RFC 5424 syslog formatter."""

    # Map Python logging levels to RFC 5424 syslog severities
    SEVERITY_MAP = {
        logging.CRITICAL: 2,  # Critical: critical conditions
        logging.ERROR: 3,  # Error: error conditions
        logging.WARNING: 4,  # Warning: warning conditions
        logging.INFO: 6,  # Informational: informational messages
        logging.DEBUG: 7,  # Debug: debug-level messages
    }
    FACILITY = 1  # RFC 5424: user-level messages (1)

    def __init__(self, app_name: str, environment: str) -> None:
        super().__init__(
            # <PRI>VERSION TIMESTAMP HOSTNAME APP-NAME PROCID MSGID STRUCTURED-DATA MSG
            fmt=(
                "<%(pri)d>%(version)d %(asctime)s %(hostname)s %(app_name)s "
                "%(process)d %(funcName)s "
                '[meta environment="%(environment)s" logger="%(name)s"] '
                "%(message)s"
            ),
            datefmt="%Y-%m-%dT%H:%M:%S%z",  # RFC 3339 format
            style="%",
            defaults={
                "version": 1,  # RFC 5424: VERSION (always 1)
                "hostname": socket.gethostname() or "-",  # RFC 5424: HOSTNAME
                "app_name": app_name or "-",  # RFC 5424: APP-NAME
                "environment": environment,
            },
        )

    def format(self, record: logging.LogRecord) -> str:
        severity = self.SEVERITY_MAP.get(record.levelno, 7)
        record.pri = (self.FACILITY * 8) + severity
        return super().format(record)


def setup_logging(config: Settings) -> None:
    """Setup the logging for the application.

    This function is idempotent, because it clears existing handlers
    before adding new ones.

    Args:
        config: A ``Settings`` instance to read ``log_level``, ``app_name``,
            and ``environment`` from.

    Returns:
        None
    """

    # Get the logging level
    level = getattr(logging, config.log_level)

    # Build the handler + formatter pair
    handler = logging.StreamHandler(sys.stdout)

    handler.setFormatter(SyslogRFC5424Formatter(config.app_name, config.environment))

    # Apply to root logger so all module loggers (getLogger(__name__)) inherit the formatter
    root: logging.Logger = logging.getLogger()
    # Remove any existing handlers
    root.handlers.clear()
    # Adding only one handler
    root.addHandler(handler)
    # Setting the level
    root.setLevel(level)
