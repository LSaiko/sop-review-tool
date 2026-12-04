#!/usr/bin/env python3
"""
revalidate.py — online re-validation harness for sop_review.py.

Runs the full CLI (real Anthropic API call with the configured model, currently
default_model in eval/config.yaml) against every bundled example SOP, then compares the result to
the documented claude-sonnet-4-6 baseline. Use this to re-establish the
VALIDATED status after a model upgrade (see validation/validation_report.md).

Requires Anthropic credentials: ANTHROPIC_API_KEY or an `ant auth login` profile.

Usage:
    python tests/revalidate.py [--out results]
Exits 0 if every case ran and parsed; 1 if any case errored. Differences from
the baseline are reported as DRIFT (informational), not failures — a human
reviewer signs off on whether the new model's findings are acceptable.
"""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pydantic import ValidationError  # noqa: E402

import sop_review  # noqa: E402
from schemas import Review  # noqa: E402

# (sop file, sop-type, device-class, baseline overall_status, baseline PRESENT/total)
CASES = [
    ("sample_sop.txt", "cleaning", "II", "NEEDS REVISION", "13/15"),
    ("examples/acme_orthonav_inspection_sop.txt", "inspection", "III", "READY FOR QA REVIEW", "15/15"),
    ("examples/acme_igs_optical_tracker_calibration_sop.txt", "calibration", "II", "NEEDS REVISION", "13/15"),
    ("examples/acme_orthonav_instrument_cleaning_sop.txt", "cleaning", "III", "NEEDS REVISION", "12/15"),
    ("examples/acme_orthonav_igs_complaint_handling_sop.txt", "complaint", "III", "READY FOR QA REVIEW", "14/15"),
]


STATS_RE = re.compile(
    r"attempts: (\d+), ([\d.]+)s; tokens in (\d+) / out (\d+) / cache write (\d+) / cache read (\d+)"
)
STAT_KEYS = ("attempts", "latency_s", "input", "output", "cache_write_5m", "cache_read")


def run_case(sop: str, sop_type: str, device_class: str, out_dir: Path) -> tuple[dict | None, dict]:
    stem = Path(sop).stem
    json_out = out_dir / f"{stem}.json"
    pdf_out = out_dir / f"{stem}.pdf"
    cmd = [
        sys.executable, str(ROOT / "sop_review.py"),
        "--file", str(ROOT / sop),
        "--sop-type", sop_type,
        "--device-class", device_class,
        "--output", str(pdf_out),
        "--json-output", str(json_out),
    ]
    out_dir.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                          env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    m = STATS_RE.search(proc.stdout)
    stats = dict(zip(STAT_KEYS, map(float, m.groups()))) if m else {}
    if proc.returncode != 0:
        print(f"  ERROR running {sop}:\n{proc.stderr.strip()}")
        return None, stats
    try:
        return json.loads(json_out.read_text(encoding="utf-8")), stats
    except Exception as exc:  # noqa: BLE001
        print(f"  ERROR reading JSON for {sop}: {exc}")
        return None, stats


def cost_usd(stats: dict, price: dict) -> float:
    return sum(stats.get(k, 0) * price[k]
               for k in ("input", "output", "cache_write_5m", "cache_read")) / 1e6


def main() -> None:
    ap = argparse.ArgumentParser(description="Re-validate sop_review.py against example SOPs.")
    ap.add_argument("--out", default="results", help="Directory for JSON/PDF outputs")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles default to cp1252

    out_dir = (ROOT / "tests" / args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    errors = 0
    drifts = 0
    schema_valid = 0
    cfg = sop_review.load_config()
    price = cfg["models"][cfg["default_model"]]["price"]
    totals = dict.fromkeys(STAT_KEYS, 0.0)
    print(f"=== Re-validation run (model from sop_review.py) → {out_dir} ===\n")
    for sop, sop_type, dclass, base_status, base_score in CASES:
        print(f"* {sop}  [{sop_type}, Class {dclass}]")
        data, stats = run_case(sop, sop_type, dclass, out_dir)
        for k, v in stats.items():
            totals[k] += v
        if stats:
            print(f"    attempts {stats['attempts']:.0f}, {stats['latency_s']}s, "
                  f"tokens in/out {stats['input']:.0f}/{stats['output']:.0f}, cache write/read "
                  f"{stats['cache_write_5m']:.0f}/{stats['cache_read']:.0f}, ${cost_usd(stats, price):.4f}")
        if data is None:
            errors += 1
            continue
        # Re-check the saved JSON ourselves; the model's own output is not trusted.
        try:
            Review.model_validate(data, context={"allowed_ids": sop_review.checklist_ids(sop_type)})
            schema_valid += 1
        except ValidationError as exc:
            print(f"    SCHEMA INVALID: {exc}")
        findings = data["findings"]
        present = sum(1 for f in findings if f["status"] == "PRESENT")
        score = f"{present}/{len(findings)}"
        status = data["overall_status"]
        drift = (status != base_status) or (score != base_score)
        if drift:
            drifts += 1
        tag = "DRIFT" if drift else "match"
        print(f"    new: {status} ({score})   baseline: {base_status} ({base_score})   [{tag}]\n")

    print(f"Done. {len(CASES) - errors}/{len(CASES)} cases ran; "
          f"{drifts} differ from baseline (review required); {errors} errored.")
    # Cache probe: re-run the first case; its tools+system prefix was just written, so a
    # working cache shows cache_read > 0 here.
    sop, sop_type, dclass = CASES[0][:3]
    _, probe = run_case(sop, sop_type, dclass, out_dir / "cache_probe")
    for k, v in probe.items():
        totals[k] += v
    print(f"cache probe ({sop} again): cache read {probe.get('cache_read', 0):.0f} tokens, "
          f"cache write {probe.get('cache_write_5m', 0):.0f}")
    print(f"totals: tokens in {totals['input']:.0f} / out {totals['output']:.0f} / cache write "
          f"{totals['cache_write_5m']:.0f} / cache read {totals['cache_read']:.0f}; "
          f"latency {totals['latency_s']:.1f}s; cost ${cost_usd(totals, price):.4f} ({cfg['default_model']})")
    print(f"schema_valid_rate: {schema_valid}/{len(CASES)} = {schema_valid / len(CASES):.2f}")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
