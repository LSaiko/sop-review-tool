# Golden set labelling guide (P01)

Human ground truth for the SOP gap review. For each (SOP, checklist item) you decide whether
the SOP text meets the item: **PRESENT**, **INCOMPLETE** or **MISSING**. Labels must come from
your own reading of the SOP. Do not look at model output (`validation/`, `tests/w1_live/`)
before or while you label.

The rules below are based on the checklist descriptions in `sop_review.py`
(`UNIVERSAL_CHECKLIST`, `TYPE_SPECIFIC_CHECKLIST`).

## Workflow

1. Copy `labels/labels_template.csv` to `labels/labels_<your initials>.csv`. Never edit the template;
   `seeded/make_seeded.py` regenerates it.
2. Fill `status` and `rater` (your initials) on every row with a blank status. Use `notes` for
   anything a second rater should know (quote the line or give the section number).
3. Rows with `rater = manifest` are seeded edits that are already filled in. Leave `status` as it is.
   If you think the edit did not produce that status (for example, the deleted content also appears
   in another section), write `DISPUTE: <reason>` in `notes`.
4. After you label the base SOPs, run
   `python eval/golden/validate_labels.py --inherit eval/golden/labels/labels_<initials>.csv`.
   This copies your parent label onto a variant's rows when the edit can't have changed it. That is the
   case when the parent is MISSING, or when the item has its own heading outside the edited section.
   Copied rows are noted `inherited from <parent>`. The remaining variant rows stay blank for you to
   label. Check the copied rows against the diff. If you change one, delete its `inherited` note,
   because the next `--inherit` run overwrites rows that still have it.
5. Run `python eval/golden/validate_labels.py eval/golden/labels/labels_<initials>.csv` until it
   reports 0 errors and 0 blanks.
6. Sign the rater block at the end of this file in your own copy, or in the PR.

Base SOPs are in `base/`, and the sop_id is the file name. Seeded variants are in `seeded/variants/`.
A variant differs from its parent by one edit, listed in `seeded/seeded_manifest.csv`. You may read
the diff against the parent, but still label every blank item from the variant text. An edit can
also change other items, for example when a deleted section also held a type-specific requirement.

Synthetic SOPs begin with a `SYNTHETIC — written for evaluation` line. Ignore that line, and judge
the document as if it were real.

## General decision rules

| Status | Use when |
|---|---|
| **PRESENT** | A reviewer could act on the content as written. Every element in the item's description is there and specific to this process. The content can be anywhere in the document; a dedicated heading is not required. |
| **INCOMPLETE** | The item is addressed, but at least one element of its description is absent, vague ("as needed", "regularly", "acceptable"), only a pointer with no content when the content is needed here, or cut off. |
| **MISSING** | Nothing in the document addresses the item, or the only mention is a heading or label with no content. |

- Judge only the text. Don't give credit for what a referenced SOP probably contains. A
  cross-reference counts only where the item asks for a reference. For example, "NCR per
  SOP-QA-NC-03" can satisfy the *who/where* of a nonconformance step, but not the steps
  themselves when the item asks for steps.
- Device class doesn't change the label. Class affects scoring later, not what the text contains.
- Content split across sections counts. Judge the union.
- Wrong but specific content (for example, an obviously wrong standard cited) is still PRESENT for
  completeness. Note the error in `notes`.

### When unsure

Choose the **less favourable** status (PRESENT → INCOMPLETE → MISSING), and write `UNSURE:` plus
one line in `notes`. A gap review that misses a gap costs more than one that flags too much, and the
`UNSURE` notes show which items need a second rater. If you are unsure on more than 3 items of one
SOP, finish it and flag the SOP in the PR.

## Per-item rules

Each item lists a positive example (→ PRESENT) and a borderline example, with the call to make on it.
All examples are invented for this guide. They describe processes that are **not** in the golden
set (ultrasonic welding, steam autoclave, pipettes, endoscopes, syringes, infusion pumps), so the
guide doesn't decide any golden label in advance.

### Universal items (all SOP types)

**U01 Purpose Statement** — 1–2 sentences, specific to process.
- PRESENT: one or two sentences that name the process and say why it is controlled.
- Positive: "Defines how operators ultrasonically weld the syringe barrel flange so every weld meets the validated pull-off strength."
- Borderline: "This SOP covers ultrasonic welding." Names the process but gives no objective → **INCOMPLETE**. A generic purpose that would fit any SOP ("to ensure quality") → **INCOMPLETE**.

