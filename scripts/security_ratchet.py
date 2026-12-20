"""Baseline-and-ratchet security gate built on maintained open-source scanners.

A finding type a scanner already covers is never re-implemented here. This stage
is the glue: it runs the installed scanners, reduces their JSON to one finding
list, compares it with a committed baseline that may only shrink, and adds a few
Semgrep rules of its own (`security_rules.yaml`, beside this script) for patterns
no scanner ships.

Tools, each listed in `tools` (default: the first four):

  * `ruff`        flake8-bandit `S` codes the static ratchet does not run (`DEFAULT_RUFF_RULES`)
  * `semgrep`     Semgrep Community Edition: the registry packs in `semgrep_configs`
                  plus `security_rules.yaml`
  * `pip-audit`   known-vulnerable Python dependencies in `requirements` (default:
                  `requirements.txt` when it exists, else the site-packages of the
                  interpreter running this script)
  * `gitleaks`    secrets in tracked and new files, reported by location only
  * `osv-scanner` dependency advisories from any lockfile (optional)
  * `npm-audit`   `npm audit` (default on when the root holds a `package.json`)

A finding's key is `<tool>:<rule>:<file>:<hash of its normalised source line>`,
so a line moving does not churn the baseline. A secret is keyed without any
text of the line, a dependency advisory by `<tool>:<id>:<package>`. Repeats
of one key get an ordinal (2, 3...). A line carrying `security-exempt:
<reason>`, on itself or in the comment block right above it, is not reported.

Blocking: a finding not in the baseline fails when its severity is High (always)
or when its file is touched by the change (the diff from the merge base with
`base_ref`, plus files not yet added). A new Medium or Low finding in an
untouched file (a scanner or advisory update found it) is listed and passes.

Opt-in, per repo, in `.fleet.toml`:

    [security_ratchet]
    enabled         = true
    baseline        = ".ratchets/security.json"   # default
    tools           = ["ruff", "semgrep", "pip-audit", "gitleaks"]
    semgrep_configs = ["p/python"]               # registry packs; the custom rules are always added
    ruff_rules      = ["S104", "S501"]           # replaces DEFAULT_RUFF_RULES
    requirements    = ["requirements.txt"]       # default when it exists; [] = this interpreter's site-packages
    severity        = { S104 = "high" }          # per-rule override: high, medium or low
    exclude         = ["legacy/**"]              # added to the built-in set
    base_ref        = "origin/main"              # default
    require_contract = false                     # true: an unfilled contract test fails the stage

Contract test: `tests/security/test_security_contract.py` must exist, hold no `FILL:` line, and for
each control (`redirect`, `replay`, `ticket`) call its check or carry
`security-contract-exempt: <control>: <reason>`. Until `require_contract = true` an unfilled
contract is reported and passes; from then on it fails.

Exit codes (a state is never folded into a pass):

  0  pass, or the stage is not enabled
  1  a blocking new finding, an unfilled contract test under `require_contract`, or the
     baseline file is missing / a mode was refused
  2  bad configuration, baseline or arguments
  3  NOT CONFIRMED: a listed tool is not installed or did not answer (`not run`),
     or a new finding could not be judged because git could not name the touched files

Modes: `check` (default), `--init`, `--update-baseline`, `--update-baseline
--allow-additions` -- as in every ratchet. Vendor-verbatim (manifest key
`security_ratchet`, with `security_rules` and `ratchet_baseline`), stdlib-only.
Full procedure and limits: docs/security-ratchet.md in project-scaffolding.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import tomllib
from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import ModuleType


def _load_sibling(name: str) -> ModuleType:
    """A sibling module, loaded by path so `python -P` (scripts/ off `sys.path`) finds it."""
    try:
        if __package__:  # imported as a package member (the tests)
            return importlib.import_module(f"{__package__}.{name}")
        spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(f"{name}.py"))
        assert spec is not None and spec.loader is not None
        module = sys.modules[spec.name] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    except (ImportError, OSError, SyntaxError):
        print(f"security ratchet: NOT CONFIRMED: {name}.py is missing beside this script -- vendor both "
              "(manifest keys security_ratchet and ratchet_baseline)")
        sys.exit(3)


_baseline = _load_sibling("ratchet_baseline")

REPO_ROOT = _baseline.repo_root(Path(__file__))
RULES_FILE = Path(__file__).with_name("security_rules.yaml")

BASELINE_VERSION = 1
DEFAULT_BASELINE = ".ratchets/security.json"
TOOLS = ("ruff", "semgrep", "pip-audit", "gitleaks", "osv-scanner", "npm-audit")
DEFAULT_TOOLS = ("ruff", "semgrep", "pip-audit", "gitleaks")
DEFAULT_SEMGREP_CONFIGS = ("p/python", "r/html.security.audit.missing-integrity.missing-integrity")
#: Bandit codes the static ratchet leaves to this one, with their severity. S608 (SQL from strings) is
#: replaced by the sharper `sql-built-from-values` rule in security_rules.yaml.
DEFAULT_RUFF_RULES = {
    "S104": "medium",  # binding every interface: a deliberate LAN bind behind real auth takes `security-exempt:`
    "S108": "medium",  # a fixed path in the shared temp folder another user can pre-create
    "S301": "high",  # pickle runs code from the bytes it loads
    "S323": "high",  # an unverified TLS context
    "S403": "low",  # importing pickle (the load itself is S301)
    "S501": "high",  # `verify=False` on an HTTP call
}
SEVERITIES = ("high", "medium", "low")
SEMGREP_SEVERITY = {"ERROR": "high", "WARNING": "medium", "INFO": "low"}
NPM_SEVERITY = {"critical": "high", "high": "high", "moderate": "medium", "low": "low", "info": "low"}
BUILTIN_EXCLUDES = ("**/node_modules/**", "**/.venv/**", "**/venv/**", "**/.git/**", "**/__pycache__/**", "**/*.min.js")
#: Code findings in tests are the test's own fixture input; secrets in tests still count.
CODE_TEST_GLOBS = ("**/tests/**", "**/test_*.py", "**/*_test.py", "**/conftest.py")
EXEMPT_MARK = "security-exempt:"
CONTRACT_FILE = "tests/security/test_security_contract.py"
CONTRACT_TEMPLATE = CONTRACT_FILE + ".template"
#: Each remote-control control and the check in tests/security/_security_contract.py that proves it.
CONTRACT_CHECKS = {
    "redirect": "assert_redirect_to_metadata_refused",
    "replay": "assert_replayed_delivery_refused",
    "ticket": "assert_ticket_single_use",
}
CONTRACT_EXEMPT_MARK = "security-contract-exempt:"
#: A file bigger than this is not copied for the secret scan (generated data, not code).
SECRET_SCAN_MAX_BYTES = 2_000_000
TOOL_TIMEOUT_S = 900
GIT_TIMEOUT_S = 60
EXIT_PASS, EXIT_NEW, EXIT_CONFIG, EXIT_NOT_CONFIRMED = 0, 1, 2, 3

# Vendor-verbatim module: derives the flag locally (the shared `src/no_window.py`
# would not resolve in a consumer tree), the documented exception.
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
_KEYS = {"enabled", "baseline", "tools", "semgrep_configs", "ruff_rules", "requirements", "severity", "exclude", "base_ref",
         "require_contract"}
#: A template line left unfilled: a `# FILL:` comment or a `"FILL: ..."` placeholder string.
_FILL_LINE = re.compile(r"#\s*FILL:|[\"']FILL:")
_CONTRACT_EXEMPT = re.compile(r"security-contract-exempt:\s*([a-z]+)\s*:\s*(\S.*)?")
_RULE_CODE = re.compile(r"S[0-9]{3}\Z")


class ConfigError(RuntimeError):
    """The `[security_ratchet]` table or the baseline file is unusable."""


class NotRun(RuntimeError):
    """A tool is missing or did not answer, so its findings are unknown."""


@dataclass(frozen=True)
class Config:
    baseline: str = DEFAULT_BASELINE
    tools: tuple[str, ...] = DEFAULT_TOOLS
    semgrep_configs: tuple[str, ...] = DEFAULT_SEMGREP_CONFIGS
    ruff_rules: tuple[str, ...] = tuple(DEFAULT_RUFF_RULES)
    requirements: tuple[str, ...] | None = None  # None: requirements.txt when it exists, else the environment
    severity: dict[str, str] = field(default_factory=dict)
    exclude: tuple[str, ...] = ()
    base_ref: str = "origin/main"
    require_contract: bool = False


@dataclass(frozen=True)
class Finding:
    key: str
    tool: str
    rule: str
    file: str
    severity: str
    line: int = 0  # for the report only; never part of the key
    message: str = ""


# ----------------------------------------------------------------- config

def _str_list(table: dict[str, object], name: str, default: tuple[str, ...]) -> tuple[str, ...]:
    value = table.get(name, list(default))
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise ConfigError(f"[security_ratchet] {name} must be a list of non-empty strings")
    return tuple(value)


def parse_config(toml_text: str, has_package_json: bool = False) -> Config | None:
    """`[security_ratchet]` -> `Config`, or None when the stage is not enabled. Malformed raises `ConfigError`."""
    table = tomllib.loads(toml_text).get("security_ratchet")
    if table is None:
        return None
    if not isinstance(table, dict):
        raise ConfigError("[security_ratchet] must be a table")
    unknown = sorted(set(table) - _KEYS)
    if unknown:
        raise ConfigError(f"[security_ratchet]: unknown key(s) {', '.join(unknown)}")
    enabled = table.get("enabled", False)
    if not isinstance(enabled, bool):
        raise ConfigError("[security_ratchet] enabled must be true or false")
    if not enabled:
        return None
    baseline = _baseline.configured(table.get("baseline", DEFAULT_BASELINE), DEFAULT_BASELINE)
    if not isinstance(baseline, str) or not baseline:
        raise ConfigError("[security_ratchet] baseline must be a non-empty string")
    default_tools = DEFAULT_TOOLS + (("npm-audit",) if has_package_json else ())
    tools = _str_list(table, "tools", default_tools)
    bad = [t for t in tools if t not in TOOLS]
    if bad or not tools:
        raise ConfigError(f"[security_ratchet] tools must name some of {', '.join(TOOLS)} (got {bad or 'none'})")
    rules = _str_list(table, "ruff_rules", tuple(DEFAULT_RUFF_RULES))
    if not all(_RULE_CODE.match(r) for r in rules):
        raise ConfigError('[security_ratchet] ruff_rules must be flake8-bandit codes such as "S104"')
    severity = table.get("severity", {})
    if not isinstance(severity, dict) or not all(isinstance(v, str) and v in SEVERITIES for v in severity.values()):
        raise ConfigError("[security_ratchet] severity must map rule ids to high, medium or low")
    base_ref = table.get("base_ref", "origin/main")
    if not isinstance(base_ref, str) or not base_ref:
        raise ConfigError("[security_ratchet] base_ref must be a non-empty string")
    require_contract = table.get("require_contract", False)
    if not isinstance(require_contract, bool):
        raise ConfigError("[security_ratchet] require_contract must be true or false")
    return Config(baseline, tools, _str_list(table, "semgrep_configs", DEFAULT_SEMGREP_CONFIGS), rules,
                  _str_list(table, "requirements", ()) if "requirements" in table else None, dict(severity), _str_list(table, "exclude", ()), base_ref,
                  require_contract)


def vendored_globs(toml_text: str) -> tuple[str, ...]:
    """Exclusion globs for every `dest` in the repo's own `[vendored]` table: checked where it is owned."""
    table = tomllib.loads(toml_text).get("vendored")
    if not isinstance(table, dict):
        return ()
    globs: list[str] = []
    for entry in table.values():
        dest = entry.get("dest") if isinstance(entry, dict) else None
        clean = dest.replace("\\", "/").strip("/") if isinstance(dest, str) else ""
        if clean:
            globs += [clean, f"{clean}/**"]
    return tuple(sorted(globs))


