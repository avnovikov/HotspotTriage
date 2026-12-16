import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

from hotspottriage.block_churn import compute_one
from hotspottriage.churn import compute_churn
from tests.fixtures.build_repo import build_repo


def _expected_churn_via_git(repo: Path) -> dict[str, int]:
    """Recompute the same numstat sum via a separate git invocation, to assert
    the implementation matches what git itself reports."""
    out = subprocess.run(
        ["git", "-C", str(repo), "log", "--format=", "--numstat"],
        check=True, capture_output=True, text=True,
    ).stdout
    counts: dict[str, int] = {}
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) != 3:
            continue
        a, d, p = parts
        if a == "-" or d == "-":
            continue
        counts[p] = counts.get(p, 0) + int(a) + int(d)
    return counts


def test_churn_sums_lines_added_and_deleted(tmp_path: Path):
    repo = build_repo(tmp_path / "r")
    churn = compute_churn(repo)
    assert churn == _expected_churn_via_git(repo)
    # All three fixture files should have non-zero churn (each had at least one commit).
    assert churn["a.py"] > 0 and churn["b.py"] > 0 and churn["c/d.py"] > 0
    # a.py was edited in 4 commits and accumulates more changes than b.py (1 commit).
    assert churn["a.py"] > churn["b.py"]


def test_churn_skips_binary_files(tmp_path: Path):
    repo = build_repo(tmp_path / "r")
    # Add a binary file.
    (repo / "x.bin").write_bytes(b"\x00\x01\x02\x03" * 32)
    subprocess.run(["git", "-C", str(repo), "add", "x.bin"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "bin"], check=True)
    churn = compute_churn(repo)
    assert "x.bin" not in churn


def test_churn_since_filters_recent_commits(tmp_path: Path):
    repo = build_repo(tmp_path / "r")
    churn = compute_churn(repo, since="2099-01-01")
    assert churn == {}


def test_date_only_since_starts_at_local_midnight(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TZ", "EST5")
    # Freeze Git's clock at noon EST to reproduce its bare-date cutoff.
    now = datetime(2025, 1, 1, 17, tzinfo=timezone.utc)
    monkeypatch.setenv("GIT_TEST_DATE_NOW", str(int(now.timestamp())))

    def git(*args: str) -> None:
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)

    git("init", "-q")
    git("config", "user.name", "Test")
    git("config", "user.email", "test@example.com")
    git("config", "commit.gpgsign", "false")

    for value, committed_at in enumerate(
        ["2025-01-01T04:59:59Z", "2025-01-01T05:00:00Z", "2025-01-01T06:00:00Z"]
    ):
        monkeypatch.setenv("GIT_AUTHOR_DATE", committed_at)
        monkeypatch.setenv("GIT_COMMITTER_DATE", committed_at)
        (tmp_path / "a.py").write_text(f"def f():\n    return {value}\n")
        git("add", "a.py")
        git("commit", "-qm", f"Change {value}")

    # Include the midnight and later edits (each +1/-1), but not the previous day.
    assert compute_churn(tmp_path, since="2025-01-01") == {"a.py": 4}
    assert compute_one(tmp_path, "a.py", 1, 2, "2025-01-01", None) == 4


@pytest.mark.parametrize("since", ["2025-01-01T00:00:00Z", "2025-01-01 12:00", "2 days ago"])
def test_churn_passes_other_since_and_until_syntax_to_git(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, since: str
) -> None:
    git_calls: list[list[str]] = []

    def capture_git(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        git_calls.append(command)
        return subprocess.CompletedProcess(command, 0, stdout="")

    monkeypatch.setattr(subprocess, "run", capture_git)
    until = "2025-01-02"
    compute_churn(tmp_path, since=since, until=until)
    compute_one(tmp_path, "a.py", 1, 2, since, until)

    assert [command[-2:] for command in git_calls] == [[f"--since={since}", f"--until={until}"]] * 2
