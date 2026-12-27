"""
InvoiceDesk - web interface.

Design rules this file follows, because the interface is part of the product:

  * Nothing a finance user cannot act on is shown by default. No model names,
    no backend switches, no JSON.
  * A result is computed once, when asked for, and then held. Moving between
    screens never re-runs the pipeline.
  * Colour carries one meaning only - the outcome - and is carried by text and
    a thin rule, not by filled blocks.
  * Every figure on screen is labelled in the words an AP executive uses.

    streamlit run app.py
"""
from __future__ import annotations

import re
import glob
import os
import time

import streamlit as st

# This must be the first Streamlit call in the file. Reading st.secrets can emit
# a message when no secrets file exists, and any output before set_page_config
# makes it illegal - which is exactly what happened when a machine without a
# secrets.toml ran this.
st.set_page_config(page_title="InvoiceDesk", page_icon="⬦", layout="wide")

# Streamlit Community Cloud has no .env file - the key is entered in the app's
# Secrets box and arrives as st.secrets. Copy it into the environment before the
# pipeline is imported, so the same code path works locally and when deployed.
# Absent locally, which is normal, so failure here is silent.
try:
    for _k in ("GOOGLE_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY",
               "OPENAI_API_KEY", "PREFER_IPV4"):
        try:
            _v = st.secrets[_k]
        except Exception:
            continue
        os.environ.setdefault(_k, str(_v))
except Exception:
    pass


from pipeline import llm
from pipeline.intake import page_image_png
from pipeline.reference import (PO_TEMPLATE, VENDOR_TEMPLATE, ReferenceDataError,
                                cross_check, load_pos, load_vendors,
                                pos_from_text, vendors_from_text)
from pipeline.models import STATUS_FAIL, STATUS_PASS, STATUS_WARN, inr, money
from pipeline.run import run_invoice
from pipeline.store import Store

ROOT = os.path.dirname(os.path.abspath(__file__))
INVOICE_DIR = os.path.join(ROOT, "data", "invoices")


# Status palette: fills from the validated status set, text in darker inks so a
# label never relies on the fill's contrast. Status always ships with a word,
# never colour alone.
FILL = {"APPROVE": "#0aac23", "HOLD": "#fbb315", "REJECT": "#dc3c3d"}
INK = {"APPROVE": "#006c10", "HOLD": "#845300", "REJECT": "#a3252c"}
TINT = {"APPROVE": "#eef9f0", "HOLD": "#fdf6e7", "REJECT": "#fdeeee"}
WORD = {"APPROVE": "Approved for payment", "HOLD": "Held for review",
        "REJECT": "Rejected"}
STAGES = ["Intake", "Extract", "Validate", "Match", "Duplicate check", "Decide"]
STEP_LABEL = {
    "Intake": "Open the document",
    "Extract": "Read the fields",
    "Validate": "Check the document",
    "Match": "Match to vendor and purchase order",
    "Duplicate check": "Check against earlier invoices",
    "Decide": "Apply the rules",
}
CONFIDENCE_WORDS = {
    "HIGH": "Certain — the purchase order number is printed on the invoice",
    "MEDIUM": "Likely — found by vendor and amount, no number matched",
    "AMBIGUOUS": "Unclear — more than one purchase order could be the parent",
    "NONE": "Not found",
}

