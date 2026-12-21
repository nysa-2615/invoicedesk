# InvoiceDesk

**Zamp · AI Solutions Associate case study · PS-1 — Invoice processing, from PDF to decision**
Nysa Singh

An invoice PDF goes in. A decision comes out — **Approve**, **Hold**, or **Reject** — with
every step that led to it visible on screen.

> **The design decision this is built around:** the LLM reads the document and writes the
> explanation. Deterministic Python rules make the decision. An AP decision that changes
> between two runs of the same invoice is not usable in finance.

---

## Status

| Day | Work | State |
|---|---|---|
| **1** | Process map, decision rules, assumptions, test data | ✅ **done** |
| **2–3** | Full six-stage pipeline, running end to end | ✅ **done** |
| **4–5** | Four edge cases + 30 tests, all passing | ✅ **done** |
| **6** | Streamlit UI — live run view, batch, dashboard | ✅ **done** |
| 6 | Deploy to Streamlit Community Cloud | ☐ |
| 7 | Record the 5-minute video, submit | ☐ |

## Run the app

```bash
streamlit run app.py
```

Three screens:

- **Run** — one invoice, every stage painted as it executes, then the decision card with its reasons. A Hold can be resolved on screen (approve with override, reject, or request information); the override is recorded alongside the process's own decision, never instead of it.
- **Batch** — all nine in order. The duplicate and the over-billed PO only appear because of what ran before them, so this is the clearest way to show the stateful logic.
- **Dashboard** — history, outcomes, and what the process has prevented in rupees.

## API key

Any one of these in a `.env` file in the project root. The pipeline picks up whichever is present.

```bash
GOOGLE_API_KEY=...        # free, from aistudio.google.com/apikey — supports vision
ANTHROPIC_API_KEY=...
OPENAI_API_KEY=...
```

`.env` is in `.gitignore`. On Streamlit Community Cloud, paste the key into **Secrets**
instead — never into the code.

## Run it from the terminal

```bash
python cli.py --all --reset      # process all nine, from a clean history
python cli.py --history          # what has been processed
pytest -q                        # 25 tests
```

`--reset` clears the run history. Do that before any demo: invoices 02→03 and 04→05
are stateful pairs, and the duplicate only reads as a duplicate if the original ran first.

**Extraction backends** — `--backend auto` (default) uses Claude when `ANTHROPIC_API_KEY`
is set and falls back to a regex parser otherwise.

| Backend | What it is |
|---|---|
| `llm` | Claude reads the document; vision for scans. The real path. |
| `heuristic` | Regex over the extracted text. No API key. Reads the 8 text PDFs exactly — and **cannot** read the scan, which is the point: it shows where the model earns its place. |
| `cache` | Replays a previous LLM extraction from `data/extraction_cache.json`. The demo-day safety net if the API is slow or down. |

Without an API key, invoice 06 is held at rule R0 ("document could not be read") rather
than at R6 — the process degrades instead of crashing. With a key it goes through vision
and becomes edge case 2 properly.

## Running it locally

See **[SETUP.md](SETUP.md)** — virtual environment, dependencies, and how to verify the test data.

## Read these in order

1. **[docs/PROCESS_MAP.md](docs/PROCESS_MAP.md)** — the six stages, the decision points, who the user is
2. **[docs/RULES.md](docs/RULES.md)** — the decision table, top to bottom, first match wins
3. **[docs/EDGE_CASES.md](docs/EDGE_CASES.md)** — the four edge cases and why each one was chosen
4. **[docs/ASSUMPTIONS.md](docs/ASSUMPTIONS.md)** — twelve stated assumptions and what would change if each is wrong
5. **[docs/DAY1_EMAIL.md](docs/DAY1_EMAIL.md)** — the Day 1 email

## Test data

All synthetic, generated deterministically. Zamp's FAQ permits this explicitly.

```bash
python3 scripts/make_invoices.py
```

| File | What it is |
|---|---|
| `data/vendors.csv` | 6 vendors — 1 blocked, 1 foreign-currency, alias lists for fuzzy matching |
| `data/purchase_orders.csv` | 10 POs — one closed, one with a negotiated wider tolerance |
| `data/invoices/*.pdf` | 9 invoices in 3 layouts; one is a genuine image-only scan |
| `data/expected_outcomes.csv` | Ground truth: expected decision + reason for each invoice. Drives the tests. |

| Invoice | Total (INR) | Expected |
|---|---:|---|
| 01 · Shakti, clean, explicit PO | 2,03,314 | APPROVE — happy path |
| 02 · BlueQuill `INV-0042` | 45,076 | APPROVE — seeds the duplicate case |
| 03 · BlueQuill `42`, re-sent | 45,076 | REJECT — **edge 4**, duplicate |
| 04 · Orion, part 1 of PO-1043 | 60,180 | APPROVE |
| 05 · Orion, part 2 of PO-1043 | 50,150 | HOLD — **edge 1**, PO over-billed |
| 06 · Nimbus, scanned, no invoice no. | 1,16,820 | HOLD — **edge 2**, low confidence |
| 07 · Shakti, tax-inclusive | 65,180 | APPROVE — **edge 3a**, ₹180 inside tolerance |
| 08 · BlueQuill, tax-inclusive | 30,900 | HOLD — **edge 3b**, ₹900 over |
| 09 · Zenith, blocked vendor | 72,000 | REJECT |

Invoice 06 extracts **0 characters** of text — it has to go through the vision path.
Verify:

```bash
python3 -c "import pdfplumber;print(len(pdfplumber.open('data/invoices/06_edge_scanned_no_invoice_no_nimbus.pdf').pages[0].extract_text() or ''))"
```

## Demo order

Invoices 02 → 03 and 04 → 05 are **stateful pairs** — the second only behaves correctly if
the first has run. Run them in file-name order. The UI will carry a **Reset history**
button that clears the SQLite run log and restores `amount_billed_to_date`, so the demo
can be repeated cleanly in front of an interviewer.

## Stack

Python · Streamlit · pdfplumber · Claude API (extraction + explanation) · pandas · SQLite
· reportlab (test data) · pytest. Deployed on Streamlit Community Cloud. API key in
Streamlit secrets, never in the repo.

## Layout

```
invoicedesk/
├── README.md
├── docs/        PROCESS_MAP · RULES · EDGE_CASES · ASSUMPTIONS · DAY1_EMAIL
├── data/        vendors.csv · purchase_orders.csv · expected_outcomes.csv · invoices/
├── scripts/     make_invoices.py
├── pipeline/    intake · extract · validate · match · duplicates · decide   (day 2+)
└── tests/       one test per edge case                                      (day 4+)
```
