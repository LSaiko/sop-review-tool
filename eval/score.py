"""Score a cached run against the human labels.

Usage: python eval/score.py RUN_DIR [--labels CSV] [--rater2 CSV] [--overall-labels CSV]

Ground truth is the --labels file (human rater; seeded rows pre-filled from the manifest).
Model output is only ever the prediction side. Writes RUN_DIR/results.json and results.md.

Metrics: per-status and per-item precision/recall/F1, macro-F1 over the 3 statuses, MISSING
recall, Cohen's kappa (model vs human, and human rater 1 vs rater 2), overall-status accuracy +
confusion matrix. 95% CIs: percentile bootstrap over SOPs (documents are resampled, not items,
because items within one SOP are correlated), 2,000 resamples, fixed seed.

A labelled item the model gave no answer for (call failed, or item omitted) is scored as
NO_ANSWER: it counts against recall/accuracy, never silently dropped.
"""

import argparse
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
LABELS = ROOT / "eval" / "golden" / "labels"
STATUSES = ["PRESENT", "INCOMPLETE", "MISSING"]
OVERALL = ["READY FOR QA REVIEW", "NEEDS REVISION", "MAJOR GAPS"]
NO_ANSWER = "NO_ANSWER"
N_BOOT = 2000
SEED = 20261204


# ---------------------------------------------------------------- loading