st.markdown("""<style>
  @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');

  :root {
    --ink:#191919; --ink-2:#666666; --ink-3:#8b94a0;
    --line:#e7e7e7; --ring:rgba(11,11,11,.10);
    --surface:#ffffff; --plane:#f9f9f9;
    --good:#0aac23; --warn:#fbb315; --crit:#dc3c3d;
    --brand:#4338CA; --brand-soft:#eef0fd; --brand-deep:#312a9c;
    --good-ink:#006c10; --warn-ink:#845300; --crit-ink:#a3252c;
  }
  html, body, [class*="css"], button, input, select, textarea {
    font-family: Inter, -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    -webkit-font-smoothing: antialiased;
  }
  .stApp {background: var(--plane);}
  .block-container {padding-top:4.4rem; padding-bottom:5rem; max-width:1140px;}
  header[data-testid="stHeader"] {background:transparent; height:3rem;}
  h1,h2,h3,h4 {letter-spacing:-.016em; color:var(--ink);}

  /* page header band */
  .masthead {display:flex; align-items:flex-end; justify-content:space-between;
             gap:2rem; padding:0 0 1.1rem 0; margin-bottom:1.6rem;
             border-bottom:1px solid var(--line);}
  .masthead .t {font-size:1.65rem; font-weight:700; letter-spacing:-.022em;
                color:var(--ink); line-height:1.2; padding-bottom:.1rem;}
  .masthead .s {font-size:.9rem; color:var(--ink-2); margin-top:.4rem;
                max-width:60ch; line-height:1.5;}
  .chip {display:inline-flex; align-items:center; gap:.45rem; font-size:.76rem;
         font-weight:500; color:var(--ink-2); background:var(--surface);
         border:1px solid var(--ring); border-radius:99px; padding:.34rem .75rem;
         white-space:nowrap;}


  /* surfaces */
  .card {border:1px solid var(--ring); border-radius:12px; padding:1.2rem 1.3rem;
         background:var(--surface); height:100%;}
  .card h4 {margin:0 0 .9rem 0; font-size:.7rem; font-weight:600;
            letter-spacing:.1em; text-transform:uppercase; color:var(--ink-3);}

  .row {display:flex; justify-content:space-between; gap:1.25rem;
        padding:.5rem 0; border-bottom:1px solid #f2f3f4; font-size:.89rem;}
  .row:last-child {border-bottom:none;}
  .row .k {color:var(--ink-2);}
  .row .v {font-weight:600; color:var(--ink); text-align:right;
           font-variant-numeric:tabular-nums;}
  .row.lead .v {font-size:1.02rem;}

  /* verdict */
  .verdict {border:1px solid var(--ring); border-radius:12px; background:var(--surface);
            padding:1.4rem 1.5rem; margin-bottom:.9rem; position:relative;
            overflow:hidden;}
  .verdict:before {content:""; position:absolute; left:0; top:0; bottom:0; width:3px;}
  .pill {display:inline-flex; align-items:center; gap:.5rem; font-size:.74rem;
         font-weight:600; letter-spacing:.07em; text-transform:uppercase;
         border-radius:99px; padding:.34rem .7rem; border:1px solid transparent;}
  .pill i {width:.46rem; height:.46rem; border-radius:50%; display:inline-block;}
  .verdict .hl {font-size:1.42rem; font-weight:700; letter-spacing:-.02em;
                margin:.85rem 0 0 0;}
  .verdict p {margin:.5rem 0 0 0; font-size:.93rem; color:#39414d; line-height:1.62;
              max-width:78ch;}
  .verdict .next {margin-top:1rem; padding-top:.85rem; border-top:1px solid #f2f3f4;
                  font-size:.89rem; color:#39414d;}
  .verdict .next b {color:var(--ink-3); font-weight:600; letter-spacing:.05em;
                    text-transform:uppercase; font-size:.7rem; margin-right:.6rem;}

  /* figure strip */
  .figs {display:grid; grid-template-columns:repeat(3,1fr); gap:1px;
         background:var(--ring); border:1px solid var(--ring); border-radius:12px;
         overflow:hidden; margin-bottom:1.2rem;}
  .fig {background:var(--surface); padding:1rem 1.2rem;}
  .fig .l {font-size:.68rem; font-weight:600; letter-spacing:.1em;
           text-transform:uppercase; color:var(--ink-3);}
  .fig .n {font-size:1.46rem; font-weight:650; color:var(--ink); margin-top:.3rem;
           font-variant-numeric:tabular-nums; letter-spacing:-.02em;}
  .fig .sub {font-size:.78rem; color:var(--ink-2); margin-top:.2rem;}

  /* stat tiles */
  .hero {border:1px solid var(--ring); border-radius:14px; background:var(--surface);
         padding:1.5rem 1.6rem; height:100%;}
  .hero .l {font-size:.67rem; font-weight:600; letter-spacing:.09em;
            text-transform:uppercase; color:var(--ink-3);}
  .hero .n {font-size:clamp(1.9rem, 3.4vw, 2.6rem); font-weight:680; color:var(--ink);
            letter-spacing:-.03em; font-variant-numeric:tabular-nums;
            line-height:1.05; margin:.55rem 0 .3rem;}
  .hero .sub {font-size:.82rem; color:var(--ink-2);}
  .brk {margin-top:1.3rem; border-top:1px solid var(--line); padding-top:.3rem;}
  .brk .r {display:flex; align-items:baseline; gap:.6rem; padding:.52rem 0;
           border-bottom:1px solid var(--line); font-size:.85rem;}
  .brk .r:last-child {border-bottom:none;}
  .brk .r i {width:.46rem; height:.46rem; border-radius:50%; flex:none;}
  .brk .r .t {color:var(--ink); flex:1;}
  .brk .r .c {color:var(--ink-3); font-size:.76rem;}
  .brk .r .v {font-variant-numeric:tabular-nums; font-weight:600; color:var(--ink);}
  .rate {border:1px solid var(--ring); border-radius:14px; background:var(--surface);
         padding:1.25rem 1.4rem; margin-top:.75rem;}
  .rate .bar {height:6px; border-radius:3px; background:#eceef1; overflow:hidden;
              margin:.7rem 0 .55rem;}
  .rate .bar span {display:block; height:100%; background:var(--good);
                   border-radius:3px;}
  .tile {border:1px solid var(--ring); border-radius:12px; background:var(--surface);
         padding:1.1rem 1.15rem; min-height:134px; display:flex;
         flex-direction:column; justify-content:space-between; position:relative;
         overflow:hidden;}
  .tile:before {content:""; position:absolute; left:0; right:0; top:0; height:2px;
                background:var(--accent, var(--brand)); opacity:.75;}
  .tile .l {font-size:.67rem; font-weight:600; letter-spacing:.09em;
            text-transform:uppercase; color:var(--ink-3); line-height:1.45;}
  .tile .n {font-size:clamp(1.15rem, 2vw, 1.6rem); font-weight:650; color:var(--ink);
            margin-top:.5rem; font-variant-numeric:tabular-nums;
            letter-spacing:-.024em; line-height:1.1; word-break:break-word;}
  .tile .s {font-size:.76rem; color:var(--ink-2); margin-top:.35rem;}

  /* segmented distribution bar */
  .segwrap {border:1px solid var(--ring); border-radius:12px; background:var(--surface);
            padding:1.2rem 1.3rem;}
  .seg {display:flex; height:14px; gap:2px; margin:.2rem 0 1rem 0;}
  .seg span:first-child {border-radius:7px 0 0 7px;}
  .seg span:last-child {border-radius:0 7px 7px 0;}
  .seg span:only-child {border-radius:7px;}
  .legend {display:flex; flex-wrap:wrap; gap:1.6rem;}
  .legend div {display:flex; align-items:center; gap:.5rem; font-size:.84rem;
               color:var(--ink-2);}
  .legend i {width:.6rem; height:.6rem; border-radius:3px; display:inline-block;}
  .legend b {color:var(--ink); font-weight:650; font-variant-numeric:tabular-nums;}

  /* steps */
  .step {display:flex; gap:.9rem; align-items:baseline; padding:.46rem 0;
         border-bottom:1px solid #f4f6f7; font-size:.86rem;}
  .step:last-child {border-bottom:none;}
  .step .mk {width:.5rem; height:.5rem; border-radius:50%; flex:none;
             transform:translateY(-1px);}
  .step .nm {min-width:15rem; color:var(--ink); font-weight:500;}
  .step .dt {flex:1; color:var(--ink-2); font-size:.825rem;}
  .step .ms {color:#aeb5bf; font-size:.76rem; white-space:nowrap;
             font-variant-numeric:tabular-nums;}

  .note {color:var(--ink-2); font-size:.82rem; line-height:1.6;}
  .lede {color:var(--ink-2); font-size:.93rem; margin:-.3rem 0 1.5rem; max-width:64ch;
         line-height:1.6;}

  section[data-testid="stSidebar"] {width:17rem !important; background:var(--surface);
                                    border-right:1px solid var(--line);}
  section[data-testid="stSidebar"] h4 {color:var(--brand); letter-spacing:-.01em;}
  .stButton button[kind="primary"] {background:var(--brand); border-color:var(--brand);
                                    font-weight:550; letter-spacing:.005em;}
  .stButton button[kind="primary"]:hover {background:var(--brand-deep);
                                          border-color:var(--brand-deep);}
  .stButton button[kind="primary"]:disabled,
  .stButton button[kind="primary"][disabled] {background:#eceef1 !important;
      border-color:#e3e6ea !important; color:#a8aeb8 !important;}
  .segwrap, .tile, .figs, .card, .verdict {box-shadow:0 1px 2px rgba(16,24,40,.04);}
  section[data-testid="stSidebar"] .block-container {padding-top:2rem;}
  div[data-testid="stDataFrame"] {border-radius:10px;}
</style>""", unsafe_allow_html=True)


