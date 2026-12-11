"""Ratchet on the fleet's two guide pages: every missing piece is a hit, and the hits may only go down.

Every fleet app carries `docs/start-here.md` (how to install and run it, one checked step at a time) and
`docs/quick-reference.md` (how it works behind the screens), and its README points at the first instead of
repeating it, so a person or an agent can be told "install my app from docs/start-here.md" and nothing
else. This stage reads the repo and fails when it lacks a piece the committed baseline does not already
list. It reads files only.

The rules (docs/start-here-ratchet.md):

  * `pages-present` -- `docs/start-here.md` or `docs/quick-reference.md` is missing.
  * `readme-link` -- the README is missing, or has no Markdown link to the start-here page outside code.
  * `start-here-shape` -- the start-here page has no numbered `## N.` step, a step with no `Check:` line or
    no `If it fails:` line, or no closing `## For an agent` block (the last `##` heading).
  * `placeholders` -- either page still holds the template's comment or an `<ANGLE BRACKET>` placeholder
    (`<e.g. ...>` or two or more capitalised words), so the template was copied and not filled in.

A repo with nothing to install declares `exempt = "<reason>"`: the stage passes and prints the reason.

Opt-in, per adopter, in its own `.fleet.toml`:

    [start_here_ratchet]
    enabled         = true
    baseline        = ".ratchets/start-here.json"  # default
    start_here      = "docs/start-here.md"         # default
    quick_reference = "docs/quick-reference.md"    # default
    readme          = "README.md"                  # default
    # exempt        = "a library with nothing to install"

Exit codes: 0 pass or not enabled; 1 a hit beyond the baseline, or the baseline is missing / a mode was
refused; 2 bad configuration, baseline or arguments; 3 NOT CONFIRMED (a file that exists but cannot be
read) -- the gate fails on it. Modes: `check`, `--init`, `--update-baseline` (shrink only),
`--update-baseline --allow-additions` (shows in review).

Vendor-verbatim (manifest key `start_here_ratchet`), stdlib-only.
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import re
import sys
import tomllib
from pathlib import Path, PurePosixPath
from types import ModuleType
from typing import Any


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
        print(f"start here ratchet: NOT CONFIRMED: {name}.py is missing beside this script -- vendor both "
              "(manifest keys start_here_ratchet and ratchet_baseline)")
        sys.exit(3)


_baseline = _load_sibling("ratchet_baseline")  # where the baseline lives, and its move into .ratchets/

REPO_ROOT = _baseline.repo_root(Path(__file__))

RULES: tuple[str, ...] = ("pages-present", "readme-link", "start-here-shape", "placeholders")
BASELINE_VERSION = 1
DEFAULT_BASELINE = ".ratchets/start-here.json"
DEFAULT_START_HERE = "docs/start-here.md"
DEFAULT_QUICK_REFERENCE = "docs/quick-reference.md"
DEFAULT_README = "README.md"
LABEL = "start here ratchet"
EXIT_PASS, EXIT_RISE, EXIT_CONFIG, EXIT_NOT_CONFIRMED = 0, 1, 2, 3

_CONFIG_KEYS = {"enabled", "baseline", "start_here", "quick_reference", "readme", "exempt"}
_FENCE = re.compile(r"^\s*(```|~~~)")
_HEADING = re.compile(r"^##[ \t]+(.+?)[ \t#]*$")
_STEP = re.compile(r"^(\d+)\.\s+\S")
_CHECK = re.compile(r"\bcheck\s*:", re.IGNORECASE)
_IF_FAILS = re.compile(r"\bif it fails\b", re.IGNORECASE)
_AGENT_BLOCK = re.compile(r"^for an agent$", re.IGNORECASE)
_TEMPLATE_COMMENT = re.compile(r"<!--\s*Template:")
# The template's placeholders: `<e.g. ...>`, or two or more capitalised words (`<APP NAME>`, `<ONLY IF ...>`).
_PLACEHOLDER = re.compile(r"<(?:e\.g\.[^<>\n]*|[A-Z][A-Z0-9']*(?:[ \t]+[A-Z0-9][A-Z0-9']*)+[^<>\n]*)>")
_LINK_TARGET = re.compile(r"\]\(\s*<?([^)\s>]+)|^\s*\[[^\]]+\]:\s*<?(\S+)", re.MULTILINE)


class ConfigError(RuntimeError):
    """The adopter's configuration or baseline is unusable (exit 2)."""


