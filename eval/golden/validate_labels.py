"""Check golden-set label files.

Usage: python eval/golden/validate_labels.py [labels.csv ...]   (default: labels/*.csv)

Checks: every (sop, item) labelled exactly once per rater; statuses valid; seeded rows
(rater "manifest") agree with seeded_manifest.csv; no unknown (sop, item) pairs.
Prints the number of blank status cells and an estimated labelling time.
Exit code 0 only when there are no errors and no blanks.
"""

from __future__ import annotations

import csv
import sys
from collections import Counter
from pathlib import Path

GOLDEN = Path(__file__).resolve().parent
sys.path.insert(0, str(GOLDEN / "seeded"))
from make_seeded import checklist, read_index  # noqa: E402

STATUSES = {"PRESENT", "INCOMPLETE", "MISSING"}
MANIFEST_RATER = "manifest"
# ponytail: rough constants, refine with your own timings after the first few SOPs
READ_MIN = {"base": 8, "seeded": 2}  # read a base SOP; diff a variant against its parent
SEC_PER_CELL = 20


def load_expected(golden: Path = GOLDEN) -> tuple[dict, dict]:
    """(sop_id, item_id) -> 'base'|'seeded' for every pair, and the manifest-fixed statuses."""
    pairs, fixed = {}, {}
    types = {r["sop_id"]: r["sop_type"] for r in read_index(golden / "base" / "index.csv")}
    for sop, t in types.items():
        pairs.update({(sop, i): "base" for i in checklist(t)})
    with open(golden / "seeded" / "seeded_manifest.csv", newline="", encoding="utf-8") as f:
        for m in csv.DictReader(f):
            pairs.update({(m["variant"], i): "seeded" for i in checklist(types[m["parent"]])})
            fixed[(m["variant"], m["item_id"])] = m["expected_status"]
    return pairs, fixed


def validate(rows: list[dict], pairs: dict, fixed: dict) -> dict:
    errors, blanks, disputes, seen = [], Counter(), [], Counter()
    for n, r in enumerate(rows, start=2):
        key = (r["sop_id"], r["item_id"])
        status, rater = r["status"].strip().upper(), r["rater"].strip()
        if key not in pairs:
            errors.append(f"row {n}: unknown (sop, item) {key}")
            continue
        if "DISPUTE" in r.get("notes", "").upper():
            disputes.append(f"{key}: {r['notes'].strip()}")
        if not status:
            blanks[key] += 1
            continue
        if status not in STATUSES:
            errors.append(f"row {n}: invalid status {r['status']!r} for {key}")
        if not rater:
            errors.append(f"row {n}: status without rater for {key}")
            continue
        seen[(rater, key)] += 1
        if rater == MANIFEST_RATER:
            if key not in fixed:
                errors.append(f"row {n}: {key} is not a seeded edit but rater is 'manifest'")
            elif status != fixed[key]:
                errors.append(f"row {n}: {key} is {status}, manifest expects {fixed[key]}")
        elif key in fixed:
            errors.append(f"row {n}: {key} is pre-filled by the manifest; write DISPUTE in its notes instead")

    errors += [f"{rater} labelled {key} {c} times" for (rater, key), c in seen.items() if c > 1]
    errors += [f"seeded {key} has no manifest row" for key in fixed if (MANIFEST_RATER, key) not in seen]
    for rater in sorted({r for r, _ in seen} - {MANIFEST_RATER}):
        missing = [k for k in pairs if k not in fixed and (rater, k) not in seen]
        if missing:
            errors.append(f"{rater}: {len(missing)} (sop, item) pairs unlabelled, e.g. {missing[0]}")
    return {"errors": errors, "blanks": blanks, "disputes": disputes}


def estimate_minutes(blanks: Counter, pairs: dict) -> float:
    sops = {sop: pairs[(sop, item)] for sop, item in blanks}
    return sum(READ_MIN[kind] for kind in sops.values()) + sum(blanks.values()) * SEC_PER_CELL / 60


def main(argv: list[str] | None = None) -> int:
    paths = [Path(p) for p in (argv if argv is not None else sys.argv[1:])] \
        or sorted((GOLDEN / "labels").glob("*.csv"))
    rows = []
    for p in paths:
        with open(p, newline="", encoding="utf-8") as f:
            rows += list(csv.DictReader(f))
    pairs, fixed = load_expected()
    res = validate(rows, pairs, fixed)
    blanks = res["blanks"]
    by_kind = Counter(pairs[k] for k in blanks)
    for e in res["errors"]:
        print(f"ERROR  {e}")
    for d in res["disputes"]:
        print(f"DISPUTE  {d}")
    print(f"Files: {', '.join(str(p) for p in paths)}")
    print(f"Rows: {len(rows)}  errors: {len(res['errors'])}  disputes: {len(res['disputes'])}")
    print(f"Blank status cells: {sum(blanks.values())} "
          f"(base {by_kind['base']}, seeded {by_kind['seeded']}) across {len({s for s, _ in blanks})} SOPs")
    if blanks:
        print(f"Estimated labelling time: ~{estimate_minutes(blanks, pairs) / 60:.1f} h "
              f"({READ_MIN['base']} min per base SOP, {READ_MIN['seeded']} min per variant, "
              f"{SEC_PER_CELL} s per cell)")
    return 1 if res["errors"] or blanks else 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
