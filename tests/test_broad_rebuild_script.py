"""The broad price rebuild script (S08-P08 rebuild, 2026-11-13): paper and read-only, the studies' own universe file,
never the step that rewrites that dated file, and it resumes instead of starting over."""
from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "broad_rebuild_when_ready.sh"


def code_lines() -> str:
    return "\n".join(line for line in SCRIPT.read_text(encoding="utf-8").splitlines() if not line.lstrip().startswith("#"))


def test_the_rebuild_is_valid_shell_and_executable() -> None:
    assert subprocess.run(["bash", "-n", str(SCRIPT)], capture_output=True).returncode == 0
    assert SCRIPT.stat().st_mode & 0o111


def test_the_rebuild_reloads_the_studies_universe_and_never_rewrites_it() -> None:
    code = code_lines()
    assert "--universe docs/research/BROAD_UNIVERSE_2026-10-12.csv" in code
    assert "build_broad_universe" not in code  # that step would overwrite the dated universe file
    assert '--db "$DATA/broad.duckdb"' in code and "--skip-loaded" in code


def test_the_rebuild_is_paper_and_read_only() -> None:
    code = code_lines()
    assert "--live" not in code and "4001" not in code  # the live Gateway's port and flag never appear
    assert "set -o pipefail" in code  # a failed load is seen through tee, so it retries instead of saying done


def test_a_second_copy_exits_while_the_first_runs(tmp_path) -> None:
    """2026-11-15: the operator double-clicked the shortcut again while the first copy ran; two loaders would fight over
    broad.duckdb's write lock. A live lock owner makes the second copy say so and exit 0, before any IBKR call."""
    logs = tmp_path / "velocity-data" / "logs"
    lock = logs / ".broad_rebuild.lock"
    lock.mkdir(parents=True)
    (lock / "pid").write_text(str(subprocess.Popen(["sleep", "30"]).pid))
    out = subprocess.run(["bash", str(SCRIPT)], capture_output=True, text=True, timeout=20,
                         env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"})
    assert out.returncode == 0 and "already running" in out.stdout
    assert lock.exists()  # the running copy's lock is left alone
