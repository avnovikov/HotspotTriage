"""MCP ``analyze`` filter tokens and the legacy exact-path shortcut."""
from __future__ import annotations

from typing import Any

from hotspottriage import filtering


def is_literal_filter_path(pattern: str) -> bool:
    """Return True when *pattern* looks like a concrete path, not a glob."""
    token = pattern.strip()
    if not token or token.startswith("!"):
        return False
    return not any(ch in token for ch in "*?[]{}")


def normalize_filter_path(path: str) -> str:
    """Normalize a filter path to POSIX relative form for exact matching."""
    return filtering.normalize_filter_pattern(path)


def _explicit_filter_patterns(cfg: dict[str, Any]) -> list[str]:
    return [pattern.strip() for pattern in cfg.get("filter", []) if pattern and pattern.strip()]


def _uses_literal_union(patterns: list[str], mode: str) -> bool:
    return mode == "auto" and len(patterns) > 1 and all(map(is_literal_filter_path, patterns))


def legacy_literal_filter_paths(cfg: dict[str, Any]) -> list[str]:
    """Return the exact-path union only in the default MCP mode."""
    patterns = _explicit_filter_patterns(cfg)
    return patterns if _uses_literal_union(patterns, cfg.get("filter_mode", "auto")) else []


def effective_mcp_filter_patterns(cfg: dict[str, Any]) -> list[str]:
    """Return the filter token list actually used by the MCP repo keep predicate."""
    patterns = _explicit_filter_patterns(cfg)
    if _uses_literal_union(patterns, cfg.get("filter_mode", "auto")):
        return patterns
    if not cfg.get("no_default_filter", False):
        df = cfg.get("default_filter")
        if isinstance(df, str) and df.strip():
            patterns.append(df.strip())
    return patterns
