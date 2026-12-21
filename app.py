"""
InvoiceDesk - Streamlit interface.

Three screens:
  Run          one invoice, with every stage shown as it executes
  Batch        all nine in sequence, which is how the stateful edge cases surface
  Dashboard    history, outcomes, and what the process has actually prevented

    streamlit run app.py
"""
from __future__ import annotations

import glob
import json
import os
import time
from decimal import Decimal

import streamlit as st

# Streamlit Community Cloud has no .env file - the key is entered in the app's
# Secrets box and arrives as st.secrets. Copy it into the environment before the
# pipeline is imported, so the same code path works locally and when deployed.
try:
    for _k in ("GOOGLE_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY",
               "OPENAI_API_KEY", "PREFER_IPV4"):
        if _k in st.secrets:
            os.environ.setdefault(_k, str(st.secrets[_k]))
except Exception:
    pass                      # no secrets file locally, which is normal

from pipeline import llm
from pipeline.intake import page_image_png
from pipeline.models import STATUS_FAIL, STATUS_PASS, STATUS_WARN, inr
from pipeline.run import run_invoice
from pipeline.store import Store

ROOT = os.path.dirname(os.path.abspath(__file__))
INVOICE_DIR = os.path.join(ROOT, "data", "invoices")

st.set_page_config(page_title="InvoiceDesk", page_icon="⬦", layout="wide")

TONE = {"APPROVE": ("#0f7b3d", "#e8f5ec"), "HOLD": ("#8a5a00", "#fdf3e0"),
        "REJECT": ("#a32020", "#fcebeb")}
DOT = {STATUS_PASS: "🟢", STATUS_WARN: "🟡", STATUS_FAIL: "🔴"}
STAGES = ["Intake", "Extract", "Validate", "Match", "Duplicate check", "Decide"]

st.markdown("""<style>
  .block-container {padding-top: 2.2rem; max-width: 1180px;}
  .verdict {padding: 1.1rem 1.4rem; border-radius: 10px; margin: .4rem 0 1rem 0;}
  .verdict h2 {margin: 0 0 .35rem 0; font-size: 1.45rem; letter-spacing: .02em;}
  .verdict p {margin: .2rem 0; font-size: .94rem; line-height: 1.5;}
  .stage {display:flex; gap:.7rem; align-items:baseline; font-size:.86rem;
          padding:.38rem 0; border-bottom:1px solid #eee;}
  .stage .nm {min-width:8.6rem; font-weight:600;
              font-family: ui-monospace, Menlo, Consolas, monospace;}
  .stage .dt {flex:1; color:#374151;}
  .stage .ms {color:#9ca3af; white-space:nowrap; font-variant-numeric:tabular-nums;}
  .muted {color: #6b7280; font-size: .85rem;}
  div[data-testid="stMetricValue"] {font-size: 1.5rem;}
</style>""", unsafe_allow_html=True)


@st.cache_resource
def get_store() -> Store:
    return Store()


store = get_store()


# ----------------------------------------------------------------- sidebar --
with st.sidebar:
    st.markdown("### ⬦ InvoiceDesk")
    st.caption("Invoice → decision, with the reasoning visible.")
    page = st.radio("View", ["Run", "Batch", "Dashboard"], label_visibility="collapsed")

    st.divider()
    provider, model = llm.active()
    if provider:
        st.success(f"Model: **{provider}** · `{model}`")
        default_backend = "auto"
    else:
        st.warning("No API key set — using the offline regex reader. "
                   "Scanned invoices cannot be read without a model.")
        default_backend = "heuristic"
    backend = st.selectbox(
        "Extraction", ["auto", "llm", "heuristic", "cache"],
        index=["auto", "llm", "heuristic", "cache"].index(default_backend),
        help="auto uses the model when a key is present. cache replays a previous "
             "extraction — the safety net for a live demo.")
    prose = st.toggle("Model-written explanation", value=bool(provider))

    st.divider()
    counts = store.counts()
    st.caption(f"History: {sum(counts.values())} runs")
    if st.button("Reset history", use_container_width=True):
        store.reset()
        st.rerun()
    st.caption("Reset before a demo — the duplicate and split-PO cases "
               "depend on what ran before.")


# ------------------------------------------------------------------ pieces --
def verdict_card(res):
    fg, bg = TONE[res.decision.outcome]
    reasons = "".join(f"<p>{r}</p>" for r in res.decision.reasons)
    st.markdown(
        f"""<div class="verdict" style="background:{bg};border-left:5px solid {fg}">
        <h2 style="color:{fg}">{res.decision.outcome}
        <span class="muted" style="font-weight:400">· rule {res.decision.rule_id}</span></h2>
        {reasons}<p class="muted"><b>Next:</b> {res.decision.next_step}</p></div>""",
        unsafe_allow_html=True)
    if res.decision.explanation:
        st.info(res.decision.explanation)