class NotConfirmed(RuntimeError):
    """A file exists but could not be read (exit 3)."""


# ----------------------------------------------------------------- config

class Settings:
    """What `[start_here_ratchet]` says: the baseline, the three paths and the exemption."""

    def __init__(self, baseline: str, start_here: str, quick_reference: str, readme: str,
                 exempt: str | None) -> None:
        self.baseline = baseline
        self.start_here = start_here
        self.quick_reference = quick_reference
        self.readme = readme
        self.exempt = exempt


def _repo_path(table: dict[str, Any], key: str, default: str) -> str:
    value = table.get(key, default)
    if not isinstance(value, str) or not value or Path(value).is_absolute() or ".." in Path(value).parts:
        raise ConfigError(f"[start_here_ratchet] {key} must be a path inside the repo")
    return value


def parse_config(data: dict[str, Any]) -> Settings | None:
    """`[start_here_ratchet]` -> Settings, or None when the stage is not enabled."""
    table = data.get("start_here_ratchet")
    if table is None:
        return None
    if not isinstance(table, dict):
        raise ConfigError("[start_here_ratchet] must be a table")
    unknown = sorted(set(table) - _CONFIG_KEYS)
    if unknown:
        raise ConfigError(f"[start_here_ratchet]: unknown key(s) {', '.join(unknown)}")
    enabled = table.get("enabled", False)
    if not isinstance(enabled, bool):
        raise ConfigError("[start_here_ratchet] enabled must be true or false")
    if not enabled:
        return None
    baseline = _baseline.configured(table.get("baseline", DEFAULT_BASELINE), DEFAULT_BASELINE)
    if not isinstance(baseline, str) or not baseline:
        raise ConfigError("[start_here_ratchet] baseline must be a non-empty string")
    exempt = table.get("exempt")
    if exempt is not None and (not isinstance(exempt, str) or not exempt.strip()):
        raise ConfigError("[start_here_ratchet] exempt must be a non-empty reason, e.g. "
                          'exempt = "a library with nothing to install"')
    return Settings(baseline, _repo_path(table, "start_here", DEFAULT_START_HERE),
                    _repo_path(table, "quick_reference", DEFAULT_QUICK_REFERENCE),
                    _repo_path(table, "readme", DEFAULT_README), exempt.strip() if exempt else None)


def read_toml(root: Path) -> dict[str, Any]:
    path = root / ".fleet.toml"
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path} is not valid TOML: {exc}") from exc


# ------------------------------------------------------------------ rules

def _read(root: Path, rel: str) -> str | None:
    """The file's text, None when it does not exist; a file that exists but cannot be read is not confirmed."""
    path = root / rel
    if not path.is_file():
        return None
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise NotConfirmed(f"{rel}: cannot be read: {exc}") from exc


def outside_fences(text: str) -> list[str]:
    """The lines that are not inside a backtick or tilde code fence (the fence lines included in neither)."""
    lines: list[str] = []
    fenced = False
    for line in text.splitlines():
        if _FENCE.match(line):
            fenced = not fenced
        elif not fenced:
            lines.append(line)
    return lines


def links_to(text: str, target: str, source_dir: PurePosixPath) -> bool:
    """Whether a Markdown link outside code points at `target` (a repo path), from a file in `source_dir`."""
    wanted = PurePosixPath(target.replace("\\", "/"))
    for match in _LINK_TARGET.finditer("\n".join(outside_fences(text))):
        raw = (match.group(1) or match.group(2) or "").replace("\\", "/").split("#", 1)[0].split("?", 1)[0]
        if not raw or "://" in raw:
            continue
        resolved = PurePosixPath(raw.lstrip("/")) if raw.startswith("/") else source_dir / raw
        parts: list[str] = []
        for part in resolved.parts:
            if part == "..":
                if parts:
                    parts.pop()
            elif part != ".":
                parts.append(part)
        if PurePosixPath(*parts) == wanted:
            return True
    return False


def steps(text: str) -> tuple[dict[int, list[str]], list[str]]:
    """({step number: its lines}, every level-2 heading title in order), outside code fences."""
    found: dict[int, list[str]] = {}
    titles: list[str] = []
    current: int | None = None
    fenced = False
    for line in text.splitlines():
        if _FENCE.match(line):
            fenced = not fenced
        match = None if fenced else _HEADING.match(line)
        if match:
            title = match.group(1).strip()
            titles.append(title)
            step = _STEP.match(title)
            current = int(step.group(1)) if step else None
            if current is not None:
                found.setdefault(current, [])
        elif current is not None:
            found[current].append(line)
    return found, titles


