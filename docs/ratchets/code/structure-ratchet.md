# Structure ratchet

`scripts/structure_ratchet.py` is a baseline-and-ratchet stage for the pre-ship gate. It enforces the [repo layout](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/repo-standards/repo-layout.md) with these checks: **file size**, **function length**, the **folder rules**, the **layer contract**, the **root layout**, **extra roots**, **root files**, **folder types**, **second-level placement** and **redundant exceptions**. All but the root layout fail when a new offender appears, or when a baselined one grows; existing offenders never block work, and they cannot grow either. The folder rules only warn until a repo switches them on. A **near-limit band** holds the files and functions just under their limits to a shrink-only count, so a split that stops at 990 lines fails the same way. A **warning band** lists every member of that band on every check; the listing itself never fails. The root layout is never baselined.

It reuses the shape of the [docs ratchet](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/ratchets/writing/docs-ratchet.md) and the [comment ratchet](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/ratchets/code/comment-ratchet.md): an opt-in `.fleet.toml` table, a committed baseline, the same flags, and exit 3 for "not confirmed". It is its own script, and not a check inside the [static-analysis ratchet](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/ratchets/code/static-ratchet.md), because that one needs Node and ruff; this one is stdlib-only and runs anywhere Python 3.11 does.

## The checks

| Check | Rule (defaults) | Baseline key → field |
|---|---|---|
| File size | A file over **1,000 lines** fails when new; a baselined one may not grow past its count | `size:<path>` → `lines` |
| Function length | A Python or JS function over **100 lines** fails when new; a baselined one may not grow | `fn:<path>:<qualname>` → `lines` |
| Loose files (warn-first) | A folder with subfolders holds more than **7 loose files** | `loose:<folder>` → `files` |
| Folder entries (warn-first) | Any folder shows more than **20 entries** | `entries:<folder>` → `entries` |
| Name claims (warn-first) | A loose file is named after a sibling subfolder | `name-claim:<folder>` → `files` |
| Thin subfolders (warn-first) | A subfolder holds fewer than **3 files** | `thin:<parent folder>` → `folders` |
| Init-only packages (warn-first) | A package keeps all its code in `__init__.py` | `init-only:<folder>` → `packages` |
| Test level (warn-first) | A folder under `tests/` is not one of `unit`, `api`, `e2e` | `test-level:<folder>` → `files` |
| Test domain (warn-first) | A test file in `tests/` or directly in a level, outside a domain folder | `test-domain:<folder>` → `files` |
| Security tests (warn-first) | No `tests/security/`; `tests/unit/security/` and `tests/api/security/` exist | `security-tests:<folder>` → `folders` |
| Layer contract | A Python file under `src/` that imports the `app` package fails | `layer:<path>:<module>` → `imports` |
| Unmeasured | A JS function whose end the scanner cannot find is recorded, never passed | `unmeasured:<path>` → `functions` |
| Near-limit band | The count of files at **900–1,000 lines** and of functions at **90–100 lines** may not rise | `band` → `files`, `functions` |
| Root layout | A required root folder with no tracked file fails; so does a tracked root folder the declared `shape` and `extra_roots` do not list | none: not baselined |
| Extra root | A tracked `extra_roots` folder the shape's preset does not list fails when not recorded | `root_extras` → the folder names (top-level list) |
| Root files | A tracked root file neither the common set nor the shape lists fails when not recorded | `shape_contract.root_files` → the file names |
| Folder types | A file whose extension its folder's type does not take fails when its folder is new or holds more than recorded | `shape_contract.folder_types` → `{folder: files}` |
| Second-level placement | A file under a home root (`webapp-tray`: `app/`, `src/`) that sits in no home fails when its folder is new or holds more than recorded | `place:<folder>` → `files` |
| Redundant exception | An `extra_roots` or `extra_root_files` entry the preset already allows fails when not recorded | `shape_contract.redundant` → the entries (`name/` for a folder) |