**U02 Scope** — what processes, equipment and personnel are covered.
- PRESENT: all three (process, equipment, personnel) are stated. Exclusions help but aren't required.
- Positive: "Flange welds made on welders UW-1/UW-2 by certified Line 4 operators; excludes needle bonding."
- Borderline: "Autoclaves AC-1 and AC-2 in building B." Gives equipment but no process boundaries or personnel → **INCOMPLETE**.

**U03 Responsibilities** — who performs, who reviews, who approves.
- PRESENT: named roles for all three duties.
- Positive: a role table with Operator (performs), Supervisor (reviews records) and QA Manager (approves SOP and dispositions).
- Borderline: "Operators run the welder; the lead checks the log." Has no approver → **INCOMPLETE**. Approval shown only in the signature block, with no responsibility statement → **INCOMPLETE**.

**U04 References** — regulatory, standards and related documents cited.
- PRESENT: at least one applicable regulation **and** the relevant standards or internal documents that the procedure relies on.
- Positive: "21 CFR 820.70, 820.75; ISO 17665-1; validation report PV-AC-01; SOP-QA-NC-03."
- Borderline: "21 CFR 820" only, when the text also depends on an unlisted internal SOP or standard → **INCOMPLETE**.

**U05 Definitions / Abbreviations** — key terms and acronyms defined.
- PRESENT: the specialised terms and acronyms used in the procedure are defined, either in a section or inline at first use.
- Positive: a list that covers every acronym the steps use (BI, F0, SAL, NCR).
- Borderline: a list with 2 entries while 5+ other acronyms in the text are undefined → **INCOMPLETE**. No acronyms or jargon at all → **PRESENT** only if the text really needs none. Otherwise → **MISSING**.

