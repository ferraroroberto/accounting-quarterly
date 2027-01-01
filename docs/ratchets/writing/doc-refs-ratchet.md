# Doc references ratchet

`scripts/doc_refs_ratchet.py` is a baseline-and-ratchet stage for the pre-ship gate. It reads `README.md`, `CLAUDE.md` and `docs/**/*.md`, picks out every reference to a repo path, a `python -m` module or a loopback port, and resolves each one against the tracked tree and `.fleet.toml`. It also flags every use of a **retired name** the repo declares. It fails on a **dangling** reference or a retired name that the committed baseline does not already record. Existing debt never blocks work; it cannot grow either.

A doc that names a script that moved or a port the app no longer binds sends the next reader, agent or human, down a dead end, and nothing else fails when the code moves. This is the mechanical share of the stale-documentation findings `/codebase-audit` files.

It reuses the shape of the [docs ratchet](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/ratchets/writing/docs-ratchet.md) and the [instruction ratchet](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/ratchets/writing/instruction-ratchet.md): an opt-in `.fleet.toml` table, a committed baseline, the same flags, and exit 3 for "not confirmed". It is stdlib-only.

## What is a reference

Read outside fenced code blocks and HTML comments, line by line:

| Kind | Read from | Example |
|---|---|---|
| `path` | Any whitespace token of an inline code span whose first segment is a **tracked top-level folder** | `` `scripts/classify_e2e.py` ``, `` `docs/` ``, `` `.\scripts\verify-before-ship.ps1 -Verbose` `` |
| `module` | The token after `-m` in an inline code span, when its first segment is a tracked top-level folder or a root `.py` file | `` `python -m scripts.classify_e2e` `` |
| `link` | A relative Markdown link or image target, a reference definition, an `href` or `src` attribute, resolved from the doc's own folder | `[guide](https://github.com/ferraroroberto/project-scaffolding/blob/main/README.md)` |
| `port` | `localhost:N`, `127.0.0.1:N`, `0.0.0.0:N` or `[::1]:N` anywhere on the line, or an inline code span that is only `:N` | `` `127.0.0.1:8447` ``, `` `:8447` `` |
| `tree` | An entry of a fenced layout tree, with `trees = true` only. Resolved under the tree's root and reported by its repo-relative path, exactly as an inline mention of it would be (see [Layout trees](#layout-trees)) | `├── scripts/` then `│   └── old.py` |
| `tree-missing` | With `trees_missing = true` only: a tracked file or folder that a tree marked as a complete listing does not name (see [Complete listings](#complete-listings)) | a `tree complete` fence |
| `retired` | A term the repo lists in `retired`, anywhere in the text: prose, inline code and fenced blocks alike. It is never resolved; every occurrence is a hit | `--old-flag`, `/old-skill`, `OLD_ENV_VAR` |

Before resolving, a path drops its `./` prefix and any line, symbol or test-id suffix (`:12`, `:12-30`, `#L12`, `:func`, `::test_x[param]`); backslashes become slashes. A link drops its `#fragment` and `?query` and is URL-decoded.

## What resolves

- **A path or link** resolves when it is a tracked file, a folder holding a tracked file, or something git ignores. A path also resolves as shorthand for the `.py` file of the same name, and as `<module>.<symbol>` when the module is a tracked `.py` file or package (`src/runtime_data.runtime_db_path`).
- **A module** resolves when `<a>/<b>.py`, `<a>/<b>/__init__.py` or `<a>/<b>/__main__.py` is tracked.
- **A shared helper** (`src/build_info.py`, `-m src.password`) also resolves when the repo pins `fleet-helpers` and the installed package holds it. A link or a layout-tree entry does not: the file is not in the repo.
- **A port** resolves when it is the app's own `port` in `.fleet.toml` (`8447` or `":8447"`). With no `port` declared, ports are not checked, and the pass line says so.

The tree of record is `git ls-files --cached --others --exclude-standard` (spawned with `GIT_OPTIONAL_LOCKS=0`), never a directory walk, so a local checkout and CI agree on tracked files and a new untracked file already resolves a reference to it. An ignored path is machine-local by design (`.env`, a build output, a certificate folder), so one batched `git check-ignore --no-index` call asks about every candidate, and about a probe child under it, which catches a folder whose contents are ignored but not the folder itself.

## What is not checked, and why

| Not checked | Why |
|---|---|
| A path whose first segment is not a tracked top-level folder | Another repo's tree reads exactly like a typo. Bare file names (`tray.bat`, `design.md`) are skipped for the same reason: in a fleet dry run they were about 2,000 of 2,500 hits, and a reviewed sample was dotted identifiers (`browser.close`, `st.error`), bare extensions (`.py`) and files that live in another repo |
| A span right after a possessive, a pronoun or a repo slug | `` `fleet-config`'s `docs/repo-standards/repo-layout.md` ``, "its", "their", `repo-a` `docs/repo-standards/repo-layout.md`, a table row whose previous cell is a repo slug. The previous line's end counts when the span opens its line, so a wrapped possessive still qualifies |
| Placeholders, globs and variables | `<`, `>`, `*`, `?`, `{}`, `[]`, `$`, `%`, `\|`, `=`, `…` or `...` in the token |
| Absolute, home and drive paths, URLs, `..` segments in a span | Machine-local, or not a claim about this tree |
| A link that leaves the repo | `../../other-repo/x.md` points at a sibling checkout this stage cannot see |
| Fenced code blocks (for paths, modules, links and ports) | Sample config and command transcripts are full of paths the reader creates; the cost is that a stale command inside a fence is not caught. A fenced layout tree is the one exception, and only when `trees = true` ([Layout trees](#layout-trees)) |
| What an unmarked tree omits | Trees are routinely partial on purpose (an excerpt, a "key folders" view); only a tree marked complete is read for omissions ([Complete listings](#complete-listings)) |
| Skills, slash commands, environment variables | Their source of truth is outside the repo (user-scope skill folders, the shell) |
| `stdlib` and installed modules | `python -m pytest` names someone else's module |

### Limits

- **A qualifier is a heuristic.** A kebab-case word right before a span reads as a repo slug, so `the e2e-suite` `` `tests/x.py` `` is skipped too. Write the path where it reads as yours.
- **A port is ambiguous.** The doc of a web app names the ports of the services it talks to, so every other port must be listed once in `allow_refs` (`":8000"`). That list is the adoption cost, and it is what makes a stale own port fail: when the app moves, its old number is neither its port nor allowed.
- **An intentional pointer cannot be told from a stale one.** A doc that tells the reader to create a file (`docs/layout.md` in an adopter, a workflow copied from a template) names a path that does not exist on purpose. Put it in `allow_refs`.
- **Code spans do not continue across lines.** A backtick run with no partner on its own line is literal text.
- **Indented code blocks are read as prose.** They cannot be told from list continuation.

## Layout trees

A README's fenced `├──` / `└──` diagram is a claim about the tree on disk, and it goes stale when a folder is renamed. With `trees = true` the stage reads those diagrams too:

```text
acme/
├── api/
│   ├── routes.py            # comments and descriptions after the name are ignored
│   └── legacy/
└── web/
    └── static/
```

- **Which blocks.** A fence whose info string is empty or `text`, `txt`, `tree`, `plain` or `plaintext`; a `python`, `json` or `mermaid` fence is never a tree. Lines are read when they carry the two-dash connector (`├──` or `└──`), so a one-dash `└─` DOM or flow diagram is not a tree. A block needs at least two entries. The fence may sit inside a list item or a blockquote.
- **Nesting** comes from the column of the connector, so 2-, 3- and 4-wide indents, `│` guide lines and `│   # comment` continuation lines all read the same.
- **Entry names.** Only the first token after the connector is read (`a.bat / b.bat` checks `a.bat`), and a trailing `/` is dropped. A token that is not a plain path (a placeholder, `…`, `...`, a glob, a `~`, absolute or `..` path, markdown) is skipped together with everything below it. Reading less than the line says is the safe side.
- **Root.** The first non-blank line before the first connector is the root label. A label that is a tracked folder (`tests/`) re-bases the tree there; anything else (`.`, `./`, the repo's name, no label) is the repo root.
- **Anchoring.** A tree whose top-level entries include none that exist is another repo's tree, an excerpt or a diagram. It is skipped, never passed silently: the pass line says `N layout tree(s) checked, M not anchored, skipped`. The example above is skipped for that reason.
- **Resolution.** An entry resolves when it is a tracked file or a folder holding one, by exact name (no `.py` shorthand: it would hide a stale folder name behind a same-named script), or when git ignores it. A missing entry is reported as `tree` under its repo-relative path and takes its subtree with it, so a renamed folder is one finding, not one per child. The path is the baseline key and the `allow_refs` match, so an existing `allow_refs = ["data"]` covers a `data/` entry exactly as it covers an inline mention.
- **Off by default.** `trees` defaults to `false`: re-vendoring the script changes nothing for an adopter until it sets `trees = true` and records its first baseline.

## Complete listings

The stale-entry check cannot see a module added after the tree was written. A tree that claims to list everything says so in its fence's info string, with the word `complete` after the language, and with `trees_missing = true` the stage reports what that tree leaves out:

````markdown
```tree complete
acme/
├── api/
│   ├── routes.py
│   └── models.py
└── web/                 # nothing listed inside: web/ is named, its contents are not asked for
```
````

- **The marker.** `complete` after one of the tree info strings (`tree complete`, `text complete`). The word is part of the fence, so it cannot drift away from its tree, and renderers do not show it. An unmarked tree is never read for omissions, whatever it leaves out.
- **What must be named.** Every tracked direct child, file or folder, of the tree's root and of each folder the tree names something inside. A folder with nothing listed under it is collapsed: it has to be named, its contents do not. Dotfiles and `__init__.py` count like any other file.
- **What names a child.** An entry's path (`api/routes.py` also names `api/`, and makes `api/` a folder whose other children must be named), and each further name of an `a.sh / b.sh` entry.
- **An entry that is not a plain path** (`…`, `*.py`, `<name>/`) means its folder is not fully spelled out, so that folder's omissions are not checked. This is never silent: the pass line says `N folder(s) with an unreadable entry, omissions not checked there`.
- **The tree of record** is the same file list as everywhere else, so a new file not yet staged is already an omission and an ignored one never is. A file deleted but not yet staged is not reported.
- **Anchoring** applies unchanged: a marked tree whose top level matches nothing on disk is skipped and counted. A marked tree is read even when it has a single entry. The pass line says `N complete listing(s) checked for omissions`, so a repo with no marked tree reads `0`.
- **The finding** is `tree-missing`, on the line that names the folder (the root label, or the fence when there is none): ``README.md:7: tree-missing `api/auth.py` is not listed in this complete tree``. The baseline records it as `tree-missing:<path>`, apart from a stale entry for the same path.
- **Intentional omissions** (a generated folder, a vendored copy) go in `allow_refs`, as the omitted path or as `tree-missing:<path>` to leave a stale mention of that path reported. `".*"` covers the root's dotfiles, `"**/.*"` every dotfile, `"**/__init__.py"` the package markers.
- **Two switches, both off by default.** `trees_missing` needs `trees = true`; on its own it exits 2. Re-vendoring changes nothing for an adopter that sets neither.

## Retired names

A removed flag, skill, environment variable or config key leaves prose behind that path resolution cannot see. The repo lists each one in `.fleet.toml`, with what to use instead:

```toml
[doc_refs_ratchet]
retired = [
  { term = "--old-flag", why = "flag removed; use --new-flag" },
  { term = "/old-skill", why = "skill removed; use /new-skill" },
]
```

- **Add the entry in the same PR that removes the thing.** The PR then fixes every current mention, and no later PR can bring the name back without the stage failing it. A name removed with no entry is invisible to this stage.
- **Whole names only.** A term matches when no letter, digit, underscore or hyphen touches either end, so `--old-flag` does not match `--old-flag-extra` or `--old-flags`, and `/old-skill` does not match inside a longer path such as `x/old-skill`. Matching is case-sensitive.
- **Everywhere in the text, fences included.** A stale flag in a command example misleads as much as one in a sentence. Only HTML comments are skipped.
- **Each hit prints its `why`**: `README.md:2: retired name `--old-flag`: flag removed; use --new-flag`. Every entry needs a non-empty `term` and `why`; an unknown key, an empty value or a repeated `term` exits 2.
- **Counts like any other hit.** The baseline records `retired:<term>` per file, so a second occurrence fails and `--update-baseline` only shrinks. A legitimate mention (a doc that must name the removed thing) goes in `allow_refs` as `retired:<term>`.
- **Scope widens to instruction files.** While `retired` is non-empty, every tracked `CLAUDE.md`, `AGENTS.md` and `SKILL.md`, and each Markdown file a `SKILL.md` links to, is read as well, wherever it sits and whether or not `include` covers it, because an agent obeys what those files still say. Outside `include` they are read for retired names only; their paths, links and ports are not checked. `exclude` and the vendored destinations still apply.
- **Retired rules, not just names.** When a fleet decision retires a rule, list the phrase that states it, so no instruction file keeps telling an agent to follow it: `{ term = "old size limit", why = "the limit is retired; use the folder rules" }`. Pick the wording of the rule itself, so that a record saying it was retired does not match.
- **Off when the list is empty**: no retired scan runs and no extra instruction file is read.

## Decision records

The [decision register](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/architecture-decisions.md) is held by its own test in `project-scaffolding`'s gate, not by this stage: a missing `Status` or `Decided` line, a one-way replacement, an entry over the word cap, and a snapshot that lacks an accepted `adr` issue all fail it. Only that repo holds a register; adopters get the retired-rule scan above.

## Allowed references

`allow_refs` is a list of globs, empty by default, matched against the reported reference: the repo-relative path, `-m <module>` or `:<port>` (an omission also matches by its bare path, see [Complete listings](#complete-listings)). `**/` is zero or more folders, `*` stays within one. Use it for intentional pointers: a file an adopter creates, another service's port, a path a template copies into place. A reference not worth a config entry costs one `--allow-additions`, visible in review.

## Scope

Files come from `git ls-files --cached --others --exclude-standard`: the root `README.md` and `CLAUDE.md` plus `docs/**/*.md` (the `include` default is `["README.md", "CLAUDE.md", "docs/"]`). Always excluded: `node_modules`, `.venv`, `venv`, files whose first five lines contain `DO NOT EDIT` or `@generated` (case-sensitive), `exclude` globs, and every `dest` in the adopter's own `[vendored]` table (a vendored doc's references belong to the repo it came from).

## Exit codes

| Exit | Meaning | Gate |
|---|---|---|
| `0` | Pass (no dangling reference beyond the baseline), or the stage is **not enabled** | continues |
| `1` | A dangling reference not in the baseline, or the baseline file is missing | fails |
| `2` | Bad `[doc_refs_ratchet]` table (including a malformed `retired` entry), a malformed `port`, unreadable baseline, bad arguments | fails |
| `3` | **NOT CONFIRMED**: `git` unusable (`ls-files` or `check-ignore`), a file that is not UTF-8, or a fenced block or HTML comment that never closes. The message names the file and the line the block opened on | fails |

Exit 3 is its own state and never folded into a pass. An unclosed fence is not skipped because CommonMark runs it to the end of the file, which would silently hide every reference below it.

## The baseline file

Committed, sorted JSON, one doc per line, keyed by repo-relative path. It records the dangling references themselves, not a count, so fixing one and adding another still fails:

```json
{
  "version": 1,
  "entries": [
    {"key": "README.md", "refs": ["scripts/old.py"]},
    {"key": "docs/setup.md", "refs": [":8501", "src/client.js", "src/client.js"]}
  ]
}
```

A reference that appears twice is recorded twice. There are no line numbers, so edits elsewhere in a file never churn it. Renaming a doc that carries debt reads as a new file, resolved with `--allow-additions`.

## Modes

```
.venv/Scripts/python.exe scripts/doc_refs_ratchet.py                 # check (what the gate runs)
.venv/Scripts/python.exe scripts/doc_refs_ratchet.py --init          # first baseline; refuses to overwrite
.venv/Scripts/python.exe scripts/doc_refs_ratchet.py --update-baseline  # drop what now resolves; exit 1 + write nothing if anything was added
.venv/Scripts/python.exe scripts/doc_refs_ratchet.py --update-baseline --allow-additions  # the explicit flag that adds entries
```

A failing check prints `<doc>:<line>: <kind> `<reference>` does not exist` with the line's text. The fix is to point the reference at what exists now, drop it, or (for an intentional pointer) add it to `allow_refs`.

## Adopting it (opt-in per repo)

Re-vendoring the script never breaks a repo that has not opted in: an absent `[doc_refs_ratchet]` table, or `enabled = false`, prints `doc refs ratchet: not enabled` and exits 0 (declared, not inferred).

1. Vendor `scripts/doc_refs_ratchet.py` and its sibling `scripts/doc_refs/doc_refs_trees.py` byte-for-byte (`python scripts/tools/adopt_ratchets.py <repo> --ratchets doc_refs` from a scaffold checkout copies and declares them, see [adopting-ratchets.md](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/ratchets/general/adopting-ratchets.md); inside the fleet, `/propagate-vendored doc_refs_ratchet`, which carries the sibling; manifest keys `doc_refs_ratchet` and `doc_refs_trees`) and declare both in the repo's `[vendored]` table. A missing sibling is exit 3, never a skip. It needs Python 3.11+ (`tomllib`) and `git`.
2. Add to the repo's own `.fleet.toml`:

   ```toml
   [doc_refs_ratchet]
   enabled    = true
   baseline   = ".ratchets/doc-refs.json"  # default
   include    = ["README.md", "CLAUDE.md", "docs/"] # path prefixes; the default
   exclude    = ["docs/reports/**"]                 # globs, e.g. generated per-run reports
   allow_refs = [":8000", ":8090"]                  # globs; another service's port, a file adopters create
   retired    = [{ term = "--old-flag", why = "flag removed; use --new-flag" }]  # optional; see Retired names
   trees      = true                                 # optional, default false; see Layout trees
   trees_missing = true                              # optional, default false; see Complete listings
   ```

3. If the repo serves an app, list the ports of the other services its docs name in `allow_refs` first: a fleet web app names one to seven of them, the hub repo eighteen. Then run `python scripts/doc_refs_ratchet.py --init`, review the baseline, and commit it. Each entry is either a real stale reference worth a follow-up fix or an intentional pointer worth an `allow_refs` line. **Adoption never requires the fixes first.**
4. Add a gate stage that runs `python scripts/doc_refs_ratchet.py` and fails on any non-zero exit. The scaffold's `scripts/verify-before-ship.ps1` places it after the instruction ratchet and before `mypy`. **Do not path-route it**: a code change can strand a doc reference without touching the doc.
5. Only if the repo uses this scaffold's diff-proportionate e2e routing ([e2e-routing.md](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/testing/e2e-routing.md)), add a `tier = "none"` rule for the baseline file to `.fleet.toml` `[e2e]` and a matching assertion in `tests/unit/gate/test_classify_e2e.py`.

The script spawns `git` with `CREATE_NO_WINDOW`, derived locally (it is vendor-verbatim, so it cannot import `src/no_window.py`). It shares its config, glob, Markdown-block and baseline helpers with the sibling ratchets by copy, because each vendored file must be self-contained.

## Cost and measured hit rate

A read-only dry run with the default configuration over every fleet checkout (42 repos, 2 to 70 Markdown files each) finished without a "not confirmed" in 0.06 to 0.8 s per repo; as a gate stage here it adds about 0.35 s, interpreter start included.

| Kind | Hits | Repos | Real stale references |
|---|---|---|---|
| `path` and `link` | 83 | 21 | 21, reviewed by hand: deleted icons, scripts, tests and skill helpers, a protocol tree that moved, a `LICENSE` link with no file. The rest are intentional pointers (40 of them in the scaffold and its two sibling configuration repos, which describe files adopters create or other repos own), runtime output folders, and cross-repo pointers the qualifier rule misses |
| `port` | 171 | 10 | None. Every hit was another service's port; the ten repos name 51 distinct ones, which is the one-time `allow_refs` list |
| `module` | 0 | 0 | None |

Of the 2,500 hits the first draft reported, about 2,000 came from bare file names, about 165 from test ids and symbol suffixes, and about 75 from cross-repo pointers, placeholders and ignored folders, which is why those classes are skipped. Precision on paths is therefore about one in four fleet-wide, and nearly one in two (19 of 41) outside the scaffold and its configuration siblings: the first `--init` absorbs the rest, and each new false positive costs one `allow_refs` line.

### Layout trees, measured

A read-only dry run with `trees = true` over every fleet checkout (43 repos) checked 28 layout trees, skipped 4 as not anchored (a flow diagram, a DOM nesting, a subtree excerpt) and reported 9 stale entries in 4 repos, after the ignore probe. Eight of the nine name runtime output folders a clean checkout never has (`data/`, `logs/`, `models/` and similar), which one `allow_refs` line each absorbs; one names a file that is not in the checkout. So the first `--init` per adopter is a small, reviewable baseline. Opting a repo in is its own step: set `trees = true`, run `--update-baseline --allow-additions`, review the diff.

## Tests

`tests/unit/ratchets/writing/test_doc_refs_trees.py` covers the layout trees: nesting at every indent width, root forms, placeholders and skipped subtrees, unanchored trees, which fences are read, list-item, blockquote and CRLF text, and the switch on throwaway git repos (default off, a stale entry fails, ignored and `allow_refs` entries, the baseline shrink, a non-bool `trees` exits 2). It also covers complete listings: marked and unmarked trees, both switches, collapsed and expanded folders, alternates, unreadable entries, `allow_refs`, and a file deleted but not staged.

`tests/unit/ratchets/writing/test_doc_refs_ratchet.py`: extraction on fixture strings (what counts as a path, module, link or port; the placeholders, qualifiers, URLs, fences and comments that do not), resolution (files, folders, `.py` shorthand, symbols in modules and packages, module forms, the declared port), scope, and every mode and exit code on throwaway git repos, including ignored paths and folders, `allow_refs` globs and the port check. A missing prerequisite is a hard failure there, never `pytest.skip`. The scaffold's own gate stage doubles as the guard that its committed baseline is current, and a test pins that this page carries no dangling reference itself. The retired-name tests seed a retired flag and a retired skill name (hit, with its `why`) beside the compliant form and a longer word that contains the term (no hit), and cover the malformed entries, the baseline shrink, `allow_refs`, and the `SKILL.md` scope.
