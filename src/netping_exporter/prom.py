import re
from prometheus_client import Gauge
from typing import List, Tuple
from netping_exporter.counters import SensorURIPathType


def get_prom_metric_name(name: str, unit: str) -> str:
    prom_name = re.sub(r"[^a-z0-9]+", "_", f"{name}_{unit}".lower()).strip("_")
    return f"npe_{prom_name}"


def create_gauges(counters_map: List[Tuple[str, SensorURIPathType, int, str]]) -> dict[str, Gauge]:
    """Create and register a Prometheus Gauge for each entry in counters map."""
    return {
        get_prom_metric_name(name, unit): Gauge(
            get_prom_metric_name(name, unit), f"{name} ({unit})"
        )
        for name, _, _, unit in counters_map
    }


UP_GAUGE = Gauge("npe_up", "Whether the last NetPing poll succeeded (1=up, 0=down)")
