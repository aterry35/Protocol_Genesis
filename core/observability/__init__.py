from __future__ import annotations

import os
import threading
from typing import Optional

from .store import ObservabilityStore

_STORE_LOCK = threading.Lock()
_STORE_SINGLETON: Optional[ObservabilityStore] = None


def observability_enabled() -> bool:
    raw = (os.getenv("GENESIS_OBSERVABILITY_ENABLED", "1") or "1").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def get_observability_store() -> Optional[ObservabilityStore]:
    global _STORE_SINGLETON
    if not observability_enabled():
        return None
    if _STORE_SINGLETON is not None:
        return _STORE_SINGLETON
    with _STORE_LOCK:
        if _STORE_SINGLETON is None:
            try:
                _STORE_SINGLETON = ObservabilityStore()
            except Exception:
                # Never break Genesis runtime due to observability init failure.
                _STORE_SINGLETON = None
        return _STORE_SINGLETON