Tests get the same limits as code. Each failure message names the rule, the limit, where the code goes instead, and the section of `docs/repo-standards/repo-layout.md` that says so:

```
structure ratchet: 1 finding(s) above the baseline:
  [folder entries] src/ shows 46 entries (limit 20); baseline 45
      split it by meaning into subfolders of about 12 entries, in one change; a folder of images or data is declared in `asset_folders` instead. See project-scaffolding docs/repo-standards/repo-layout.md#folder-entries
```

The anchors (`#file-size`, `#function-length`, `#loose-files`, `#folder-entries`, `#name-claims`, `#thin-subfolders`, `#init-only-packages`, `#test-layout`, `#layer-contract`, `#extra-roots`, `#root-files`, `#folder-types`, `#second-level-placement`, and one per shape id for the root layout) are pinned by a test, so renaming a heading in `repo-layout.md` fails until the script follows.

## What is measured

**File size** counts lines as an editor shows them (a missing final newline still ends a line; CRLF counts once) in `.py`, `.js`, `.mjs`, `.ts`, `.css`, `.html`, `.ps1` and `.sql` files.

**Python functions** come from `ast`: from the `def` line to `end_lineno`, decorators excluded. Every function is measured, nested ones and methods included, under a dotted name (`Class.method`, `outer.inner`). A nested function also counts inside its outer function, so the outer one is held as a whole.

**JS functions** (`.js`, `.mjs`) come from a single tokenizing pass with a brace stack. Strings, template literals (with nested `${}` code), comments and regex literals never move the stack; a `/` is read as a regex where an expression may start, and as a division after a value, `)` or `]`. A `{` opens a function body after:

- `function name(...)`, `function (...)`, `async` and generator forms;
- `name(...)` at the start of a class or object member, with `static`, `async`, `get`, `set`, `*` or `#` before it;
- `=>` (an arrow function with a block body).

A function expression takes the name it is bound to (`const mountHome = async () => {`, `save: function () {`), `default` for `export default function`, and otherwise `<anonymous>`. Methods are qualified by their class. So a view's `mountView()` closure is measured as a whole, and each helper inside it as `mountView.helper`.

**Same-named functions** in one file rank by length: `name` is the longest, then `name~2`, and so on. Only functions over the limit take part, so adding a short `<anonymous>` callback, or reordering, never renames a recorded one. No key holds a line number, so code inserted above a function never re-flags it.

**The layer contract** reads `import` and `from ... import` statements anywhere in a file (a deferred import inside a function counts). `import app`, `import app.web` and `from app.x import y` match the `app` package; `import application`, `from src.app import x` and relative imports do not. Each pair in `layers` is a lower and an upper root: files under the lower root may not import the package at the upper root (a root with a subfolder is the dotted package, so `app.web` for the `web` folder under `app`). The default is `[["src", "app"]]`; `layers = []` turns the check off.

### Folder rules

These rules judge a folder as a person sees it in a file browser, so **loose files and entries count every file, vendored ones, `exclude` globs and generated files included**. Hidden folders and what is under them, `node_modules`, `.venv`, `venv` and `__pycache__` are not shown, and a file deleted from the working tree is not counted.

- **`loose`**: in a folder that has subfolders, every file directly in it except its marker and entry files: `__init__.py`, `__main__.py`, `conftest.py`, `py.typed`, `README.md`, `SKILL.md`, `.gitkeep`, `package.json`, `index.js`, `index.mjs`, `index.ts`, `index.html`, `index.css`, `mod.rs`. The repo root is left out: its files are held by the root files check.
- **`entries`**: files plus subfolders directly in a folder, the repo root included. There is no near-limit count: the limit is 20 and a split aims for 12.
- **`name-claim`**: a loose file whose first word (or first two together, after a `test` prefix) is a sibling subfolder's name, singular or plural: `board_lane.py` beside `board/`.
- **`thin`**: a subfolder with fewer than 3 files, everything below it included. The count is kept on the parent folder. The groups under `docs/ratchets/` are exempt.
- **`init-only`**: an `__init__.py` that defines a function or a class at its top level, in a package with no other Python module below it. Imports, constants and a docstring are a plain marker.

