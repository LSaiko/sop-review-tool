"""Cost and latency telemetry for a cached run.

Usage: python eval/costs.py RUN_DIR [--batch]

$/SOP = sum(usage x price) / SOPs run, prices from eval/config.yaml (x batch_discount for batch
runs). Latency p50/p95 over sequential calls (batch runs have none). Cache hit ratio =
cache_read / all input tokens. Appends one row to eval/telemetry.csv and writes RUN_DIR/costs.json.
"""

import argparse
import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import sop_review  # noqa: E402

TELEMETRY = ROOT / "eval" / "telemetry.csv"
PRICE_KEYS = {"input_tokens": "input", "output_tokens": "output",
              "cache_creation_input_tokens": "cache_write_5m", "cache_read_input_tokens": "cache_read"}
FIELDS = ["date", "run_dir", "model", "batch", "n_sops", "schema_valid_rate", "usd_total",
          "usd_per_sop", "latency_p50_s", "latency_p95_s", "cache_hit_ratio"]


def costs(run_dir: Path, batch: bool | None = None, config: dict | None = None) -> dict:
    cfg = config or sop_review.load_config()
    recs = [json.loads(ln) for ln in (Path(run_dir) / "responses.jsonl").read_text(
        encoding="utf-8").splitlines() if ln.strip()]
    if not recs:
        raise ValueError(f"no responses in {run_dir}")
    model = recs[0]["model"]
    price = cfg["models"][model]["price"]
    if batch is None:
        batch = any("batch_elapsed_s" in r for r in recs)
    tok = {k: sum((r.get("usage") or {}).get(k, 0) or 0 for r in recs) for k in PRICE_KEYS}
    usd = sum(tok[k] * price[p] for k, p in PRICE_KEYS.items()) / 1e6
    usd *= cfg.get("batch_discount", 1.0) if batch else 1.0
    lat = [r["latency_s"] for r in recs if r.get("latency_s") is not None]
    all_in = tok["input_tokens"] + tok["cache_creation_input_tokens"] + tok["cache_read_input_tokens"]
    pct = (lambda q: round(float(np.percentile(lat, q)), 3)) if lat else (lambda q: None)
    return {"date": datetime.now(timezone.utc).date().isoformat(), "run_dir": Path(run_dir).name,
            "model": model, "batch": batch, "n_sops": len(recs),
            "schema_valid_rate": round(sum(1 for r in recs if r.get("review")) / len(recs), 4),
            "usd_total": round(usd, 4), "usd_per_sop": round(usd / len(recs), 5),
            "latency_p50_s": pct(50), "latency_p95_s": pct(95),
            "cache_hit_ratio": round(tok["cache_read_input_tokens"] / all_in, 4) if all_in else None}


def append(row: dict, path: Path = TELEMETRY) -> None:
    new = not path.exists()
    with open(path, "a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        if new:
            w.writeheader()
        w.writerow({k: row[k] for k in FIELDS})


def main(argv: list[str] | None = None, telemetry: Path = TELEMETRY) -> dict:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run_dir", type=Path)
    ap.add_argument("--batch", action="store_true", default=None, help="force batch pricing")
    args = ap.parse_args(argv)
    row = costs(args.run_dir, args.batch)
    (args.run_dir / "costs.json").write_text(json.dumps(row, indent=2), encoding="utf-8")
    append(row, telemetry)
    print(json.dumps(row, indent=2))
    return row


if __name__ == "__main__":  # pragma: no cover
    main()
