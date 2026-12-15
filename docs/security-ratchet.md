# Security ratchet

`scripts/security_ratchet.py` is a baseline-and-ratchet stage of the gate. It runs maintained open-source security scanners, reduces their reports to one finding list, compares that list with a committed baseline that may only shrink, and adds a few Semgrep rules of its own for patterns no scanner ships. It works the same in a public GitHub repo, a private repo and a private GitLab project: nothing in it needs a hosted service, a paid feature or fleet tooling.

## Why

Security findings regrow however often an audit re-finds them, and each scanner reports in its own shape, with its own noise. A finding type a scanner already covers is never re-implemented here: the ratchet only runs the tools, keys their output so a line moving does not churn the baseline, and decides what blocks. Existing findings sit in the baseline and are burned down to zero in later changes, as with every other ratchet.

## The tools

Each tool runs only when it is listed in `tools`. A listed tool that is not installed, or that does not answer (a crash, no JSON, no network for the registry or the advisory database), is reported as `NOT RUN` and the stage exits 3: never a pass.

| Tool | What it finds | Install | Listed by default |
|---|---|---|---|
| `ruff` | the flake8-bandit codes the [static ratchet](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/static-ratchet.md) leaves out (table below) | `pip install ruff` | yes |
| `semgrep` | Semgrep Community Edition: the registry packs in `semgrep_configs` plus `security_rules.yaml` | `uv tool install semgrep` (or `pipx install semgrep`) | yes |
| `pip-audit` | known-vulnerable Python dependencies | `uv tool install pip-audit` (or `pipx`) | yes |
| `gitleaks` | secrets in tracked files and files not yet added | a release binary from the gitleaks project on `PATH` | yes |
| `osv-scanner` | advisories for any lockfile OSV reads (npm, Go, Cargo, Poetry...) | a release binary from the OSV project on `PATH` | no |
| `npm-audit` | `npm audit` over the root `package.json` | Node.js with `npm` | when the root holds a `package.json` |

`ruff` runs as a module of the interpreter that runs the ratchet, so it goes into the repo's own environment; it has no dependencies. Install `semgrep` and `pip-audit` as isolated tools on `PATH` instead: Semgrep pins shared libraries (`click`, `jsonschema`, `opentelemetry`, `peewee`), and installing it into an app's environment downgrades or replaces what the app runs on. The ratchet looks beside its interpreter first and then on `PATH`, so a repo that already has them in its environment keeps working. With no requirements file, pip-audit audits that interpreter's site-packages by path, never the tool's own environment. The binaries go wherever the machine keeps tools on `PATH`; the ratchet never downloads one. A repo that cannot have a tool on every machine that runs the gate leaves it out of `tools`, and the run says so on every check: `not listed in tools, not checked: gitleaks`.

**What each tool reads:**

- **ruff** checks the whole tree with the repo's own ruff configuration (excludes, `per-file-ignores`, `# noqa`).
- **semgrep** scans `.` with the files `.gitignore` and Semgrep's own default ignore list leave (that list skips `tests/`). The registry packs are fetched on each run, so the scan needs network.
- **pip-audit** audits `requirements.txt` when it exists, else the running environment. A requirements file gives every machine the same answer; the environment would also hold the scanners' own packages, and differ from one machine to the next. `requirements = [...]` names other files, `requirements = []` audits the environment.
- **gitleaks** scans a temporary copy of the files `git ls-files --cached --others --exclude-standard` lists, so an ignored `.env` that holds real secrets by design is never read. Files over 2 MB are skipped. It scans the working tree, not the history; a history audit is a separate one-off job.

## Coverage

| Finding type | CWE | Caught by |
|---|---|---|
| Auth exposure: fail-open auth, binding all interfaces | 306 | `S104` for the bind; `auth-fail-open` |
| Secrets and personal data in code, logs or shared temp files | 256, 798 | gitleaks, `S108`, the [personal data ratchet](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/personal-data-ratchet.md) |
| Injection (SQL, shell) | 89, 78 | Semgrep registry, `sql-built-from-values`; shell (`S602`) stays in the static ratchet |
| Cross-site scripting | 79 | Semgrep registry, `streamlit-unsafe-html` |
| Path traversal | 22 | Semgrep taint rules (partial); CodeQL on public GitHub repos |
| TLS verification disabled | 295 | `S501`, `S323`, Semgrep registry |
| SSRF | 918 | Semgrep taint rules (partial); CodeQL on public GitHub repos |
| Unsafe deserialization | 502 | `S301`, `S403`, `joblib-load-without-digest` |
| Supply chain: vulnerable dependencies, remote scripts without SRI | 829, 1395 | pip-audit, osv-scanner, npm audit, the registry's `missing-integrity` HTML rule |
| AI model safety filters switched off | 1327 | `ai-safety-filter-off` |
| AI prompt trust | 1427 | a review checklist item only; no tool decides it |
| Decompression bomb, unbounded image decode | 400 | `unbounded-image-decode` |

