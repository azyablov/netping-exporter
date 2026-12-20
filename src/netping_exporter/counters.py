from enum import StrEnum
from typing import List, Tuple, TypedDict


# NetPing sensors uri_path
class SensorURIPathType(StrEnum):
    IO = "/io.cgi?io"
    THERMO = "/thermo.cgi?t"
    RELHUM = "/relhum.cgi?h"


class PollStatus(StrEnum):
    OK = "OK"
    NOK = "NOK"
    NOTSTARTED = "NOTSTARTED"


class SensorPollRecord(TypedDict):
    name: str
    status: PollStatus
    last_success_ts: float


# ================= COUNTERS TAB =================
COUNTERS_MAP: List[Tuple[str, SensorURIPathType, int, str]] = [
    # Format: (Name, Type, Sensor, Unit)
    ("Lock Container 1", SensorURIPathType.IO, 1, "lock"),
    ("Lock Datacenter 2", SensorURIPathType.IO, 2, "lock"),
    ("Phase1 3", SensorURIPathType.IO, 3, "ph"),
    ("Phase2 3", SensorURIPathType.IO, 4, "ph"),
    ("Phase3 3", SensorURIPathType.IO, 5, "ph"),
    ("Temperature 2", SensorURIPathType.THERMO, 2, "celsius"),
    ("Rel Humidity 1", SensorURIPathType.RELHUM, 1, "percent"),
]
