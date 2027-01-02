#Requires -Version 5.1
<#
.SYNOPSIS
    Pre-ship verification gate for this repo. One pass/fail pipeline.

.DESCRIPTION
    Stages, fail-fast:
      1. byte-compile  - every .py under app/ src/ scripts/ tests/ parses
      2. static ratchet - a duplicate block (jscpd, Python + JS), an unused import or
                         variable (ruff F401/F841) or a curated ruff bug/security hit
                         beyond .static-ratchet-baseline.json fails. Needs Node (npx)
                         and ruff in .venv. Whole tree, never routed; exit 3 (a
                         detector could not run) is NOT CONFIRMED and fails, never a
                         pass.
      3. comment ratchet - a #NNN issue reference in a product-code comment (py, js,
                         css, ps1) or Python docstring, or a curated history phrase
                         (tests and vendored files left out), that raises a file's
                         count above .comment-ratchet-baseline.json fails.
                         Whole tree, never routed; exit 3 (a file could not be
                         scanned) is NOT CONFIRMED and fails, never a pass.
      4. conventions ratchet - a file whose count of no-window (a subprocess spawn
                         without creationflags), logging-not-print (print() in app/
                         or src/ library code) or no-drive-path (a hardcoded drive
                         path) hits rises above .conventions-ratchet-baseline.json
                         fails. Whole tree, never routed; exit 3 (a file could not
                         be parsed) is NOT CONFIRMED and fails, never a pass.
      5. docs ratchet  - README.md within 40 KiB and no new history marker (issue
                         reference, dated or changelog heading) in README.md or
                         docs/**/*.md beyond .docs-ratchet-baseline.json. Whole
                         tree, never routed; exit 3 (count not established) is
                         NOT CONFIRMED and fails, never a pass or a skip.
      6. structure ratchet - a file past 1,000 lines, a function past 100, a
                         directory past 40 modules or a src/ module importing app/
                         beyond .structure-ratchet-baseline.json, or a root folder
                         outside the declared shape, fails. Whole tree, never
                         routed; exit 3 (not confirmed) fails, never a pass.
      7. instruction ratchet - a rule hit in CLAUDE.md, AGENTS.md, .claude/rules or
                         a SKILL.md (or a file passing its size cap) beyond
                         .instruction-ratchet-baseline.json fails. Whole tree,
                         never routed; exit 3 (not confirmed) fails, never a pass.
      8. doc-refs ratchet - a repo path, python -m module, relative link or loopback
                         port named in README.md, CLAUDE.md or docs/**/*.md that
                         does not exist, beyond .doc-refs-ratchet-baseline.json,
                         fails. Whole tree, never routed; exit 3 (not confirmed)
                         fails, never a pass.
      9. dead-code ratchet - a new Python function, class or method that nothing in
                         the repo refers to, beyond .dead-code-ratchet-baseline.json,
                         fails. Whole tree, never routed; exit 3 (not confirmed)
                         fails, never a pass.
      9b. request budget ratchet - a fixed-rate browser poll that reaches the server, a
                         poll under the 2 s floor, an undeclared fast server loop, a
                         submit to the shared default pool, or a web app without the
                         request-timing middleware, beyond
                         .request-budget-ratchet-baseline.json, fails. Whole tree,
                         never routed; exit 3 (not confirmed) fails, never a pass.
      10. runtime write ratchet - a Python write target resolving under a code
                         folder, beyond .runtime-write-ratchet-baseline.json, fails;
                         a new target it cannot resolve is exit 3 (not confirmed),
                         which fails, never a pass. Runs after the conventions ratchet.
      10b. personal data ratchet - a local user path, a personal email address, the
                         owner's handle or a word from the machine-local term list in
                         a tracked file (LICENSE left out), beyond
                         .ratchets/personal-data.json, fails. Whole tree, never
                         routed; no term list to read is exit 3 (not confirmed),
                         which fails, never a pass.
      10c. start here ratchet - docs/start-here.md or docs/quick-reference.md missing
                         or hollow, or README.md not linking the first, beyond
                         .ratchets/start-here.json, fails. Whole tree, never routed;
                         a not-confirmed run (exit 3) fails, never a pass.
      10d. port host ratchet - a port, private host or local-hub literal in a script or
                         code file beyond .ratchets/port-host.json fails. Whole tree,
                         never routed; exit 3 (not confirmed) fails, never a pass.
      10e. clean tree ratchet - a path the start smoke (scripts/clean_tree_smoke.py) adds,
                         changes or deletes, beyond .ratchets/clean-tree.json, fails.
                         Never routed; exit 3 (the smoke could not run) fails, never
                         a pass.
      11. pytest      - the unit suite, bracketed by the runtime write probe
                         (--snapshot before, --probe after): any untracked or ignored
                         file the tests left under a code folder fails

    Anchors to the repo root, so run it from anywhere:
        & .\scripts\verify-before-ship.ps1

    Verdict line: the last line on stdout is `GATE-RESULT: PASS` or
    `GATE-RESULT: FAIL`, on every path that can still run code. Never pipe the
    gate when its exit code matters (a pipeline reports its last command's
    status, so `... | tail -40` turns a red run green); a caller that cannot
    avoid a pipe asserts on that line. A run with no such line is not a pass.
