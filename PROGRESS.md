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
- Live `schema_valid_rate` / cache hit rate: **not measured yet** (no live run this session).

**Open issues**
- Claude Opus 5.5 and Sonnet 5.5 reject forced `tool_choice` (400). For those models the code
  uses `auto` + `strict: true` (flag `forced_tool_choice` in config), which only unit tests cover.
- Cached prefix size is unmeasured; it may be under the 1024-token cache minimum on Opus 4.8
  for short checklists. Check `cache_read_input_tokens` on a live run.
- Found while writing the schema: the old test fixture used `C01` (calibration) for a cleaning SOP,
  and the old parser accepted it. Fixed now; past live outputs in `validation/` were not re-checked
  against the schema.

**Next step**
- Run `tests/revalidate.py` live on the 5 example SOPs (record schema_valid_rate, cache read
  tokens, latency, cost). Then W2: human-labelled ground truth for the examples, not model output.
