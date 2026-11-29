"""Ratchet on the fleet's shared vocabulary: avoided words may only go down.

Two glossaries name things: the fleet glossary (`docs/fleet-glossary.md`,
vendored from project-scaffolding) holds the words every repo shares, and the
repo's own `GLOSSARY.md` holds the app's words. An entry is a bold term, a
one- or two-sentence definition and optional `_Avoid_:` and `_Spellings_:`
lines (docs/glossary.md). This stage reads both and checks four rules:

  * `avoided-word` -- a word a glossary lists under `_Avoid_` used in a tracked
    text file (docs, UI strings, identifiers). Every casing of it counts:
    `gizmo panel`, `gizmo_panel`, `GizmoPanel`, `GIZMO_PANEL`. Counted per file
    against a committed baseline, so existing uses do not block and new ones
    fail. A use that must stay carries `glossary-exempt: <reason>` on its line
    or on the comment line right above it.
  * `glossary-format` -- a glossary entry that breaks the format: no
    definition, more than two sentences, a duplicate term, an unknown or
    repeated field, an empty list, a field outside an entry. Never baselined.
  * `avoided-defined` -- a word one glossary avoids that a glossary also
    defines as a term or spelling. Never baselined.
  * `fleet-redefined` -- a repo glossary entry that defines a fleet term
    again. Never baselined.

Terms compare by their words, whatever the casing or separator: `Session
host`, `session_host`, `SessionHost` and `session-host` are one term. Text
inside a closed HTML comment is not read, so a commented-out entry never
counts.

Opt-in, per adopter, in its own `.fleet.toml`:

    [glossary_ratchet]
    enabled        = true
    baseline       = ".ratchets/glossary.json"  # default
    fleet_glossary = "docs/fleet-glossary.md"   # default; the vendored copy
    glossary       = "GLOSSARY.md"              # default; may not exist yet
    exclude        = ["vendor/**"]              # globs; never scanned

Exit codes: 0 pass or not enabled; 1 an avoided-word count rose, a
never-baselined rule found something, or the baseline is missing / a mode was
refused; 2 bad configuration, baseline or arguments; 3 NOT CONFIRMED (the fleet
glossary is missing or unreadable, `git` unusable, a file that cannot be read
or decoded) -- the gate fails on it. Modes: `check`, `--init`,
`--update-baseline` (shrink only), `--update-baseline --allow-additions`
(shows in review).

Vendor-verbatim (manifest key `glossary_ratchet`, with `fleet_glossary`),
stdlib-only.
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import re
import subprocess
import sys
import tomllib
from collections import Counter
from dataclasses import dataclass, field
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
        print(f"glossary ratchet: NOT CONFIRMED: {name}.py is missing beside this script -- vendor both "
              "(manifest keys glossary_ratchet and ratchet_baseline)")
        sys.exit(3)


_baseline = _load_sibling("ratchet_baseline")  # where the baseline lives, and its move into .ratchets/

REPO_ROOT = Path(__file__).resolve().parent.parent

BASELINED = "avoided-word"
STRICT_RULES: tuple[str, ...] = ("glossary-format", "avoided-defined", "fleet-redefined")
RULES: tuple[str, ...] = (BASELINED, *STRICT_RULES)
DEFAULT_BASELINE = ".ratchets/glossary.json"
DEFAULT_FLEET = "docs/fleet-glossary.md"
DEFAULT_REPO = "GLOSSARY.md"
BASELINE_VERSION = 1
MAX_SENTENCES = 2
BUILTIN_EXCLUDES = ("**/node_modules/**", "**/.venv/**", "**/venv/**")
GIT_TIMEOUT_S = 120
EXIT_PASS, EXIT_RISE, EXIT_CONFIG, EXIT_NOT_CONFIRMED = 0, 1, 2, 3
LABEL = "glossary ratchet"

# Vendor-verbatim module: derives the flag locally (the shared `src/no_window.py`
# would not resolve in a consumer tree), the documented exception.
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

_CONFIG_KEYS = {"enabled", "baseline", "fleet_glossary", "glossary", "exclude"}

_ENTRY = re.compile(r"^\*\*([^*]+?)\*\*:\s*(.*?)\s*\\?\s*$")
_BARE_TERM = re.compile(r"^\*\*[^*]+\*\*\s*:?\s*\\?\s*$")
_FIELD = re.compile(r"^_([A-Za-z][A-Za-z ]*)_:\s*(.*?)\s*\\?\s*$")
FIELDS = ("Avoid", "Spellings")
_FENCE = re.compile(r"^\s*(```|~~~)")
# A closed HTML comment. Fenced blocks and code spans are matched first (group 1) so a `<!--` in them stays
# literal, and an unclosed one matches nothing: a typo must not silently drop every entry below it.
_HIDDEN = re.compile(r"(^[ \t]*(?:```|~~~).*?(?:\n[ \t]*(?:```|~~~)|\Z)|`[^`\n]*`)|<!--.*?-->", re.M | re.S)
# A full stop ends a sentence unless it closes a common abbreviation.
_SENTENCE_END = re.compile(r"(?<!\be\.g)(?<!\bi\.e)(?<!\betc)(?<!\bvs)[.!?](?=\s|$)")
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_SPLIT = re.compile(r"[^A-Za-z0-9]+")

#: Any line starting with one of these can carry the marker for the line below it, in any file type.
_MARKER_LINE = ("#", "//", "/*", "*", "<!--", "<#", "rem ", "@rem ", "::", ";")
_EXEMPT = re.compile(r"(?<![\w\-])glossary-exempt\b:?\s*(.*)")


class ConfigError(RuntimeError):
    """The adopter's configuration or baseline is unusable (exit 2)."""


