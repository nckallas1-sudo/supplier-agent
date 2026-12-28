"""Agent-loop tests with a fake client (no API key, no network)."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pytest  # noqa: E402

import agent  # noqa: E402


def tool_call(name, args, cid="c1"):
    fn = NS(name=name, arguments=json.dumps(args))
    return NS(id=cid, function=fn, model_dump=lambda: {"id": cid, "type": "function",
              "function": {"name": name, "arguments": json.dumps(args)}})


class FakeClient:
    def __init__(self, replies):
        self.replies = iter(replies)
        self.chat = NS(completions=NS(create=self._create))

    def _create(self, **kw):
        return NS(choices=[NS(message=next(self.replies))])


def test_tool_then_answer():
    client = FakeClient([
        NS(content=None, tool_calls=[tool_call("rank_suppliers",
           {"item": "P-200", "qty": 500, "need_by": "2027-01-01"})]),
        NS(content="S01 is first; S07 has too few deliveries", tool_calls=None)])
    out = agent.run_agent("q", client=client, model="fake")
    assert out["answer"].startswith("S01") and out["requests"] == 2
    assert out["steps"][0]["result"]["ranking"][0]["supplier_id"] == "S01"


def test_write_tool_is_not_executed_without_approval():
    client = FakeClient([
        NS(content=None, tool_calls=[tool_call("draft_purchase_order",
           {"supplier_id": "S01", "item": "P-200", "qty": 500, "reason": "r"})]),
        NS(content="Please approve", tool_calls=None)])
    out = agent.run_agent("q", client=client, model="fake")
    assert out["pending_action"]["tool"] == "draft_purchase_order"
    assert out["steps"][0]["result"] == {"status": "waiting for user approval"}


def test_unknown_tool_and_bad_args_return_errors():
    assert "error" in agent.call_tool("delete_everything", "{}")
    assert "error" in agent.call_tool("get_quotes", "not json")
    assert "error" in agent.call_tool("get_quotes", '{"wrong": 1}')


def test_max_steps():
    calls = [NS(content=None, tool_calls=[tool_call("get_supplier_kpis", {"supplier_id": "S01"})])] * 3
    out = agent.run_agent("q", client=FakeClient(calls), model="fake", max_steps=3)
    assert out["error"].startswith("max_steps")


def test_is_correct_rules():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
    from run_eval import is_correct
    q = {"must_call": ["rank_suppliers"], "all": ["S07"], "any": [["0.44", "3 deliveries"]]}
    good = {"error": None, "answer": "S07, but only 3 deliveries", "steps": [{"tool": "rank_suppliers"}],
            "pending_action": None}
    assert is_correct(q, good)[0]
    assert not is_correct(q, {**good, "steps": []})[0]
    assert not is_correct({"ask": True}, {**good, "answer": "S07"})[0]


def test_daily_quota_is_told_apart_from_per_minute_limit():
    daily = Exception("Quota exceeded ... quotaId: GenerateRequestsPerDayPerProjectPerModel-FreeTier")
    assert agent.classify_rate_limit(daily) == "rate_limit_daily"
    assert agent.classify_rate_limit(Exception("Too many requests per minute")) == "rate_limit"


def test_make_client_uses_timeout_and_retries_from_config(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setitem(agent.CONFIG["models"], "fake", {
        "base_url": "https://example.invalid/v1", "model": "m", "api_key_env": "GROQ_API_KEY",
        "timeout": 7, "max_retries": 0})
    client, model = agent.make_client("fake")
    assert model == "m" and client.timeout == 7 and client.max_retries == 0


def test_every_model_in_config_has_a_timeout():
    assert all(cfg.get("timeout") for cfg in agent.CONFIG["models"].values())


def bad_request():
    """A real openai BadRequestError (HTTP 400), built without network."""
    import httpx2 as httpx  # the HTTP library openai 3.x is built on
    import openai
    req = httpx.Request("POST", "https://example.test")
    return openai.BadRequestError("bad param", response=httpx.Response(400, request=req), body=None)


class RecordingClient(FakeClient):
    """Records the kwargs of every request; optionally rejects requests that carry extra params."""
    def __init__(self, replies, reject_extra=False):
        super().__init__(replies)
        self.kwargs, self.reject_extra = [], reject_extra

    def _create(self, **kw):
        self.kwargs.append(kw)
        if self.reject_extra and "reasoning_effort" in kw:
            raise bad_request()
        return super()._create(**kw)


def test_extra_params_are_sent_with_every_request():
    client = RecordingClient([
        NS(content=None, tool_calls=[tool_call("get_supplier_kpis", {"supplier_id": "S01"})]),
        NS(content="done", tool_calls=None)])
    out = agent.run_agent("q", client=client, model="fake", extra={"reasoning_effort": "low"})
    assert out["answer"] == "done"
    assert all(kw.get("reasoning_effort") == "low" for kw in client.kwargs)


def test_rejected_extra_params_fall_back_to_plain_request():
    client = RecordingClient([NS(content="done", tool_calls=None)], reject_extra=True)
    out = agent.run_agent("q", client=client, model="fake", extra={"reasoning_effort": "low"})
    assert out["error"] is None and out["answer"] == "done"
    assert "reasoning_effort" not in client.kwargs[-1] and out["requests"] == 2


def test_bad_request_without_extra_is_still_an_error():
    client = RecordingClient([], reject_extra=True)
    client.reject_extra = False

    def boom(**kw):
        raise bad_request()
    client.chat.completions.create = boom
    out = agent.run_agent("q", client=client, model="fake")
    assert out["error"].startswith("api_error")


def test_extra_params_come_from_config(monkeypatch):
    monkeypatch.setitem(agent.CONFIG["models"], "fake", {"extra_params": {"reasoning_effort": "low"}})
    assert agent.extra_params("fake") == {"reasoning_effort": "low"}
    assert agent.extra_params("groq-gpt-oss-120b") == {}


@pytest.mark.parametrize("raw, clean", [
    ("מחיר יחידה:\u202f11.77\u202f₪ (סה״כ\u202f14\u202f124\u202f₪)", "מחיר יחידה:\u202f11.77 (סה״כ\u202f14\u202f124)"),
    ("| מחיר יחידה (₪) | מחיר כולל (₪) |", "| מחיר יחידה | מחיר כולל |"),
    ("**11.77** ₪, **5,885 ₪**", "**11.77**, **5,885**"),
    ("$11.77 or ₪ 5,885", "11.77 or 5,885"),
    ('מחיר 11.77 ש"ח ליחידה', "מחיר 11.77 ליחידה"),
    ("11.77 USD per unit", "11.77 per unit"),
    ("אין במערכת מידע אם המחיר ב-₪ או בדולר", "אין במערכת מידע אם המחיר ב-₪ או בדולר"),
    ("משקלים: מחיר 0.4, 95% בזמן, 500 יחידות", "משקלים: מחיר 0.4, 95% בזמן, 500 יחידות"),
])
def test_strip_currency(raw, clean):
    assert agent.strip_currency(raw) == clean


def test_answer_has_no_invented_currency():
    client = FakeClient([NS(content="S01: 11.77 ₪", tool_calls=None)])
    assert agent.run_agent("q", client=client, model="fake")["answer"] == "S01: 11.77"


@pytest.mark.parametrize("error, failed, has_key, offered", [
    ("api_error: APITimeoutError: Request timed out.", "gemini-3.8-flash", True, True),
    ("api_error: InternalServerError: 503 UNAVAILABLE", "gemini-3.8-flash", True, True),
    ("rate_limit_daily", "gemini-3.8-flash", True, True),
    ("rate_limit", "groq-gpt-oss-120b", True, False),                  # the default model itself failed
    ("rate_limit", "gemini-3.8-flash", False, False),                  # no key for the default model
    ("max_steps reached without a final answer", "gemini-3.8-flash", True, False),  # not the provider's fault
])
def test_fallback_model(monkeypatch, error, failed, has_key, offered):
    monkeypatch.setenv("GROQ_API_KEY", "x") if has_key else monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assert agent.fallback_model(error, failed) == ("groq-gpt-oss-120b" if offered else None)


@pytest.mark.parametrize("raw, clean", [
    ("סה״כ:\u202f5\u202f885", "סה״כ: 5,885"),
    ("**3\u202f616** PPM", "**3,616** PPM"),
    ("של\u202f1\u202f000\u202fיחידות", "של 1,000 יחידות"),
    ("ל-1\u2009000 או 1\u00a0234\u00a0567.50", "ל-1,000 או 1,234,567.50"),
    ("21\u202fנובמבר\u202f2026", "21 נובמבר 2026"),
    ("95\u202f% ו-83.5 %", "95% ו-83.5%"),
    ("P-200\u202f500, P\u2011200\u202f500, S07\u202f500", "P-200 500, P\u2011200 500, S07 500"),  # codes
    ("1.1.2027\u202f500 יחידות", "1.1.2027 500 יחידות"),                                       # date
    ("[0.835\u202f–\u202f0.986] 11.77\u202f885", "[0.835 – 0.986] 11.77 885"),                   # decimals
    ("40\u202f12 | 5 885", "40 12 | 5 885"),                             # not a group of 3; regular space
])
def test_tidy_spaces(raw, clean):
    assert agent.tidy_spaces(raw) == clean


def test_answer_and_draft_reason_have_tidy_numbers():
    client = FakeClient([
        NS(content=None, tool_calls=[tool_call("draft_purchase_order",
           {"supplier_id": "S01", "item": "P-200", "qty": 500, "reason": "3\u202f616 PPM"})]),
        NS(content="סה״כ 5\u202f885\u202f₪", tool_calls=None)])
    out = agent.run_agent("q", client=client, model="fake")
    assert out["answer"] == "סה״כ 5,885"
    assert out["pending_action"]["args"]["reason"] == "3,616 PPM"


def test_drop_empty_columns():
    table = ("before\n\n| ספק | בזמן | וילסון | PPM | הערה |\n|---|:---:|---|---|---|\n"
             "| S07 | 100% | | | |\n| S04 | 87% |\n\nafter | text")
    assert agent.drop_empty_columns(table) == (
        "before\n\n| ספק | בזמן |\n| --- | :---: |\n| S07 | 100% |\n| S04 | 87% |\n\nafter | text")
    one_note = "| ספק | הערה |\n|---|---|\n| S07 | מעט נתונים |\n| S04 | |"
    dash = "| ספק | הערה |\n|---|---|\n| S07 | - |"
    no_rows = "| ספק | הערה |\n|---|---|"
    for t in (one_note, dash, no_rows, "no table | here\nat all"):
        assert agent.drop_empty_columns(t) == t


@pytest.mark.parametrize("raw, shown", [
    ("| 6375 | PPM 20248 | ל-1000 |", "| 6,375 | PPM 20,248 | ל-1,000 |"),
    ("**5885.50**, 14124", "**5,885.50**, 14,124"),
    ("שנת 2026, 1.1.2027, 15/1/2027, 0.8421, 5,885, P-2000, S1234", None),   # not changed
    ("(וילסון [0.703\u20110.947])", "(וילסון \u2066[0.703\u20110.947]\u2069)"),
    ("טווח [0.835 – 0.986], [83.5% – 98.6%]", "טווח \u2066[0.835 – 0.986]\u2069, \u2066[83.5% – 98.6%]\u2069"),
    ("בין 39%–67% או 0.391–0.671", "בין \u206639%–67%\u2069 או \u20660.391–0.671\u2069"),
    ("עד 2027-01-01 – 500 יחידות", "עד \u20662027\u201101\u201101\u2069 – 500 יחידות"),
    ("פגה ב-21\u201111\u20112026", "פגה ב-\u206621\u201111\u20112026\u2069"),
    ("אספקה תוך 10–20 ימים", "אספקה תוך \u206610–20\u2069 ימים"),
    ("על P-200, 500 יחידות", "על P-200, \u200f500 יחידות"),
    ("**Alpha (S01):** 95% בזמן", "**Alpha (S01):** \u200f95% בזמן"),
    ("| S01 | [0.835 – 0.986] |", "| S01 | \u2066[0.835 – 0.986]\u2069 |"),            # a row without Hebrew
    ("בין **83.5%** – **98.6%**", "בין **\u206683.5% – 98.6%\u2069**"),
    ("P-200, 500 units by 1.1.2027", None),                                       # no Hebrew
])
def test_format_answer(raw, shown):
    assert agent.format_answer(raw) == (shown or raw)


@pytest.mark.parametrize("dash", ["\u202f–\u202f", " – ", "–", "\u2011", "-", ",\u202f"])
def test_wilson_percent_range_as_the_model_writes_it(dash):
    raw = f"הוא **[83.5\u202f%{dash}98.6\u202f%]**."
    shown = agent.format_answer(agent.tidy_spaces(raw))
    assert shown == f"הוא **\u2066[83.5%{dash.replace(chr(0x202f), ' ')}98.6%]\u2069**."
