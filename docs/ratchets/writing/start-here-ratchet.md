# Start here ratchet

`scripts/start_here_ratchet.py` is a baseline-and-ratchet stage of the Gate. It reads the repo and **fails when one of the two fleet guide pages is missing or hollow** and the committed baseline does not already list it. Existing debt never blocks work; it cannot grow either.

It enforces "Start here and quick reference" in [readme-and-docs.md](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/repo-standards/readme-and-docs.md): `docs/start-here.md` takes a reader from a fresh clone to a running app in numbered steps, `docs/quick-reference.md` says how the app works behind the screens, and the README points at the first instead of repeating it. Without them every "how do I install this" question is answered by an agent reading the README and the docs again.

It has the shape of the other ratchets ([adopting-ratchets.md](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/ratchets/general/adopting-ratchets.md)): an opt-in `.fleet.toml` table, named rules, a committed baseline, the same flags, and exit 3 for "not confirmed". It is one stdlib-only file plus the shared `ratchet_baseline.py`, and it reads files only.

## Which repos it covers

A repo's own gate cannot read the fleet's machine-local active/dormant switch, so adoption is the switch: an active repo enables the table, and a dormant one does not. A repo with nothing to install (a library, a docs-only repo) enables it with a reason and passes:

```toml
[start_here_ratchet]
enabled = true
exempt  = "a library with nothing to install"
```

The reason is required (an empty one is a configuration error) and the stage prints it on every run. An exempt repo has no baseline.

## The rules

### `pages-present`

`docs/start-here.md` or `docs/quick-reference.md` (or the paths named by `start_here` and `quick_reference`) does not exist. One hit per page. Fix: copy [`templates/start-here.md`](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/templates/start-here.md) or [`templates/quick-reference.md`](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/templates/quick-reference.md), fill it in and run each command once.

### `readme-link`

The README is missing, or has no Markdown link to the start page. An inline link (`[text](docs/start-here.md)`, `./` and `#anchor` allowed) or a reference definition (`[text]: docs/start-here.md`) counts; a link inside a code fence, a link to another page and a URL do not. Fix: cut the README's install section down to a sentence and the link.

### `start-here-shape`

The start page keeps the template's structure, so a reader and an agent can follow it without judgment:

- at least one numbered step, a `##` heading that opens with `N.`;
- every step has a `Check:` line (the success check) and an `If it fails:` line;
- the last `##` section is `## For an agent`, the order to work in and the steps only a human can do.

One hit per missing line (`start-here-shape: docs/start-here.md step 2 check`), so a page is fixed one step at a time and its baseline shrinks with it. The ratchet's own test holds the shipped template to this rule, so the template and the check cannot drift apart. Headings and lines inside a code fence are ignored.

### `placeholders`

Either page still holds the template's `<!-- Template: ... -->` comment, or an angle-bracket placeholder: `<e.g. ...>`, or two or more capitalised words (`<APP NAME>`, `<ONLY IF THE APP HAS CONFIG ...>`). A lowercase angle bracket in a command (`--port <port>`) and a single capitalised word are not placeholders.

## What is not checked

- **That the commands work.** A step's command and check are read as text. Running each step once on a clean checkout is part of writing the page ([readme-and-docs.md](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/repo-standards/readme-and-docs.md)).
- **What the quick reference says.** Only that the page exists and carries no template text; its processes, ports, state and restart matrix are the author's.
- **A single capitalised placeholder** such as `<FOLDER>`, which would also flag a legitimate `<PORT>` in prose.

## Exit codes

| Exit | Meaning |
|---|---|
| 0 | pass, an exempt repo, or the table is absent or `enabled = false` |
| 1 | a hit beyond the baseline, the baseline is missing, or `--update-baseline` met an addition without `--allow-additions` |
| 2 | bad configuration (unknown key, a path outside the repo, an empty `exempt`, `.fleet.toml` that does not parse), a malformed baseline, `--init` over an existing baseline or on an exempt repo |
| 3 | **not confirmed**: a page or the README exists but cannot be read as UTF-8. The gate fails on it |

## The baseline file

`.ratchets/start-here.json` (or `baseline`): a version and the sorted list of hits (`pages-present: docs/start-here.md`, `readme-link: README.md`, `start-here-shape: docs/start-here.md step 2 check`, `placeholders: docs/quick-reference.md angle bracket`). It only shrinks on its own: a fixed hit prints a hint to run `--update-baseline`.

## Modes

- `& .\.venv\Scripts\python.exe scripts/start_here_ratchet.py`: check against the baseline.
- `--init`: write the first baseline; never overwrites.
- `--update-baseline`: drop fixed hits; refuses additions.
- `--update-baseline --allow-additions`: also record new hits, which shows in review as added lines.

## Adopting it (opt-in per repo)

```toml
[start_here_ratchet]
enabled         = true
baseline        = ".ratchets/start-here.json"   # default
start_here      = "docs/start-here.md"          # default
quick_reference = "docs/quick-reference.md"     # default
readme          = "README.md"                   # default
# exempt        = "a library with nothing to install"
```

Then `scripts/tools/adopt_ratchets.py <target> --ratchets start_here` copies the script, records it under `[vendored]` and enables the table; run `--init`, or do the same by hand. A repo that has no pages yet starts with a baseline of the missing ones, and each page it adds removes its hits. The scaffold enables it for itself and ships both pages, so its baseline is empty.

## Tests

`tests/unit/ratchets/writing/test_start_here_ratchet.py`: a repo that follows the template passes; each rule on a throwaway repo (a missing page, a README without the link, a link in a code fence, to another page and to a URL, the link forms that count, a page without the closing block, a closing block that is not last, a step without a check or a fail line, a page with no step, a heading inside a fence, a copied template); the shipped template has the shape the rule checks; every mode; the exemption and its missing reason; the not-confirmed exit.
