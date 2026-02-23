from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

from .event import LedgerEvent


class EventLedger(ABC):
    @abstractmethod
    def append(
        self,
        *,
        event_type: str,
        payload: Dict[str, Any],
        timestamp: Optional[str] = None,
        event_id: Optional[str] = None,
    ) -> LedgerEvent:
        raise NotImplementedError

    @abstractmethod
    def get(self, event_id: str) -> Optional[LedgerEvent]:
        raise NotImplementedError

    @abstractmethod
    def query(self, *, event_type: Optional[str] = None, limit: int = 100) -> List[LedgerEvent]:
        raise NotImplementedError
