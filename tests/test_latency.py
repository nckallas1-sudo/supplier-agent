"""eval/latency.py: seconds per request = run time / requests; failed runs are left out."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
import latency  # noqa: E402


def test_seconds_per_request_and_summary():
    ticks = iter([0.0, 3.0, 10.0, 11.0, 20.0, 26.0])     # runs of 3s, 1s, 6s
    outs = iter([{"requests": 2, "error": None}, {"requests": 1, "error": None},
                 {"requests": 0, "error": "rate_limit"}])
    rows = latency.measure(lambda q, client, model: next(outs), None, "m", runs=3, sleep=0,
                           clock=lambda: next(ticks), pause=lambda s: None)
    assert [r["sec_per_request"] for r in rows] == [1.5, 1.0, 6.0]
    assert latency.summary(rows) == {"runs_ok": 2, "median": 1.25, "min": 1.0, "max": 1.5}


def test_summary_none_when_all_failed():
    assert latency.summary([{"sec_per_request": 1.0, "error": "rate_limit"}]) is None
