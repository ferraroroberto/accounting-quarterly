# Start here: install and run Stripe Accounting

This page takes the dashboard from a fresh clone to a running app, one step at a time. Each step has a command, a check that it worked, and what to do if it did not. How the app works once it runs: [quick-reference.md](quick-reference.md).

The commands are for Windows PowerShell, run from the repository folder. On macOS or Linux the interpreter is `.venv/bin/python` in place of `.\.venv\Scripts\python.exe`.

## 1. Check the prerequisites

You need `git` and Python 3.11 or newer.

```powershell
git --version
py -3 --version
```

- **Check:** both print a version, and Python is 3.11 or newer.
- **If it fails:** install the missing tool from <https://git-scm.com/downloads> or <https://www.python.org/downloads/>, open a new terminal and run the check again.

## 2. Clone and set up

Put this repository's clone address (the **Code** button on its web page) in place of `REPOSITORY-ADDRESS`.

```powershell
git clone "REPOSITORY-ADDRESS" accounting
cd accounting
py -3 -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

On macOS or Linux, create the environment with `python3 -m venv .venv`.

- **Check:** `& .\.venv\Scripts\python.exe -c "import streamlit, stripe, pandas; print('ok')"` prints `ok`.
- **If it fails:** `pip` names the package that did not install, usually because of the network or an older Python. Fix that and run the `pip install` line again.

## 3. Configure

Create the two files the app reads, plus `.env` and the two optional ones, from their samples. A file that already exists is left alone.

```powershell
foreach ($name in "config.json", "classification_rules.json", "vendors.json", "divergences.json", ".env") {
    if (-not (Test-Path $name)) { Copy-Item "$name.example" $name }
}
```

On macOS or Linux: `for f in config.json classification_rules.json vendors.json divergences.json .env; do [ -f "$f" ] || cp "$f.example" "$f"; done`.

Review these before using the figures:

- `config.json` → `app.invoice_in_dir` and `app.invoice_out_dir`: where the expense and income invoice PDFs are.
- `config.json` → `tax`: `activity_start_date`, `vat_registered` and `oss_registered` (see [tax-obligations.md](tax/tax-obligations.md)).
- `classification_rules.json`: the activity and geography rules (see [classification.md](invoices/classification.md)).
- `vendors.json` and `divergences.json` hold sample entries to replace with your own ([vendor-registry.md](invoices/vendor-registry.md), [reconciliation.md](quarter-close/reconciliation.md)).

- **Check:** `& .\.venv\Scripts\python.exe -c "from src.config import load_config; from src.classify.rules_engine import load_rules; load_config(); load_rules(); print('ok')"` prints `ok`.
- **If it fails:** `Config file not found` means the copy did not run from the repository folder. A `JSONDecodeError` names the line of a typing mistake in the file you edited.

## 4. Secrets (human)

The owner opens `.env` and types the values.

- `STRIPE_API_KEY` (needed to fetch payments): a restricted key with **Read charges**, from <https://dashboard.stripe.com/apikeys>.
- `ACCOUNTING_*` (optional): only to upload invoices to the accounting partner, which issues them ([invoice-upload.md](invoices/invoice-upload.md)). Leave the sample values if you do not use it.

Invoice OCR needs no key: it calls a local-llm-hub on `http://127.0.0.1:8000`, which is a separate program ([invoice-ocr.md](invoices/invoice-ocr.md)). The rest of the app works without it.

- **Check:** `Select-String -Path .env -Pattern '^STRIPE_API_KEY=(sk|rk)_(live|test)_[A-Za-z0-9]' -Quiet` prints `True`, without showing the key.
- **If it fails:** it prints nothing or `False`: the line is missing or still holds the sample `...`. Without a key the dashboard opens, but a Stripe fetch reports an error.

## 5. Start the app

```powershell
& .\.venv\Scripts\python.exe -m streamlit run app/streamlit_app.py
```

On Windows `.\launch_app.bat` runs the same app. Leave the terminal open; `Ctrl+C` stops the app. The first run on a computer may ask for an email address in the terminal: press `Enter` to leave it blank.

Streamlit listens on every network interface and the app has no sign-in, so other computers on the network can open it. Add `--server.address 127.0.0.1` to the command to keep it to this computer.

- **Check:** the terminal prints a `Local URL`, normally `http://localhost:8501` (with `--server.address 127.0.0.1` it prints `URL: http://127.0.0.1:8501`), and that page shows the dashboard with **Stripe Accounting** in the sidebar.
- **If it fails:** read the error in the terminal or in `data/logs/stripe_automation.log`. If another program holds port 8501, Streamlit picks the next free one, so open the URL it printed.

## Next

- How the app works behind the screens: [quick-reference.md](quick-reference.md).
- Close a quarter: [quarter-close-runbook.md](quarter-close/quarter-close-runbook.md).
- Update: stop the app, run `git pull`, run the `pip install` line of step 2, start it again. Your configuration, `.env` and data are git-ignored, so an update leaves them in place.
- Move to another computer: follow this page there, then copy over the files listed under "Where state lives" in [quick-reference.md](quick-reference.md).

## For an agent

Work the steps in order and run each success check before the next step. Stop and ask the owner at every step marked **human**: step 4 (the Stripe key and any accounting partner credentials). In step 3, ask the owner for the invoice folders and tax settings instead of guessing them. Never invent a secret, never write a value into `.env` the owner has not given, never print `.env`, and never delete a file to get past a failed step.