@st.cache_resource
def get_store() -> Store:
    return Store()


store = get_store()

if "vendors" not in st.session_state:
    st.session_state.vendors = load_vendors()
    st.session_state.vendors_src = "sample data"
if "pos" not in st.session_state:
    st.session_state.pos = load_pos()
    st.session_state.pos_src = "sample data"
if "result" not in st.session_state:
    st.session_state.result = None          # (RunResult, pdf bytes, label, note)


def ledger():
    return st.session_state.vendors, st.session_state.pos


PAGES = ["New invoice", "Invoice inbox", "Suppliers & orders",
         "Dashboard"]

with st.sidebar:
    st.markdown("#### ⬦ InvoiceDesk")
    st.caption("Accounts payable")
    st.write("")
    page = st.radio("Section", PAGES, label_visibility="collapsed")

# Chosen once, here, rather than offered as a control. "auto" uses the model
# when a key is configured and the offline reader when it is not.
BACKEND = "auto"
PROSE = bool(llm.active()[0])


# --------------------------------------------------------------- fragments --
def masthead(title, subtitle, chip=""):
    st.markdown(
        f"<div class='masthead'><div><div class='t'>{title}</div>"
        f"<div class='s'>{subtitle}</div></div>"
        + (f"<div class='chip'>{chip}</div>" if chip else "")
        + "</div>", unsafe_allow_html=True)


def tiles(items):
    """label, value, sub-line, accent. The sub-line is what stops a large figure
    from being a number with no story attached to it."""
    cols = st.columns(len(items), gap="small")
    for col, (label, value, sub, accent) in zip(cols, items):
        col.markdown(f"<div class='tile' style='--accent:{accent}'>"
                     f"<div><div class='l'>{label}</div>"
                     f"<div class='n'>{value}</div></div>"
                     f"<div class='s'>{sub}</div></div>", unsafe_allow_html=True)