### The ruff codes

| Code | What it catches | Severity |
|---|---|---|
| `S104` | binding every interface (`0.0.0.0`) | medium |
| `S108` | a fixed path in the shared temp folder, which another user can create first | medium |
| `S301` | `pickle` loads that run code from the bytes they read | high |
| `S323` | an unverified TLS context | high |
| `S403` | importing `pickle` (the load itself is `S301`) | low |
| `S501` | `verify=False` on an HTTP call | high |

The static ratchet leaves `S104` and `S608` out because of false hits: deliberate LAN binds and SQL built from placeholder lists. Here `S104` is kept and a deliberate bind behind real authentication carries a `security-exempt:` marker with its reason. `S608` is replaced by the sharper `sql-built-from-values` rule, which leaves placeholder joins and column lists alone. Code findings in test files (`tests/`, `test_*.py`, `*_test.py`, `conftest.py`) are not reported: running fixture input is a test's job. Secrets in test files are still reported.

### The custom rules

`scripts/security_rules.yaml`, beside the script, holds the rules no scanner ships. Each has a positive and a negative sample in the scaffold's tests, and every positive must match and every negative must not.

| Rule | CWE | Catches | Severity |
|---|---|---|---|
| `auth-fail-open` | 306 | a function named for auth, login, verification, tokens or permissions that returns `True` from an exception handler | high |
| `streamlit-unsafe-html` | 79 | `st.markdown`, `st.write` or `st.caption` with `unsafe_allow_html=True` on a value that is neither a literal nor `html.escape(...)` | medium |
| `sql-built-from-values` | 89 | `execute`, `executemany`, `executescript` or `exec_driver_sql` on SQL built with an f-string, `+`, `%` or `.format` from a value; a `join(...)` of placeholders, a `quote_identifier(...)` call and a name such as `placeholders` or `cols` are left alone | high |
| `joblib-load-without-digest` | 502 | `joblib.load` in a function that never calls `hashlib` | medium |
| `ai-safety-filter-off` | 1327 | `HarmBlockThreshold.BLOCK_NONE` or `.OFF`, a `threshold` of `"BLOCK_NONE"` or `"OFF"`, `disable_safety_checker=True` | medium |
| `unbounded-image-decode` | 400 | `Image.MAX_IMAGE_PIXELS = None` or `0`, or the decompression-bomb warning silenced | medium |

A Semgrep severity of `ERROR` is High, `WARNING` Medium and `INFO` Low. A dependency advisory is High: pip-audit carries no severity, and an advisory is treated as High until a person judges it. osv-scanner reports a CVSS score (7 and up High, 4 and up Medium), npm audit a level (`critical` and `high` are High). `severity = { "<rule>" = "low" }` overrides one rule.

## What blocks

A finding not in the baseline:

- **fails when it is High**, whatever file it is in;
- **fails when its file is touched** by the change: the diff from the merge base of `HEAD` and `base_ref` (default `origin/main`), plus files not yet added;
- **is listed and passes** when it is Medium or Low in a file the change does not touch. A scanner, registry or advisory update found it, not this change. Fix it, or add it with `--update-baseline --allow-additions`.

When git cannot name the touched files (no `base_ref`, a shallow clone without the merge base), a new Medium or Low finding cannot be judged and the stage exits 3, never a pass. A finding that is in the baseline passes wherever it is. A baselined finding that is gone passes with a hint to shrink the baseline.

## Keys

| Finding | Key |
|---|---|
| ruff, Semgrep | `<tool>:<rule>:<file>:<first 12 hex of the SHA-256 of the whitespace-normalised source line>` |
| gitleaks | `gitleaks:<rule>:<file>`: no text of the line, so the baseline never holds anything derived from a secret |
| pip-audit, osv-scanner | `<tool>:<advisory id>:<package>` |
| npm audit | `npm-audit:advisory:<package>` |

