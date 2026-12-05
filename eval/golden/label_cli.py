"""Keyboard labelling tool for the golden set (human rater only).

Usage: python eval/golden/label_cli.py --rater <initials> [--file eval/golden/labels/rater1.csv]

Writes the labels CSV format of labels/labels_template.csv (sop_id, sop_type, item_id, status,
rater, notes), which validate_labels.py and score.py read. A missing file starts as a copy of the
template. The file is saved after every answer, so quitting (Q, Ctrl-C) loses nothing; the next
run resumes at the first unanswered cell.

Order: all base SOPs first. When every base cell is labelled, the --inherit step of
validate_labels.py runs automatically, and then only the variant cells that still need you are
shown, plus the seeded (rater "manifest") rows for a blind check.

Keys:  P/I/M  PRESENT / INCOMPLETE / MISSING
       U      unsure: pick the status you lean to, then the less favourable one is recorded
              with an "UNSURE: <reason>" note (LABELING_GUIDE "When unsure")
       D      DISPUTE a seeded row (asks for a reason; the manifest status is kept)
       B back one item   S skip   V view the SOP again   Q save and quit

Shown: the SOP text, the item description, and the guide's rule for that item. Never shown:
model output, earlier runs, or manifest statuses. On a seeded row the manifest status is
revealed only after you answer.
"""

from __future__ import annotations

import argparse
import csv
import os
import pydoc
import re
import shutil
import sys
from collections import Counter
from pathlib import Path

GOLDEN = Path(__file__).resolve().parent
sys.path.insert(0, str(GOLDEN))
from validate_labels import (  # noqa: E402
    INHERITED, LABEL_COLS, MANIFEST_RATER, estimate_minutes, inherit_rows, load_expected,
)
from make_seeded import UNIVERSAL_CHECKLIST, TYPE_SPECIFIC_CHECKLIST  # noqa: E402

LABELS = GOLDEN / "labels"
STATUS = {"P": "PRESENT", "I": "INCOMPLETE", "M": "MISSING"}
WORSE = {"PRESENT": "INCOMPLETE", "INCOMPLETE": "MISSING", "MISSING": "MISSING"}
ITEMS = {i["id"]: i for i in UNIVERSAL_CHECKLIST + [x for v in TYPE_SPECIFIC_CHECKLIST.values() for x in v]}


def guide_rules(path: Path = GOLDEN / "LABELING_GUIDE.md") -> dict[str, str]:
    """item_id -> that item's block of the per-item rules."""
    rules, cur = {}, None
    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"\*\*([A-Z]+\d+) ", line)
        if m:
            cur = m.group(1)
            rules[cur] = line
        elif line.startswith("#"):
            cur = None
        elif cur and line.strip():
            rules[cur] += "\n" + line
    return rules


def load(path: Path) -> list[dict]:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(LABELS / "labels_template.csv", path)
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def save(path: Path, rows: list[dict]) -> None:
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, LABEL_COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, path)  # atomic: a crash mid-write never leaves a half file


def checked(row: dict, rater: str) -> bool:
    """A manifest row this rater has already reviewed blind."""
    return f"{rater} agrees" in row["notes"] or "DISPUTE" in row["notes"].upper()


def todo(rows: list[dict], rater: str, pairs: dict, base: bool) -> list[int]:
    """Row indices still needing the rater, in file order (grouped by SOP)."""
    out = []
    for i, r in enumerate(rows):
        if (pairs.get((r["sop_id"], r["item_id"])) == "base") != base:
            continue
        if r["rater"] == MANIFEST_RATER:
            if not checked(r, rater):
                out.append(i)
        elif not r["status"].strip():
            out.append(i)
    return out


def sop_path(sop_id: str) -> Path:
    return GOLDEN / ("seeded/variants" if "__" in sop_id else "base") / f"{sop_id}.txt"


def label(sop_id: str) -> str:
    # ponytail: hides the edit suffix (it names the edited item); the file name on disk still has it
    return sop_id if "__" not in sop_id else f"{sop_id.split('__')[0]} (seeded variant)"