#>
[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"

# gate-verdict:begin
# The verdict is the last stdout line of every path that can still run code. A
# terminating error under the "Stop" preference above would otherwise print to
# stderr only and exit 1, leaving a piped caller an empty, apparently clean run,
# so the trap reports it on stdout first. Exit codes stay 0 (pass) and 1 (fail).
function Write-GateResult($verdict) {
    Write-Host "GATE-RESULT: $verdict"
}

function Complete-Gate([int]$Code) {
    Write-GateResult $(if ($Code -eq 0) { "PASS" } else { "FAIL" })
    exit $Code
}

trap {
    Write-Host ""
    Write-Host "[FAIL] the gate aborted on an unhandled error:" -ForegroundColor Red
    Write-Host ("       {0}" -f $_.Exception.Message) -ForegroundColor Red
    Complete-Gate 1
}

function Invoke-Stage {
    param([string]$Name, [scriptblock]$Body)
    Write-Host ""
    Write-Host ">> $Name" -ForegroundColor Cyan
    & $Body
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[FAIL] $Name (exit $LASTEXITCODE)" -ForegroundColor Red
        Complete-Gate 1
    }
    Write-Host "[PASS] $Name" -ForegroundColor Green
}
# gate-verdict:end

Set-Location (Join-Path $PSScriptRoot "..")

$py = ".\.venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    Write-Host "[FAIL] .venv not found at $py" -ForegroundColor Red
    Write-Host "       Create it: py -m venv .venv; then $py -m pip install -r requirements.txt" -ForegroundColor Red
    Complete-Gate 1
}

# Piped/redirected stdout makes Python fall back to cp1252 on Windows and the
# emoji log markers then throw UnicodeEncodeError.
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

. (Join-Path $PSScriptRoot "box_lock_gate.ps1"); Enter-BoxLockGate

Invoke-Stage "byte-compile"  { & $py -m compileall -q app src scripts tests }
# Not path-routed: duplication needs the whole tree. Exit 3 (npx or ruff unusable)
# fails here the same way.
Invoke-Stage "static ratchet" { & $py -m fleet_ratchets.static_ratchet }
# Not path-routed: a count per file needs the whole tree. Exit 3 fails here the same way.
Invoke-Stage "comment ratchet" { & $py -m fleet_ratchets.comment_ratchet }
# Not path-routed: a rule added to `rules` must see the whole tree. Exit 3 fails here too.
Invoke-Stage "conventions ratchet" { & $py -m fleet_ratchets.conventions_ratchet }
Invoke-Stage "runtime write ratchet" { & $py -m fleet_ratchets.runtime_write_ratchet }
# Not path-routed: any README or docs change can add a history marker. Exit 3 fails here too.
Invoke-Stage "docs ratchet"  { & $py -m fleet_ratchets.docs_ratchet }
# Invoke-Stage fails on any non-zero exit, so the script's exit 3 (git unusable, an
# unparseable file, an unknown shape: nothing was checked) is a failure, not a pass.
Invoke-Stage "structure ratchet" { & $py -m fleet_ratchets.structure_ratchet }
# Not path-routed: the reader of one file depends on another (AGENTS.md), and a skill's
# reference docs live outside its folder. Exit 3 fails here the same way.
Invoke-Stage "instruction ratchet" { & $py -m fleet_ratchets.instruction_ratchet }
# Not path-routed: a code change can strand a doc reference without touching the doc.
Invoke-Stage "doc-refs ratchet" { & $py -m fleet_ratchets.doc_refs_ratchet }
# Not path-routed: deleting the last caller in one file strands a definition in another.
Invoke-Stage "dead-code ratchet" { & $py -m fleet_ratchets.dead_code_ratchet }
# Not path-routed: a loop or poll added in one file counts against the whole tree.
Invoke-Stage "design lint ratchet" { & $py -m fleet_ratchets.design_lint_ratchet }
Invoke-Stage "request budget ratchet" { & $py -m fleet_ratchets.request_budget_ratchet }
Invoke-Stage "glossary ratchet" { & $py -m fleet_ratchets.glossary_ratchet }
# Not path-routed: any tracked file can carry personal data. Exit 3 (no term list) fails here too.
Invoke-Stage "personal data ratchet" { & $py -m fleet_ratchets.personal_data_ratchet }
# Not path-routed: a README edit can drop the link without touching either page.
Invoke-Stage "start here ratchet" { & $py -m fleet_ratchets.start_here_ratchet }
# Not path-routed: a port or host literal counts wherever it lands. Exit 3 fails here too.
Invoke-Stage "port host ratchet" { & $py -m fleet_ratchets.port_host_ratchet }
# Not path-routed: any module the page imports can write at start. Exit 3 (no smoke run) fails too.
Invoke-Stage "clean tree ratchet" { & $py -m fleet_ratchets.clean_tree_ratchet }
Invoke-Stage "security ratchet" { & $py -m fleet_ratchets.security_ratchet }
# Runtime write probe, first half: what already sits untracked or ignored under
# the code folders, so the probe after the tests names only what they wrote.
$runtimeSnapshot = Join-Path ([IO.Path]::GetTempPath()) "runtime-write-snapshot-$PID.json"
Invoke-Stage "runtime write probe (snapshot)" { & $py -m fleet_ratchets.runtime_write_ratchet --snapshot $runtimeSnapshot }
Invoke-Stage "pytest"        { & $py -m pytest }
Invoke-Stage "runtime write probe" { & $py -m fleet_ratchets.runtime_write_ratchet --probe $runtimeSnapshot }

Write-Host ""
Write-Host "[PASS] all checks green - safe to ship." -ForegroundColor Green
Complete-Gate 0
