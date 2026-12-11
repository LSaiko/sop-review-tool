"""Offline pytest suite for sop_review.py (21 CFR 820 SOP gap analysis).

No test makes a live Anthropic API call: ``anthropic.Anthropic`` is replaced with a fake
client, so the suite runs with no ANTHROPIC_API_KEY and no network. Live-model
re-validation stays in ``tests/revalidate.py``.
"""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import anthropic
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import sop_review as sr  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent

GOOD_REVIEW = {
    "overall_status": "NEEDS REVISION",
    "overall_rationale": "Two 21 CFR 820 items incomplete.",
    "findings": [
        {"id": "U01", "item": "Purpose Statement", "regulation": "21 CFR 820.40",
         "status": "PRESENT", "evidence": "1.0 PURPOSE", "recommendation": None},
        {"id": "CL01", "item": "Cleaning agents", "regulation": "21 CFR 820.70(e)",
         "status": "INCOMPLETE", "evidence": "detergent", "recommendation": "Name the agent."},
    ],
}


class FakeClient:
    """Stands in for anthropic.Anthropic; records calls, returns queued responses/errors."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        usage = SimpleNamespace(input_tokens=100, output_tokens=50,
                                cache_creation_input_tokens=0, cache_read_input_tokens=900)
        if isinstance(r, str):
            return SimpleNamespace(content=[SimpleNamespace(type="text", text=r)], usage=usage)
        block = SimpleNamespace(type="tool_use", id=f"tu{len(self.calls)}",
                                name="record_sop_review", input=r)
        return SimpleNamespace(content=[block], usage=usage)


@pytest.fixture
def fake_claude(monkeypatch):
    def install(*responses):
        client = FakeClient(responses)
        monkeypatch.setattr(sr.anthropic, "Anthropic", lambda *a, **k: client)
        monkeypatch.setattr(sr.time, "sleep", lambda s: None)
        return client
    return install


# --- checklist ----------------------------------------------------------------------------

def test_checklist_has_universal_and_type_items():
    txt = sr.build_checklist_text("inspection")
    assert "[U01]" in txt and "[U11]" in txt and "[I01]" in txt


def test_unknown_type_gets_universal_only():
    txt = sr.build_checklist_text("does-not-exist")
    assert "[U01]" in txt and "[I01]" not in txt


# --- schema ------------------------------------------------------------------------------

from pydantic import ValidationError  # noqa: E402

import schemas  # noqa: E402

CLEANING_IDS = sr.checklist_ids("cleaning")


def _validate(data):
    return schemas.Review.model_validate(data, context={"allowed_ids": CLEANING_IDS})


def test_good_review_validates():
    assert _validate(GOOD_REVIEW).findings[1].status == "INCOMPLETE"


def _finding(**kw):
    return {**GOOD_REVIEW["findings"][1], **kw}


@pytest.mark.parametrize("data", [
    {**GOOD_REVIEW, "findings": []},                                      # min 1 finding
    {**GOOD_REVIEW, "overall_status": "FINE"},
    {**GOOD_REVIEW, "findings": [_finding(status="MAYBE")]},
    {**GOOD_REVIEW, "findings": [_finding(id="M01")]},                    # not a cleaning id
    {**GOOD_REVIEW, "findings": [_finding(recommendation=None)]},         # INCOMPLETE needs one
    {**GOOD_REVIEW, "findings": [_finding(recommendation="  ")]},
    {**GOOD_REVIEW, "findings": [_finding(), _finding()]},                # duplicate id
    {**GOOD_REVIEW, "extra": 1},
])
def test_invalid_review_rejected(data):
    with pytest.raises(ValidationError):
        _validate(data)


def test_present_needs_no_recommendation():
    assert _validate({**GOOD_REVIEW, "findings": [GOOD_REVIEW["findings"][0]]})


def test_ids_unchecked_without_context():
    assert schemas.Review.model_validate({**GOOD_REVIEW, "findings": [_finding(id="ZZ9")]})


# --- SOP file reading ---------------------------------------------------------------------

def test_missing_file():
    with pytest.raises(FileNotFoundError):
        sr.read_sop_file("no_such_file_12345.txt")


def test_unsupported_extension(tmp_path):
    p = tmp_path / "x.rtf"
    p.write_text("hi", encoding="utf-8")
    with pytest.raises(ValueError):
        sr.read_sop_file(str(p))


def test_reads_txt(tmp_path):
    p = tmp_path / "ok.txt"
    p.write_text("hello sop", encoding="utf-8")
    assert sr.read_sop_file(str(p)) == "hello sop"


def test_non_utf8_txt_rejected(tmp_path):
    p = tmp_path / "bad.txt"
    p.write_bytes(b"\xff\xfe\x00bad bytes")
    with pytest.raises(ValueError):
        sr.read_sop_file(str(p))


def test_reads_docx_paragraphs_and_tables(tmp_path):
    from docx import Document
    doc = Document()
    doc.add_paragraph("1.0 PURPOSE")
    doc.add_table(rows=1, cols=2).rows[0].cells[0].text = "Torque 5 Nm"
    p = tmp_path / "sop.docx"
    doc.save(p)
    text = sr.read_sop_file(str(p))
    assert "1.0 PURPOSE" in text and "Torque 5 Nm" in text


def test_reads_pdf(tmp_path):
    # The bundled example report is a real PDF with extractable text.
    assert "21 CFR" in sr.read_sop_file(str(ROOT / "sop_review_report.pdf"))


# --- PDF rendering ------------------------------------------------------------------------

def test_pdf_escapes_markup_chars(tmp_path):
    nasty = "Tolerance < 5 µm & spec > 3 <b>bold?</b>"
    review = {"overall_status": "NEEDS REVISION", "overall_rationale": nasty, "findings": [{
        "id": "U01", "item": "Purpose & Scope <x>", "regulation": "21 CFR 820.40 <a>",
        "status": "INCOMPLETE", "evidence": nasty, "recommendation": nasty}]}
    out = tmp_path / "report.pdf"
    sr.generate_pdf_report(review, str(out), "sample.txt", "III", "inspection")
    assert out.stat().st_size > 0


def test_scorecard_empty_findings_no_zero_division():
    sr._scorecard_table([], sr._make_styles())


# --- Claude call (mocked) -----------------------------------------------------------------

def test_call_claude_forced_tool_call(fake_claude):
    client = fake_claude(GOOD_REVIEW)
    review, meta = sr.call_claude("MY SOP TEXT", "cleaning", "II")
    assert review.model_dump() == GOOD_REVIEW
    req = client.calls[0]
    assert req["model"] == "claude-opus-4-8"
    assert req["tool_choice"] == {"type": "tool", "name": "record_sop_review"}
    assert req["tools"][0]["input_schema"] == schemas.Review.model_json_schema()
    prompt = req["messages"][0]["content"]
    assert "MY SOP TEXT" in prompt and "DEVICE CLASS: II" in prompt
    assert meta["attempts"] == 1 and meta["latency_s"] >= 0


def test_cache_control_on_static_system_prompt(fake_claude):
    client = fake_claude(GOOD_REVIEW)
    sr.call_claude("SOP", "cleaning", "II")
    (block,) = client.calls[0]["system"]
    assert block["cache_control"] == {"type": "ephemeral"}
    assert "[U01]" in block["text"] and "[CL01]" in block["text"] and "SOP" not in block["text"].split("CHECKLIST")[1]


def test_usage_captured(fake_claude):
    fake_claude(GOOD_REVIEW)
    _, meta = sr.call_claude("x", "cleaning", "II")
    assert meta["usage"] == {"input_tokens": 100, "output_tokens": 50,
                             "cache_creation_input_tokens": 0, "cache_read_input_tokens": 900}


def test_invalid_then_valid_retries_with_error_tool_result(fake_claude):
    bad = {**GOOD_REVIEW, "findings": [_finding(id="M01")]}
    client = fake_claude(bad, GOOD_REVIEW)
    review, meta = sr.call_claude("x", "cleaning", "II")
    assert review.overall_status == "NEEDS REVISION"
    assert meta["attempts"] == 2 and meta["usage"]["input_tokens"] == 200
    msgs = client.calls[1]["messages"]
    assert msgs[1]["role"] == "assistant"
    (result,) = msgs[2]["content"]
    assert result["type"] == "tool_result" and result["is_error"] is True
    assert result["tool_use_id"] == "tu1" and "M01" in result["content"]


def test_double_invalid_raises(fake_claude):
    bad = {**GOOD_REVIEW, "findings": []}
    client = fake_claude(bad, bad)
    with pytest.raises(ValueError, match="failed schema validation twice"):
        sr.call_claude("x", "cleaning", "II")
    assert len(client.calls) == 2


def test_no_tool_call_is_retried_as_text(fake_claude):
    client = fake_claude("TEXT: I refuse to use tools", GOOD_REVIEW)
    sr.call_claude("x", "cleaning", "II")
    assert "record_sop_review" in client.calls[1]["messages"][2]["content"]


def test_model_without_forced_tool_choice_uses_auto_strict(fake_claude):
    client = fake_claude(GOOD_REVIEW)
    _, meta = sr.call_claude("x", "cleaning", "II", model="claude-opus-5-5")
    req = client.calls[0]
    assert meta["model"] == "claude-opus-5-5"
    assert req["tool_choice"] == {"type": "auto"} and req["tools"][0]["strict"] is True


def test_config_prices_present_for_every_model():
    cfg = sr.load_config()
    assert cfg["default_model"] in cfg["models"]
    for m in cfg["models"].values():
        assert set(m["price"]) == {"input", "output", "cache_write_5m", "cache_read"}


def _api_error():
    return anthropic.APIConnectionError(request=SimpleNamespace())


def test_call_claude_retries_then_succeeds(fake_claude):
    client = fake_claude(_api_error(), GOOD_REVIEW)
    assert sr.call_claude("x", "cleaning", "II")[0].model_dump() == GOOD_REVIEW
    assert len(client.calls) == 2


def test_call_claude_gives_up_after_three(fake_claude):
    fake_claude(_api_error(), _api_error(), _api_error())
    with pytest.raises(anthropic.APIError):
        sr.call_claude("x", "cleaning", "II")


# --- CLI end to end (mocked) --------------------------------------------------------------

def _run_main(monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", ["sop_review.py", *argv])
    sr.main()


def test_main_without_credentials_exits(monkeypatch, capsys):
    def no_creds(*a, **k):
        raise anthropic.AnthropicError("Could not resolve authentication method")
    monkeypatch.setattr(sr.anthropic, "Anthropic", no_creds)
    with pytest.raises(SystemExit) as e:
        _run_main(monkeypatch, "--file", str(ROOT / "sample_sop.txt"),
                  "--sop-type", "cleaning", "--device-class", "II")
    assert e.value.code == 1
    assert "ant auth login" in capsys.readouterr().err


def test_main_end_to_end(monkeypatch, tmp_path, fake_claude):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-not-a-real-key")
    fake_claude(GOOD_REVIEW)
    pdf, js = tmp_path / "r.pdf", tmp_path / "r.json"
    _run_main(monkeypatch, "--file", str(ROOT / "sample_sop.txt"), "--sop-type", "cleaning",
              "--device-class", "II", "--output", str(pdf), "--json-output", str(js),
              "--model", "claude-sonnet-4-6")
    assert pdf.stat().st_size > 0
    assert json.loads(js.read_text(encoding="utf-8")) == GOOD_REVIEW


def test_main_api_failure_exits(monkeypatch, tmp_path, fake_claude):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-not-a-real-key")
    fake_claude(_api_error(), _api_error(), _api_error())
    with pytest.raises(SystemExit):
        _run_main(monkeypatch, *MAIN_ARGS, "--output", str(tmp_path / "r.pdf"))


def test_main_bad_claude_output_exits(monkeypatch, tmp_path, fake_claude):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-not-a-real-key")
    fake_claude({**GOOD_REVIEW, "findings": []}, {**GOOD_REVIEW, "findings": []})
    with pytest.raises(SystemExit) as e:
        _run_main(monkeypatch, "--file", str(ROOT / "sample_sop.txt"), "--sop-type",
                  "cleaning", "--device-class", "II", "--output", str(tmp_path / "r.pdf"))
    assert e.value.code == 1


def test_no_hardcoded_api_key_in_source():
    src = (ROOT / "sop_review.py").read_text(encoding="utf-8")
    # The only sk-ant string allowed is the placeholder in the help message.
    assert src.count("sk-ant-") == src.count("sk-ant-...")


# --- Part 11 hook (optional; HTTP layer faked) --------------------------------------------

import part11  # noqa: E402

MAIN_ARGS = ("--file", str(ROOT / "sample_sop.txt"), "--sop-type", "cleaning",
             "--device-class", "II")


@pytest.fixture
def fake_part11(monkeypatch):
    calls = []

    def fake_request(method, path, body=None, headers=None):
        calls.append((method, path, body, headers))
        if path.startswith("/records/"):
            return {"current_hash": "a" * 64}
        return {"id": "evt-1"}
    monkeypatch.setattr(part11, "_request", fake_request)
    return calls


def test_main_unchanged_when_part11_url_unset(monkeypatch, tmp_path, fake_claude, fake_part11):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-not-a-real-key")
    monkeypatch.delenv("PART11_AUDIT_URL", raising=False)
    fake_claude(GOOD_REVIEW)
    _run_main(monkeypatch, *MAIN_ARGS, "--output", str(tmp_path / "r.pdf"))
    assert fake_part11 == []


def test_main_records_review_when_part11_url_set(monkeypatch, tmp_path, fake_claude,
                                                  fake_part11, capsys):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-not-a-real-key")
    monkeypatch.setenv("PART11_AUDIT_URL", "http://part11.invalid/")
    monkeypatch.setenv("PART11_AUDIT_TOKEN", "tok")
    fake_claude(GOOD_REVIEW)
    _run_main(monkeypatch, *MAIN_ARGS, "--output", str(tmp_path / "r.pdf"))
    (m1, p1, b1, _), (m2, p2, b2, h2) = fake_part11
    assert (m1, p1.split("/")[1:3]) == ("PUT", ["records", "sop_review"])
    assert b1["content"]["review"] == GOOD_REVIEW
    record_id = p1.rsplit("/", 1)[1]
    assert (m2, p2) == ("POST", "/events")
    assert b2 == {"actor": b1["actor"], "action": "sop_review:completed",
                  "record_type": "sop_review", "record_id": record_id, "after_hash": "a" * 64}
    assert h2 == {"X-Audit-Token": "tok"}
    assert f"--record-id {record_id}" in capsys.readouterr().out


def test_part11_down_does_not_fail_review(monkeypatch, tmp_path, fake_claude, capsys):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-not-a-real-key")
    monkeypatch.setenv("PART11_AUDIT_URL", "http://127.0.0.1:9")  # nothing listens here
    fake_claude(GOOD_REVIEW)
    pdf = tmp_path / "r.pdf"
    _run_main(monkeypatch, *MAIN_ARGS, "--output", str(pdf))
    assert pdf.stat().st_size > 0
    assert "Part 11 audit trail not updated" in capsys.readouterr().err


def test_sign_approval_posts_approved_meaning(fake_part11):
    part11.sign_approval("SOP-1", "alice", "pw")
    assert fake_part11 == [("POST", "/sign", {"username": "alice", "password": "pw",
                                              "record_id": "SOP-1", "meaning": "approved"}, None)]


def test_part11_cli_requires_url(monkeypatch):
    monkeypatch.delenv("PART11_AUDIT_URL", raising=False)
    monkeypatch.setattr(sys, "argv", ["part11.py", "verify", "--signature-id", "s1"])
    with pytest.raises(SystemExit, match="PART11_AUDIT_URL"):
        part11.main()


def test_part11_cli_sign_prompts_for_password(monkeypatch, fake_part11):
    monkeypatch.setenv("PART11_AUDIT_URL", "http://part11.invalid")
    monkeypatch.setattr(part11.getpass, "getpass", lambda prompt: "pw")
    monkeypatch.setattr(sys, "argv", ["part11.py", "sign", "--record-id", "R1", "--signer", "alice"])
    part11.main()
    assert fake_part11[0][2]["password"] == "pw"


def test_part11_cli_verify(monkeypatch, fake_part11):
    monkeypatch.setenv("PART11_AUDIT_URL", "http://part11.invalid")
    monkeypatch.setattr(sys, "argv", ["part11.py", "verify", "--signature-id", "s1"])
    part11.main()
    assert fake_part11 == [("GET", "/verify-signature/s1", None, None)]


# --- forced tool_choice per configured model (P01 closeout S1) -----------------------------
# Models whose docs say forced tool_choice {type: tool|any} returns a 400 (claude-api docs
# reference, checked 2026-12-04). Every other configured model accepts it.
REJECTS_FORCED = {"claude-opus-5-5", "claude-sonnet-5-5"}
_CFG_MODELS = sorted(sr.load_config()["models"])


@pytest.mark.parametrize("model", _CFG_MODELS)
def test_config_flag_matches_docs(model):
    flag = sr.load_config()["models"][model]["forced_tool_choice"]
    assert flag is (model not in REJECTS_FORCED)


@pytest.mark.parametrize("model", _CFG_MODELS)
def test_request_shape_per_model(model):
    req = sr.build_request("SOP text", "cleaning", "II", model)
    tool = req["tools"][0]
    assert req["model"] == model and tool["name"] == sr.TOOL_NAME
    if model in REJECTS_FORCED:
        assert req["tool_choice"] == {"type": "auto"} and tool["strict"] is True
    else:
        assert req["tool_choice"] == {"type": "tool", "name": sr.TOOL_NAME}
        assert "strict" not in tool


def test_live_probe_reports_accept_reject(capsys):
    sys.path.insert(0, str(Path(__file__).parent))
    import revalidate

    def err(cls, msg):
        e = cls.__new__(cls)
        Exception.__init__(e, msg)
        e.message = msg
        return e

    class Msgs:
        def create(self, model, **kw):
            assert kw["tool_choice"] == {"type": "tool", "name": "ping"} and kw["max_tokens"] <= 64
            if model in REJECTS_FORCED:
                raise err(anthropic.BadRequestError, "tool_choice: type tool not supported")
            if model == "claude-sonnet-4-6":
                raise err(anthropic.APIConnectionError, "connection refused")
            return object()
    client = SimpleNamespace(messages=Msgs())
    assert revalidate.live_probe(client) == 1  # the connection error counts as a mismatch
    out = capsys.readouterr().out
    assert "claude-opus-5-5" in out and "reject" in out and out.count("MISMATCH") == 1
    assert revalidate.probe_forced_tool_choice(client, "claude-haiku-5-5") == "accept"


ROOT_DIR = Path(__file__).resolve().parent.parent


def test_recheck_saved_reviews(tmp_path, capsys):
    sys.path.insert(0, str(Path(__file__).parent))
    import recheck_saved_reviews as rc
    good = json.loads((ROOT_DIR / "validation" / "p01_w1_live" / "sample_sop.json").read_text(encoding="utf-8"))
    (tmp_path / "sample_sop.json").write_text(json.dumps(good), encoding="utf-8")
    bad = dict(good, findings=good["findings"] + [dict(good["findings"][0], id="C01")])
    (tmp_path / "acme_orthonav_instrument_cleaning_sop.json").write_text(json.dumps(bad), encoding="utf-8")
    (tmp_path / "mystery.json").write_text("{}", encoding="utf-8")
    assert rc.main([str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "1/3 valid, 2 failed" in out and "not in this SOP type's checklist" in out and "unknown SOP" in out