def load_config(root: Path) -> Config | None:
    path = root / ".fleet.toml"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    try:
        cfg = parse_config(text, (root / "package.json").is_file())
        return cfg if cfg is None else replace(cfg, exclude=cfg.exclude + vendored_globs(text))
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path} is not valid TOML: {exc}") from exc


# ---------------------------------------------------------------- contract

def contract_gaps(root: Path) -> list[str]:
    """What keeps the contract test from proving this app's controls; empty when it is filled."""
    path = root / CONTRACT_FILE
    if not path.is_file():
        source = CONTRACT_TEMPLATE if (root / CONTRACT_TEMPLATE).is_file() else f"{CONTRACT_TEMPLATE} (vendor it first)"
        return [f"{CONTRACT_FILE} is missing: rename {source} to it and fill it"]
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        return [f"{CONTRACT_FILE} cannot be read: {exc}"]
    gaps = [f"{CONTRACT_FILE}:{n} still holds a FILL: line" for n, line in enumerate(lines, 1) if _FILL_LINE.search(line)]
    exempt: set[str] = set()
    for n, line in enumerate(lines, 1):
        match = _CONTRACT_EXEMPT.search(line)
        if not match:
            continue
        control, reason = match.group(1), match.group(2)
        if control not in CONTRACT_CHECKS:
            gaps.append(f"{CONTRACT_FILE}:{n} exempts an unknown control {control!r} (one of {', '.join(CONTRACT_CHECKS)})")
        elif not reason:
            gaps.append(f"{CONTRACT_FILE}:{n} exempts {control} with no reason")
        else:
            exempt.add(control)
    text = "\n".join(lines)
    for control, check in CONTRACT_CHECKS.items():
        if control not in exempt and not re.search(rf"\b{check}\(", text):
            gaps.append(f"{CONTRACT_FILE} neither calls {check} nor carries `{CONTRACT_EXEMPT_MARK} {control}: <reason>`")
    return gaps


