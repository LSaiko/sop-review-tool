"""Offline tests for eval/run_eval.py, score.py, compare.py. Expected metrics are worked by hand."""

import csv
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "eval"))
import compare  # noqa: E402
import run_eval  # noqa: E402
import score  # noqa: E402

# --- hand fixture ---------------------------------------------------------------------------
# s1: human P,P,M  model P,I,M    s2: human I,M  model I,P    s3: human M, model call failed
# Pooled (s1+s2), rows human P/I/M, cols model P/I/M:  P[1,1,0] I[0,1,0] M[1,0,1]
#   PRESENT    P=1/2 R=1/2 F1=1/2
#   INCOMPLETE P=1/2 R=1   F1=2/3
#   MISSING    P=1   R=1/2 F1=2/3      macro-F1 = 11/18
#   kappa: po=3/5, pe=(2*2+1*2+2*1)/25=8/25 -> (3/5-8/25)/(17/25) = 7/17
GOLD = [("s1", "U01", "PRESENT"), ("s1", "U02", "PRESENT"), ("s1", "U03", "MISSING"),
        ("s2", "U01", "INCOMPLETE"), ("s2", "U02", "MISSING"), ("s3", "U01", "MISSING"),
        ("not_run", "U01", "PRESENT")]
PRED = {"s1": [("U01", "PRESENT"), ("U02", "INCOMPLETE"), ("U03", "MISSING")],
        "s2": [("U01", "INCOMPLETE"), ("U02", "PRESENT")]}
OVERALL_PRED = {"s1": "MAJOR GAPS", "s2": "READY FOR QA REVIEW"}


def _finding(i, s):
    return {"id": i, "item": "x", "regulation": "820", "status": s, "evidence": "e",
            "recommendation": None if s == "PRESENT" else "fix"}


def _write_run(d: Path, pred=PRED, error_sops=("s3",)):
    d.mkdir(parents=True, exist_ok=True)
    recs = [{"sop_id": s, "model": "m", "error": None, "latency_s": 1.0,
             "usage": {"input_tokens": 10, "output_tokens": 5},
             "review": {"overall_status": OVERALL_PRED.get(s, "NEEDS REVISION"),
                        "overall_rationale": "r", "findings": [_finding(i, st) for i, st in f]}}
            for s, f in pred.items()]
    recs += [{"sop_id": s, "model": "m", "review": None, "error": "boom", "usage": None,
              "latency_s": None} for s in error_sops]
    (d / "responses.jsonl").write_text("\n".join(json.dumps(r) for r in recs), encoding="utf-8")
    return d


def _write_labels(p: Path, rows):
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["sop_id", "sop_type", "item_id", "status", "rater", "notes"])
        w.writerows([(s, "cleaning", i, st, "r", "") for s, i, st in rows])
        w.writerow(("s9", "cleaning", "U01", "", "", ""))  # blank: ignored
    return p


@pytest.fixture
def fx(tmp_path):
    return _write_run(tmp_path / "run"), _write_labels(tmp_path / "gold.csv", GOLD)


# --- metric primitives ----------------------------------------------------------------------

def test_kappa_textbook_2x2():
    # po=.7, pe=(25*30+25*20)/50^2=.5 -> kappa=.4
    assert score.kappa(np.array([[20, 5], [10, 15]])) == pytest.approx(0.4)


def test_kappa_degenerate():
    assert np.isnan(score.kappa(np.zeros((3, 3))))
    assert np.isnan(score.kappa(np.diag([4, 0, 0])))  # pe == 1


def test_prf_absent_class_is_nan_and_skipped_by_macro():
    cm = np.array([[2, 0, 0], [0, 0, 0], [0, 0, 1]], float)
    assert np.isnan(score.prf(cm)["f1"][1])
    assert score.macro_f1(cm) == 1.0
    assert np.isnan(score.macro_f1(np.zeros((3, 3))))
    assert np.isnan(score.missing_recall(np.zeros((3, 3))))
    assert np.isnan(score.accuracy(np.zeros((3, 3))))


# --- score ----------------------------------------------------------------------------------

