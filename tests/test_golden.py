"""Offline tests for the golden-set scaffolding (eval/golden). No API calls."""

import csv
import sys
from pathlib import Path

import pytest

GOLDEN = Path(__file__).resolve().parent.parent / "eval" / "golden"
sys.path.insert(0, str(GOLDEN))
sys.path.insert(0, str(GOLDEN / "seeded"))
import make_seeded as ms  # noqa: E402
import validate_labels as vl  # noqa: E402


def _read_csv(p):
    with open(p, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _build(tmp_path, name, seed=ms.SEED):
    out = tmp_path / name
    ms.build(out_dir=out, labels_path=out / "labels.csv", seed=seed)
    return out


def _texts(d):
    return {p.name: p.read_text(encoding="utf-8") for p in sorted((d / "variants").glob("*.txt"))}


# --- make_seeded -----------------------------------------------------------

def test_build_is_deterministic(tmp_path):
    a, b = _build(tmp_path, "a"), _build(tmp_path, "b")
    assert _read_csv(a / "seeded_manifest.csv") == _read_csv(b / "seeded_manifest.csv")
    assert _texts(a) == _texts(b)
    assert (a / "labels.csv").read_text() == (b / "labels.csv").read_text()


def test_committed_outputs_match_regeneration(tmp_path):
    out = _build(tmp_path, "fresh")
    assert _read_csv(out / "seeded_manifest.csv") == _read_csv(GOLDEN / "seeded" / "seeded_manifest.csv")
    assert _texts(out) == _texts(GOLDEN / "seeded")
    assert _read_csv(out / "labels.csv") == _read_csv(GOLDEN / "labels" / "labels_template.csv")


def test_other_seed_changes_choices(tmp_path):
    a, b = _build(tmp_path, "a"), _build(tmp_path, "b", seed=1)
    assert _read_csv(a / "seeded_manifest.csv") != _read_csv(b / "seeded_manifest.csv")


def test_manifest_shape():
    rows = _read_csv(GOLDEN / "seeded" / "seeded_manifest.csv")
    index = ms.read_index()
    assert len(rows) == 40 and len(index) == 20
    assert sorted(r["edit_type"] for r in rows) == ["delete"] * 20 + ["truncate"] * 20
    assert {r["parent"] for r in rows} == {r["sop_id"] for r in index}
    expected = {"delete": "MISSING", "truncate": "INCOMPLETE"}
    types = {r["sop_id"]: r["sop_type"] for r in index}
    for r in rows:
        assert r["expected_status"] == expected[r["edit_type"]]
        assert r["item_id"] in ms.checklist(types[r["parent"]])


def test_edits_actually_change_text():
    for r in _read_csv(GOLDEN / "seeded" / "seeded_manifest.csv"):
        parent = (GOLDEN / "base" / f"{r['parent']}.txt").read_text(encoding="utf-8").splitlines()
        variant = (GOLDEN / "seeded" / "variants" / f"{r['variant']}.txt").read_text(encoding="utf-8").splitlines()
        sec = ms.find_section(parent, r["item_id"])
        assert len(variant) < len(parent) or ms.body_words(variant, sec) < ms.body_words(parent, sec)
        if r["edit_type"] == "delete":
            assert sec["title"] not in variant
        else:
            assert sec["title"] in variant


SAMPLE = """HEADER
-----------------------------
1. PURPOSE
-----------------------------
one two three four five six seven eight nine ten
eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty
twentyone twentytwo twentythree twentyfour twentyfive

-----------------------------
2. PROCEDURE
-----------------------------
2.1  Sub Heading
step text.
2.2  Other Heading
more.
-----------------------------
** END OF DOCUMENT **
-----------------------------""".splitlines()


def test_sections_delete_and_truncate_on_sample():
    sec = ms.find_section(SAMPLE, "U01")
    assert sec["title"] == "1. PURPOSE" and ms.body_words(SAMPLE, sec) == 25
    deleted = ms.delete(SAMPLE, sec)
    assert "1. PURPOSE" not in deleted and "2. PROCEDURE" in deleted
    cut = ms.truncate(SAMPLE, sec)
    assert ms.body_words(cut, ms.find_section(cut, "U01")) == 5
    proc = ms.find_section(SAMPLE, "U08")
    assert SAMPLE[proc["end"] + 1] == "** END OF DOCUMENT **"  # end block is not part of the section
    subs = [s for s in ms.sections(SAMPLE) if s["level"] == 2]
    assert [s["title"] for s in subs] == ["2.1  Sub Heading", "2.2  Other Heading"]
    assert subs[0]["end"] == subs[1]["start"]
    assert ms.find_section(SAMPLE, "U10") is None


def test_build_rejects_sop_without_candidates(tmp_path):
    base = tmp_path / "base"
    base.mkdir()
    (base / "index.csv").write_text("sop_id,sop_type,device_class,source\nx,cleaning,I,synthetic\n")
    (base / "x.txt").write_text("no headings here\n")
    with pytest.raises(ValueError, match="no deletable"):
        ms.build(base_dir=base, out_dir=tmp_path / "out", labels_path=tmp_path / "l.csv")


# --- validate_labels -------------------------------------------------------

@pytest.fixture(scope="module")
def expected():
    return vl.load_expected()


@pytest.fixture
def template():
    return _read_csv(GOLDEN / "labels" / "labels_template.csv")


def _fill(rows, rater="CY", status="PRESENT"):
    for r in rows:
        if not r["status"]:
            r["status"], r["rater"] = status, rater
    return rows


def test_template_has_only_blanks(template, expected):
    res = vl.validate(template, *expected)
    assert res["errors"] == []
    assert sum(res["blanks"].values()) == 860
    pairs = expected[0]
    assert vl.estimate_minutes(res["blanks"], pairs) == pytest.approx(20 * 8 + 40 * 2 + 860 * 20 / 60)


def test_complete_labels_pass(template, expected):
    res = vl.validate(_fill(template), *expected)
    assert res["errors"] == [] and not res["blanks"]


def test_two_raters_pass(template, expected):
    rows = _fill([dict(r) for r in template], "A") + [r for r in _fill([dict(r) for r in template], "B")
                                                      if r["rater"] == "B"]
    assert vl.validate(rows, *expected)["errors"] == []


@pytest.mark.parametrize("mutate, message", [
    (lambda rows: rows.append(dict(rows[0])), "times"),
    (lambda rows: rows[0].update(status="MAYBE"), "invalid status"),
    (lambda rows: rows[0].update(rater=""), "without rater"),
    (lambda rows: rows[0].update(sop_id="nope"), "unknown"),
    (lambda rows: rows.pop(0), "unlabelled"),
    (lambda rows: next(r for r in rows if r["rater"] == "manifest").update(status="PRESENT"), "manifest expects"),
    (lambda rows: next(r for r in rows if r["rater"] == "manifest").update(rater="CY"), "pre-filled"),
    (lambda rows: next(r for r in rows if r["rater"] == "CY").update(rater="manifest"), "not a seeded edit"),
])
def test_validator_catches(template, expected, mutate, message):
    rows = _fill(template)
    rows.sort(key=lambda r: r["rater"] == "manifest")  # rows[0] is a human-labelled row
    mutate(rows)
    assert any(message in e for e in vl.validate(rows, *expected)["errors"])


def test_dropped_manifest_row_is_error(template, expected):
    rows = [r for r in _fill(template) if r["rater"] != "manifest"]
    assert sum("no manifest row" in e for e in vl.validate(rows, *expected)["errors"]) == 40


def test_dispute_is_reported_not_error(template, expected):
    rows = _fill(template)
    next(r for r in rows if r["rater"] == "manifest")["notes"] = "DISPUTE: also in section 9"
    res = vl.validate(rows, *expected)
    assert res["errors"] == [] and len(res["disputes"]) == 1


def test_main_exit_codes(tmp_path, template, capsys):
    assert vl.main([str(GOLDEN / "labels" / "labels_template.csv")]) == 1
    assert "Blank status cells: 860" in capsys.readouterr().out
    done = tmp_path / "labels_cy.csv"
    with open(done, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, ms.LABEL_COLS)
        w.writeheader()
        w.writerows(_fill(template))
    assert vl.main([str(done)]) == 0
    assert vl.main([]) == 1  # default: labels/*.csv = the template


# --- smoke list --------------------------------------------------------------

def test_smoke_list(expected):
    ids = [l.strip() for l in (GOLDEN / "smoke.txt").read_text().splitlines()
           if l.strip() and not l.startswith("#")]
    assert len(ids) == len(set(ids)) == 15
    sops = {sop for sop, _ in expected[0]}
    assert set(ids) <= sops
    manifest = {r["variant"]: r["parent"] for r in _read_csv(GOLDEN / "seeded" / "seeded_manifest.csv")}
    types = {r["sop_id"]: r["sop_type"] for r in ms.read_index()}
    assert {types[manifest.get(i, i)] for i in ids} == set(ms.TYPE_SPECIFIC_CHECKLIST)
    assert any(i in manifest for i in ids) and any(i not in manifest for i in ids)



# --- inheritance from parent labels ----------------------------------------

def _base_filled(template, status="PRESENT"):
    for r in template:
        if not r["status"] and "__" not in r["sop_id"]:
            r["status"], r["rater"] = status, "CY"
    return template


def _row(rows, sop, item):
    return next(r for r in rows if r["sop_id"] == sop and r["item_id"] == item)


def test_inherit_missing_parent_fills_everything(template, expected):
    rows = _base_filled(template, "MISSING")
    assert vl.inherit_rows(rows) == 560
    res = vl.validate(rows, *expected)
    assert res["errors"] == [] and not res["blanks"]


def test_inherit_skips_overlapping_and_headless_items(template):
    rows = _base_filled(template)
    vl.inherit_rows(rows)
    v = "acme_orthonav_inspection_sop__delet_U02"  # Scope deleted
    assert _row(rows, v, "U01")["notes"] == "inherited from acme_orthonav_inspection_sop"
    assert _row(rows, v, "U02")["rater"] == "manifest"
    assert _row(rows, v, "I01")["status"] == ""  # no own heading in parent -> rater decides
    # C04 lived in subsection 9.4, inside section 9 (U09) -> U09 overlaps the edit, stays blank
    c = "acme_igs_optical_tracker_calibration_sop__delet_C04"
    assert _row(rows, c, "U09")["status"] == ""
    assert _row(rows, c, "U08")["status"] == "PRESENT"
    assert _row(rows, "syn_mfg_04_pouch_sealing__trunc_U08", "U01")["status"] == "PRESENT"


def test_inherit_refreshes_but_keeps_manual_edits(template):
    rows = _base_filled(template)
    vl.inherit_rows(rows)
    v, p = "syn_cal_01_torque_wrench__delet_U09", "syn_cal_01_torque_wrench"
    _row(rows, v, "U02").update(status="INCOMPLETE", notes="checked by hand")
    _row(rows, p, "U01")["status"] = "INCOMPLETE"
    vl.inherit_rows(rows)
    assert _row(rows, v, "U01")["status"] == "INCOMPLETE"
    assert _row(rows, v, "U02")["status"] == "INCOMPLETE"
    _row(rows, p, "U01")["status"] = ""  # parent unlabelled again -> inherited row cleared
    vl.inherit_rows(rows)
    assert _row(rows, v, "U01")["status"] == ""


def test_inherit_needs_one_rater(template):
    with pytest.raises(ValueError, match="exactly one"):
        vl.inherit_rows(template)
    rows = _base_filled(template)
    rows[0]["rater"] = "XX"
    with pytest.raises(ValueError, match="exactly one"):
        vl.inherit_rows(rows)


def test_main_inherit(tmp_path, template, capsys):
    f = tmp_path / "labels_cy.csv"
    with open(f, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, ms.LABEL_COLS)
        w.writeheader()
        w.writerows(_base_filled(template, "MISSING"))
    assert vl.main(["--inherit", str(f)]) == 0
    assert "Inherited 560" in capsys.readouterr().out
    assert sum(r["notes"].startswith("inherited") for r in _read_csv(f)) == 560
    assert vl.main(["--inherit"]) == 2
    assert vl.main(["--inherit", str(GOLDEN / "labels" / "labels_template.csv")]) == 2
