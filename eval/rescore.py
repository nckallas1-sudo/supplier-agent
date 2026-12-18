"""Re-apply the current is_correct to saved results, without calling any model.

    python eval/rescore.py

Reads eval/results/<model>.csv (written by run_eval.py), keeps the stored 'ok' as the
pre-registered v1 score, re-grades every answer with the current rule (v2), and writes
eval/results/summary.csv and eval/results/wilson.svg (95% Wilson interval per model).
The CSV keeps the first 500 characters of each answer and the tool names, which is all
is_correct reads; pending_action is taken as "draft_purchase_order was called".
v2 only loosens matching, so a row that passed v1 stays a pass: its stored answer may be
cut at 500 characters and miss text that the live run saw (n05 lists S05/S08 at the end).
"""
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "eval"))
from tools import wilson  # noqa: E402
from run_eval import is_correct  # noqa: E402

MODELS = ["groq-gpt-oss-120b", "gemini-3.8-flash"]
TYPES = ["normal", "edge", "no_answer"]


def regrade(q: dict, row: dict) -> tuple[bool, str]:
    if row["ok"] == "1":
        return True, "ok (v1)"
    reason = row["reason"]
    tools = [t for t in row["tools"].split(" > ") if t]
    out = {"answer": row["answer"], "steps": [{"tool": t} for t in tools],
           "pending_action": "draft_purchase_order" in tools,
           "error": reason[len("error: "):] if reason.startswith("error: ") else None}
    return is_correct(q, out)


def summarize(model: str, qs: dict) -> dict:
    with open(ROOT / f"eval/results/{model}.csv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    s = {"model": model, "R": len(rows), "M": sum(int(r["requests"]) for r in rows) / len(rows),
         "v1": defaultdict(int), "v2": defaultdict(int), "n": defaultdict(int), "fail_v2": []}
    for r in rows:
        ok2, why2 = regrade(qs[r["id"]], r)
        for k in (r["type"], "all"):
            s["n"][k] += 1
            s["v1"][k] += int(r["ok"])
            s["v2"][k] += int(ok2)
        if not ok2:
            s["fail_v2"].append((r["id"], why2))
    return s


def svg(stats: list) -> str:
    """Horizontal Wilson intervals, one row per model and grading version."""
    w, row_h, left, right = 760, 34, 210, 150
    rows = [(f"{s['model']} ({v})", s[v]["all"], s["R"]) for s in stats for v in ("v1", "v2")]
    h = 50 + row_h * len(rows)
    x = lambda p: left + p * (w - left - right)  # noqa: E731
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" font-family="sans-serif" font-size="12">',
           f'<text x="{left}" y="16" font-weight="bold">c/R and 95% Wilson interval (R = 30 per model)</text>']
    for t in range(0, 11, 2):
        out.append(f'<line x1="{x(t/10)}" y1="26" x2="{x(t/10)}" y2="{h-14}" stroke="#ddd"/>'
                   f'<text x="{x(t/10)}" y="{h-2}" text-anchor="middle" fill="#666">{t/10:.1f}</text>')
    for i, (label, c, n) in enumerate(rows):
        y = 40 + i * row_h
        lo, hi = wilson(c, n)
        color = "#2f7a5b" if "gemini" in label else "#c0662b"
        out.append(f'<text x="{left-8}" y="{y+4}" text-anchor="end">{label}</text>'
                   f'<line x1="{x(lo)}" y1="{y}" x2="{x(hi)}" y2="{y}" stroke="{color}" stroke-width="4"/>'
                   f'<circle cx="{x(c/n)}" cy="{y}" r="5" fill="{color}"/>'
                   f'<text x="{x(hi)+6}" y="{y+4}" fill="#444">{c}/{n} [{lo:.2f}, {hi:.2f}]</text>')
    out.append("</svg>")
    return "\n".join(out)


def main() -> None:
    qs = {q["id"]: q for q in json.loads((ROOT / "eval/questions.json").read_text(encoding="utf-8"))["questions"]}
    stats = [summarize(m, qs) for m in MODELS]
    with open(ROOT / "eval/results/summary.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["model", "grader", "type", "c", "R", "rate", "wilson_lo", "wilson_hi", "M"])
        for s in stats:
            for v in ("v1", "v2"):
                for t in TYPES + ["all"]:
                    c, n = s[v][t], s["n"][t]
                    lo, hi = wilson(c, n)
                    w.writerow([s["model"], v, t, c, n, f"{c/n:.3f}", f"{lo:.3f}", f"{hi:.3f}", f"{s['M']:.2f}"])
    (ROOT / "eval/results/wilson.svg").write_text(svg(stats), encoding="utf-8")
    for s in stats:
        for v in ("v1", "v2"):
            lo, hi = wilson(s[v]["all"], s["R"])
            per = ", ".join(f"{t} {s[v][t]}/{s['n'][t]}" for t in TYPES)
            print(f"{s['model']:20} {v}: {s[v]['all']}/{s['R']} Wilson [{lo:.2f}, {hi:.2f}]  ({per})  M={s['M']:.2f}")
        print("   still failing (v2):", s["fail_v2"])
    print("wrote eval/results/summary.csv and eval/results/wilson.svg")


if __name__ == "__main__":
    main()
