# PROGRESS — P01: SOP review as an LLM feature with regression-gated evaluation

## 2026-12-04 — Week 1: structured output via tool use + prompt caching

**Shipped** (branch `p01/w1-tool-use`)
- `schemas.py`: Pydantic v2 `Finding` / `Review`. Validators: finding ids must belong to the SOP type's
  checklist (via validation context), no duplicate ids, recommendation required unless PRESENT,
  `extra="forbid"`, at least 1 finding.
- `call_claude()` now sends one tool, `record_sop_review` (input_schema = `Review.model_json_schema()`),
  with forced `tool_choice`. Validates `tool_use.input`; on failure sends the error back once as an
  `is_error` tool_result, then raises. Fence-stripping `parse_claude_response()` removed (no other callers).
- Prompt caching: static system prompt + checklist in one `cache_control` block. Device class and SOP
  text moved to the user turn. Returns usage (input/output/cache write/cache read) + wall-clock latency.
- `eval/config.yaml`: single source for model IDs and $/MTok prices (from the Anthropic pricing page,
  2026-12-04). `--model` CLI flag; default `claude-opus-4-8` (the currently validated model).
- `tests/revalidate.py` prints `schema_valid_rate`, re-validating saved JSON independently of the model.
- CLI, JSON output shape, and PDF report unchanged (PDF footer now shows the model actually used).

**Metrics**
- Offline suite: 43 passed; coverage 96% (sop_review 97%, schemas 100%, part11 91%); gate ≥90%.
- Live run (`tests/revalidate.py`, claude-opus-4-8, 5 example SOPs, 2026-12-04):
  - **schema_valid_rate 5/5 = 1.00**, all on the first attempt (no corrective retries).
  - Prompt caching works: cached prefix ≈1,750–1,770 tokens per SOP type; second cleaning
    run and the cache probe read 1,766 tokens from cache.
  - Per SOP: 30–37 s latency, ~3.0–3.8K output tokens, $0.09–0.14. Total incl. probe: $0.69, 199.6 s.
  - Drift vs the claude-sonnet-4-6 baseline: 4/5 cases differ in PRESENT count
    (sample 12/15 vs 13/15, cleaning 13/15 vs 12/15, complaint 15/15 vs 14/15) and one in overall
    status (calibration READY FOR QA REVIEW vs NEEDS REVISION). Informational; needs human review.
  - Outputs: `validation/p01_w1_live/*.json`.

**Open issues**
- Claude Opus 5.5 and Sonnet 5.5 reject forced `tool_choice` (400). For those models the code
  uses `auto` + `strict: true` (flag `forced_tool_choice` in config), which only unit tests cover.
- Cache savings are small here: the cached prefix (~1.8K tokens) is only ~30% of input; the SOP text
  dominates and is not cached across different SOPs.
- Baseline drift (above) can't be judged as better or worse without human ground-truth labels.
- `main()` no longer requires ANTHROPIC_API_KEY: the SDK also accepts an `ant auth login` profile.
- Found while writing the schema: the old test fixture used `C01` (calibration) for a cleaning SOP,
  and the old parser accepted it. Fixed now; past live outputs in `validation/` were not re-checked
  against the schema.

**Next step**
- W2: human-labelled ground truth per checklist item for the 5 example SOPs (not model output),
  then per-item agreement metrics and a regression gate.

## 2026-12-04 — Week 2: golden set scaffolding + labelling guide

**Shipped** (branch `p01/w2-golden-set`)
- `eval/golden/LABELING_GUIDE.md`: decision rules for PRESENT / INCOMPLETE / MISSING for all 31 checklist
  items, each with 1 positive and 1 borderline example. The examples are invented on processes
  outside the golden set, so the guide doesn't decide any golden label in advance. It also has a
  "when unsure → the less favourable status + `UNSURE:` note" rule, a DISPUTE route for seeded rows,
  and a rater sign-off block.