def load_run(run_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """(items[sop_id,item_id,pred], overall[sop_id,pred], info) from responses.jsonl."""
    recs = [json.loads(ln) for ln in (Path(run_dir) / "responses.jsonl").read_text(
        encoding="utf-8").splitlines() if ln.strip()]
    items = [{"sop_id": r["sop_id"], "item_id": f["id"], "pred": f["status"]}
             for r in recs if r["review"] for f in r["review"]["findings"]]
    overall = [{"sop_id": r["sop_id"], "pred": r["review"]["overall_status"]}
               for r in recs if r["review"]]
    usage = pd.DataFrame([r["usage"] for r in recs if r.get("usage")])
    info = {"model": recs[0]["model"] if recs else None, "n_sops_run": len(recs),
            "errors": {r["sop_id"]: r["error"] for r in recs if not r["review"]},
            "usage_total": {k: int(v) for k, v in usage.sum().items()} if len(usage) else {},
            "latency_s_median": (float(np.median(lat)) if (lat := [r["latency_s"] for r in recs
                                 if r.get("latency_s") is not None]) else None)}
    return (pd.DataFrame(items, columns=["sop_id", "item_id", "pred"]),
            pd.DataFrame(overall, columns=["sop_id", "pred"]), info)


def load_labels(path: Path) -> pd.DataFrame:
    """Non-blank (sop_id, item_id, status) rows of a rater's labels CSV."""
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    df = df[df["status"].str.strip() != ""]
    return df[["sop_id", "item_id", "status"]].reset_index(drop=True)


# ---------------------------------------------------------------- metrics

def confusions(df: pd.DataFrame, gold: str, pred: str, labels: list[str]) -> tuple[np.ndarray, list]:
    """Per-SOP confusion matrices, shape (n_sop, k, k); rows = gold, cols = pred."""
    sops = sorted(df["sop_id"].unique())
    idx = {lab: i for i, lab in enumerate(labels)}
    cms = np.zeros((len(sops), len(labels), len(labels)))
    np.add.at(cms, (df["sop_id"].map({s: i for i, s in enumerate(sops)}).to_numpy(),
                    df[gold].map(idx).to_numpy(), df[pred].map(idx).to_numpy()), 1)
    return cms, sops


def prf(cm: np.ndarray, k: int = 3) -> dict:
    """Precision/recall/F1 for the first k classes of a (pooled) confusion matrix.
    F1 = 2TP / (predicted + support); a class absent from both gold and pred is NaN (skipped
    by macro-F1); 0/0 precision or recall is 0."""
    tp, pred, sup = np.diag(cm)[:k], cm.sum(0)[:k], cm.sum(1)[:k]
    with np.errstate(invalid="ignore", divide="ignore"):
        p = np.where(pred > 0, tp / pred, 0.0)
        r = np.where(sup > 0, tp / sup, 0.0)
        f1 = np.where(pred + sup > 0, 2 * tp / (pred + sup), np.nan)
    return {"precision": p, "recall": r, "f1": f1, "support": sup}


def macro_f1(cm: np.ndarray) -> float:
    f1 = prf(cm)["f1"]
    return float(np.nanmean(f1)) if not np.all(np.isnan(f1)) else float("nan")


def missing_recall(cm: np.ndarray) -> float:
    i = STATUSES.index("MISSING")
    return float(cm[i, i] / cm[i].sum()) if cm[i].sum() else float("nan")


def kappa(cm: np.ndarray) -> float:
    """Cohen's (unweighted) kappa from a square confusion matrix."""
    n = cm.sum()
    if n == 0:
        return float("nan")
    po = np.trace(cm) / n
    pe = (cm.sum(0) @ cm.sum(1)) / n**2
    return float((po - pe) / (1 - pe)) if pe < 1 else float("nan")


def accuracy(cm: np.ndarray) -> float:
    return float(np.trace(cm) / cm.sum()) if cm.sum() else float("nan")


def boot_weights(n_sop: int, n_boot: int = N_BOOT, seed: int = SEED) -> np.ndarray:
    """(n_boot, n_sop) counts of how often each SOP is drawn in each resample."""
    draws = np.random.default_rng(seed).integers(0, n_sop, (n_boot, n_sop))
    w = np.zeros((n_boot, n_sop))
    np.add.at(w, (np.repeat(np.arange(n_boot), n_sop), draws.ravel()), 1)
    return w


def boot_stats(cms: np.ndarray, stat, w: np.ndarray) -> np.ndarray:
    return np.array([stat(c) for c in np.einsum("bs,sij->bij", w, cms)])


def with_ci(cms: np.ndarray, stat, w: np.ndarray | None = None) -> dict:
    w = boot_weights(len(cms)) if w is None else w
    vals = boot_stats(cms, stat, w)
    lo, hi = (np.nanpercentile(vals, [2.5, 97.5]) if not np.all(np.isnan(vals))
              else (float("nan"),) * 2)
    return {"value": stat(cms.sum(0)), "ci95": [float(lo), float(hi)]}


# ---------------------------------------------------------------- scoring

def item_frame(gold: pd.DataFrame, items: pd.DataFrame, sops_run) -> pd.DataFrame:
    """Gold rows for SOPs in the run, joined to predictions (missing -> NO_ANSWER)."""
    df = gold[gold["sop_id"].isin(set(sops_run))].merge(items, on=["sop_id", "item_id"], how="left")
    return df.fillna({"pred": NO_ANSWER})


def score(run_dir: Path, labels: Path, rater2: Path | None = None,
          overall_labels: Path | None = None) -> dict:
    items, overall, info = load_run(run_dir)
    sops_run = set(overall["sop_id"]) | set(info["errors"])
    df = item_frame(load_labels(labels), items, sops_run)
    if df.empty:
        raise ValueError(f"no labelled items in {labels} for the SOPs in {run_dir}")
    labs = STATUSES + [NO_ANSWER]
    cms, sops = confusions(df, "status", "pred", labs)
    w = boot_weights(len(sops))
    pooled = cms.sum(0)

    per_status = {}
    for j, s in enumerate(STATUSES):
        per_status[s] = {m: with_ci(cms, lambda c, m=m, j=j: float(prf(c)[m][j]), w)
                         for m in ("precision", "recall", "f1")}
        per_status[s]["support"] = int(pooled[j].sum())
    per_item = {}
    for item_id, g in df.groupby("item_id"):
        c = confusions(g, "status", "pred", labs)[0].sum(0)
        m = prf(c)
        per_item[item_id] = {"n": int(c.sum()), "accuracy": accuracy(c), "macro_f1": macro_f1(c),
                             **{f"{s}_f1": float(m["f1"][j]) for j, s in enumerate(STATUSES)},
                             "missing_recall": missing_recall(c)}

    res = {
        "model": info["model"], "date": datetime.now(timezone.utc).date().isoformat(),
        "git_sha": _git_sha(), "run_dir": Path(run_dir).name, "labels": Path(labels).name,
        "n_sops_scored": len(sops), "n_items": int(pooled.sum()),
        "n_no_answer": int(pooled[:, -1].sum()), "errors": info["errors"],
        "bootstrap": {"unit": "sop", "n_resamples": N_BOOT, "seed": SEED, "ci": "percentile 95%"},
        "macro_f1": with_ci(cms, macro_f1, w),
        "missing_recall": with_ci(cms, missing_recall, w),
        "kappa_model_vs_human": with_ci(cms, kappa, w),
        "per_status": per_status, "per_item": per_item,
        "confusion_items": _table(pooled, STATUSES, labs),
        "usage_total": info["usage_total"], "latency_s_median": info["latency_s_median"],
    }
    if rater2:
        both = load_labels(labels).merge(load_labels(rater2), on=["sop_id", "item_id"],
                                         suffixes=("_1", "_2"))
        c2, s2 = confusions(both, "status_1", "status_2", STATUSES)
        res["kappa_inter_rater"] = {**with_ci(c2, kappa), "n_items": int(c2.sum()),
                                    "n_sops": len(s2), "file": Path(rater2).name}
    if overall_labels:
        og = pd.read_csv(overall_labels, dtype=str)[["sop_id", "overall_status"]]
        od = og[og["sop_id"].isin(sops_run)].merge(overall, on="sop_id", how="left")
        od = od.fillna({"pred": NO_ANSWER})
        oc = confusions(od, "overall_status", "pred", OVERALL + [NO_ANSWER])[0]
        res["overall"] = {"accuracy": with_ci(oc, accuracy), "n_sops": len(od),
                          "confusion": _table(oc.sum(0), OVERALL, OVERALL + [NO_ANSWER])}
    return res


def _table(cm: np.ndarray, rows: list[str], cols: list[str]) -> dict:
    return {g: {p: int(cm[i, j]) for j, p in enumerate(cols)} for i, g in enumerate(rows)}


def _git_sha() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True,
                              cwd=ROOT, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):  # pragma: no cover
        return None


