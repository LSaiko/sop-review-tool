# CLAUDE.md — sop-review-tool

CLI that gives a **preliminary** 21 CFR Part 820 gap analysis of a Standard Operating Procedure (`.txt`/`.docx`/`.pdf`) with Claude and writes a colour-coded PDF. It supports, never replaces, qualified QA/RA review. This repo is also P01 of the portfolio roadmap: the scored LLM eval harness around the reviewer. See `README.md`, `overview_architecture.md`, `PROGRESS.md`, `CHANGELOG.md`.

## Claude role
**Runtime**: the tool calls Claude (`default_model` in `eval/config.yaml`, currently `claude-opus-4-8`) as a reviewer persona via one forced tool call (`record_sop_review`). **Maintainer**: when editing this repo, treat Claude output as unverified.
- NEVER: use model output as a ground-truth label. Golden labels are human (`eval/golden/labels/`); only the 40 seeded rows come from the manifest.
- NEVER: report or estimate macro-F1, kappa, MISSING recall, $/SOP or model-comparison numbers that were not produced by a real run. None exist yet (see Status).
- NEVER: hardcode or print API keys; read them with `os.getenv("ANTHROPIC_API_KEY")` (the SDK also accepts an `ant auth login` profile).
- NEVER: edit `CHANGELOG.md` / `PROGRESS.md` to claim results that are not in the repo.
- Changing `default_model` or the prompt needs `tests/revalidate.py` plus human sign-off (`validation/validation_report.md`).

## Status (verify against `PROGRESS.md` before stating)
- On `main`: W1 (tool use + Pydantic + prompt caching), W2 (60-SOP golden set scaffolding), W3 (scorer, bootstrap CIs, kappa, `compare.py`), W4 (`eval/gate.py`, `eval/costs.py`, `.github/workflows/eval.yml`).
- Not done: 860 of 900 label cells are blank (only the 40 seeded rows are filled); no `eval/golden/labels/rater1.csv`; no `eval/baseline.json`; no second rater; no model comparison; `ANTHROPIC_API_KEY` repo secret not confirmed. The gate reports macro-F1 as "NOT EVALUATED" without labels and a baseline.
- An open branch `p01/closeout-build` (not on `main`) adds a labelling CLI and fixes; do not document it as part of `main`.

## Commands
```
pip install -r requirements.txt pytest pytest-cov
pytest tests/ -v --cov=sop_review --cov=part11 --cov=schemas --cov=eval --cov-report=term-missing --cov-fail-under=90   # offline, Claude mocked
python sop_review.py --file sample_sop.txt --sop-type cleaning --device-class II --output demo_report.pdf   # needs credentials
python tests/revalidate.py                                   # online, manual, needs credentials
python eval/golden/validate_labels.py [--inherit FILE]       # label checks
python eval/run_eval.py --set smoke|full [--use-batch] [--model ID]
python eval/score.py eval/runs/<dir>   # needs human labels
python eval/costs.py eval/runs/<dir>
python eval/gate.py  eval/runs/<dir> --set smoke|full
python eval/compare.py eval/runs/<A> eval/runs/<B>
```
CI: `ci.yml` (pytest on Python 3.10-3.13, coverage gate 90%); `eval.yml` (eval gate; skips with a notice without `ANTHROPIC_API_KEY`).

## Layout
`sop_review.py` (checklists, file readers, request builder, `call_claude`, PDF, CLI) · `schemas.py` (Pydantic v2 `Review`/`Finding`) · `part11.py` (optional audit-trail hook) · `eval/` (config, runner, scorer, gate, costs, compare, `golden/`) · `examples/` (4 reference SOPs) · `validation/` (historical review outputs, `validation_report.md`, `p01_w1_live/` JSON) · `tests/`.

## Conventions
- Pydantic v2 with `extra="forbid"`; finding ids are validated against the SOP type's checklist via validation context.
- Prices and model IDs live only in `eval/config.yaml`. Models that reject forced `tool_choice` (flag `forced_tool_choice: false`) use `auto` + `strict: true`; that path is covered only by unit tests.
- Static system prompt + checklist carry `cache_control`; device class and SOP text go in the user turn so the prefix stays cacheable.
- Bootstrap resamples **documents** (SOPs), not items; seed 20261204 for both the bootstrap and the seeded-variant generator.
- Part 11 hook is off unless `PART11_AUDIT_URL` is set; failure must never break a review. Passwords are prompted, never read from argv/env.
- `eval/runs/` is gitignored. Examples use fictional "Acme"/"OrthoNav" names; keep real company names out.
- Use `pathlib.Path`; the repo runs on Windows and Linux (CI is Linux).

## Regulatory language
Output is first-pass gap analysis; the Part 11 hook makes the sign-off an e-signature over the review record, not a validated 21 CFR 820 quality record (README says so). Do not claim the tool is validated beyond what `validation/validation_report.md` records.