- `eval/golden/base/`: 20 base SOPs. 4 are frozen copies of `examples/`; 16 are original synthetic
  SOPs (fictional companies, each marked "SYNTHETIC — written for evaluation"). There are 4 per SOP
  type, ranging from strong to weak. `index.csv` gives the sop_type and device class for each.
- `eval/golden/seeded/make_seeded.py`: makes 40 variants, 2 per base SOP (delete a section →
  MISSING; keep the first 20% of a section's words → INCOMPLETE). It uses RNG seed 20261204 and logs
  each edit in `seeded_manifest.csv` (with the removed line range). It also rebuilds
  `labels/labels_template.csv`: 900 rows (60 SOPs × 15 items), with the 40 seeded items
  pre-filled as `rater=manifest`.
- `eval/golden/validate_labels.py`: checks that each (sop, item) is labelled exactly once per rater,
  that statuses are valid, that seeded rows match the manifest, and that there are no unknown pairs.
  It reports disputes, blank cells and the estimated labelling time.
- `validate_labels.py --inherit <file>`: after the base SOPs are labelled, copies the rater's own
  parent label onto variant rows the edit can't have changed (the parent is MISSING, or the item has
  its own heading outside the edited section; edits only remove text). Rows are noted
  `inherited from <parent>` and refreshed on each run. This is human labels copied, not model output.
- `eval/golden/smoke.txt`: 15 SOPs for PR runs (10 base + 5 seeded, 3 per SOP type).
- `tests/test_golden.py`: 27 offline tests: determinism, committed outputs equal regeneration, a
  different seed changes the choices, manifest shape, each validator error path, and the smoke list
  coverage. CI now also measures coverage of `eval/`.

**Metrics**
- Offline suite: 70 passed; coverage 97% (make_seeded 100%, validate_labels 98%); gate ≥90%.
- No base labels have been filled in yet. Blank status cells: **860** (base 300, seeded 560) across 60 SOPs.
  Estimated labelling time: **~8.8 h** (8 min to read each base SOP, 2 min per variant, 20 s per cell).
  With `--inherit`, 0–195 seeded cells remain after base labelling (195 if every parent item is
  PRESENT, 0 if all are MISSING), instead of 560. Realistic total is about 4–5 h.

**Open issues**
- The seeded expectations are design intent: a deleted section's content may also appear elsewhere.
  Raters flag these with DISPUTE; disputed variants should be regenerated or dropped, not relabelled.
- One edit can change items other than the targeted one (for example, deleting a Materials section
  that contains the gauge list). Those items stay blank for the human rater.
- `syn_mfg_04_pouch_sealing` has only one truncatable section, so both of its variants edit U08.
- The section finder relies on headings; type-specific content that sits inside PROCEDURE in the
  4 examples is seeded less often.
- The labelling-time constants are guesses. Update them after the first few SOPs.

**Next step**
- Human labelling of the 860 blank cells (ideally 2 raters on at least the 15 smoke SOPs, for
  agreement). Then W3: an eval runner that scores the model against the labels (per-item accuracy,
  MISSING recall) and a regression gate on `smoke.txt`.

## 2026-12-04 — Week 3: scorer with bootstrap CIs and kappa

**Shipped** (branch `p01/w3-scorer`)
- `eval/run_eval.py`: runs the reviewer over `--set smoke|full` (15 / 60 SOPs). Variants take their parent's type and class. Raw responses are cached to `eval/runs/<UTC ts>_<model>/responses.jsonl` (review, error, usage, latency, attempts). `--model` defaults to `default_model` in `eval/config.yaml`. `--use-batch` uses the Message Batches API (no schema-repair retry; failures are recorded). `eval/runs/` is gitignored.
- `sop_review.build_request()` was split out of `call_claude()` so sequential and batch runs send the same request. The CLI and PDF are unchanged.
- `eval/score.py` (pandas/NumPy): per-status and per-item P/R/F1, macro-F1 over the 3 statuses, **MISSING recall**, Cohen's κ (model vs human, and `--rater2` inter-rater), overall-status accuracy + confusion (`--overall-labels`). 95% CIs come from a percentile bootstrap over SOPs (documents are resampled, not items; 2,000 resamples; seed 20261204). An item with no model answer (failed call or omitted item) is scored as `NO_ANSWER`, so it counts against recall rather than being dropped. Writes `results.json` + `results.md`.
- `eval/compare.py`: paired bootstrap of macro-F1 (B − A) on shared SOPs, with the same resamples for both runs. Reports the difference, 95% CI and two-sided p.
- `tests/test_eval.py`: 18 tests on hand-worked fixtures (macro-F1 = 11/18, κ = 7/17, inter-rater κ = 25/32, textbook 2×2 κ = 0.4), bootstrap determinism, document-level resampling, and mocked sequential and batch runs.