def outcome_bar(counts):
    """One segmented bar: three mutually exclusive states summing to the whole.

    Status colours, each carrying a written label and a count, so identity never
    rests on hue alone.
    """
    order = [("APPROVE", "Ready to pay"), ("HOLD", "Awaiting a person"),
             ("REJECT", "Stopped")]
    total = sum(counts.get(k, 0) for k, _ in order) or 1
    seg = "".join(
        f"<span style='flex:{counts.get(k, 0)};background:{FILL[k]}'></span>"
        for k, _ in order if counts.get(k, 0))
    legend = "".join(
        f"<div><i style='background:{FILL[k]}'></i>{w} <b>{counts.get(k, 0)}</b>"
        f"<span style='color:#8b94a0'>&nbsp;·&nbsp;"
        f"{counts.get(k, 0) / total * 100:.0f}%</span></div>"
        for k, w in order)
    st.markdown(f"<div class='segwrap'><div class='l' style='font-size:.7rem;"
                f"font-weight:600;letter-spacing:.1em;text-transform:uppercase;"
                f"color:#8b94a0'>Outcome of every invoice processed</div>"
                f"<div class='seg'>{seg}</div><div class='legend'>{legend}</div>"
                f"</div>", unsafe_allow_html=True)


def _rows(pairs):
    return "".join(
        f"<div class='row{' lead' if lead else ''}'><span class='k'>{k}</span>"
        f"<span class='v'>{v}</span></div>"
        for k, v, lead in ((p + (False,))[:3] for p in pairs))


def card(title, pairs, note=""):
    st.markdown(f"<div class='card'><h4>{title}</h4>{_rows(pairs)}"
                + (f"<p class='note' style='margin-top:.9rem'>{note}</p>" if note else "")
                + "</div>", unsafe_allow_html=True)


def verdict(res):
    d = res.decision
    ink, fill, tint = INK[d.outcome], FILL[d.outcome], TINT[d.outcome]
    reasons = "".join(f"<p>{r}</p>" for r in d.reasons)
    st.markdown(
        f"<div class='verdict' style='--b:{fill}'>"
        f"<style>.verdict:before{{background:{fill}}}</style>"
        f"<span class='pill' style='background:{tint};color:{ink};"
        f"border-color:{fill}33'><i style='background:{fill}'></i>Decision</span>"
        f"<div class='hl' style='color:{ink}'>{WORD[d.outcome]}</div>"
        f"{reasons}"
        f"<div class='next'><b>Next</b>{d.next_step}</div></div>",
        unsafe_allow_html=True)


def human(detail: str) -> str:
    """Stage detail as an accounts-payable clerk would say it.

    The pipeline logs for engineers - model names, character counts, cache
    state. None of that belongs on the screen a finance team uses, but the
    stages themselves do: the brief asks for a live view of each one.
    """
    d = detail or ""
    d = re.sub(r"^[a-z]+:[\w.\-]+ \(cached\): ", "", d)
    d = re.sub(r"^[a-z]+:[\w.\-]+: ", "", d)
    d = re.sub(r"^text PDF, [\d,]+ characters of extractable text",
               "Readable PDF", d)
    d = re.sub(r"^image PDF.*", "Scanned paper - read from the image", d)
    d = re.sub(r"(\d+) checks, 0 failed", r"\1 checks, none failed", d)
    d = re.sub(r"vendor (\w+) \(exact\)", "supplier recognised", d)
    d = re.sub(r"vendor (\w+) \(fuzzy[^)]*\)", "supplier matched by name", d)
    d = re.sub(r" \[HIGH\]", "", d)
    d = re.sub(r" \[(MEDIUM|LOW|AMBIGUOUS)\]",
               lambda m: f" ({m.group(1).lower()} confidence)", d)
    d = re.sub(r"no prior run matches key '[^']*'", "no earlier invoice matches", d)
    d = re.sub(r"^(APPROVE|HOLD|REJECT) by rule \w+$",
               lambda m: WORD[m.group(1)].lower(), d)
    return d


def step_row(name, detail, ms, status):
    colour = {STATUS_PASS: "#cfd6dd", STATUS_WARN: "#d9a441",
              STATUS_FAIL: "#c0544e"}.get(status, "#cfd6dd")
    return (f"<div class='step'><span class='mk' style='background:{colour}'></span>"
            f"<span class='nm'>{STEP_LABEL.get(name, name)}</span>"
            f"<span class='dt'>{human(detail)}</span>"
            + (f"<span class='ms'>{ms} ms</span>" if ms != "" else "")
            + "</div>")


def run_live(path_or_bytes, label):
    """Runs the pipeline once, drawing each step as it completes."""
    st.markdown("<h4 style='font-size:.74rem;font-weight:700;letter-spacing:.09em;"
                "text-transform:uppercase;color:#8b94a0;margin:0 0 .5rem'>"
                "Processing</h4>", unsafe_allow_html=True)
    slots = {n: st.empty() for n in STAGES}
    for n in STAGES:
        slots[n].markdown(
            f"<div class='step' style='opacity:.4'>"
            f"<span class='mk' style='background:#e3e6ea'></span>"
            f"<span class='nm'>{STEP_LABEL[n]}</span>"
            f"<span class='dt'>waiting</span></div>", unsafe_allow_html=True)

    def on_stage(log):
        slots[log.name].markdown(step_row(log.name, log.detail, "", log.status),
                                 unsafe_allow_html=True)
        time.sleep(0.26)

    v, p = ledger()
    res = run_invoice(path_or_bytes, store, file_name=label, backend=BACKEND,
                      use_llm_prose=PROSE, on_stage=on_stage, vendors=v, pos=p)
    done = {s.name for s in res.stages}
    for n in STAGES:
        if n not in done:
            slots[n].markdown(
                f"<div class='step' style='opacity:.35'>"
                f"<span class='mk' style='background:#eef0f2'></span>"
                f"<span class='nm'>{STEP_LABEL[n]}</span>"
                f"<span class='dt'>not reached</span></div>", unsafe_allow_html=True)
    return res


