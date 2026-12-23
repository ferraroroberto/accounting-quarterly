# Quick reference: how Stripe Accounting works

A local Streamlit dashboard that classifies Stripe payments and invoices and prepares the quarterly Spanish tax returns for a self-employed person to review and file. Installing it: [start-here.md](start-here.md).

## Processes

| Process | Started by | Does |
|---|---|---|
| Dashboard | `launch_app.bat`, or `& .\.venv\Scripts\python.exe -m streamlit run app/streamlit_app.py` | Serves the UI, reads and writes the database, calls Stripe and the ECB rate API |
| Quarter-close CLI | `scripts/close_quarter.py`, run by hand or by the `/close-quarter` skill | Runs one pipeline step and exits ([close-quarter-cli.md](quarter-close/close-quarter-cli.md)) |
| local-llm-hub (separate program) | Its own repository | Reads invoice PDFs for OCR |

Nothing runs on a schedule, and nothing is sent to the tax agency: filing is done by hand.

## Ports

| Port | Serves | Notes |
|---|---|---|
| 8501 | The dashboard | Streamlit's default; it takes the next free port when 8501 is busy and prints the URL. It listens on every network interface and has no sign-in; `--server.address 127.0.0.1` keeps it to this computer |
| 8000 | local-llm-hub | Only invoice OCR calls it; override with `LLM_HUB_BASE_URL` in `.env` |

## Where state lives

Paths are relative to the repository folder. All of it is git-ignored, so an update keeps it.

| State | Location | Kept across an update |
|---|---|---|
| Settings and rules | `config.json`, `classification_rules.json` | yes |
| Vendors and known divergences | `vendors.json`, `divergences.json` | yes |
| Notes for the accountant | `gestor_notes.md` | yes |
| Secrets | `.env` | yes, never committed |
| Database | `data/accounting.db` ([database.md](app/database.md)) | yes |
| Invoice PDFs | `app.invoice_in_dir`, `app.invoice_out_dir` and `app.archive_dir` in `config.json`; by default under `data/invoices/` | yes |
| Close outputs and input files | `tmp/`, including `tmp/close_quarter/` | yes |
| Logs | `data/logs/` (daily, 30 days) | yes |

## Restart matrix

| You changed | Restart |
|---|---|
| Code under `src/` or `app/` | The dashboard (stop it, then start it again) |
| `config.json`, `classification_rules.json` or `vendors.json` **by hand** | The dashboard: they are cached in the app process. Edits made in the app's own Configuration and Vendors tabs apply at once |
| `.env` **by hand** | The dashboard: it is read at start |
| `divergences.json`, `gestor_notes.md`, `data/accounting.db` | Nothing: read on use (click **↺ Refresh** where a tab caches for 5 minutes, see [performance-caching.md](app/performance-caching.md)) |
| Anything, for the CLI | Nothing: each `close_quarter.py` run is a new process that reads code and config again |

The app reports no build id, so restart it after pulling a change before calling the change live.

## Go deeper

- [project-structure.md](app/project-structure.md): every file and module.
- [layout.md](layout.md): where new code goes.
- [architecture.mmd](architecture.mmd): the internal structure as a diagram.
- [tax-conventions.md](tax/tax-conventions.md): every tax rule the engine applies.
- [quarter-close-runbook.md](quarter-close/quarter-close-runbook.md): the quarterly close, step by step.
