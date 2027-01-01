# Glossary ratchet

`scripts/glossary_ratchet.py` is a baseline-and-ratchet stage for the gate. It reads the fleet glossary and the repo's own `GLOSSARY.md` ([glossary.md](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/repo-standards/glossary.md) has the format), then checks the repo against them: **a new use of an avoided word fails**, and so does a glossary that is malformed, contradicts itself or defines a fleet term again.

It exists so one thing keeps one name across every app. An agent arriving cold reaches for whatever word comes to mind; the glossary says which word is taken, and the ratchet stops a rejected synonym from spreading while the existing uses are burned down.

It has the shape of the other ratchets ([adopting-ratchets.md](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/ratchets/general/adopting-ratchets.md)): an opt-in `.fleet.toml` table, named rules, a committed baseline, the same flags, and exit 3 for "not confirmed". It is one stdlib-only file beside the shared `ratchet_baseline.py`, and it needs the vendored fleet glossary (manifest key `fleet_glossary`).

## Rules

### `avoided-word`

A word either glossary lists under `_Avoid_`, used in a tracked text file: docs, UI strings, identifiers, comments. Every casing and separator of it counts (`gizmo panel`, `gizmo_panel`, `GizmoPanel`, `GIZMO_PANEL`, `gizmo-panel`), and so does its plural. It does not match inside a longer word. Counted per file against the baseline, so existing uses do not block and a file's count may only go down. The finding names the term to use instead.

### `glossary-format`

An entry in either glossary that breaks the format: a term with no definition, a definition longer than two sentences, a term given twice (in any casing), an unknown field (only `_Avoid_` and `_Spellings_` exist), a field given twice in one entry, an empty list, a field outside an entry, or a bold term alone on its line. **Never baselined.**

### `avoided-defined`

A word one glossary avoids that a glossary also defines as a term or a spelling. A word cannot be both rejected and accepted. **Never baselined.**

### `fleet-redefined`

A repo glossary term or spelling that is a fleet term, in any casing. The repo uses the fleet term as the fleet glossary defines it; an app that means something else by the same word needs its own word. **Never baselined.**

## Exempting one use

Write `glossary-exempt: <reason>` on the line, or on the comment line right above it:

```
<!-- glossary-exempt: quoting the old name in the migration note -->
```

A marker with no reason is not honoured and is reported. Every exemption is printed on every run. A format without comments (JSON) has no exemption; its uses stay in the baseline until renamed.

## Fixing a hit

- Use the glossary's term. For an identifier, rename it in the same PR, with every caller.
- A machine contract you cannot rename yet (an env var, a printed `KEY=` line other tools parse) stays in the baseline until the rename lands everywhere; note it in the rename's issue.
- A word that is right after all: change the glossary, in a PR the owner reviews, never the baseline.

## When the fleet glossary changes

A re-vendored fleet glossary with a new `_Avoid_` word raises every adopter's count. The propagation PR runs `--update-baseline --allow-additions` once and says so in its body; from then on the count only shrinks.

## What is not checked

- **A word used in the wrong sense**, a wrong definition, or a synonym nobody listed under `_Avoid_`. Review and the weekly audit cover those.
- **The glossary files themselves** are not scanned for avoided words, since they list them.
- **Binary files** and file names.

## Scope

Tracked and untracked-but-not-ignored files (`git ls-files --cached --others --exclude-standard`). Never read: both glossaries, `exclude` globs, `**/node_modules/**`, `**/.venv/**`, `**/venv/**`, the ratchet's own baseline, and every `[vendored]` `dest`. A UTF-16 file with a byte order mark is read.

## Exit codes

| Exit | Meaning |
|---|---|
| 0 | pass, or the table is absent or `enabled = false` |
| 1 | a file's avoided-word count rose, a never-baselined rule found something, the baseline is missing, or `--update-baseline` met an addition without `--allow-additions` |
| 2 | bad configuration (an unknown key, both glossary paths the same file), a malformed baseline, `--init` over an existing baseline |
| 3 | **not confirmed**: the fleet glossary is missing or unreadable, `git` could not list the tree, or a file cannot be read or is not UTF-8 text; the gate fails on it |

A repo with no `GLOSSARY.md` yet is checked against the fleet glossary alone, and the run says so.

## The baseline file

`.ratchets/glossary.json` (or `baseline`): a version and one entry per file with avoided words, the count, sorted, with no line numbers and no matched text.

## Modes

- `python scripts/glossary_ratchet.py`: check against the baseline.
- `--init`: write the first baseline; never overwrites.
- `--update-baseline`: drop gone uses; refuses additions.
- `--update-baseline --allow-additions`: also record new uses, which shows in review as added lines.

The never-baselined rules fail every mode, after the baseline is written.

## Adopting it (opt-in per repo)

```toml
[glossary_ratchet]
enabled        = true
baseline       = ".ratchets/glossary.json"  # default
fleet_glossary = "docs/fleet-glossary.md"   # default; the vendored copy
glossary       = "GLOSSARY.md"              # default
exclude        = ["third_party/**"]         # globs; never scanned
```

Vendor `docs/fleet-glossary.md` (manifest key `fleet_glossary`) first, then `scripts/tools/adopt_ratchets.py <target> --ratchets glossary` copies the script, records it under `[vendored]` and writes the first baseline. Start the repo glossary from [templates/GLOSSARY.md](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/templates/GLOSSARY.md), and add the pointer line to the repo's `CLAUDE.md`: read the fleet glossary and the repo's `GLOSSARY.md` before naming anything.

## Tests

`tests/unit/ratchets/writing/test_glossary_ratchet.py`: entry parsing and each format problem, the casing variants, each strict rule, every mode on a throwaway git repository, exemptions, the not-confirmed exits, and this repository's own adoption. Its vocabulary is invented, so it uses no word the fleet glossary avoids.
