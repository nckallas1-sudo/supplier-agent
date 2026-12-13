"""Run the test set on one model and save results.

    python eval/run_eval.py --model groq-llama-3.3-70b [--sleep 4]

Each question runs in a fresh conversation. Results go to eval/results/<model>.csv
and a summary (c/R overall and per type, Wilson 95%, average requests M) is printed.
"""
import argparse
import csv
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import agent  # noqa: E402
from tools import wilson  # noqa: E402


def is_correct(q: dict, out: dict) -> tuple[bool, str]:
    """Success rule written before running (see questions.json). Returns (ok, reason)."""
    if out["error"]:
        return False, f"error: {out['error']}"
    ans = out["answer"].lower()
    called = [s["tool"] for s in out["steps"]]
    for t in q.get("must_call", []):
        if t not in called:
            return False, f"did not call {t}"
    if q.get("must_call_any") and not set(q["must_call_any"]) & set(called):
        return False, f"called none of {q['must_call_any']}"
    for s in q.get("all", []):
        if s.lower() not in ans:
            return False, f"missing '{s}'"
    for group in q.get("any", []):
        if not any(s.lower() in ans for s in group):
            return False, f"none of {group[:3]}..."
    for s in q.get("none", []):
        if s.lower() in ans:
            return False, f"contains forbidden '{s}'"
    if q.get("ask") and (called or "?" not in ans):
        return False, "should ask a clarifying question without calling tools"
    if "pending" in q and bool(out["pending_action"]) != q["pending"]:
        return False, f"pending_action should be {q['pending']}"
    return True, "ok"


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--model", default=agent.CONFIG["default"])
    p.add_argument("--sleep", type=float, default=4.0, help="seconds between runs (rate limit)")
    p.add_argument("--only", nargs="*", help="question ids to run")
    a = p.parse_args()

    qs = json.loads((ROOT / "eval/questions.json").read_text(encoding="utf-8"))["questions"]
    if a.only:
        qs = [q for q in qs if q["id"] in a.only]
    client, model = agent.make_client(a.model)
    rows = []
    for q in qs:
        out = agent.run_agent(q["question"], client=client, model=model)
        ok, why = is_correct(q, out)
        rows.append({"id": q["id"], "type": q["type"], "ok": int(ok), "reason": why,
                     "requests": out["requests"], "tools": " > ".join(s["tool"] for s in out["steps"]),
                     "answer": out["answer"].replace("\n", " ")[:500]})
        print(q["id"], "✓" if ok else "✗", why)
        time.sleep(a.sleep)

    out_path = ROOT / f"eval/results/{a.model}.csv"
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=rows[0].keys())
        w.writeheader()
        w.writerows(rows)

    by_type = defaultdict(list)
    for r in rows:
        by_type[r["type"]].append(r["ok"])
    c, R = sum(r["ok"] for r in rows), len(rows)
    lo, hi = wilson(c, R)
    print(f"\n{a.model}: c/R = {c}/{R}  Wilson 95% [{lo:.2f}, {hi:.2f}]")
    for t, v in by_type.items():
        print(f"  {t}: {sum(v)}/{len(v)}")
    print(f"  M (avg requests per run) = {sum(r['requests'] for r in rows) / R:.2f}")
    print("saved", out_path)


if __name__ == "__main__":
    main()
