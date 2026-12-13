"""Deterministic tools for the supplier-selection agent.

Every tool returns a JSON-serialisable dict. On bad input it returns
{"error": "<explanation>"} and never raises. All calculations happen here,
not in the model.
"""
import csv
import math
from datetime import date, datetime, timedelta
from pathlib import Path

DATA = Path(__file__).parent / "data"
TODAY = date(2026, 12, 1)          # same reference date as data/generate.py
CRITERIA = ("price", "on_time", "quality", "lead_time")
MIN_DELIVERIES = 10                # below this, KPIs are flagged as unreliable


def _read(name: str) -> list[dict]:
    with open(DATA / name, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _parse_date(s) -> date | None:
    try:
        return datetime.strptime(str(s), "%Y-%m-%d").date()
    except ValueError:
        return None


def wilson(c: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval for c successes out of n (lesson 5)."""
    if n == 0:
        return 0.0, 1.0
    p = c / n
    d = 1 + z**2 / n
    mid = (p + z**2 / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z**2 / (4 * n**2)) / d
    return max(0.0, mid - half), min(1.0, mid + half)


def _supplier_names() -> dict:
    return {r["supplier_id"]: r["name"] for r in _read("suppliers.csv")}


def get_supplier_kpis(supplier_id: str, months: int = 12) -> dict:
    """On-time rate c/R with Wilson 95%, defect PPM and number of deliveries."""
    names = _supplier_names()
    sid = str(supplier_id).strip().upper()
    if sid not in names:
        return {"error": f"unknown supplier_id '{supplier_id}'. Known: {sorted(names)}"}
    if not isinstance(months, int) or months <= 0:
        return {"error": "months must be a positive integer"}
    since = TODAY - timedelta(days=round(months * 30.4))
    rows = [r for r in _read("deliveries.csv")
            if r["supplier_id"] == sid and _parse_date(r["promised_date"]) >= since]
    n = len(rows)
    on_time = sum(_parse_date(r["delivered_date"]) <= _parse_date(r["promised_date"])
                  for r in rows)
    units = sum(int(r["qty"]) for r in rows)
    defects = sum(int(r["defective_qty"]) for r in rows)
    lo, hi = wilson(on_time, n)
    return {
        "supplier_id": sid,
        "name": names[sid],
        "months": months,
        "deliveries": n,
        "on_time": on_time,
        "on_time_rate": round(on_time / n, 3) if n else None,
        "on_time_wilson95": [round(lo, 3), round(hi, 3)],
        "defect_ppm": round(defects / units * 1e6) if units else None,
        "low_data_warning": n < MIN_DELIVERIES,
    }


def get_quotes(item: str, qty: int, need_by: str) -> dict:
    """All quotes for the item, split into valid ones and rejected ones with a reason."""
    need = _parse_date(need_by)
    if need is None:
        return {"error": "need_by must be a date in YYYY-MM-DD format"}
    if not isinstance(qty, int) or qty <= 0:
        return {"error": "qty must be a positive integer"}
    item = str(item).strip().upper()
    quotes = [q for q in _read("quotes.csv") if q["item"] == item]
    if not quotes:
        items = sorted({q["item"] for q in _read("quotes.csv")})
        return {"error": f"no quotes for item '{item}'. Known items: {items}"}
    names = _supplier_names()
    valid, rejected = [], []
    for q in quotes:
        arrival = TODAY + timedelta(days=int(q["lead_time_days"]))
        reasons = []
        if _parse_date(q["valid_until"]) < TODAY:
            reasons.append(f"quote expired on {q['valid_until']}")
        if int(q["moq"]) > qty:
            reasons.append(f"MOQ {q['moq']} is larger than qty {qty}")
        if arrival > need:
            reasons.append(f"earliest arrival {arrival} is after need_by {need}")
        rec = {"supplier_id": q["supplier_id"], "name": names[q["supplier_id"]],
               "unit_price": float(q["unit_price"]), "moq": int(q["moq"]),
               "lead_time_days": int(q["lead_time_days"]),
               "valid_until": q["valid_until"], "total_price": round(float(q["unit_price"]) * qty, 2)}
        if reasons:
            rejected.append({**rec, "reasons": reasons})
        else:
            valid.append(rec)
    return {"item": item, "qty": qty, "need_by": need.isoformat(), "today": TODAY.isoformat(),
            "valid": valid, "rejected": rejected}


def rank_suppliers(item: str, qty: int, need_by: str, weights: dict | None = None) -> dict:
    """Filter by must-haves, then weighted score S_i = sum_j w_j * s_ij (each s_ij in [0,1])."""
    weights = weights or {"price": 0.4, "on_time": 0.3, "quality": 0.2, "lead_time": 0.1}
    if set(weights) - set(CRITERIA):
        return {"error": f"unknown criteria {sorted(set(weights) - set(CRITERIA))}; use {CRITERIA}"}
    try:
        w = {c: float(weights.get(c, 0)) for c in CRITERIA}
    except (TypeError, ValueError):
        return {"error": "weights must be numbers"}
    if any(v < 0 for v in w.values()) or sum(w.values()) == 0:
        return {"error": "weights must be non-negative and not all zero"}
    total = sum(w.values())
    w = {c: v / total for c, v in w.items()}          # normalise so the weights sum to 1

    quotes = get_quotes(item, qty, need_by)
    if "error" in quotes:
        return quotes
    if not quotes["valid"]:
        return {"item": quotes["item"], "weights": w, "ranking": [],
                "rejected": quotes["rejected"], "message": "no supplier meets the must-have requirements"}

    rows = []
    for q in quotes["valid"]:
        k = get_supplier_kpis(q["supplier_id"])
        rows.append({**q, "on_time_rate": k["on_time_rate"] or 0.0,
                     "on_time_wilson95": k["on_time_wilson95"], "defect_ppm": k["defect_ppm"] or 0,
                     "deliveries": k["deliveries"], "low_data_warning": k["low_data_warning"]})
    min_price = min(r["unit_price"] for r in rows)
    min_lead = min(r["lead_time_days"] for r in rows)
    max_ppm = max(r["defect_ppm"] for r in rows)
    for r in rows:
        s = {"price": min_price / r["unit_price"],
             "on_time": r["on_time_rate"],
             "quality": 1 - r["defect_ppm"] / max_ppm if max_ppm else 1.0,
             "lead_time": min_lead / r["lead_time_days"]}
        r["scores"] = {c: round(v, 3) for c, v in s.items()}
        r["total_score"] = round(sum(w[c] * s[c] for c in CRITERIA), 4)
    rows.sort(key=lambda r: (-r["total_score"], r["supplier_id"]))
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    return {"item": quotes["item"], "qty": qty, "need_by": quotes["need_by"],
            "weights": {c: round(v, 3) for c, v in w.items()},
            "ranking": rows, "rejected": quotes["rejected"]}


def draft_purchase_order(supplier_id: str, item: str, qty: int, reason: str) -> dict:
    """WRITE action: append a draft PO to data/purchase_orders.csv.
    The app must call this only after the user clicks 'Approve'."""
    names = _supplier_names()
    sid = str(supplier_id).strip().upper()
    if sid not in names:
        return {"error": f"unknown supplier_id '{supplier_id}'"}
    if not isinstance(qty, int) or qty <= 0:
        return {"error": "qty must be a positive integer"}
    path = DATA / "purchase_orders.csv"
    new = not path.exists()
    with open(path, "a", newline="", encoding="utf-8") as f:
        wr = csv.writer(f)
        if new:
            wr.writerow(["draft_id", "created", "supplier_id", "item", "qty", "reason"])
        draft_id = f"DRAFT-{sum(1 for _ in open(path, encoding='utf-8')):04d}"
        wr.writerow([draft_id, TODAY.isoformat(), sid, str(item).upper(), qty, reason])
    return {"status": "draft created", "draft_id": draft_id, "supplier_id": sid,
            "item": str(item).upper(), "qty": qty}


FUNCTIONS = {f.__name__: f for f in
             (get_supplier_kpis, get_quotes, rank_suppliers, draft_purchase_order)}