class NotConfirmed(RuntimeError):
    """A glossary or the tree could not be read through (exit 3)."""


@dataclass(frozen=True)
class Config:
    baseline: str
    fleet_glossary: str
    glossary: str
    exclude: tuple[str, ...] = ()


# ------------------------------------------------------------------ config

def _str_list(table: dict[str, object], name: str) -> tuple[str, ...]:
    value = table.get(name, [])
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise ConfigError(f"[glossary_ratchet] {name} must be a list of non-empty strings")
    return tuple(v.replace("\\", "/") for v in value)


def _path_key(table: dict[str, object], name: str, default: str) -> str:
    value = table.get(name, default)
    if not isinstance(value, str) or not value.strip("/"):
        raise ConfigError(f"[glossary_ratchet] {name} must be a non-empty repo-relative path")
    return value.replace("\\", "/").strip("/")


def parse_config(toml_text: str) -> Config | None:
    """`[glossary_ratchet]` -> `Config`, or None when the stage is not enabled."""
    table = tomllib.loads(toml_text).get("glossary_ratchet")
    if table is None:
        return None
    if not isinstance(table, dict):
        raise ConfigError("[glossary_ratchet] must be a table")
    unknown = sorted(set(table) - _CONFIG_KEYS)
    if unknown:
        raise ConfigError(f"[glossary_ratchet]: unknown key(s) {', '.join(unknown)}")
    enabled = table.get("enabled", False)
    if not isinstance(enabled, bool):
        raise ConfigError("[glossary_ratchet] enabled must be true or false")
    if not enabled:
        return None
    baseline = _baseline.configured(table.get("baseline", DEFAULT_BASELINE), DEFAULT_BASELINE)
    if not isinstance(baseline, str) or not baseline:
        raise ConfigError("[glossary_ratchet] baseline must be a non-empty string")
    fleet, repo = _path_key(table, "fleet_glossary", DEFAULT_FLEET), _path_key(table, "glossary", DEFAULT_REPO)
    if fleet.lower() == repo.lower():
        raise ConfigError("[glossary_ratchet] fleet_glossary and glossary must be two different files")
    return Config(baseline, fleet, repo, _str_list(table, "exclude"))


def vendored_dests(toml_text: str) -> tuple[str, ...]:
    table = tomllib.loads(toml_text).get("vendored")
    found = []
    for entry in (table.values() if isinstance(table, dict) else ()):
        value = entry.get("dest") if isinstance(entry, dict) else None
        if isinstance(value, str) and value.strip("/"):
            found.append(value.replace("\\", "/").strip("/"))
    return tuple(sorted(found))