def render_result(res, pdf_bytes, label, note=""):
    inv, m = res.invoice, res.match
    if note:
        st.markdown(f"<p class='note' style='margin-bottom:.9rem'>{note}</p>",
                    unsafe_allow_html=True)
    verdict(res)
    st.markdown(
        "<div class='figs'>"
        f"<div class='fig'><div class='l'>Amount payable</div>"
        f"<div class='n'>{inr(inv.total)}</div>"
        f"<div class='sub'>{inv.vendor_name or 'supplier not read'}</div></div>"
        f"<div class='fig'><div class='l'>Purchase order</div>"
        f"<div class='n'>{m.po_number or '—'}</div>"
        f"<div class='sub'>{'matched with certainty' if m.po_confidence == 'HIGH' else CONFIDENCE_WORDS.get(m.po_confidence, '').split(' — ')[0].lower()}</div></div>"
        f"<div class='fig'><div class='l'>Unspent on that order</div>"
        f"<div class='n'>{inr(m.remaining)}</div>"
        f"<div class='sub'>of {inr(m.po_amount)} ordered</div></div></div>",
        unsafe_allow_html=True)
    if res.decision.explanation:
        with st.expander("Read a plain-English summary"):
            st.write(res.decision.explanation)

    a, b = st.columns(2, gap="medium")
    with a:
        card("The invoice",
             [("Supplier", inv.vendor_name or "—"),
              ("Invoice number", inv.invoice_no or "none printed"),
              ("Invoice date", inv.invoice_date or "—"),
              ("Purchase order quoted", inv.po_ref or inv.po_hint or "none"),
              ("Goods and services", inr(inv.subtotal)),
              ("Tax", inr(inv.tax)),
              ("Amount payable", inr(inv.total), True)])
    with b:
        over = m.variance is not None and m.variance > 0
        diff = ("—" if m.variance is None else
                f"{inr(abs(m.variance))} {'over' if over else 'under'}")
        tol = (f"{inr(m.tolerance)} · {money(m.tolerance / m.po_amount * 100)}%"
               if m.tolerance and m.po_amount else "—")
        card("Checked against your records",
             [("Supplier on file",
               f"{m.vendor_name or 'not recognised'}"
               + (f" · {m.vendor_id}" if m.vendor_id else "")),
              ("Supplier standing", (m.vendor_status or "not on file").title()),
              ("Purchase order", m.po_number or "none matched"),
              ("How it was matched",
               CONFIDENCE_WORDS.get(m.po_confidence, m.po_confidence)),
              ("Order value", inr(m.po_amount)),
              ("Already billed", inr(m.billed_to_date)),
              ("Unspent on this order", inr(m.remaining), True),
              ("This invoice against it", diff),
              ("Overage allowed", tol)],
             note="Unspent is the order value less everything billed against it. "
                  "The amount payable on this invoice is on the left.")

    if res.decision.outcome == "HOLD" and res.run_id is not None:
        st.write("")
        with st.container(border=True):
            st.markdown("**This invoice needs a decision from you**")
            st.markdown("<p class='note'>The process keeps its own answer. Yours is "
                        "recorded beside it, so the audit trail shows both.</p>",
                        unsafe_allow_html=True)
            act = st.radio("Your decision",
                           ["Approve it anyway", "Reject it",
                            "Ask the supplier for more information"],
                           horizontal=True, key=f"a{res.run_id}")
            why = st.text_input("Reason, recorded against your name",
                                key=f"w{res.run_id}",
                                placeholder="Budget owner approved the overage by email")
            if st.button("Record decision", type="primary", key=f"b{res.run_id}"):
                if not why.strip():
                    st.error("A reason is required — that is the point of the record.")
                else:
                    store.resolve(res.run_id,
                                  {"Approve it anyway": "APPROVE", "Reject it": "REJECT",
                                   "Ask the supplier for more information": "HOLD"}[act],
                                  why.strip())
                    st.success("Recorded.")

    st.write("")
    e1, e2 = st.columns(2, gap="medium")
    with e1:
        with st.expander("ⓘ  How this was decided"):
            st.markdown(
                "<p class='note'>Every invoice is put through the same written "
                "policy, in the same order, and stops at the first rule that "
                "applies. The decision never varies between runs, and it is the "
                "policy that decides — never the model that read the page.</p>"
                "<p class='note' style='margin-top:1rem'><b>What was checked on "
                "this document</b></p>", unsafe_allow_html=True)
            if not res.checks:
                st.markdown("<p class='note'>The document could not be read.</p>",
                            unsafe_allow_html=True)
            st.markdown("".join(step_row(c.name, c.detail, "", c.status)
                                for c in res.checks), unsafe_allow_html=True)
    with e2:
        with st.expander("ⓘ  View the original document"):
            st.image(page_image_png(pdf_bytes, scale=1.6), caption=label)