def report_contract(root: Path, cfg: Config) -> bool:
    """Print the contract test's state; True when it blocks (unfilled under `require_contract`)."""
    gaps = contract_gaps(root)
    if not gaps:
        print(f"security ratchet: contract test filled ({CONTRACT_FILE})")
        return False
    label = "BLOCKING" if cfg.require_contract else "reported, not blocking until require_contract = true"
    print(f"security ratchet: contract test NOT FILLED ({label}):")
    for gap in gaps:
        print(f"  {gap}")
    print(f"  Fill each FILL: line with this app's own code path, and mark a control the app does not have "
          f"`{CONTRACT_EXEMPT_MARK} <{'|'.join(CONTRACT_CHECKS)}>: <reason>` "
          "(docs/security-ratchet.md, \"Safe remote control\").")
    return cfg.require_contract


# ------------------------------------------------------------------- globs

def _glob_regex(glob: str) -> re.Pattern[str]:
    """Repo-root-anchored glob -> regex; `**/` is zero or more directories."""
    out: list[str] = []
    i = 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif glob.startswith("**", i):
            out.append(".*")
            i += 2
        elif glob[i] in "*?":
            out.append("[^/]*" if glob[i] == "*" else "[^/]")
            i += 1
        else:
            out.append(re.escape(glob[i]))
            i += 1
    return re.compile("".join(out) + r"\Z")


