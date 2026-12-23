# Security ratchet

`scripts/security_ratchet.py` is a baseline-and-ratchet stage of the gate. It runs maintained open-source security scanners, reduces their reports to one finding list, compares that list with a committed baseline that may only shrink, and adds a few Semgrep rules of its own for patterns no scanner ships. It works the same in a public GitHub repo, a private repo and a private GitLab project: nothing in it needs a hosted service, a paid feature or fleet tooling.

## Why

Security findings regrow however often an audit re-finds them, and each scanner reports in its own shape, with its own noise. A finding type a scanner already covers is never re-implemented here: the ratchet only runs the tools, keys their output so a line moving does not churn the baseline, and decides what blocks. Existing findings sit in the baseline and are burned down to zero in later changes, as with every other ratchet.

## The tools

Each tool runs only when it is listed in `tools`. A listed tool that is not installed, or that does not answer (a crash, no JSON, no network for the registry or the advisory database), is reported as `NOT RUN` and the stage exits 3: never a pass.

| Tool | What it finds | Install | Listed by default |
|---|---|---|---|
| `ruff` | the flake8-bandit codes the [static ratchet](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/ratchets/code/static-ratchet.md) leaves out (table below) | `pip install ruff` | yes |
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
| Auth exposure: fail-open auth, binding all interfaces | 306 | `S104` for the bind; `auth-fail-open`, `fail-closed-auth-on-wide-bind` |
| Web app access: socket routes, step-up for execution and credentials, paths named by a caller | 306, 288, 620, 73 | `ws-route-gate`, `bearer-tier-exec-route`, `credential-mgmt-step-up`, `path-route-local-only` |
| Cross-site requests and framing | 352, 1021, 693 | `loopback-csrf`, `security-headers`, `public-listener-headers` |
| Signatures and secret compares | 347, 208 | `hmac-empty-key`; the conventions ratchet's `secret-compare` |
| Secrets and personal data in code, logs or shared temp files | 256, 798 | gitleaks, `S108`, the [personal data ratchet](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/ratchets/safety/personal-data-ratchet.md) |
| Injection (SQL, shell) | 89, 78 | Semgrep registry, `sql-built-from-values`; shell (`S602`) stays in the static ratchet |
| Cross-site scripting | 79 | Semgrep registry, `streamlit-unsafe-html`, `html-sink-escaped` |
| Path traversal | 22 | Semgrep taint rules (partial); CodeQL on public GitHub repos |
| TLS verification disabled | 295 | `S501`, `S323`, Semgrep registry |
| SSRF | 918 | `outbound-http-without-safe-helper`, the vendored `safe_outbound`; Semgrep taint rules (partial); CodeQL on public GitHub repos |
| Reusable credentials in URLs (sockets, downloads, links) | 598 | `credential-from-url-query` |
| Webhook replay, socket ticket reuse | 294 | the vendored `webhook_replay`; the [contract tests](#safe-remote-control) (behaviour, not a pattern) |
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

`scripts/security_rules.yaml`, beside the script, holds the rules no scanner ships. Each has a positive and a negative sample in the scaffold's tests, and every positive must match and every negative must not. The rules match code shapes, not data flow: each one names what it reads, and a hit it cannot see past is a reviewed `security-exempt:` reason.

| Rule | CWE | Catches | Severity |
|---|---|---|---|
| `auth-fail-open` | 306 | a function named for auth, login, verification, tokens or permissions that returns `True` from an exception handler | high |
| `streamlit-unsafe-html` | 79 | `st.markdown`, `st.write` or `st.caption` with `unsafe_allow_html=True` on a value that is neither a literal nor `html.escape(...)` | medium |
| `sql-built-from-values` | 89 | `execute`, `executemany`, `executescript` or `exec_driver_sql` on SQL built with an f-string, `+`, `%` or `.format` from a value; a `join(...)` of placeholders, a `quote_identifier(...)` call and a name such as `placeholders` or `cols` are left alone | high |
| `joblib-load-without-digest` | 502 | `joblib.load` in a function that never calls `hashlib` | medium |
| `ai-safety-filter-off` | 1327 | `HarmBlockThreshold.BLOCK_NONE` or `.OFF`, a `threshold` of `"BLOCK_NONE"` or `"OFF"`, `disable_safety_checker=True` | medium |
| `unbounded-image-decode` | 400 | `Image.MAX_IMAGE_PIXELS = None` or `0`, or the decompression-bomb warning silenced | medium |

#### Web app rules

These read FastAPI and Starlette code (`@router.post(...)`, `@router.websocket(...)`, `FastAPI(...)`) and, for `html-sink-escaped`, JavaScript and TypeScript. A rule that looks for a guard accepts it by name, so it reads the same in every app. All are Medium: a new hit fails in a file the change touches and is listed elsewhere.

| Rule | CWE | Catches | Fix | A justified hit |
|---|---|---|---|---|
| `fail-closed-auth-on-wide-bind` | 306 | `if not <token or password>:` (or `== ""`) that returns `True` or `await call_next(...)` with no narrower check inside: an empty credential admits everyone | admit only this PC while the credential is empty, or mint one at startup | the app never binds beyond loopback |
| `path-route-local-only` | 73 | a route that passes a request value to `Path`, `open`, `os.startfile`, `os.listdir`, `os.scandir` or `shutil`, with no `require_local` in its decorator or before the call | call `require_local` first, so only this PC names a path | the value is checked against a fixed folder or table before it reaches the call |
| `public-listener-headers` | 693 | a file that sets `X-Frame-Options` or a CSP `frame-ancestors` and does not also name `X-Content-Type-Options` and `Referrer-Policy` | send all three from the one header layer | the other two are set by a layer in another file |
| `html-sink-escaped` | 79 | a template literal or `+` concatenation assigned to `innerHTML` or `outerHTML`, or passed to `insertAdjacentHTML`, holding a value that is not `esc(...)`, `escapeHtml(...)`, `icon(...)`, a number or a literal | wrap the value in `esc(...)`, or set `textContent` | the value is markup the code built from constants |
| `bearer-tier-exec-route` | 288 | a `post`, `put` or `patch` route that reads a field that later runs: `script_body`, `script_path`, `command`, `cmd`, `argv`, `executable`, a `*permission_mode`, `*skip_permissions`, `*scan_root` or `*_roots`, with no step-up named before it (a name holding `passkey`, `step_up` or `reauth`, or `require_local`) | require the step-up on the route | the route is step-up gated by a central guard table: name the table |
| `credential-mgmt-step-up` | 620 | a `post`, `put`, `patch` or `delete` route whose path names a password, tokens, a delegate, an API key or credentials, with no step-up (`current_password`, `verify_password`, a `passkey` or `step_up` name, `require_local`) in the decorator or handler | check the current password or a passkey first | the route only signs in, or is gated centrally |
| `hmac-empty-key` | 347 | `hmac.new(key, ...)` or `hmac.digest(key, ...)` with no `if not key:` (or `if not secret:` before `secret.encode()`) guard around it | refuse an empty key before signing or checking | the key is a constant the module defines |
| `ws-route-gate` | 306 | `await ws.accept()` in a `@router.websocket` handler with no call whose name holds `gate`, `auth`, `credential`, `verify`, `authorize` or `require`, either before it or after it and before the first send or receive (accepting first lets the browser read the close reason) | call the app's socket gate before `accept()` | a pure-ASGI middleware gates every socket before the route runs |
| `loopback-csrf` | 352 | a branch that admits by this PC's address (`loopback`, `is_local`, `client.host`, `127.0.0.1`...) with `return True` or `call_next`, and no origin check (`Origin`, `Sec-Fetch-Site`, a `cross_site` or `another_site` name) earlier in the function; an `is_*` address test itself is not reported | refuse unsafe methods and socket handshakes from another site before admitting by address | the branch admits reads only |
| `credential-from-url-query` | 598 | a credential (`*token`, `*password`, `*secret`, `api_key`, `key`, `auth*`, `bearer`, `credential(s)`, `sig`, `signature`) read from `query_params`, Flask's `args` or `parse_qs`, from a name bound to one of those in the same function, or from a name that says it holds the query mapping (`query_params`, `query_args`, `query_dict`, `qparams`, `qs`, `query`) such as a parameter the request's query was passed in as, a FastAPI parameter declared with `Query(...)`, or a plain parameter of a `@router.websocket` route, which FastAPI fills from the query string; reported once, on the parameter | send it in a header or a cookie; a socket presents a single-use ticket (`ticket` is not reported) | the value is not a credential, or the link is single-use and short-lived |
| `outbound-http-without-safe-helper` | 918 | `requests.get/post/put/patch/delete/head/options`, the same on `httpx`, `requests.request`, `httpx.request`, `httpx.stream`, `urllib.request.urlopen`, `urlopen` or the vendored `pooled_request` on a URL that is not a string literal or an UPPER_CASE module constant, and the same verbs, `request` and `stream` on a `requests.Session` or `httpx.Client` / `AsyncClient` made in the same scope or a `with` block, a parameter typed as one, or a receiver named `*session` / `*http_client`; a client with any other name is not read | `safe_outbound.fetch(url)`, with `allow_loopback=True` only for a sibling service on this PC | a destination the owner configured (a loopback sibling, a LAN device, a fixed API host), never one a request or a payload names |
| `security-headers` | 1021 | `FastAPI(...)` or `Starlette(...)` in a file that never sets `X-Frame-Options` or `frame-ancestors` and adds no layer whose name says security headers | add a header layer that sets the frame policy, `nosniff` and a `Referrer-Policy` | the app is a sub-app mounted inside a host app that has the layer |

`secret-compare` is the [conventions ratchet](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/ratchets/code/conventions-ratchet.md)'s rule, not this stage's: every `hmac.compare_digest` goes through the one helper the repo names in `secret_helpers`, which compares bytes. Turn it on there.

A Semgrep severity of `ERROR` is High, `WARNING` Medium and `INFO` Low. A dependency advisory is High: pip-audit carries no severity, and an advisory is treated as High until a person judges it. osv-scanner reports a CVSS score (7 and up High, 4 and up Medium), npm audit a level (`critical` and `high` are High). `severity = { "<rule>" = "low" }` overrides one rule.

## Safe remote control

An app that is reached from other devices, or that fetches on someone's behalf, keeps six controls. Four are code shapes or shared code, so they come with this ratchet; the rest are behaviour each app proves with its own tests, or the owner's decision.

| Control | What it means | Held by |
|---|---|---|
| SSRF-safe outbound | A URL a request, a payload or a stored setting names is fetched only through `safe_outbound.fetch`: public addresses only (private, loopback, link-local, shared, reserved, multicast and cloud-metadata refused, IPv4-in-IPv6 included), every redirect hop resolved and re-checked, redirects capped, the connection pinned to the checked address so DNS rebinding cannot swap it, credentials dropped when a redirect leaves the origin, the body capped. Loopback only when the call passes `allow_loopback=True`; nothing opens the LAN. | `outbound-http-without-safe-helper`, `src/safe_outbound.py`, the redirect contract test |
| No reusable credentials in URLs | A token, password or key never travels in a query string: not on a WebSocket URL, a download link or a config URL. It goes in a header or a cookie. | `credential-from-url-query` |
| Socket tickets | A WebSocket that cannot send a header presents a ticket the page minted over an authenticated request: random, short-lived, bound to the caller, redeemed once. | the ticket contract test; `ws-route-gate` for the gate itself |
| Replay-resistant webhooks | After the signature, a `ReplayGuard` refuses a delivery id seen inside the freshness window and a signed timestamp outside it, each with its own reason; a full store refuses rather than forgets. The timestamp must be one the signature covers. | `src/webhook_replay.py`, the replay contract test; `hmac-empty-key` for the signature |
| Approved immutable data roots | Where the app keeps its data and which folders it scans come from the runtime-data resolver and the owner's own configuration, never from a write route a bearer token reaches. | `bearer-tier-exec-route` (`*scan_root`, `*_roots`), the [runtime write ratchet](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/ratchets/safety/runtime-write-ratchet.md) |
| Permission-bypass launch flags | An agent launched with `--allow-all`, `--dangerously-skip-permissions` or an equivalent is an **owner-controlled exception**: allowed when the owner's own setting turns it on, documented in the app, and never flagged, gated or refused by any rule here. | the owner's decision; no rule |

The bypass exception covers the flag. Who may change the owner's setting is a separate question: a write route that stores a permission mode is held by `bearer-tier-exec-route`, like any other setting that later runs.

**What is not automatic.** Adoption copies the rules, the helpers and the contract tests. It does not change the adopter's own code: routing its fetches through `safe_outbound`, moving credentials out of URLs, minting and redeeming socket tickets, and wiring a `ReplayGuard` into each webhook route are fixes the adopter makes. The new rules list each spot when they first run, and each is fixed (or carries a reviewed `security-exempt:` reason) before the rule is relied on. They are never added to the baseline: a baseline here holds debt that is reviewed and burned down, not vulnerable code waved through.

**Contract tests.** A rule sees the shape, not the behaviour: whether a redirect is refused, a replay refused, a ticket refused the second time. `tests/api/security/_security_contract.py` holds the three checks (`assert_redirect_to_metadata_refused`, `assert_replayed_delivery_refused`, `assert_ticket_single_use`); `tests/api/security/test_security_contract.py.template` calls them. Rename it to `test_security_contract.py`, fill each `FILL:` line with the app's own code path, and delete a test only for a control the app does not have, leaving in its place `security-contract-exempt: <control>: <reason>`, where the control is `redirect`, `replay` or `ticket` (for example `# security-contract-exempt: replay: the app serves no webhook route`, or a pointer to the test file that proves it elsewhere). The redirect check refuses a refusal error as broad as `OSError` or `Exception`, so a timeout cannot pass as a refusal.

**The ratchet checks the fill.** On every check run the stage reads `tests/api/security/test_security_contract.py` and reports it as not filled when it is missing (only the template is there), when a `# FILL:` comment or a `"FILL: ..."` placeholder is left, or when a control neither calls its check (`assert_redirect_to_metadata_refused(`, `assert_replayed_delivery_refused(`, `assert_ticket_single_use(`) nor carries the marker with a reason. A marker with no reason, or naming another control, exempts nothing. Prose in the docstring does not count: the marker is what a reviewer and the stage both read. It sees that each control is called or exempted, not that the call drives the app's own code: that is the review's job, and the test's own run proves the behaviour.

- **`require_contract = false`** (the default): an unfilled contract is printed under `contract test NOT FILLED (reported, not blocking ...)`, each gap on its own line, and the stage still passes. This is where every adopter starts, so turning the check on changes no gate.
- **`require_contract = true`**: the same report is `BLOCKING` and the stage exits 1. Set it in the same change that fills the contract, so a later change cannot empty it again. The scaffold sets it.

## What blocks

A finding not in the baseline:

- **fails when it is High**, whatever file it is in;
- **fails when its file is touched** by the change: the diff from the merge base of `HEAD` and `base_ref` (default `origin/main`), plus files not yet added;
- **is listed and passes** when it is Medium or Low in a file the change does not touch. A scanner, registry or advisory update found it, not this change. Fix it, or add it with `--update-baseline --allow-additions`.

**A listed finding does not fail the gate, and it is not in the baseline.** The stage passes with Medium or Low findings in untouched files still present, so a repo can print `PASS (0 baselined finding(s), ...)` while the `listed, not blocking` section above it names findings. The number that says a repo is clean is the count under `listed, not blocking`, not the baseline size: read both. A repo is at zero only when the baseline is empty and nothing is listed.

### Strict mode: `fail_on_listed`

A repo at zero can drift back above zero through listed findings without any gate going red. `fail_on_listed = true` closes that gap: every new finding fails the stage with exit 1, touched file or not, and the report names the ones that would otherwise be listed under `BLOCKING (fail_on_listed)`. A finding that carries `security-exempt: <reason>` is not reported, so it passes either way.

- **`fail_on_listed = false`** (the default): listed findings pass, as above. Every adopter starts here, so the key changes no gate until a repo sets it.
- **`fail_on_listed = true`**: set it once the repo is at zero (empty baseline, nothing listed). The scaffold sets it.

The trade-off: a strict repo can turn red on an unrelated change. A registry pack update, an advisory published overnight or a new custom rule in a re-vendored `security_rules.yaml` lands a finding in a file nobody touched, and every change fails until that finding is fixed, carries `security-exempt: <reason>`, or (reviewed) is baselined with `--update-baseline --allow-additions`. Turn it on only where someone fixes such a finding the day it appears; a repo that cannot keeps the default and reads the `listed, not blocking` section instead.

Every exit 1 prints a `security ratchet: FAIL (security baseline)` line naming why, so a gate log tells a security failure apart from any other stage's. The scanners and their rules are never pinned, and a rule a scanner, the registry or `security_rules.yaml` adds is never warn-first: unlike the other ratchets' new rules ([ratchets-package.md](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/ratchets/general/ratchets-package.md)), it is judged like any new finding at once.

When git cannot name the touched files (no `base_ref`, a shallow clone without the merge base), a new Medium or Low finding cannot be judged and the stage exits 3, never a pass; under `fail_on_listed` it fails with exit 1 instead, since touching no longer decides. A finding that is in the baseline passes wherever it is. A baselined finding that is gone passes with a hint to shrink the baseline.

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
| `1` | `FAIL (security baseline)`: a blocking new finding, any new finding under `fail_on_listed = true` (`BLOCKING (fail_on_listed)`), an unfilled contract test under `require_contract = true`, the baseline file is missing, or `--update-baseline` refused new findings | fails |
| `2` | A configuration, baseline or argument error | fails |
| `3` | Not confirmed: a listed tool was not run, or a new finding could not be judged (never under `fail_on_listed`, where it is exit 1) | fails |

## The baseline file

`.ratchets/security.json`: `{"version": 1, "entries": [{"key": ..., "file": ...}, ...]}`, sorted, one entry per line. Entries of a tool not listed in `tools` are kept untouched on `--update-baseline`.

## Modes

- `python scripts/security_ratchet.py`: the check the gate runs.
- `--init`: write the first baseline; never overwrites one, and writes nothing while a listed tool did not run.
- `--update-baseline`: drop entries that are gone; refuses (exit 1) while a new finding exists, and writes nothing while a listed tool did not run.
- `--update-baseline --allow-additions`: also add new findings, which shows in review.

## Adopting it (opt-in per repo)

1. Run this scaffold's `scripts/tools/adopt_ratchets.py <repo> --ratchets security`, or copy by hand: `scripts/security_ratchet.py`, `scripts/security_rules.yaml` and `scripts/ratchet_baseline.py` into the repo's `scripts/`, this page to `docs/ratchets/safety/security-ratchet.md`, and the [safe remote control](#safe-remote-control) files to the same paths: `src/safe_outbound.py`, `src/webhook_replay.py`, `tests/api/security/_security_contract.py` and `tests/api/security/test_security_contract.py.template`, each with its `[vendored]` line. These paths are the same in every repo shape: every shape in [repo-layout.md](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/repo-standards/repo-layout.md#extra-roots) lists `src/` and `tests/` among its root folders, so no adopter picks a destination, declares either folder in `extra_roots` or grows its structure baseline for them.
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
   # require_contract = true                 # once the contract test is filled: an unfilled one fails
   # fail_on_listed = true                   # once the repo is at zero: a listed finding fails too
   ```

4. Run `python scripts/security_ratchet.py --init`, review `.ratchets/security.json`, commit it with the scripts and the table, and wire the script into the gate (`scripts/run_ratchets.py` runs it with the other stages).
5. Fix what `credential-from-url-query` and `outbound-http-without-safe-helper` report rather than baselining it: it is not automatic (see [safe remote control](#safe-remote-control)).
6. Fill the contract test: rename `tests/api/security/test_security_contract.py.template` to `test_security_contract.py`, fill each `FILL:` line, mark each control the app does not have `security-contract-exempt: <control>: <reason>`, and set `require_contract = true` in the same change. Until then every check run lists the contract as not filled, without failing.

Every `dest` in the repo's `[vendored]` table is excluded, so vendored code is checked once, where it is owned.

## Beyond the gate

Two scanners do not belong in a per-change gate and run beside it:

- **CodeQL code scanning** is free on public GitHub repos and covers the data-flow types best: SSRF and path traversal. Enable it in the repository's security settings; it reports in GitHub, not in this stage.
- **An OWASP ZAP baseline scan** of a running web app, once a week as a scheduled job, never per merge.

## Tests

`tests/ratchets/security/test_security_ratchet.py` in project-scaffolding: every custom rule against its positive and negative sample (run through Semgrep; the web app rules' samples are in `_web_rule_samples.py` beside it), each scanner's report parsed into the one keyed list, a key that survives a line move, a secret keyed and reported by location only, the exempt marker, the blocking rule end to end on a throwaway git repo (a baselined finding in an untouched file passes, a new finding in a touched file fails, a new Medium in an untouched file is listed, a new High fails; under `fail_on_listed` the listed one and one whose touch is unknown fail, an exempt hit passes either way), an unknown touched set and a missing tool as exit 3, the configuration errors, and the contract check (a template alone, a `FILL:` line, a missing control, a marker with no reason: reported and passing by default, exit 1 under `require_contract`; a filled or fully exempted contract passes). `tests/unit/security/` holds the helpers' tests (`safe_outbound` against a fake resolver and a loopback server, `webhook_replay` on a fake clock) and proves each contract check passes a safe implementation and fails an unsafe one.