**Metrics**
- Offline suite: 88 passed, coverage 98% (score 100%, compare 100%, run_eval 100%), gate ≥90%.
- **No model metrics yet.** `eval/baseline.json` was not produced because (a) `eval/golden/labels/` holds only `labels_template.csv` (860 blank cells, no human rater file) and (b) no `ANTHROPIC_API_KEY` was set in this session. Macro-F1 CI, κ and MISSING recall are pending.

**Open issues**
- Human labels are still the blocker. The default `--labels` path is `eval/golden/labels/rater1.csv`, and a second rater file is needed for inter-rater κ.
- Human overall-status labels have no home yet. `--overall-labels` takes a `sop_id,overall_status` CSV.
- Per-item metrics are point estimates only: with ≤60 rows per item, a CI per item would be very wide.
- Batch runs don't record per-request latency (`batch_elapsed_s` only).

**Next step**
- Label rater1 (+ rater2 on the smoke set) → `python eval/run_eval.py --set full --use-batch` → `python eval/score.py eval/runs/<dir>` → commit as `eval/baseline.json`. Then W4: a regression gate on `smoke.txt` using `compare.py`.

## 2026-12-04 — Week 4: CI eval gate, cost telemetry, model comparison

**Shipped** (branch `p01/w4-ci-gate`)
- `.github/workflows/eval.yml`: PR → smoke set (15) when `sop_review.py`, `schemas.py`, `eval/config.yaml` or `eval/*.py` change; weekly cron (Mon 06:00 UTC) + `workflow_dispatch` (optional model input) → full set via batch. Skips with a notice when `ANTHROPIC_API_KEY` is absent. `timeout-minutes: 90`, per-ref concurrency, no push trigger. Gate table → `$GITHUB_STEP_SUMMARY`; run folder + telemetry uploaded as an artifact.
- `eval/gate.py`: fail if schema-valid < 99% or macro-F1 < 0.95 × baseline for that set. Missing labels/baseline → F1 "NOT EVALUATED" (never a silent pass of F1).
- `eval/costs.py`: $/SOP from usage × `eval/config.yaml` prices (× `batch_discount` 0.5 for batch runs), p50/p95 latency, cache-hit ratio; appends `eval/telemetry.csv`.
- `eval/config.yaml`: added `batch_discount: 0.5`; prices re-checked against the pricing page today (unchanged).
- README "Evaluation" section; validation report §3.2a makes the scored gate the acceptance criterion for model upgrades (revalidate.py drift stays a manual check).

**Metrics**
- Offline suite: 97 passed, coverage 98% (costs 100%, gate 100%).
- **Model comparison not run.** No `ANTHROPIC_API_KEY` in this session and no human labels (`eval/golden/labels/` still holds only the template), so there are no macro-F1, κ, MISSING recall, $/SOP or latency numbers. Nothing was estimated.

**Open issues**
- Human labels remain the blocker for F1, κ, baseline and the comparison.
- Until `ANTHROPIC_API_KEY` is added as a repo secret, `eval.yml` only posts the skip notice.
- `eval/baseline.json` format expected by the gate: `{"smoke": {"macro_f1": x}, "full": {"macro_f1": y}}`.