def is_excluded(path: str, globs: tuple[str, ...]) -> bool:
    return any(_glob_regex(g).match(path) for g in globs)


# --------------------------------------------------------------- findings

def norm_path(name: str, root: Path) -> str:
    """A tool-reported path -> repo-relative, forward-slash."""
    p = Path(name.replace("\\", "/"))
    if p.is_absolute():
        try:
            p = p.resolve().relative_to(root.resolve())
        except ValueError:
            pass
    return p.as_posix().removeprefix("./")


def _lines(root: Path, rel: str, cache: dict[str, list[str]]) -> list[str]:
    if rel not in cache:
        try:
            cache[rel] = (root / rel).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            cache[rel] = []
    return cache[rel]


def is_exempt(lines: list[str], row: int) -> bool:
    """True when line `row` (1-based) or the comment block right above it carries `security-exempt: <reason>`."""
    def marked(text: str) -> bool:
        _, sep, reason = text.partition(EXEMPT_MARK)
        return bool(sep and reason.strip(" -*/>#"))

    if not 1 <= row <= len(lines):
        return False
    if marked(lines[row - 1]):
        return True
    i = row - 2
    while i >= 0 and lines[i].strip().startswith(("#", "//", "<!--", "/*", "*")):
        if marked(lines[i]):
            return True
        i -= 1
    return False


def _digest(text: str) -> str:
    return hashlib.sha256(" ".join(text.split()).encode("utf-8")).hexdigest()[:12]


@dataclass
class _Collector:
    """Builds keyed findings for one tool: exemption, source-line hash, ordinals."""
    root: Path
    excludes: tuple[str, ...]
    overrides: dict[str, str]
    cache: dict[str, list[str]] = field(default_factory=dict)
    raw: list[tuple[str, int, Finding]] = field(default_factory=list)
    exempted: int = 0

    def code(self, tool: str, rule: str, path: str, row: int, severity: str, message: str,
             *, with_text: bool = True) -> None:
        rel = norm_path(path, self.root)
        if is_excluded(rel, self.excludes):
            return
        lines = _lines(self.root, rel, self.cache)
        if is_exempt(lines, row):
            self.exempted += 1
            return
        text = lines[row - 1] if with_text and 1 <= row <= len(lines) else ""
        key = f"{tool}:{rule}:{rel}" + (f":{_digest(text)}" if with_text else "")
        sev = self.overrides.get(rule, severity)
        self.raw.append((key, row, Finding(key, tool, rule, rel, sev, row, message)))

    def dependency(self, tool: str, vuln: str, package: str, manifest: str, severity: str, message: str) -> None:
        key = f"{tool}:{vuln}:{package}"
        if any(k == key for k, _, _ in self.raw):  # a scanner may list one package twice: one advisory, one finding
            return
        self.raw.append((key, 0, Finding(key, tool, vuln, manifest, self.overrides.get(vuln, severity), 0, message)))

    def findings(self) -> list[Finding]:
        seen: Counter[str] = Counter()
        out: list[Finding] = []
        for _, _, f in sorted(self.raw, key=lambda r: (r[0], r[1])):
            seen[f.key] += 1
            out.append(f if seen[f.key] == 1 else replace(f, key=f"{f.key}#{seen[f.key]}"))
        return out


def _need(cond: bool, tool: str, what: str) -> None:
    if not cond:
        raise NotRun(f"{tool} output is malformed: {what}")


def parse_ruff(items: object, col: _Collector) -> None:
    _need(isinstance(items, list), "ruff", "not a JSON list")
    assert isinstance(items, list)
    for item in items:
        try:
            rule, path, row = str(item["code"]), str(item["filename"]), int(item["location"]["row"])
            message = str(item["message"])
        except (KeyError, TypeError, ValueError) as exc:
            raise NotRun(f"ruff output entry is malformed: {exc!r}") from exc
        if is_excluded(norm_path(path, col.root), CODE_TEST_GLOBS):
            continue
        col.code("ruff", rule, path, row, DEFAULT_RUFF_RULES.get(rule, "medium"), message)


def rule_ids(rules_text: str) -> set[str]:
    """The ids in security_rules.yaml: Semgrep prefixes a local rule's id with its config path."""
    return set(re.findall(r"^\s*- id:\s*(\S+)", rules_text, flags=re.MULTILINE))


