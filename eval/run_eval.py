"""Run the reviewer over golden SOPs and cache the raw responses.

Usage: python eval/run_eval.py [--set smoke|full] [--model ID] [--use-batch] [--max-concurrency N]

Writes eval/runs/<UTC timestamp>_<model>/responses.jsonl, one line per SOP:
    {sop_id, sop_type, device_class, model, review | null, error | null, usage, latency_s, attempts}
Score it with: python eval/score.py eval/runs/<dir>
"""

import argparse
import csv
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import anthropic  # noqa: E402
from pydantic import ValidationError  # noqa: E402

import sop_review  # noqa: E402
from schemas import Review  # noqa: E402

GOLDEN = ROOT / "eval" / "golden"
RUNS = ROOT / "eval" / "runs"
POLL_S = 30
RETRY_DELAYS_S = (5, 15, 45)  # extra attempts on 429 / 529 overloaded, after the SDK's own retries


def sop_list(which: str, golden: Path = GOLDEN) -> list[dict]:
    """[{sop_id, sop_type, device_class, path}] for the smoke or full set. Variants take their
    parent's type and class (variant id = <parent>__<edit>)."""
    with open(golden / "base" / "index.csv", encoding="utf-8") as fh:
        index = {r["sop_id"]: r for r in csv.DictReader(fh)}
    if which == "smoke":
        lines = (golden / "smoke.txt").read_text(encoding="utf-8").splitlines()
        ids = [ln.strip() for ln in lines if ln.strip() and not ln.startswith("#")]
    else:
        ids = sorted(index) + sorted(p.stem for p in (golden / "seeded" / "variants").glob("*.txt"))
    out = []
    for sop_id in ids:
        parent = index[sop_id.split("__")[0]]
        folder = golden / "base" if sop_id in index else golden / "seeded" / "variants"
        out.append({"sop_id": sop_id, "sop_type": parent["sop_type"],
                    "device_class": parent["device_class"], "path": folder / f"{sop_id}.txt"})
    return out


def _record(sop: dict, model: str, review=None, error=None, usage=None, latency=None, attempts=None):
    return {"sop_id": sop["sop_id"], "sop_type": sop["sop_type"], "device_class": sop["device_class"],
            "model": model, "review": review.model_dump() if review else None, "error": error,
            "usage": usage, "latency_s": latency, "attempts": attempts}


def _transient(exc: Exception) -> bool:
    return isinstance(exc, (anthropic.RateLimitError, anthropic.OverloadedError)) or (
        isinstance(exc, anthropic.APIStatusError) and exc.status_code in (429, 529))


def _review_one(sop: dict, model: str) -> dict:
    text = sop["path"].read_text(encoding="utf-8")
    for delay in (*RETRY_DELAYS_S, None):
        try:
            review, meta = sop_review.call_claude(text, sop["sop_type"], sop["device_class"], model)
            return _record(sop, model, review, None, meta["usage"], meta["latency_s"], meta["attempts"])
        except Exception as exc:  # noqa: BLE001 - recorded, scored as unscored SOP
            if delay is None or not _transient(exc):
                return _record(sop, model, error=f"{type(exc).__name__}: {exc}")
            print(f"  {sop['sop_id']}: {type(exc).__name__}, retrying in {delay}s", flush=True)
            time.sleep(delay)


def run_sequential(sops: list[dict], model: str, out, max_concurrency: int = 4) -> None:
    """Non-batch run with up to max_concurrency calls in flight. Lines keep the input order."""
    with ThreadPoolExecutor(max_workers=max(1, max_concurrency)) as pool:
        for i, rec in enumerate(pool.map(lambda s: _review_one(s, model), sops), 1):
            print(f"[{i}/{len(sops)}] {rec['sop_id']}{'  ERROR' if rec['error'] else ''}", flush=True)
            out.write(json.dumps(rec) + "\n")
            out.flush()


def run_batch(sops: list[dict], model: str, out, poll_s: float = POLL_S) -> None:
    """Message Batches API: one request per SOP, no schema-repair retry (the error is recorded)."""
    client = anthropic.Anthropic()
    by_id = {s["sop_id"]: s for s in sops}
    requests = [{"custom_id": s["sop_id"], "params": sop_review.build_request(
        s["path"].read_text(encoding="utf-8"), s["sop_type"], s["device_class"], model)} for s in sops]
    batch = client.messages.batches.create(requests=requests)
    print(f"Batch {batch.id} submitted ({len(requests)} requests)", flush=True)
    start = time.perf_counter()
    while batch.processing_status != "ended":
        time.sleep(poll_s)
        batch = client.messages.batches.retrieve(batch.id)
        print(f"  {batch.processing_status}: {batch.request_counts}", flush=True)
    elapsed = round(time.perf_counter() - start, 3)
    for res in client.messages.batches.results(batch.id):
        sop = by_id[res.custom_id]
        if res.result.type != "succeeded":
            out.write(json.dumps(_record(sop, model, error=f"batch result {res.result.type}")) + "\n")
            continue
        msg = res.result.message
        usage = {k: getattr(msg.usage, k, 0) or 0 for k in (
            "input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")}
        block = next((b for b in msg.content if b.type == "tool_use"), None)
        try:
            if block is None:
                raise ValueError("no tool call in response")
            review = Review.model_validate(
                block.input, context={"allowed_ids": sop_review.checklist_ids(sop["sop_type"])})
            rec = _record(sop, model, review, None, usage, None, 1)
        except (ValidationError, ValueError) as exc:
            rec = _record(sop, model, error=f"{type(exc).__name__}: {exc}", usage=usage)
        rec["batch_elapsed_s"] = elapsed  # per-request latency isn't observable in a batch
        out.write(json.dumps(rec) + "\n")


def main(argv: list[str] | None = None) -> Path:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--set", choices=["smoke", "full"], default="smoke")
    ap.add_argument("--model", default=None, help="default: default_model in eval/config.yaml")
    ap.add_argument("--use-batch", action="store_true", help="Message Batches API (full runs)")
    ap.add_argument("--max-concurrency", type=int, default=4,
                    help="parallel calls for non-batch runs (default 4)")
    args = ap.parse_args(argv)
    model = args.model or sop_review.load_config()["default_model"]
    run_dir = RUNS / f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}_{model}"
    run_dir.mkdir(parents=True)
    sops = sop_list(args.set)
    with open(run_dir / "responses.jsonl", "w", encoding="utf-8") as out:
        if args.use_batch:
            run_batch(sops, model, out)
        else:
            run_sequential(sops, model, out, args.max_concurrency)
    print(f"Wrote {run_dir / 'responses.jsonl'}")
    return run_dir


if __name__ == "__main__":  # pragma: no cover
    main()
