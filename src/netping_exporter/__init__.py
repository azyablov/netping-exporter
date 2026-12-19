from importlib.metadata import metadata, version, PackageNotFoundError

try:
    __version__ = version("netping-exporter")
except PackageNotFoundError:
    __version__ = "0.0.0+unknown"

try:
    __app_name__ = metadata("netping-exporter")["Name"]
except PackageNotFoundError:
    __app_name__ = "netping-exporter"