# ----------------------------------------------------- Process an invoice ---
if page == "New invoice":
    v, p_ = ledger()
    masthead("New invoice",
             "Upload a supplier invoice. It is read, checked against your approved "
             "suppliers and open purchase orders, and settled — with the reason "
             "kept on record.",
             f"{len(v)} suppliers · {len(p_)} open orders")

    samples = sorted(glob.glob(os.path.join(INVOICE_DIR, "*.pdf")))

    def find(prefix):
        return next((q for q in samples
                     if os.path.basename(q).startswith(prefix)), None)

    EXAMPLES = {
        "A straightforward bill": ["01_"],
        "A bill sent twice": ["02_", "03_"],
        "An order billed past its value": ["04_", "05_"],
        "A scanned paper bill": ["06_"],
    }

    # One path at a time. Showing an upload box and a row of buttons together
    # asked the user to choose between two things that look equally primary.
    mode = st.radio("How would you like to start?",
                    ["Upload an invoice", "Try an example"], horizontal=True)

    up, go, picked = None, False, None
    if mode == "Upload an invoice":
        up = st.file_uploader("Invoice (PDF)", type="pdf",
                              label_visibility="collapsed")
        go = st.button("Process invoice", type="primary", disabled=up is None)
    else:
        choice = st.selectbox("Example", list(EXAMPLES),
                              label_visibility="collapsed")
        if st.button("Process this example", type="primary"):
            picked = (choice, EXAMPLES[choice])

    st.divider()
    holder = st.container()

    if go and up is not None:
        data = up.read()
        with holder:
            res = run_live(data, up.name)
            st.session_state.result = (res, data, up.name, "")
        st.rerun()

    elif picked:
        label, prefixes = picked
        store.reset()
        paths = [q for q in (find(x) for x in prefixes) if q]
        v, p = ledger()
        note = ""
        for q in paths[:-1]:
            pre = run_invoice(q, store, file_name=os.path.basename(q),
                              backend=BACKEND, use_llm_prose=False, vendors=v, pos=p)
            note = (f"<b>{label}.</b> An earlier bill from the same supplier was "
                    f"processed first and {WORD[pre.decision.outcome].lower()} — "
                    "this one is read in that light.")
        note = note or f"<b>{label}.</b>"
        last = paths[-1]
        with open(last, "rb") as f:
            data = f.read()
        with holder:
            res = run_live(last, os.path.basename(last))
            st.session_state.result = (res, data, os.path.basename(last), note)
        st.rerun()

    elif st.session_state.result:
        with holder:
            render_result(*st.session_state.result)
    else:
        with holder:
            st.markdown("<p class='note'>Nothing processed yet.</p>",
                        unsafe_allow_html=True)


# ------------------------------------------------------------ batch screen --
elif page == "Invoice inbox":
    masthead("Invoice inbox",
             "Invoices arrive in batches, not one at a time. Drop in a morning's "
             "post, or run the sample inbox to see the cross-invoice checks work.",
             "")
    st.markdown("<p class='note'>Two of the checks only work across invoices. A "
                "bill is only a duplicate because of one received earlier, and an "
                "order is only over-billed once everything charged against it is "
                "added up. Neither can be caught one invoice at a time.</p>",
                unsafe_allow_html=True)
    st.write("")

    source = st.radio("What would you like to process?",
                      ["Upload", "Run the sample inbox"],
                      horizontal=True)

    files = []            # list of (bytes_or_path, display name)
    if source == "Upload":
        ups = st.file_uploader("Invoices (PDF) — select as many as you like",
                               type="pdf", accept_multiple_files=True)
        if ups:
            st.markdown(f"<p class='note'>{len(ups)} file(s) ready. They are "
                        "processed in the order shown, which matters: a duplicate "
                        "is only detectable after the original.</p>",
                        unsafe_allow_html=True)
        start_it = st.button("Process these invoices", type="primary",
                             disabled=not ups)
        if start_it:
            files = [(u.read(), u.name) for u in ups]
    else:
        st.markdown("<p class='note'>Nine invoices covering the happy path and "
                    "every edge case, in the order they need to run.</p>",
                    unsafe_allow_html=True)
        start_it = st.button("Run the sample inbox", type="primary")
        if start_it:
            files = [(q, os.path.basename(q))
                     for q in sorted(glob.glob(os.path.join(INVOICE_DIR, "*.pdf")))]

    if files:
        store.reset()
        bar = st.progress(0.0, text="Starting")
        out = st.container()
        tally = {"APPROVE": 0, "HOLD": 0, "REJECT": 0}
        v, p_ = ledger()
        for i, (src, name) in enumerate(files, 1):
            res = run_invoice(src, store, file_name=name, backend=BACKEND,
                              use_llm_prose=False, vendors=v, pos=p_)
            tally[res.decision.outcome] += 1
            ink = INK[res.decision.outcome]
            with out:
                st.markdown(
                    f"<div style='border:1px solid var(--ring);"
                    f"border-left:3px solid {FILL[res.decision.outcome]};"
                    f"border-radius:10px;padding:.75rem 1.05rem;margin:.35rem 0;"
                    f"background:#fff'>"
                    f"<span style='color:{ink};font-weight:650;font-size:.88rem'>"
                    f"{WORD[res.decision.outcome]}</span>"
                    f"<span class='note'> &nbsp;·&nbsp; "
                    f"{res.invoice.vendor_name or name} &nbsp;·&nbsp; "
                    f"{inr(res.invoice.total)}</span><br>"
                    f"<span class='note'>{res.decision.reasons[0]}</span></div>",
                    unsafe_allow_html=True)
            bar.progress(i / len(files), text=f"{i} of {len(files)}")
            time.sleep(0.1)
        bar.empty()
        st.success(f"{tally['APPROVE']} ready to pay · {tally['HOLD']} need a "
                   f"person · {tally['REJECT']} stopped. The dashboard shows what "
                   "that is worth.")


