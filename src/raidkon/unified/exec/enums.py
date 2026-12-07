from __future__ import annotations

from enum import Enum


class ExecuteMode(Enum):
    Shell = 1
    Direct = 2


class ProcessState(Enum):
    Unknown = 0
    Running = 1
    Stopped = 2
    Signaled = 3
    Exited = 4


class SchedulerPriority(Enum):
    Lowest = -2
    Low = -1
    Normal = 0
    High = 1
    Highest = 2