class Session:
    def __init__(self, path: Path, rater: str, getkey, readline, out=print, pager=pydoc.pager):
        self.path, self.rater = path, rater
        self.getkey, self.readline, self.out, self.pager = getkey, readline, out, pager
        self.rows = load(path)
        self.pairs, _ = load_expected()
        self.rules = guide_rules()

    def progress(self) -> str:
        base, var = todo(self.rows, self.rater, self.pairs, True), todo(self.rows, self.rater, self.pairs, False)
        blanks = Counter((self.rows[i]["sop_id"], self.rows[i]["item_id"]) for i in base + var)
        total = sum(1 for r in self.rows if r["rater"] == MANIFEST_RATER or not r["notes"].startswith(INHERITED))
        left = len(blanks)
        return (f"{total - left}/{total} done, {left} left, ~{estimate_minutes(blanks, self.pairs) / 60:.1f} h"
                if left else f"{total}/{total} done")

    def show_sop(self, sop_id: str) -> None:
        self.pager(f"=== {label(sop_id)} ===\n\n" + sop_path(sop_id).read_text(encoding="utf-8"))

    def ask_status(self, prompt: str) -> str | None:
        self.out(prompt)
        while True:
            k = self.getkey().upper()
            if k in STATUS:
                return STATUS[k]
            if k == "Q":
                return None

    def answer(self, row: dict) -> str:
        """Ask for one cell. Returns 'next', 'back', 'skip', 'view' or 'quit'."""
        seeded = row["rater"] == MANIFEST_RATER
        item = ITEMS[row["item_id"]]
        self.out(f"\n[{self.progress()}]  {label(row['sop_id'])}  ({row['sop_type']})")
        if seeded:
            self.out("SEEDED ROW: answer blind; the manifest status is shown after you answer.")
        self.out(f"{item['id']} {item['item']}: {item['description']}")
        self.out(self.rules.get(item["id"], "(no guide rule found)"))
        self.out("P/I/M  U unsure" + ("  D dispute" if seeded else "") + "  B back  S skip  V view SOP  Q quit")
        while True:
            k = self.getkey().upper()
            if k in ("B", "S", "V", "Q"):
                return {"B": "back", "S": "skip", "V": "view", "Q": "quit"}[k]
            if k == "D" and not seeded:
                self.out("D is only for seeded rows; use U or a note instead.")
                continue
            if k == "D":
                reason = self.readline("Dispute reason: ").strip()
                row["notes"] += f"; DISPUTE: {self.rater}: {reason}"
                return "next"
            note = ""
            if k == "U":
                lean = self.ask_status("Leaning to? P/I/M (Q cancel)")
                if lean is None:
                    continue
                status = WORSE[lean]
                note = f"UNSURE: {self.readline(f'Recording {status}. Why unsure (one line): ').strip()}"
            elif k in STATUS:
                status = STATUS[k]
            else:
                continue
            if seeded:
                expected = row["status"]
                self.out(f"Manifest status: {expected}. You said {status}.")
                if status == expected:
                    row["notes"] += f"; {self.rater} agrees" + (f" ({note})" if note else "")
                else:
                    reason = self.readline("Disagrees with the manifest. Dispute reason: ").strip()
                    row["notes"] += f"; DISPUTE: {self.rater} says {status}: {reason}" + (f" ({note})" if note else "")
            else:
                row.update(status=status, rater=self.rater, notes=note)
            return "next"

    def run_queue(self, queue: list[int]) -> str:
        """'done' or 'quit'. Skipped cells stay blank for the next run."""
        pos, history, shown = 0, [], None
        while pos < len(queue):
            row = self.rows[queue[pos]]
            if row["sop_id"] != shown:
                self.show_sop(row["sop_id"])
                shown = row["sop_id"]
            before = dict(row)
            act = self.answer(row)
            if act == "quit":
                return "quit"
            if act == "view":
                shown = None
            elif act == "back":
                if history:
                    pos, prev = history.pop()
                    self.rows[queue[pos]].update(prev)
                    save(self.path, self.rows)
                else:
                    self.out("Already at the first item of this session.")
            else:  # next or skip
                history.append((pos, before))
                save(self.path, self.rows)
                pos += 1
        return "done"

    def run(self) -> int:
        self.out(f"Labels file: {self.path}   rater: {self.rater}   {self.progress()}")
        if self.run_queue(todo(self.rows, self.rater, self.pairs, True)) == "quit":
            self.out(f"Saved. {self.progress()}. Run again to resume.")
            return 0
        if todo(self.rows, self.rater, self.pairs, True):
            self.out("Some base cells were skipped. Label them (run again) before the variants.")
            return 0
        n = inherit_rows(self.rows)
        save(self.path, self.rows)
        self.out(f"Base SOPs done. Inherited {n} variant cells from your parent labels "
                 "(check them against the diff; delete the 'inherited' note on any you change).")
        if self.run_queue(todo(self.rows, self.rater, self.pairs, False)) == "quit":
            self.out(f"Saved. {self.progress()}. Run again to resume.")
            return 0
        self.out(f"{self.progress()}. Now run: python eval/golden/validate_labels.py {self.path}")
        return 0


def getkey() -> str:  # pragma: no cover - needs a real terminal
    if os.name == "nt":
        import msvcrt
        return msvcrt.getwch()
    import termios
    import tty
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd)
        return sys.stdin.read(1)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - interactive
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--rater", required=True, help="your initials (written to the rater column)")
    ap.add_argument("--file", type=Path, default=LABELS / "rater1.csv")
    args = ap.parse_args(argv)
    if args.rater.strip().lower() == MANIFEST_RATER:
        ap.error("'manifest' is reserved")
    try:
        return Session(args.file, args.rater.strip(), getkey, input).run()
    except (KeyboardInterrupt, EOFError):
        print("\nSaved up to the last answer. Run again to resume.")
        return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