def parse_semgrep(report: object, col: _Collector, custom: set[str]) -> None:
    _need(isinstance(report, dict) and isinstance(report.get("results"), list), "semgrep", "no `results` list")
    assert isinstance(report, dict)
    fatal = [e for e in report.get("errors", []) if isinstance(e, dict) and e.get("level") == "error"]
    if fatal:
        raise NotRun(f"semgrep reported {len(fatal)} error(s): {str(fatal[0].get('message', fatal[0]))[:200]}")
    for item in report["results"]:
        try:
            check, path, row = str(item["check_id"]), str(item["path"]), int(item["start"]["line"])
            severity = SEMGREP_SEVERITY.get(str(item["extra"]["severity"]).upper(), "medium")
            message = " ".join(str(item["extra"].get("message", "")).split())
        except (KeyError, TypeError, ValueError) as exc:
            raise NotRun(f"semgrep result is malformed: {exc!r}") from exc
        tail = check.rsplit(".", 1)[-1]
        rule = tail if tail in custom else check
        if is_excluded(norm_path(path, col.root), CODE_TEST_GLOBS):
            continue
        col.code("semgrep", rule, path, row, severity, message[:200])


def parse_gitleaks(items: object, col: _Collector, listed: set[str]) -> None:
    """gitleaks JSON -> secret findings, keyed by rule and file only; the value never leaves this function."""
    _need(isinstance(items, list), "gitleaks", "not a JSON list")
    assert isinstance(items, list)
    for item in items:
        try:
            rule, path, row = str(item["RuleID"]), str(item["File"]), int(item["StartLine"])
        except (KeyError, TypeError, ValueError) as exc:
            raise NotRun(f"gitleaks entry is malformed: {exc!r}") from exc
        if norm_path(path, col.root) in listed:
            col.code("gitleaks", rule, path, row, "high", "possible secret (value not shown)", with_text=False)


def parse_pip_audit(report: object, col: _Collector, manifest: str) -> None:
    _need(isinstance(report, dict) and isinstance(report.get("dependencies"), list), "pip-audit", "no `dependencies`")
    assert isinstance(report, dict)
    for dep in report["dependencies"]:
        if not isinstance(dep, dict):
            continue
        for vuln in dep.get("vulns", []) or []:
            fixes = ", ".join(vuln.get("fix_versions", []) or []) or "none yet"
            # pip-audit carries no severity: an advisory is High until a person judges it.
            col.dependency("pip-audit", str(vuln.get("id")), str(dep.get("name")), manifest, "high",
                           f"{dep.get('name')} {dep.get('version')}: fixed in {fixes}")


def _cvss_band(score: object) -> str:
    try:
        value = float(str(score))
    except ValueError:
        return "high"
    return "high" if value >= 7 else "medium" if value >= 4 else "low"


def parse_osv(report: object, col: _Collector) -> None:
    _need(isinstance(report, dict), "osv-scanner", "not a JSON object")
    assert isinstance(report, dict)
    for result in report.get("results", []) or []:
        manifest = norm_path(str(result.get("source", {}).get("path", "")), col.root)
        for pkg in result.get("packages", []) or []:
            name = str(pkg.get("package", {}).get("name"))
            for group in pkg.get("groups", []) or []:
                ids = sorted(group.get("ids", []) or [])
                if ids:
                    col.dependency("osv-scanner", ids[0], name, manifest, _cvss_band(group.get("max_severity")),
                                   f"{name}: {', '.join(ids)}")


def parse_npm_audit(report: object, col: _Collector, manifest: str) -> None:
    _need(isinstance(report, dict), "npm-audit", "not a JSON object")
    assert isinstance(report, dict)
    for name, vuln in (report.get("vulnerabilities") or {}).items():
        if isinstance(vuln, dict):
            sev = str(vuln.get("severity", "high"))
            col.dependency("npm-audit", "advisory", str(name), manifest, NPM_SEVERITY.get(sev, "high"),
                           f"{name}: {sev}")


# ------------------------------------------------------------------ tools

def _run(cmd: list[str], cwd: Path, tool: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
            stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW, timeout=TOOL_TIMEOUT_S, check=False,
            env={**os.environ, "PYTHONUTF8": "1", **(env or {})},
        )
    except subprocess.TimeoutExpired as exc:
        raise NotRun(f"{tool} timed out after {TOOL_TIMEOUT_S}s") from exc
    except OSError as exc:
        raise NotRun(f"{tool} could not start: {exc}") from exc


def _tail(text: str) -> str:
    lines = [ln for ln in text.strip().splitlines() if ln.strip()]
    return " | ".join(lines[-3:])[:300] if lines else "(no output)"


def _json(proc: subprocess.CompletedProcess[str], tool: str, ok: tuple[int, ...] = (0, 1)) -> object:
    if proc.returncode not in ok:
        raise NotRun(f"{tool} exited {proc.returncode}: {_tail(proc.stderr or proc.stdout)}")
    try:
        return json.loads(proc.stdout)
    except ValueError as exc:
        raise NotRun(f"{tool} produced no JSON ({_tail(proc.stderr)})") from exc


def find_exe(name: str) -> str | None:
    """A tool beside this interpreter (a venv's Scripts/bin, not on PATH when the venv is not active), else on PATH."""
    for candidate in (name, f"{name}.exe"):
        here = Path(sys.executable).parent / candidate
        if here.is_file():
            return str(here)
    return shutil.which(name)


def site_packages() -> list[str]:
    """The site-packages folders of the interpreter running this script, purelib first."""
    paths = sysconfig.get_paths()
    return list(dict.fromkeys(paths[key] for key in ("purelib", "platlib")))