**Next step**
- Label rater1 → for each of `claude-opus-5-5`, `claude-sonnet-5-5`, `claude-haiku-5-5`: `run_eval.py --set full --use-batch --model ID`, `score.py`, `costs.py`; `compare.py` pairwise; fill the README table and recommendation; commit `eval/baseline.json`.

**Draft resume bullet** (metrics pending; fill only from real runs)
- Built a regression-gated CI evaluation for an LLM-based FDA SOP reviewer: human-labelled golden set (60 SOPs), bootstrap CIs, Cohen's κ, cost/latency telemetry, and a GitHub Actions gate (schema-valid ≥ 99%, ≤ 5% macro-F1 drop). [Macro-F1 / $/SOP comparison across Opus/Sonnet/Haiku: TBD after labelling.]

## 2026-12-04 — P01 closeout S1: tool_choice fixes, schema re-check, concurrency, labelling CLI

**Shipped** (branch `p01/closeout-build`, off `main` at 55ea06d)
- W4 (`p01/w4-ci-gate`) was already merged as PR #6 before this session; its checks (pytest 3.10–3.13, eval) and the main push run passed. No new W4 PR was opened.
- **tool_choice:** the Anthropic docs reference (checked 2026-12-04) says forced `tool_choice` (`tool`/`any`) returns a 400 on `claude-opus-5-5` and `claude-sonnet-5-5`, and that `claude-opus-4-8`, `claude-sonnet-4-6` and `claude-haiku-5-5` accept it. `eval/config.yaml` already matched, so no flag changed. New tests: one per configured model checks the flag against the docs list and checks the request shape (`tool` choice without `strict`, or `auto` + `strict: true`). `tests/revalidate.py --live-probe` sends one forced-tool_choice request per configured model (max_tokens 64) and prints accept/reject next to the config flag; exit 1 on any mismatch.
- **Schema re-check:** `tests/recheck_saved_reviews.py` validates every saved review JSON in `validation/` and `tests/w1_live/` against `schemas.Review`, using the checklist of the SOP type taken from the file name. It is read-only.
- **Concurrency:** `eval/run_eval.py --max-concurrency N` (default 4) for non-batch runs. Output lines keep input order. On 429 / 529 overloaded responses it retries after 5, 15 and 45 s, on top of the SDK's own retries. Other errors are recorded and not retried.
- **Labelling CLI:** `eval/golden/label_cli.py --rater <initials>` writes `eval/golden/labels/rater1.csv` in the template format (rater column = initials, as `validate_labels.py` and `score.py` expect). Covers the pager, item description + guide rule, P/I/M/U/D/B/S/V/Q, save after every answer, resume, progress and time estimate, and automatic `--inherit` after the base SOPs. It never shows model output or manifest statuses, and on seeded rows the status appears only after you answer. README "Labelling" section added.

**Metrics**
- Offline suite: 119 passed, coverage 98% (label_cli 98%, run_eval 99%), gate ≥ 90%.
- Schema re-check: 11/11 saved JSON reviews valid (5 in `validation/p01_w1_live/`; 6 in `tests/w1_live/` incl. cache_probe, which is gitignored and exists only locally). 0 failures. The 4 `validation/*_review_output.md` reports hold no JSON, so they were not checked.
- Live probe: not measured. It needs your key.
- Concurrency speed-up: not measured. Model metrics (F1, κ, $/SOP): not measured.

**Open issues**
- Variant file names (`<parent>__delet_C04`) name the edited item. The CLI hides the suffix, but the file on disk still has it.
- Agreement with the manifest on a seeded row is stored as a note (`; <initials> agrees`), because `validate_labels.py` doesn't allow a human status on manifest rows.
- 860 human labels and `eval/baseline.json` are still missing.

**Next step**
- Run `python tests/revalidate.py --live-probe` once with your key. Label with `label_cli.py`, then follow the W4 next step (run_eval → score → costs → compare, commit the baseline).