# ------------------------------------------------- vendors & purchase orders --
elif page == "Suppliers & orders":
    v, p_ = ledger()
    masthead("Suppliers & orders",
             "The records every invoice is checked against. Load your own to check "
             "invoices against your own data. Nothing on your computer is changed.",
             f"{st.session_state.vendors_src}")

    with st.expander("ⓘ  What are these two files for?"):
        st.markdown(
            "**Vendors** — who you have agreed to pay. A blocked or unknown "
            "supplier is stopped however correct the numbers are. It also links "
            "the printed name to the code your purchase orders use.\n\n"
            "**Purchase orders** — what you agreed to buy, and for how much. "
            "The invoice amount is checked against it. Orders are keyed by vendor "
            "code, so the vendor file is needed to look them up.")

    st.write("")

    def uploader(kind, key, parser, template, filename, required):
        st.markdown(f"**{kind}** &nbsp; <span class='note'>"
                    f"{len(st.session_state[key])} rows · "
                    f"{st.session_state[f'{key}_src']}</span>", unsafe_allow_html=True)
        f = st.file_uploader(f"{kind} file", type="csv", key=f"u{key}",
                             label_visibility="collapsed")
        custom = st.session_state[f"{key}_src"] != "sample data"
        c1, c2 = st.columns(2)
        c1.download_button("Blank template (CSV)", template, file_name=filename,
                           mime="text/csv", use_container_width=True,
                           help="A correctly shaped file to fill in, in Excel.")
        if custom and c2.button("Go back to sample data", key=f"r{key}",
                                use_container_width=True,
                                help="Discards the file you loaded and puts the "
                                     "built-in sample records back."):
            st.session_state[key] = load_vendors() if key == "vendors" else load_pos()
            st.session_state[f"{key}_src"] = "sample data"
            st.rerun()
        st.markdown("<p class='note'>Needs the columns "
                    + ", ".join(f"<code>{c}</code>" for c in required)
                    + ".</p>", unsafe_allow_html=True)
        if f is not None:
            try:
                rows = parser(f.getvalue().decode("utf-8-sig"))
            except ReferenceDataError as e:
                st.error(str(e))
            except Exception as e:
                st.error(f"Could not read that file: {e}")
            else:
                st.success(f"{len(rows)} rows read. Nothing changes until you confirm.")
                if st.button(f"Use this {kind.lower()} file", type="primary",
                             key=f"a{key}"):
                    st.session_state[key] = rows
                    st.session_state[f"{key}_src"] = f"uploaded · {f.name}"
                    st.rerun()

    u1, u2 = st.columns(2, gap="medium")
    with u1:
        uploader("Vendors", "vendors", vendors_from_text, VENDOR_TEMPLATE,
                 "vendors_template.csv", ["vendor_id", "vendor_name", "status"])
    with u2:
        uploader("Purchase orders", "pos", pos_from_text, PO_TEMPLATE,
                 "purchase_orders_template.csv",
                 ["po_number", "vendor_id", "po_amount_gross"])

    st.divider()
    st.markdown("#### Currently loaded")
    for w in cross_check(*ledger()):
        st.warning(w)
    t1, t2 = st.tabs(["Vendors", "Purchase orders"])
    with t1:
        st.dataframe([{k: ("; ".join(v) if isinstance(v, list) else str(v))
                       for k, v in r.items()} for r in st.session_state.vendors],
                     use_container_width=True, hide_index=True)
    with t2:
        st.dataframe([{k: str(v) for k, v in r.items()}
                      for r in st.session_state.pos],
                     use_container_width=True, hide_index=True)


