"""Paired bootstrap test of macro-F1 between two runs (B minus A).

Usage: python eval/compare.py RUN_A RUN_B [--labels CSV]

Both runs are scored on the SOPs they share; each resample draws the same SOPs for A and B,
so the CI is on the paired difference. Two-sided p = 2 * min(P(diff <= 0), P(diff >= 0)).
"""

import argparse
import json
from pathlib import Path

import numpy as np

from score import LABELS, NO_ANSWER, STATUSES, boot_stats, boot_weights, confusions, \
    item_frame, load_labels, load_run, macro_f1


def compare(run_a: Path, run_b: Path, labels: Path) -> dict:
    gold = load_labels(labels)
    frames = []
    for run in (run_a, run_b):
        items, overall, info = load_run(run)
        frames.append(item_frame(gold, items, set(overall["sop_id"]) | set(info["errors"])))
    common = set(frames[0]["sop_id"]) & set(frames[1]["sop_id"])
    if not common:
        raise ValueError("the two runs share no labelled SOPs")
    labs = STATUSES + [NO_ANSWER]
    cms = [confusions(f[f["sop_id"].isin(common)], "status", "pred", labs)[0] for f in frames]
    w = boot_weights(len(common))
    diff = boot_stats(cms[1], macro_f1, w) - boot_stats(cms[0], macro_f1, w)
    a, b = macro_f1(cms[0].sum(0)), macro_f1(cms[1].sum(0))
    return {"run_a": Path(run_a).name, "run_b": Path(run_b).name, "n_sops": len(common),
            "macro_f1_a": a, "macro_f1_b": b, "diff": b - a,
            "ci95": [float(x) for x in np.nanpercentile(diff, [2.5, 97.5])],
            "p_value": float(min(1.0, 2 * min(np.mean(diff <= 0), np.mean(diff >= 0))))}


def main(argv: list[str] | None = None) -> dict:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run_a", type=Path)
    ap.add_argument("run_b", type=Path)
    ap.add_argument("--labels", type=Path, default=LABELS / "rater1.csv")
    args = ap.parse_args(argv)
    res = compare(args.run_a, args.run_b, args.labels)
    print(json.dumps(res, indent=2))
    return res


if __name__ == "__main__":  # pragma: no cover
    main()