def load_config(root: Path) -> tuple[Config | None, tuple[str, ...]]:
    """(config or None when not enabled, `[vendored]` dests)."""
    try:
        text = (root / ".fleet.toml").read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"cannot read .fleet.toml: {type(exc).__name__}") from exc
    try:
        return parse_config(text), vendored_dests(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f".fleet.toml is not valid TOML: {exc}") from exc


# --------------------------------------------------------------- glossary

def words(text: str) -> tuple[str, ...]:
    """A term's words, lower case: every casing and separator of one term gives the same tuple."""
    return tuple(w.lower() for w in _SPLIT.split(_CAMEL.sub(" ", text)) if w)


@dataclass
class Entry:
    term: str
    line: int
    definition: str = ""
    avoid: list[tuple[int, str]] = field(default_factory=list)  # (line, word)
    spellings: list[tuple[int, str]] = field(default_factory=list)
    seen: set[str] = field(default_factory=set)  # fields already given


@dataclass
class Glossary:
    path: str
    entries: list[Entry] = field(default_factory=list)
    problems: list[tuple[int, str]] = field(default_factory=list)  # (line, what is wrong)

    def defined(self) -> dict[tuple[str, ...], str]:
        """Words of every term and spelling -> the term that owns them."""
        out: dict[tuple[str, ...], str] = {}
        for entry in self.entries:
            for name in (entry.term, *(s for _, s in entry.spellings)):
                out.setdefault(words(name), entry.term)
        return out


def _split_list(value: str) -> list[str]:
    return [item.strip().strip("`") for item in value.split(",") if item.strip().strip("`")]


def _add_field(entry: Entry | None, name: str, value: str, number: int, gloss: Glossary) -> None:
    if name not in FIELDS:
        gloss.problems.append((number, f"unknown field `_{name}_:` (fields: {', '.join(FIELDS)})"))
        return
    if entry is None:
        gloss.problems.append((number, f"`_{name}_:` outside an entry -- it must follow a `**Term**:` line"))
        return
    if name in entry.seen:
        gloss.problems.append((number, f"`{entry.term}` gives `_{name}_:` twice"))
        return
    entry.seen.add(name)
    items = _split_list(value)
    if not items:
        gloss.problems.append((number, f"`{entry.term}` has an empty `_{name}_:` list"))
    target = entry.avoid if name == "Avoid" else entry.spellings
    target.extend((number, item) for item in items)


def _close(entry: Entry | None, gloss: Glossary) -> None:
    if entry is None:
        return
    if not entry.definition:
        gloss.problems.append((entry.line, f"`{entry.term}` has no definition"))
    elif len(_SENTENCE_END.findall(entry.definition)) > MAX_SENTENCES:
        gloss.problems.append((entry.line, f"`{entry.term}`'s definition is longer than {MAX_SENTENCES} sentences"))
    gloss.entries.append(entry)


def _without_comments(text: str) -> str:
    """The text as it renders: HTML comments blanked, their newlines kept so line numbers hold."""
    return _HIDDEN.sub(lambda m: m.group(1) or "\n" * m.group(0).count("\n"), text)


def parse_glossary(text: str, path: str) -> Glossary:
    """Entries and format problems; an entry runs from its `**Term**:` line to the next one or a heading."""
    gloss = Glossary(path)
    entry: Entry | None = None
    fenced = False
    for number, line in enumerate(_without_comments(text).splitlines(), 1):
        if _FENCE.match(line):
            fenced = not fenced
            continue
        if fenced or not line.strip():
            continue
        if line.startswith("#"):
            _close(entry, gloss)
            entry = None
        elif match := _ENTRY.match(line):
            _close(entry, gloss)
            entry = Entry(match.group(1).strip(), number, match.group(2))
        elif _BARE_TERM.match(line):
            gloss.problems.append((number, "a bold term with no definition on its line -- write `**Term**: definition`"))
        elif match := _FIELD.match(line):
            _add_field(entry, match.group(1).strip(), match.group(2), number, gloss)
        elif entry is not None:
            entry.definition = f"{entry.definition} {line.strip().rstrip(chr(92)).strip()}".strip()
    _close(entry, gloss)
    seen: dict[tuple[str, ...], str] = {}
    for item in gloss.entries:
        key = words(item.term)
        if key in seen:
            gloss.problems.append((item.line, f"`{item.term}` repeats the term `{seen[key]}`"))
        seen.setdefault(key, item.term)
    return gloss


