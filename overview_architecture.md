# Architecture overview — sop-review-tool

## Purpose
Review an SOP against a tiered 21 CFR 820 checklist with Claude, produce a PDF with per-item `PRESENT` / `INCOMPLETE` / `MISSING` findings and an overall readiness badge, and (as of the P01 work) score that reviewer against human labels with a CI regression gate. Preliminary gap analysis only; a qualified human finalises.

## Data flow
```
SOP (.txt/.docx/.pdf) -> read_sop_file (docx tables included; pdfplumber for text PDFs)
  -> build_request: system = preamble + checklist (cache_control), user = device class note + SOP text
  -> messages.create with tool record_sop_review (input_schema = Review.model_json_schema())
       forced tool_choice, or auto + strict:true for models that reject forcing
  -> schemas.Review.model_validate(tool_use.input, context={allowed_ids})
       invalid -> is_error tool_result sent back once -> second failure raises ValueError
  -> generate_pdf_report (ReportLab; dynamic text XML-escaped) [+ optional part11.py hook]

Eval: golden/smoke.txt | full set -> run_eval.py (sequential or Batches API) -> runs/<ts>_<model>/responses.jsonl
  -> score.py (vs human labels) -> results.json/.md ; costs.py -> costs.json + telemetry.csv
  -> gate.py (exit 1 on fail) ; compare.py (paired bootstrap, B - A)
```

## Module map
| Path | Role |
|---|---|
| `sop_review.py` | Universal (U01-U11) and per-type checklists (manufacturing, calibration, cleaning, inspection, complaint; 4 type items each, 15 per review), `read_sop_file`, `build_request`, `call_claude` (3 attempts with backoff on API errors), PDF report, CLI |
| `schemas.py` | Pydantic v2 `Finding`/`Review`: ids in checklist, no duplicates, recommendation required unless PRESENT, at least 1 finding |
| `part11.py` | stdlib `urllib` client for part11-audit-trail: store record, log `sop_review:completed`, `sign`, `verify` |
| `eval/config.yaml` | Model IDs, `forced_tool_choice` flags, $/MTok prices, `batch_discount` 0.5 |
| `eval/run_eval.py` | Runs smoke (15) or full (60) sets; caches raw responses; `--use-batch` has no schema-repair retry |
| `eval/score.py` | Per-status/per-item P/R/F1, macro-F1, MISSING recall, Cohen's kappa, 95% percentile bootstrap (2,000 resamples) over SOPs; unanswered items count as `NO_ANSWER` |
| `eval/gate.py`, `costs.py`, `compare.py` | Gate rule, cost/latency/cache telemetry, paired comparison |
| `eval/golden/` | 20 base SOPs (4 frozen examples + 16 synthetic), 40 seeded variants (`make_seeded.py`), `validate_labels.py`, `LABELING_GUIDE.md`, `labels/labels_template.csv` (900 rows) |
| `tests/` | Offline pytest suites (Claude mocked) plus manual `revalidate.py` |
| `validation/` | Historical review outputs (claude-sonnet-4-6 era), validation report, W1 live JSON |

## Key decisions (reasoning in code/history)
- **Tool use over free-text JSON**: fence-stripping parser removed in W1; schema is the contract and the validator feeds errors back once (`PROGRESS.md` W1).
- **Prompt caching**: static prefix per SOP type; device class and SOP text kept out of it. `PROGRESS.md` measured only ~30% of input as cacheable, so savings are small.
- **Document-level bootstrap**: SOPs are the sampling unit, since items within an SOP are correlated.
- **Seeded variants**: deleting or truncating a section yields a known MISSING/INCOMPLETE label by construction, giving labels for 40 SOPs without rating them by hand; disputes are routed to regeneration, not relabelling.
- **`NOT EVALUATED`, never a silent pass**: `gate.py` refuses to pass the F1 check without labels or baseline.
- **Single config for prices/models**, so a model upgrade is one reviewed diff.
- **Part 11 hook is optional and fail-open for the review** (a down audit service only prints a warning).

## Constraints
Text-based PDFs only (no OCR). One SOP per call; large SOPs depend on `max_tokens` 16000. Python 3.10+. Network and credentials required for live runs; CI and the test suite need neither.

## Known limitations / status
- Evaluation evidence does not exist yet: 860 of 900 label cells are blank (40 seeded cells pre-filled), no rater file, no `eval/baseline.json`, no second rater, no model comparison. `PROGRESS.md` states "No model metrics yet"; README results section says "none yet".
- `eval.yml` only posts a skip notice until the `ANTHROPIC_API_KEY` secret is set (not verifiable from the repo).
- Seeded expectations are design intent (content may reappear elsewhere); one edit can affect several items; `syn_mfg_04_pouch_sealing` has only one truncatable section.
- Opus 5.5 / Sonnet 5.5 path (`auto` + `strict`) is unit-tested only. Historic `validation/` outputs were not re-checked against the schema.
- Branch `p01/closeout-build` (open, not on `main`) adds a labelling CLI and fixes; not described here.

## Regulatory framing (as used by the repo)
21 CFR 820 checklist items cite sections (e.g. 820.40, 820.70, 820.180). README's validation statement treats the scored gate as the acceptance criterion for model upgrades (acceptance criteria, objective evidence, deviations); the F1 criterion is currently NOT EVALUATED. The Part 11 hook adds an e-signature over the review record; it does not validate the AI review.
