# Comment ratchet

`scripts/comment_ratchet.py` is a baseline-and-ratchet stage for the pre-ship gate. It counts `#NNN` issue references inside product-code **comments**, per file, compares them with a committed baseline, and **fails when a file's count rises**. Two more rules are opt-in per adopter: `#NNN` references inside Python **docstrings**, and a short curated list of **history phrases** in comments and docstrings. Existing history comments never block work; they cannot grow either.

The convention it enforces (a comment states why the code is the way it is now; how it got there lives in the issue, the PR and `git log`) is owned by the fleet-wide global instructions. This page does not restate the rule text; it documents the mechanism. It reuses the shape of the [static-analysis ratchet](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/ratchets/code/static-ratchet.md): an opt-in `.fleet.toml` table, a committed baseline, the same flags, and exit 3 for "not confirmed".

## What is counted

Only comment text, extracted by a real scanner for each language. A regex over raw source lines would count strings and URLs.

| Files | Comments | Not counted |
|---|---|---|
| `.py` | stdlib `tokenize`, `COMMENT` tokens | string, f-string and docstring content |
| `.js` `.mjs` `.cjs` | `//` and `/* */` | single/double-quoted strings, template literals (including inside `${}`), regex literals |
| `.css` | `/* */` | strings, unquoted `url(...)` |
| `.ps1` `.psm1` | `#` line comments (at a token start), `<# #>` blocks, including inside `$( )` | single- and double-quoted strings, here-strings, a mid-word `#` (a variable name followed straight away by `#` and digits) |
| `.yml` `.yaml`, and `.yml.template`/`.yaml.template` (a copy-to-adapt GitHub Actions source) | `#` line comments starting the line or following whitespace, per the YAML grammar | single- and double-quoted scalars (a quote opens one only where a value can start, so an apostrophe inside a plain scalar such as `the customer's store` is ordinary text); a block scalar (`\|`/`>`, e.g. a `run:` step) is scanned like any other text, so an embedded shell comment still counts |

A **reference** is `#` plus one to five digits, not preceded by `&` or `#`, ending on a word boundary. A reference to another repo's issue (`repo#<number>`, `owner/repo#<number>`) counts too (the same smell). `https://...` URLs inside a comment are blanked first, so an anchor never counts. Several references on one line count separately. Counting is per **reference**, not per comment line, and per **file**: a new reference in one file cannot hide behind a removal in another.

HTML (`<script>`, `<!-- -->`) is not scanned. A docstring is a string token, so the comment rule above never sees it; the two opt-in rules below do.

## The two opt-in rules

Both default to off, so re-vendoring changes nothing for an adopter that has not asked. Each is counted under its own baseline key, so a removal under one rule never pays for an addition under another: the comment rule keeps the bare path (existing baselines stay valid), the docstring rule uses `<path>::docstring`, the phrase rule `<path>::history`. Enabling a rule on an existing baseline reads as a rise until its current debt is recorded once with `--update-baseline --allow-additions`.

| Key | Counts | Files |
|---|---|---|
| `docstrings = true` | `#NNN` references (the same shape as above, including a single digit and `repo#NNN`) in module, class, function and async-function docstrings, found with `ast` | `.py` only |
| `history_phrases = true` | the phrases and patterns below, case-insensitive, in comments of every scanned language and in Python docstrings | every scanned language |

The phrase list is `HISTORY_PHRASES` in the script: `used to be`, `formerly`, `extracted verbatim`, `pure code move`, `previously recorded`, `had drifted`, each matched on whole words. It is short on purpose. A sweep of every adopter's comments and docstrings found these read as history in practice, while broader candidates (`used to`, `no longer`, `previously`, `the old`, `originally`) mostly matched legitimate present-tense text, so they are not in the list. A phrase matches across a line break inside a docstring (the whitespace is joined), but not across two `#` comment lines, because each is its own comment. Phrases inside string literals that are not docstrings never count.

Some narration needs a number or a symbol, so the same rule also runs `HISTORY_PATTERNS`, a short list of regexes:

| Pattern | Catches |
|---|---|
| `epic §` | a pointer into a planning epic (`see epic §4.2`) |
| `step-N decision` | `the step-6 decision`, with or without the hyphen |
| decided in step or phase N | `decided`, `chosen`, `picked`, `agreed` or `settled`, then `in`, `at` or `by`, then `step N` or `phase N` |
| `each used to` | `each used to carry its own copy` |
| a dated decision | `decision`, `decided`, `chose`, `chosen`, `agreed` or `settled` within 40 characters of an ISO date on the same line, in either order |

