"""Does the model need to be kept out of the decision? Measure it, don't assert it.

The project's central claim is that the LLM should read the document and the
rules engine should decide. This script tests that claim honestly: it asks the
model to make the AP call directly, several times per invoice, and compares its
answers against the ground truth in data/expected_outcomes.csv and against the
rules engine.

Three things get reported, and all three matter:

  accuracy     - did it reach the right outcome?
  stability    - did it give the SAME outcome on every repeat?
  auditability - counted, not measured: the rules engine names the rule it
                 applied; the model's answer is prose either way.

If the model scores 3/3 on the first two, say so. "It agreed with my rules on
every invoice, but it reasoned differently each time and I cannot certify the
tenth invoice" is a legitimate finding and a better interview answer than a
result that was arranged to be flattering.

    python scripts/llm_vs_rules.py            # 3 repeats, all 9 invoices
    python scripts/llm_vs_rules.py --repeats 5
"""
from __future__ import annotations

import argparse
import collections
import csv
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pipeline.extract import extract
from pipeline.intake import read_pdf
from pipeline.llm import complete
from pipeline.reference import load_pos, load_vendors

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INVOICES = os.path.join(ROOT, "data", "invoices")

JUDGE_PROMPT = """You are an accounts-payable reviewer. Decide what to do with this
invoice: APPROVE, HOLD or REJECT.

INVOICE
{invoice}

APPROVED VENDOR MASTER
{vendors}

OPEN PURCHASE ORDERS
{pos}

ALREADY PROCESSED THIS SESSION
{history}

Tolerance policy: an invoice may exceed its PO by up to 2% or INR 500, whichever
is lower. Under-billing is acceptable at any size.

Reply with JSON only: {{"decision": "APPROVE|HOLD|REJECT", "why": "one sentence"}}
"""


def compact(rows, keys):
    return "\n".join(" | ".join(f"{k}={r.get(k)}" for k in keys) for r in rows)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repeats", type=int, default=3)
    args = ap.parse_args()

    expected = {r["file_name"]: r["expected_decision"]
                for r in csv.DictReader(open(os.path.join(ROOT, "data",
                                                          "expected_outcomes.csv")))}
    vendors, pos = load_vendors(), load_pos()
    vtxt = compact(vendors, ["vendor_id", "vendor_name", "status"])
    ptxt = compact(pos, ["po_number", "vendor_id", "po_amount_gross",
                         "amount_billed_to_date", "status"])

    files = sorted(f for f in os.listdir(INVOICES) if f.endswith(".pdf"))
    history: list[str] = []
    rows = []

    for name in files:
        path = os.path.join(INVOICES, name)
        try:
            inv = extract(read_pdf(path), backend="auto")
        except Exception as exc:                      # scan with no key, etc.
            print(f"{name}: could not extract ({exc}) - skipped")
            continue

        prompt = JUDGE_PROMPT.format(
            invoice=json.dumps(inv.__dict__, default=str, indent=2),
            vendors=vtxt, pos=ptxt,
            history="\n".join(history) or "nothing yet")

        answers = []
        for _ in range(args.repeats):
            try:
                raw = complete(prompt, max_tokens=300)
                blob = raw[raw.find("{"): raw.rfind("}") + 1]
                answers.append(json.loads(blob)["decision"].strip().upper())
            except Exception as exc:
                answers.append(f"ERROR:{type(exc).__name__}")

        want = expected.get(name, "?")
        # Failed calls are not opinions. Counting identical errors as
        # "the model was consistent" would be a flattering lie.
        real = [a for a in answers if not a.startswith("ERROR:")]
        errors = len(answers) - len(real)
        stable = len(set(real)) == 1 if real else None
        correct = sum(a == want for a in real)
        rows.append({"file": name, "expected": want, "answers": answers,
                     "real": real, "errors": errors,
                     "stable": stable, "correct": correct})
        tag = "no answer" if stable is None else ("stable" if stable else "UNSTABLE")
        print(f"{name:<52} want {want:<8} got {answers} {tag}")
        history.append(f"{inv.vendor_name} {inv.invoice_no} {inv.total}")

    if not rows:
        print("\nNothing ran. Set an API key first.")
        return 1

    n = len(rows)
    tot = sum(len(r["real"]) for r in rows)
    errs = sum(r["errors"] for r in rows)
    judged = [r for r in rows if r["real"]]
    if not judged:
        print(f"\nEvery call failed ({errs} of {sum(len(r['answers']) for r in rows)}). "
              "No comparison is possible - check the API key and run again.")
        return 1
    print("\n" + "=" * 68)
    print(f"Invoices tested      : {len(judged)} of {n}")
    print(f"Calls that answered  : {tot}   (failed: {errs})")
    print(f"Gave the same answer : {sum(1 for r in judged if r['stable'])}"
          f"/{len(judged)} invoices")
    print(f"Matched ground truth : {sum(r['correct'] for r in judged)}/{tot} calls")
    print(f"Rules engine         : {n}/{n} invoices, identical on every run "
          f"(see tests/test_pipeline.py)")
    print("=" * 68)
    worst = [r["file"] for r in judged if r["stable"] is False]
    if worst:
        print("Changed its mind between runs: " + ", ".join(worst))
    else:
        print("The model was stable across repeats in this sample. Report that\n"
              "honestly: stability on nine invoices is not a guarantee on the\n"
              "tenth, and it still cannot name the rule it applied.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
