import json
import subprocess  # noqa: S404
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "backend" / "scripts"


def run_script(name: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        [sys.executable, str(SCRIPTS / name), *args], cwd=ROOT, capture_output=True, text=True, check=False,
    )


def test_archives_replay_without_egress(tmp_path: Path) -> None:
    run = run_script("cache_replay.py", "--out-dir", str(tmp_path))
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout) == {"benchmark_cases": 15, "scenarios": 5, "new_remote_calls": 0}
    for name in ("benchmark-replay.md", "scenario-replay.md"):
        assert "Controller protocol: `cloak-core-" in (tmp_path / name).read_text()


@pytest.mark.parametrize("suite", ["benchmark", "scenario"])
def test_missing_archive_fails_closed(tmp_path: Path, suite: str) -> None:
    run = run_script("cache_replay.py", "--out-dir", str(tmp_path), f"--{suite}-results", str(tmp_path / "missing"))
    assert run.returncode != 0
    assert "archive did not match" in run.stderr
    assert not list(tmp_path.glob("*.md"))


def test_guard_rejects_caught_socket_attempt() -> None:
    run = subprocess.run(  # noqa: S603
        [
            sys.executable,
            "-c",
            "import socket; from cache_replay import OfflineGuard\n"
            "guard = OfflineGuard()\n"
            "try: socket.socket()\n"
            "except RuntimeError: pass\n"
            "guard.verify()",
        ],
        cwd=SCRIPTS, capture_output=True, text=True, check=False,
    )
    assert run.returncode != 0
    assert "An offline evaluation attempted network activity." in run.stderr


def test_ladder_report_distinguishes_simulated_checks(tmp_path: Path) -> None:
    report = tmp_path / "ladder.json"
    run = run_script("offline_ladder.py", "--fake-l2-l3", "--report", str(report))
    assert run.returncode == 0, run.stderr
    result = json.loads(report.read_text())
    assert result["new_remote_calls"] == 0
    assert len(result["cases"]) == 20
    assert "not model quality evidence" in result["mode"]
    assert result["tier_counts"]["L3"] == {"skipped": 15, "hold": 5}
    assert all(len(row["tiers"]) == 4 for row in result["cases"])
