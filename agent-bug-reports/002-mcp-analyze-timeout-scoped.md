---
title: "bug: MCP analyze often times out on scoped package filters (agent clients)"
labels: bug
---

## Summary

Cursor / agent MCP calls to `analyze` with a tight `filter` (single package glob) and optional `since` + `similarity: true` frequently hit the client MCP timeout, while the same scope via CLI (`python -m hotspottriage …`) completes. Agents then fall back to CLI or abort; no partial result or progress is returned on the MCP channel.

## Repro shape

1. MCP `analyze` with e.g. `filter: "BusinessGlossaryKG/governance/**/*.py"`, `since: "<today>"`, `similarity: true`, `compact: true`
2. Wait for client timeout (often ~60–120s depending on host)
3. Same invocation via CLI against the same checkout finishes and writes JSON

## Impact

Agents cannot reliably use the MCP path for day-of triage; CLI workarounds lose the integrated tool UX and make `since`/`filter` mistakes harder to notice.

## Suggested directions

- Stream / checkpoint progress on long runs
- Default `similarity: false` for MCP unless asked (cheaper)
- Return a structured "still running / use cache" error before the client kills the call
- Document expected wall time vs SLOC / similarity for scoped runs

## Notes

Related: empty multi-glob results are already tracked in #190 (AND semantics). This issue is specifically about **wall-clock / MCP transport timeout**, not zero rows.
