"""Tests for sensor definitions in ``netping_exporter.counters``."""

from netping_exporter.counters import COUNTERS_MAP, PollStatus, SensorURIPathType
from netping_exporter.prom import get_prom_metric_name


def test_sensor_uri_path_values() -> None:
    assert SensorURIPathType.IO == "/io.cgi?io"
    assert SensorURIPathType.THERMO == "/thermo.cgi?t"
    assert SensorURIPathType.RELHUM == "/relhum.cgi?h"


def test_poll_status_values() -> None:
    assert [s.value for s in PollStatus] == ["OK", "NOK", "NOTSTARTED"]


def test_counters_map_entries_are_well_formed() -> None:
    assert COUNTERS_MAP, "COUNTERS_MAP must not be empty"
    for entry in COUNTERS_MAP:
        assert len(entry) == 4
        name, p_type, sensor_id, unit = entry
        assert isinstance(name, str) and name
        assert isinstance(p_type, SensorURIPathType)
        assert isinstance(sensor_id, int) and sensor_id > 0
        assert isinstance(unit, str) and unit


def test_counters_map_metric_names_are_unique() -> None:
    names = [get_prom_metric_name(name, unit) for name, _, _, unit in COUNTERS_MAP]
    assert len(names) == len(set(names))
