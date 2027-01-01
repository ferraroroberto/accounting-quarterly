# Conventions ratchet

`scripts/conventions_ratchet.py` is a baseline-and-ratchet stage for the pre-ship gate. It holds a small set of fleet conventions as stdlib `ast` rules (plus rules over lines of web files and text files, and two that `git` answers for the whole repo), counts each enabled rule's hits per tracked file, and **fails when a file's count for a rule rises** above the committed baseline. Existing debt never blocks work; it cannot grow either.

Before it, each convention was guarded by a one-off test in whichever repo last hit the bug: a no-window spawn test here, a constant-time compare test in one app, a raw-git check in another. This stage is the one vendored copy of those guards. A repo that adopts it can delete its local duplicate once the matching rule is enabled and its baseline is committed.

It reuses the shape of the [dead code ratchet](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/ratchets/code/dead-code-ratchet.md): an opt-in `.fleet.toml` table, a committed baseline, the same flags, and exit 3 for "not confirmed". It is stdlib-only and imports nothing it scans. It is four files: the ratchet (configuration, scanning, baseline), `scripts/conventions_readers.py`, the pure readers (syntax-tree predicates and the web and text line rules), `scripts/conventions_state.py`, the implicit-state-machine readers for Python and JavaScript/TypeScript, and `scripts/conventions_hub.py`, the `hub-client-id` and `loopback-env` reader, loaded only while one of them is on; the split keeps each under the structure limits.

## The rules

Each rule is opted into by name in `rules`, except `static-mount`, which every enabled stage runs. A rule that needs the repo's own helper refuses to run until the helper is declared, so a repo without one is never flagged for not using it.

**Test modules** (any file under a `tests/` or `test/` folder, `test_*.py`, `*_test.py`, `conftest.py`) are held to `no-window` and `browser-per-iteration` only. Fixtures legitimately spell drive paths, raw compares and raw git calls; a capture walk is as likely to live in a test as in a script. `sleep-poll`, `host-identity` and `state-monkeypatch` are the other way round: they read test modules only.

### `no-window`

> **Subprocess spawns must suppress the console window (Windows)** — every `subprocess` spawn of an external executable passes `creationflags=subprocess.CREATE_NO_WINDOW` on Windows unless the window is meant to be visible; never combine it with `DETACHED_PROCESS`; repos with 3+ call sites use one `NO_WINDOW` helper.

A hit is a call to `subprocess.run`, `Popen`, `call`, `check_call`, `check_output`, `asyncio.create_subprocess_exec` or `create_subprocess_shell`, through any import alias, with no `creationflags=` keyword. It is not reported when:

- the call passes `**kwargs`, which may carry the flag (a miss, never a guess);
- it sits in a branch that never runs on Windows: the body of `if sys.platform == "darwin"`, `if os.name != "nt"`, `if platform.system() == "Linux"`, `if sys.platform.startswith("linux")`, the `else` of a Windows test, or anything after `if <Windows>: ... return` in the same block.

A POSIX-only helper that no branch marks (a macOS installer function), and a console that is meant to be visible (a foreground dev runner), take the exempt marker.

### `logging-not-print`

> **Logging:** the language's logging facility (Python: `logging`, not `print()`).

A hit is a builtin `print(...)` in a file under `print_paths` (default `app/` and `src/`). It is not reported when:

- the module is a command-line entry point: it has an `if __name__ == "__main__":` block, imports `argparse`, `click`, `typer`, `fire` or `optparse`, is named `cli.py` or `__main__.py`, or sits under a `cli/` folder. A CLI prints its output by design;
- the call writes to a file (`file=` anything but `sys.stdout` or `sys.stderr`);
- the module binds its own `print` (`from rich import print`, a local `def print`).

The CLI rule is what makes this one honest. Without it, the fleet had 289 hits, every one in a command-line module (tables, JSON dumps, usage lines), where `print` is the product and not a log line. With it the fleet has none, so the rule now guards against a new diagnostic `print` in library code. The price: a diagnostic `print` inside a CLI module is not seen.

### `no-drive-path`

> **No hardcoded paths or credentials.**

A hit is a string literal (f-string parts included, docstrings excluded) that **starts** with a Windows drive letter and separator: `E:/data`, `r"D:\out"`. It is not reported for:

- the system folders `?:\Windows`, `?:\Program Files`, `?:\Program Files (x86)` and `?:\ProgramData`, because the instructions themselves mandate absolute system binaries such as `C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe`;
- a bare drive root (`"C:\\"`), which anchors a filesystem walk rather than naming a data location;
- a drive in the middle of a string (`"see E:/x"`, a URL).

#### The fix: `fleet_root()` instead of a drive letter

Most hits name a fleet location: a sibling repo, a helper in another checkout, a scratch folder beside the repos. Their fix is the vendored resolver `src/fleet_root.py` (manifest key `fleet_root`), not a different literal:

```python
from src.fleet_root import fleet_root

helper = fleet_root() / "shared-tools" / "bin" / "send_file.py"
```

`fleet_root()` returns the directory holding the fleet's repos, resolved in this order:

1. the `FLEET_ROOT` environment variable, then the `fleet_root` key of `~/.fleet/fleet.toml` (`$FLEET_HOME/fleet.toml` when set): both are [`fleet_paths`](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/shared-code/fleet-paths.md), which `fleet_root` delegates to;
2. the older machine-local config `$XDG_CONFIG_HOME/fleet/fleet.toml` (`~/.config/fleet/fleet.toml` when unset), key `root`. It lives in the user's home, never in a repo, because the root is a fact about the machine;
3. the parent of the repo holding the nearest `.fleet.toml` above the module, else the parent of the git checkout holding the module, so a repo cloned at `<root>/<repo>`, or a worktree at `<root>/<repo>-wt-<N>`, needs no setup.

Every step yields an existing absolute directory or raises `FleetRootError` naming the step and the value it read. A set-but-wrong value never falls through to the next step, so a typo in `FLEET_ROOT` surfaces instead of resolving to wherever the checkout sits. When no step applies (no variable, no `fleet_root` or `root` key, and the module is not inside a git checkout), it raises rather than guessing. Tests: `tests/unit/locations/test_fleet_root.py`.

A location that is genuinely one fixed place on every machine (the runtime-data root `C:/sqlite` in `src/runtime_data.py`) keeps its literal under a `no-drive-path-exempt` marker with the reason.

**Enabling the rule in a repo that has hits today.** Add `"no-drive-path"` to `rules` in its `[conventions_ratchet]` table, then record today's hits instead of fixing them first:

- no baseline yet: `python scripts/conventions_ratchet.py --init`;
- a baseline already committed for other rules: `python scripts/conventions_ratchet.py --update-baseline --allow-additions`, which adds the new rule's counts and shows them in review.

Commit the baseline in the same PR as the `rules` change. From then on a new drive literal fails the gate, and each burned-down hit shrinks the baseline with `--update-baseline`. The scaffold itself runs the rule with a baseline of zero.

### `secret-compare`

There is **no global-instruction line** for this rule. It enforces a convention the repo declares by naming its helper: every constant-time comparison goes through one function, which compares bytes rather than `str`, because `hmac.compare_digest` raises `TypeError` on a non-ASCII `str`. Several fleet repos keep a local test for exactly this.