# -------------------------------------------------------------- dashboard ---
else:
    runs = store.all_runs()
    if not runs:
        masthead("Dashboard", "Nothing has been processed yet.", "")
        st.markdown("<div class='card'><p class='note'>Run the sample inbox from "
                    "<b>Invoice inbox</b>, or settle a single invoice, and the "
                    "figures appear here.</p></div>", unsafe_allow_html=True)
        st.stop()

    imp, counts = store.impact(), store.counts()
    masthead("Dashboard",
             "What the process has prevented, in money. This is the figure an "
             "accounts-payable lead is accountable for — not extraction accuracy.",
             f"{len(runs)} invoices processed")

    def _n(rule):
        return sum(1 for r in runs if r["rule_id"] == rule)

    protected = (imp["duplicate_blocked"] + imp["overbilling_caught"]
                 + imp["blocked_vendor"])
    pct = (imp["auto_decided"] / imp["total"] * 100) if imp["total"] else 0
    parts = [("Duplicate payments stopped", imp["duplicate_blocked"],
              f"{_n('R1')} already received", "#dc3c3d"),
             ("Over-billing caught", imp["overbilling_caught"],
              f"{_n('R11')} billed past order value", "#fbb315"),
             ("Blocked supplier stopped", imp["blocked_vendor"],
              f"{_n('R2')} not approved to pay", "#a3252c")]
    brk = "".join(
        f"<div class='r'><i style='background:{c}'></i>"
        f"<span class='t'>{t}<br><span class='c'>{sub}</span></span>"
        f"<span class='v'>{inr(amt)}</span></div>" for t, amt, sub, c in parts)

    h1, h2 = st.columns([5, 4], gap="medium")
    with h1:
        st.markdown(
            f"<div class='hero'><div class='l'>Money protected</div>"
            f"<div class='n'>{inr(protected)}</div>"
            f"<div class='sub'>Payments that would have left the business had "
            f"these {len(runs)} invoices been settled as received.</div>"
            f"<div class='brk'>{brk}</div></div>", unsafe_allow_html=True)
    with h2:
        outcome_bar(counts)
        st.markdown(
            f"<div class='rate'><div class='l' style='font-size:.67rem;"
            f"font-weight:600;letter-spacing:.09em;text-transform:uppercase;"
            f"color:var(--ink-3)'>Settled without a person</div>"
            f"<div class='bar'><span style='width:{pct:.0f}%'></span></div>"
            f"<div style='display:flex;justify-content:space-between;"
            f"font-size:.82rem;color:var(--ink-2)'>"
            f"<span><b style='color:var(--ink)'>{imp['auto_decided']} of "
            f"{imp['total']}</b> needed no review</span>"
            f"<span style='font-variant-numeric:tabular-nums'>{pct:.0f}%</span>"
            f"</div></div>", unsafe_allow_html=True)

    st.write("")
    st.markdown("#### Every invoice processed")
    pick = st.multiselect("Show only", ["APPROVE", "HOLD", "REJECT"], default=[],
                          label_visibility="collapsed",
                          placeholder="All outcomes")
    rows = [r for r in runs if not pick or store.effective_decision(r) in pick]
    st.dataframe(
        [{"Processed": r["created_at"][:16].replace("T", "  "),
          "Supplier": r["vendor_name"] or "—",
          "Invoice": r["invoice_no"] or "—",
          "Purchase order": r["po_number"] or "—",
          "Amount": inr(r["total"]) if r["total"] else "—",
          "Outcome": WORD.get(r["decision"], r["decision"]),
          "Policy rule": r["rule_id"],
          "Changed by a person": (
              f"{WORD[r['override_decision']]} — {r['override_by']}"
              f" · {r['override_reason']}"
              if r["override_decision"] else "—")}
         for r in rows],
        use_container_width=True, hide_index=True)

    st.write("")
    rc1, rc2 = st.columns([1, 3])
    if rc1.button("Start a fresh session", use_container_width=True):
        store.reset()
        st.session_state.result = None
        st.rerun()
    rc2.markdown("<p class='note' style='padding-top:.55rem'>Clears everything "
                 "above. Worth doing before a demonstration — the duplicate and "
                 "part-billed checks depend on what was processed before them.</p>",
                 unsafe_allow_html=True)

    st.divider()
    st.markdown("#### Where the rules and the team disagree")
    st.markdown("<p class='note'>Every override is recorded. A rule overridden most "
                "of the time is not protecting anyone — it is creating work. This is "
                "the process reporting on its own thresholds.</p>",
                unsafe_allow_html=True)
    pats = store.override_patterns()
    if not any(x["overridden"] for x in pats):
        st.markdown("<p class='note'>No overrides recorded yet. Release a held "
                    "invoice with a reason and the pattern appears here.</p>",
                    unsafe_allow_html=True)
    else:
        st.dataframe(
            [{"Policy rule": x["rule_id"], "Outcome": WORD.get(x["decision"], x["decision"]),
              "Times applied": x["fired"], "Overridden": x["overridden"],
              "Disagreement": f"{x['rate'] * 100:.0f}%"}
             for x in pats if x["overridden"]],
            use_container_width=True, hide_index=True)
        worst = max((x for x in pats if x["overridden"]), key=lambda x: x["rate"])
        if worst["rate"] >= 0.5 and worst["fired"] >= 2:
            st.warning(f"Rule {worst['rule_id']} was applied {worst['fired']} times "
                       f"and overridden {worst['overridden']} times. That threshold "
                       "is likely too tight — worth reviewing before the next cycle.")
