# Running this on your own machine

Needs Python 3.10 or newer. Check with `python3 --version` (on Windows: `python --version`).

## 1 · Unzip, then open a terminal in the folder

macOS / Linux:

    cd ~/Downloads/invoicedesk

Windows (PowerShell):

    cd $HOME\Downloads\invoicedesk

## 2 · Create a virtual environment

macOS / Linux:

    python3 -m venv .venv
    source .venv/bin/activate

Windows (PowerShell):

    python -m venv .venv
    .venv\Scripts\Activate.ps1

You should see `(.venv)` at the start of the prompt.

## 3 · Install the dependencies

    pip install -r requirements.txt

## 4 · Check it works — regenerate the test invoices

    python scripts/make_invoices.py

Expect nine lines of output ending in `-> APPROVE`, `-> HOLD` or `-> REJECT`, and nine
PDFs in `data/invoices/`. The files are deterministic: re-running overwrites them with
byte-identical copies, so this is safe to run any number of times.

## 5 · Confirm the scanned invoice really has no text

    python -c "import pdfplumber; print(len(pdfplumber.open('data/invoices/06_edge_scanned_no_invoice_no_nimbus.pdf').pages[0].extract_text() or ''))"

Should print `0`. That is the whole point of that file — it forces the vision path.

---

## Putting it on GitHub

You need this anyway: Streamlit Community Cloud deploys from a GitHub repo, and that
deployment is the "live and runnable" link in the submission.

    git init
    git add .
    git commit -m "Day 1: process map, decision rules, assumptions, test data"
    git branch -M main
    git remote add origin https://github.com/<your-username>/invoicedesk.git
    git push -u origin main

Create the empty repo at https://github.com/new first — no README, no .gitignore, it
already has both. Keep it **private** until Day 7.

## Before Day 2

You'll need an Anthropic API key from https://console.anthropic.com for the extraction
step. Put it in a file called `.env` in the project root:

    ANTHROPIC_API_KEY=sk-ant-...

`.env` is already in `.gitignore`. Never commit the key — and when you deploy, paste it
into Streamlit's **Secrets** box instead, not into the code.