A hit is a call to `hmac.compare_digest` or `secrets.compare_digest`, through any import alias, outside the files listed in `secret_helpers`. The rule refuses to run without `secret_helpers`. It is a [`must-use`](#must-use) policy with the call set built in.

### `git-wrapper`

> Every `git` spawn goes through the tier's `run_git`, and any repo reading git state fleet-wide needs that static gate over its own tree.

A hit is a spawn (the same calls as `no-window`) whose program is literally `git` or `git.exe`: the first item of a list or tuple argument, or the first word of a string command, any directory stripped. It is not reported in the files listed in `git_wrappers`, and the rule refuses to run without `git_wrappers`. A program computed at run time is not seen. It is a [`must-use`](#must-use) policy with the spawn calls and the program built in.

### `password-input-vendored`

There is **no global-instruction line** for this rule. It enforces the scaffold's component contract: every web app that asks for its own password does it through the one vendored sign-in sheet (`app/webapp/static/_vendored/access/sign-in/`), and sets it through the one Security settings sheet (`app/webapp/static/_vendored/access/security-settings/`), never its own modal.

It reads web files rather than Python (as `nav-standalone-head` does): `.html`, `.htm`, `.js`, `.mjs`, `.cjs`, `.ts`, `.jsx`, `.tsx`, `.vue`, `.svelte`, `.jinja`, `.jinja2` and `.j2`. A hit is a line that makes a password input: `type="password"` (any quote, or none), `type: 'password'`, `el.type = 'password'`, or `setAttribute('type', 'password')`. It is not reported:

- inside a `_vendored/access/sign-in/` or `_vendored/access/security-settings/` folder, wherever the app copied it: those components are the only places the field may live;
- in a test file or anything under a `tests/` or `test/` folder (a bespoke modal fixture is how the rule is proven red);
- on a line that only mentions passwords (`placeholder="password"`, `type="password-hint"`, a label).

The rule reads line by line, so a selector that only reads the field (`querySelector('input[type="password"]')`) is a hit too, and a password input built from a string spread across lines, or written by Python (an inline `HTMLResponse`), is not seen.

A password field that is not this app's own sign-in keeps its own markup under a marker with the reason, in the file's comment syntax: a settings field that types into another machine's page, or a separate sign-in page whose request and session differ from the sheet's (a cookie session posting a `secret`):

```html
<!-- password-input-vendored-exempt: types into the remote PC's page, not this app's sign-in -->
<input type="password" id="pcPassword" class="input-native">
```

**Enabling it in an app with a bespoke modal today.** Add `"password-input-vendored"` to `rules` and record today's hit with `--update-baseline --allow-additions` (or `--init` when there is no baseline yet). Moving the app onto the sheet removes the hit, and `--update-baseline` shrinks the baseline to zero.

### `nav-standalone-head`

There is **no global-instruction line** for this rule. It enforces the vendored nav's page-head contract (`app/webapp/static/_vendored/shell/nav/README.md`, step 4): a page that links the nav's `nav-tabs.css` also carries a viewport meta with `viewport-fit=auto` and the `apple-mobile-web-app-status-bar-style` meta set to `black-translucent`. The pill's bottom offset and the top glass are written for that head. Under `viewport-fit=cover` the installed iPhone app's web view runs under the home indicator, so the pill lands on the screen's bottom edge instead of above it, and the apps stop matching each other.

It reads the same web files as `password-input-vendored`, and only a file that links `nav-tabs.css` (`<link ... href="...nav-tabs.css...">`) owes the head. A hit is a viewport meta without `viewport-fit=auto` among its comma-separated values, a status-bar meta with any other content, or either meta missing (reported at the stylesheet's line). A meta tag spread across lines is read whole. A head written by Python or assembled in JavaScript is not seen.

A page that is never installed (a browser-only debug view) keeps its head under a marker with the reason, in the comment block right above the reported line:

```html
<!-- nav-standalone-head-exempt: browser-only debug page, never installed on a phone -->
<meta name="viewport" content="width=device-width, initial-scale=1">
```

### `chip-class`

There is **no global-instruction line** for this rule. It enforces the vendored chip's naming contract (`app/webapp/static/_vendored/controls/chip/README.md`): the bare class `.chip` is the toggle chip's. An app that draws a status badge or a link pill of its own under that name gets the toggle's height, minimum width, hit-area band and press scale the moment it links `chip.css`, and its local rules override the toggle's padding and fill. Nothing errors, so without a check it is found by eye.

The rule reads `.css` files, and **only in a repo that carries the component** (some file ends in `_vendored/controls/chip/chip.css`). Before that, `.chip` is the app's own name and nothing is reported, so the rule is safe to list ahead of adopting the component. A hit is a selector whose first compound holds the class: `.chip`, `.chip.ok`, `.chip[data-tone="danger"]`, `a.chip:hover`, `.chip .icon`, or the second item of `.pill, .chip`, inside an `@media` or `@supports` block too. It is not reported:

- for a longer name (`.status-chip`, `.chip-row`);
- when `.chip` sits under an ancestor (`.usual-chips > .chip`) or nested inside another rule: that adjusts the toggle where it sits;
- in a `_vendored/` folder, a `*.min.css` file, or under a `tests/` or `test/` folder;
- in a comment, a string, an attribute value or inside `:not(...)`.

It reads stylesheets, not markup or scripts: a badge that carries `class="chip"` with no rule of its own, a `<style>` block in a page, and a `.chip` named only inside `:is(...)` or `:where(...)` are not seen.

A selector that really does restyle the toggle everywhere keeps a reasoned marker on its line or in the comment right above the rule:

```css
/* chip-class-exempt: this app's chips sit in a table and take no outer margin */
.chip { margin: 0; }
```

**Enabling it in a repo that has hits today.** Rename the app's own class (a status badge becomes `.status-chip`) in the change that vendors the chip, and add `"chip-class"` to `rules`. Recording the hits with `--update-baseline --allow-additions` instead keeps the collision on screen, so baseline only a hit that is waiting for its rename.

### `login-lockout`

There is **no global-instruction line** for this rule. It enforces the scaffold's component contract: every web app's password route answers `429` with `Retry-After` after repeated wrong passwords, through the one vendored `src/login_lockout.py` (manifest key `login_lockout`), never a hand-rolled counter or no limit at all. The sign-in sheet shows the wait; the module enforces it. Wiring: the "Server side" section of `app/webapp/static/_vendored/access/sign-in/README.md`.

A hit is a FastAPI route decorator `@<anything>.post("<path>")`, the path given by position or `path=`, whose last path segment is `login` (`/api/login`, `/login/`, an admin sub-app's `/api/login`), when:

- the module imports nothing named `login_lockout` (`from src.login_lockout import ...`, `import src.login_lockout as ll`, `from src import login_lockout`, any folder the app copied it to), or
- it does, but the handler's body never calls `retry_after(...)`, the check that refuses a locked client before the password is read.

A route registered any other way (`add_api_route`, `api_route(methods=["POST"])`) or with a computed path is not seen. The rule does not check that the handler also calls `record_failure` and `reset`: the route's own test (6 wrong passwords: six `401`s, then the next attempt gets a `429` with `Retry-After`) proves the lock-out works.

A password route whose lock-out lives elsewhere (an auth middleware in front of it) keeps its exception with a reasoned marker in the comment block right above its decorator:

```python
# login-lockout-exempt: the lock-out runs in AuthMiddleware before this route
@router.post("/api/login")
```

**Enabling it in an app with an unguarded route today.** Add `"login-lockout"` to `rules` and record today's hit with `--update-baseline --allow-additions`. Wiring the module in removes the hit, and `--update-baseline` shrinks the baseline to zero.

### `no-pwsh-stub`

> **Windows PowerShell in spawned commands (any agent)** — use the absolute `C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe`, never the 0-byte `pwsh` stub.

On the fleet's main machine `pwsh` resolves to a 0-byte alias, so a gate or restart command written as `pwsh -File ...` does not run. The failure reads as a broken script, not a wrong interpreter, and agents copy the gate command from `CLAUDE.md`, the README and a script's usage banner.

It reads lines of text rather than a syntax tree, in `.md`, `.ps1`, `.bat`, `.cmd`, `.toml`, `.json`, `.yml`, `.yaml` and `.py` files (a Python string or comment is a line of text). A hit is `pwsh` or `pwsh.exe` used as a command:

- followed by a switch: `pwsh -File x.ps1`, `pwsh -NoProfile -Command ...`, `pwsh --version`, in prose, a code fence, a table, a `run:` value or a usage banner; or
- the first quoted item of an argv list: `["pwsh", "-File", "x.ps1"]`, `('pwsh.exe', ...)`.

It is not a hit:

- with a path before it, which is an absolute path to a real install (`C:/Program Files/PowerShell/7/pwsh.exe -File x.ps1`) and, above all, the mandated `C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe`;
- in prose that names the stub without a switch (`never the 0-byte pwsh stub`), as `shell: pwsh` in a workflow, or as `shutil.which("pwsh")`;
- as a shell name in the middle of a list or set (`{"bash", "pwsh", "cmd"}`), which is a name and not a command;
- in a test module or under a `tests/` or `test/` folder, where a fixture legitimately spells the command.

A line that must name the command keeps a reasoned marker on the **same line or the line right above it**, in the file's own comment syntax. The line above counts only when it is not itself a hit, so one marker never covers a second command. The three kinds that need one:

- prose or a banner that names the stub to forbid it;
- a lookup that only checks whether the stub exists (`Get-Command pwsh -ErrorAction SilentlyContinue`);
- a step in a GitHub Actions workflow: a hosted `windows-2025` runner ships a real `pwsh`, so `run: pwsh -File ...` works there. The same script on the fleet machine is still run through the absolute path.

```markdown
<!-- no-pwsh-stub-exempt: names the stub to forbid it -->
Never run `pwsh -File scripts/verify-before-ship.ps1`; use the absolute Windows PowerShell path.
```

Replace the command with `C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe -File scripts/verify-before-ship.ps1`. That binary is PowerShell 5.1, so a script it runs must not use PowerShell 7 parameters.

The rule does not see a command split across lines, a quoted `pwsh` that is not the first item of its list, or `pwsh` followed by a bare script path (`pwsh x.ps1`).

**Enabling it in a repo that has hits today.** Add `"no-pwsh-stub"` to `rules` and record today's hits with `--update-baseline --allow-additions` (or `--init` when there is no baseline yet). Fix them in a follow-up: each fixed line shrinks the baseline with `--update-baseline`. Reading these file types makes every tracked `.md`, `.json` and `.yml` file part of the scan, but only while the rule is listed; a repo that does not list it reads the same files as before. A baseline file is never read as a hit.

### `subprocess-timeout`

> **Execution** — any command meant for unattended/scheduled execution must run synchronously (foreground) or poll to completion in the same turn; nothing wakes a headless session that is waiting on a child that never exits.

A blocking spawn with no `timeout=` can hang forever, and in a scheduled run nothing reports it. `ruff` has `S113` for an HTTP request with no timeout but no rule for a subprocess, so this is the same check for `subprocess`.

A hit is a call to `subprocess.run`, `call`, `check_call` or `check_output`, through any import alias, with no `timeout=` keyword. It is not reported when:

- the call passes `**kwargs`, which may carry the timeout (a miss, never a guess);
- it is `Popen`, `asyncio.create_subprocess_exec` or `asyncio.create_subprocess_shell`, which return at once, so their lifetime is managed by the caller.

A call that is meant to block for the child's whole life (a foreground dev runner) takes the exempt marker, with the reason. `timeout=None` counts as a timeout the author chose, so it is not a hit; a literal `None` is not told apart from a variable.

A fix passes a named constant (`timeout=GIT_TIMEOUT_S`) and handles `subprocess.TimeoutExpired` as its own failure, distinct from the child's non-zero exit: a hung child and a failed child are different conditions.

**Enabling it in a repo that has hits today.** Add `"subprocess-timeout"` to `rules` and record today's hits with `--update-baseline --allow-additions` (or `--init` when there is no baseline yet). Fix them in a follow-up, so the baseline reaches zero and is not kept as a standing ledger. A copy of a scaffold script that predates its timeout (`scripts/gen_tailscale_cert.py`, `scripts/classify_e2e.py`) is cleared by re-vendoring it, not by editing the copy.

### `browser-per-iteration`

> **Windows ephemeral port exhaustion takes down the whole fleet at once** — all local web apps dead 1–4 min at once, then self-healing, is a drained dynamic port range, not one app's diff … then fix the leaking burst and pool connections first.

A browser context starts with an empty HTTP cache, so a capture walk that opens one per screenshot re-fetches every module and stylesheet each time, and every closed connection leaves a TIME_WAIT entry on the target port for minutes. One such walk left a few hundred sockets on one port and took the host's whole ephemeral pool with it. The convention is one browser and one reused context per walk, paced by the TIME_WAIT count: the vendored `tests/e2e/_paced_browser.py` (manifest key `paced_browser`), described under "One paced, reused browser for every walk" in [playwright-ui-testing.md](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/testing/playwright-ui-testing.md).

A hit is, inside a `for`, `async for`, `while` or comprehension body:

- `<x>.new_context(...)`, any receiver;
- `browser.new_page(...)`, which makes a context of its own (on a `context` receiver the same call adds a tab to the one context, which is what the rule asks for, so it is not a hit);
- `<chromium|firefox|webkit|browser_type>.launch(...)` or `.launch_persistent_context(...)`.

The loop's iterable and its `else` run once and are not the body. A function defined inside a loop is not run once per pass, so its body starts outside the loop again. The rule reads names, not types, and a context opened by a helper the loop calls is not seen: the helper's own loop is what it checks. Test modules are held to it, because a walk lives in a test as often as in a script.

Two loops are legitimate and take `# browser-per-iteration-exempt: <reason>`: a retry that waits out a locked profile (at most one launch ever succeeds), and a case whose point is a clean cache or a fresh storage state per pass (a payload table where each row must start unauthenticated). A comment marker with no reason exempts nothing.

**Enabling it in a repo that has hits today.** Add `"browser-per-iteration"` to `rules` and record today's hits with `--update-baseline --allow-additions` (or `--init` when there is no baseline yet). Fix the walks first: move the context above the loop and call `walk.visit(url)` between captures.

### `sleep-poll`

> **A test that starts background work joins it before asserting** ([join-not-poll](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/processes/join-not-poll.md)).

A test that sleeps and looks again is racing the work it waits for, and loses on the slowest runner. The fix is the vendored `tests/background/_join_background.py` (manifest key `join_background`): `join()` for threads, futures and pools, `join_async()` for asyncio tasks.

A hit is a call to `time.sleep`, `asyncio.sleep` or `anyio.sleep`, through any import alias, in a **wait loop** of a test module: a `while` whose test is not a constant, or a `for` or `while` with a `break` or a `return` inside. A loop that only paces itself (a fake producer writing chunks, a ticker, an idle child) ends on nothing it finds, and is not a hit. Not seen: a fixed count of yields with no way out (`for _ in range(5): await asyncio.sleep(0)`), a sleep inside a helper the loop calls, a `sleep` method on any other object, Playwright's `wait_for_timeout`, and a loop in a child script held as a string. The rule matches the call, so one hit per call however deeply the loops nest.

A loop that waits for another process (a server booting, a file a child writes) has no handle to join and takes `# sleep-poll-exempt: <reason>`.

**Enabling it in a repo that has hits today.** Add `"sleep-poll"` to `rules` and record today's hits with `--update-baseline --allow-additions` (or `--init` when there is no baseline yet).

### `path-sep`

A `.bat` file, a Windows config or a log line spells a relative path with backslashes (a `scripts` folder, a backslash, then the script's name). Windows splits a path at either separator, POSIX reads a backslash as part of one file name, so a join of that text onto a `Path` finds the file on the machine every lane gates on and misses it on the Mac nightly, a night later. The convention is to normalise the text before it reaches a path: `.replace("\\", "/")`, or `PureWindowsPath(text)` when the text is a Windows path by definition.

The rule follows names through each function in statement order. Text is what a regex parsed out of another format (`.group()`, `.groups()`, `.groupdict()`, `.findall()`, `.expand()`), and stays text through a `str` method that keeps separators (`strip`, `partition`, `removeprefix`, a `replace` of anything else, ...), a regex `.sub()` over it, a subscript, an f-string, `+` or `%` concatenation, `str(...)`, `"".join(...)`, assignment, tuple unpacking, `:=`, and a `for` or comprehension over it. A hit is that text reaching:

- `<path> / <text>` or `<path> /= <text>`;
- `Path(...)`, `PurePath(...)`, `PurePosixPath(...)` or `PosixPath(...)`;
- `<path>.joinpath(...)` or `os.path.join(...)`.

`.replace` of a backslash with `/`, `.split` on a backslash, and `PureWindowsPath(...)` end it; so does reassigning the name from a clean value. `posixpath.join` is not a hit, because it is how a URL path is joined. A whole-file read is not text: the files read that way and used as a path are pointers the host writes itself (`.git`'s `gitdir:` line, a run id), and the fleet dry run found no real hit among them. A literal, a `Path` object, a number parsed from the text and a parameter are never text: the rule reads one function at a time, so a value handed in by a caller, a nested function's arguments and a file iterated line by line (`for line in fh`) are missed, never invented. Test modules are not read, because a fixture builds its paths on purpose.

A join that is right as written takes `# path-sep-exempt: <reason>`: a Windows-only tool, or a file the repo itself writes with forward slashes. A comment marker with no reason exempts nothing.

**Enabling it in a repo that has hits today.** Add `"path-sep"` to `rules` and record today's hits with `--update-baseline --allow-additions` (or `--init` when there is no baseline yet), then normalise each join so the baseline reaches zero.

### `no-constant-getter`

> **A magic constant still gets its why-comment** (the global instructions, "Comments state the present-tense *why*").

A `get_*` name promises a looked-up value. A getter that takes arguments, reads none of them and returns only literals hides a constant behind that promise: its signature says the answer depends on the input while its body cannot, so the reason for the number is never written, and a reader trusts a lookup that never happens. A hit, outside test modules, is a function or method whose name starts with `get_` (a leading `_` allowed) that has at least one parameter besides `self` or `cls`, never reads any of them by name, and whose every `return` with a value returns a literal. A getter with no parameters is a plain accessor and is not reported; nor is one that reads any argument, returns a name or an expression, or returns nothing.

The fix is a named module constant with its why-comment, or the real lookup the name promised. A signature a framework or a protocol fixes (a callback that must accept the argument) takes `# no-constant-getter-exempt: <reason>` on the `def` line or in the comment block above it.

**Enabling it in a repo that has hits today.** Add `"no-constant-getter"` to `rules` and record today's hits with `--update-baseline --allow-additions` (or `--init` when there is no baseline yet), then replace each getter so the baseline reaches zero.

### `host-identity`

> **Tests read host identity only through a synthetic fixture**: a fake account name, a fake home folder and a fake interpreter path (`tests/host/_synthetic_host.py`), never the machine's own.

A test that reads the real account name or home folder passes on the developer's machine, because there the real value is the expected one, and fails on every other host: a macOS runner rendered the account name in WebKit, a CI box had a different home. Each such failure surfaced a day late, in a nightly, in one repo. The fix is the vendored `tests/host/_synthetic_host.py` (manifest key `synthetic_host`), whose `synthetic_host` fixture points `HOME`, `USERPROFILE`, `HOMEDRIVE`/`HOMEPATH` and the account variables at a fake home under the test's `tmp_path` and returns `SyntheticHost(account, home, python)`. A repo registers it once, in `tests/conftest.py`:

```python
from tests.host._synthetic_host import synthetic_host  # noqa: F401 -- registers the fixture
```

A hit, in a test module only, is:

- `getpass.getuser()`, `os.getlogin()` or any `pwd.getpw*` call;
- `Path.home()` (any `pathlib` path class), `os.path.expanduser("~...")`, or `.expanduser()` on a `Path("~...")`;
- `USERNAME`, `USER`, `LOGNAME`, `LNAME`, `HOME`, `USERPROFILE`, `HOMEDRIVE` or `HOMEPATH` read through `os.environ[...]`, `os.environ.get(...)` or `os.getenv(...)`.

Names are followed through import aliases. It is not reported when:

- the test writes the variable (`monkeypatch.setenv`, `monkeypatch.delenv`, `os.environ["HOME"] = ...`, `del os.environ[...]`): that is how a test fakes the host;
- the value is one the scanner cannot see: a variable passed to `expanduser`, a copied `env` dict (a miss, never a guess);
- the code is not a test module: app code reads the real host on purpose.

`sys.executable` is not a hit. Nearly every read of it in fleet tests spawns a child or compares the path with itself, which works on any host; the breakage is a test that asserts on the path's shape (a Windows `.venv\Scripts\python.exe`), and such a test asserts on `synthetic_host.python` instead. `os.getlogin()` and `pwd` read the operating system rather than the environment, so the fixture cannot fake them: a test never calls them.

Two kinds of read are legitimate and take `# host-identity-exempt: <reason>`: a privacy check that compares output against the real home or account on purpose (the screenshot helper `tests/e2e/_shot.py` does), and a guard over the live install on this machine (a hook file under the real home). A marker with no reason exempts nothing.

**The e2e half.** The harness starts the app under test with `synthetic_host_env(os.environ, root)`, a copy of the environment pointing at the same synthetic home, and the screenshot privacy check fails a page that shows `SYNTHETIC_ACCOUNT` as well as one that shows the real home. An app that renders the account name in any form therefore fails on the developer's own machine before merge. The synthetic home applies only to fixture users and that app process, never to the whole gate: git, pip and Playwright read their own settings from the real home.

**Enabling it in a repo that has hits today.** Vendor `tests/host/_synthetic_host.py`, register the fixture in `tests/conftest.py`, add `"host-identity"` to `rules` and record today's hits with `--update-baseline --allow-additions` (or `--init` when there is no baseline yet). Then move each test onto the fixture, or mark the deliberate live-host and privacy checks, so the baseline reaches zero.

### `state-monkeypatch`

> **A test never patches an attribute of an application `State` with `setattr`.**

pytest 9.2 changed how `monkeypatch` undoes a `setattr` on a plain instance: it reads the old value from `target.__dict__`. Starlette's `State` (`app.state`) keeps its values in a private `_state` dict, so no old value is found and the undo **deletes** the attribute instead of restoring it. Every later test in the same process that reads it fails with `AttributeError: 'State' object has no attribute ...`. A venv built fresh gets the new pytest, an older one restores correctly, so a repo is green on one machine and red on the other (a nightly on a fresh runner). A scan of the source catches it on every pytest version; a behaviour test fails only on 9.2 or later.

A hit, in a test module only, is a `.setattr(...)` call, on any receiver (`monkeypatch`, a `MonkeyPatch()` instance), whose target is:

- an object spelled `<x>.state` (`app.state`, `client.app.state`, `main.app.state`), with the attribute name next;
- or the dotted string form, `setattr("pkg.main.app.state.thing", value)`, whose last-but-one part is `state`.

Not hits: an object held in state (`monkeypatch.setattr(app.state.config, "key", value)`), replacing the `state` attribute itself (`setattr(app, "state", fake)`), the builtin `setattr(...)` (nothing undoes it), a plain assignment, and `mock.patch.object(app.state, ...)`, whose undo restores correctly. A target reached through a variable (`state = app.state`) is missed, never invented.

```python
# bad
def test_reads_the_flag(monkeypatch, app):
    monkeypatch.setattr(app.state, "flag", True)

# fixed: assign in a fixture and restore after the yield
@pytest.fixture
def flag_on(app):
    old = app.state.flag
    app.state.flag = True
    yield
    app.state.flag = old
```

A call that is right as written (a `State` subclass that restores itself) takes `# state-monkeypatch-exempt: <reason>`. A marker with no reason exempts nothing.

**Enabling it in a repo that has hits today.** Add `"state-monkeypatch"` to `rules` and record today's hits with `--update-baseline --allow-additions` (or `--init` when there is no baseline yet), then move each patch into a fixture so the baseline reaches zero.

### `hub-client-id`

> **Every fleet app that calls a local LLM hub sends `X-Client-Id: <repo>/<feature>` on every request** ([architecture decisions](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/architecture-decisions.md), "hub callers identify themselves").

A hub shows the caller on its request and error rows only when the caller names itself. A caller that sends no header is untraceable: an error row says a model was refused, not which app asked. The rule reads one module at a time, in `scripts/conventions_hub.py`, which the ratchet loads only while the rule is on. A hit, outside test modules, is:

- an Anthropic or OpenAI SDK client (`Anthropic`, `AsyncAnthropic`, `OpenAI`, `AsyncOpenAI`) given a `base_url=` and no `default_headers=`: the fleet routes every such client through a hub, so a `base_url` is enough;
- an `httpx.Client` or `httpx.AsyncClient` whose `base_url` is a hub, with no `headers=`;
- a request (`.get`, `.post`, `.put`, `.patch`, `.delete`, `.head` on any receiver, or `.request` / `.stream` with the method first), an `urllib.request.Request` or an `urlopen` of a string, whose url is a hub's, with no `headers=`.

A url is a hub's when it carries a hub API path (`/v1/messages`, `/v1/chat/completions`, `/v1/completions`, `/v1/audio/...`, `/v1/models`, `/v1/embeddings`) or a value named `hub` (`HUB_URL`, `config.hub.base_url`, `cfg["hub_url"]`, `hub_port()`; never `github`). A client's `base_url` also counts on a loopback hub port alone (`127.0.0.1:8000` for local-llm-hub, `:8020` for local-llm-hub-lite); a request's url does not, because `localhost:8000` is any app's default port. A name is followed to the values assigned to it in the same function, else at module level, through f-strings, `+` and string methods such as `.rstrip("/")`.

It is not reported when:

- a headers value is one the scanner cannot see: a variable, a call, a `**` spread or `**kwargs` on the call (a miss, never a guess). A literal dict counts only when it holds an `X-Client-Id` key, in any casing;
- the url is a bare path (`client.post("/v1/messages")`, or a name bound only to one): the client built with the hub `base_url` carries the header, and that construction is what is judged;
- the call is a route decorator (`@app.post("/v1/messages")`): it serves the path rather than calling it;
- `urlopen` is given a `Request`: the `Request` is judged once.

A call the scanner cannot tie to a hub (a url from a parameter with no hub name) is a miss. Two kinds of call are legitimate and take `# hub-client-id-exempt: <reason>`: a hub probing its own or a peer hub's liveness, and a benchmark that measures the hub without being a feature of any app.

The fix is the header at the call site: `default_headers={"X-Client-Id": "<repo>/<feature>"}` on an SDK client, `headers=` on an `httpx` client or a request. The same decision asks every caller to read the hub's `GET /v1/models`, or take the model from configuration, and skip a model the hub does not serve with one log line naming the feature; that half is not a pattern one module shows, so the rule does not check it.

**Enabling it in a repo that has hits today.** Vendor `scripts/conventions_hub.py` beside the ratchet, add `"hub-client-id"` to `rules` and record today's hits with `--update-baseline --allow-additions` (or `--init` when there is no baseline yet). Then add the header at each call site, or mark the two legitimate kinds, so the baseline reaches zero.

### `loopback-env`

> **A local call is never routed by the machine's outside-world settings.** `HTTP_PROXY`, `HTTPS_PROXY` and `REQUESTS_CA_BUNDLE` describe how to reach the internet; a call to `127.0.0.1`, `::1` or `localhost` that reads them goes to a proxy that cannot see a local listener, or fails on a bundle without the local certificate, and a healthy app reads as dead.

The rule reads one module at a time, in `scripts/conventions_hub.py`, which the ratchet loads only while the rule is on. A hit, outside test modules, is a call whose url starts with a loopback address (`http(s)://127.x.x.x`, `localhost` or `[::1]`, written as a string, an f-string that begins with it, or a name every value of which is one) and that has not turned the environment off:

- `requests.get`, `post`, `put`, `patch`, `delete`, `head`, `options` and `requests.request`: the module-level calls take no `trust_env`, so any such call to a loopback url is a hit;
- `httpx.get(...)`, `httpx.Client(base_url=...)` and `httpx.AsyncClient(base_url=...)` with no `trust_env=False`;
- `urllib.request.urlopen(url)`, or `urlopen` of a `Request` built on a loopback url: `urlopen` builds its proxy handler from the environment;
- `pooled_request(...)` with no `session=`, because the pooled session trusts the environment;
- a verb on a client this module built from `requests.Session()`, `httpx.Client()` or the pooled `SESSION` and never set to `trust_env = False`.

It is not reported when:

- the client was built with `trust_env=False`, or `<client>.trust_env = False` is assigned, or it came from `src.safe_files.loopback_http` (`loopback_session`, `LOOPBACK_SESSION`), or the call is `loopback_request(...)`;
- the call passes `**kwargs`, which may carry `trust_env` (a miss, never a guess);
- the url is not a literal the scanner can see: a parameter, a setting, an f-string that starts with a variable, or a name bound to a loopback url in one place and another elsewhere. A name is followed within the function that assigns it, else at module level, and never into a function that takes it as a parameter.

A call that must go through the proxy on purpose (a test of proxy handling) takes `# loopback-env-exempt: <reason>`.

The fix is the shared helper `src/safe_files/loopback_http.py` (manifest key `loopback_http`, in the `fleet-helpers` package): `loopback_request(method, url, timeout=...)` over a pooled session with `trust_env=False`, which raises `ValueError` for a url that is not loopback; `loopback_session()` and `LOOPBACK_SESSION` for a caller that wants the session; `loopback_opener()` for stdlib-only code, a `urllib` opener with an empty `ProxyHandler`. A caller that must stay standard library only builds the same opener inline: `urllib.request.build_opener(urllib.request.ProxyHandler({}))`.

**Enabling it in a repo that has hits today.** Vendor `scripts/conventions_hub.py` beside the ratchet, add `"loopback-env"` to `rules` and record today's hits with `--update-baseline --allow-additions` (or `--init` when there is no baseline yet). Then move each call to the helper, so the baseline reaches zero.

### `env-ignored`

> **Config & secrets:** project config in `config.json` or similar; secrets always in `.env`, never committed (`.env` is the env file; `.venv` is the venv directory).

This rule is about the repository, not a line of a file. It asks `git check-ignore -v -- .env` at the repo root, and reports one hit, keyed to `.gitignore`, unless the answer is a pattern in that repo's own root `.gitignore`. So it fails when:

- no line matches `.env` (a `.gitignore` holding only `.env.local` or `.env.*` does not), or there is no `.gitignore`;
- a later `!` line unignores it again;
- only a machine-local pattern matches (`.git/info/exclude`, a global `core.excludesFile`): it protects that one machine, not the next clone;
- a `.env` is committed: git reports a tracked path as not ignored, whatever the patterns say.

The lines the scaffold's own `.gitignore` carries, which also cover the variants and keep the samples that name the keys:

```gitignore
.env
.env.*
!.env.example
!.env.sample
```

Only `.env` is checked; the variants and a `.env` below the root are not. It takes no exempt marker: a repo that does not want it does not list it. A `git check-ignore` that cannot answer is **not confirmed** (exit 3).

**Enabling it in a repo that has the hit today.** Add the lines to `.gitignore` in the same change that adds `"env-ignored"` to `rules`. Do not baseline it: the fix is one line. For a committed `.env`, untrack it with `git rm --cached .env` and rotate whatever it held, because history keeps it; the global instructions' rule on untracking a live config applies, since the merge deletes the file on every checkout that fast-forwards over it.

### `launcher-tmp-ignored`

There is **no global-instruction line** for this rule. App Launcher saves pasted images and uploads into the session's project folder under `.launcher-tmp/`. A repo whose own `.gitignore` lacks the line lists them as untracked files, one `git add -A` away from a commit, on every computer without a global ignore for them. A computer that has one cannot see the gap.

The rule asks `git check-ignore --no-index -v` about a file inside `.launcher-tmp/`, with the global excludes file switched off, and reports one hit, keyed to `.gitignore`, unless the answer is a pattern in that repo's own root `.gitignore`. So it fails when no line matches the folder (or there is no `.gitignore`), a later `!` line unignores it, only a subfolder's line matches, or only a machine-local pattern does. The folder need not exist.

The line the scaffold's own `.gitignore` carries, which every repo cloned from it inherits:

```gitignore
.launcher-tmp/
```

The global excludes file is switched off, not only discounted: git reports a global match on the folder ahead of the repo's own `.launcher-tmp/*` line, which would fail a correct repo on that one computer. `.git/info/exclude` cannot be switched off, so a clone that excludes the folder there and ignores it in `.gitignore` only as `.launcher-tmp/*` reads as a hit: spell the line `.launcher-tmp/`. Files already committed under the folder are not reported. It takes no exempt marker: a repo that does not want it does not list it. A `git check-ignore` that cannot answer is **not confirmed** (exit 3).

**Enabling it in a repo that has the hit today.** Add the line to `.gitignore` in the same change that adds `"launcher-tmp-ignored"` to `rules`. Do not baseline it: the fix is one line.

### `static-mount`

There is **no global-instruction line** for this rule. It enforces the repo's static-asset convention (`CLAUDE.md`, "Webapp static-asset cache-busting"): a web page's static files are served only through the vendored `StampedStaticFiles` in `src/static_mount.py` (manifest key `static_mount`).

A bare `StaticFiles` mount sends no `Cache-Control`. After an update a browser reuses a cached module next to a newer one, the module graph fails at import, and nothing on the page can be clicked. The convention used to be prose, so a new app could mount the stock class and pass its gate.

**It is the one rule that is on without being named.** Every repo that enables the stage runs it, with no `rules` entry and no `[[conventions_ratchet.must_use]]` table, so a new web app is held to it from adoption. A repo with no static mount has no hit, so nothing changes for it. `exclude_by_rule = { static-mount = [...] }` keeps one path out (a preview script that serves a downloaded file, say); a single call takes the marker below.

A hit is a call to `fastapi.staticfiles.StaticFiles` or `starlette.staticfiles.StaticFiles`, **or a class that lists one as a base**, in any file but one named `static_mount.py`, wherever the adopter copied it. The subclass counts because a private `CachingStaticFiles(StaticFiles)` is how an app re-implements the mount without ever calling the stock class by name. The name is resolved through the module's imports the way `must-use` resolves its own (`from starlette.staticfiles import StaticFiles as SF`, `import starlette.staticfiles as sf`, `from fastapi import staticfiles`). It is not reported in a test module, for a relative import, or for a `StaticFiles` the module defines itself.

```python
# bad
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

# fixed: src/static_mount.py is vendored verbatim; the build is one value for the whole graph
app.mount("/static", StampedStaticFiles(directory=STATIC_DIR, build=fleet_hash(STATIC_DIR)), name="static")
```

A mount that is a documented exception carries `# static-mount-exempt: <reason>`. Wiring and the cache policies: [app onboarding §4a](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/webapp/app-onboarding.md).

**Enabling it in a repo that mounts `StaticFiles` today.** Re-vendoring the script turns the rule on, so the same change records today's mounts: `--update-baseline --allow-additions` (or `--init` when there is no baseline yet). Moving each mount to the vendored class shrinks the baseline with `--update-baseline`; the goal is a baseline with no `static-mount` entries, not a standing ledger. A repo whose stage is not enabled is unaffected.

### `must-use`

There is **no global-instruction line** for this rule. It enforces a convention the repo's own `CLAUDE.md` states by naming one home for a job: a pooled HTTP session, one SQLite connection dependency, one atomic-write helper. The scaffold's own `CLAUDE.md` names several (outbound-connection discipline, the `get_db` dependency).

Re-implementing a canonical helper is the most common duplication finding the audits report, and `jscpd` misses it because the copies are rarely byte-identical. This rule checks the thing that is stable instead: a call to the primitive the helper wraps, made outside the helper. It is data, not code. A repo lists one table per helper in its own `.fleet.toml`, and listing the first entry is what turns the rule on (it need not be named in `rules`):

```toml
[[conventions_ratchet.must_use]]
call   = ["requests.get", "requests.post"]    # a dotted name, or a list of them
helper = ["src/pooled_http.py"]                # the file(s) or folders that may make the call
why    = "CLAUDE.md: outbound-connection discipline, one pooled session"
paths  = ["app/", "src/"]                      # optional: only these paths are held to it (default the whole repo)
```

| Key | Required | Meaning |
|---|---|---|
| `call` | yes | One dotted name (`module.function`) or a list of them. Each must contain a dot. |
| `helper` | yes | Non-empty list of repo-relative files or folders where the call is allowed. |
| `why` | yes | The convention, in a few words. It is printed with every hit. |
| `paths` | no | Repo-relative files or folders the entry binds. Omitted, it binds every scanned `.py` file. |

A missing `helper`, `call` or `why`, an unknown key, a `call` that is not dotted, a value of the wrong type, or `must-use` in `rules` with no entry is a configuration error: exit 2, in every mode.

A hit is a call whose name, resolved through the module's imports, equals one of the entry's `call` names, in a file that is neither under a `helper` path nor outside `paths`. The name is resolved the way `secret-compare` resolves its own: `import sqlite3` and `sqlite3.connect(...)`, `import sqlite3 as sq` and `sq.connect(...)`, `from sqlite3 import connect` and `connect(...)`, and a dotted module such as `urllib.request.urlopen` through `import urllib.request`, `from urllib import request` or `from urllib.request import urlopen`. It is not reported:

- in a test module (any file under a `tests/` or `test/` folder, `test_*.py`, `*_test.py`, `conftest.py`);
- for a relative import (`from .requests import get` is a sibling module, not the library);
- for a name the scanner cannot resolve to an import: a method on an instance (`conn.connect`, `Path.replace`), a name rebound by assignment, a computed callable.

Every entry in a repo counts under the one rule name `must-use`, so the baseline holds a per-file total, as for every other rule. A call that is a documented exception, such as a CLI script that is meant to open its own connection, carries a reasoned marker:

```python
# must-use-exempt: one-shot CLI script; no pool to share
resp = requests.get(url, timeout=10)
```

`secret-compare` and `git-wrapper` run through the same code path: each is a built-in entry whose call set is fixed and whose helper is read from `secret_helpers` or `git_wrappers`. They keep their rule names, config keys and baseline keys.

**Entries worth declaring.** An entry names the repo's own home for the job, so the scaffold can recommend the ones whose home it defines, and a shape for the ones whose home differs per repo. Both below were dry-run over the fleet (hit counts and what was checked by hand are in the table at the end); `paths` keeps both off one-shot scripts and migrations:

```toml
[[conventions_ratchet.must_use]]
call   = ["requests.get", "requests.post", "requests.put", "requests.patch", "requests.delete", "requests.head", "requests.request"]
helper = ["src/pooled_http.py"]
why    = "CLAUDE.md: outbound-connection discipline, one pooled session"
paths  = ["app/", "src/"]

[[conventions_ratchet.must_use]]
call   = "sqlite3.connect"
helper = ["src/db.py"]                           # the module that defines get_db: replace with the repo's own
why    = "CLAUDE.md: one get_db dependency owns the connection"
paths  = ["app/", "src/"]
```

The first helper is a scaffold-vendored file at a fixed path (the static-file mount is the built-in `static-mount` rule, not an entry). The `sqlite3.connect` helper is the repo's own, and its name differs (`db.py`, `connection.py`, `store.py`): name the file that holds `get_db`, or the folder when the connection is built in several modules of one package. `os.replace` suits the same shape with an atomic-write helper as its home.

An entry is data in the adopting repo's own `.fleet.toml`. Re-vendoring `scripts/conventions_ratchet.py` never adds one, so no adopter turns red until its owner pastes the entry and records today's hits (below). The scaffold's own `.fleet.toml` declares both, with its usage log as the one `sqlite3.connect` home and a baseline of zero.

**Enabling an entry in a repo that has hits today.** Add the table, then record today's hits with `--update-baseline --allow-additions` (or `--init` when there is no baseline yet). Fix them in a follow-up: each fixed call shrinks the baseline with `--update-baseline`, and the goal is a baseline with no `must-use` entries left, not a standing ledger. A call that should stay takes the marker above.

### `state-literal`

> An *implicit state machine* is a concept that really has modes (stopped, loading, ready, failed) but never declares them as one official state. ([implicit-state-machines.md](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/processes/implicit-state-machines.md))

The three state rules are the deterministic scan that page describes: they flag **suspects**, and an agent deep-dive confirms each one before anything is declared or refactored. A lifecycle word is one of `idle`, `loading`, `loaded`, `ready`, `starting`, `started`, `running`, `stopping`, `stopped`, `pending`, `queued`, `waiting`, `failed`, `finished`, `completed`, `done`, `cancelled`, `canceled`, `crashed`, `retrying`, `paused`, `resuming`, `connecting`, `connected`, `disconnected`, `booting`, `warming`, `succeeded`, `errored`, `aborted`, `expired`, `draining`, `terminated`, `killed`, `dead`, `offline`, `online`, `in_progress` and `scheduled` (any case). Generic outcome words (`error`, `success`, `ok`, `active`, `unknown`) are left out: as values they are mostly log levels, HTTP outcomes and toggles.

A `state-literal` hit is a lifecycle string that is compared or stored **as a state**: the name on the other side says it holds one, because its last word (after `_`) is `status`, `state`, `phase`, `stage` or `lifecycle`. The forms read:

- `x.status == "running"`, `"failed" != row["state"]`, `job.get("phase") in ("idle", "loading")` (one hit per literal in the collection);
- `self.status = "stopped"`, `entry["state"] = "idle"`, `status: str = "queued"`;
- a dict literal's state key, `{"state": "started"}`, and a state keyword argument, `finish(status="failed")`.

In **JavaScript and TypeScript** the same rule reads:

- `job.status === 'running'`, `'failed' !== row['state']`, `params.get('phase') == 'done'` (`==`, `===`, `!=`, `!==`, either way round);
- `x.status = 'stopped'`, an object literal's state key `{ status: 'queued' }`;
- a `case 'running':` inside a `switch` whose subject holds a state (`switch (job.status)`);
- `['idle', 'paused'].includes(job.state)` and `new Set(['idle', 'paused']).has(job.state)`, one hit per literal, the JS form of `in (...)`.

It is not a hit when the name says nothing about a state (`level == "running"`, `word = "failed"`), or the value is not a lifecycle word (`status = "green"`). A TypeScript union in a type (`status: 'running' | 'failed'`) is a set, not a stored value, so it is not a `state-literal` hit. It reads one module at a time.

### `state-set-repeat`

A hit is one set of states spelled out in more than one module: a tuple, list or set literal, a `frozenset({...})` / `set([...])` call, a `Literal[...]` subscript, or the string values of an `Enum` / `StrEnum` class, whose items are all strings and at least two of them lifecycle words. Two spellings are the same set when they hold the same strings, in any order and case. Every module that spells it gets a hit at each spelling; a set spelled twice in one module is not a hit. One concept's states written down twice is how two readers come to disagree about which states count as "active".

In JavaScript and TypeScript a set is an array literal (`new Set([...])` counts its array), a TypeScript union of string literals (`'idle' | 'running'`), the string values of a TypeScript `enum`, or an enum-shaped object: every value a string and every key in UPPER_CASE (`Object.freeze({ RUNNING: 'running', PENDING: 'pending' })`) or equal to its value in any case (`{ running: 'Running', pending: 'Pending' }`). A record such as `{ answer: 'done', label: 'Done' }` is data, not a set. A JS spelling counts a Python spelling of the same set as a second home, because a frontend re-spelling its backend's states is the same drift. A Python spelling counts only Python homes, so reading JS never changes a Python module's hits.

### `state-write`

A hit is a boolean, `None`, comparison or `not ...` written to a lifecycle-named flag from more than one module. A lifecycle-named flag is an attribute or a string key whose name, leading underscores dropped, is a flag word (`loading`, `loaded`, `ready`, `starting`, `started`, `running`, `stopping`, `stopped`, `pending`, `busy`, `connected`, `connecting`, `retrying`, `paused`, `initialized`, `booted`, `warming`, `warm`, `finished`, `failed`, `draining`, `in_flight`), optionally after `is_` / `has_` / `was_` and a prefix (`scan_pending`, `_is_ready`, `model_loaded`). `obj.flag = ...`, `obj["flag"] = ...` and `setattr(obj, "flag", ...)` are writes. The receiver's own name is part of the flag, so `load.ready` in one module and `load.ready` in another are one flag with two owners, while `self.ready` in one class and `state.ready` in another are two. A bare local name (`ready = True`) is never shared state and never a write. A flag with no single owner is the "set on entry, cleared only on the happy path" sign.

In JavaScript and TypeScript a write is `obj.flag = ...` or `obj['flag'] = ...` with `true`, `false`, `null`, `undefined`, a `!x` or a comparison (`===`, `!==`, `==`, `!=`, `<=`, `>=`; a bare `<` or `>` is left out because TypeScript generics use it). A default such as `x.ready = x.ready || false` is not a flag value. `this.loading` is keyed `this.loading`. JS flags and Python flags are counted apart in the same direction as sets: a JS write counts a Python write of the same key, a Python write never counts a JS one.

#### Declaring a machine: `[[state_machines]]`

Declaring a machine is what clears its suspects. Each declared machine is one top-level table in `.fleet.toml`:

```toml
[[state_machines]]
name   = "job"                       # the concept, for the messages
module = "src/jobs/state.py"         # the one module that owns it (repo-relative)
type   = "JobState"                  # the declared state type: a class, Enum or type alias defined there
derive = "derive_job_state"          # optional: the derive function defined there

[[state_machines]]
name   = "upload"
module = "app/webapp/static/upload-state.js"  # a JS or TS module works the same way
type   = "UploadState"               # a top-level const, class, enum, type alias or interface there
derive = "deriveUploadState"         # a top-level function or const there
```

Code in a declared module is never reported by the three state rules. Its spellings still count toward the cross-module rules, so a second module that re-spells the declared states (`state-set-repeat`) or writes its flag (`state-write`) is a hit: the fix is to import the declared type or call the derive function. The table is validated whenever the stage is enabled: a missing `name`, `module` or `type`, a non-string value or an unknown key is a configuration error (exit 2). A declared JS/TS module resolves the same way: its top-level `const`, `let`, `var`, `function`, `class`, `enum`, `type` and `interface` names, exported or not, define it. With a state rule listed, a declared module that does not exist or parse, or that defines no top-level `type` or `derive` name, is **not confirmed** (exit 3), never a skip, because a stale declaration would exempt a module that no longer owns the state.

**What the state rules cannot see.** A state held in names that say nothing (`if proc and not err`), a mode inferred from an empty field or a timer, an outcome passed as prose, unknown folded into a negative, and in-memory restart latches (a flag that survives in a long-lived process and is lost on restart). Those stay review-checklist items in [implicit-state-machines.md](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/processes/implicit-state-machines.md). A status vocabulary that belongs to a remote API (a GitHub run's `in_progress`, a vehicle's `online`) is a hit at the boundary that translates it; that spot is usually the derive function, so declare it or mark it.

#### State rules in JavaScript and TypeScript: how the files are read

The rules read `.js`, `.mjs`, `.cjs`, `.ts`, `.jsx` and `.tsx` files with a stdlib tokenizer, not a JavaScript parser. The tokenizer handles comments, single- and double-quoted strings, template literals (the code inside `${...}` is read; the literal itself is never a fixed state string) and regex literals, then matches brackets. These patterns are all short and local (an operator with a name before it and a string after it, a bracketed list of strings, a `switch` body), so a token stream with bracket pairs is enough. Running a real parser through Node would mean a Node dependency in every adopter's gate and a second toolchain inside a vendored, stdlib-only script, and the fleet dry run showed no pattern the tokenizer misread that a parser would have read correctly (precision table below).

What a token stream cannot tell apart, so the rules miss or over-report it:

- `//` inside JSX text (`<p>see http://x</p>`) reads as a comment to the end of the line;
- a `/` right after a closing `}` is read as division, so a regex literal that opens a statement after a block is misread;
- two features that both name their state object `st` (`ctx.st.busy` in each) share a `state-write` key, like two Python classes sharing a receiver name;
- React's `setLoading(true)` is a call, not a write, so `useState` flags are not `state-write` hits;
- `.vue`, `.svelte` and HTML inline scripts are not read; neither are minified bundles (`*.min.js`).

Test modules are skipped as in Python: a file under `tests/` or `test/` or `__tests__/`, or named `*.test.*` or `*.spec.*`. A file the tokenizer cannot read (an unterminated comment or template literal, or brackets that do not balance) is **not confirmed** (exit 3), never skipped.

### Exempting one call

A call that must break a rule keeps a reasoned marker on one of its own lines, or in the comment block directly above it:

```python
# no-window-exempt: foreground dev runner; the console is the UI
return subprocess.run(cmd, cwd=str(PROJECT_ROOT)).returncode
```

`no-pwsh-stub` takes its marker on the hit's line or the line right above (see its section). In a web file the marker sits in that file's comment syntax (`<!-- ... -->`, `// ...`, `/* ... */`), on the hit's line or in the comment block right above it. The marker names one rule (`<rule>-exempt`) and needs text after it. A bare `# no-window-exempt` exempts nothing, and a marker for another rule does not cover this one. This is the same marker the scaffold's own `tests/unit/repo/test_no_window_convention.py` reads. The three state rules take the same marker in JavaScript and TypeScript, as `// <rule>-exempt: <reason>` or `/* <rule>-exempt: <reason> */`; a marked site is not reported but still counts as a second home for `state-set-repeat` and `state-write`.

## Scope

Every `.py` file git lists (tracked, or untracked and not ignored), every web file for `password-input-vendored` and `nav-standalone-head`, every `.css` file for `chip-class`, every `.js`, `.mjs`, `.cjs`, `.ts`, `.jsx` and `.tsx` file for the three state rules (not minified bundles or test modules), and every `.md`, `.ps1`, `.bat`, `.cmd`, `.toml`, `.json`, `.yml` and `.yaml` file for `no-pwsh-stub` (only while that rule is listed), except:

- files under the repo's `[vendored]` destinations: a vendored copy's debt belongs to the repo it came from;
- the `exclude` globs, plus `node_modules`, `.venv` and `venv` anywhere.

`exclude` hides a file from every rule at once. `exclude_by_rule = { <rule> = [globs] }` hides it from that one rule and leaves the file scanned for the others: a repo that keeps `tests/**` out of `no-window` writes `exclude_by_rule = { no-window = ["tests/**"] }` and `host-identity`, which reads test modules only, still scans them. Plain `exclude` on `tests/**` would switch `host-identity` off with nothing reporting it. A key naming a rule not listed in `rules` (a typo included), or a value that is not a list of glob strings, is a config error (exit 2), and a repo without the key behaves exactly as before. Use `exclude_by_rule` for a documented exemption that covers a whole folder and a `<rule>-exempt: <reason>` marker for a single line.

Only Python source, web files and (for `no-pwsh-stub`) the text files above are read. A baseline (this stage's or any other ratchet's, a file under `.ratchets/`, a file named `*-ratchet-baseline.json` at the old root path, or the configured `baseline`) is JSON and is never read as a hit or as evidence about one.

## Exit codes

| Exit | Meaning | Gate |
|---|---|---|
| `0` | Pass (no rule count above the baseline), or the stage is **not enabled** | continues |
| `1` | A file's count for a rule rose, or the baseline file is missing | fails |
| `2` | Bad `[conventions_ratchet]` table (unknown key or rule, no rules, a helper rule with no helper, a `must_use` entry with an unknown key or no `call`, `helper` or `why`), a bad `[[state_machines]]` entry, unreadable baseline, bad arguments | fails |
| `3` | **NOT CONFIRMED**: `git` unusable, a tracked `.py` file that does not parse, a scanned file that cannot be read, or (with a state rule listed) a JS/TS file the tokenizer cannot read (an unterminated comment or template literal, brackets that do not balance) or a declared state machine whose module is missing or defines no `type` / `derive`. The message names the file and line | fails |

Exit 3 is its own state and never folded into a pass: a file the scanner cannot parse may hold a violation, so skipping it would report a clean tree it never saw.

## The baseline file

Committed, sorted JSON, one source file per line, keyed by repo-relative path, counting hits per rule:

```json
{
  "version": 1,
  "entries": [
    {"key": "src/runtime_data.py", "counts": {"no-drive-path": 1}}
  ]
}
```

There are no line numbers, so edits elsewhere in a file never churn it. Counting per file and rule means a fix and a new violation of the same rule in the same file cancel out; that is the accepted trade for a baseline that does not churn. Renaming a file that carries debt reads as a new file, resolved with `--allow-additions`.

## Modes

```
.venv/Scripts/python.exe scripts/conventions_ratchet.py                 # check (what the gate runs)
.venv/Scripts/python.exe scripts/conventions_ratchet.py --init          # first baseline; refuses to overwrite
.venv/Scripts/python.exe scripts/conventions_ratchet.py --update-baseline  # drop hits now gone; exit 1 + write nothing if anything was added
.venv/Scripts/python.exe scripts/conventions_ratchet.py --update-baseline --allow-additions  # the explicit flag that adds entries
```

A failing check prints every hit of the risen rule in the file, as `<path>:<line>: [<rule>] <message>`, under a `<path>: [<rule>] <n> hit(s), baseline <m>:` header: without line numbers in the baseline, the stage cannot tell which one is new.

## Adopting it (opt-in per repo)

Re-vendoring the script never breaks a repo that has not opted in: an absent `[conventions_ratchet]` table, or `enabled = false`, prints `conventions ratchet: not enabled` and exits 0 (declared, not inferred).

1. Vendor `scripts/conventions_ratchet.py` and its siblings `scripts/conventions_readers.py`, `scripts/conventions_state.py` and `scripts/conventions_hub.py` byte-for-byte (`python scripts/tools/adopt_ratchets.py <repo> --ratchets conventions` from a scaffold checkout copies and declares them, see [adopting-ratchets.md](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/ratchets/general/adopting-ratchets.md); inside the fleet, `/propagate-vendored conventions_ratchet`, whose `requires` carries every sibling; manifest keys `conventions_ratchet`, `conventions_readers`, `conventions_state` and `conventions_hub`) and declare all four in the repo's `[vendored]` table. The ratchet loads the siblings by path and exits 3 when one is missing. It needs Python 3.11+ (`tomllib`) and `git`; it parses code with the running interpreter's grammar, so run it with the interpreter the project targets.
2. Add to the repo's own `.fleet.toml`, enabling only the rules that apply:

   ```toml
   [conventions_ratchet]
   enabled        = true
   baseline       = ".ratchets/conventions.json"  # default
   rules          = ["no-window", "no-drive-path", "secret-compare", "git-wrapper"]
   exclude        = ["src/generated/**"]                    # globs; never scanned
   exclude_by_rule = { no-window = ["tests/**"] }           # globs one rule skips; see Scope
   print_paths    = ["app/", "src/"]                        # logging-not-print scope (default)
   secret_helpers = ["src/secret_compare.py"]               # required by secret-compare
   git_wrappers   = ["src/git_run.py"]                      # required by git-wrapper

   [[conventions_ratchet.must_use]]                         # one table per helper; see `must-use`
   call   = ["requests.get", "requests.post"]
   helper = ["src/pooled_http.py"]
   why    = "CLAUDE.md: outbound-connection discipline, one pooled session"
   ```

   A Windows-only or cross-platform app enables `no-window`; a Linux-only service does not. `secret-compare`, `git-wrapper` and every `must_use` entry only make sense once the repo has the helper.
3. Declare every vendored copy in `[vendored]` first (an undeclared copy of a scaffold ratchet reports its own `git` spawn as yours). Then run `python scripts/conventions_ratchet.py --init`, review the baseline, and commit it. Each entry is either a violation worth a follow-up fix or a legitimate exception worth an exempt marker. **Adoption never requires the fixes first.**
4. Add a gate stage that runs `python scripts/conventions_ratchet.py` and fails on any non-zero exit. The scaffold's `scripts/verify-before-ship.ps1` places it after the dead code ratchet and before `mypy`. **Do not path-route it**: it is cheap, and a rule added to `rules` must see the whole tree.
5. Delete the repo's local guard test for a rule once that rule is enabled here with a baseline of zero for it; keep the test while the baseline still carries debt, because the test is zero-tolerance and the ratchet is not.
6. Only if the repo uses this scaffold's diff-proportionate e2e routing ([e2e-routing.md](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/testing/e2e-routing.md)), add a `tier = "none"` rule for the baseline file to `.fleet.toml` `[e2e]` and a matching assertion in `tests/unit/gate/test_classify_e2e.py`.

The script spawns `git` with `CREATE_NO_WINDOW`, derived locally (it is vendor-verbatim, so it cannot import `src/no_window.py`), and with `GIT_OPTIONAL_LOCKS=0`. It shares its config, glob and baseline helpers with the sibling ratchets by copy, because each vendored file must be self-contained.

## Adding a rule from a promotion issue

A cleanup lane that fixes a recurring audit bucket must ship one structural check, and that check lands in the one repo the lane worked on. When the lane declares the check generalizable, the cleanup orchestrator files an issue in this repo labelled `structural-promotion`. The issue is keyed by a hidden `<!-- structural-promotion: name=<rule-name> -->` marker, so the same rule written in a second repo adds a comment to the existing issue instead of opening a new one. A closed issue is never reopened: if it was closed as completed, the rule already exists and that repo adopts it.

A promotion issue names the rule, plus the repo, pull request and check path for every repo that wrote it. It holds no code excerpts and no personal data. It ends in one of three ways: a new entry in this stage's rules, a new ratchet, or a not-planned close that says why.

### Evidence before building

1. **A written convention.** Quote the line the rule enforces from the global instructions or this scaffold's `CLAUDE.md`, or name the repo-declared helper it routes calls through (as `secret-compare` does). A check with no written convention behind it is a repo-specific test: close the issue as not planned and say so.
2. **A fleet dry run.** Run the candidate rule read-only over every fleet checkout and report it as a row of the table under "Cost and measured hit rate": hits, repos, how many were checked by hand, how many were real. The rule ships only when the false positives left are a kind an exempt marker covers. A kind that would need a marker on most of its hits becomes an exception in the rule, or the proposal closes.
3. **The right home.** Use the table below.
4. **A test pair.** Add a seeded violation that fails by rule name, and the compliant form that passes, to `tests/unit/ratchets/conventions/test_conventions_ratchet.py`. For a new ratchet, add the same pair to that ratchet's own test module.

| The check… | Lands as |
|---|---|
| is a pattern in Python source that stdlib `ast` can see without importing the scanned code | a new rule in this stage |
| is already reported by `ruff` or `jscpd` | a rule family in the [static ratchet](https://github.com/ferraroroberto/project-scaffolding/blob/main/docs/ratchets/code/static-ratchet.md) |
| is a call to one primitive that the repo's `CLAUDE.md` gives a single home | a `[[conventions_ratchet.must_use]]` entry in the adopting repo's `.fleet.toml`, no new code here |
| is a one-line pattern in web or text files (a regex per line, a marker on the line or above it) | a new rule in this stage, as `password-input-vendored` and `no-pwsh-stub` are |
| measures a size, or needs its own perimeter or baseline semantics rather than matching a pattern | a new ratchet with the same contract: opt-in table, committed baseline, shrink-only `--update-baseline`, visible `--allow-additions`, exit 3 for not confirmed |

### Landing it

A new rule is off until a repo names it in `rules`, so re-vendoring the script never breaks a repo. A rule that needs the repo's own helper refuses to run without it. The one exception is a rule that holds a convention every new app must meet from its first commit (`static-mount`): it is on for every enabled stage, so its re-vendor change records the baseline in the same pull request. Close the promotion issue with the scaffold pull request that ships the rule. Then roll the rule out with `/propagate-vendored conventions_ratchet`, plus one adoption issue in each repo that wrote the local check: enable the rule, commit its baseline, and delete the local test as step 5 of "Adopting it" describes.

## Cost and measured hit rate

A read-only dry run with **every rule on** over every fleet checkout (42 repos), each repo's own `[vendored]` table honoured, and a stand-in helper for `secret-compare` and `git-wrapper` so that every raw call counts, finished without a "not confirmed" in 0.03 to 2.2 s per repo. As a gate stage here it adds about 0.6 s, interpreter start included.

| Rule | Hits | Repos | Checked by hand | Real |
|---|---|---|---|---|
| `no-window` | 277 (265 in tests) | 14 | all 12 outside tests; 13 sampled in tests | in tests 12 of 13 (the miss: a canary spawn that is meant to fail); outside tests 0 of 12: 8 POSIX-only spawns in functions no branch marks (a macOS installer, `launchctl`, `systemctl`) and 4 consoles meant to be visible (foreground runners, a browser bootstrap) |
| `logging-not-print` | 0 | 0 | before the CLI rule: 289 hits in 14 repos, all in command-line modules; 25 sampled | 23 of 25 were the command's output; 2 were `ERROR ...` lines a CLI could log instead |
| `no-drive-path` | 19 | 7 | all | 19 of 19 hardcoded locations (fleet roots, backup targets, a scaffold checkout default); 1 is the scaffold's own `C:/sqlite` runtime-data default, which carries the exempt marker |
| `secret-compare` | 32 | 14 | all | 32 of 32 raw calls; 2 are the repos' own helpers and drop out once declared |
| `git-wrapper` | 24 | 11 | all | 24 of 24 raw `git` spawns; 4 are the repos' own wrappers and 10 are the scaffold's vendored scripts, which adopters exclude through `[vendored]`. Of the three repos that have a wrapper today, one real hit remains: an undeclared vendored copy |
| `login-lockout` | 11 | 11 (of 44) | all | 11 of 11 unguarded password routes, one per web app with a password sign-in: nine with no limit, two with a hand-rolled counter the vendored module replaces. Run alone, 0.3 to 1.2 s per repo |
| `must-use` `requests.<verb>` outside `src/pooled_http.py`, `paths = ["app/", "src/"]` | 14 (57 with no `paths`) | 8 (13) | all 14 in scope; the 43 outside it are one-shot scripts and were not checked | 7 of 14: 4 per-request API calls, a link fetch, a pagination loop and a health probe. 7 are a kind a marker covers: 3 tray one-shots posting once to the app's own port, 3 calls in a benchmark script, 1 repo's own loopback wrapper that is its helper |
| `static-mount` (a `StaticFiles` call or subclass outside `static_mount.py`) | not counted: 17 fleet checkouts name `StaticFiles` in non-test Python (imports and mentions included, so an upper bound), among them two earlier hand-checked mounts of stock static files with no cache-busting | 17 | none: the count is an upper bound until each repo's stage records its baseline | not established: each adopter's first run after re-vendoring reports the real count, and a repo that already routes through a private subclass reports the subclass line |
| `must-use` `sqlite3.connect` outside the repo's `get_db` home, no `paths`, every `[vendored]` copy and test module skipped | 45 (1 to 7 per repo, 7 each in two repos) | 21 (of 30 active) | none: the home differs per repo, so each hit counts until the repo names it | not established: the counts are an upper bound until each repo's `helper` is declared, which removes the home's own calls |
| `no-pwsh-stub` | 28 | 5 (of 44) | all | 24 of 28 are the stub run as a command in a gate or restart line: the gate command in `CLAUDE.md` and the README, `docs/` pages, and `scripts/*.ps1` usage banners. 4 are a kind a marker covers: 3 `run: pwsh -File` steps in CI workflows, where a hosted runner has a real `pwsh`, and 1 `Get-Command pwsh` lookup. 8 more sit under `tests/` folders, which the rule skips. |
| `subprocess-timeout` | 128 (24 are in scaffold scripts: 18 in adopters' copies of `gen_tailscale_cert.py`, 5 in `classify_e2e.py` (the scaffold's own 2 since fixed) and 1 in a `gen_ssl_cert.py`) | 21 (of 44) | 14 of the 104 hits outside the scaffold-script copies, every 7th, source read | 12 of 14: a `git`, `ffmpeg`, `ffprobe`, `clip`, `systemctl`, `launchctl` or Ghostscript call that waits on a child with no bound. 2 are a kind a marker covers: foreground runners that block for the child's life. The issue's own hand sample found 8 of 10 real, 2 deliberate. Vendored destinations and test modules are not read. |
| `browser-per-iteration` | 6 | 5 (of 45) | all | 6 of 6 are a browser or context opened inside a loop. 2 are a retry that waits out a busy profile (one launch ever succeeds): a marker covers them. 4 are a context per pass: a screenshot walk of every page at every device size, a table of nine payloads, two colour schemes, two recording roles. Run over each repo's tracked Python files with the rule forced on, read-only, vendored copies not excluded. |
| `sleep-poll` | 246 (14 in the scaffold) | 26 (of 48) | 15 sampled at random, source read | 15 of 15 are a loop waiting by looking again: about half for work the test's own process runs (a scan, a job, a refresh), which the helper joins, and half for another process, a browser or a file, which take a marker. Counting every sleep inside any loop reported 289, and 4 of a 16-hit sample of those were pacing or idle loops, so a loop must be able to end on a condition. Run over each repo's tracked test modules with the rule forced on, read-only, `[vendored]` copies skipped. |
| `path-sep` | 16 | 10 (of 46) | all, source read | 6 of 16 are the defect: a path parsed out of a `.bat` file (a wrapper's target, a venv reference) joined or wrapped in `Path` as written, in two repos that share the code. 10 are a kind a marker covers: 5 `@include` partial names parsed from the repo's own HTML, 3 a skill folder parsed from the agent's prompt, 1 a file name the same host listed, 1 a script reference parsed from Markdown. Before whole-file reads and `posixpath.join` were dropped, the same run reported 28: the 12 extra were `gitdir:` pointers, a run-id file and URL-path joins, none real. Run over each repo's tracked Python files with the rule forced on, read-only, test modules skipped. |
| `host-identity` | 31 outside the scaffold (the scaffold's own 2 moved to the fixture or marked) | 8 (of 47) | all 31, source read | 12 of 31 belong on the fixture: 8 compare a default path the code builds against `Path.home()`, 2 fixture apps read the real `~/.claude.json`, 1 uses the home as an arbitrary working directory, 1 passes a real home path as a test argument. 19 are a kind a marker covers: 14 guard the live install on this machine (a tray helper, hook files, a design spec under the real home), and 5 are privacy checks comparing output with the real home or account. Run over each repo's tracked Python files with the rule forced on, read-only, `[vendored]` copies excluded. |
| `state-monkeypatch` | 3 (none in the scaffold) | 2 (of 48) | all 3, source read | 3 of 3 patch an attribute of an app's `State` with `monkeypatch.setattr` and are the cases the rule was written for. Run over each repo's tracked Python files with the rule forced on, read-only, test modules only. |
| `hub-client-id` | 52 | 19 (of 48) | all 52, source read | 52 of 52 call a hub endpoint, or build a hub client, with no header: 17 SDK clients given a hub `base_url` and 35 requests or `urllib` calls to a hub path or a hub-named url (`/v1/messages`, `/v1/chat/completions`, `/v1/models`, `/v1/audio/...`, a hub's `/health` and `/admin/api/...`). 39 belong to a feature and need the header. 13 are a kind a marker covers: 6 are a hub probing its own or a peer hub's liveness, 7 are benchmark or canary scripts. 17 of the 52 are in the two hub repos. Before the rule was scope-aware and stopped treating a port alone as a hub, the same run reported 67: the 15 extra were dict `.get` lookups reached through a hub-named value, a name assigned in another function, an app's own API on `localhost:8000`, and an `urlopen` of a `Request` counted twice. Run over each repo's tracked Python files with the rule forced on, read-only, test modules and `[vendored]` copies skipped. |
| `loopback-env` | 9 (none in the scaffold) | 3 (of 42) | all 9, source read | 9 of 9 call a literal loopback url with the environment on: 3 `httpx` calls in a benchmark script, 3 calls on a persistent `httpx.Client` built with no `trust_env`, 2 `urlopen` probes (a hub call, a server's own probe) and 1 `pooled_request` health probe of a browser's debug port. Only a literal url is read, so a url built from a parameter or a variable is missed: the count is a floor. Run over each repo's tracked Python files with the rule forced on, read-only, test modules skipped. |
| `no-constant-getter` | 0 | 0 (of 50) | the detector, against the one case known before the rule: it reports that getter on the pre-fix tree | not applicable: the only known case was fixed in the repo that wrote the local check. Run over each repo's tracked Python files with the rule forced on, read-only, test modules and `[vendored]` copies skipped. |
| `state-literal` | repo-a 55, repo-b 9, repo-c 15, repo-d 21 (100) | 4 of 4 | 42 sampled at random (10 to 12 per repo), source read | 38 of 42 are a lifecycle status compared or stored outside any declared machine (a job record's `"running"`, a run's `"failed"`, a container's `"running"`, a transcription's `"done"`). 4 are a remote API's vocabulary translated at the boundary (a GitHub run's `in_progress`, a vehicle's `online`), the spot a derive function belongs: declare it or mark it. A wider probe that did not require a state-named holder counted 74 / 44 / 30 in the first three repos |
| `state-set-repeat` | repo-a 4, others 0 | 1 of 4 | all | 4 of 4: one job record's active set (`running`, `pending`) spelled in three modules |
| `state-write` | repo-c 2, others 0 | 1 of 4 | all | 2 of 2: the serving state's `load.ready` written both in its declared module and in the backend process module. Keyed by attribute name alone (no receiver) it reported 4, 2 of them two unrelated classes sharing a `ready` field |
| `state-literal`, JS/TS | 208 JS hits in 15 of 45 repos; read here: repo-a 31, repo-e 39, repo-b 33, repo-f 17, repo-g 1, repo-h 1 (122) | 6 | all 122, source read | 118 of 122 are a lifecycle status compared or stored outside any declared machine (a job's `'running'`, a card's `'failed'`, a view's `'loading'`, a login's `'waiting'`, a `switch` over a session's submit state). 2 are a remote API's vocabulary (a vehicle's `'online'` and `'Starting'`) and 2 a browser API's (an `AudioContext`'s `'running'`, `document.fonts.status`'s `'loaded'`): declare or mark them. Every tracked JS/TS file in the 45 repos tokenized |
| `state-set-repeat`, JS/TS | repo-i 1, repo-f 2 (3) | 2 | all | 3 of 3: a frontend re-spelling its backend's state set (a renewal's `starting`/`waiting`, a task's status list, a journal's `done`/`cancelled`). The same trees hold option records such as `{ answer: 'done', label: 'Done' }`, which the enum-shape test keeps out |
| `state-write`, JS/TS | repo-f 12 | 1 | all | 5 of 12: the archive feature's `st.busy` written from two modules. 7 are a timer feature's own `st.busy`: two features name their state object `st`, the receiver-name limit the Python rule shares |

`env-ignored` was dry-run over 47 checkouts: 13 hits, each repo's `.gitignore` read by hand, 13 of 13 real (no line ignoring `.env`; one of the 13 was this scaffold, whose clones inherit the file). No checkout had a committed `.env`. It is one `git check-ignore` call per repo.

`launcher-tmp-ignored` was dry-run read-only over 48 checkouts: 6 hits, none of the six with a line for the folder (one has no `.gitignore`), and none unknown. It is one `git check-ignore` call per repo.

`chip-class` was dry-run over 47 checkouts with the rule forced on, whether or not the repo carries the chip: 44 hits in 9 repos, every selector line read, all of them an app's own badge or pill under the toggle's class (so each one collides on adoption). The 3 repos that carry the component had 0 hits, each of the two adopters having already named its badge `.status-chip`. It read 140 stylesheets, at most 0.5 s per repo.

The state rules were dry-run separately over four repos, read-only from each one's `origin/main` with tests skipped, before any of them declared its machines in `[[state_machines]]`. The JS/TS rows are a later dry run over all 45 fleet repos' checked-out trees with the three rules forced on, tests skipped: every repo's Python counts were identical with and without JS reading.

Before the platform-branch and system-folder rules, the dry run also reported `open`/`xdg-open`/`pbcopy`/`xclip` branches (`no-window`), `C:/ProgramData/pip/pip.ini` and a bare `"C:\\"` drive root (`no-drive-path`). Each became a rule above.

The false-positive kinds that remain:

- POSIX-only code that no `if` marks (a whole macOS build function): an exempt marker;
- a console meant to be visible: an exempt marker (the instructions allow it);
- a spawn in a test that is meant to fail: an exempt marker.

## Tests

`tests/unit/ratchets/conventions/test_conventions_ratchet.py`: for each rule, a seeded violation that fails by name and the compliant form that passes. Also covered: import aliases, the `**kwargs` miss (for `no-window` and `subprocess-timeout`), `Popen` and the async spawns never a timeout hit, every platform-branch form and the early return, the CLI-module and file-write exceptions, the system-folder and drive-root exceptions, docstrings versus f-strings, helpers and wrappers, every spelling of a login `post` route and the routes that take no password, every text format and argv spelling of a `pwsh` command against the absolute path, prose, shell-name lists and lookups that are not hits, the test-module scope, `exclude_by_rule` (a rule skipped under its globs while another still scans the file, and its malformed forms), exempt markers (a reason is needed, and the marker must name this rule), and the `no-constant-getter` misses (no parameters, only `self`, an argument read, a name or nothing returned, a name without `get_`). On throwaway git repos it runs every mode and exit code: a new violation failing by rule, file and line; a second violation of a baselined rule; shrink-only updates; `--allow-additions`; vendored and excluded files, a new untracked file failing and an ignored one skipped; a tracked baseline and another ratchet's baseline never read as evidence; and exit 3 for an unparseable file and an unusable `git`, in every mode. A missing prerequisite is a hard failure there, never `pytest.skip`. The scaffold's own gate stage doubles as the guard that its committed baseline is current.

`tests/unit/ratchets/conventions/test_conventions_state.py` covers the three state rules on throwaway git repos: a hit, a miss, the exempt marker (a marked site is not reported but still counts as a second home) and the declared module's exemption for each, the `Enum`, `Literal` and `frozenset` spellings, and the `[[state_machines]]` table: every malformed entry exits 2, and a declared module, type or derive function that is not there exits 3.

`tests/unit/ratchets/conventions/test_conventions_state_js.py` covers the same rules in JavaScript and TypeScript: each comparison, store, `switch`, `includes` and `Set.has` form; the misses (a union type, comments, plain template text, a regex holding a quote, a JSX apostrophe); code inside a `${...}` interpolation; the `//` and `/* */` markers; test modules and minified bundles skipped; arrays, unions, `enum`s and enum-shaped objects as sets, records not; a JS site counting a Python spelling while the Python site does not; JS flag writes and their misses; a declared JS module's exemption and name resolution; and exit 3 for a file the tokenizer cannot read.

`tests/unit/ratchets/conventions/test_conventions_host_identity.py` covers `host-identity`: every call, `~` expansion and environment-read spelling failing by name in a test, the same test written against the fixture passing, writes, unseen values, other variable names, `sys.executable` and app code not reported, the reasoned marker, and a seeded throwaway repo failing the gate on a new direct read. `tests/host/test_synthetic_host.py` proves the fixture: `getpass.getuser()`, `Path.home()` and `expanduser("~")` answer with the fake values, and the child environment keeps everything else.

`tests/unit/ratchets/conventions/test_conventions_hub_client_id.py` covers `hub-client-id`: each call form (SDK client, `requests`, a pooled session, `httpx` call and client, `urllib` `Request` and `urlopen`) failing without the header and passing with it, a variable or `**` headers value counted as carrying it, a url built in the same function followed and one from another function not, `urlopen` of a `Request` judged once, the calls it cannot tie to a hub (no `base_url`, another app's url, a port alone, a bare path, a route decorator, a dict lookup, `github`), the reasoned marker, a missing sibling exiting 3, and a seeded throwaway repo failing the gate on a new hub client.

`tests/unit/ratchets/conventions/test_conventions_loopback_env.py` covers `loopback-env`: each call form (`requests` module call and `request`, `httpx` call and client, `urlopen` of a string and of a `Request`, a session method, a session on `self`, `pooled_request` on the default session, the shared pooled session) failing with the environment on and passing with `trust_env=False`, the helper or an explicit session, f-string and module-constant urls, the urls it cannot tie to a loopback address (a parameter, a lookalike host such as `127.0.0.1.evil.test`, a public host, a bare path, a `**` spread, a dict lookup, an unknown receiver, an f-string that starts with a variable), a name another function assigned not being this function's parameter, import aliases, and the reasoned marker. `tests/unit/core/test_loopback_http.py` covers the helper: a dead `HTTP_PROXY` and `HTTPS_PROXY` set while a loopback request still succeeds, the same call through a plain session failing as the control, the CA bundle and proxy not read for loopback, and a non-loopback url refused.

`tests/unit/ratchets/conventions/test_conventions_chip_class.py` covers `chip-class`: the gate passing a local `.chip` badge until the repo carries the chip and failing it after, the renamed badge passing, every selector shape the rule does and does not read, its scope and the reasoned marker.

`tests/unit/ratchets/conventions/test_conventions_env_ignored.py` covers `env-ignored`: the scaffold's own `.gitignore` ignoring `.env` and its variants while the samples stay visible, every way the gate fails (no file, no line, only the variants, a negation, a subfolder-only line, a machine-local exclude, a committed `.env`), the spellings that pass, and exit 3 when `git check-ignore` cannot answer.

`tests/unit/ratchets/conventions/test_conventions_launcher_tmp_ignored.py` covers `launcher-tmp-ignored`: the scaffold's own `.gitignore` passing, every way the gate fails (no file, no line, a negation, a subfolder-only line, a global ignore, a clone-local exclude), the spellings that pass, a global ignore not hiding the repo's own line, both `.gitignore` rules reporting on the one file, and exit 3 when `git check-ignore` cannot answer.

`tests/unit/ratchets/conventions/test_conventions_static_mount.py` covers `static-mount`: the rule on with no `rules` entry and no `must_use` table, every import spelling of a bare mount failing, a subclass of either stock class failing, the vendored class, a class the module defines itself and a relative import passing, the vendored module wherever it is copied, test modules, `exclude_by_rule` and a reasoned marker (no reason exempts nothing), and a throwaway repo with a bare mount and no `must_use` entry failing the gate by rule, file and line, an existing mount recorded and a second one failing, and a migrated mount shrinking the baseline to zero.

`tests/unit/ratchets/conventions/test_conventions_path_sep.py` covers `path-sep`: the `.bat` wrapper-script scan that joined a regex match onto its folder failing, and the same function with the separator normalised passing; every text source and join spelling; a whole-file pointer read and a `posixpath.join` passing; names followed through unpacking, loops, comprehensions, `:=` and `/=`; the `replace`, `split` and `PureWindowsPath` fixes, literals, `Path` objects, parsed numbers and parameters passing; a clean reassignment, a nested function and test modules; and the reasoned marker.

`tests/unit/ratchets/conventions/test_conventions_must_use.py` covers `must-use`: the entry shape and every config error, import aliases and dotted modules, the helper, `paths` and test-module scope, several entries counted under one rule, the two built-in policies reporting beside a declared one, and the gate on a throwaway repo (a new hit failing by rule, file and line, a baseline burned down to zero, a bad entry exiting 2 in every mode).
