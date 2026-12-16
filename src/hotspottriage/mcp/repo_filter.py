"""MCP analyze: build a tracked-file predicate from config ``filter`` tokens."""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from hotspottriage import filtering
from hotspottriage.mcp.filter_paths import legacy_literal_filter_paths, normalize_filter_path


def build_repo_keep_predicate(repo: Path, cfg: dict[str, Any]) -> Callable[[str], bool]:
    """Build tracked-path predicate with MCP-friendly multi-file filter handling."""
    literal_paths = legacy_literal_filter_paths(cfg)
    if literal_paths:
        allowed_paths = {normalize_filter_path(p) for p in literal_paths}

        def glob_keep(rel_posix: str) -> bool:
            return normalize_filter_path(rel_posix) in allowed_paths

    else:
        glob_keep = filtering.make_configured_glob_filter(cfg)

    return filtering.make_tracked_path_predicate(
        repo,
        glob_keep=glob_keep,
        ignore_directories=cfg["ignore_directories"],
        respect_gitignore=cfg["respect_gitignore"],
    )
