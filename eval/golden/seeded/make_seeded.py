"""Generate seeded defect variants of the golden base SOPs.

Deterministic: fixed RNG seed, sorted inputs, pure text edits. For every base SOP
it makes exactly two variants:
  delete   — remove one checklist item's whole section      -> expected MISSING
  truncate — keep the first 20% of that section's words     -> expected INCOMPLETE
Each edit is logged in seeded_manifest.csv (with the removed line range), and
labels/labels_template.csv is rebuilt with the edited item pre-filled.

The expected status is a design intent, not a model output. If a rater thinks an
edit did not produce it (e.g. the content also appears elsewhere), they write
DISPUTE in that row's notes; see LABELING_GUIDE.md.

Usage: python eval/golden/seeded/make_seeded.py
"""

from __future__ import annotations

import csv
import random
import re
import sys
from pathlib import Path

SEEDED = Path(__file__).resolve().parent
GOLDEN = SEEDED.parent
sys.path.insert(0, str(GOLDEN.parents[1]))
from sop_review import TYPE_SPECIFIC_CHECKLIST, UNIVERSAL_CHECKLIST  # noqa: E402

SEED = 20261204
KEEP_FRACTION = 0.2
MIN_TRUNC_WORDS = 25  # shorter sections can't be truncated into a clear INCOMPLETE
NO_TRUNCATE = {"U10", "U11"}  # tables / signature blocks: partial ones aren't a clean "incomplete"
MANIFEST_COLS = ["variant", "parent", "item_id", "edit_type", "expected_status", "detail"]
LABEL_COLS = ["sop_id", "sop_type", "item_id", "status", "rater", "notes"]

# Item id -> regex on a section heading (upper-cased, leading number stripped).
HEADINGS = {
    "U01": r"^PURPOSE",
    "U02": r"^SCOPE",
    "U03": r"^RESPONSIBILIT",
    "U04": r"^REFERENCES$",
    "U05": r"^DEFINITIONS",
    "U06": r"^(MATERIALS|EQUIPMENT$)",
    "U07": r"^SAFETY",
    "U08": r"^(PROCEDURE|STEPS|HOW TO|WHAT TO DO|INSPECTION$)",
    "U09": r"^(DOCUMENTATION|RECORDS)",
    "U10": r"^REVISION HISTORY",
    "U11": r"^APPROVAL",
    "M01": r"^ENVIRONMENTAL CONDITIONS",
    "M02": r"^IN-PROCESS INSPECTION",
    "M03": r"^NON-?CONFORM",
    "M04": r"^EQUIPMENT QUALIFICATION",
    "C01": r"^CALIBRATION INTERVAL",
    "C02": r"^TRACEABILITY",
    "C03": r"^OUT-OF-(TOLERANCE|CALIBRATION)",
    "C04": r"^CALIBRATION LABEL",
    "CL01": r"^(CLEANING AGENT|CHEMICALS)",
    "CL02": r"^(RESIDUE|RINSE VERIFICATION)",
    "CL03": r"^(DEVIATIONS|NON-?CONFORM)",
    "CL04": r"^CLEANING FREQUENCY",
    "I01": r"^ACCEPTANCE CRITERIA",
    "I02": r"^SAMPLING",
    "I03": r"^(INSPECTION EQUIPMENT|MEASUREMENT AND TEST EQUIPMENT)",
    "I04": r"^DISPOSITION",
    "CP01": r"^COMPLAINT INTAKE",
    "CP02": r"^(MDR|REPORTABILITY)",
    "CP03": r"^(INVESTIGATION|ROOT CAUSE)",
    "CP04": r"^(CAPA|CORRECTIVE ACTION)",
}

RULE = re.compile(r"^-{20,}\s*$")
SUBHEAD = re.compile(r"^\d+\.\d+\s+\S.*[^.]$")  # "6.1  Title" — steps end with "." and are skipped
NUMBER = re.compile(r"^\d+(\.\d+)*\.?\s+")


def checklist(sop_type: str) -> list[str]:
    return [i["id"] for i in UNIVERSAL_CHECKLIST + TYPE_SPECIFIC_CHECKLIST[sop_type]]


def read_index(path: Path = GOLDEN / "base" / "index.csv") -> list[dict]:
    with open(path, newline="", encoding="utf-8") as f:
        return sorted(csv.DictReader(f), key=lambda r: r["sop_id"])


def sections(lines: list[str]) -> list[dict]:
    """Find headings. Level 1 = a line wrapped in dashed rules; level 2 = '6.1  Title'.

    Each section dict has title, level, start/end (lines[start:end] is the whole
    section, including a level-1 heading's rules) and body (first body line index).
    """
    found, bounds = [], []
    for i, line in enumerate(lines):
        if 0 < i < len(lines) - 1 and line.strip() and not RULE.match(line) \
                and RULE.match(lines[i - 1]) and RULE.match(lines[i + 1]):
            if not line.startswith("**"):
                found.append({"title": line.strip(), "level": 1, "start": i - 1, "body": i + 2})
                bounds.append(i - 1)
        elif SUBHEAD.match(line):
            found.append({"title": line.strip(), "level": 2, "start": i, "body": i + 1})
        if RULE.match(line) and i + 1 < len(lines) and lines[i + 1].startswith("**"):
            bounds.append(i)  # "** END OF DOCUMENT **" block closes the last section
    bounds.append(len(lines))
    for s in found:
        end1 = min(b for b in bounds if b > s["start"])
        if s["level"] == 1:
            s["end"] = end1
        else:
            nxt = [t["start"] for t in found if t["level"] == 2 and t["start"] > s["start"]]
            s["end"] = min([end1] + nxt)
    return found