def facts_table(res):
    inv, m = res.invoice, res.match
    left, right = st.columns(2)
    with left:
        st.markdown("**Read from the document**")
        st.table({"Field": ["Vendor", "Invoice no.", "Date", "PO reference",
                            "Subtotal", "Tax", "Total", "Tax inclusive"],
                  "Value": [inv.vendor_name or "—", inv.invoice_no or "— none —",
                            inv.invoice_date or "—", inv.po_ref or inv.po_hint or "—",
                            inr(inv.subtotal), inr(inv.tax), inr(inv.total),
                            "yes" if inv.tax_inclusive else "no"]})
    with right:
        st.markdown("**Checked against the ledger**")
        st.table({"Field": ["Vendor record", "Vendor status", "Purchase order",
                            "Match confidence", "PO value", "Already billed",
                            "Remaining", "Variance", "Tolerance"],
                  "Value": [f"{m.vendor_id or '—'} ({m.vendor_match_method})",
                            m.vendor_status or "—", m.po_number or "— none —",
                            m.po_confidence, inr(m.po_amount), inr(m.billed_to_date),
                            inr(m.remaining),
                            inr(m.variance) + (f" ({m.variance_pct}%)"
                                               if m.variance_pct is not None else ""),
                            inr(m.tolerance)]})
    if res.checks:
        st.markdown("**Validation**")
        for c in res.checks:
            st.markdown(f"<div class='stage'><span>{DOT[c.status]}</span>"
                        f"<span class='nm'>{c.name}</span>"
                        f"<span class='dt'>{c.detail}</span></div>",
                        unsafe_allow_html=True)


def resolution_panel(res):
    """A hold that only says 'needs review' has moved work, not removed it."""
    if res.decision.outcome != "HOLD" or res.run_id is None:
        return
    st.markdown("#### Resolve this hold")
    st.caption("The process keeps its own decision. Your override is recorded "
               "alongside it, so the audit trail shows both.")
    action = st.radio("Action", ["Approve with override", "Reject",
                                 "Request information from the vendor"],
                      horizontal=True, key=f"act{res.run_id}")
    reason = st.text_input("Reason (recorded against your name)", key=f"rsn{res.run_id}",
                           placeholder="e.g. Budget owner approved the overage by email, 21 Dec")
    if st.button("Record decision", type="primary", key=f"btn{res.run_id}"):
        if not reason.strip():
            st.error("A reason is required — that is the point of the audit trail.")
        else:
            mapped = {"Approve with override": "APPROVE", "Reject": "REJECT",
                      "Request information from the vendor": "HOLD"}[action]
            store.resolve(res.run_id, mapped, reason.strip())
            st.success(f"Recorded: {mapped} — {reason.strip()}")


def live_run(path, label):
    """Runs the pipeline, painting each stage as it finishes. Timings shown are
    real; the pacing between them is for legibility."""
    slots = {name: st.empty() for name in STAGES}
    for name in STAGES:
        slots[name].markdown(
            f"<div class='stage' style='opacity:.45'><span>○</span>"
            f"<span class='nm'>{name}</span><span class='dt'>waiting…</span></div>",
            unsafe_allow_html=True)

    def on_stage(log):
        slots[log.name].markdown(
            f"<div class='stage'><span>{DOT[log.status]}</span>"
            f"<span class='nm'>{log.name}</span><span class='dt'>{log.detail}</span>"
            f"<span class='ms'>{log.ms} ms</span></div>", unsafe_allow_html=True)
        time.sleep(0.28)

    res = run_invoice(path, store, file_name=label, backend=backend,
                      use_llm_prose=prose, on_stage=on_stage)
    for name in STAGES:                       # stages never reached (extraction failed)
        if name not in [s.name for s in res.stages]:
            slots[name].markdown(
                f"<div class='stage' style='opacity:.4'><span>—</span>"
                f"<span class='nm'>{name}</span><span class='dt'>not reached</span></div>",
                unsafe_allow_html=True)
    return res