def test_score_hand_fixture_without_failed_sop(tmp_path):
    run = _write_run(tmp_path / "run", error_sops=())
    res = score.score(run, _write_labels(tmp_path / "g.csv", GOLD))
    assert res["n_sops_scored"] == 2 and res["n_items"] == 5 and res["n_no_answer"] == 0
    assert res["macro_f1"]["value"] == pytest.approx(11 / 18)
    assert res["missing_recall"]["value"] == pytest.approx(1 / 2)
    assert res["kappa_model_vs_human"]["value"] == pytest.approx(7 / 17)
    ps = res["per_status"]
    assert ps["PRESENT"]["f1"]["value"] == pytest.approx(0.5)
    assert ps["INCOMPLETE"]["precision"]["value"] == pytest.approx(0.5)
    assert ps["INCOMPLETE"]["recall"]["value"] == pytest.approx(1.0)
    assert ps["MISSING"]["precision"]["value"] == pytest.approx(1.0)
    assert ps["MISSING"]["support"] == 2
    assert res["per_item"]["U03"] == pytest.approx(
        {"n": 1, "accuracy": 1.0, "macro_f1": 1.0, "PRESENT_f1": np.nan, "INCOMPLETE_f1": np.nan,
         "MISSING_f1": 1.0, "missing_recall": 1.0}, nan_ok=True)
    assert res["confusion_items"]["MISSING"] == {"PRESENT": 1, "INCOMPLETE": 0, "MISSING": 1,
                                                 "NO_ANSWER": 0}
    lo, hi = res["macro_f1"]["ci95"]
    assert lo <= res["macro_f1"]["value"] <= hi


def test_failed_sop_counts_against_missing_recall(fx):
    res = score.score(*fx)
    assert res["n_no_answer"] == 1 and res["errors"] == {"s3": "boom"}
    assert res["missing_recall"]["value"] == pytest.approx(1 / 3)
    assert res["usage_total"] == {"input_tokens": 20, "output_tokens": 10}
    assert res["latency_s_median"] == 1.0


def test_inter_rater_and_overall(fx, tmp_path):
    r2 = list(GOLD)
    r2[0] = ("s1", "U01", "INCOMPLETE")  # one disagreement out of 7 shared items
    p2 = _write_labels(tmp_path / "r2.csv", r2)
    ov = tmp_path / "overall.csv"
    ov.write_text("sop_id,overall_status\ns1,MAJOR GAPS\ns2,NEEDS REVISION\ns3,MAJOR GAPS\n")
    res = score.score(*fx, rater2=p2, overall_labels=ov)
    # human1 P,P,M,I,M,M,P  human2 I,P,M,I,M,M,P: po=6/7, row(h1)=[3,1,3] col(h2)=[2,2,3]
    # pe=(3*2+1*2+3*3)/49=17/49 -> kappa=(42/49-17/49)/(32/49)=25/32
    assert res["kappa_inter_rater"]["value"] == pytest.approx(25 / 32)
    assert res["kappa_inter_rater"]["n_items"] == 7
    assert res["overall"]["accuracy"]["value"] == pytest.approx(1 / 3)
    assert res["overall"]["confusion"]["MAJOR GAPS"]["NO_ANSWER"] == 1


def test_score_no_overlap_raises(tmp_path):
    with pytest.raises(ValueError, match="no labelled items"):
        score.score(_write_run(tmp_path / "run"),
                    _write_labels(tmp_path / "g.csv", [("zz", "U01", "PRESENT")]))


def test_main_writes_results(fx, tmp_path, capsys):
    run, gold = fx
    ov = tmp_path / "o.csv"
    ov.write_text("sop_id,overall_status\ns1,MAJOR GAPS\n")
    score.main([str(run), "--labels", str(gold), "--rater2", str(gold), "--overall-labels", str(ov)])
    assert json.loads((run / "results.json").read_text())["kappa_inter_rater"]["value"] == 1.0
    md = (run / "results.md").read_text(encoding="utf-8")
    assert "MISSING recall" in md and "| U03 |" in md and "Overall-status accuracy" in md


# --- bootstrap ------------------------------------------------------------------------------

def test_bootstrap_deterministic_and_seeded():
    w1, w2 = score.boot_weights(5), score.boot_weights(5)
    assert np.array_equal(w1, w2) and w1.shape == (score.N_BOOT, 5)
    assert (w1.sum(1) == 5).all()  # each resample draws n SOPs
    assert not np.array_equal(w1, score.boot_weights(5, seed=1))


def test_score_reproducible(fx):
    a, b = score.score(*fx), score.score(*fx)
    assert a["macro_f1"] == b["macro_f1"] and a["kappa_model_vs_human"] == b["kappa_model_vs_human"]


def test_bootstrap_resamples_documents_not_items():
    # one SOP with all-correct items, one all-wrong: any resample is all one SOP or a mix,
    # so accuracy can only take values k/2 (k SOPs correct out of 2), never per-item fractions
    cms = np.array([np.diag([3, 0, 0]), [[0, 3, 0], [0, 0, 0], [0, 0, 0]]], float)
    vals = score.boot_stats(cms, score.accuracy, score.boot_weights(2))
    assert set(np.round(vals, 6)) <= {0.0, 0.5, 1.0}


# --- compare --------------------------------------------------------------------------------

def test_compare_identical_runs(fx):
    run, gold = fx
    res = compare.compare(run, run, gold)
    assert res["diff"] == 0 and res["ci95"] == [0, 0] and res["p_value"] == 1.0


