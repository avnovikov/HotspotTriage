"""Local-repo cache inspection helpers (no FastMCP / dashboard imports)."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from hotspottriage import cache as _cache
from hotspottriage.mcp.errors import mcp_classify_exception, mcp_tool_error
from hotspottriage.mcp.local_target import local_repo_path_or_error

logger = logging.getLogger(__name__)


def inspect_cache(target: str) -> dict[str, Any]:
    """Return cache statistics or a structured error for an explicit target."""
    try:
        repo = local_repo_path_or_error(
            target,
            tool="cache_status",
            remote_message=(
                "cache_status requires a local repository path, not a remote URL"
            ),
        )
        if isinstance(repo, str):
            return json.loads(repo)
        return cache_status_payload(repo)
    except Exception as exc:
        if not isinstance(exc, ValueError):
            logger.exception("Cache status check failed")
        code, message, details = mcp_classify_exception(exc)
        return json.loads(mcp_tool_error(code, message, details=details))


def cache_status_payload(repo_path: Path) -> dict[str, Any]:
    """Return cache statistics for a local repository path."""
    cache_dir = _cache.cache_path_for(repo_path)

    if not cache_dir.exists():
        return {
            "status": "empty",
            "message": "No cache directory found",
            "cache_dir": str(cache_dir),
            "entries": 0,
            "size_bytes": 0,
        }

    cache_file = cache_dir / _cache._CACHE_FILE
    entries = 0
    size_bytes = 0

    if cache_file.exists():
        size_bytes = cache_file.stat().st_size
        rows = _cache.load_block_results(repo_path)
        entries = len(rows) if rows else 0

    return {
        "status": "ok",
        "cache_dir": str(cache_dir),
        "entries": entries,
        "size_bytes": size_bytes,
        "cache_file": str(cache_file) if cache_file.exists() else None,
    }