def _fmt(m: dict) -> str:
    return f"{m['value']:.3f} [{m['ci95'][0]:.3f}, {m['ci95'][1]:.3f}]"


def to_markdown(res: dict) -> str:
    lines = [f"# Eval results: {res['model']} ({res['date']}, {str(res['git_sha'])[:7]})", "",
             f"{res['n_sops_scored']} SOPs, {res['n_items']} labelled items "
             f"({res['n_no_answer']} with no model answer). 95% CI: bootstrap over SOPs, "
             f"{N_BOOT} resamples, seed {SEED}.", "",
             "| Metric | Value [95% CI] |", "|---|---|",
             f"| Macro-F1 (3 statuses) | {_fmt(res['macro_f1'])} |",
             f"| **MISSING recall** | {_fmt(res['missing_recall'])} |",
             f"| Cohen's κ model vs human | {_fmt(res['kappa_model_vs_human'])} |"]
    if "kappa_inter_rater" in res:
        lines.append(f"| Cohen's κ rater 1 vs 2 (n={res['kappa_inter_rater']['n_items']}) | "
                     f"{_fmt(res['kappa_inter_rater'])} |")
    if "overall" in res:
        lines.append(f"| Overall-status accuracy | {_fmt(res['overall']['accuracy'])} |")
    lines += ["", "| Status | Precision | Recall | F1 | Support |", "|---|---|---|---|---|"]
    for s, m in res["per_status"].items():
        lines.append(f"| {s} | {_fmt(m['precision'])} | {_fmt(m['recall'])} | {_fmt(m['f1'])} "
                     f"| {m['support']} |")
    cols = list(next(iter(res["confusion_items"].values())))
    lines += ["", "Item confusion (rows = human, cols = model)", "",
              "| | " + " | ".join(cols) + " |", "|---" * (len(cols) + 1) + "|"]
    lines += [f"| {g} | " + " | ".join(str(v) for v in r.values()) + " |"
              for g, r in res["confusion_items"].items()]
    lines += ["", "| Item | n | Accuracy | Macro-F1 | MISSING recall |", "|---|---|---|---|---|"]
    lines += [f"| {i} | {m['n']} | {m['accuracy']:.3f} | {m['macro_f1']:.3f} | "
              f"{m['missing_recall']:.3f} |" for i, m in sorted(res["per_item"].items())]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> dict:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run_dir", type=Path)
    ap.add_argument("--labels", type=Path, default=LABELS / "rater1.csv")
    ap.add_argument("--rater2", type=Path, default=None)
    ap.add_argument("--overall-labels", type=Path, default=None)
    args = ap.parse_args(argv)
    res = score(args.run_dir, args.labels, args.rater2, args.overall_labels)
    (args.run_dir / "results.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    (args.run_dir / "results.md").write_text(to_markdown(res), encoding="utf-8")
    print(to_markdown(res))
    return res


if __name__ == "__main__":  # pragma: no cover
    main()