# -------------------------------------------------------------------- Run ---
if page == "Run":
    st.markdown("## Process an invoice")
    samples = sorted(glob.glob(os.path.join(INVOICE_DIR, "*.pdf")))
    c1, c2, c3 = st.columns([3, 1, 1])
    with c1:
        choice = st.selectbox("Sample invoice", [os.path.basename(p) for p in samples])
    with c2:
        st.write("")
        st.write("")
        go = st.button("Run", type="primary", use_container_width=True)
    with c3:
        st.write("")
        st.write("")
        if st.button("Reset", use_container_width=True,
                     help="Clear run history - do this if you re-run the same invoice"):
            store.reset()
            st.rerun()
    upload = st.file_uploader("…or upload your own PDF", type="pdf")

    if upload is not None:
        st.caption(f"Uploaded: {upload.name}")
        if st.button("Run uploaded invoice", type="primary"):
            data = upload.read()
            left, right = st.columns([3, 2])
            with left:
                res = live_run(data, upload.name)
                verdict_card(res)
                resolution_panel(res)
            with right:
                st.image(page_image_png(data, scale=1.4), caption=upload.name)
            facts_table(res)

    elif go:
        path = os.path.join(INVOICE_DIR, choice)
        left, right = st.columns([3, 2])
        with left:
            res = live_run(path, choice)
            verdict_card(res)
            resolution_panel(res)
        with right:
            with open(path, "rb") as f:
                st.image(page_image_png(f.read(), scale=1.4), caption=choice)
        facts_table(res)
    else:
        st.caption("Pick a sample and press Run. Invoices 02→03 and 04→05 are pairs — "
                   "the second only behaves correctly once the first has run.")


# ------------------------------------------------------------------ Batch ---
elif page == "Batch":
    st.markdown("## Batch run")
    st.caption("All nine, in order. The duplicate and the over-billed PO only appear "
               "because of what ran before them — which is the point.")
    if st.button("Run all nine from a clean history", type="primary"):
        store.reset()
        samples = sorted(glob.glob(os.path.join(INVOICE_DIR, "*.pdf")))
        bar = st.progress(0.0)
        rows = st.container()
        for i, path in enumerate(samples, 1):
            name = os.path.basename(path)
            res = run_invoice(path, store, file_name=name, backend=backend,
                              use_llm_prose=False)
            fg, bg = TONE[res.decision.outcome]
            with rows:
                st.markdown(
                    f"""<div style="background:{bg};border-left:4px solid {fg};
                    padding:.55rem .9rem;margin:.25rem 0;border-radius:6px">
                    <b style="color:{fg}">{res.decision.outcome}</b>
                    <span class="muted">· {res.decision.rule_id} ·</span>
                    {name}<br><span class="muted">{res.decision.reasons[0]}</span></div>""",
                    unsafe_allow_html=True)
            bar.progress(i / len(samples))
            time.sleep(0.15)
        st.success("Done — see the Dashboard for the totals.")


# -------------------------------------------------------------- Dashboard ---
else:
    st.markdown("## Dashboard")
    runs = store.all_runs()
    if not runs:
        st.info("Nothing processed yet. Run a batch first.")
        st.stop()

    imp = store.impact()
    c = st.columns(4)
    c[0].metric("Duplicate payment stopped", inr(imp["duplicate_blocked"]))
    c[1].metric("Over-billing caught", inr(imp["overbilling_caught"]))
    c[2].metric("Blocked-vendor spend stopped", inr(imp["blocked_vendor"]))
    c[3].metric("Decided without a human",
                f"{imp['auto_decided']}/{imp['total']}")
    st.caption("What the process has prevented, in money. This is the number an AP "
               "lead cares about — not extraction accuracy.")

    st.divider()
    counts = store.counts()
    k = st.columns(3)
    for col, label in zip(k, ["APPROVE", "HOLD", "REJECT"]):
        col.metric(label.title(), counts.get(label, 0))

    want = st.multiselect("Filter", ["APPROVE", "HOLD", "REJECT"], default=[])
    rows = [r for r in runs if not want or store.effective_decision(r) in want]

    st.dataframe(
        [{"#": r["id"], "Run at": r["created_at"][:16],
          "Vendor": r["vendor_name"] or "—", "Invoice": r["invoice_no"] or "—",
          "PO": r["po_number"] or "—",
          "Amount": inr(r["total"]) if r["total"] else "—",
          "Decision": r["decision"], "Rule": r["rule_id"],
          "Override": r["override_decision"] or "—",
          "File": r["file_name"]} for r in rows],
        use_container_width=True, hide_index=True)

    st.divider()
    pick = st.selectbox("Inspect a run",
                        [f"#{r['id']} · {r['file_name']}" for r in rows])
    if pick:
        rid = int(pick.split("·")[0].strip().lstrip("#"))
        row = store.get_run(rid)
        payload = json.loads(row["payload"])
        st.markdown(f"**{row['file_name']}** — {row['decision']} by rule {row['rule_id']}")
        if row["override_decision"]:
            st.warning(f"Overridden to **{row['override_decision']}** by "
                       f"{row['override_by']} on {row['override_at']}: "
                       f"{row['override_reason']}")
        for s in payload["stages"]:
            st.markdown(f"<div class='stage'><span>{DOT[s['status']]}</span>"
                        f"<span class='nm'>{s['name']}</span>"
                        f"<span class='dt'>{s['detail']}</span>"
                        f"<span class='ms'>{s['ms']} ms</span></div>",
                        unsafe_allow_html=True)
        with st.expander("Full trace (JSON)"):
            st.json(payload)