def find_section(lines: list[str], item_id: str) -> dict | None:
    """First level-1 heading matching the item, else first level-2 one."""
    pat = re.compile(HEADINGS[item_id])
    hits = [s for s in sections(lines) if pat.search(NUMBER.sub("", s["title"]).upper())]
    return min(hits, key=lambda s: (s["level"], s["start"]), default=None)


def body_words(lines: list[str], sec: dict) -> int:
    return sum(len(line.split()) for line in lines[sec["body"]:sec["end"]])


def delete(lines: list[str], sec: dict) -> list[str]:
    return lines[:sec["start"]] + lines[sec["end"]:]


def truncate(lines: list[str], sec: dict) -> list[str]:
    keep = max(1, int(body_words(lines, sec) * KEEP_FRACTION))
    kept = []
    for line in lines[sec["body"]:sec["end"]]:
        words = line.split()
        if keep <= 0:
            break
        if len(words) > keep:  # cut this line at a word boundary
            indent = line[: len(line) - len(line.lstrip())]
            line = indent + " ".join(words[:keep])
        kept.append(line)
        keep -= len(words)
    return lines[:sec["body"]] + kept + [""] + lines[sec["end"]:]


def candidates(lines: list[str], sop_type: str) -> tuple[list, list]:
    dels, truncs = [], []
    for item in checklist(sop_type):
        sec = find_section(lines, item)
        if sec is None:
            continue
        dels.append((item, sec))
        if item not in NO_TRUNCATE and body_words(lines, sec) >= MIN_TRUNC_WORDS:
            truncs.append((item, sec))
    return dels, truncs


def build(base_dir: Path = GOLDEN / "base", out_dir: Path = SEEDED,
          labels_path: Path = GOLDEN / "labels" / "labels_template.csv",
          seed: int = SEED) -> list[dict]:
    rng = random.Random(seed)
    index = read_index(base_dir / "index.csv")
    variants_dir = out_dir / "variants"
    variants_dir.mkdir(parents=True, exist_ok=True)
    manifest, types = [], {r["sop_id"]: r["sop_type"] for r in index}

    for row in index:
        parent = row["sop_id"]
        lines = (base_dir / f"{parent}.txt").read_text(encoding="utf-8").splitlines()
        dels, truncs = candidates(lines, row["sop_type"])
        if not dels or not truncs:
            raise ValueError(f"{parent}: no deletable or truncatable section")
        d_item, d_sec = rng.choice(dels)
        truncs = [t for t in truncs if t[0] != d_item] or truncs
        t_item, t_sec = rng.choice(truncs)
        for edit, item, sec, fn, status in (
            ("delete", d_item, d_sec, delete, "MISSING"),
            ("truncate", t_item, t_sec, truncate, "INCOMPLETE"),
        ):
            variant = f"{parent}__{edit[:5]}_{item}"
            (variants_dir / f"{variant}.txt").write_text("\n".join(fn(lines, sec)) + "\n", encoding="utf-8")
            first = sec["start"] + 1 if edit == "delete" else sec["body"] + 1
            detail = f"'{sec['title']}' lines {first}-{sec['end']}"
            if edit == "truncate":
                detail += f" ({body_words(lines, sec)} words, kept {int(KEEP_FRACTION * 100)}%)"
            manifest.append({"variant": variant, "parent": parent, "item_id": item,
                             "edit_type": edit, "expected_status": status, "detail": detail})
            types[variant] = row["sop_type"]

    with open(out_dir / "seeded_manifest.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, MANIFEST_COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(manifest)

    fixed = {(m["variant"], m["item_id"]): m for m in manifest}
    labels_path.parent.mkdir(parents=True, exist_ok=True)
    with open(labels_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, LABEL_COLS, lineterminator="\n")
        w.writeheader()
        for sop_id in sorted(types):
            for item in checklist(types[sop_id]):
                m = fixed.get((sop_id, item))
                w.writerow({"sop_id": sop_id, "sop_type": types[sop_id], "item_id": item,
                            "status": m["expected_status"] if m else "",
                            "rater": "manifest" if m else "",
                            "notes": f"seeded {m['edit_type']}; pre-filled" if m else ""})
    return manifest


if __name__ == "__main__":  # pragma: no cover
    out = build()
    print(f"Wrote {len(out)} variants, seeded_manifest.csv and labels/labels_template.csv (seed {SEED}).")
