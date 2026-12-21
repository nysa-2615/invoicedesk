# Email 1 of 2 — Day 1, confirming the problem choice

**Send to:** the hiring coordinator who sent the case study.
If nobody was named, use **palak@zamp.ai**.
**Send:** today. The brief dates this step; hitting it is itself a small signal.

---

**Subject:** ASA Case Study — Nysa Singh — PS-1

Hi Palak,

Thank you for sharing the case study. I've read all three problem statements and I'm
picking **PS-1 — invoice processing, from PDF to decision**.

It was the one I had an idea for immediately. The part that interests me is that the
decision has to be *explainable*, not just correct — so I'm building it so that a
deterministic rules engine makes every decision and the model is used only where the
input is genuinely messy, which is reading the document. An AP decision that changes
between two runs of the same invoice isn't much use to a finance team.

I've mapped the process, built my test inputs and have the happy path running end to end.
I'm working through my edge cases now.

I'll send the link to the live process and the demo video on Day 7.

Best regards,
Nysa Singh
[phone] · [email]

---

### Before sending
- Check the coordinator's actual name and address — replace "Palak" if it's someone else.
- Don't attach the CV. It isn't asked for, and it pulls attention back to the résumé,
  which is the one thing this exercise is designed to look past.
- Keep it this short. It's a confirmation, not a pitch. The build is the pitch.

---

# Email 2 of 2 — Day 7, the submission

**Don't send this yet** — it needs two links that don't exist until the UI is deployed
and the video is recorded.

**Subject:** ASA Case Study — Nysa Singh — PS-1 — Submission

Hi Palak,

Here's my submission for PS-1.

**Live process:** [Streamlit URL]
**Demo video (5 min):** [Loom URL]
**Code:** [GitHub URL]

It's an invoice-to-decision process: a vendor PDF goes in, and it comes out as Approve,
Hold or Reject with the reasoning for every stage visible on screen. The design decision
behind it is that the rules engine decides and the model only reads the document and
writes the explanation — so the same invoice always produces the same decision.

I built four edge cases: a PO split across two invoices where the running total breaches
it, a scanned image with no invoice number, tax embedded in the line rates, and a
duplicate re-sent with a reformatted invoice number. All four are in the demo and ready
to run live.

Assumptions are listed in the repo and I'm happy to walk through any of them.

Best regards,
Nysa Singh
