---
title: "bug: bare YYYY-MM-DD since makes git treat today as now → churn=0 for same-day edits"
labels: bug
---

## Summary

Passing `since: "YYYY-MM-DD"` (CLI `-i` / MCP `since`) forwards the string unchanged to `git log --since=` / `git log -L … --since=`. Git's approxidate for a **bare calendar date** is that date at the **current clock time**, not midnight. For a same-day triage window this excludes every commit earlier today, so block churn silently reports `0` and `churn_burden` drops out of the score.

## Repro (git 2.34.1, observed 2026-12-16)

```bash
# bare date → --max-age ≈ "today at now"
git rev-parse --since=2026-12-16
# → --max-age=<epoch near wall-clock now>

# explicit midnight → start of day
git rev-parse --since=2026-12-16T00:00:00
# → --max-age=<midnight>
```

On a repo with commits earlier the same UTC day:

```bash
git rev-list --count --since=2026-12-16 HEAD          # → 0
git rev-list --count --since=2026-12-16T00:00:00Z HEAD # → N (>0)

# same with -L (what block_churn.compute_one uses):
git log -L56,80:path/to/file.py --format=%h --since=2026-12-16          # empty
git log -L56,80:path/to/file.py --format=%h --since=2026-12-16T00:00:00Z # commits
```

HotspotTriage path: `src/hotspottriage/block_churn.py` (`compute_one` appends `f"--since={since}"` with no normalisation). Same pattern in `churn.py`.

## Impact

Agent / docs workflows that pass `since: "<today's date>"` for "today's work" get **zero churn on every block**, so scores understate risk and `score_driver` never attributes churn. Easy to misread as "no edits" or a cache hit.

## Suggested fix

Normalise bare `YYYY-MM-DD` (and maybe `YYYY-MM-DD HH:MM` without zone) to `YYYY-MM-DDT00:00:00` (local or UTC — document which) before invoking git; and/or document that agents must pass an ISO timestamp or relative form (`16 hours ago`). A unit test that stubs `git rev-parse --since=` would lock the behaviour.

## Environment

- HotspotTriage used via MCP + CLI against a LexVox worktree
- git 2.34.1, Linux, UTC