Every pattern was swept over all adopters' comments and docstrings, and each hit was real history. The broad shapes that repository-local guards rely on were swept too and left out: a bare `step N` is mostly procedure (`Step 1: fetch…`), `phase N` mostly domain vocabulary, a bare `§N` mostly a spec section, a private decision id (`D1`) mostly a product name, and a bare ISO date mostly a CLI example or a data fact.

### Per-repository patterns

A shape that is history in one repository and noise in the rest of the fleet goes in that repository's own list:

```toml
[comment_ratchet]
enabled                = true
history_phrases        = true
extra_history_patterns = ['\bstep \d+\b', '\bD\d+\b']
```

Each entry is a Python regex, compiled case-insensitively when the config loads. Its hits count under the same `<path>::history` key as the shared rule, and a hit that overlaps a shared one (the same words matched twice) counts once. The list is valid only with `history_phrases = true`; without it the table is a configuration error (exit 2), and so is an entry that is not a non-empty string or that matches empty text. **An entry that does not compile is NOT CONFIRMED (exit 3)**: the history count cannot be established, so the stage neither passes nor runs without it. Use TOML literal strings (single quotes) so a backslash reaches the regex unchanged.

A Python file the parser rejects is NOT CONFIRMED (exit 3) under either rule, the same as an unscannable file under the comment rule. A `SyntaxWarning` from an adopter's own source (an invalid escape, say) is silenced; it is not this stage's to report.

### Known false positive and blind spot

- **Digit-only hex colour in a CSS comment.** A grey written as `#` plus three digits inside a comment counts as a reference, because it has the same shape as an issue reference. A colour with a letter (`#21262d`, `#fff`) never matches, and the same value in a declaration (outside a comment) is not counted. Write the token name in the comment instead. A test pins this.
- **A JS regex literal directly after `)`** (`if (x) /re/.test(y)`) is read as a division, because the scanner decides regex-versus-divide from the previous token. It cannot hide a comment; the realistic failure (a quote inside the regex opening a string that never closes) is exit 3, not a wrong count. A test pins both.

## Scope

Files come from `git ls-files --cached --others --exclude-standard`, spawned with `GIT_OPTIONAL_LOCKS=0`: tracked files and new untracked ones, so a file is measured before it is added; ignored, generated and environment folders never appear. Product code only. Always excluded: `tests/`, `test_*.py`, `*_test.py`, `conftest.py`, `*.test.js`, `*.min.*`, `node_modules`, `.venv`, `venv`, `__pycache__`, and any file whose first five lines contain `DO NOT EDIT` or `@generated` (case-sensitive: the header of a vendor-verbatim file says "Do NOT edit this file per-app", which is prose, not a generated marker).

**Vendored components are excluded automatically in an adopter**: the script reads every `dest` in the repo's own `.fleet.toml` `[vendored]` table (a file or a folder), so the exclusion is never hand-maintained. The scaffold has no `[vendored]` table and owns its components, so they are in scope here.

## Exit codes

| Exit | Meaning | Gate |
|---|---|---|
| `0` | Pass (no file above its baseline), or the stage is **not enabled** | continues |
| `1` | A file's count rose, a new file carries references, or the baseline file is missing | fails |
| `2` | Bad `[comment_ratchet]` table, unreadable baseline, bad arguments | fails |
| `3` | **NOT CONFIRMED**: `git` unusable, a file could not be scanned (unterminated string, comment, template or here-string; a Python file `tokenize` rejects; bytes that are not UTF-8), or an `extra_history_patterns` entry is not a valid regex. The message names the file or the entry. | fails |

Exit 3 is its own state and never folded into a pass or a clean tree. An unscannable file is never skipped. A file whose count fell, or that disappeared, passes and prints `N file(s) are below the baseline -- run --update-baseline`.

## The baseline file

Committed, sorted JSON, one entry per line, keyed by repo-relative path, with no line numbers so edits elsewhere in a file never churn it:

```json
{
  "version": 1,
  "entries": [
    {"key": "app/webapp/static/app.js", "count": 12},
    {"key": "src/config.py", "count": 2}
  ]
}
```

A file not in the baseline may not appear with a count above 0. The cost: moving or renaming a file that carries references reads as a new file, resolved with the explicit `--allow-additions` (visible in review).

