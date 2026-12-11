"""The pre-ship gate's vendored ratchet stages fail on a new finding and on "not confirmed".

Each stage runs the vendored script directly: `Invoke-Stage` fails on any non-zero
exit, so exit 1 (a new finding) and exit 3 (a detector that could not run) both stop
the gate, and neither is a pass. The scripts run against throwaway git trees, never
this repo's own.
"""
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
# Windows-only flag; 0 elsewhere keeps the suite runnable on macOS and Linux.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
GATE = REPO_ROOT / "scripts" / "verify-before-ship.ps1"


def _gate_stage_lines() -> list[str]:
    return [
        line
        for line in GATE.read_text(encoding="utf-8").splitlines()
        if line.lstrip().startswith("Invoke-Stage")
    ]


@pytest.mark.parametrize("name", ["static", "comment", "conventions", "docs"])
def test_the_gate_runs_the_script_directly_on_the_whole_tree(name):
    script = f"{name}_ratchet.py"
    stages = [line for line in _gate_stage_lines() if script in line]
    assert len(stages) == 1
    assert f'"{name} ratchet"' in stages[0]
    assert re.search(rf'&\s+\$py\s+"scripts/{script}"\s*}}', stages[0])


def test_the_gate_runs_the_start_here_ratchet_with_an_empty_baseline():
    stages = [line for line in _gate_stage_lines() if "start_here_ratchet.py" in line]
    assert len(stages) == 1
    assert re.search(r'&\s+\$py\s+"scripts/start_here_ratchet.py"\s*}', stages[0])
    config = tomllib.loads((REPO_ROOT / ".fleet.toml").read_text(encoding="utf-8"))
    assert config["start_here_ratchet"]["enabled"] is True
    assert "exempt" not in config["start_here_ratchet"]
    baseline = REPO_ROOT / config["start_here_ratchet"]["baseline"]
    assert json.loads(baseline.read_text(encoding="utf-8"))["hits"] == []


def test_invoke_stage_fails_on_any_non_zero_exit():
    gate = GATE.read_text(encoding="utf-8")
    assert "$LASTEXITCODE -ne 0" in gate
    assert not re.search(r"\$LASTEXITCODE\s+-eq\s+[123]\b", gate)


@pytest.mark.parametrize("name", ["static", "comment", "conventions", "docs"])
def test_the_script_is_vendored_and_enabled(name):
    config = tomllib.loads((REPO_ROOT / ".fleet.toml").read_text(encoding="utf-8"))
    entry = config["vendored"][f"{name}_ratchet"]
    assert entry["dest"] == f"scripts/{name}_ratchet.py"
    assert re.fullmatch(r"[0-9a-f]{40}", entry["sha"])
    assert (REPO_ROOT / entry["dest"]).is_file()
    assert config[f"{name}_ratchet"]["enabled"] is True


def _tree(tmp_path: Path, name: str, files: dict[str, str], extra_config: str = "") -> Path:
    """A git tree holding the vendored script, an empty baseline and `files`."""
    (tmp_path / "scripts").mkdir()
    script = f"scripts/{name}_ratchet.py"
    (tmp_path / script).write_bytes((REPO_ROOT / script).read_bytes())
    for suffix in ("readers", "state", "scan"):  # the conventions and request-budget ratchets load these siblings
        sibling = REPO_ROOT / f"scripts/{name}_{suffix}.py"
        if sibling.is_file():
            (tmp_path / "scripts" / sibling.name).write_bytes(sibling.read_bytes())
    shared = REPO_ROOT / "scripts" / "ratchet_baseline.py"  # every ratchet loads it to find its baseline
    (tmp_path / "scripts" / shared.name).write_bytes(shared.read_bytes())
    config = f"[{name}_ratchet]\nenabled = true\n" + extra_config
    (tmp_path / ".fleet.toml").write_text(config, encoding="utf-8")
    baseline = f".{name.replace('_', '-')}-ratchet-baseline.json"
    (tmp_path / baseline).write_text('{"version": 1, "entries": []}\n', encoding="utf-8")
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True, creationflags=NO_WINDOW)
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True, creationflags=NO_WINDOW)
    return tmp_path


def _run(tree: Path, name: str, env: dict[str, str] | None = None):
    return subprocess.run(
        [sys.executable, f"scripts/{name}_ratchet.py"],
        cwd=tree,
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONUTF8": "1", **(env or {})},
        timeout=300,
        creationflags=NO_WINDOW,
    )


