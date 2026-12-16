import subprocess
from pathlib import Path

import pytest

from hotspottriage.filtering import (
    filter_block_rows_excluding_gitignore,
    is_ignored_by_directory_prefixes,
    is_ignored_by_gitignore,
    make_configured_glob_filter,
    make_filter,
    make_tracked_path_predicate,
    normalize_directory_prefix,
    normalize_filter_pattern,
)
from tests.fixtures.build_repo import build_repo


def test_normalize_filter_pattern_strips_dot_slash_and_backslashes():
    assert normalize_filter_pattern("./tests/**") == "tests/**"
    assert normalize_filter_pattern("././pkg/foo.py") == "pkg/foo.py"
    assert normalize_filter_pattern(".\\src\\x.py") == "src/x.py"
    assert normalize_filter_pattern("!./vendor/**") == "!vendor/**"
    assert normalize_filter_pattern("!././x.py") == "!x.py"


def test_make_filter_accepts_dot_slash_patterns():
    keep = make_filter(["./tests/**", "**/*.py"])
    assert keep("tests/a.py")
    assert not keep("pkg/tests/a.py")


def test_no_patterns_keeps_everything():
    keep = make_filter([])
    assert keep("a.py")
    assert keep("src/x/y.py")


@pytest.mark.parametrize("no_default_filter", [False, True])
def test_any_filter_ors_only_positive_user_patterns(no_default_filter):
    keep = make_configured_glob_filter({
        "filter": [" **/app.*", "**/runner.py", "./!vendor/**", "./"],
        "filter_mode": "any",
        "default_filter": "**/*.py",
        "no_default_filter": no_default_filter,
    })
    assert keep("pkg/app.py")
    assert keep("runner.py")
    assert not keep("vendor/app.py")
    assert not keep("other.py")
    assert keep("app.js") is no_default_filter


def test_any_filter_with_only_exclusions_keeps_other_paths():
    keep = make_configured_glob_filter({
        "filter": ["!vendor/**", ""],
        "filter_mode": "any",
        "default_filter": "**/*.py",
        "no_default_filter": False,
    })
    assert keep("pkg/app.py")
    assert not keep("vendor/app.py")
    assert not keep("pkg/app.js")


def test_single_recursive_glob():
    keep = make_filter(["**/*.py"])
    assert keep("a.py")
    assert keep("src/x/y.py")
    assert not keep("a.js")
    assert not keep("README.md")


def test_top_level_only_glob():
    # `*.py` is a single-segment glob; pathspec gitwildmatch interprets a bare
    # filename without slashes as matching at any depth, like gitignore. To
    # match top-level only, callers should prefix with `/` or use an explicit
    # path. This test pins the behaviour we ship with.
    keep = make_filter(["*.py"])
    assert keep("a.py")
    assert keep("src/x.py")  # gitignore-style: bare name matches everywhere


def test_and_semantics_with_negation():
    keep = make_filter(["src/**", "!src/front/**"])
    assert keep("src/foo.py")
    assert keep("src/lib/bar.py")
    assert not keep("src/front/x.py")
    assert not keep("README.md")  # fails first pattern


def test_multiple_positive_patterns_must_all_match():
    keep = make_filter(["src/**", "**/*.py"])
    assert keep("src/x.py")
    assert not keep("src/x.txt")  # fails 2nd pattern
    assert not keep("docs/x.py")  # fails 1st pattern


# --- directory prefixes ---------------------------------------------------


def test_normalize_directory_prefix_strips_slashes():
    assert normalize_directory_prefix(" /vendor/ ") == "vendor"


def test_normalize_directory_prefix_rejects_dotdot():
    with pytest.raises(ValueError, match=r"\.\."):
        normalize_directory_prefix("foo/../bar")


def test_is_ignored_by_directory_prefixes():
    assert is_ignored_by_directory_prefixes("vendor/pkg/x.py", ["vendor"])
    assert is_ignored_by_directory_prefixes("vendor", ["vendor"])
    assert not is_ignored_by_directory_prefixes("src/vendor/x.py", ["vendor"])


# --- gitignore on tracked paths -------------------------------------------


def test_gitignore_excludes_tracked_file(tmp_path: Path):
    repo = build_repo(tmp_path / "r")
    (repo / ".gitignore").write_text("b.py\n")
    subprocess.run(["git", "-C", str(repo), "add", ".gitignore"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "gitignore"], check=True)

    assert is_ignored_by_gitignore(repo, "b.py")
    assert not is_ignored_by_gitignore(repo, "a.py")


def test_nested_gitignore_applies_to_suffix(tmp_path: Path):
    repo = build_repo(tmp_path / "r")
    sub = repo / "pkg"
    sub.mkdir()
    (sub / "hidden.py").write_text("x = 1\n")
    subprocess.run(["git", "-C", str(repo), "add", "pkg/hidden.py"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "pkg"], check=True)

    (sub / ".gitignore").write_text("hidden.py\n")
    subprocess.run(["git", "-C", str(repo), "add", "pkg/.gitignore"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "nested gi"], check=True)

    assert is_ignored_by_gitignore(repo, "pkg/hidden.py")


def test_make_tracked_path_predicate_combines_globs_and_gitignore(tmp_path: Path):
    repo = build_repo(tmp_path / "r")
    (repo / ".gitignore").write_text("b.py\n")
    subprocess.run(["git", "-C", str(repo), "add", ".gitignore"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "gitignore"], check=True)

    glob_keep = make_filter(["**/*.py"])
    keep = make_tracked_path_predicate(
        repo,
        glob_keep=glob_keep,
        ignore_directories=["c"],
        respect_gitignore=True,
    )
    assert keep("a.py")
    assert not keep("b.py")  # gitignore
    assert not keep("c/d.py")  # directory prefix


def test_filter_block_rows_excluding_gitignore_drops_ignored(tmp_path: Path):
    repo = build_repo(tmp_path / "r")
    (repo / ".gitignore").write_text("b.py\n")
    rows = [
        {"path": "a.py::f", "churn": 1},
        {"path": "b.py::g", "churn": 2},
        {"path": "__similarity__", "churn": 0},
    ]
    kept = filter_block_rows_excluding_gitignore(repo, rows)
    paths = {r["path"] for r in kept}
    assert paths == {"a.py::f", "__similarity__"}


def test_filter_block_rows_excluding_gitignore_can_be_disabled(tmp_path: Path):
    repo = build_repo(tmp_path / "r")
    (repo / ".gitignore").write_text("b.py\n")
    rows = [{"path": "b.py::g", "churn": 2}]
    kept = filter_block_rows_excluding_gitignore(
        repo, rows, respect_gitignore=False
    )
    assert kept == rows
