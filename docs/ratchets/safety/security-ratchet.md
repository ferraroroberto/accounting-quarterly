# Security ratchet

`scripts/security_ratchet.py` is a baseline-and-ratchet stage of the gate. It runs maintained open-source security scanners, reduces their reports to one finding list, compares that list with a committed baseline that may only shrink, and adds rules of its own for patterns no scanner ships. It works the same in a public GitHub repo, a private repo and a private GitLab project: nothing in it needs a hosted service, a paid feature or fleet tooling.

## Why

Security findings regrow however often an audit re-finds them, and each scanner reports in its own shape, with its own noise. A finding type a scanner already covers is never re-implemented here: the ratchet only runs the tools, keys their output so a line moving does not churn the baseline, and decides what blocks. Existing findings sit in the baseline and are burned down to zero in later changes, as with every other ratchet.

## The tools

Each tool runs only when it is listed in `tools`. A listed tool that is not installed, or that does not answer (a crash, no JSON, no network for the registry or the advisory database), is reported as `NOT RUN` and the stage exits 3: never a pass. The same holds for a file `ruff` or `semgrep` could not parse or finish: a syntax error, a rule that takes over 120 seconds on one file, a rule Semgrep gives up on halfway through a file, a file over the size limit. The scanner itself only warns, or says nothing, and scans on, so the stage names the file as `NOT READ` and exits 3. A file a rule gave up on is first read once more, by a single worker, because Semgrep's own limit there is a fraction of a second and a busy machine overruns it. Findings in the other files are still judged. Fix or split the file, or name that one file in `exclude` when the scanner cannot read it. A Semgrep that skipped a whole rule, or is too old to say what it left unfinished, is `NOT RUN`. A test file is out of scope for the code rules, so a broken one is ignored.

| Tool | What it finds | Install | Listed by default |
|---|---|---|---|
| `ruff` | the flake8-bandit codes the [static ratchet](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/ratchets/code/static-ratchet.md) leaves out (table below) | `pip install ruff` | yes |
| `semgrep` | Semgrep Community Edition: the registry packs in `semgrep_configs` plus the rules in `security_rules/` | `uv tool install semgrep` (or `pipx install semgrep`) | yes |
| `pip-audit` | known-vulnerable Python dependencies | `uv tool install pip-audit` (or `pipx`) | yes |
| `gitleaks` | secrets in tracked files and files not yet added | a release binary from the gitleaks project on `PATH` | yes |
| `osv-scanner` | advisories for any lockfile OSV reads (npm, Go, Cargo, Poetry...) | a release binary from the OSV project on `PATH` | no |
| `npm-audit` | `npm audit` over the root `package.json` | Node.js with `npm` | when the root holds a `package.json` |

`ruff` runs as a module of the interpreter that runs the ratchet, so it goes into the repo's own environment; it has no dependencies. Install `semgrep` and `pip-audit` as isolated tools on `PATH` instead: Semgrep pins shared libraries (`click`, `jsonschema`, `opentelemetry`, `peewee`), and installing it into an app's environment downgrades or replaces what the app runs on. The ratchet looks beside its interpreter first and then on `PATH`, so a repo that already has them in its environment keeps working. With no requirements file, pip-audit audits that interpreter's site-packages by path, never the tool's own environment. The binaries go wherever the machine keeps tools on `PATH`; the ratchet never downloads one. A repo that cannot have a tool on every machine that runs the gate leaves it out of `tools`, and the run says so on every check: `not listed in tools, not checked: gitleaks`.

**What each tool reads:**

