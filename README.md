# Stripe Accounting Quarterly Automation

Automated Stripe payment classification and quarterly reporting system. Classifies payments by activity type (Coaching, Newsletter, Illustrations) and geographic region (Spain, EU-not-Spain, Outside-EU), then produces Excel reports, Spanish tax obligation snapshots, a box-by-box **Reconciliation** of filed AEAT returns against the app's figures, and a Streamlit dashboard.

> **Disclaimer:** This tool pre-fills tax data for review purposes only. It does not constitute tax advice. Always review outputs with a qualified gestor or asesor fiscal before filing.

---

## Install and run

[`docs/start-here.md`](docs/start-here.md) takes a fresh clone to a running dashboard, one checked step at a time; [`docs/quick-reference.md`](docs/quick-reference.md) lists the processes, ports, where state lives and what to restart after a change.

## Verification gate

```powershell
# Windows: byte-compile, the vendored ratchets, then the full pytest suite
.\scripts\verify-before-ship.ps1
```

```bash
# macOS / Linux (tests only)
.venv/bin/pytest -v
```

The gate's last stdout line is `GATE-RESULT: PASS` or `GATE-RESULT: FAIL` on every path, including an early terminating error, and its exit code is 0 or 1; never pipe it when the exit code matters (`| tail` reports `tail`'s status), and treat a run with no such line as not passed.

The static ratchet fails on a new duplicate block (`jscpd`, Python and JS), a new unused import or variable (`ruff` F401/F841) or a new curated `ruff` bug/security hit, beyond `.static-ratchet-baseline.json`. It needs Node (`npx`) and `ruff` in `.venv` (`ruff` is in `requirements.txt`). Remove the duplication or the unused name rather than baselining it; exit 3 (a detector could not run) fails as not confirmed.

The comment ratchet counts `#NNN` issue references inside comments of product code (Python, JS, CSS, PowerShell; tests and vendored files left out) per file and fails when a file's count rises above `.comment-ratchet-baseline.json`. State the present-tense why in the comment and leave the history to the issue and `git log`; exit 3 (a file that could not be scanned) fails as not confirmed.

The conventions ratchet holds three fleet conventions as `ast` rules and fails when a file's hit count for a rule rises above `.conventions-ratchet-baseline.json`: `no-window` (a `subprocess` spawn passes `creationflags`), `logging-not-print` (no `print()` in `app/` or `src/` library code) and `no-drive-path` (no hardcoded drive path). `secret-compare` and `git-wrapper` stay off because the repo has no helper for them. Fix the call rather than baselining it; a spawn that must break the rule takes a reasoned `# no-window-exempt: <why>` marker, and exit 3 (a file that cannot be parsed) fails as not confirmed.

The docs ratchet keeps `README.md` under 40 KiB and fails on a new history marker (an issue reference, a dated heading or a changelog heading) in `README.md` or `docs/**/*.md`; existing ones are baselined in `.docs-ratchet-baseline.json`. State the present-tense why in words instead. A check that could not run (exit 3) fails as not confirmed.

The structure ratchet fails when a new file passes 1,000 lines, a new function 100 lines or a directory 40 modules, when `src/` imports `app/`, when a baselined offender grows past its size in `.structure-ratchet-baseline.json`, or when a root folder falls outside the declared shape. Split the offender rather than raising its baseline; exit 3 also fails as not confirmed.

The instruction ratchet lints the instruction files (`CLAUDE.md`, `AGENTS.md`, any rules files, every `SKILL.md` and the docs a skill links to) with the fleet's prompt-audit rules and fails when a rule's hit count rises above `.instruction-ratchet-baseline.json` or a file passes its size cap. Reword the offending line rather than raising the baseline; exit 3 also fails as not confirmed.

The doc-refs ratchet fails when `README.md`, `CLAUDE.md` or a file under `docs/` names a repo path, `python -m` module, relative link or loopback port that does not exist, beyond `.doc-refs-ratchet-baseline.json`. Fix the reference rather than baselining it; a path named on purpose, such as a folder created at run time, stays in the baseline, and exit 3 fails as not confirmed.

