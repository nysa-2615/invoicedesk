#!/usr/bin/env python3
"""
InvoiceDesk command-line runner.

    python cli.py --all                 process every sample, in order
    python cli.py data/invoices/01*.pdf process one file
    python cli.py --all --reset         clear history first (do this before a demo)
    python cli.py --all --backend llm   use Claude (needs ANTHROPIC_API_KEY)
    python cli.py --history             show what has been processed
"""
from __future__ import annotations

import argparse
import glob
import os
import sys

from pipeline.models import STATUS_FAIL, STATUS_PASS, STATUS_WARN, inr
from pipeline.run import run_invoice
from pipeline.store import Store

C = {"g": "\033[32m", "y": "\033[33m", "r": "\033[31m", "b": "\033[1m",
     "d": "\033[2m", "0": "\033[0m"}
if os.name == "nt" and not os.environ.get("WT_SESSION"):
    os.system("")                      # enable ANSI on older Windows consoles

MARK = {STATUS_PASS: f"{C['g']}[ok]{C['0']}", STATUS_WARN: f"{C['y']}[!]{C['0']} ",
        STATUS_FAIL: f"{C['r']}[x]{C['0']} "}
BADGE = {"APPROVE": f"{C['g']}{C['b']} APPROVE {C['0']}",
         "HOLD": f"{C['y']}{C['b']} HOLD {C['0']}",
         "REJECT": f"{C['r']}{C['b']} REJECT {C['0']}"}


def show(res):
    print(f"\n{C['b']}{os.path.basename(res.file_name)}{C['0']}")
    print("-" * 78)
    for s in res.stages:
        print(f"  {MARK[s.status]} {s.name:<16} {s.detail}  {C['d']}{s.ms}ms{C['0']}")
    inv, m = res.invoice, res.match
    if inv.total is not None:
        print(f"\n  {C['d']}{inv.vendor_name} · {inv.invoice_no or 'no number'} · "
              f"{inv.invoice_date} · {inr(inv.total)}{C['0']}")
    print(f"\n  {BADGE[res.decision.outcome]}  {C['d']}rule {res.decision.rule_id}{C['0']}")
    for r in res.decision.reasons:
        print(f"     {r}")
    print(f"     {C['d']}-> {res.decision.next_step}{C['0']}")
    if res.decision.explanation:
        print(f"\n  {res.decision.explanation}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="*")
    ap.add_argument("--all", action="store_true", help="process every sample invoice in order")
    ap.add_argument("--reset", action="store_true", help="clear run history first")
    ap.add_argument("--backend", default="auto", choices=["auto", "llm", "heuristic", "cache"])
    ap.add_argument("--no-prose", action="store_true", help="skip the LLM explanation")
    ap.add_argument("--history", action="store_true")
    a = ap.parse_args()

    store = Store()
    if a.reset:
        store.reset()
        print(f"{C['d']}run history cleared{C['0']}")

    if a.history:
        rows = store.all_runs()
        if not rows:
            print("no runs yet")
            return
        print(f"\n{'id':>3}  {'when':<17} {'vendor':<28} {'invoice':<15} {'amount':>16}  decision")
        print("-" * 96)
        for r in rows:
            print(f"{r['id']:>3}  {r['created_at'][:16]:<17} {(r['vendor_name'] or '-')[:27]:<28} "
                  f"{(r['invoice_no'] or '-'):<15} {inr(r['total']) if r['total'] else '-':>16}"
                  f"  {BADGE[r['decision']]}")
        print(f"\n{store.counts()}")
        return

    files = sorted(glob.glob("data/invoices/*.pdf")) if a.all else []
    for pat in a.files:
        files.extend(sorted(glob.glob(pat)))
    if not files:
        ap.print_help()
        sys.exit(1)

    results = []
    for f in files:
        results.append(run_invoice(f, store, file_name=f, backend=a.backend,
                                   use_llm_prose=not a.no_prose))
        show(results[-1])

    print("\n" + "=" * 78)
    for r in results:
        print(f"  {BADGE[r.decision.outcome]}  {os.path.basename(r.file_name)[:52]:<52} "
              f"{C['d']}{r.decision.rule_id}{C['0']}")
    print(f"\n  {store.counts()}")


if __name__ == "__main__":
    main()
