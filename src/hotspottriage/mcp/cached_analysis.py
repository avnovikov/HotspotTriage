"""Cache-backed block analysis entry points (no FastMCP / ``mcp_server`` imports)."""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from hotspottriage import cache as ht_cache
from hotspottriage import stats
from hotspottriage.mcp.analyze_args import resolve_analyze_inputs
from hotspottriage.mcp.analyze_metadata import build_analyze_metadata
from hotspottriage.mcp.analyze_orchestration import run_live_analysis, run_snapshot_compare
from hotspottriage.mcp.analyze_request import AnalyzeRequest
from hotspottriage.mcp.analyze_summary import build_mcp_analyze_summary
from hotspottriage.mcp.block_result_serialization import block_analysis_results_as_dicts
from hotspottriage.mcp.block_row_utils import synthetic_block_row_dicts
from hotspottriage.mcp.cache_warmup import initialize_repository_cache
from hotspottriage.mcp.dashboard_publish import (
    publish_block_metrics_to_dashboard,
    publish_manager_rows_to_dashboard,
)
from hotspottriage.mcp.repo_filter import build_repo_keep_predicate
from hotspottriage.mcp.runtime_state import get_cache_manager, get_dashboard_instance


def format_block_analysis_payload(
    analysis_root: str,
    cfg: dict[str, Any],
    results_full: list[stats.Statistic],
    *,
    compact: bool,
    progress_callback: Callable[[str, int, int], None] | None,
    deltas: dict[str, Any] | None = None,
    head_sha: str | None = None,
    git_repo: Path | None = None,
    snapshot_commit_full: str | None = None,
    include_summary: bool = False,
) -> dict[str, Any]:
    """Publish + limit + cache + optional compact rows (shared MCP analyze path)."""
    publish_block_metrics_to_dashboard(
        analysis_root,
        results_full,
        cfg,
        get_dashboard_instance=get_dashboard_instance,
    )
    results = stats.sort_and_limit(results_full, by=cfg["sort"], limit=cfg["limit"])

    if git_repo is not None and snapshot_commit_full is None:
        # Live local analysis already filled this manager. Don't rerun bounded churn.
        get_cache_manager(git_repo).flush()
        cache_info = ht_cache.block_cache_stats(git_repo)
    else:
        cache_info = initialize_repository_cache(
            analysis_root,
            cfg,
            get_cache_manager=get_cache_manager,
            progress_callback=progress_callback,
        )
    publish_manager_rows_to_dashboard(
        analysis_root,
        cfg,
        get_dashboard_instance=get_dashboard_instance,
        get_cache_manager=get_cache_manager,
        build_keep_predicate=build_repo_keep_predicate,
        synthetic_block_rows=synthetic_block_row_dicts(results_full),
    )

    results_list = block_analysis_results_as_dicts(
        results, compact=compact, merged_config=cfg
    )
    metadata = build_analyze_metadata(
        cfg,
        analysis_root,
        results_full,
        results,
        git_repo=git_repo,
        snapshot_commit_full=snapshot_commit_full,
    )

    out: dict[str, Any] = {
        "metadata": metadata,
        "results": results_list,
        "cache": cache_info,
    }
    if include_summary:
        out["summary"] = build_mcp_analyze_summary(results_full)
    if deltas is not None:
        out["deltas"] = deltas
    if head_sha is not None:
        out["head_sha"] = head_sha
    return out


def run_cached_block_analysis_impl(req: AnalyzeRequest) -> dict[str, Any]:
    """Run cache-backed block analysis from a typed :class:`AnalyzeRequest`."""
    inputs = resolve_analyze_inputs(
        req.target,
        path_filter=req.path_filter,
        score_metrics=req.score_metrics,
        limit=req.limit,
        since=req.since,
        until=req.until,
        respect_gitignore=req.respect_gitignore,
        ignore_dir=req.ignore_dir,
        similarity=req.similarity,
        compact=req.compact,
        sort=req.sort,
        config_overrides=req.config_overrides,
        before_sha=req.before_sha,
        after_sha=req.after_sha,
        include_summary=req.include_summary,
    )

    if inputs.before_sha and inputs.after_sha:
        after_rows, deltas, after_resolved = run_snapshot_compare(inputs)
        return format_block_analysis_payload(
            str(inputs.local_repo),
            inputs.cfg,
            after_rows,
            compact=inputs.compact,
            progress_callback=req.progress_callback,
            deltas=deltas,
            head_sha=after_resolved,
            git_repo=inputs.local_repo,
            snapshot_commit_full=after_resolved,
            include_summary=inputs.include_summary,
        )

    results_full, head_sha_val, deltas = run_live_analysis(
        inputs,
        get_cache_manager=get_cache_manager,
        progress_callback=req.progress_callback,
    )

    return format_block_analysis_payload(
        inputs.analysis_root,
        inputs.cfg,
        results_full,
        compact=inputs.compact,
        progress_callback=req.progress_callback,
        deltas=deltas,
        head_sha=head_sha_val,
        git_repo=inputs.local_repo,
        snapshot_commit_full=None,
        include_summary=inputs.include_summary,
    )


def run_cached_block_analysis_dict(
    target: str,
    *,
    filter: str | None = None,
    score_metrics: str | None = None,
    limit: int | None = None,
    since: str | None = None,
    until: str | None = None,
    respect_gitignore: bool = True,
    ignore_dir: str | None = None,
    similarity: bool | None = None,
    compact: bool = True,
    sort: str = "score",
    progress_callback: Callable[[str, int, int], None] | None = None,
    config_overrides: dict[str, Any] | None = None,
    before_sha: str | None = None,
    after_sha: str | None = None,
    include_summary: bool = False,
) -> dict[str, Any]:
    """Block-level analysis + cache warm-up; returns dict with ``metadata``, ``results``, ``cache``.

    Optional ``progress_callback(label, done, total)`` mirrors
    :func:`hotspottriage.stats.build_block_stats` progress events.

    Local repositories record a **revision snapshot** on each successful analyze
    (``revisions.pkl``).  ``before_sha`` / ``after_sha`` compare cached snapshots
    only — HotspotTriage never checks out another revision.
    """
    req = AnalyzeRequest.from_tool_kwargs(
        target,
        filter=filter,
        score_metrics=score_metrics,
        limit=limit,
        since=since,
        until=until,
        respect_gitignore=respect_gitignore,
        ignore_dir=ignore_dir,
        similarity=similarity,
        compact=compact,
        sort=sort,
        progress_callback=progress_callback,
        config_overrides=config_overrides,
        before_sha=before_sha,
        after_sha=after_sha,
        include_summary=include_summary,
    )
    return run_cached_block_analysis_impl(req)
