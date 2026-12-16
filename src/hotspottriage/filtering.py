"""Glob filtering with the original tool's AND semantics.

Each pattern is treated independently. A leading `!` negates that single
pattern. A file is kept iff it satisfies *all* patterns (AND), matching the
behaviour of the original `code-complexity` tool which calls
`micromatch.isMatch(file, pattern)` for every pattern and ANDs the results.

Tokens passed to :func:`make_filter` are normalised via
:func:`normalize_filter_pattern` (backslashes to ``/``, repeated leading
``./`` stripped) so repo-relative paths like ``tests/a.py`` match patterns such
as ``./tests/**``.

Directory ignores (`ignore_directories`) drop any tracked path whose
relative path equals a prefix or starts with ``prefix + '/'``.

Gitignore-style rules (`.gitignore`, nested ``**/.gitignore``, and
``.git/info/exclude``) are applied to **tracked** paths the same way git
would for an untracked file: last matching pattern wins, including ``!``
negation. This excludes e.g. vendored trees that remain tracked but are
listed in ``.gitignore``.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Iterable, Iterator, Literal, Mapping, get_args

import pathspec

from hotspottriage.statistic_row import Statistic

FilterMode = Literal["auto", "all", "any"]
FILTER_MODES = get_args(FilterMode)


def normalize_filter_pattern(pattern: str) -> str:
    """Normalise one gitignore-style filter token for repo-relative paths.

    Strips leading ``./`` segments (any repetition), converts backslashes to
    ``/``, and preserves a leading ``!`` negation on the remainder. A lone ``/``
    anchor (e.g. ``/tests/**``) is preserved.
    """
    raw = pattern.strip().replace("\\", "/")
    if not raw:
        return ""
    negated = raw.startswith("!")
    body = raw[1:].strip() if negated else raw
    while body.startswith("./"):
        body = body[2:]
    return f"!{body}" if negated else body


def _compile_one(pattern: str) -> tuple[pathspec.PathSpec, bool]:
    negated = pattern.startswith("!")
    if negated:
        pattern = pattern[1:]
    spec = pathspec.PathSpec.from_lines("gitignore", [pattern])
    return spec, negated


def _compile_patterns(patterns: Iterable[str]) -> list[tuple[pathspec.PathSpec, bool]]:
    compiled: list[tuple[pathspec.PathSpec, bool]] = []
    for p in patterns:
        if not p or not str(p).strip():
            continue
        norm = normalize_filter_pattern(p)
        if not norm:
            continue
        compiled.append(_compile_one(norm))
    return compiled


def make_filter(patterns: Iterable[str]) -> Callable[[str], bool]:
    """Return a predicate over POSIX-style relative paths."""
    compiled = _compile_patterns(patterns)

    def keep(path: str) -> bool:
        return all((spec.match_file(path) ^ negated) for spec, negated in compiled)

    return keep


def make_configured_glob_filter(cfg: Mapping[str, Any]) -> Callable[[str], bool]:
    """Match configured globs; any-mode ORs positives without relaxing exclusions."""
    patterns = cfg["filter"]
    required = [] if cfg["no_default_filter"] else [cfg["default_filter"]]
    if cfg.get("filter_mode") != "any":
        return make_filter([*patterns, *required])

    compiled = _compile_patterns(patterns)
    include = [spec for spec, negated in compiled if not negated]
    exclude = [spec for spec, negated in compiled if negated]
    keep_required = make_filter(required)

    def keep(path: str) -> bool:
        return (
            keep_required(path)
            and not any(spec.match_file(path) for spec in exclude)
            and (not include or any(spec.match_file(path) for spec in include))
        )

    return keep


def empty_filter_warning(
    explicit_patterns: Iterable[str], rows: Iterable[Statistic], *, match_any: bool = False
) -> str | None:
    """Explain an empty block result when an explicit filter was applied."""
    if not any(pattern and pattern.strip() for pattern in explicit_patterns):
        return None
    if any(row.score_band != "aggregate" for row in rows):
        return None
    if match_any:
        return "Filter yielded 0 block rows. Check the include globs, exclusions, and default filter."
    return (
        "Filter yielded 0 block rows. Check the paths and glob syntax; "
        "glob filters combine patterns with AND."
    )


# --- Directory prefix ignores ---------------------------------------------


def normalize_directory_prefix(raw: str) -> str:
    """Normalise a user-supplied directory prefix to a POSIX path with no
    leading/trailing slashes, no `.` / `..` segments, and no backslashes.

    Raises ValueError with an actionable message on unsafe or empty input.
    """
    s = raw.strip().replace("\\", "/")
    if not s:
        raise ValueError("ignore_directories entry must be non-empty")
    while s.startswith("./"):
        s = s[2:]
    s = s.strip("/")
    if not s:
        raise ValueError("ignore_directories entry must not resolve to empty")
    parts = PurePosixPath(s).parts
    if ".." in parts:
        raise ValueError(
            f"ignore_directories entry must not contain '..'; got {raw!r}"
        )
    return str(PurePosixPath(*parts))


def is_under_directory_prefix(rel_posix: str, prefix: str) -> bool:
    """True if ``rel_posix`` is exactly ``prefix`` or lives under it."""
    if rel_posix == prefix:
        return True
    return rel_posix.startswith(prefix + "/")


def is_ignored_by_directory_prefixes(rel_posix: str, prefixes: Iterable[str]) -> bool:
    """True when ``rel_posix`` falls under any normalised prefix."""
    for p in prefixes:
        if is_under_directory_prefix(rel_posix, p):
            return True
    return False


# --- Gitignore rules on tracked paths -------------------------------------


def _rel_suffix_under_anchor(rel_posix: str, anchor: str) -> str | None:
    """Return the part of ``rel_posix`` relative to ``anchor``, or None if the
    path does not live under ``anchor`` (so that anchor's .gitignore does not
    apply). ``anchor`` is a normalised POSIX path without trailing slash, or
    the empty string for the repo root."""
    if anchor == "":
        return rel_posix
    if rel_posix == anchor:
        return ""
    if rel_posix.startswith(anchor + "/"):
        return rel_posix[len(anchor) + 1 :]
    return None


def _dir_ancestors_posix(dir_posix: str) -> list[str]:
    """Return ['', 'a', 'a/b', ...] for dir_posix == 'a/b' (root '' first)."""
    if not dir_posix:
        return [""]
    parts = dir_posix.split("/")
    out: list[str] = [""]
    for i in range(len(parts)):
        out.append("/".join(parts[: i + 1]))
    return out


def _iter_gitignore_rule_lines(repo: Path, rel_file_posix: str) -> Iterator[tuple[str, str]]:
    """Yield ``(anchor, raw_line)`` for every rule line that applies to
    ``rel_file_posix``, in evaluation order (later lines override earlier ones,
    and later files override earlier files for matching lines)."""
    parent = str(PurePosixPath(rel_file_posix).parent)
    if parent == ".":
        parent = ""
    anchors = _dir_ancestors_posix(parent)

    seen_paths: set[Path] = set()

    def _emit_file(gi_path: Path, anchor: str) -> Iterator[tuple[str, str]]:
        if gi_path in seen_paths or not gi_path.is_file():
            return
        seen_paths.add(gi_path)
        try:
            text = gi_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return
        for line in text.splitlines():
            yield anchor, line

    # Root .gitignore + info/exclude first (anchor '').
    yield from _emit_file(repo / ".gitignore", "")
    yield from _emit_file(repo / ".git" / "info" / "exclude", "")

    # Nested: shallow to deep.
    for anchor in anchors[1:]:
        yield from _emit_file(repo / anchor / ".gitignore", anchor)


@lru_cache(maxsize=4096)
def _single_pattern_spec(pattern_body: str) -> pathspec.PathSpec:
    return pathspec.PathSpec.from_lines("gitignore", [pattern_body])


def is_ignored_by_gitignore(repo: Path, rel_posix: str) -> bool:
    """Return True if ``rel_posix`` (POSIX, relative to repo root) would be
    ignored by the aggregate gitignore rules that apply to that path.

    This mirrors git's "last match wins" semantics, including ``!`` negation,
    but evaluates against **tracked** paths (``git check-ignore`` would not
    flag them).
    """
    rel_posix = rel_posix.replace("\\", "/")
    last_ignored: bool | None = None
    for anchor, raw in _iter_gitignore_rule_lines(repo, rel_posix):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        negated = line.startswith("!")
        body = line[1:].strip() if negated else line
        if not body:
            continue
        suffix = _rel_suffix_under_anchor(rel_posix, anchor)
        if suffix is None:
            continue
        spec = _single_pattern_spec(body)
        if spec.match_file(suffix):
            last_ignored = not negated
    return bool(last_ignored)


def block_row_repo_file(path: str) -> str:
    """Repo-relative file segment of a block ``path`` (``file.py::symbol`` → ``file.py``)."""
    p = str(path).replace("\\", "/").strip()
    if "::" in p:
        return p.split("::", 1)[0]
    return p


def filter_block_rows_excluding_gitignore(
    repo: Path,
    rows: list[dict],
    *,
    respect_gitignore: bool = True,
) -> list[dict]:
    """Drop block-cache dict rows whose file path is gitignored.

    Synthetic rows (file segment starting with ``__``) are kept. When
    ``respect_gitignore`` is False, *rows* is returned unchanged (shallow copy
    of the list). Used at cache **save/load** so ignored paths never stay in
    ``blocks.pkl``.
    """
    if not respect_gitignore:
        return list(rows)
    kept: list[dict] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        raw_path = row.get("path")
        if raw_path is None:
            kept.append(row)
            continue
        file_rel = block_row_repo_file(str(raw_path))
        if file_rel.startswith("__"):
            kept.append(row)
            continue
        if file_rel and is_ignored_by_gitignore(repo, file_rel):
            continue
        kept.append(row)
    return kept


def make_tracked_path_predicate(
    repo: Path,
    *,
    glob_keep: Callable[[str], bool],
    ignore_directories: Iterable[str],
    respect_gitignore: bool,
) -> Callable[[str], bool]:
    """Combine glob AND-filter, directory-prefix ignores, and gitignore rules.

    ``glob_keep`` is typically ``make_filter(patterns)`` from the CLI/config
    glob list. A path is kept iff ``glob_keep`` is True, it is not under any
    ``ignore_directories`` prefix, and (when ``respect_gitignore``) gitignore
    rules do not mark it ignored.
    """
    prefixes = [normalize_directory_prefix(p) for p in ignore_directories]

    def keep(rel_posix: str) -> bool:
        rel_posix = rel_posix.replace("\\", "/")
        if not glob_keep(rel_posix):
            return False
        if is_ignored_by_directory_prefixes(rel_posix, prefixes):
            return False
        if respect_gitignore and is_ignored_by_gitignore(repo, rel_posix):
            return False
        return True

    return keep
