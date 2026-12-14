"""--resume keeps earlier results and re-runs only missing / rate-limited questions."""
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eval"))
import run_eval  # noqa: E402


def _fake_run(errors):
    calls = []

    def run_agent(question, client=None, model=None):
        calls.append(question)
        err = errors.pop(0) if errors else None
        return {"answer": "", "steps": [], "pending_action": None, "requests": 1, "error": err}
    return run_agent, calls


def _run(monkeypatch, tmp_path, argv, errors):
    run_agent, calls = _fake_run(errors)
    monkeypatch.setattr(run_eval, "ROOT", tmp_path)
    (tmp_path / "eval/results").mkdir(parents=True, exist_ok=True)
    (tmp_path / "eval/questions.json").write_text(
        (ROOT / "eval/questions.json").read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(run_eval.agent, "make_client", lambda m: (None, "x"))
    monkeypatch.setattr(run_eval.agent, "run_agent", run_agent)
    monkeypatch.setattr(run_eval.time, "sleep", lambda s: None)
    monkeypatch.setattr(sys, "argv", ["run_eval.py", "--model", "m"] + argv)
    run_eval.main()
    with open(tmp_path / "eval/results/m.csv", encoding="utf-8") as f:
        return list(csv.DictReader(f)), calls


def test_resume_stops_on_quota_and_continues(monkeypatch, tmp_path):
    # first run: 2 answers, then the quota runs out
    rows, calls = _run(monkeypatch, tmp_path, ["--resume"], [None, None, "rate_limit", "rate_limit", "rate_limit"])
    assert len(calls) == 5 and len(rows) == 2          # stopped after 3 rate limits, kept only real results
    # second run: only the 28 remaining questions are asked, results are merged
    rows, calls = _run(monkeypatch, tmp_path, ["--resume"], [])
    assert len(calls) == 28 and len(rows) == 30
    assert not any(r["reason"].startswith("error: rate_limit") for r in rows)


def test_server_error_is_retried_on_resume(monkeypatch, tmp_path):
    err = "api_error: InternalServerError: Error code: 503"
    rows, calls = _run(monkeypatch, tmp_path, ["--resume", "--only", "n01", "n02"], [None, err])
    assert [r["id"] for r in rows] == ["n01"]           # the 503 row is not saved as a model failure
    rows, calls = _run(monkeypatch, tmp_path, ["--resume", "--only", "n01", "n02"], [])
    assert len(calls) == 1 and [r["id"] for r in rows] == ["n01", "n02"]