def _module_or_exe(module: str, exe: str) -> list[str] | None:
    if importlib.util.find_spec(module) is not None:
        return [sys.executable, "-m", module]
    found = find_exe(exe)
    return [found] if found else None


INSTALL_HINT = {
    "ruff": "pip install ruff",
    "semgrep": "uv tool install semgrep, or pipx install semgrep",
    "pip-audit": "uv tool install pip-audit, or pipx install pip-audit",
    "gitleaks": "a gitleaks release binary on PATH",
    "osv-scanner": "an osv-scanner release binary on PATH",
    "npm-audit": "Node.js with npm on PATH",
}


def run_ruff(root: Path, cfg: Config, col: _Collector) -> None:
    if importlib.util.find_spec("ruff") is None:
        raise NotRun("not installed")
    proc = _run([sys.executable, "-m", "ruff", "check", "--select", ",".join(cfg.ruff_rules),
                 "--output-format", "json", "--no-cache", "."], root, "ruff")
    parse_ruff(_json(proc, "ruff"), col)


def run_semgrep(root: Path, cfg: Config, col: _Collector) -> None:
    exe = find_exe("semgrep")
    if exe is None:
        raise NotRun("not installed")
    try:
        custom = rule_ids(RULES_FILE.read_text(encoding="utf-8"))
    except OSError as exc:
        raise NotRun(f"security_rules.yaml is missing beside this script ({exc}) -- vendor it") from exc
    configs = [arg for c in (*cfg.semgrep_configs, str(RULES_FILE)) for arg in ("--config", c)]
    # Semgrep already skips what .gitignore lists; excludes are applied to its results, because its own
    # `--exclude` aborts the whole scan on some globs (`**/.venv/**` on Windows).
    proc = _run([exe, "scan", *configs, "--json", "--metrics=off", "--disable-version-check",
                 "--quiet", "."], root, "semgrep")
    parse_semgrep(_json(proc, "semgrep"), col, custom)


def listed_files(root: Path) -> list[str] | None:
    """Tracked files plus new ones not ignored, repo-relative; None when git cannot say."""
    try:
        proc = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=root, capture_output=True,
                              stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW, timeout=GIT_TIMEOUT_S, check=False,
                              env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    return [p for p in proc.stdout.decode("utf-8", "replace").split("\0") if p]


