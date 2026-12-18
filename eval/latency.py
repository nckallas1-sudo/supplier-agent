"""Measure response time per request for one model (criterion "latency" in the report).

    python eval/latency.py --model groq-gpt-oss-120b
    python eval/latency.py --model groq-gpt-oss-120b --runs 5

Runs the same short tool question RUNS times, each in a fresh conversation, and
reports seconds per request (wall time of the run / requests in the run).
Results go to eval/results/latency-<model>.csv with the date of the measurement.
"""
import argparse
import csv
import statistics
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import agent  # noqa: E402

QUESTION = "מה אחוז האספקות בזמן של Alpha Components בשנה האחרונה?"


def measure(run_agent, client, model, runs: int, sleep: float, clock=time.perf_counter,
            pause=time.sleep) -> list[dict]:
    rows = []
    for i in range(1, runs + 1):
        t0 = clock()
        out = run_agent(QUESTION, client=client, model=model)
        secs = clock() - t0
        n = max(out["requests"], 1)
        rows.append({"run": i, "seconds": round(secs, 2), "requests": out["requests"],
                     "sec_per_request": round(secs / n, 2), "error": out["error"] or ""})
        print(f"run {i}: {secs:.1f}s, {out['requests']} requests"
              + (f", error: {out['error']}" if out["error"] else ""))
        if i < runs:
            pause(sleep)
    return rows


def summary(rows: list[dict]) -> dict | None:
    ok = [r["sec_per_request"] for r in rows if not r["error"]]
    if not ok:
        return None
    return {"runs_ok": len(ok), "median": round(statistics.median(ok), 2),
            "min": min(ok), "max": max(ok)}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--model", default=agent.CONFIG["default"])
    p.add_argument("--runs", type=int, default=5)
    p.add_argument("--sleep", type=float, default=7.0, help="seconds between runs (rate limit)")
    a = p.parse_args()
    client, model = agent.make_client(a.model)
    rows = measure(agent.run_agent, client, model, a.runs, a.sleep)
    out = ROOT / f"eval/results/latency-{a.model}.csv"
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["date", "model", *rows[0]])
        w.writeheader()
        w.writerows({"date": date.today().isoformat(), "model": a.model, **r} for r in rows)
    s = summary(rows)
    if s is None:
        print("\nall runs failed, nothing to report")
        return
    print(f"\n{a.model}: median {s['median']}s per request "
          f"(min {s['min']}, max {s['max']}, {s['runs_ok']}/{len(rows)} runs ok). Saved {out.name}")


if __name__ == "__main__":
    main()
