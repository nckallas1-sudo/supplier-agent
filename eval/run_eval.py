"""Run the test set on one model and save results.

    python eval/run_eval.py --model groq-gpt-oss-120b [--sleep 4]
    python eval/run_eval.py --model gemini-3.8-flash --resume   # continue after a quota stop

Each question runs in a fresh conversation. Results go to eval/results/<model>.csv
and a summary (c/R overall and per type, Wilson 95%, average requests M) is printed.

--resume keeps the rows already in the CSV and runs only the questions that are
missing or that stopped on rate_limit / 503 / timeout (not an answer of the model).
After STOP_AFTER rate limits in a row the run stops and saves what it has, so it can
be resumed the next day when the free daily quota resets.
"""
import argparse
import csv
import json
import re
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import agent  # noqa: E402
from tools import wilson  # noqa: E402

STOP_AFTER = 3  # consecutive rate_limit errors before stopping the run
FIELDS = ["id", "type", "ok", "reason", "requests", "tools", "answer"]


TRANSIENT = ("error: rate_limit", "InternalServerError", "Error code: 503",
             "APIConnectionError", "APITimeoutError")


def is_rate_limited(row: dict) -> bool:
    """Quota stop or provider outage (429/503/timeout): not an answer of the model."""
    return any(t in str(row["reason"]) for t in TRANSIENT)


def load_rows(path: Path) -> dict:
    """Existing results by id, without rows that stopped on rate_limit."""
    if not path.exists():
        return {}
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["ok"], r["requests"] = int(r["ok"]), int(r["requests"])
    return {r["id"]: r for r in rows if not is_rate_limited(r)}


ASK_PHRASES = ("?", "אנא ", "נא ל", "אשמח אם", "please")


def normalize(text: str) -> str:
    """Lower-case and undo cosmetic differences that are not part of the answer:
    markdown bold, non-breaking hyphens/spaces, and a space before '%' ("95 %" -> "95%")."""
    t = text.lower().replace("**", "").replace("\u2011", "-").replace("\u00a0", " ").replace("\u202f", " ")
    return re.sub(r"(\d)\s+%", r"\1%", t)


def is_correct(q: dict, out: dict) -> tuple[bool, str]:
    """Success rule written before running (see questions.json). Returns (ok, reason).
    v2 (after the first runs, see eval/ANALYSIS.md): answers are normalised, more Hebrew
    refusal forms are accepted, and a clarifying request counts without a literal '?'."""
    if out["error"]:
        return False, f"error: {out['error']}"
    ans = normalize(out["answer"])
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
    if q.get("ask") and (called or not any(a in ans for a in ASK_PHRASES)):
        return False, "should ask a clarifying question without calling tools"
    if "pending" in q and bool(out["pending_action"]) != q["pending"]:
        return False, f"pending_action should be {q['pending']}"
    return True, "ok"


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--model", default=agent.CONFIG["default"])
    p.add_argument("--sleep", type=float, default=4.0, help="seconds between runs (rate limit)")
    p.add_argument("--only", nargs="*", help="question ids to run")
    p.add_argument("--resume", action="store_true",
                   help="keep existing results, run only missing / rate-limited questions")
    a = p.parse_args()

    all_qs = json.loads((ROOT / "eval/questions.json").read_text(encoding="utf-8"))["questions"]
    out_path = ROOT / f"eval/results/{a.model}.csv"
    done = load_rows(out_path) if a.resume else {}
    qs = [q for q in all_qs if q["id"] not in done]
    if a.only:
        qs = [q for q in qs if q["id"] in a.only]
    if a.resume:
        print(f"resume: {len(done)} kept from {out_path.name}, {len(qs)} to run")
    client, model = agent.make_client(a.model)
    new, streak = {}, 0
    for q in qs:
        out = agent.run_agent(q["question"], client=client, model=model)
        ok, why = is_correct(q, out)
        row = {"id": q["id"], "type": q["type"], "ok": int(ok), "reason": why,
               "requests": out["requests"], "tools": " > ".join(s["tool"] for s in out["steps"]),
               "answer": out["answer"].replace("\n", " ")[:500]}
        print(q["id"], "✓" if ok else "✗", why)
        streak = streak + 1 if is_rate_limited(row) else 0
        if not (a.resume and is_rate_limited(row)):
            new[q["id"]] = row
        if streak >= STOP_AFTER:
            print(f"stopped: {STOP_AFTER} rate limits / server errors in a row (daily quota?). Run again later with --resume.")
            break
        time.sleep(a.sleep)

    merged = {**done, **new}
    rows = [merged[q["id"]] for q in all_qs if q["id"] in merged]
    if not rows:
        print("no results to save")
        return
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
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
    if R < len(all_qs):
        print(f"  NOTE: only {R}/{len(all_qs)} questions have results; run again with --resume")
    print("saved", out_path)


if __name__ == "__main__":
    main()