## Modes

```
.venv/Scripts/python.exe scripts/comment_ratchet.py                 # check (what the gate runs)
.venv/Scripts/python.exe scripts/comment_ratchet.py --init          # first baseline; refuses to overwrite
.venv/Scripts/python.exe scripts/comment_ratchet.py --update-baseline  # lower or drop entries; exit 1 + write nothing if any count rose
.venv/Scripts/python.exe scripts/comment_ratchet.py --update-baseline --allow-additions  # the explicit flag that raises or adds entries
```

A failing check names each file with its count and baseline, and lists every reference in it with its line. The fix is to reword the comment (state the why in words); raising the baseline needs `--allow-additions` and shows in review as changed lines in the baseline file.

## Adopting it (opt-in per repo)

Re-vendoring the script never breaks a repo that has not opted in: an absent `[comment_ratchet]` table, or `enabled = false`, prints `comment ratchet: not enabled` and exits 0 (declared, not inferred).

1. Vendor `scripts/comment_ratchet.py` byte-for-byte (`python scripts/tools/adopt_ratchets.py <repo> --ratchets comment` from a scaffold checkout copies and declares them, see [adopting-ratchets.md](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/ratchets/general/adopting-ratchets.md); inside the fleet, `/propagate-vendored comment_ratchet`; manifest key `comment_ratchet`), and declare it in the repo's `[vendored]` table. It is stdlib-only and needs Python 3.11+ (`tomllib`).
2. Add to the repo's own `.fleet.toml`:

   ```toml
   [comment_ratchet]
   enabled  = true
   baseline = ".ratchets/comment.json"   # default
   include  = ["app/", "src/"]                    # path prefixes; default: the whole tree
   exclude  = ["**/generated/**"]                 # globs, added to the built-in set
   docstrings      = true                         # optional: `#NNN` inside Python docstrings
   history_phrases = true                         # optional: curated history phrases and patterns
   extra_history_patterns = ['\bstep \d+\b']      # optional, needs history_phrases: this repo's own regexes
   ```

   `exclude` globs are anchored at the repo root; `**/` means "any depth".
3. Run `python scripts/comment_ratchet.py --init` and commit the baseline. Review it: the first baseline records all existing debt.
4. Add a gate stage that runs `python scripts/comment_ratchet.py` and fails on any non-zero exit. The scaffold's `scripts/verify-before-ship.ps1` places it after the static ratchet and before `mypy`. **Do not path-route it**: a count needs the whole tree.
5. Only if the repo uses this scaffold's diff-proportionate e2e routing ([e2e-routing.md](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/testing/e2e-routing.md)), add a `tier = "none"` rule for the baseline file to `.fleet.toml` `[e2e]` (the file at the repo root otherwise fails safe to the full browser suite) and a matching assertion in `tests/unit/gate/test_classify_e2e.py`.

The script spawns `git` with `CREATE_NO_WINDOW`, derived locally (it is vendor-verbatim, so it cannot import `src/no_window.py`).

The vendored ratchets share config-loading and glob helpers, because each vendored file must be self-contained. `static_ratchet.py` leaves every `[vendored]` destination out of its duplicate check, so an adopter has nothing to baseline for them. The scaffold has no `[vendored]` table, and its `.ratchets/static.json` still carries those pairs because it owns the sources.

## Cost

A read-only dry run over a ~280-file Python/JS/CSS/PowerShell adopter (24 vendored destinations excluded) scanned every file without a "not confirmed" and took about **0.5 s**, so there is nothing to tune. It counted roughly 2,400 references (about 660 in Python, 1,330 in JS, 350 in CSS, 40 in PowerShell), which is what that adopter's first `--init` will record. This scaffold's own baseline holds one entry, vendored components included: a dated decision in the `row-menu` component's stylesheet, under the history rule.

## Tests

`tests/unit/ratchets/code/test_comment_ratchet.py`: counting per language on fixture strings (including the strings, templates, regex literals, URLs and entities that must not count, and the two pinned limitations above), the docstring and phrase rules (each phrase and pattern, the broad shapes that must not count, per-repository patterns and their config errors, wrapping, separate baseline keys, off by default), scope and exclusions, and every mode and exit code on throwaway git repos. A missing prerequisite is a hard failure there, never `pytest.skip`. The scaffold's own gate stage doubles as the guard that its committed baseline is current.