- **`test-level`**: a folder directly under `tests/` whose name is not in the [level list](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/repo-standards/repo-layout.md#test-layout). The count is the files below it, so a disallowed folder does not grow.
- **`test-domain`**: test files (`test_*`, `*_test.*`, `*.test.*`, `*.spec.*`, `*.Tests.ps1`) directly in `tests/` or in a level. Other files there (a `conftest.py`, a shared helper) are not counted.
- **`security-tests`**: a `tests/security/` folder exists, or a repo that has test files lacks `tests/unit/security/` or `tests/api/security/`. Those two folders are exempt from `thin` ([test layout](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/repo-standards/repo-layout.md#test-layout)).

All but `loose` and `entries` leave out vendored files and `exclude` globs, because the repo cannot fix those.

**Asset folders are exempt from every folder rule.** They are declared, never guessed: the untyped root folders `assets/`, `brand/`, `content/`, `data/` and `site/`, every folder the [folder types](#folder-types) give the type `any` or `image` (`tests/fixtures/`, `tests/e2e/fixtures/`, `tests/e2e/shots/`), and the repo's own `asset_folders`. Each covers everything below it.

**They are warn-first.** Until a repo lists a rule in `switch_on`, its hits print as `WARN` with the five largest folders per rule, never fail and stay out of the baseline. To switch rules on, add them and record what exists once:

```toml
[structure_ratchet]
enabled       = true
switch_on     = ["loose", "entries", "name-claim", "thin", "init-only", "test-level", "test-domain", "security-tests"]
asset_folders = ["docs/screenshots"]      # images or data only; default none
```

Then run `--update-baseline --allow-additions`; from then on each count may only shrink. Adding a file to a folder already over its limit fails, so the new file goes into a subfolder.

**Fixing a hit**: split the folder by meaning, all of it in one change. Moving one file to get under the count leaves the folder half-split, which is what the rules exist to stop, and the leftover usually trips `name-claim` or `thin`. Name each subfolder for a subject a reader would look for, aim for about 12 entries each, and leave only what is about the folder as a whole beside them.

### Root layout

The presets and every layout check live in the sibling `scripts/structure_layout.py`, which `structure_ratchet.py` loads by its own path (so `python -P`, which keeps `scripts/` off `sys.path`, finds it); a missing sibling is exit 3, never a skip. The check reads the top-level `shape`, `extra_roots` and `extra_root_files` keys of the repo's own `.fleet.toml` (not the `[structure_ratchet]` table) and the root folders from the same file list as the other checks (`git ls-files --cached --others --exclude-standard`), so a new untracked folder counts as a root and an ignored one does not. A shape's preset lives in `structure_layout.py` (`SHAPES`), which keeps the scripts vendor-verbatim; this table is the same data, and a test compares the two. Each shape's root files, folder types and homes are in its contract table in [repo-layout.md](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/repo-standards/repo-layout.md), which a test compares with the script the same way.

| `shape` | Required root folders | Also allowed | `layers` default |
|---|---|---|---|
| `webapp-tray` | `app`, `src`, `tests`, `docs` | `scripts`, `data`, `brand`, `assets`, `config`, `webapp` | `[["src", "app"]]` |
| `streamlit` | `app`, `src`, `tests` | `scripts`, `data`, `brand`, `assets`, `config` | `[["src", "app"]]` |
| `pipeline-cli` | `tests` | `src`, `common`, `tools`, `scripts`, `config`, `data` | none |
| `skills-governance` | `skills`, `tests` | `src`, `hooks`, `scripts`, `architecture` | none |
| `node` | `src` | `tests`, `test`, `scripts`, `patches` | none |
| `static-site` | none | `src`, `tests`, `css`, `js`, `assets`, `games`, `content`, `site`, `scripts` | none |
| `agent-workspace` | none | `src`, `tests`, `scripts` | none |
| `service` | `src`, `tests`, `app_web`, `tray` | `scripts`, `config`, `launchers`, `assets` | none |
| `desktop-tray` | `src`, `tests` | `scripts`, `data`, `brand`, `assets`, `config` | none |

`docs`, `.github` and every hidden folder are allowed in every shape, and every shape lists `src` and `tests`, as required or allowed, so a vendored helper under `src/` and a contract check under `tests/` install at the same path in every repo. A set is required only where every repo of the shape has the folder, because `extra_roots` can add a folder but never waive one. A multi-tool `pipeline-cli` repo keeps each tool package under `tools/`, an untyped root folder that takes any file type, so it declares nothing in `extra_roots`.

- **A required folder with no tracked file** fails by name; the fix is to add it, or to correct `shape`.
- **A tracked root folder** that is in neither the preset nor `extra_roots` fails by name. The message names the shape, the folder and both fixes: move the code into a listed folder, or declare the folder in `extra_roots` with a line in the repo's `docs/layout.md`.
- **A declared exception is recorded, not free**: removing a folder from `extra_roots` fails the next run if the folder is still tracked, and the undeclared-root finding itself is never baselined (see Extra roots).
- **No `shape`** prints `layout check not applicable` and skips that one check; the others still run, so re-vendoring never breaks a repo that has not declared one. This is a declared skip, never a pass: the PASS line names the shape only when the layout was checked.
- **An unknown `shape`** is exit 3, not a skip: the layout cannot be checked against a tree that does not exist. A `shape` that is not a string, or an `extra_roots` or `extra_root_files` that is not a list of single names, is exit 2.
- **`layers`**: when the table does not set it, a shape with a layer pair supplies it (`src` never imports `app` for `webapp-tray` and `streamlit`); a repo with no `shape` keeps the default pair.

### Extra roots

A folder in `extra_roots` that is tracked and that the shape's preset does not list is a deviation. `--init` records the deviations in the baseline's top-level `root_extras` list. The check fails on a deviation that is not in the list; `--update-baseline` drops a name once the folder is gone or promoted into the preset, and adding one takes `--allow-additions`. A name the preset already lists is no deviation, whatever `.fleet.toml` still says, so promoting a folder into a preset needs no baseline edit. The reason for each declared folder is a comment beside it in `.fleet.toml` and a line in `docs/layout.md`.

### Root files

A tracked file directly at the root that neither the common set nor the shape's list allows (names or globs, `fnmatch` case-sensitive) is a loose root file. Each one is recorded by name in the baseline's `shape_contract.root_files`, declared or not, so the list only shrinks: a new one fails by name, and recording it takes `--allow-additions`. A file a repo must keep at the root is declared in `extra_root_files` in `.fleet.toml`, with its reason in a comment beside it; the failure message says whether a file is declared, and the declaration is what the redundancy check reads.

```
structure ratchet: 1 finding(s) above the baseline:
  [root file] build_report.py is a root file outside the pipeline-cli tree (is not declared); not baselined
      move it into a folder the shape lists (scripts/ for a tool, docs/ for a document, config/ for a sample); ... See project-scaffolding docs/repo-standards/repo-layout.md#root-files
```

### Folder types

Each shape maps folders to a type (the common set: `docs/` documents, `scripts/` and `tests/` code and shell, `src/` code, `config/` config, `tests/fixtures/` and `tests/e2e/fixtures/` anything), and each type to its extensions; the table is in [repo-layout.md](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/repo-standards/repo-layout.md#folder-types). The longest typed folder holding a file sets its type. A file whose lowercased extension the type does not take is counted per parent folder (`shape_contract.folder_types`) and ratcheted like placement: a new folder, or a higher count, fails, naming the extensions found. A `README.md`, and any path with a hidden segment, is never typed. Folder types read the same scope as the size checks: `exclude` globs and vendored dests are skipped, so a vendored component's files are its publisher's call. The publisher skips them too: every `src` in the repo's own `[components]` catalog (the scaffold's) is left out of folder types and placement, because a component lives at its adopters' path, where that tree holds the copy. A source inside a `_vendored/` channel folder skips the whole channel, so the channel's readme and gallery beside the components are skipped with them.

### Redundant exceptions

An `extra_roots` entry the preset already lists, or an `extra_root_files` entry the common set or the shape already allows, is redundant: the exception says nothing. Each is recorded in `shape_contract.redundant` (`webapp/` for a folder, the name for a file) and fails when new; the fix is to delete it from `.fleet.toml`. Promoting a folder or file into a preset therefore makes the entry redundant in every repo that declared it, and the promotion's rollout deletes those entries in the same change.

### Second-level placement

A shape may declare `homes` (path patterns: `dir/` is the folder and everything below it, and a segment may be a glob, so `skills/*/` is every subfolder of `skills/`; `dir/*.py` is a file directly in `dir`). A file under one of the roots the homes name that matches no home is misplaced. The ratchet counts misplaced files per folder (`place:<folder>`) and fails on a new folder or a higher count, naming the homes. A shape may also name `surface_parents`: a folder directly under one (`webapp-tray`: `app/webapp/<package>/`) that tracks its own `server.py` is a home too, with everything below it, so a second, separately bound HTTP surface needs no deviation. A sibling folder without `server.py` stays misplaced. `webapp-tray`, `streamlit`, `skills-governance` and `service` declare homes, derived from where their adopters agree; `pipeline-cli`, `node`, `static-site`, `agent-workspace` and `desktop-tray` declare none, and each one's contract table in [repo-layout.md](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/repo-standards/repo-layout.md) says why.

```
structure ratchet: 1 finding(s) above the baseline:
  [placement] app/webapp/templates/ holds 2 file(s) outside the homes of the webapp-tray tree; baseline 1
      move it into one of this shape's homes (app/<module>.py, app/cli/, app/tray/, ...), or into a domain subpackage of src/. See project-scaffolding docs/repo-standards/repo-layout.md#second-level-placement
```

**A baseline written before these checks existed** has no `root_extras`, or no `shape_contract`. It loads unchanged: each missing field takes today's findings of its kinds as the record, the check prints that they are not recorded yet, and no adopter fails on the day it re-vendors. A missing `shape_contract` also takes today's placement count for a folder the baseline does not hold yet, since four shapes gained homes with it; a folder already recorded keeps its count and still may not grow. The next `--update-baseline` (no `--allow-additions` needed) records today's state, and from then on it may only shrink.

### Limits

- **JS only, among the script languages.** TypeScript files are measured for size but not for function length; type annotations would mislead the brace matcher. Inline `<script>` blocks in HTML are not measured.
- **An arrow function with an expression body** (`items.map(x => x.id)`) is not a function to the scanner: it has no braces. It counts inside its enclosing function.
- **A statement call followed by a block on the next line** (`run(x)` then `{`) reads as a method. Real code almost never has it.
- **An anonymous function's key depends on its place in the ranking.** Two long anonymous callbacks in one function swap names when one outgrows the other. Both are still held.
- **Renaming or moving a file** reads as a new offender under the new key, resolved with the explicit `--allow-additions`.

## Near-limit band

A file at 990 lines blocks the next change just as a file at 1,001 does, so a split that stops just under a limit has only moved the problem. The band is every file and function at or above `near_limit_ratio` of its limit and not over it: with the defaults, files of 900–1,000 lines and functions of 90–100 lines. What is over a limit is not in the band; it already has its own entry.

- **Counted per repo, shrink-only.** The baseline records two counts: files and functions in the band. A change that brings a new member into the band fails unless another of its kind leaves it in the same change. A file that grows, or a split that lands a half inside the band, fails the same way.
- **Existing members are never failed retroactively.** `--init` records today's band, and so does the first `--update-baseline` after a re-vendor (see below).
- **The split target is 75% of the limit**: about 750-line files and 75-line functions, so the result starts well clear of the band instead of being born in it. The failure lists every member of the band, the split target, and the `docs/repo-standards/repo-layout.md` section for the limit:

  ```
  structure ratchet: 1 finding(s) above the baseline:
    [near-limit file] 4 file(s) at 900-1,000 lines, the near-limit band (90% of the limit); baseline 3
        - app/webapp/views.py: 958 lines
        - ...
        split it to about 750 lines, moving code into a new module beside it named for what it does, so it lands clear of the band. See project-scaffolding docs/repo-standards/repo-layout.md#file-size
  ```

- **One leaving the band** passes with the below-the-baseline hint; `--update-baseline` lowers the count. Raising it takes `--allow-additions`, like any entry.
- **`near_limit_ratio`** (default `0.9`, a number strictly between 0 and 1) sets where the band starts for files and functions; the band's top is always the limit itself. The lowest member is the limit times the ratio, rounded up.

### Warning band

Every check (the gate's mode, not `--init` or `--update-baseline`) prints the band's members before its verdict, so code approaching a limit shows up long before it blocks a change. The listing is informational: it never changes the exit code, which the two counts above decide.

- **What it lists:** files at 900–1,000 lines and functions at 90–100 lines (with the defaults; `near_limit_ratio` sets both, and the lowest member is the limit times the ratio, rounded up).
- **One line each**, under a summary line. An empty band still prints the summary line with zero counts, so a clear band is never confused with one that was not computed:

  ```
  structure ratchet: warning band (90% of a limit; reported, never failed): 1 file(s), 1 function(s)
    [warning] app/webapp/views.py: 958 lines
    [warning] src/usage_log.py: usage_router() is 99 lines
  structure ratchet: PASS (...)
  ```

- **Unknown, never clear:** a file with a JS function whose end the scanner cannot find has an unknown function band. The summary says `function band UNKNOWN in N file(s)` and the file is listed as `[unknown]`. When the tree cannot be measured at all (exit 3), the band is unknown too, and the NOT CONFIRMED message says so.

The band's definition and the warning lines live in the sibling `scripts/structure_band.py`, loaded by path like `structure_layout.py`; a missing sibling is exit 3, never a skip.

**A baseline that does not record the band** has no `band` object. It loads unchanged: each count takes today's value, the check prints that the band is not recorded yet, and no adopter fails on the day it updates. The next `--update-baseline` (no `--allow-additions` needed) records today's counts, and from then on they may only shrink. Until then the band holds nothing, so run it in the change that updates the ratchet.

## Scope

Files come from `git ls-files --cached --others --exclude-standard`, spawned with `GIT_OPTIONAL_LOCKS=0`, so a new untracked file is measured before it is added and an ignored one is not. Always excluded: `node_modules`, `.venv`, `venv`, files whose first five lines contain `DO NOT EDIT` or `@generated` (case-sensitive), `exclude` globs, and every `dest` in the adopter's own `[vendored]` table. Excluded files count toward no check except the loose files and folder entries, which count what a person sees ([Folder rules](#folder-rules)). Tracked files deleted from the working tree are not measured.

## Exit codes

| Exit | Meaning | Gate |
|---|---|---|
| `0` | Pass (nothing new and nothing above its baseline), or the stage is **not enabled** | continues |
| `1` | A new offender, a baselined one that grew, a near-limit band count that rose, or the baseline file is missing | fails |
| `2` | Bad `[structure_ratchet]` table, unreadable baseline, bad arguments | fails |
| `3` | **NOT CONFIRMED**: `git` unusable, a file that cannot be read, a Python file that does not parse, or a `shape` that is not in the table above. The message names the file or the value | fails |

Exit 3 is its own state and never folded into a pass: a file that cannot be measured might hold any finding.

## The baseline file

Committed, sorted JSON, one entry per line, with no line numbers:

```json
{
  "version": 1,
  "band": {"files": 6, "functions": 31},
  "root_extras": ["spike"],
  "shape_contract": {
    "root_files": ["build_report.py"],
    "redundant": ["webapp/"],
    "folder_types": {
      "docs": 1
    }
  },
  "entries": [
    {"key": "entries:tests", "entries": 52},
    {"key": "fn:app/webapp/static/composer.js:mountComposer", "lines": 500},
    {"key": "place:app/webapp/templates", "files": 2},
    {"key": "size:tests/e2e/test_components.py", "lines": 1496}
  ]
}
```

Each entry records the count at the last baseline write; `root_extras` and `shape_contract` hold the layout records the same way. A check fails when the count rises above it; a count that falls passes with a hint, and the next `--update-baseline` lowers the entry, or drops it once the offender is back under the limit. Raising the limits in the table drops the entries under the new limit the same way. The `band` object holds the two near-limit counts and follows the same rules; a baseline without it is never an error. A `max_dir_modules` setting, a `dir:` entry and a `dirs` band count belong to a rule that no longer exists: they are ignored, and the next `--update-baseline` drops the recorded ones.

## Modes

```
.venv/Scripts/python.exe scripts/structure_ratchet.py                   # check (what the gate runs)
.venv/Scripts/python.exe scripts/structure_ratchet.py --init            # first baseline; refuses to overwrite
.venv/Scripts/python.exe scripts/structure_ratchet.py --update-baseline  # lower or drop entries; exit 1 + write nothing if anything rose
.venv/Scripts/python.exe scripts/structure_ratchet.py --update-baseline --allow-additions # the explicit flag that raises or adds entries
```

The fix for a failure is to put the code where the layout says. `--allow-additions` exists for the reviewed exception, and shows in the baseline diff.

## Adopting it (opt-in per repo)

Re-vendoring the script never breaks a repo that has not opted in: an absent `[structure_ratchet]` table, or `enabled = false`, prints `structure ratchet: not enabled` and exits 0 (declared, not inferred).

1. Vendor `scripts/structure_ratchet.py` and its siblings `scripts/structure_layout.py`, `scripts/structure_band.py` and `scripts/structure_folders.py` byte-for-byte (`python scripts/tools/adopt_ratchets.py <repo> --ratchets structure` from a scaffold checkout copies and declares them, see [adopting-ratchets.md](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/ratchets/general/adopting-ratchets.md); inside the fleet, the pinned [package](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/ratchets/general/ratchets-package.md) holds them all) and declare them in the repo's `[vendored]` table. It is stdlib-only and needs Python 3.11+ (`tomllib`).
2. Add to the repo's own `.fleet.toml`:

   ```toml
   [structure_ratchet]
   enabled            = true
   baseline           = ".ratchets/structure.json"   # default
   max_file_lines     = 1000                                 # default
   max_function_lines = 100                                  # default
   near_limit_ratio   = 0.9                                  # default; the near-limit band starts here
   layers             = [["src", "app"]]                     # default; [] turns the check off
   exclude            = ["tests/fixtures/**"]                # globs; default none
   asset_folders      = ["docs/screenshots"]                 # exempt from the folder rules; default none
   switch_on          = ["loose", "entries"]                 # folder rules that fail instead of warn; default none
   ```

   and, at the top level of the same file, the layout keys (leave `shape` out to skip the layout checks until the repo is ready):

   ```toml
   shape            = "streamlit"                                # one id from the table above
   extra_roots      = ["custom_components"]                      # root folders the shape does not list; default none
   extra_root_files = ["manage.py"]                              # root files the shape does not list; default none
   ```

3. Run `python scripts/structure_ratchet.py --init` and commit the baseline. Review it: the first baseline records every existing offender. **Adoption never requires the split first.** Then declare `shape` and run the check once: a root folder it lists as drift is either moved or declared in `extra_roots`, and `--update-baseline` records the root files, folder types and placement it finds.
4. Add a gate stage that runs `python scripts/structure_ratchet.py` and fails on any non-zero exit. The scaffold's `scripts/verify-before-ship.ps1` places it after the docs ratchet and before `mypy`. **Do not path-route it**: a folder count needs the whole tree.
5. Only if the repo uses this scaffold's diff-proportionate e2e routing ([e2e-routing.md](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/testing/e2e-routing.md)), add a `tier = "none"` rule for the baseline file to `.fleet.toml` `[e2e]` and a matching assertion in `tests/unit/gate/test_classify_e2e.py`.

The script spawns `git` with `CREATE_NO_WINDOW`, derived locally (it is vendor-verbatim, so it cannot import `src/no_window.py`). For the same reason it repeats the config, glob and `git ls-files` helpers of the other vendored ratchets instead of importing them; the scaffold's static-ratchet baseline carries those duplicate pairs because it owns the sources.

## Cost

One pass reads every in-scope file once and parses each Python file once; the AST walk visits statements only, and imports are read only under a layer's lower root. Measured: about half a second on this scaffold, and about 1.6 s on a throwaway clone of the largest fleet repo (836 tracked files), whose first baseline is 27 files and 70 functions with no layer import. No file in two of the largest fleet repos came out unmeasured.

## Tests

`tests/unit/ratchets/code/test_structure_ratchet.py`: Python and JS spans on fixture strings (nesting, methods, arrows, a closure of several hundred lines, braces inside strings, templates, comments and regexes, an unterminated function), the layer match and what it must not match, and the full ratchet matrix per check on throwaway git repos (a new offender fails, a baselined one passes at its size, growth fails, a shrink lowers the entry, `--update-baseline` never adds, `--allow-additions` adds), the failure message per rule, scope and vendored exclusion, and every exit code. A missing prerequisite is a hard failure, never `pytest.skip`. Root-layout tests cover each shape's required set, an undeclared root, a declared extra root, no `shape` and an unknown `shape`. The self-adoption tests pin the gate order, the catalog entry, the anchors and limits in `docs/repo-standards/repo-layout.md`, and that the presets in the script match the table above.

`tests/unit/ratchets/code/test_structure_ratchet_contract.py`: the repo-shape contract. On path lists: the common and per-shape root files and globs, the redundant entries, the longest-folder type with readmes, hidden paths, untyped folders and case, and the homes of every shape that has them. On throwaway git repos: each new check fails when new and names its anchor, `--update-baseline` never adds and `--allow-additions` does, a baseline without `shape_contract` passes, records and then ratchets (a recorded placement count still may not grow meanwhile), a vendored file is never typed, and malformed config or records are exit 2. Against the docs: every shape's contract table in `docs/repo-standards/repo-layout.md`, the common sets and the type table match the script.

`tests/unit/ratchets/code/test_structure_ratchet_band.py`: the near-limit band on throwaway git repos: the ratio's default, range and rounding; a new file or function in the band fails with its split target; a split that lands just under the limit fails; one leaving lets `--update-baseline` lower the count; one entering while another leaves passes; `--allow-additions` raises it; a baseline without the band passes, then is recorded and ratcheted; a malformed `band` is a baseline error; the scaffold records its own band. `tests/unit/ratchets/code/test_structure_band.py`: the warning band lists files and functions in the band without changing the exit code on a pass or a failure, prints a clear band with zero counts, and reports an unmeasured function's band as unknown.

`tests/unit/ratchets/code/test_structure_folders.py`: the folder rules. On path lists: each limit and one past it, marker and entry files, vendored files, asset and hidden folders, the name match and what counts as code in an `__init__.py`. On throwaway git repos: the rules warn and pass, then are switched on, absorbed and ratcheted; and a repo still configured for the retired module limit passes.