def run_gitleaks(root: Path, cfg: Config, col: _Collector) -> None:
    """Scan a copy of the listed files only: ignored files such as `.env` hold secrets by design."""
    exe = find_exe("gitleaks")
    if exe is None:
        raise NotRun("not installed")
    files = listed_files(root)
    if files is None:
        raise NotRun("git could not list the files to scan")
    listed = {f for f in files if not is_excluded(f, BUILTIN_EXCLUDES + cfg.exclude)}
    with tempfile.TemporaryDirectory(prefix="security-ratchet-") as tmp:
        tree, report = Path(tmp) / "tree", Path(tmp) / "report.json"
        for rel in listed:
            src = root / rel
            if src.is_file() and src.stat().st_size <= SECRET_SCAN_MAX_BYTES:
                # runtime-write-exempt: a throwaway copy inside this function's own temporary folder
                (tree / rel).parent.mkdir(parents=True, exist_ok=True)
                # runtime-write-exempt: the same throwaway copy, removed with the temporary folder
                shutil.copyfile(src, tree / rel)
        # runtime-write-exempt: the scan root inside the temporary folder, when no file was copied
        tree.mkdir(exist_ok=True)
        proc = _run([exe, "dir", str(tree), "--report-format", "json", "--report-path", str(report),
                     "--redact", "--no-banner", "--exit-code", "0"], root, "gitleaks")
        if proc.returncode != 0 or not report.is_file():
            raise NotRun(f"gitleaks exited {proc.returncode} without a report: {_tail(proc.stderr or proc.stdout)}")
        try:
            items = json.loads(report.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise NotRun(f"gitleaks report unreadable: {exc}") from exc
        for item in items if isinstance(items, list) else []:
            if isinstance(item, dict):
                item["File"] = _under(str(item.get("File", "")), tree)
    parse_gitleaks(items, col, listed)


def _under(reported: str, tree: Path) -> str:
    """A path gitleaks reported inside the scanned copy -> the repo-relative path it was copied from."""
    p = Path(reported)
    try:
        return (p if p.is_absolute() else tree / p).resolve().relative_to(tree.resolve()).as_posix()
    except ValueError:
        return p.as_posix()


def run_pip_audit(root: Path, cfg: Config, col: _Collector) -> None:
    cmd = _module_or_exe("pip_audit", "pip-audit")
    if cmd is None:
        raise NotRun("not installed")
    # A requirements file gives every machine the same answer; the environment holds the scanners' own packages.
    files = cfg.requirements if cfg.requirements is not None else (
        ("requirements.txt",) if (root / "requirements.txt").is_file() else ())
    # With no requirements file, audit this interpreter's packages by path: a pip-audit installed
    # as its own tool would otherwise audit the tool's environment instead of the repo's.
    target = [arg for r in files for arg in ("-r", r)] if files else [
        arg for site in site_packages() for arg in ("--path", site)]
    proc = _run([*cmd, *target, "-f", "json", "--progress-spinner", "off"], root, "pip-audit")
    manifest = files[0] if files else "(environment)"
    parse_pip_audit(_json(proc, "pip-audit"), col, manifest)


def run_osv(root: Path, _cfg: Config, col: _Collector) -> None:
    exe = find_exe("osv-scanner")
    if exe is None:
        raise NotRun("not installed")
    proc = _run([exe, "scan", "source", "-r", "--format", "json", "."], root, "osv-scanner")
    if proc.returncode == 128:  # osv-scanner: no package sources found
        return
    parse_osv(_json(proc, "osv-scanner"), col)


def run_npm_audit(root: Path, _cfg: Config, col: _Collector) -> None:
    exe = find_exe("npm")
    if exe is None:
        raise NotRun("not installed")
    proc = _run([exe, "audit", "--json"], root, "npm-audit")
    manifest = "package-lock.json" if (root / "package-lock.json").is_file() else "package.json"
    parse_npm_audit(_json(proc, "npm-audit"), col, manifest)


RUNNERS = {"ruff": run_ruff, "semgrep": run_semgrep, "pip-audit": run_pip_audit, "gitleaks": run_gitleaks,
           "osv-scanner": run_osv, "npm-audit": run_npm_audit}


def collect(root: Path, cfg: Config) -> tuple[dict[str, Finding], dict[str, str], int]:
    """(findings by key, {tool: why it did not run}, exempted count) over every listed tool."""
    found: dict[str, Finding] = {}
    not_run: dict[str, str] = {}
    exempted = 0
    for tool in cfg.tools:
        col = _Collector(root, BUILTIN_EXCLUDES + cfg.exclude, cfg.severity)
        try:
            RUNNERS[tool](root, cfg, col)
        except NotRun as exc:
            not_run[tool] = f"{exc} ({INSTALL_HINT[tool]})" if str(exc) == "not installed" else str(exc)
            continue
        found.update({f.key: f for f in col.findings()})
        exempted += col.exempted
    return found, not_run, exempted


# ---------------------------------------------------------------- touched

def touched_files(root: Path, base_ref: str) -> set[str] | None:
    """Files the change touches: the diff from the merge base with `base_ref`, plus new files. None: unknown."""
    def git(*args: str) -> str | None:
        try:
            proc = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW,
                                  timeout=GIT_TIMEOUT_S, check=False, env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})
        except (OSError, subprocess.TimeoutExpired):
            return None
        return proc.stdout if proc.returncode == 0 else None

    base = git("merge-base", "HEAD", base_ref)
    changed = git("diff", "--name-only", base.strip()) if base else None
    new = git("ls-files", "--others", "--exclude-standard")
    if changed is None or new is None:
        return None
    return {ln.strip() for ln in (changed + new).splitlines() if ln.strip()}


def classify(new: list[Finding], touched: set[str] | None) -> tuple[list[Finding], list[Finding], list[Finding]]:
    """(blocking, listed only, unjudged): High always blocks, so does a touched file; unknown touch is unjudged."""
    blocking, listed, unjudged = [], [], []
    for f in new:
        if f.severity == "high" or (touched is not None and f.file in touched):
            blocking.append(f)
        elif touched is None:
            unjudged.append(f)
        else:
            listed.append(f)
    return blocking, listed, unjudged


# --------------------------------------------------------------- baseline