def test_a_seeded_unused_import_fails_static_by_name(tmp_path):
    tree = _tree(tmp_path, "static", {"seeded.py": "import os\n"})
    result = _run(tree, "static")
    assert result.returncode == 1
    assert "seeded.py" in result.stdout
    assert "F401" in result.stdout


def test_a_missing_detector_is_not_confirmed_never_a_pass(tmp_path):
    tree = _tree(tmp_path, "static", {"clean.py": "x = 1\n"})
    system32 = str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32")
    result = _run(tree, "static", {"PATH": system32})
    assert result.returncode == 3
    assert "NOT CONFIRMED" in result.stdout


def test_a_seeded_issue_reference_fails_comment_by_name(tmp_path):
    tree = _tree(tmp_path, "comment", {"seeded.py": "# fixed in #123\nx = 1\n"})
    result = _run(tree, "comment")
    assert result.returncode == 1
    assert "seeded.py" in result.stdout
    assert "#123" in result.stdout


def test_an_unscannable_file_is_not_confirmed_for_comment(tmp_path):
    tree = _tree(tmp_path, "comment", {"broken.py": "x = (\n"})
    result = _run(tree, "comment")
    assert result.returncode == 3
    assert "NOT CONFIRMED" in result.stdout


_CONVENTION_RULES = 'rules = ["no-window", "logging-not-print", "no-drive-path"]\n'


def test_a_seeded_unflagged_spawn_fails_conventions_by_rule(tmp_path):
    seeded = "import subprocess\nsubprocess.run(['tool'])\n"
    tree = _tree(tmp_path, "conventions", {"seeded.py": seeded}, _CONVENTION_RULES)
    result = _run(tree, "conventions")
    assert result.returncode == 1
    assert "seeded.py" in result.stdout
    assert "[no-window]" in result.stdout


def test_the_compliant_spawn_passes_conventions(tmp_path):
    clean = "import subprocess\nsubprocess.run(['tool'], creationflags=subprocess.CREATE_NO_WINDOW)\n"
    tree = _tree(tmp_path, "conventions", {"clean.py": clean}, _CONVENTION_RULES)
    assert _run(tree, "conventions").returncode == 0


def test_an_unparseable_file_is_not_confirmed_for_conventions(tmp_path):
    tree = _tree(tmp_path, "conventions", {"broken.py": "x = (\n"}, _CONVENTION_RULES)
    result = _run(tree, "conventions")
    assert result.returncode == 3
    assert "NOT CONFIRMED" in result.stdout


def test_the_gate_runs_the_request_budget_ratchet_on_the_whole_tree():
    stages = [line for line in _gate_stage_lines() if "request_budget_ratchet.py" in line]
    assert len(stages) == 1
    assert '"request budget ratchet"' in stages[0]
    assert re.search(r'&\s+\$py\s+"scripts/request_budget_ratchet.py"\s*}', stages[0])


def test_the_request_budget_scripts_are_vendored_and_enabled():
    config = tomllib.loads((REPO_ROOT / ".fleet.toml").read_text(encoding="utf-8"))
    for key in ("request_budget_ratchet", "request_budget_scan"):
        entry = config["vendored"][key]
        assert entry["dest"] == f"scripts/{key}.py"
        assert re.fullmatch(r"[0-9a-f]{40}", entry["sha"])
        assert (REPO_ROOT / entry["dest"]).is_file()
    assert config["request_budget_ratchet"]["enabled"] is True


def test_a_seeded_fast_loop_fails_request_budget_by_rule(tmp_path):
    seeded = "import time\n\n\ndef watch():\n    while True:\n        time.sleep(1)\n"
    tree = _tree(tmp_path, "request_budget", {"src/seeded.py": seeded})
    result = _run(tree, "request_budget")
    assert result.returncode == 1
    assert "src/seeded.py" in result.stdout
    assert "unwatched-loop" in result.stdout


def test_an_unparseable_file_is_not_confirmed_for_request_budget(tmp_path):
    tree = _tree(tmp_path, "request_budget", {"src/broken.py": "x = (\n"})
    result = _run(tree, "request_budget")
    assert result.returncode == 3
    assert "NOT CONFIRMED" in result.stdout