def test_compare_perfect_vs_fixture(fx, tmp_path):
    run, gold = fx
    perfect = {s: [(i, st) for s2, i, st in GOLD if s2 == s] for s in ("s1", "s2", "s3")}
    better = _write_run(tmp_path / "b", pred=perfect, error_sops=())
    res = compare.main([str(run), str(better), "--labels", str(gold)])
    assert res["n_sops"] == 3 and res["macro_f1_b"] == 1.0
    assert res["diff"] > 0 and res["ci95"][0] > 0 and res["p_value"] == 0.0


def test_compare_no_common_sops(fx, tmp_path):
    run, gold = fx
    other = _write_run(tmp_path / "o", pred={"zz": [("U01", "PRESENT")]}, error_sops=())
    with pytest.raises(ValueError, match="share no"):
        compare.compare(run, other, gold)


# --- run_eval -------------------------------------------------------------------------------

def test_sop_lists():
    smoke, full = run_eval.sop_list("smoke"), run_eval.sop_list("full")
    assert len(smoke) == 15 and len(full) == 60
    assert all(s["path"].exists() for s in full)
    v = next(s for s in full if "__" in s["sop_id"])
    parent = next(s for s in full if s["sop_id"] == v["sop_id"].split("__")[0])
    assert (v["sop_type"], v["device_class"]) == (parent["sop_type"], parent["device_class"])


REVIEW = {"overall_status": "NEEDS REVISION", "overall_rationale": "r",
          "findings": [_finding("U01", "MISSING")]}


def test_run_sequential_records_success_and_error(monkeypatch, tmp_path):
    import schemas
    sops = run_eval.sop_list("smoke")[:2]

    def fake(text, sop_type, dc, model):
        if fake.n:
            raise RuntimeError("api down")
        fake.n += 1
        return schemas.Review.model_validate(REVIEW), {"usage": {"input_tokens": 1},
                                                       "latency_s": 0.5, "attempts": 1}
    fake.n = 0
    monkeypatch.setattr(run_eval.sop_review, "call_claude", fake)
    out = tmp_path / "r.jsonl"
    with open(out, "w") as fh:
        run_eval.run_sequential(sops, "m", fh)
    a, b = [json.loads(x) for x in out.read_text().splitlines()]
    assert a["review"]["findings"][0]["status"] == "MISSING" and a["latency_s"] == 0.5
    assert b["review"] is None and b["error"] == "RuntimeError: api down"


def _msg(content):
    return SimpleNamespace(content=content, usage=SimpleNamespace(
        input_tokens=7, output_tokens=3, cache_creation_input_tokens=0, cache_read_input_tokens=0))


class FakeBatches:
    def __init__(self, results):
        self.results_ = results
        self.statuses = iter(["in_progress", "ended"])
        self.created = None

    def create(self, requests):
        self.created = requests
        return SimpleNamespace(id="b1", processing_status="in_progress")

    def retrieve(self, bid):
        return SimpleNamespace(id=bid, processing_status=next(self.statuses), request_counts={})

    def results(self, bid):
        return self.results_


def test_run_batch(monkeypatch, tmp_path):
    sops = run_eval.sop_list("smoke")[:4]
    ids = [s["sop_id"] for s in sops]
    tool = SimpleNamespace(type="tool_use", input=REVIEW)
    bad = SimpleNamespace(type="tool_use", input={"overall_status": "nope"})
    res = lambda i, r: SimpleNamespace(custom_id=ids[i], result=r)  # noqa: E731
    batches = FakeBatches([
        res(0, SimpleNamespace(type="succeeded", message=_msg([tool]))),
        res(1, SimpleNamespace(type="errored")),
        res(2, SimpleNamespace(type="succeeded", message=_msg([SimpleNamespace(type="text")]))),
        res(3, SimpleNamespace(type="succeeded", message=_msg([bad]))),
    ])
    client = SimpleNamespace(messages=SimpleNamespace(batches=batches))
    monkeypatch.setattr(run_eval.anthropic, "Anthropic", lambda *a, **k: client)
    out = tmp_path / "r.jsonl"
    with open(out, "w") as fh:
        run_eval.run_batch(sops, "claude-opus-4-8", fh, poll_s=0)
    recs = [json.loads(x) for x in out.read_text().splitlines()]
    assert [r["custom_id"] for r in batches.created] == ids
    assert batches.created[0]["params"]["model"] == "claude-opus-4-8"
    assert recs[0]["review"] and recs[0]["usage"]["input_tokens"] == 7
    assert recs[1]["error"] == "batch result errored"
    assert "no tool call" in recs[2]["error"]
    assert recs[3]["error"].startswith("ValidationError")


def test_main_creates_run_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(run_eval, "RUNS", tmp_path)
    monkeypatch.setattr(run_eval, "sop_list", lambda which: [])
    d = run_eval.main(["--model", "claude-haiku-5-5"])
    assert d.name.endswith("_claude-haiku-5-5") and (d / "responses.jsonl").exists()