def check_pages(root: Path, settings: Settings) -> dict[str, str]:
    """`pages-present` hits: {hit key: why}."""
    hits: dict[str, str] = {}
    for rel in (settings.start_here, settings.quick_reference):
        if not (root / rel).is_file():
            hits[f"pages-present: {rel}"] = ("missing -- copy project-scaffolding docs/templates/"
                                             f"{Path(rel).name} and fill it in")
    return hits


def check_readme(root: Path, settings: Settings) -> dict[str, str]:
    """`readme-link` hits: {hit key: why}."""
    text = _read(root, settings.readme)
    if text is None:
        return {f"readme-link: {settings.readme}": "the README is missing"}
    if not links_to(text, settings.start_here, PurePosixPath(settings.readme.replace("\\", "/")).parent):
        return {f"readme-link: {settings.readme}":
                f"no link to {settings.start_here} -- the install section is a sentence and that link"}
    return {}


def check_shape(root: Path, settings: Settings) -> dict[str, str]:
    """`start-here-shape` hits: {hit key: why}. A missing page is `pages-present`'s hit, not this one's."""
    text = _read(root, settings.start_here)
    if text is None:
        return {}
    page = settings.start_here
    numbered, titles = steps(text)
    hits: dict[str, str] = {}
    if not numbered:
        hits[f"start-here-shape: {page} steps"] = "no numbered `## 1. ...` step"
    for number, lines in sorted(numbered.items()):
        body = "\n".join(lines)
        if not _CHECK.search(body):
            hits[f"start-here-shape: {page} step {number} check"] = f"step {number} has no `Check:` line"
        if not _IF_FAILS.search(body):
            hits[f"start-here-shape: {page} step {number} fail"] = f"step {number} has no `If it fails:` line"
    if not titles or not _AGENT_BLOCK.match(titles[-1]):
        hits[f"start-here-shape: {page} for-an-agent"] = (
            "the last `##` section is not `## For an agent` (the order, and the steps only a human can do)")
    return hits


def check_placeholders(root: Path, settings: Settings) -> dict[str, str]:
    """`placeholders` hits: {hit key: why}."""
    hits: dict[str, str] = {}
    for rel in (settings.start_here, settings.quick_reference):
        text = _read(root, rel)
        if text is None:
            continue
        if _TEMPLATE_COMMENT.search(text):
            hits[f"placeholders: {rel} template comment"] = "the template's `<!-- Template: ... -->` comment is still there"
        found = _PLACEHOLDER.search("\n".join(line for line in text.splitlines()
                                              if not _TEMPLATE_COMMENT.search(line)))
        if found:
            hits[f"placeholders: {rel} angle bracket"] = f"an unfilled template placeholder: {found.group(0)[:40]}"
    return hits


def scan(root: Path, settings: Settings) -> dict[str, str]:
    return {**check_pages(root, settings), **check_readme(root, settings), **check_shape(root, settings),
            **check_placeholders(root, settings)}


# ---------------------------------------------------------------- baseline