def strict_findings(fleet: Glossary, repo: Glossary | None) -> list[tuple[str, int, str, str]]:
    """(path, line, rule, message) for the three never-baselined rules."""
    glossaries = [g for g in (fleet, repo) if g is not None]
    found = [(g.path, line, "glossary-format", what) for g in glossaries for line, what in g.problems]
    defined: dict[tuple[str, ...], tuple[str, str]] = {}
    for g in glossaries:
        for key, term in g.defined().items():
            defined.setdefault(key, (g.path, term))
    for g in glossaries:
        for entry in g.entries:
            for line, word in entry.avoid:
                if words(word) in defined:
                    where, term = defined[words(word)]
                    found.append((g.path, line, "avoided-defined",
                                  f"`{word}` is avoided by `{entry.term}` but defined as `{term}` in {where}"))
    if repo is not None:
        fleet_terms = fleet.defined()
        for entry in repo.entries:
            for name in (entry.term, *(s for _, s in entry.spellings)):
                if words(name) in fleet_terms:
                    found.append((repo.path, entry.line, "fleet-redefined",
                                  f"`{name}` is the fleet term `{fleet_terms[words(name)]}` -- "
                                  f"use it as {fleet.path} defines it, never define it again"))
    return sorted(found)


def avoided_words(glossaries: list[Glossary]) -> dict[str, str]:
    """Every avoided word -> the term to use instead."""
    out: dict[str, str] = {}
    for g in glossaries:
        for entry in g.entries:
            for _, word in entry.avoid:
                if words(word):
                    out.setdefault(word, entry.term)
    return out


def avoided_pattern(avoided: dict[str, str]) -> re.Pattern[str] | None:
    """Any avoided word in any casing or separator, not inside a longer word; a plural `s` still counts."""
    if not avoided:
        return None
    bodies = sorted({r"[\s_\-]*".join(re.escape(w) for w in words(word)) for word in avoided}, key=len, reverse=True)
    # Case-sensitive edges, so `myGizmoPanel` and `GIZMO_PANEL=` match but `agizmo panel` does not.
    return re.compile(r"(?:(?<![A-Za-z0-9])|(?<=[a-z0-9])(?=[A-Z]))(?i:(?:" + "|".join(bodies) + r")s?)(?![a-z0-9])")


# ------------------------------------------------------------------- files

def _glob_regex(glob: str) -> re.Pattern[str]:
    """Repo-root-anchored glob -> regex; `**/` is zero or more directories."""
    tokens = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}
    parts = re.split(r"(\*\*/|\*\*|\*|\?)", glob)
    return re.compile("".join(tokens.get(p, re.escape(p)) for p in parts) + r"\Z")


def in_scope(path: str, cfg: Config, vendored: tuple[str, ...]) -> bool:
    """A file the repo owns: not a glossary, not a vendored copy, not excluded, not this ratchet's baseline."""
    if path in (cfg.baseline, cfg.fleet_glossary, cfg.glossary):
        return False
    if any(path == d or path.startswith(d + "/") for d in vendored):
        return False
    return not any(_glob_regex(g).match(path) for g in (*BUILTIN_EXCLUDES, *cfg.exclude))


