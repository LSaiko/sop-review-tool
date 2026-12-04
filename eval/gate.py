"""Regression gate for a scored run (the acceptance criterion for prompt/model changes).

Usage: python eval/gate.py RUN_DIR --set smoke|full [--baseline eval/baseline.json]

FAIL if schema-valid rate < 99%, or macro-F1 < baseline macro-F1 x 0.95 (a >5% relative drop).
Without RUN_DIR/results.json (no human labels yet) or without a baseline for this set, the
F1 check is reported as NOT EVALUATED rather than passed. Prints a markdown table; exit 1 = fail.
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASELINE = ROOT / "eval" / "baseline.json"
MIN_SCHEMA_VALID = 0.99
MAX_REL_DROP = 0.05


def gate(run_dir: Path, which: str, baseline: Path = BASELINE) -> tuple[bool, str]:
    run_dir = Path(run_dir)
    c = json.loads((run_dir / "costs.json").read_text(encoding="utf-8"))
    rows, ok = [], c["schema_valid_rate"] >= MIN_SCHEMA_VALID
    rows.append(("Schema-valid rate", f"{c['schema_valid_rate']:.2%}", f">= {MIN_SCHEMA_VALID:.0%}",
                 "PASS" if ok else "FAIL"))
    res_p = run_dir / "results.json"
    base = json.loads(baseline.read_text(encoding="utf-8")).get(which) if baseline.exists() else None
    if res_p.exists():
        res = json.loads(res_p.read_text(encoding="utf-8"))
        f1 = res["macro_f1"]["value"]
        ci = res["macro_f1"]["ci95"]
        if base:
            floor = base["macro_f1"] * (1 - MAX_REL_DROP)
            f1_ok = f1 >= floor
            ok &= f1_ok
            rows.append(("Macro-F1", f"{f1:.3f} [{ci[0]:.3f}, {ci[1]:.3f}]",
                         f">= {floor:.3f} (baseline {base['macro_f1']:.3f} - 5%)",
                         "PASS" if f1_ok else "FAIL"))
        else:
            rows.append(("Macro-F1", f"{f1:.3f}", f"no '{which}' baseline", "NOT EVALUATED"))
        rows.append(("MISSING recall", f"{res['missing_recall']['value']:.3f}", "report", "-"))
        rows.append(("Cohen's κ", f"{res['kappa_model_vs_human']['value']:.3f}", "report", "-"))
    else:
        rows.append(("Macro-F1", "n/a", "no human labels", "NOT EVALUATED"))
    p95 = "n/a" if c["latency_p95_s"] is None else f"{c['latency_p95_s']}s"
    rows += [("$/SOP", f"${c['usd_per_sop']:.4f}", "report", "-"),
             ("Latency p95", p95, "report", "-")]
    md = [f"## Eval gate: {c['model']} ({which}, {c['n_sops']} SOPs) — {'PASS' if ok else 'FAIL'}",
          "", "| Check | Value | Criterion | Result |", "|---|---|---|---|"]
    md += [f"| {' | '.join(r)} |" for r in rows]
    return ok, "\n".join(md) + "\n"


def main(argv: list[str] | None = None) -> bool:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run_dir", type=Path)
    ap.add_argument("--set", dest="which", choices=["smoke", "full"], required=True)
    ap.add_argument("--baseline", type=Path, default=BASELINE)
    args = ap.parse_args(argv)
    ok, md = gate(args.run_dir, args.which, args.baseline)
    print(md)
    return ok


if __name__ == "__main__":  # pragma: no cover
    sys.exit(0 if main() else 1)
