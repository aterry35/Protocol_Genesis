from __future__ import annotations

from enum import Enum


class ActionRisk(str, Enum):
    GREEN = "GREEN"
    YELLOW = "YELLOW"
    RED = "RED"