**U06 Materials and Equipment List** — all materials, reagents and equipment enumerated.
- PRESENT: an enumerated list that covers every item the steps use, with identifiers (part or asset numbers) where they matter.
- Positive: "Welder UW-1, horn H-22, fixture F-7, pull tester PT-3, nests part 330-01."
- Borderline: the list omits an instrument the steps use (for example, steps use a thermometer that isn't listed) → **INCOMPLETE**. Equipment named only inside steps, with no list → **INCOMPLETE**.

**U07 Safety Precautions / PPE** — hazards identified, appropriate PPE specified.
- PRESENT: the process's real hazards are named **and** specific PPE is listed.
- Positive: "Pinch point at the horn — use two-hand start; 20 kHz noise — ear plugs; safety glasses."
- Borderline: "Autoclave is hot. Wear gloves." Names a hazard but gives partial PPE and no steam or pressure hazard → **INCOMPLETE**. PPE listed with no hazard identified → **INCOMPLETE**.

**U08 Step-by-Step Procedure** — numbered steps using action-verb format.
- PRESENT: numbered (or lettered) steps that start with an action verb and are specific enough to perform.
- Positive: "4.1 Load the barrel into fixture F-7. 4.2 Press both start buttons. 4.3 Remove the part after the green light."
- Borderline: a prose paragraph ("Load the autoclave and start it, then check the printout…") → **INCOMPLETE**. Steps that are numbered but cut off before the process ends → **INCOMPLETE**.

**U09 Documentation / Forms / Records** — forms to complete and records to retain specified.
- PRESENT: named forms or records **and** where or how long they are retained.
- Positive: "Form AC-LOG-02 and the cycle printout are filed in the DHR; retain for device life + 2 years."
- Borderline: "Note the cycle in the logbook." Names a record but gives no form ID and no retention → **INCOMPLETE**.

**U10 Revision History Table** — version, date, author and change summary tracked.
- PRESENT: a table or list with all four fields for each revision.
- Positive: `Rev | Date | Author | Change Summary` rows.
- Borderline: "Rev B 2024-03-01 Updated." Has no author → **INCOMPLETE**. A note such as "revision history not yet established" → **MISSING**.

**U11 Approval Signatures Block** — signature lines for author, reviewer and approver.
- PRESENT: three signature lines (author, reviewer, approver) with name/role and date.
- Positive: "Prepared by / Reviewed by / Approved by" with names and date lines.
- Borderline: "Author ___ Approver ___". Has no reviewer → **INCOMPLETE**.

### Manufacturing

**M01 Environmental Conditions** — cleanroom class, temperature and humidity limits specified.
- PRESENT: all three, with numeric limits.
- Positive: "ISO Class 8; 18–25 °C; 25–60 % RH; checked at shift start."
- Borderline: "Controlled area, 20 ± 5 °C." Has no class and no humidity limit → **INCOMPLETE**.

**M02 In-Process Inspection Checkpoints** — inspection hold points identified within the process.
- PRESENT: defined hold points, each with when it happens, what is checked and the criterion.
- Positive: "Hold: first 3 welds per shift pull-tested ≥ 40 N before production continues."
- Borderline: "Operators visually check welds." States what is checked but not when, and gives no criterion or hold → **INCOMPLETE**.

**M03 Non-Conformance Reporting Procedure** — steps to identify, segregate and report non-conforming product.
- PRESENT: all three: identify (tag), segregate (location) and report (who, record, timing).
- Positive: "Tag red, place in the locked MRB cage, open an NCR in the eQMS before end of shift."
- Borderline: "Tell the lead about bad welds." Reports only; no segregation or record → **INCOMPLETE**.

**M04 Equipment Qualification Reference** — IQ/OQ/PQ documentation or reference cited.
- PRESENT: identifies the IQ/OQ/PQ (or validation report) for the process equipment used.
- Positive: "UW-1 qualified per IQ-UW-1, OQ-UW-1 and PQ in PV-UW-04."
- Borderline: "Welders must be qualified." Has no document reference → **INCOMPLETE**.

### Calibration

**C01 Calibration Interval Justification** — frequency of calibration and rationale documented.
- PRESENT: the interval **and** why it was chosen (usage, history, manufacturer or standard).
- Positive: "Pipettes every 3 months: ISO 8655 guidance plus two past drift failures at 6 months."
- Borderline: "Pipettes are calibrated every 6 months." Gives a frequency with no rationale → **INCOMPLETE**.

**C02 NIST Traceability Statement** — traceable to national or international standards stated.
- PRESENT: an explicit statement that the reference standards are traceable to NIST or another national metrology institute, or calibrated by an accredited lab with traceable certificates.
- Positive: "Balance weights calibrated by an ISO/IEC 17025 lab; certificates traceable to NIST."
- Borderline: "Use the lab reference balance." Names a reference but makes no traceability claim → **MISSING** for C02 (it is relevant to U06 instead).

**C03 Out-of-Calibration Response Procedure** — actions when equipment fails calibration defined.
- PRESENT: removal from use, an NCR or record, **and** an assessment of product made since the last good calibration.
- Positive: "Tag OOT, open NCR, QE reviews all tests run with the pipette since last pass."
- Borderline: "Failed pipettes are sent for repair." Has no record and no impact assessment → **INCOMPLETE**.

**C04 Calibration Label Requirements** — label contents and placement requirements specified.
- PRESENT: what the label shows (at least ID, calibration date and due date) **and** where it goes.
- Positive: "Label on the pipette body below the display: asset ID, cal date, due date, initials."
- Borderline: "Put a cal sticker on it." Says a label is used, with no contents or placement → **INCOMPLETE**.

### Cleaning

**CL01 Cleaning Agent Specifications** — approved cleaning agents, concentrations and contact times.
- PRESENT: each agent is named with its concentration and contact time.
- Positive: "Enzymatic detergent 1:128 at 40 °C, 5 min soak; 0.55 % OPA, 12 min."
- Borderline: "Use approved detergent." Has no concentration or time → **INCOMPLETE**.

**CL02 Rinse / Residue Verification** — method to verify removal of cleaning agent residue.
- PRESENT: a defined verification method with a criterion (visual standard, pH, conductivity, TOC…).
- Positive: "Final rinse water conductivity ≤ 5 µS/cm; OPA residue test strip negative."
- Borderline: "Rinse well and check it looks clean." This is a visual cleanliness check with no criterion for agent residue → **INCOMPLETE**.

**CL03 Non-Conformance Reporting Procedure** — steps for reporting cleaning failures or deviations.
- PRESENT: what counts as a cleaning failure, who is told, what record is made, and the timing.
- Positive: "Failed leak test or residue test = deviation; scope quarantined; supervisor logs a DEV within 24 h."
- Borderline: "Report problems to the supervisor." Gives no record and no definition → **INCOMPLETE**.

**CL04 Cleaning Frequency / Schedule** — when and how often cleaning must occur.
- PRESENT: a defined frequency or trigger for each area or item in scope.
- Positive: "After every patient use and before storage > 7 days."
- Borderline: "Clean as needed." → **INCOMPLETE**.

### Inspection

**I01 Acceptance Criteria** — quantitative pass/fail criteria for each inspection attribute.
- PRESENT: every inspected attribute has a measurable or unambiguous criterion.
- Positive: "Plunger force 5–15 N; graduation print legible at 30 cm; no particles > 50 µm."
- Borderline: most attributes are quantified, but one says "appearance acceptable" → **INCOMPLETE**.

**I02 Sampling Plan Reference** — AQL level, sampling standard (e.g. ANSI/ASQ Z1.4) cited.
- PRESENT: the standard **and** the inspection level and AQL (or an equivalent fixed sample size with rationale).
- Positive: "Z1.4 single sampling, normal, Level II, AQL 1.0 major."
- Borderline: "Inspect a sample from each lot." → **INCOMPLETE**. 100 % inspection stated explicitly → **PRESENT**.

**I03 Inspection Equipment / Gauges** — measurement instruments and calibration requirements.
- PRESENT: the instruments used **and** a requirement that they are calibrated (status checked before use).
- Positive: "Force gauge FG-2, calibrated; check label before use."
- Borderline: "Force gauge FG-2; optical comparator OC-1." Lists instruments with no calibration requirement → **INCOMPLETE**.

**I04 Disposition Authority** — who is authorised to accept or reject product.
- PRESENT: a named role (or delegate) with authority to accept and to reject, and who approves exceptional dispositions.
- Positive: "QC Lead accepts or rejects; only QA Manager approves use-as-is."
- Borderline: "Rejected lots go to quarantine." Says what happens, not who decides → **INCOMPLETE**.

### Complaint

**CP01 Complaint Intake / Acknowledgment** — timelines and method for acknowledging complaints.
- PRESENT: how complaints are logged **and** an acknowledgment with a method and timeline.
- Positive: "Log in eQMS within 1 business day; e-mail acknowledgment within 3 business days."
- Borderline: "We reply to customers." Gives no method detail and no timeline → **INCOMPLETE**.

**CP02 MDR / Reportability Determination** — decision tree or criteria for MDR filing.
- PRESENT: explicit criteria (death, serious injury, malfunction-likely-to-cause) or a decision tree, plus who decides and the timeframes.
- Positive: "Pump over-infusion with any patient effect → 30-day MDR; 5-day if remedial action; RA confirms."
- Borderline: "RA decides on MDR reporting." Says who decides but gives no criteria → **INCOMPLETE**.

**CP03 Root Cause Analysis Requirement** — requirement and method for investigating root cause.
- PRESENT: when investigation is required **and** the method (tools, tests, records), including the case where no investigation is done.
- Positive: "All alarm-failure complaints investigated: log download, bench test, 5-Why; rationale recorded when not investigated."
- Borderline: "Returned pumps are tested." Gives a method with no requirement or no-investigation rule → **INCOMPLETE**.

**CP04 CAPA Linkage** — connection to the CAPA process if a systemic issue is identified.
- PRESENT: when a complaint triggers or links to CAPA (criteria or thresholds) and which CAPA procedure.
- Positive: "Open CAPA per SOP-CAPA-01 when a failure mode exceeds 2 per 10,000 units in a quarter."
- Borderline: "Repeat problems go to CAPA." Gives no threshold or procedure → **INCOMPLETE**.

## Rater sign-off

I labelled the rows marked with my initials independently. I didn't consult model output, and I
followed this guide. Disputed or unsure items are flagged in `notes`.

| Rater (name / initials) | Label file | Rows labelled | Date | Signature |
|---|---|---|---|---|
| | | | | |
| | | | | |

Guide version: 1.0 (2026-12-04). Any change to the rules after labelling starts requires
relabelling the affected items, and must be recorded in PROGRESS.md.
