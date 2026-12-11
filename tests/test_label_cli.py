"""Labelling CLI: resume, back, UNSURE, DISPUTE, blind seeded rows, round-trip with validate_labels."""

import csv
import sys
from itertools import repeat
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "eval" / "golden"))
import label_cli as lc  # noqa: E402
import validate_labels as vl  # noqa: E402


def session(path, keys, lines=repeat("because"), log=None):
    keys = iter(keys)
    log = log if log is not None else []
    return lc.Session(path, "CY", lambda: next(keys), lambda prompt: next(lines),
                      out=log.append, pager=lambda text: log.append("PAGER"))


def rows(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_new_file_is_template_copy_and_resume(tmp_path):
    p = tmp_path / "rater1.csv"
    assert session(p, "PIq").run() == 0
    r = rows(p)
    assert len(r) == len(rows(lc.LABELS / "labels_template.csv"))
    assert (r[0]["status"], r[0]["rater"], r[1]["status"]) == ("PRESENT", "CY", "INCOMPLETE")
    assert r[2]["status"] == ""
    log = []
    s = session(p, "Mq", log=log)
    s.run()
    assert rows(p)[2]["status"] == "MISSING"
    assert " 2/" in log[0] and "h" in log[0]  # progress + time estimate shown on resume


def test_back_restores_previous_answer(tmp_path):
    p = tmp_path / "r.csv"
    session(p, "PBMBBIq").run()  # P on 1; back to 1; M on 1; back; back (no-op at start); I on 1
    r = rows(p)
    assert r[0]["status"] == "INCOMPLETE" and r[1]["status"] == ""


def test_skip_leaves_blank_and_view_repages(tmp_path):
    p = tmp_path / "r.csv"
    log = []
    session(p, "SVPq", log=log).run()
    r = rows(p)
    assert r[0]["status"] == "" and r[1]["status"] == "PRESENT" and log.count("PAGER") == 2


def test_unsure_records_less_favourable_with_note(tmp_path):
    p = tmp_path / "r.csv"
    session(p, "UPUMUqIq", lines=iter(["vague", "cut off", "x"])).run()
    r = rows(p)
    assert (r[0]["status"], r[0]["notes"]) == ("INCOMPLETE", "UNSURE: vague")
    assert (r[1]["status"], r[1]["notes"]) == ("MISSING", "UNSURE: cut off")
    assert r[2]["status"] == "INCOMPLETE" and r[2]["notes"] == ""  # U then Q cancels, then I


def test_d_refused_on_unseeded_row(tmp_path):
    p = tmp_path / "r.csv"
    log = []
    session(p, "DPq", log=log).run()
    assert rows(p)[0]["status"] == "PRESENT" and any("only for seeded" in x for x in log)


def _seeded_index(s):
    return next(i for i, r in enumerate(s.rows) if r["rater"] == vl.MANIFEST_RATER)


def test_seeded_rows_blind_then_agree_or_dispute(tmp_path):
    p = tmp_path / "r.csv"
    log = []
    s = session(p, "", log=log)
    i = _seeded_index(s)
    expected = s.rows[i]["status"]
    other = next(k for k, v in lc.STATUS.items() if v != expected)
    agree = next(k for k, v in lc.STATUS.items() if v == expected)

    pressed = []
    keys = iter(agree)
    s.getkey = lambda: pressed.append(len(log)) or next(keys)
    s.run_queue([i])
    reveal = next(n for n, x in enumerate(log) if x.startswith("Manifest status"))
    assert pressed and reveal >= pressed[0]  # revealed only after the answer key
    assert not any(s.rows[i]["notes"].split(";")[0] in x for x in log[:pressed[0]])  # manifest note hidden
    assert s.rows[i]["status"] == expected and s.rows[i]["notes"].endswith("; CY agrees")
    assert lc.checked(s.rows[i], "CY")

    s.rows[i]["notes"] = "seeded; pre-filled"
    s.getkey = iter(other).__next__
    s.run_queue([i])
    assert s.rows[i]["status"] == expected and "DISPUTE: CY says" in s.rows[i]["notes"]

    s.rows[i]["notes"] = "seeded; pre-filled"
    s.getkey = iter("D").__next__
    s.run_queue([i])
    assert s.rows[i]["notes"] == "seeded; pre-filled; DISPUTE: CY: because"
    res = vl.validate(rows(p), *vl.load_expected())
    assert any("DISPUTE" in d for d in res["disputes"])


def test_full_pass_round_trips_through_validate_labels(tmp_path):
    p = tmp_path / "rater1.csv"
    log = []
    s = session(p, repeat("M"), log=log)
    assert s.run() == 0
    assert any("Inherited" in x for x in log)
    assert vl.main([str(p)]) == 0  # 0 errors, 0 blanks
    r = rows(p)
    assert all(x["status"] for x in r)
    assert {x["rater"] for x in r} == {"CY", "manifest"}
    # every manifest row was checked once; a second run has nothing left to ask
    s2 = session(p, iter(()), log=[])
    assert s2.run() == 0


def test_skipped_base_blocks_variants(tmp_path):
    p = tmp_path / "r.csv"
    s = session(p, "", log=[])
    n_base = len(lc.todo(s.rows, "CY", s.pairs, True))
    log = []
    session(p, ["S"] + ["P"] * (n_base - 1), log=log).run()
    assert any("skipped" in x for x in log)
    assert all(not r["status"] for r in rows(p) if "__" in r["sop_id"] and r["rater"] != "manifest")


def test_guide_rules_cover_every_item():
    rules = lc.guide_rules()
    assert set(lc.ITEMS) <= set(rules)
    assert rules["U01"].startswith("**U01") and "Borderline" in rules["U01"]
