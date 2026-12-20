"""Tests for Prometheus metric naming and gauge registration."""

from collections.abc import Iterator

import pytest
from prometheus_client import REGISTRY, Gauge

from netping_exporter.counters import SensorURIPathType
from netping_exporter.prom import UP_GAUGE, create_gauges, get_prom_metric_name


@pytest.mark.parametrize(
    ("name", "unit", "expected"),
    [
        ("Lock Container 1", "lock", "npe_lock_container_1_lock"),
        ("Phase1 3", "ph", "npe_phase1_3_ph"),
        ("Rel Humidity 1", "percent", "npe_rel_humidity_1_percent"),
        ("Temperature 2", "celsius", "npe_temperature_2_celsius"),
        ("  Temp--Sensor!! ", "°C", "npe_temp_sensor_c"),
    ],
)
def test_get_prom_metric_name(name: str, unit: str, expected: str) -> None:
    assert get_prom_metric_name(name, unit) == expected


@pytest.fixture
def created_gauges() -> Iterator[dict[str, Gauge]]:
    counters = [
        ("Test Sensor A", SensorURIPathType.IO, 1, "unit"),
        ("Test Sensor B", SensorURIPathType.THERMO, 2, "celsius"),
    ]
    result = create_gauges(counters)
    yield result
    for gauge in result.values():
        REGISTRY.unregister(gauge)


def test_create_gauges_registers_named_gauges(created_gauges: dict[str, Gauge]) -> None:
    assert set(created_gauges) == {"npe_test_sensor_a_unit", "npe_test_sensor_b_celsius"}
    assert created_gauges["npe_test_sensor_a_unit"]._documentation == "Test Sensor A (unit)"
    # Registered in the global registry with an initial value of 0.
    assert REGISTRY.get_sample_value("npe_test_sensor_a_unit") == 0.0
    assert REGISTRY.get_sample_value("npe_test_sensor_b_celsius") == 0.0


def test_up_gauge_name() -> None:
    assert UP_GAUGE._name == "npe_up"
    assert REGISTRY.get_sample_value("npe_up") is not None