def read_baseline(path: Path) -> dict[str, str]:
    """Baseline file -> {key: file}. Raises `ConfigError` on anything off."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError(f"cannot read baseline {path}: {exc}") from exc
    except ValueError as exc:
        raise ConfigError(f"baseline {path} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict) or data.get("version") != BASELINE_VERSION or not isinstance(data.get("entries"), list):
        raise ConfigError(f"baseline {path}: expected an object with version {BASELINE_VERSION} and an `entries` list")
    out: dict[str, str] = {}
    for entry in data["entries"]:
        if not isinstance(entry, dict) or not isinstance(entry.get("key"), str) or not isinstance(entry.get("file"), str):
            raise ConfigError(f"baseline {path}: malformed entry {entry!r}")
        out[entry["key"]] = entry["file"]
    return out


def render_baseline(entries: dict[str, str]) -> str:
    """Sorted, one entry per line, so a baseline diff reviews cleanly."""
    lines = ["    " + json.dumps({"key": k, "file": entries[k]}, ensure_ascii=False) for k in sorted(entries)]
    body = "[\n" + ",\n".join(lines) + "\n  ]" if lines else "[]"
    return f'{{\n  "version": {BASELINE_VERSION},\n  "entries": {body}\n}}\n'


def tool_of(key: str) -> str:
    return key.split(":", 1)[0]


# -------------------------------------------------------------------- CLI

def _print(label: str, findings: list[Finding]) -> None:
    print(f"security ratchet: {len(findings)} {label}:")
    for f in findings:
        where = f"{f.file}:{f.line}" if f.line else f.file
        print(f"  [{f.severity}] {where} {f.tool} {f.rule}")
        if f.message:
            print(f"      {f.message}")


def _write(path: Path, entries: dict[str, str]) -> None:
    # runtime-write-exempt: the repo's own baseline file, named by the config, never a code folder
    path.write_text(render_baseline(entries), encoding="utf-8", newline="\n")


def run(root: Path, *, init: bool, update: bool, allow_additions: bool) -> int:
    try:
        cfg = load_config(root)
    except ConfigError as exc:
        print(f"security ratchet: CONFIG ERROR: {exc}")
        return EXIT_CONFIG
    if cfg is None:
        if init or update:
            print("security ratchet: not enabled -- set [security_ratchet] enabled = true in .fleet.toml first")
            return EXIT_CONFIG
        print("security ratchet: not enabled (no [security_ratchet] enabled = true in .fleet.toml)")
        return EXIT_PASS
    path = _baseline.resolve(root, cfg.baseline, DEFAULT_BASELINE, "security ratchet")
    if path is None:
        return EXIT_CONFIG
    baseline: dict[str, str] = {}
    if init and path.exists():
        print(f"security ratchet: {cfg.baseline} already exists; --init never overwrites it")
        return EXIT_CONFIG
    if not init:
        if not path.is_file():
            print(f"security ratchet: FAIL: baseline {cfg.baseline} is missing -- run "
                  "`python scripts/security_ratchet.py --init`")
            return EXIT_NEW
        try:
            baseline = read_baseline(path)
        except ConfigError as exc:
            print(f"security ratchet: BASELINE ERROR: {exc}")
            return EXIT_CONFIG

    current, not_run, exempted = collect(root, cfg)
    for tool, why in not_run.items():
        print(f"security ratchet: {tool}: NOT RUN -- {why} (not checked, not clean)")
    off = [t for t in TOOLS if t not in cfg.tools]
    if off:
        print(f"security ratchet: not listed in tools, not checked: {', '.join(off)}")
    if (init or update) and not_run:
        print("security ratchet: NOT CONFIRMED: nothing written while a listed tool did not run")
        return EXIT_NOT_CONFIRMED
    if init:
        _write(path, {k: f.file for k, f in current.items()})
        print(f"security ratchet: wrote {cfg.baseline} with {len(current)} baselined finding(s)")
        return EXIT_PASS

    new = [current[k] for k in sorted(current.keys() - baseline.keys())]
    gone = sorted(k for k in baseline.keys() - current.keys() if tool_of(k) not in not_run and tool_of(k) in cfg.tools)
    if update:
        if new and not allow_additions:
            _print("NEW finding(s) not in the baseline", new)
            print("security ratchet: nothing written -- fix them, or add them with --allow-additions")
            return EXIT_NEW
        kept = {k: v for k, v in baseline.items() if tool_of(k) not in cfg.tools}
        _write(path, {**kept, **{k: f.file for k, f in current.items()}})
        print(f"security ratchet: {cfg.baseline} updated ({len(gone)} dropped, {len(new)} added)")
        return EXIT_PASS

    touched = touched_files(root, cfg.base_ref) if new else set()
    blocking, listed, unjudged = classify(new, touched)
    contract_blocks = report_contract(root, cfg)
    if listed:
        _print("new finding(s) in untouched files (a scanner or advisory update): listed, not blocking", listed)
        print("  baseline them with `--update-baseline --allow-additions`, or fix them")
    if blocking:
        _print("BLOCKING new finding(s): High, or in a file this change touches", blocking)
        print("  Fix it, mark a reviewed false hit `security-exempt: <reason>`, or (reviewed) re-baseline with "
              "`--update-baseline --allow-additions` (docs/security-ratchet.md).")
    if blocking or contract_blocks:
        return EXIT_NEW
    if unjudged:
        _print(f"new finding(s) NOT JUDGED: git could not name the files touched since {cfg.base_ref}", unjudged)
    if not_run or unjudged:
        print("security ratchet: NOT CONFIRMED (a tool did not run, or a finding could not be judged)")
        return EXIT_NOT_CONFIRMED
    print(f"security ratchet: PASS ({len(current)} baselined finding(s), none blocking, {exempted} exempted; "
          f"tools: {', '.join(cfg.tools)})")
    if gone:
        print(f"  {len(gone)} baselined finding(s) are gone -- run "
              "`python scripts/security_ratchet.py --update-baseline` to shrink the baseline")
    return EXIT_PASS


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else None)
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help="repo root (default: this repo)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--init", action="store_true", help="write the first baseline; never overwrites")
    mode.add_argument("--update-baseline", action="store_true", help="drop stale entries (shrink only)")
    parser.add_argument("--allow-additions", action="store_true",
                        help="with --update-baseline: also add new findings (shows in review)")
    args = parser.parse_args(argv)
    if args.allow_additions and not args.update_baseline:
        parser.error("--allow-additions only applies with --update-baseline")
    return run(args.root.resolve(), init=args.init, update=args.update_baseline, allow_additions=args.allow_additions)


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):
        _stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]  # real console streams are TextIOWrapper
    sys.exit(main())
