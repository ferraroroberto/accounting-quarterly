# Project Instructions

Canonical instructions for AI coding agents working in this repository. Claude Code reads this file directly as project memory. Other agents (Cursor, Codex, etc.) reach it via the one-line `AGENTS.md` pointer.

## Streamlit conventions
*Apply only if this project uses Streamlit.*

- `st.set_page_config(layout="wide", page_title="...")` MUST be the first Streamlit call.
- Use `width="stretch"` (and `width="content"` where appropriate) in new and modified code. **Never** introduce new `use_container_width=True` — it is deprecated. When you touch existing code that uses `use_container_width`, migrate it.
- All mutable state in `st.session_state`. No module-level globals.
- `@st.cache_data` for DataFrames/files; `@st.cache_resource` for DB clients/models.
- Every widget needs a stable, explicit `key=`.
- UI code only in the UI directory (e.g. `app/`). Data logic stays in the non-UI package (e.g. `src/`). Never import `streamlit` from non-UI code.
- User feedback via `st.error()` / `st.warning()` / `st.success()`, not `st.write()`.
- **App layout:** main file (e.g. `app.py`) handles only page config, shared state, sidebar, and tab/radio routing. Each tab/mode lives in its own file exposing a `main(...)` (or `render_*`) function. Default to `st.tabs()`; use a sidebar radio only when asked.

## This repository
Streamlit dashboard and automation for classifying Stripe payments and producing quarterly Spanish tax reports.
See `README.md` for setup and usage; it indexes the feature docs under `docs/` (module layout: `docs/app/project-structure.md`).

## Gate ratchets

Each is a stage of `scripts/verify-before-ship.ps1` running a vendored script, configured in its `.fleet.toml` table; the rule, its exit codes and how to fix a hit are in `docs/<name>-ratchet.md`. Fix a finding instead of baselining it. Tests that pin a gate stage live in `tests/ratchets/`, because the flat `tests/` directory is at its module limit.

- `[static_ratchet]`: `docs/ratchets/code/static-ratchet.md`. Needs Node (`npx`) and `ruff` in `.venv`.
- `[comment_ratchet]`: `docs/ratchets/code/comment-ratchet.md`. `docstrings = true` and `history_phrases = true` are on, plus this repo's `extra_history_patterns` in `.fleet.toml`.
- `[docs_ratchet]`: `docs/ratchets/writing/docs-ratchet.md`.
- `[structure_ratchet]`: `docs/ratchets/code/structure-ratchet.md`. `docs/layout.md` holds the limits and says where new logic goes.
- `[instruction_ratchet]`: `docs/ratchets/writing/instruction-ratchet.md`.
- `[doc_refs_ratchet]`: `docs/ratchets/writing/doc-refs-ratchet.md`.
- `[dead_code_ratchet]`: `docs/ratchets/code/dead-code-ratchet.md`.
- `[conventions_ratchet]`: `docs/ratchets/code/conventions-ratchet.md`. Local: `must-use` holds outbound HTTP to `src/pooled_http.py`.
- `[runtime_write_ratchet]`: `docs/ratchets/safety/runtime-write-ratchet.md`. A write to a caller-named path goes through `src/storage/runtime_files.py`, which refuses a code-folder path; a marker is for a path fixed from outside the repo.
- `[request_budget_ratchet]`: `docs/ratchets/web/request-budget-ratchet.md`.
- `[personal_data_ratchet]`: `docs/ratchets/safety/personal-data-ratchet.md`. `LICENSE` alone is excluded; the baseline records findings already in the tree and only shrinks.
- `[glossary_ratchet]`: `docs/ratchets/writing/glossary-ratchet.md`.
- `[start_here_ratchet]`: `docs/ratchets/writing/start-here-ratchet.md`.
- `[port_host_ratchet]`: `docs/ratchets/machine/port-host-ratchet.md`.
- `[clean_tree_ratchet]`: `docs/ratchets/machine/clean-tree-ratchet.md`. The smoke is `scripts/clean_tree_smoke.py`.
- `[security_ratchet]`: `docs/ratchets/safety/security-ratchet.md`. semgrep, pip-audit and gitleaks are isolated tools on `PATH`.
## Internal architecture

[`docs/architecture.mmd`](docs/architecture.mmd) is a hand-authored Mermaid diagram of this repo's own internal structure — `src/` ingestion + the Spanish tax engine, `app/`'s Streamlit tabs, the SQLite store, and external dependencies (Stripe, Frankfurter, local-llm-hub, IntegraLOOP/BILOOP). Update it in the same PR as any material structural change (a module added/moved/renamed, a new external dependency, a new tab) — same anti-staleness contract as this repo's own `.fleet.toml` `description` field. It is not auto-generated and not covered by the pytest suite.

## Naming

Before naming anything, read the fleet glossary (`docs/fleet-glossary.md`) and this repo's `GLOSSARY.md`. The glossary ratchet (`fleet_ratchets.glossary_ratchet`) in the gate fails a new use of a word either lists under _Avoid_.