A repeat of one key gets an ordinal suffix (2, 3...). Editing the flagged line, or moving it to another file, reads as one finding gone and one new.

## Public repos

The failure output names the tool, the rule, the file and the line, never an exploit path, a payload or a live endpoint. A secret is reported as `possible secret (value not shown)`: the ratchet passes `--redact` to gitleaks, never reads the matched text, and never prints it. Findings quoted in issues and pull requests follow the same rule: the rule and the file only.

## Exempting one hit

A reviewed false hit carries `security-exempt: <reason>` on the flagged line or in the comment block right above it, in the file's own comment syntax. A marker with no reason exempts nothing. Prefer the fix; prefer the baseline for debt that cannot be fixed in this change. gitleaks also honours its own `gitleaks:allow` comment.

```python
# security-exempt: LAN bind behind the sign-in middleware, which refuses every unauthenticated request
server = make_server("0.0.0.0", port, app)
```

## Exit codes

| Code | Meaning | Gate |
|---|---|---|
| `0` | Pass, or the stage is not enabled | passes |
| `1` | A blocking new finding, the baseline file is missing, or `--update-baseline` refused new findings | fails |
| `2` | A configuration, baseline or argument error | fails |
| `3` | Not confirmed: a listed tool was not run, or a new finding could not be judged | fails |

## The baseline file

`.ratchets/security.json`: `{"version": 1, "entries": [{"key": ..., "file": ...}, ...]}`, sorted, one entry per line. Entries of a tool not listed in `tools` are kept untouched on `--update-baseline`.

## Modes

- `python scripts/security_ratchet.py`: the check the gate runs.
- `--init`: write the first baseline; never overwrites one, and writes nothing while a listed tool did not run.
- `--update-baseline`: drop entries that are gone; refuses (exit 1) while a new finding exists, and writes nothing while a listed tool did not run.
- `--update-baseline --allow-additions`: also add new findings, which shows in review.

## Adopting it (opt-in per repo)

1. Copy `scripts/security_ratchet.py`, `scripts/security_rules.yaml` and `scripts/ratchet_baseline.py` into the repo's `scripts/` (or run this scaffold's `scripts/tools/adopt_ratchets.py <repo> --ratchets security`), and this page to `docs/security-ratchet.md`.
2. Install the tools you will list: `pip install ruff` into the repo's environment, `uv tool install semgrep` and `uv tool install pip-audit` (or `pipx`) on `PATH`, and gitleaks on `PATH`.
3. Add the table to `.fleet.toml`:

   ```toml
   [security_ratchet]
   enabled         = true
   tools           = ["ruff", "semgrep", "pip-audit", "gitleaks"]   # the default
   semgrep_configs = ["p/python", "r/html.security.audit.missing-integrity.missing-integrity"]   # the default
   # ruff_rules    = ["S104", "S108", "S301", "S323", "S403", "S501"]   # the default
   # requirements  = ["requirements.txt"]   # the default when it exists; [] audits the environment
   # severity      = { S104 = "high" }
   # exclude       = ["legacy/**"]
   # base_ref      = "origin/main"           # the default
   ```

4. Run `python scripts/security_ratchet.py --init`, review `.ratchets/security.json`, commit it with the scripts and the table, and wire the script into the gate (`scripts/run_ratchets.py` runs it with the other stages).

Every `dest` in the repo's `[vendored]` table is excluded, so vendored code is checked once, where it is owned.

## Beyond the gate

Two scanners do not belong in a per-change gate and run beside it:

- **CodeQL code scanning** is free on public GitHub repos and covers the data-flow types best: SSRF and path traversal. Enable it in the repository's security settings; it reports in GitHub, not in this stage.
- **An OWASP ZAP baseline scan** of a running web app, once a week as a scheduled job, never per merge.

## Tests

`tests/ratchets/security/test_security_ratchet.py` in project-scaffolding: every custom rule against its positive and negative sample (run through Semgrep), each scanner's report parsed into the one keyed list, a key that survives a line move, a secret keyed and reported by location only, the exempt marker, the blocking rule end to end on a throwaway git repo (a baselined finding in an untouched file passes, a new finding in a touched file fails, a new Medium in an untouched file is listed, a new High fails), an unknown touched set and a missing tool as exit 3, and the configuration errors.