- **ruff** checks the whole tree with the repo's own ruff configuration (excludes, `per-file-ignores`, `# noqa`).
- **semgrep** on a full run scans `.` (on a change, [the touched files](#what-a-run-reads)) with the files `.gitignore` and Semgrep's own default ignore list leave. That list skips `tests/`; a test file that holds a session or CSRF field is named to it, because saved pages are mostly kept there, and only `live-looking-fixture-token` counts in it. The registry packs are fetched on each run, so the scan needs network. One registry rule, `python.boto3.security.hardcoded-token.hardcoded-token`, is left out because it does not finish on ordinary files; `cloud-credential-literal` reads the same calls. A file over 2 MB that a rule would read is `NOT READ`.
- **semgrep, scripts inside a page.** Semgrep does not look into a script written in a Python string or in an HTML file, so the ratchet takes each `<script>` body out and gives it to the rules in `security_rules/` in a second scan. A finding, an unread script and an exemption all carry the name and line of the file that holds it. In an f-string a plain name stands in for each value; so it does for a `{{ value }}` in an HTML template. A script with a `src`, JSON, an import map and a template are left out. Not seen: a script put together from several strings, and the registry's rules on any of them. In a string written on one line, the line is the string's.
- **pip-audit** audits `requirements.txt` when it exists, else the running environment. A requirements file gives every machine the same answer; the environment would also hold the scanners' own packages, and differ from one machine to the next. `requirements = [...]` names other files, `requirements = []` audits the environment.
- **pip-audit** never gets the fleet's own two packages, `fleet-ratchets` and `fleet-helpers`, whichever way they are pinned: they are standard library only and bring no dependency, and one pin on a host the machine cannot reach would leave every other line unaudited. The stage prints them as `first-party, not audited`.
- **pip-audit** cannot look up a package that is not on the package index (one installed from a repository URL). The stage names each one and does not fail on it.
- **gitleaks** scans a temporary copy of the files `git ls-files --cached --others --exclude-standard` lists, so an ignored `.env` that holds real secrets by design is never read. A text file over 2 MB is `NOT READ`, one under `tests/` included; a picture or another binary file of that size is skipped. A listed file that cannot be copied is `NOT RUN`. It scans the working tree; [`--history`](#modes) reads the commits.
- **`.streamlit/config.toml`** files, at any depth, and **launchers** (`.py`, `.sh`, `.command`, `.bat`, `.cmd`, `.ps1` and their `.template` copies), for the flags that switch a protection off, are read by the ratchet itself on every run, whatever `tools` lists: no scanner reads them and nothing needs installing. The report calls the reader `streamlit-config`. A config file that is not valid TOML, or whose value only Streamlit can resolve (`env:NAME`, a switch that is not `true` or `false`), is `NOT READ` and exits 3.
- **Production Python files** are also read by the ratchet itself, as `path-flow`, for [a path that crosses a function](#a-path-in-another-function). One that does not parse is `NOT READ`.

## Coverage

| Finding type | CWE | Caught by |
|---|---|---|
| Auth exposure: fail-open auth, binding all interfaces | 306 | `S104` for the bind; `auth-fail-open`, `fail-closed-auth-on-wide-bind`, `streamlit-wildcard-address`, `streamlit-privileged-action-no-auth` |
| Access decided by a header or a name the caller writes | 348, 863 | `access-by-forwarded-address`, `issue-edit-owner-field-authorizes` |
| Web app access: socket routes, step-up for execution and credentials, paths named by a caller | 306, 288, 620, 73 | `ws-route-gate`, `bearer-tier-exec-route`, `credential-mgmt-step-up`, `path-route-local-only` |
| Cross-site requests and framing | 352, 942, 1021, 693, 1385 | `loopback-csrf`, `ws-origin-unchecked`, `streamlit-xsrf-off`, `streamlit-cors-off`, `streamlit-launcher-xsrf-off`, `streamlit-launcher-cors-off`, `security-headers`, `public-listener-headers` |
| Signatures and secret compares | 347, 208 | `hmac-empty-key`; the conventions ratchet's `secret-compare` |
| Secrets and personal data in code, logs or shared temp files | 200, 256, 532, 798 | gitleaks, `cloud-credential-literal`, `secret-in-log`, `raw-query-print-log-export`, `live-looking-fixture-token`, the vendored `safe_redact`, `S108`, the [personal data ratchet](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/ratchets/safety/personal-data-ratchet.md) |
| Exception text shown to somebody else | 209 | `exception-text-in-server-error`, the vendored `safe_redact` |
| Injection (SQL, shell, code) | 89, 78, 88, 470 | Semgrep registry, `sql-built-from-values`, `sql-variable-built-from-values`, `sql-script-content-executed`, `shell-command-from-data`, `asyncio-shell-command-from-data`, `remote-caller-process-action`, `dynamic-import-of-variable`; shell (`S602`) stays in the static ratchet |
| Cross-site scripting, unsafe links | 79, 1022 | Semgrep registry, `streamlit-unsafe-html`, `html-sink-escaped`, `html-built-from-unescaped-value`, `html-link-without-scheme-check`, `dom-link-without-scheme-check`, `blank-target-without-rel`, `dom-blank-target-without-rel`, the vendored `safe_markup` and `safe-link` |
| Path traversal, archives, recursive deletes | 22, 73 | `archive-extracted-without-helper`, `uploaded-filename-as-path`, `url-derived-filename-as-path`, `configured-ui-path-to-filesystem-sink`, `path-resolution-without-approved-root`, `cross-helper-path-flow`, `recursive-delete-of-request-path`, the vendored `safe_paths`; Semgrep taint rules (partial); CodeQL on public GitHub repos |
| TLS verification disabled | 295 | `S501`, `S323`, `tls-verify-off`, `node-tls-verify-off`, `browser-ignores-tls-errors`, `node-browser-ignores-tls-errors`, `http-client-patched-globally`, Semgrep registry |
| SSRF | 918 | `outbound-http-without-safe-helper`, `browser-opens-unchecked-url`, the vendored `safe_outbound`; Semgrep taint rules (partial); CodeQL on public GitHub repos |
| Reusable credentials in URLs (sockets, downloads, links) | 598 | `credential-from-url-query`, `credential-sent-in-url-query` |
| Webhook replay, socket ticket reuse | 294 | the vendored `webhook_replay`; the [contract tests](#contract-tests) (behaviour, not a pattern) |
| Unsafe deserialization | 502 | `S301`, `S302`, `S403`, `joblib-load-without-digest`, `cloudpickle-load`, `torch-load-without-weights-only`, `numpy-allow-pickle`, `model-trusts-remote-code` |
| Supply chain: vulnerable or unpinned dependencies, unchecked downloads, remote scripts without SRI | 494, 829, 1357, 1395 | `requirement-without-version`, `requirement-from-repository`, `download-without-digest`, `generated-remote-resource-integrity`, the vendored `safe_download`, pip-audit, osv-scanner, npm audit, the registry's `missing-integrity` HTML rule |
| AI model safety filters switched off | 1327 | `ai-safety-filter-off` |
| Model output that runs | 1426 | `model-reply-run-as-code`, `model-reply-in-subprocess`; the `approval` [contract test](#contract-tests) |
| AI prompt trust | 1427 | the `prompt` [contract test](#contract-tests); `untrusted-text-concatenated-in-model-prompt` sees the shape only |
| Configuration and dispatch | 20, 470 | `config-model-accepts-unknown-keys`, `getattr-dispatch-from-input` |
| Spreadsheet formula injection | 1236 | `csv-write-without-safe-export`, `frame-export-without-safe-export`, `worksheet-write-without-safe-export`, the vendored `safe_export` |
| Unbounded request body, upload, decompression, image decode | 770, 409, 400 | `request-body-read-without-limit`, `upload-read-without-limit`, `decompression-without-limit`, `unbounded-image-decode`, the vendored `safe_body`; the `body` [contract test](#contract-tests) |
| Number of jobs, running time | 770 | [runtime only](#ai-trust-and-resource-limit-rules); `login-process-unbounded` for a sign-in command |

### The category report

Every run prints one line per vulnerability category, so a repo sees what was looked for and not only what was found, and then the version of each scanner that ran.

| Category | Covers | Rule | Helper and contract test | Runtime only |
|---|---|---|---|---|
| `access` | authentication, authorization and exposure | yes | `ticket`; `webhook_replay` with `replay` | |
| `secrets` | secrets, personal and sensitive data | yes | helper `safe_redact` | |
| `injection` | SQL, shell and code injection | yes | | |
| `rendering` | cross-site scripting and unsafe rendering | yes | helpers `safe_markup`, `safe-link` | |
| `paths` | path, file and archive safety | yes | helper `safe_paths` | |
| `transport` | TLS, and credentials in URLs | yes | | |
| `ssrf` | server-side request forgery | yes | `safe_outbound` with `redirect` | |
| `deserialization` | unsafe deserialization | yes | | |
| `supply-chain` | dependency and download integrity | yes | helper `safe_download` | |
| `config` | configuration and validation hardening | yes | | |
| `ai-trust` | AI prompt and content trust | a reply that runs, a prompt that mixes in outside text | `prompt`, `approval` | |
| `resources` | resource exhaustion | size of a body, an upload, a decompression, an image | `safe_body` with `body` | [number of jobs, running time](#ai-trust-and-resource-limit-rules) |
| `formula` | spreadsheet formula injection | yes | helper `safe_export` | |

Every category is held by a rule, and where a pattern cannot decide, by a [contract test](#contract-tests). Only two bounds of `resources` are left to the running app.

| State on the line | Meaning |
|---|---|
| `N open, M baselined (...)` | read by the tools and rules in brackets; a zero means looked and found none |
| `NOT CHECKED` | no rule of this ratchet reads it, or the tool that does is not in `tools` |
| `NOT CONFIRMED` | a tool that reads it did not run or did not read every file |
| `does not apply: <reason>` | the repo says so in `not_applicable`; a finding in the category still counts and blocks |

A count covers the rules named on the line, never the whole category: a category with one rule is read by one rule. A registry finding is counted in the category of its CWE, or under `other` when that belongs to none. The static ratchet's own codes (`eval`, `shell=True`, unsafe YAML) are not counted.

### The ruff codes

| Code | What it catches | Severity |
|---|---|---|
| `S104` | binding every interface (`0.0.0.0`) | medium |
| `S108` | a fixed path in the shared temp folder, which another user can create first | medium |
| `S301` | `pickle` loads that run code from the bytes they read | high |
| `S302` | a `marshal` load, which trusts the bytes it reads | medium |
| `S323` | an unverified TLS context | high |
| `S403` | importing `pickle` (the load itself is `S301`) | low |
| `S501` | `verify=False` on an HTTP call | high |

The static ratchet leaves `S104` and `S608` out because of false hits: deliberate LAN binds and SQL built from placeholder lists. Here `S104` is kept and a deliberate bind behind real authentication carries a `security-exempt:` marker with its reason. `S608` is replaced by the sharper `sql-built-from-values` rule, which leaves placeholder joins and column lists alone. Code findings in test files (`tests/`, `test_*.py`, `*_test.py`, `conftest.py`) are not reported: running fixture input is a test's job. Secrets in test files are still reported.

### The custom rules

`scripts/security_rules/`, beside the script, holds the rules no scanner ships, one `<category>.yaml` per category that has one: the file a rule sits in is its category in the report. Each has a positive and a negative sample in the scaffold's tests, and every positive must match and every negative must not. The rules match code shapes, not data flow: each one names what it reads, and a hit it cannot see past is a reviewed `security-exempt:` reason.

| Rule | CWE | Catches | Severity |
|---|---|---|---|
| `auth-fail-open` | 306 | a function named for auth, login, verification, tokens or permissions that returns `True` from an exception handler | high |
| `streamlit-unsafe-html` | 79 | `st.markdown`, `st.write` or `st.caption` with `unsafe_allow_html=True` on a value that is neither a literal nor `html.escape(...)` | medium |
| `sql-built-from-values` | 89 | `execute`, `executemany`, `executescript` or `exec_driver_sql` on SQL built with an f-string, `+`, `%` or `.format` from a value; a `join(...)` of placeholders, a `quote_identifier(...)` call, `int(...)`, `len(...)` and a name such as `placeholders` or `cols` are left alone | high |
| `joblib-load-without-digest` | 502 | `joblib.load` in a function that never calls `hashlib` | medium |
| `ai-safety-filter-off` | 1327 | `HarmBlockThreshold.BLOCK_NONE` or `.OFF`, a `threshold` of `"BLOCK_NONE"` or `"OFF"`, `disable_safety_checker=True` | medium |
| `unbounded-image-decode` | 400 | `Image.MAX_IMAGE_PIXELS = None` or `0`, or the decompression-bomb warning silenced | medium |

#### TLS, browser and loader rules

These read Python, and the `node-*` rules and `browser-opens-unchecked-url` JavaScript and TypeScript. The self-signed certificate an app serves to its own PC is the usual justified TLS hit; anything that leaves the PC trusts the private CA instead.

| Rule | CWE | Catches | Fix | Severity |
|---|---|---|---|---|
| `tls-verify-off` | 295 | `.verify = False` on a `requests.Session` made in the same scope or a receiver named `*session`, `*http` or `*http_client`; `verify_mode = ssl.CERT_NONE`, `check_hostname = False` (a pair is one finding, on `verify_mode`), `cert_reqs` set to `CERT_NONE`, `ssl.CERT_NONE` kept in a name or an options dict for a later call; Python that sets `NODE_TLS_REJECT_UNAUTHORIZED` to `"0"` for a child process | load the private CA (`session.verify = "<ca file>"`, `load_verify_locations`) | high |
| `node-tls-verify-off` | 295 | `rejectUnauthorized: false`, `NODE_TLS_REJECT_UNAUTHORIZED` set to `0` | pass the CA in `ca` or `NODE_EXTRA_CA_CERTS` | high |
| `browser-ignores-tls-errors` | 295 | `ignore_https_errors=True` as an argument or in a dict; a computed value is left alone | trust the CA on the machine | medium |
| `node-browser-ignores-tls-errors` | 295 | `ignoreHTTPSErrors: true` | the same | medium |
| `http-client-patched-globally` | 295 | a method of `requests.Session`, `HTTPAdapter`, `httpx.Client`, `httpx.AsyncClient` or `aiohttp.ClientSession`, or a verb of `requests` or `httpx`, replaced by assignment or `setattr` | subclass the session, or mount an adapter on one | medium |
| `credential-sent-in-url-query` | 598 | a credential name (the list of `credential-from-url-query`) as a key of a `params=` dict, written in the call or bound just before it, or as `?name={value}` in an f-string; paging and CSRF tokens and literal values are left alone | send it in a header | medium |
| `browser-opens-unchecked-url` | 918 | `goto` on a `*page`, `*tab`, `*popup` or `*frame`, or `get` on a `*driver`, with a URL that is not a literal, an UPPER_CASE constant, a constant origin followed by `/`, a command-line argument (`args.url`), or a `.as_uri()` file | call `safe_outbound.check_url(url)` first in the same function | medium |
| `cloudpickle-load` | 502 | `cloudpickle.load`, `cloudpickle.loads` | store data, not objects | high |
| `torch-load-without-weights-only` | 502 | `torch.load` without a literal `weights_only=True` | pass it, or load safetensors | medium |
| `numpy-allow-pickle` | 502 | `np.load` (and the readers under it) with `allow_pickle=True` | save plain arrays | medium |
| `model-trusts-remote-code` | 502 | `trust_remote_code=True` as an argument or in a dict | use a natively supported model, or review its code and pin `revision=` | medium |

`check_url` covers the first address only: the browser follows redirects and resolves the name again by itself, so a page that must not reach the network behind the PC needs `safe_outbound.fetch`, or a browser with no route to it.

#### Exposure, injection and configuration rules

The first three read `.streamlit/config.toml` and the next two launchers; a `security-exempt:` reason goes in a comment there. The others read Python.

| Rule | CWE | Catches | Fix | Severity |
|---|---|---|---|---|
| `streamlit-xsrf-off` | 352 | `enableXsrfProtection = false` under `[server]` | remove the line | high |
| `streamlit-cors-off` | 942 | `enableCORS = false` | remove the line, or list the origins in `corsAllowedOrigins` | medium |
| `streamlit-wildcard-address` | 1327 | `address` set to `0.0.0.0`, `::` or `*` | `address = "127.0.0.1"`, or a sign-in in front and a reason | medium |
| `streamlit-launcher-xsrf-off` | 352 | `--server.enableXsrfProtection` set to `false` in a launcher, on one line or as items of an argument list; a comment line is left alone | remove the flag | high |
| `streamlit-launcher-cors-off` | 942 | `--server.enableCORS` set to `false`, the same way | remove the flag | medium |
| `access-by-forwarded-address` | 348 | the value of `X-Forwarded-For`, `X-Real-IP`, `Forwarded` or a similar header, compared with something, asked `is_loopback` or `is_private`, or passed to a function named for `loopback`, `local`, `private`, `trusted` or `allowed`; or an answer or a flag of trust (`return True`, `is_remote = ...`) decided by whether such a header is there. Logging it, or an answer that also checks the peer, is left alone | decide on `request.client.host`, and let the server rewrite it only for a named proxy | medium |
| `ws-origin-unchecked` | 1385 | `await ws.accept()` in a `@router.websocket` handler where no code names the origin (`origin`, `same_site`, `cross_site`) in the decorator, before it, or after it and before the first send or receive | refuse a handshake from another origin before `accept()`; a gate that already does so in another function is a reason | medium |
| `sql-variable-built-from-values` | 89 | the text `sql-built-from-values` reports, built in a variable (`=`, `+=`) and executed later in the same function, or sent to a cloud client's `query` or `query_and_wait`; a data frame's `query` and the same names are left alone, and so is an UPPER_CASE constant | bind the value, or quote the identifier | medium |
| `shell-command-from-data` | 78 | an argument list that gives `bash`, `sh`, `zsh`, `powershell`, `pwsh` (`-c`, `-Command`, `-EncodedCommand`) or `cmd` (`/c`, `/k`) a command that is not a constant; `shlex.join`, `shlex.quote` and `cmd /c str(<batch file>)` are left alone | start the program directly, or pass the data as arguments after a constant script | medium |
| `dynamic-import-of-variable` | 470 | `importlib.import_module` or `__import__` with a name that is not a constant, an entry of an UPPER_CASE table, checked with `in` first, or a module of the code's own package (`f"{__package__}.x"`); `importlib.util.spec_from_file_location` on a path not built from `__file__` or a constant, where the module is then run | look the name up in a fixed table, or build the path from `__file__` | medium |
| `asyncio-shell-command-from-data` | 78 | `asyncio.create_subprocess_shell` with a command that is not a constant | `asyncio.create_subprocess_exec` with an argument list | medium |
| `sql-script-content-executed` | 89 | SQL read from a file and executed; a file beside the code, or one an UPPER_CASE constant names, is left alone | a fixed table of script names, or a digest checked first | medium |
| `config-model-accepts-unknown-keys` | 20 | a class named `*Config`, `*Configuration` or `*Settings` directly on pydantic's `BaseModel` without `extra="forbid"`, or on `BaseSettings` with `extra` set to `allow` or `ignore` | `extra="forbid"` | medium |
| `getattr-dispatch-from-input` | 470 | `getattr(obj, name)` that is called, where the name comes from a request, a route parameter, `json.loads`, `input()`, `sys.argv` or parsed arguments; a name checked with `in` first, or behind a fixed prefix (`f"handle_{name}"`), is left alone | look the name up in a fixed table | medium |

An `address` that is not set is not reported, although Streamlit then listens on every interface; the address given as a command-line flag, and any of these settings in a flag built at run time, a `STREAMLIT_*` variable or the user's own config file, are not seen. The rules follow a value inside one function only: an address, a statement or a name that a helper returns is not followed.

#### Caller and approval rules

These read Python. They ask who caused an action, and accept a guard by its name: a name before the action such as `require_owner`, `require_login`, `require_approval`, `is_logged_in`, `current_user` or `step_up`. The last one is about a caller who waits for ever.

| Rule | CWE | Catches | Fix | A justified hit | Severity |
|---|---|---|---|---|---|
| `streamlit-privileged-action-no-auth` | 306 | an `st.button` or `st.form_submit_button` whose label names a change (save, delete, publish, or the whole word run, create, update or process, unless the label says preview or dry run) with no guard before it; a function that creates, edits or deletes an issue record the same way, where an edit-mode switch or a read-only setting is no guard | the app's own guard, by name, before the button or the change | the app listens on this PC only, everyone who opens the page may do it, or the caller of the function is gated: name it | medium |
| `issue-edit-owner-field-authorizes` | 863 | a comparison, inside an `if`, of a name typed on the page or sent in a request as owner, editor, author, assignee or approver, or of what an edit-mode getter returns (`get_edit_mode()`, `edit_mode()`, `editing_mode()`); a getter under another name is not seen | the identity of the signed-in session | none expected | high |
| `remote-caller-process-action` | 88 | a value of a request or a page field as a program, one of its arguments or a shell command | an entry of a fixed table | an argument after `--` that no option can be | medium |
| `login-process-unbounded` | 400 | a sign-in or credential command (`gcloud auth ...`, `aws sso login`, `docker login`, `gh auth login`...) run with no `timeout=` | pass `timeout=` | none expected | medium |

#### Path, download and export rules

These read Python, and the two `requirement-*` rules every `requirements*.txt` and `requirements*.in` (and the files of a `requirements/` folder). Each names the helper of [safe files](#safe-files) that fixes it. All are Medium.

| Rule | CWE | Catches | Fix | A justified hit |
|---|---|---|---|---|
| `archive-extracted-without-helper` | 22 | `.extractall(...)` and `shutil.unpack_archive(...)`, with or without a tar `filter`; pandas' `.str.extractall` is left alone | `extract_archive(source, root)` | file modes must be kept and the archive is the app's own |
| `uploaded-filename-as-path` | 22 | the name a client sent (`.filename` of an `UploadFile` parameter or of a name such as `*file`, `upload*`, `attachment*`; a mail part's `get_filename()`; `.name` of a `st.file_uploader` result) passed to `Path`, `open`, `os.path.join`, `/`, `joinpath` or `.save`; `path_inside`, `secure_filename`, `os.path.basename` and the `.name`, `.stem` or `.suffix` of a `Path` are left alone | `path_inside(root, name)`, or a name the app makes | the name is checked against a fixed list first |
| `recursive-delete-of-request-path` | 73 | `shutil.rmtree` or `os.removedirs` on a value from a route parameter or the request, not through `path_inside`, not an entry of an UPPER_CASE table and not checked with `not in ...: raise` first; no other recursive delete is reported | `shutil.rmtree(path_inside(root, name))` | a function of the app resolves the name to a folder it owns |
| `url-derived-filename-as-path` | 22 | the last part of a URL (`url.split("/")[-1]`, the `path` of `urlparse`) used as a file name | `safe_filename(value)`, or a name the app makes | the name is checked against a fixed list first |
| `configured-ui-path-to-filesystem-sink` | 73 | a path from a page field or from a setting whose key or attribute names a path (`config["output_dir"]`, `settings.reports.export_dir`), created, written, moved or deleted; `path_inside` clears it | `path_inside(root, value)` | the owner's own setting names the folder and no other person can change it |
| `path-resolution-without-approved-root` | 22 | the same value, a setting's attribute aside, joined to a folder or resolved, with neither `path_inside` nor an `if ... .is_relative_to(...)` on it; a value both rules read is one finding of the first | `path_inside(root, value)` | the same |
| `requirement-without-version` | 1357 | a package named with no version; `>=` counts as a version, since the file's own policy decides between a pin and a lower bound | `==`, or `>=` where the file does that | none expected |
| `requirement-from-repository` | 829 | `git+`, `hg+`, `svn+` or `bzr+` and a repository's `/archive/`, `/zipball/` or `/tarball/`, unless the line holds a full 40-character commit hash; a release file (a wheel URL) is left alone | a published version, or the commit hash | none expected |
| `download-without-digest` | 494 | `urlretrieve`, and the answer of `requests`, `httpx`, `urlopen`, a `*session` or `*http_client`, `safe_outbound.fetch` or `pooled_request` written to a file when the URL names a program, archive or model (by extension, `/releases/`, `installer`, `weights`, `*_url` names such as `model_url`) or the function is named `download`, `download_file` or `install_*`, in a function that calls neither `hashlib` nor anything named for a digest | `download_verified(url, dest, sha256=...)`, or `require_sha256(path, ...)` after another program's fetch | the publisher signs the file and the code checks the signature |
| `generated-remote-resource-integrity` | 829 | Python or script code, or a script in a page, that writes a `<script>` or `<link>` tag for another site, or sets `.src` of a script to one, with no `integrity` within two lines; a frame or an image cannot carry one and is left alone | a local copy, or `integrity` with `crossorigin` | a script its publisher changes without notice |
| `csv-write-without-safe-export` | 1236 | `csv.writer`, `csv.DictWriter` | `safe_csv_writer`, `safe_dict_writer` | only programs read the file |
| `frame-export-without-safe-export` | 1236 | `to_csv`, `to_excel`, `write_csv`, `write_excel` on anything but `safe_frame(...)` or a name just bound to it | `safe_frame(frame).to_csv(...)` | only programs read the file |
| `worksheet-write-without-safe-export` | 1236 | `append`, `cell(...)`, `write`, `write_row`, `write_column` or an assignment to a cell, on a sheet taken from a workbook in the same scope, typed as a `*Worksheet` or named `ws`, `*sheet` or `*worksheet`; a literal, an empty row, `int(...)`, `len(...)`, an f-string that starts with a letter or a digit, `safe_cell(...)` and `safe_row(...)` are left alone | `safe_cell(value)`, `safe_row(row)` | a formula the code builds from its own numbers |

A download whose request sits in one function and whose write sits in another, a single member taken out of an archive (`.extract`, `.open`), a requirement written in `pyproject.toml`, a program fetched by a shell command and an export from JavaScript are not read. The two path rules start from a page field or a setting only: a function parameter that happens to be a path is not a source.

##### A path in another function

`cross-helper-path-flow` (CWE-73, Medium) is the one rule a reader of our own holds, because Semgrep's free version stops at the end of a function. It reports the line of the file operation when the path got there from another function: through a parameter, a return value, or a callback given to `Thread`, `Process`, `submit`, `to_thread` or `run_in_executor`. Inside one function the rules above report it.

| Source | Counts where the path is |
|---|---|
| a page field (`text_input`, `text_area`) | read, created, written, renamed, moved, copied to or deleted |
| a setting whose name says path (`settings.reports.export_dir`, `config["tmp_dir"]`) | created, written, renamed, moved, copied to or deleted |

What a settings loader returns (`load_settings()`, `get_config()`, `read_options()`...) crossed that function, so its path entries count in the function that calls it too, under any variable name. A value stored under a path key of a config object (`config["old_dir"] = st.text_input(...)`) marks the object: a helper that gets it is read at every entry whose name says path, not only the one that was set.

`path_inside` clears it, in the caller or in the helper, and so do `safe_filename`, `basename` and a path's `.name` or `.suffix`. A justified hit is a folder only the owner can set, marked `security-exempt: <reason>` on the line of the operation.

Not seen, so a clean result says nothing about them: a setting that is only read, a loader under another name, a value kept on an object's attribute or in any other container (a dict literal, a list), a variable a nested function takes from the one around it, and a function chosen at run time.

#### Redaction and escaping rules

These read Python, or the page's scripts and HTML as the row says. Each names the helper of [safe text](#safe-text) that fixes it. All are Medium but `cloud-credential-literal`, which is High.

| Rule | CWE | Catches | Fix | A justified hit |
|---|---|---|---|---|
| `cloud-credential-literal` | 798 | an AWS access key, secret key or session token given to any call as a literal, or through a name that holds one; an empty value and one that says it is made up (`synthetic`, `placeholder`, `testing`...) are left alone | the client's own credential chain, and a new key at the provider | none expected |
| `secret-in-log` | 532 | a value named for a credential (`password`, `secret`, `*_token`, `api_key`, an entry or environment variable of such a name), or text built from one in the same function, passed to a call on `log`, `logger` or `logging`; so is the result of a function that puts one in (`append_auth_token(url, token)`), and a model's whole reply (`raw_response`, `llm_output`...), whose length, model, usage and status are left alone. Its length, a comparison, a few characters of it, or what another function makes of it are left alone; `redact(token)` is not, because it cannot tell a bare password from a word | leave it out, or `masked(token)` | the name says token and the value is none (a camera preset, a file path) |
| `exception-text-in-server-error` | 209 | the text of a caught exception, or `traceback.format_exc()`, in a 5xx answer: `HTTPException`, a `*Response`, `abort`, Flask's `return body, 500`, or an exception handler; returned as the `error`, `detail`, `message`, `exception` or `traceback` of a dict, or alone; or shown on a page by `st.error`, `st.write` and the like. A 4xx answer is never reported, nor the exception's type name, its error number or `strerror` | `error_reply(exc, "what failed", logger)`, or at least `redact(exc)` | the app raised the exception itself, with text written for the caller |
| `raw-query-print-log-export` | 532 | the text of an SQL statement printed, logged, shown on a page or written to a file; a name `query` counts only where the function executes it | the query's name and its row count | the statement is a constant |
| `live-looking-fixture-token` | 798 | a session or CSRF token of 24 characters or more, with a digit or mixed case, in saved markup, a sample or code, under `tests/` too, unless the value itself says it is made up (`synthetic`, `placeholder`, `redacted`...) | `SYNTHETIC-...` | none expected |
| `html-built-from-unescaped-value` | 79 | `HTMLResponse`, a response with `media_type="text/html"`, `Markup` or an HTML mail body (`MIMEText(..., "html")`, `subtype="html"`) on text that holds a name, an attribute or an entry as it is. A call, an UPPER_CASE constant, a name ending in `html`, `markup` or `svg`, and a name set by a call or a literal in the function are left alone; so is a whole page passed as one variable | `escape_html(value)`, or a Jinja template | the value is a number, or markup the code made |
| `html-link-without-scheme-check` | 79 | `<a href="{url}">` in a Python or script string whose target is a value, escaped or not; an address that starts with a literal is left alone | `safe_url(url)`; in a script `esc(safeUrl(url))` | the address comes from the app's own table |
| `dom-link-without-scheme-check` | 79 | a script that sets `el.href`, or the `href` attribute, to a name or a property; a call, a literal start, an object URL made in the function and a stylesheet `link` are left alone | `safeUrl(url)` | the same |
| `blank-target-without-rel` | 1022 | an `<a>`, `<area>` or `<form>` tag with `target="_blank"` and neither `noopener` nor `noreferrer` in its `rel`, in HTML, templates, scripts and Python strings. `noopener` alone passes: it cuts the opened page off from this one, and `noreferrer` adds only that the page does not learn where the reader came from | `rel="noopener noreferrer"` | the opened page is the app's own and needs its opener |
| `dom-blank-target-without-rel` | 1022 | a script that sets `el.target = '_blank'` and does not set such a `rel` on the same element in the function | the same | the same |

`print`, a log line written by another library, an exception that a function of the app turns into text, `window.open`, a link in a Markdown string and a tag split over several concatenated strings are not read.

#### AI trust and resource limit rules

These read Python. The two `model-reply-*` rules follow a reply inside one function, from the call that returns it (`messages.create`, `completions.create`, `responses.create`, `generate_content`, or a function named like `ask_model` or `call_llm`) through variables, f-strings and `json.loads`. The three size rules accept a limit by name: code before the read, or the route's decorator, that names `content-length` or something like `MAX_BODY_BYTES`, `max_size` or `limit_body`. A comparison after the read does not count, since the memory is already spent.

| Rule | CWE | Catches | Fix | A justified hit | Severity |
|---|---|---|---|---|---|
| `model-reply-run-as-code` | 1426 | a model's reply in `eval`, `exec`, `compile`, `os.system`, `os.popen`, a `shell=True` or `create_subprocess_shell` command, or the text of an `execute`; a bound SQL value, an entry of an UPPER_CASE table and a reply checked with `in` first are left alone | let the reply choose an entry of a fixed table; bind values | a sandbox built to run the model's code | high |
| `model-reply-in-subprocess` | 1426 | a model's reply as a program or an argument of `subprocess` or `create_subprocess_exec`; `input=` and a number are left alone | a fixed table, or standard input | one argument of a fixed program that cannot be read as an option (after `--`) | medium |
| `untrusted-text-concatenated-in-model-prompt` | 1427 | a transcript, a page, a document, a mail body or a parameter named `text` joined into the string that goes to a model as prompt, instructions or content; its length, and the text alone between two marks, are left alone | the instructions in the system field, the text as its own message | the prompt goes to no model with tools and its answer is only read | medium |
| `request-body-read-without-limit` | 770 | `await request.body()`, `.json()` or `.form()`, and `self.rfile.read(...)` with a length the caller wrote | `limited_body` or `limited_json` from the vendored `safe_body`; for a form, refuse a larger `Content-Length` with 413 first | a layer in front of every route already refuses the size: name it | medium |
| `upload-read-without-limit` | 770 | `await file.read()`, `file.file.read()` or `shutil.copyfileobj(file.file, ...)` on an `UploadFile` parameter or a name such as `upload` or `attachment` | `limited_upload` from the vendored `safe_body` | the same | medium |
| `decompression-without-limit` | 409 | one-shot `decompress` of `gzip`, `zlib`, `bz2` or `lzma`, a decompressor object called with no largest size, `.read()` on a `gzip` file, and a zip member read with no look at its `file_size` | pass a largest size and refuse the data when some is left over, or `extract_archive` for a whole archive | the app wrote the data itself | medium |

A reply that a helper returns under another name, a tool call a framework dispatches, a body FastAPI parses into a model or a `Body(...)` parameter, Flask's request object, and a `zstandard` or `brotli` stream are not read. The `body` [contract check](#contract-tests) covers the parsed body.

**A body limit is set where the body is read.** One layer in front of every route is a fair design, but these rules do not accept it by its name: a layer named in the file may not be registered, or may not cover the route. An app that has one gives it as the `security-exempt:` reason; any other app reads the body through [`safe_body`](#limited-bodies), which clears every route that calls it.

**Runtime only.** Two bounds of the resources category have no rule and no contract check:

- **How many jobs run at once.** The number exists only while the app runs: it depends on how many callers arrive together, and the bound may be a named pool, a semaphore, a queue or the server's own setting. A rule would see a pool being made, never whether every path goes through it. The app sets it and its soak test measures it ([long-lived-process-conventions.md](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/processes/long-lived-process-conventions.md)).
- **How long a job may run.** A time limit is written in many ways (`timeout=`, a watchdog, a cancelled task), some jobs are meant to run for hours, and the right limit is known only from measured runs. A rule would flag every long job; a contract check would have to wait the limit out.

#### Web app rules

These read FastAPI and Starlette code (`@router.post(...)`, `@router.websocket(...)`, `FastAPI(...)`) and, for `html-sink-escaped`, JavaScript and TypeScript, inline scripts included. A rule that looks for a guard accepts it by name, so it reads the same in every app. All are Medium: a new hit fails in a file the change touches and is listed elsewhere.

| Rule | CWE | Catches | Fix | A justified hit |
|---|---|---|---|---|
| `fail-closed-auth-on-wide-bind` | 306 | `if not <token or password>:` (or `== ""`) that returns `True` or `await call_next(...)` with no narrower check inside: an empty credential admits everyone | admit only this PC while the credential is empty, or mint one at startup | the app never binds beyond loopback |
| `path-route-local-only` | 73 | a route that passes a request value to `Path`, `open`, `os.startfile`, `os.listdir`, `os.scandir` or `shutil` (not `copyfileobj`, which takes open files), with no `require_local` in its decorator or before the call; a value inside `path_inside(...)`, or of which only the `Path(...).name` or `.suffix` is used, is left alone | call `require_local` first, so only this PC names a path | the value is checked against a fixed folder or table before it reaches the call |
| `public-listener-headers` | 693 | a file that sets `X-Frame-Options` or a CSP `frame-ancestors` and does not also name `X-Content-Type-Options` and `Referrer-Policy` | send all three from the one header layer | the other two are set by a layer in another file |
| `html-sink-escaped` | 79 | a value that is not `esc(...)`, a call, a number or a literal, in a template literal or a `+` concatenation, or alone, that goes into `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, `setHTMLUnsafe` or a library's `.html()`; alone, a name ending in `html`, `markup` or `svg`, or one the code set to its own markup, is left alone | wrap the value in `esc(...)`, or set `textContent` | the value is markup the code built from constants |
| `bearer-tier-exec-route` | 288 | a `post`, `put` or `patch` route that reads a field that later runs: `script_body`, `script_path`, `command`, `cmd`, `argv`, `executable`, a `*permission_mode`, `*skip_permissions`, `*scan_root` or `*_roots`, with no step-up named before it (a name holding `passkey`, `step_up` or `reauth`, or `require_local`) | require the step-up on the route | the route is step-up gated by a central guard table: name the table |
| `credential-mgmt-step-up` | 620 | a `post`, `put`, `patch` or `delete` route whose path names a password, tokens, a delegate, an API key or credentials, with no step-up (`current_password`, `verify_password`, a `passkey` or `step_up` name, `require_local`) in the decorator or handler | check the current password or a passkey first | the route only signs in, or is gated centrally |
| `hmac-empty-key` | 347 | `hmac.new(key, ...)` or `hmac.digest(key, ...)` with no `if not key:` (or `if not secret:` before `secret.encode()`) guard around it | refuse an empty key before signing or checking | the key is a constant the module defines |
| `ws-route-gate` | 306 | `await ws.accept()` in a `@router.websocket` handler with no call whose name holds `gate`, `auth`, `credential`, `verify`, `authorize` or `require`, either before it or after it and before the first send or receive (accepting first lets the browser read the close reason) | call the app's socket gate before `accept()` | a pure-ASGI middleware gates every socket before the route runs |
| `loopback-csrf` | 352 | a branch that admits by this PC's address (`loopback`, `is_local`, `client.host`, `127.0.0.1`...) with `return True` or `call_next`, and no origin check (`Origin`, `Sec-Fetch-Site`, a `cross_site` or `another_site` name) earlier in the function; an `is_*` address test itself is not reported | refuse unsafe methods and socket handshakes from another site before admitting by address | the branch admits reads only |
| `credential-from-url-query` | 598 | a credential (`*token`, `*password`, `*secret`, `api_key`, `key`, `auth*`, `bearer`, `credential(s)`, `sig`, `signature`) read from `query_params`, Flask's `args` or `parse_qs`, from a name bound to one of those in the same function, or from a name that says it holds the query mapping (`query_params`, `query_args`, `query_dict`, `qparams`, `qs`, `query`) such as a parameter the request's query was passed in as, a FastAPI parameter declared with `Query(...)`, or a plain parameter of a `@router.websocket` route, which FastAPI fills from the query string; reported once, on the parameter | send it in a header or a cookie; a socket presents a single-use ticket (`ticket` is not reported) | the value is not a credential, or the link is single-use and short-lived |
| `outbound-http-without-safe-helper` | 918 | `requests.get/post/put/patch/delete/head/options`, the same on `httpx`, `requests.request`, `httpx.request`, `httpx.stream`, `urllib.request.urlopen`, `urlopen`, `aiohttp.request` or the vendored `pooled_request` on a URL that is not a string literal or an UPPER_CASE module constant, and the same verbs, `request` and `stream` on a `requests.Session`, `httpx.Client` / `AsyncClient` or `aiohttp.ClientSession` made in the same scope or a `with` block, a parameter typed as one, or a receiver named `*session` / `*http_client`; a client with any other name is not read | `safe_outbound.fetch(url)`, with `allow_loopback=True` only for a sibling service on this PC | a destination the owner configured (a loopback sibling, a LAN device, a fixed API host), never one a request or a payload names |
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

## Contract tests

A rule sees the shape, not the behaviour: whether a redirect is refused, a ticket refused the second time, an action held until somebody says yes. `tests/api/security/_security_contract.py` holds one check per control, and `tests/api/security/test_security_contract.py.template` calls them.

| Control | Check | What it proves | Blocks under |
|---|---|---|---|
| `redirect` | `assert_redirect_to_metadata_refused` | a URL that redirects to the cloud metadata address is refused, with the app's own error: one as broad as `OSError` or `Exception` is not accepted, so a timeout cannot pass as a refusal | `require_contract` |
| `replay` | `assert_replayed_delivery_refused` | a signed webhook delivery is accepted once | `require_contract` |
| `ticket` | `assert_ticket_single_use` | a socket ticket opens one connection | `require_contract` |
| `prompt` | `assert_untrusted_content_kept_apart` | text from outside is in the model request but not in its instructions, which stay the same whatever the text says | `require_controls` |
| `approval` | `assert_action_waits_for_approval` | an action a model asked for does not run before a person approves it, and one yes covers one action | `require_controls` |
| `body` | `assert_oversized_body_refused` | a body over the app's limit gets a 413, both with a declared length and streamed without one | `require_controls` |

Rename the template to `test_security_contract.py`, fill each `FILL:` line with the app's own code path, and delete a test only for a control the app does not have, leaving in its place `security-contract-exempt: <control>: <reason>` (for example `# security-contract-exempt: replay: the app serves no webhook route`, or a pointer to the test file that proves it elsewhere).

The `prompt` check proves where the text goes, not that the model obeys only the instructions: no test proves that, which is why the `approval` check exists.

**The ratchet checks the fill.** On every check run the stage reads `tests/api/security/test_security_contract.py` and reports it as not filled when it is missing (only the template is there), when a `# FILL:` comment or a `"FILL: ..."` placeholder is left, or when a control neither calls its check nor carries the marker with a reason. A marker with no reason, or naming another control, exempts nothing. Prose in the docstring does not count: the marker is what a reviewer and the stage both read. It sees that each control is called or exempted, not that the call drives the app's own code: that is the review's job, and the test's own run proves the behaviour.

- **Neither key set** (the default): each gap is printed under `contract test NOT FILLED (reported, not blocking ...)` and the stage still passes. This is where every adopter starts, so turning the check on changes no gate.
- **`require_contract = true`**: a gap in `redirect`, `replay` or `ticket`, or in the file itself (missing, unreadable, a `FILL:` line, a bad marker), is `BLOCKING` and the stage exits 1. The other controls stay reported, so a repo that filled the contract before they existed still passes. Set it in the same change that fills the contract, so a later change cannot empty it again.
- **`require_controls = ["prompt", "approval", "body"]`**: the controls it names block as well, with or without `require_contract`. A control added to this contract later always starts as reported. The scaffold sets both keys.

## Safe files

Three helpers hold what the path, download and export rules send code to. Each refuses with its own error and has no dependency beyond the standard library.

| Helper | What it does |
|---|---|
| `src/safe_files/safe_paths.py` | `path_inside(root, name)` returns the resolved path of a name somebody else chose, and raises `PathRefused` for `../`, an absolute path, a drive letter, a Windows device name, a link that leads out, or the root itself. `safe_filename(value)` makes one plain file name from the last part of a URL, a path or a title: percent escapes are decoded once, only letters, digits, `_`, `-` and `.` stay, and `file` stands in for `..`, a device name or nothing. `extract_archive(archive, root)` unpacks a zip or tar file through it: every member is checked before the first is written, links and devices are refused, and the number of members and the unpacked size are capped. |
| `src/safe_files/safe_download.py` | `download_verified(url, dest, sha256=...)` fetches through `safe_outbound` and writes the file only when its digest matches; `require_sha256(path, sha256)` checks a file another program fetched. The digest is a constant beside the URL, never read from the same server. |
| `src/safe_files/safe_export.py` | `safe_csv_writer`, `safe_dict_writer`, `safe_row`, `safe_cell` and `safe_frame` put an apostrophe in front of text that starts a formula (`=`, `+`, `-`, `@`, a control character); numbers, booleans and dates stay typed. The apostrophe is part of the value, so they are for files a person opens. |

`path_inside` checks and the caller then uses the path, so the root must be a folder only the app writes.

## Safe text

Two helpers hold what the redaction and escaping rules send code to, and a third is their browser half. The Python ones have no dependency beyond the standard library.

| Helper | What it does |
|---|---|
| `src/safe_files/safe_redact.py` | `redact(text)` takes out what it can recognise: a value after a credential name, authorization and cookie headers, a password or key in a URL, known token shapes, private keys, mail addresses, home folders. `masked(secret)` says only whether a credential is set. `redact_data(value)` does an export: credential-named fields are emptied, every text redacted. `error_reply(exc, message, logger)` logs the redacted traceback under a reference and returns the message with that reference for the caller. `RedactingFilter`, added to a log handler, redacts everything it writes. |
| `src/safe_files/safe_markup.py` | `escape_html(value)` for text and attributes; `safe_url(url)` for a link target, which becomes `#` unless it is `http`, `https`, `mailto`, `tel` or relative; `external_link(url, text)` for a link that opens a new tab, with its `rel`. A Jinja template does not escape their result again. |
| `app/webapp/static/_vendored/data/safe-link/` | `esc(value)` and `safeUrl(value)` for a page script. |

`redact` recognises shapes, so it lowers the harm of a leak and never proves there is none: a secret in plain prose passes it.

## Limited bodies

`src/safe_files/safe_body.py` is the fix the two size rules name. Each function takes the limit as an argument, because sizes differ per route, and answers 413 above it, whether or not the caller declared a length.

A body read this way stays on the request, so it can be read again: a later `body()`, `json()` or limited read gets the same bytes, and a smaller limit still refuses.

| Function | Use it for |
|---|---|
| `await limited_body(request, max_bytes)` | the raw body, instead of `request.body()` |
| `await limited_json(request, max_bytes)` | a JSON body, instead of `request.json()`; `ValueError` when it is not JSON. Catch that, not `Exception`, which would swallow the 413 |
| `await limited_upload(file, max_bytes)` | an `UploadFile`, instead of `file.read()` |

`limited_upload` bounds the memory, not the disk: the framework has already written the upload to a temporary file when the route starts. A form has no helper: compare its `Content-Length` with a limit before `request.form()`.

## What a run reads

A run on a change reads what the change can have broken, so it stays blocking without costing minutes:

| Reader | On a change | Full run |
|---|---|---|
| gitleaks, ruff, `streamlit-config`, `path-flow` | the whole tree | the whole tree |
| semgrep | the files the change touches (the diff from the merge base with `base_ref`, plus files not yet added) | the whole tree |
| pip-audit, osv-scanner, npm audit | only when the change touches a dependency file (a requirements, lock or package manifest) | always |

The run says `CHANGED FILES` and names what it did not start, which is not a pass of it. It reads everything under `--full`, `--init` and `--update-baseline`, under `FLEET_SECURITY_SCAN=full`, in the [weekly tier](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/ratchets/general/ratchet-catalog.md#tiers), and when git cannot name the touched files. The release step sets `FLEET_SECURITY_SCAN=full`, because an adopter's release worktree touches nothing.

**The daily scan** covers the rest: an advisory published overnight, a registry or rule update, a finding in a file nobody touches. `update_bot/weekly_sweep.py --daily`, run by a scheduled job, scans each repo's base branch in a detached worktree with `FLEET_SECURITY_SCAN=daily`, which reads everything and fails on every new finding, listed ones included. A repo with a red or unconfirmed scan gets one open issue, `Daily security scan is red`, assigned to the person running the job; a later run comments only when the state differs. A repo that no daily job covers sets `FLEET_SECURITY_SCAN=full` in its gate, or it has no full scan.

## Restricted networks

A scanner that cannot reach what it reads is `NOT RUN` and the stage exits 3. On a machine with limited routes:

- **pip-audit** resolves the requirements against `index_url`, an index the machine can reach; empty, it uses the machine's own pip configuration. It still asks the public advisory database, and with no route to that the result is not confirmed.
- **Semgrep** downloads the packs named in `semgrep_configs`. `semgrep_configs = []` declares that only the rules in `security_rules/` run. The stage then prints `reduced scope declared` on every run, so a pass is not read as the full scan.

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

The trade-off: a strict repo can turn red on an unrelated change. A registry pack update, an advisory published overnight or a new custom rule in `security_rules/` lands a finding in a file nobody touched, and every change fails until that finding is fixed, carries `security-exempt: <reason>`, or (reviewed) is baselined with `--update-baseline --allow-additions`. Turn it on only where someone fixes such a finding the day it appears; a repo that cannot keeps the default and reads the `listed, not blocking` section instead.

Every exit 1 prints a `security ratchet: FAIL (security baseline)` line naming why, so a gate log tells a security failure apart from any other stage's. The scanners and their rules are never pinned, and a rule a scanner, the registry or `security_rules/` adds is never warn-first: unlike the other ratchets' new rules ([ratchets-package.md](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/ratchets/general/ratchets-package.md)), it is judged like any new finding at once.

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
| `1` | `FAIL (security baseline)`: a blocking new finding, any new finding under `fail_on_listed = true` (`BLOCKING (fail_on_listed)`), an unfilled contract test under `require_contract = true` or `require_controls`, the baseline file is missing, `--update-baseline` refused new findings, or `--history` found a secret | fails |
| `2` | A configuration, baseline or argument error | fails |
| `3` | Not confirmed: a listed tool was not run or did not read a file in scope, a new finding could not be judged (never under `fail_on_listed`, where it is exit 1), or `--history` could not read every commit | fails |

## The baseline file

`.ratchets/security.json`: `{"version": 1, "entries": [{"key": ..., "file": ...}, ...]}`, sorted, one entry per line. Entries of a tool not listed in `tools` are kept untouched on `--update-baseline`.

## Modes

- `python scripts/security_ratchet.py`: the check the gate runs, [scoped to the change](#what-a-run-reads).
- `--full`: the same check over every file and every advisory database.
- `--init`: write the first baseline; never overwrites one, and writes nothing while a listed tool did not run.
- `--update-baseline`: drop entries that are gone; refuses (exit 1) while a new finding exists, and writes nothing while a listed tool did not run.
- `--update-baseline --allow-additions`: also add new findings, which shows in review.
- `--history [<revisions>]`: run by hand, for example before a repo is published. gitleaks reads every commit of the revisions (default: all of `HEAD`'s; `main..HEAD` for a branch) and each possible secret is printed as commit, file and rule, never the value. It exits 1 when it finds one, whatever the baseline says, and 3 on a shallow clone or a revision git cannot read. Replace a found secret at its provider first: a rewritten history does not recall the copies already fetched. The personal data ratchet has [the same mode](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/ratchets/safety/personal-data-ratchet.md#modes).

## Adopting it (opt-in per repo)

1. Run this scaffold's `scripts/tools/adopt_ratchets.py <repo> --ratchets security`, or copy by hand: `scripts/security_ratchet.py`, the folder `scripts/security_rules/` and `scripts/ratchet_baseline.py` into the repo's `scripts/`, this page to `docs/ratchets/safety/security-ratchet.md`, and the [safe remote control](#safe-remote-control) files to the same paths: `src/safe_outbound.py`, `src/webhook_replay.py`, the five files of `src/safe_files/`, `tests/api/security/_security_contract.py` and `tests/api/security/test_security_contract.py.template`, each with its `[vendored]` line. These paths are the same in every repo shape: every shape in [repo-layout.md](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/repo-standards/repo-layout.md#extra-roots) lists `src/` and `tests/` among its root folders, so no adopter picks a destination, declares either folder in `extra_roots` or grows its structure baseline for them.
2. Install the tools you will list: `pip install ruff` into the repo's environment, `uv tool install semgrep` and `uv tool install pip-audit` (or `pipx`) on `PATH`, and gitleaks on `PATH`.
3. Add the table to `.fleet.toml`:

   ```toml
   [security_ratchet]
   enabled         = true
   tools           = ["ruff", "semgrep", "pip-audit", "gitleaks"]   # the default
   semgrep_configs = ["p/python", "r/html.security.audit.missing-integrity.missing-integrity"]   # the default
   # ruff_rules    = ["S104", "S108", "S301", "S302", "S323", "S403", "S501"]   # the default
   # requirements  = ["requirements.txt"]   # the default when it exists; [] audits the environment
   # index_url     = "https://<host>/simple"   # the index pip-audit resolves against; no credential in it
   # severity      = { S104 = "high" }
   # exclude       = ["legacy/**"]
   # base_ref      = "origin/main"           # the default
   # require_contract = true                 # once the contract test is filled: an unfilled one fails
   # require_controls = ["prompt", "approval", "body"]   # the contract controls the key above leaves reported
   # fail_on_listed = true                   # once the repo is at zero: a listed finding fails too
   # not_applicable = { formula = "exports no spreadsheet" }   # a category this repo does not have, and why
   ```

4. Run `python scripts/security_ratchet.py --init`, review `.ratchets/security.json`, commit it with the scripts and the table, and wire the script into the gate (`scripts/run_ratchets.py` runs it with the other stages).
5. Fix what `credential-from-url-query` and `outbound-http-without-safe-helper` report rather than baselining it: it is not automatic (see [safe remote control](#safe-remote-control)).
6. Fill the contract test: rename `tests/api/security/test_security_contract.py.template` to `test_security_contract.py`, fill each `FILL:` line, mark each control the app does not have `security-contract-exempt: <control>: <reason>`, and set `require_contract = true` and `require_controls` in the same change. Until then every check run lists the contract as not filled, without failing.

Every `dest` in the repo's `[vendored]` table is excluded, so vendored code is checked once, where it is owned.

## Beyond the gate

Two scanners do not belong in a per-change gate and run beside it:

- **CodeQL code scanning** is free on public GitHub repos and covers the data-flow types best: SSRF and path traversal. Enable it in the repository's security settings; it reports in GitHub, not in this stage.
- **An OWASP ZAP baseline scan** of a running web app, once a week as a scheduled job, never per merge.

## Tests

`tests/unit/ratchets/safety/test_security_ratchet.py` in project-scaffolding: every custom rule against its positive and negative sample (run through Semgrep; the web app rules' samples are in `_web_rule_samples.py` beside it, the others' in `tests/unit/security/`), the scripts inside Python strings and HTML files (`tests/unit/ratchets/safety/test_embedded_scripts.py`), what Semgrep and the secret scan left unread (a rule that stopped halfway, a skipped rule, an oversized text file, a file that cannot be copied) as not confirmed, the Streamlit settings on their line and an unreadable config as exit 3 (`tests/unit/security/test_streamlit_config.py`), each scanner's report parsed into the one keyed list, a key that survives a line move, a secret keyed and reported by location only, the exempt marker, the blocking rule end to end on a throwaway git repo (a baselined finding in an untouched file passes, a new finding in a touched file fails, a new Medium in an untouched file is listed, a new High fails; under `fail_on_listed` the listed one and one whose touch is unknown fail, an exempt hit passes either way), an unknown touched set and a missing tool as exit 3, the configuration errors, and a file no scanner could parse and the category report (in `tests/unit/security/test_security_categories.py`), the contract check (a template alone, a `FILL:` line, a missing control, a marker with no reason: reported and passing by default, exit 1 under `require_contract`; the later controls reported there and failing only once `require_controls` names them; a filled or fully exempted contract passes). `tests/unit/security/` holds the helpers' tests (`safe_outbound` against a fake resolver and a loopback server, `webhook_replay` on a fake clock, `safe_paths` against real links and hostile archives, `safe_download` against a loopback server, `safe_export`, `safe_redact`, `safe_markup` with its browser half under Node) and proves each contract check passes a safe implementation and fails an unsafe one.
