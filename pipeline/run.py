"""The orchestrator: six stages, one run, one trace."""
from __future__ import annotations

import os
import time
from datetime import datetime

from . import decide as decide_mod
from .duplicates import check_duplicate
from .extract import ExtractionUnavailable, extract
from .intake import read_pdf
from .match import match
from .models import (Decision, HOLD, RunResult, StageLog, STATUS_FAIL, STATUS_PASS,
                     STATUS_WARN, inr)
from .store import Store
from .validate import validate


def run_invoice(path_or_bytes, store: Store, file_name: str = "",
                backend: str = "auto", use_llm_prose: bool = True,
                on_stage=None, vendors=None, pos=None) -> RunResult:
    """Process one invoice. on_stage(StageLog) is called as each stage finishes,
    which is what drives the live run view.

    vendors / pos override the CSVs in data/ - that is how the UI runs an
    invoice against an uploaded ledger."""
    res = RunResult(file_name=file_name or str(path_or_bytes),
                    created_at=datetime.now().isoformat(timespec="seconds"))

    def stage(name):
        t0 = time.perf_counter()

        def done(status=STATUS_PASS, detail=""):
            log = StageLog(name, status, detail, int((time.perf_counter() - t0) * 1000))
            res.stages.append(log)
            if on_stage:
                on_stage(log)
            return log
        return done

    # 1 - intake
    done = stage("Intake")
    ik = read_pdf(path_or_bytes)
    done(STATUS_PASS if ik["source_type"] == "text" else STATUS_WARN,
         f"{ik['source_type']} PDF, {ik['char_count']} characters of extractable text"
         + ("" if ik["source_type"] == "text" else " - routing to the vision model"))

    # 2 - extract
    done = stage("Extract")
    try:
        res.invoice = extract(ik, backend=backend)
        res.invoice.source_type = ik["source_type"]
        done(STATUS_PASS, f"{res.invoice.extractor}: "
                          f"{sum(1 for v in vars(res.invoice).values() if v not in (None, [], ''))}"
                          f" fields read, {len(res.invoice.line_items)} line items")
    except ExtractionUnavailable as e:
        done(STATUS_FAIL, str(e))
        res.decision = Decision(HOLD, "R0", [f"The document could not be read: {e}"],
                                "Re-scan the invoice at a higher quality, or key it in by hand.")
        res.decision.explanation = decide_mod._plain(res.invoice, res.match, res.decision)
        res.run_id = store.save(res)
        return res

    # 3 - validate
    done = stage("Validate")
    res.checks = validate(res.invoice)
    bad = [c for c in res.checks if c.status == STATUS_FAIL]
    done(STATUS_FAIL if bad else STATUS_PASS,
         f"{len(res.checks)} checks, {len(bad)} failed"
         + (": " + "; ".join(c.name for c in bad) if bad else ""))

    # 4 - match
    done = stage("Match")
    res.match = match(res.invoice, billed_extra=store.billed_by_po(),
                      vendors=vendors, pos=pos)
    m = res.match
    done(STATUS_PASS if m.po_confidence == "HIGH" else STATUS_WARN,
         f"vendor {m.vendor_id or 'UNKNOWN'} ({m.vendor_match_method}), "
         f"PO {m.po_number or '-'} [{m.po_confidence}]"
         + (f", {inr(m.remaining)} remaining" if m.remaining is not None else ""))

    # 5 - duplicates
    done = stage("Duplicate check")
    res.duplicate = check_duplicate(res.invoice, res.match, store)
    done(STATUS_FAIL if res.duplicate.is_duplicate else STATUS_PASS, res.duplicate.basis)

    # 6 - decide
    done = stage("Decide")
    res.decision = decide_mod.decide(res.invoice, res.checks, res.match, res.duplicate)
    res.decision.explanation = decide_mod.explain(res.invoice, res.match, res.decision,
                                                  use_llm=use_llm_prose)
    done({"APPROVE": STATUS_PASS, "HOLD": STATUS_WARN, "REJECT": STATUS_FAIL}[res.decision.outcome],
         f"{res.decision.outcome} by rule {res.decision.rule_id}")

    res.run_id = store.save(res)
    return res
