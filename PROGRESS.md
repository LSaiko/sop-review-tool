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