def tracked_files(root: Path) -> list[str]:
    """Tracked and untracked-but-not-ignored files, so a new file counts before it is committed."""
    cmd = ["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"]
    try:
        proc = subprocess.run(
            cmd, capture_output=True, stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW, timeout=GIT_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise NotConfirmed(f"git could not start ({type(exc).__name__})") from exc
    if proc.returncode != 0:
        raise NotConfirmed(f"git ls-files exited {proc.returncode}")
    try:
        return sorted(set(filter(None, proc.stdout.decode("utf-8").split("\0"))))
    except UnicodeDecodeError as exc:
        raise NotConfirmed("git ls-files returned a path that is not UTF-8") from exc


def read_text(root: Path, path: str) -> str | None:
    """The file's text; None for a binary file or one no longer on disk."""
    full = root / path
    try:
        if not full.is_file():
            return None
        data = full.read_bytes()
    except OSError as exc:
        raise NotConfirmed(f"{path}: cannot be read ({type(exc).__name__})") from exc
    wide = data.startswith((b"\xff\xfe", b"\xfe\xff"))  # UTF-16, as Windows PowerShell redirects write it
    if not wide and b"\0" in data[:8192]:
        return None
    try:
        return data.decode("utf-16" if wide else "utf-8-sig")
    except UnicodeDecodeError as exc:
        raise NotConfirmed(f"{path}: is not UTF-8 (byte {exc.start}); list it in `exclude` if it is not text") from exc


def load_glossaries(root: Path, cfg: Config) -> tuple[Glossary, Glossary | None]:
    """(fleet, repo or None when the repo has no glossary yet); a missing fleet glossary is not confirmed."""
    fleet_text = read_text(root, cfg.fleet_glossary)
    if fleet_text is None:
        raise NotConfirmed(f"the fleet glossary {cfg.fleet_glossary} is missing -- vendor it from "
                           "project-scaffolding (manifest key fleet_glossary)")
    repo_text = read_text(root, cfg.glossary)
    repo = parse_glossary(repo_text, cfg.glossary) if repo_text is not None else None
    return parse_glossary(fleet_text, cfg.fleet_glossary), repo


def _exemption(lines: list[str], index: int) -> str | None:
    """The reason from a marker on line `index` or the comment line right above; '' when bare, None when none."""
    found: str | None = None
    for probe in (index - 1, index):
        if probe < 0 or (probe != index and not lines[probe].lstrip().lower().startswith(_MARKER_LINE)):
            continue
        match = _EXEMPT.search(lines[probe])
        if match:
            reason = re.sub(r"(?:-->|\*/|#>)\s*$", "", match.group(1)).strip(" ;,")
            found = reason or found or ""
    return found


@dataclass
class Tree:
    found: dict[str, list[tuple[int, str]]] = field(default_factory=dict)  # path -> (line, matched text)
    exempted: list[tuple[str, int, str]] = field(default_factory=list)  # (path, line, reason)
    bare: list[tuple[str, int]] = field(default_factory=list)  # markers with no reason, not honoured
    scanned: int = 0
    skipped: int = 0  # binary files


def scan_source(text: str, path: str, pattern: re.Pattern[str], tree: Tree) -> None:
    lines = text.splitlines()
    hits: list[tuple[int, str]] = []
    for index, line in enumerate(lines):
        matched = [m.group(0) for m in pattern.finditer(line)]
        if not matched:
            continue
        reason = _exemption(lines, index)
        if reason:
            tree.exempted.append((path, index + 1, reason))
            continue
        if reason == "":
            tree.bare.append((path, index + 1))
        hits += [(index + 1, m) for m in matched]
    if hits:
        tree.found[path] = hits


def scan_tree(root: Path, cfg: Config, vendored: tuple[str, ...], pattern: re.Pattern[str] | None) -> Tree:
    tree = Tree()
    if pattern is None:
        return tree
    for path in tracked_files(root):
        if not in_scope(path, cfg, vendored):
            continue
        text = read_text(root, path)
        if text is None:
            tree.skipped += 1
            continue
        tree.scanned += 1
        scan_source(text, path, pattern, tree)
    return tree


# ---------------------------------------------------------------- baseline

def read_baseline(path: Path) -> Counter[str]:
    """Baseline file -> avoided-word count per file. Raises `ConfigError` on anything off."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["version"] != BASELINE_VERSION:
            raise ValueError(f"version is not {BASELINE_VERSION}")
        out: Counter[str] = Counter()
        for item in data["entries"]:
            counts = item["counts"]
            if set(counts) != {BASELINED} or type(counts[BASELINED]) is not int or counts[BASELINED] <= 0:
                raise ValueError(f"`counts` must hold only a positive `{BASELINED}` count")
            out[str(item["key"])] = counts[BASELINED]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ConfigError(f"baseline {path.name} is unusable ({type(exc).__name__}: {exc})") from exc
    return out


def write_baseline(path: Path, counts: Counter[str]) -> None:
    """Sorted, one file per line, no line numbers and no matched text, so a diff reviews cleanly."""
    lines = ["    " + json.dumps({"key": key, "counts": {BASELINED: counts[key]}}, ensure_ascii=False)
             for key in sorted(counts) if counts[key]]
    body = "[\n" + ",\n".join(lines) + "\n  ]" if lines else "[]"
    # runtime-write-exempt: the repo's own baseline file, named by the config, never a code folder
    path.write_text(f'{{\n  "version": {BASELINE_VERSION},\n  "entries": {body}\n}}\n', encoding="utf-8", newline="\n")


# -------------------------------------------------------------------- CLI

@dataclass
class Run:
    """One scan compared with the baseline."""

    cfg: Config
    tree: Tree
    strict: list[tuple[str, int, str, str]]
    avoided: dict[str, str]
    baseline: Counter[str]
    repo_found: bool

    @property
    def current(self) -> Counter[str]:
        return Counter({path: len(hits) for path, hits in self.tree.found.items()})

    def diff(self) -> tuple[Counter[str], int]:
        """(per file, the count beyond the baseline; how many baselined uses are gone)."""
        current = self.current
        return current - self.baseline, sum((self.baseline - current).values())

    def instead(self, matched: str) -> str:
        """The term to use for a matched avoided word, its plural `s` included."""
        by_words = {words(word): term for word, term in self.avoided.items()}
        key = words(matched)
        singular = (*key[:-1], key[-1][:-1]) if key and key[-1].endswith("s") else key
        return by_words.get(key) or by_words.get(singular) or "?"

    def report_added(self, added: Counter[str]) -> None:
        print(f"{LABEL}: {sum(added.values())} avoided word(s) beyond the baseline, in {len(added)} file(s):")
        for path in sorted(added):
            had = self.baseline[path]
            print(f"  {path}: {had + added[path]} use(s), baseline {had}:")
            for line, matched in self.tree.found[path]:
                print(f"    {path}:{line}: [{BASELINED}] `{matched}` -- say `{self.instead(matched)}`")

    def report_strict(self) -> None:
        print(f"{LABEL}: {len(self.strict)} glossary problem(s), never baselined:")
        for path, line, rule, what in self.strict:
            print(f"  {path}:{line}: [{rule}] {what}")

    def report_context(self) -> None:
        if not self.repo_found:
            print(f"  {self.cfg.glossary}: none yet -- only the fleet glossary's words are checked")
        print(f"  {len(self.avoided)} avoided word(s); {self.tree.scanned} text file(s) read, "
              f"{self.tree.skipped} binary or missing not read; {len(self.tree.exempted)} exemption(s)"
              + (":" if self.tree.exempted else ""))
        for path, line, why in sorted(self.tree.exempted):
            print(f"    {path}:{line}: {why}")
        for path, line in sorted(self.tree.bare):
            print(f"    {path}:{line}: a `glossary-exempt` marker with no reason -- not honoured")


def _check(run: Run) -> int:
    added, gone = run.diff()
    code = EXIT_PASS
    if run.strict:
        run.report_strict()
        print("  Fix the glossary entry (docs/glossary.md); these rules have no baseline.")
        code = EXIT_RISE
    if added:
        run.report_added(added)
        print("  Use the glossary's term instead (docs/glossary-ratchet.md). A use that must stay carries "
              "`glossary-exempt: <reason>`; or (reviewed) raise the baseline with "
              "`--update-baseline --allow-additions`.")
        code = EXIT_RISE
    if code == EXIT_PASS:
        print(f"{LABEL}: PASS ({sum(run.current.values())} avoided word(s) found, none beyond the baseline)")
    run.report_context()
    if gone and not added:
        print(f"  {gone} baselined use(s) are gone -- run "
              "`python scripts/glossary_ratchet.py --update-baseline` to lower it")
    return code


def _write(run: Run, path: Path, *, init: bool, allow_additions: bool) -> int:
    added, gone = run.diff()
    if added and not init and not allow_additions:
        run.report_added(added)
        print(f"{LABEL}: nothing written -- use the glossary's term, or raise the baseline with --allow-additions")
        return EXIT_RISE
    write_baseline(path, run.current)
    change = "" if init else f" ({gone} dropped, {sum(added.values())} added)"
    print(f"{LABEL}: {run.cfg.baseline} now has {sum(run.current.values())} use(s) "
          f"in {len(run.current)} file(s){change}")
    run.report_context()
    if run.strict:
        run.report_strict()
        return EXIT_RISE
    return EXIT_PASS


def _load_baseline(baseline_path: Path, cfg: Config, init: bool) -> Counter[str] | int:
    """The committed baseline (empty for `--init`), or the exit code that refuses the run."""
    if init:
        if baseline_path.exists():
            print(f"{LABEL}: {cfg.baseline} already exists; --init never overwrites it")
            return EXIT_CONFIG
        return Counter()
    if not baseline_path.is_file():
        print(f"{LABEL}: FAIL: baseline {cfg.baseline} is missing -- run `python scripts/glossary_ratchet.py --init`")
        return EXIT_RISE
    return read_baseline(baseline_path)


def run(root: Path, *, init: bool, update: bool, allow_additions: bool) -> int:
    try:
        cfg, vendored = load_config(root)
        if cfg is None:
            if init or update:
                print(f"{LABEL}: not enabled -- set [glossary_ratchet] enabled = true in .fleet.toml first")
                return EXIT_CONFIG
            print(f"{LABEL}: not enabled (no [glossary_ratchet] enabled = true in .fleet.toml)")
            return EXIT_PASS
        baseline_path = _baseline.resolve(root, cfg.baseline, DEFAULT_BASELINE, LABEL)
        if baseline_path is None:
            return EXIT_CONFIG
        baseline = _load_baseline(baseline_path, cfg, init)
        if isinstance(baseline, int):
            return baseline
        fleet, repo = load_glossaries(root, cfg)
        avoided = avoided_words([g for g in (fleet, repo) if g is not None])
        tree = scan_tree(root, cfg, vendored, avoided_pattern(avoided))
        state = Run(cfg, tree, strict_findings(fleet, repo), avoided, baseline, repo is not None)
    except ConfigError as exc:
        print(f"{LABEL}: CONFIG ERROR: {exc}")
        return EXIT_CONFIG
    except NotConfirmed as exc:
        print(f"{LABEL}: NOT CONFIRMED: {exc}")
        print("  (the glossaries or the tree could not be read through, so this is not a pass)")
        return EXIT_NOT_CONFIRMED
    if init or update:
        return _write(state, baseline_path, init=init, allow_additions=allow_additions)
    return _check(state)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else None)
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help="repo root (default: this repo)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--init", action="store_true", help="write the first baseline; never overwrites")
    mode.add_argument("--update-baseline", action="store_true", help="drop uses now gone (shrink only)")
    parser.add_argument("--allow-additions", action="store_true",
                        help="with --update-baseline: also add uses (shows in review)")
    args = parser.parse_args(argv)
    if args.allow_additions and not args.update_baseline:
        parser.error("--allow-additions only applies with --update-baseline")
    return run(args.root.resolve(), init=args.init, update=args.update_baseline,
               allow_additions=args.allow_additions)


if __name__ == "__main__":
    # Paths can be non-ASCII; a cp1252 console would otherwise crash after the verdict.
    for _stream in (sys.stdout, sys.stderr):
        _stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]  # real console streams are TextIOWrapper
    sys.exit(main())