def read_baseline(path: Path) -> list[str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError(f"cannot read baseline {path}: {exc}") from exc
    except ValueError as exc:
        raise ConfigError(f"baseline {path} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict) or data.get("version") != BASELINE_VERSION:
        raise ConfigError(f"baseline {path}: expected an object with version {BASELINE_VERSION}")
    hits = data.get("hits")
    if not isinstance(hits, list) or not all(isinstance(h, str) and h for h in hits):
        raise ConfigError(f"baseline {path}: `hits` must be a list of non-empty strings")
    return sorted(set(hits))


def render_baseline(hits: list[str]) -> str:
    """Sorted, one hit per line, so a baseline diff reviews cleanly."""
    lines = ",\n".join("    " + json.dumps(h, ensure_ascii=False) for h in sorted(set(hits)))
    body = "[\n" + lines + "\n  ]" if lines else "[]"
    return f'{{\n  "version": {BASELINE_VERSION},\n  "hits": {body}\n}}\n'


# -------------------------------------------------------------------- CLI

def _report(added: list[str], hits: dict[str, str]) -> None:
    print(f"{LABEL}: {len(added)} hit(s) beyond the baseline:")
    for hit in added:
        print(f"  [{hit.split(':')[0]}] {hit.partition(': ')[2] or hit}: {hits[hit]}")


def _load_baseline(path: Path, name: str, init: bool) -> list[str] | int:
    if init:
        if path.exists():
            print(f"{LABEL}: {name} already exists; --init never overwrites it")
            return EXIT_CONFIG
        return []
    if not path.is_file():
        print(f"{LABEL}: FAIL: baseline {name} is missing -- run `python scripts/start_here_ratchet.py --init`")
        return EXIT_RISE
    try:
        return read_baseline(path)
    except ConfigError as exc:
        print(f"{LABEL}: BASELINE ERROR: {exc}")
        return EXIT_CONFIG


def _write(path: Path, hits: list[str]) -> None:
    # runtime-write-exempt: the repo's own baseline file, named by the config, never a code folder
    path.write_text(render_baseline(hits), encoding="utf-8", newline="\n")


def run(root: Path, *, init: bool, update: bool, allow_additions: bool) -> int:
    try:
        settings = parse_config(read_toml(root))
    except ConfigError as exc:
        print(f"{LABEL}: CONFIG ERROR: {exc}")
        return EXIT_CONFIG
    if settings is None:
        if init or update:
            print(f"{LABEL}: not enabled -- set [start_here_ratchet] enabled = true in .fleet.toml first")
            return EXIT_CONFIG
        print(f"{LABEL}: not enabled (no [start_here_ratchet] enabled = true in .fleet.toml)")
        return EXIT_PASS
    if settings.exempt is not None:
        if init or update:
            print(f"{LABEL}: exempt -- there is no baseline to write")
            return EXIT_CONFIG
        print(f"{LABEL}: PASS (exempt: {settings.exempt})")
        return EXIT_PASS
    baseline_path = _baseline.resolve(root, settings.baseline, DEFAULT_BASELINE, LABEL)
    if baseline_path is None:
        return EXIT_CONFIG
    baseline = _load_baseline(baseline_path, settings.baseline, init)
    if isinstance(baseline, int):
        return baseline
    try:
        hits = scan(root, settings)
    except NotConfirmed as exc:
        print(f"{LABEL}: NOT CONFIRMED: {exc}")
        print("  (a page could not be checked, so this is neither a pass nor a hit)")
        return EXIT_NOT_CONFIRMED
    added = sorted(h for h in hits if h not in baseline)
    gone = sorted(h for h in baseline if h not in hits)
    if init:
        _write(baseline_path, list(hits))
        print(f"{LABEL}: wrote {settings.baseline} with {len(hits)} hit(s)")
        return EXIT_PASS
    if update:
        if added and not allow_additions:
            _report(added, hits)
            print(f"{LABEL}: nothing written -- add the missing piece, or raise the baseline with --allow-additions")
            return EXIT_RISE
        _write(baseline_path, list(hits))
        print(f"{LABEL}: {settings.baseline} now has {len(hits)} hit(s) ({len(gone)} dropped, {len(added)} added)")
        return EXIT_PASS
    if added:
        _report(added, hits)
        print("  Every app carries docs/start-here.md and docs/quick-reference.md "
              "(docs/start-here-ratchet.md). Or (reviewed) raise the baseline with "
              "`--update-baseline --allow-additions`, or declare `exempt` with a reason.")
        return EXIT_RISE
    print(f"{LABEL}: PASS ({len(hits)} baselined hit(s), none new)")
    if gone:
        print(f"  {len(gone)} baselined hit(s) are fixed -- run "
              "`python scripts/start_here_ratchet.py --update-baseline` to lower it")
    return EXIT_PASS


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else None)
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help="repo root (default: this repo)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--init", action="store_true", help="write the first baseline; never overwrites")
    mode.add_argument("--update-baseline", action="store_true", help="drop fixed hits (shrink only)")
    parser.add_argument("--allow-additions", action="store_true",
                        help="with --update-baseline: also add hits (shows in review)")
    args = parser.parse_args(argv)
    if args.allow_additions and not args.update_baseline:
        parser.error("--allow-additions only applies with --update-baseline")
    return run(args.root.resolve(), init=args.init, update=args.update_baseline,
               allow_additions=args.allow_additions)


if __name__ == "__main__":
    # Reports contain non-ASCII; a cp1252 console would otherwise crash after the verdict.
    for _stream in (sys.stdout, sys.stderr):
        _stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]  # real console streams are TextIOWrapper
    sys.exit(main())