The dead-code ratchet fails when a new Python function, class or method appears that nothing in the repo refers to, beyond `.dead-code-ratchet-baseline.json`. Delete it or call it rather than baselining it; exit 3 also fails as not confirmed.

The port-host ratchet fails when a script or code file gains a port, private host or local-hub literal beyond `.ratchets/port-host.json`. Read the value from ignored config or `.env` rather than baselining it; exit 3 fails as not confirmed.

The clean tree ratchet renders the dashboard once (`scripts/clean_tree_smoke.py`: scratch database and logs, the sample config, no credentials, no outbound network) and fails when `git status` changes beyond `.ratchets/clean-tree.json`. Send runtime output to an ignored folder rather than baselining it; a smoke that cannot run (exit 3) fails as not confirmed.

The start here ratchet fails when [`docs/start-here.md`](docs/start-here.md) or [`docs/quick-reference.md`](docs/quick-reference.md) is missing, this README stops linking the first, a step loses its `Check:` or `If it fails:` line, the closing **For an agent** block goes, or template text is left in either page. Fix the page rather than baselining it; exit 3 also fails as not confirmed.

The request-budget ratchet fails when a fixed-rate browser poll that reaches the server, a poll under 2 s, an undeclared fast server loop, a directory walk in a request handler, a submit to the shared default pool or a web app without the request-timing middleware is new beyond `.request-budget-ratchet-baseline.json`. This Streamlit app serves no JavaScript of its own, so there is no poll helper or middleware to vendor and `scan-per-request` prints OFF (no `handler_dirs`). A loop that must run while nobody is viewing is declared under `[[request_budget.loops]]` in `.fleet.toml` with its reason; exit 3 also fails as not confirmed.

The personal-data ratchet fails when a tracked file other than `LICENSE` gains a local user path, a personal email address, the owner's handle used as a value or a word from the machine-local term list, beyond `.ratchets/personal-data.json`; it reports file, line and rule, never the matched text. The term list (`~/.config/personal-data/terms.toml`, or the file `PERSONAL_DATA_TERMS` names) is never committed, and a computer without one gets exit 3, which fails as not confirmed.

---

## Data Flow

```
Stripe API (live charges)
          │
          ▼
   Fetch & deduplicate
   (upserted into SQLite)
          │
          ▼
   FX conversion (non-EUR → EUR)
   using ECB daily rates from SQLite
          │
          ▼
   Classify activity + geography
   (rules from classification_rules.json)
          │
          ▼
   Persist classifications to SQLite
          │
          ▼
   Aggregate, display, export; save tax snapshots; validate vs. filed AEAT data
   (VAT treatment derived on-the-fly by the tax engine — not stored per transaction)
```

Transaction data is fetched from the Stripe API and stored in the local SQLite database (`data/accounting.db`). On subsequent loads the dashboard reads pre-classified data directly from the database — the classifier only runs when new data is fetched from the API, or when you run `scripts/close_quarter.py reclassify` after a rule change. Non-EUR amounts are converted to EUR using ECB exchange rates, fetched from the Frankfurter API when a date's rate is missing.

Layout: `src/` holds the business logic (no Streamlit), `app/` the Streamlit tabs, `scripts/close_quarter.py` the quarter-close CLI, `tests/` the pytest suite, and `data/` (logs in `data/logs/`) and `tmp/` the git-ignored runtime output. The module-by-module tree is [`docs/app/project-structure.md`](docs/app/project-structure.md); the structure diagram is [`docs/architecture.mmd`](docs/architecture.mmd). Where new code goes is in [`docs/layout.md`](docs/layout.md).

---

## Documentation

Each feature has one reference file under `docs/`.

**Dashboard**
- [`docs/app/dashboard-tabs.md`](docs/app/dashboard-tabs.md) — Quarter Report: income summary for a selected quarter, year or custom range (breakdowns, monthly tables, classification status, Excel export).
- [`docs/app/dashboard-tabs.md`](docs/app/dashboard-tabs.md) — Transaction Browser: per-transaction search and filtering, the raw-database inspector, and adding geographic overrides.
- [`docs/app/dashboard-tabs.md`](docs/app/dashboard-tabs.md) — History & Charts: every quarter at once, with a summary table and stacked-area income charts by activity type and region.

