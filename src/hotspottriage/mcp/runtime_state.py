"""Process-wide MCP runtime holders (cache managers, optional dashboard).

Kept free of ``mcp_server`` / dashboard imports so analysis and hydrate paths
do not form import cycles with the FastMCP façade.
"""
from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from hotspottriage import cache as _cache

_cache_managers: dict[str, _cache.BlockCacheManager] = {}
_cache_managers_lock = threading.Lock()

_dashboard_getter: Callable[[], Any | None] = lambda: None


def register_dashboard_getter(getter: Callable[[], Any | None]) -> None:
    """Register how to resolve the live dashboard (set from ``mcp_server``)."""
    global _dashboard_getter
    _dashboard_getter = getter


def get_dashboard_instance() -> Any | None:
    """Return the live dashboard instance (or ``None`` if disabled)."""
    return _dashboard_getter()


def get_cache_manager(repo: Path) -> _cache.BlockCacheManager:
    """Return (or create) the BlockCacheManager for *repo* (thread-safe)."""
    key = str(repo.resolve())
    with _cache_managers_lock:
        mgr = _cache_managers.get(key)
        if mgr is None:
            mgr = _cache.BlockCacheManager(repo, flush_interval_s=15.0)
            mgr.start_periodic_flush()
            _cache_managers[key] = mgr
        return mgr


def shutdown_all_cache_managers() -> None:
    """Stop periodic flush on all managers (called at MCP shutdown)."""
    with _cache_managers_lock:
        for mgr in _cache_managers.values():
            mgr.stop()
        _cache_managers.clear()
