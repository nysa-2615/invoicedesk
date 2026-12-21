# 5-minute demo video — running order

Max five minutes. No slides. Screen plus voice. Reset history before you start.

| Time | On screen | What to say |
|---|---|---|
| **0:00–0:30** | Dashboard, already populated | "An AP team opens a few hundred vendor PDFs a month, finds the PO in a spreadsheet, checks the numbers by hand. It's slow, and a tired person on a Friday makes expensive mistakes. This is what it looks like automated." |
| **0:30–1:00** | Run screen, before pressing Run | "One design decision drives everything. The model reads the document and writes the explanation. A deterministic rules engine makes every decision. An invoice that approves on Monday and holds on Tuesday is no use in finance — so the model is used only where the input is genuinely messy." |
| **1:00–1:50** | Run invoice **01** | Let the six stages paint. "Intake decides text or scan. Extract pulls the fields. Validate checks it against itself. Match finds the PO and the remaining balance. Duplicate check looks at everything processed before. Then the rules decide." Point at the decision card. "Approve, rule R12, with the reason an AP clerk can act on." |
| **1:50–2:40** | Run **04**, then **05** | "Same vendor, same PO. The first invoice is approved — watch the remaining balance drop from ₹1,05,000 to ₹44,820. Now the second. On its own this invoice is perfect: right vendor, right PO, arithmetic ties. But together they over-bill the PO by ₹5,330." Hold, rule R11. "This is the single most common way split billing leaks money, and it's invisible to anything that looks at one document at a time." |
| **2:40–3:20** | Run **03** | "BlueQuill already sent us INV-0042 and we paid it. Here it is again: different layout, name spelled differently, number now just '42', new date. Three things changed, nothing material did." Reject, rule R1. "Normalising the number collapses INV-0042 and 42 to the same key. A duplicate payment is the most expensive error in AP because nobody notices until the vendor reconciles." |
| **3:20–4:00** | Run **06** | "This one is a photo — zero extractable text, so it goes to the vision model. There's no invoice number anywhere on it, and the only PO reference is the sentence 'as per our order dated 3 November'." Hold. "It found the right PO on vendor and amount. It still won't approve it — with no invoice number there's no duplicate key, so this could be paid twice. Knowing when not to automate is the point." |
| **4:00–4:30** | Resolve the hold | Type a reason, record it. "A hold that just says 'needs review' has moved work, not removed it. The reviewer decides here, and the override is logged next to what the process said — both are kept." |
| **4:30–5:00** | Dashboard | "₹45,076 of duplicate payment stopped, ₹6,230 of over-billing caught, six of nine decided without a human. Next I'd add email intake, so invoices arrive the way they actually do, and write the decision back to the ERP." |

## Rules for the recording

- Reset history first. Run the samples in file-name order.
- Don't narrate the code. Narrate the decisions.
- If something breaks, keep going and say what happened. They said no editing needed.
- Stop at five minutes even if you've not finished. Overruns read as poor judgment.

## Likely interview questions

**"Why not let the model decide?"** Repeatability and audit. The same invoice must produce
the same decision every time, and a controller has to be able to see why. The model is used
where the input is messy; the judgment is in code anyone can read.

**"Why didn't you build an agent?"** Same reason. An auditor cannot sign off on a decision
that isn't reproducible.

**"How would this scale to hundreds a month?"** Email intake, a review queue sorted by value
at risk, per-vendor tolerances, and batch extraction. The decision logic doesn't change.

**"What would break it?"** Handwritten invoices, multi-page invoices, credit notes,
multi-currency, and a vendor whose layout changes mid-month. The first three are scope;
the last is exactly why extraction is a model and not a regex.

**"What's the weakest part?"** Vendor resolution by fuzzy match at 0.85. Too low and two
real vendors merge; too high and "Blue Quill" misses "BlueQuill". A production version
would match on GSTIN or bank account, not name.