**Setup and data**
- [`docs/app/project-structure.md`](docs/app/project-structure.md) — every file and module, what it does and which git-ignored files hold local data.
- [`docs/architecture.mmd`](docs/architecture.mmd) — the repo's internal structure (Mermaid).
- [`docs/app/database.md`](docs/app/database.md) — the SQLite tables and what writes each.
- [`docs/invoices/classification.md`](docs/invoices/classification.md) — activity and geographic rules, customer VAT-id overrides, the Stripe API key and permissions.
- [`docs/tax/currency-conversion.md`](docs/tax/currency-conversion.md) — ECB rates, fallback and staleness, auto-backfill.

**Quarter close**
- [`docs/quarter-close/quarter-close-runbook.md`](docs/quarter-close/quarter-close-runbook.md) — the quarterly close step by step: pre-flight checklist, the `close_quarter.py` pipeline, filing the 303 / 130 / 349 on the AEAT Sede, payment, **Mark filed**, receipt import, archive, and the annual calendar.
- [`docs/quarter-close/close-quarter-cli.md`](docs/quarter-close/close-quarter-cli.md) — every `close_quarter.py` subcommand and flag, and relinking after the invoice archive is moved.

**Tax engine**
- [`docs/tax/tax-conventions.md`](docs/tax/tax-conventions.md) — every tax rule the engine applies, with its legal basis (LIVA / LIRPF / RIRPF articles, AEAT orders), the config key that controls it, and where an external accountant may do it differently.
- [`docs/tax/tax-obligations.md`](docs/tax/tax-obligations.md) — the Tax Obligations tab: supported models, VAT treatment classification, VAT-inclusive pricing, tax configuration, how invoices feed each model.
- [`docs/tax/tax-engine-reference.md`](docs/tax/tax-engine-reference.md) — Modelo 303 / 130 / 349 / 390 box models, audit cell names and ledger columns.
- [`docs/quarter-close/annual-pack.md`](docs/quarter-close/annual-pack.md) — Modelo 390, Modelo 347 purchases, P&L per IAE activity.
- [`docs/quarter-close/reconciliation.md`](docs/quarter-close/reconciliation.md) — filed-vs-app comparison per box, divergence catalogue, importing AEAT receipts.
- [`docs/quarter-close/filing-sheet.md`](docs/quarter-close/filing-sheet.md) — values to type into each AEAT form, deadlines, immutable **Mark filed** snapshots.
- [`docs/quarter-close/filing-state.md`](docs/quarter-close/filing-state.md) — the declared filing state (pending / due / overdue / computed / filed): one derive function, who reads it.
- [`docs/tax/tax-audit-trail.md`](docs/tax/tax-audit-trail.md) — the per-cell formula, inputs and records behind every figure.
- [`docs/tax/social-security.md`](docs/tax/social-security.md) — importing RETA cuotas from a bank export into Modelo 130.

**Invoices**
- [`docs/invoices/invoice-ocr.md`](docs/invoices/invoice-ocr.md) — AI extraction through local-llm-hub, extracted fields, EUR resolution for foreign-currency invoices.
- [`docs/invoices/invoice-ledger.md`](docs/invoices/invoice-ledger.md) — review and correction with field locks, exchange-rate differences, the Invoice Explorer.
- [`docs/invoices/duplicate-review.md`](docs/invoices/duplicate-review.md) — the five duplicate / receipt / out-of-period detectors and how exclusions apply.
- [`docs/invoices/vendor-registry.md`](docs/invoices/vendor-registry.md) — `vendors.json`: matching, defaults, applying, spreadsheet import.
- [`docs/tax/fixed-assets.md`](docs/tax/fixed-assets.md) — depreciation, capital-goods VAT and the regularisation register.
- [`docs/invoices/invoice-upload.md`](docs/invoices/invoice-upload.md) — uploading invoice PDFs to the accounting partner API (IntegraLOOP/BILOOP).

**Runtime**
- [`docs/app/performance-caching.md`](docs/app/performance-caching.md) — which Streamlit loaders are cached and when to refresh.
