---
title: "enhancement: warn (MCP + CLI) when filter yields 0 rows so agents notice AND/glob mistakes"
labels: enhancement
---

## Summary

When `filter` matches no blocks, HotspotTriage returns a successful payload with `row_count: 0` / empty `results` and no warning. Agents treat that as "nothing hot" instead of "filter excluded everything" (common with multi-glob **AND** — see #190).

## Ask

- Emit a clear warning on stderr (CLI) and in MCP `metadata` (e.g. `warning: "filter matched 0 paths; check AND vs OR / glob syntax"`) when `row_count == 0` and a non-empty filter was applied
- Optionally include `paths_considered` / `filter_mode: and|or` in metadata so clients can self-correct

## Related

- #190 — multiple wildcards → 0 rows (AND)
