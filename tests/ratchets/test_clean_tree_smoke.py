"""The clean tree smoke renders the page cut off from the machine's data and the network."""
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SMOKE = REPO_ROOT / "scripts" / "clean_tree_smoke.py"
# Windows-only flag; 0 elsewhere keeps the suite runnable on macOS and Linux.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _run(env: dict[str, str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SMOKE)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, "PYTHONUTF8": "1", **env},
        timeout=120,
        creationflags=NO_WINDOW,
    )


def test_without_a_scratch_folder_the_smoke_refuses_to_run():
    result = _run({"CLEAN_TREE_DATA_DIR": ""})
    assert result.returncode == 2
    assert "CLEAN_TREE_DATA_DIR" in result.stderr


def test_the_page_renders_on_scratch_data_with_no_outbound_network(tmp_path):
    result = _run({"CLEAN_TREE_DATA_DIR": str(tmp_path)})
    assert result.returncode == 0, result.stderr[-3000:]
    assert (tmp_path / "accounting.db").exists()
    assert (tmp_path / "logs" / "stripe_automation.log").exists()
    assert "outbound lookup of api.frankfurter.app refused" in result.stderr + result.stdout
