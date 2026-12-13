"""ארבעת הכלים של הסוכן.

כללים (לפי הנחיות הפרויקט):
  * כל כלי הוא פונקציה דטרמיניסטית שמחזירה dict (שנשלח למודל כ-JSON).
  * כל חישוב נעשה כאן, בקוד, ולא במודל.
  * בשגיאה הכלי מחזיר {"error": "..."} ולא זורק חריגה.
"""
from __future__ import annotations

import csv
import difflib
import math
from datetime import date, timedelta

import pandas as pd

from src.config import AS_OF, DATA_DIR, DEFAULT_WEIGHTS, LOW_DATA_THRESHOLD, OUTPUT_DIR

CRITERIA = ["price", "on_time", "quality", "lead_time"]
Z_95 = 1.959964


# ------------------------------------------------------------------ עזר

def wilson(c: int, n: int, z: float = Z_95) -> tuple[float, float]:
    """רווח סמך וילסון 95% לשיעור הצלחה c/n (כמו במפגש 5)."""
    if n == 0:
        return (0.0, 1.0)
    p = c / n
    denom = 1 + z**2 / n
    center = (p + z**2 / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z**2 / (4 * n**2)) / denom
    return (max(0.0, center - half), min(1.0, center + half))


def _load():
    return {
        "suppliers": pd.read_csv(DATA_DIR / "suppliers.csv"),
        "items": pd.read_csv(DATA_DIR / "items.csv"),
        "quotes": pd.read_csv(DATA_DIR / "quotes.csv", parse_dates=["valid_until"]),
        "deliveries": pd.read_csv(
            DATA_DIR / "deliveries.csv", parse_dates=["promised_date", "delivered_date"]
        ),
    }


_DATA = None


def data():
    global _DATA
    if _DATA is None:
        _DATA = _load()
    return _DATA


def _resolve_supplier(text: str):
    """מקבל מזהה (S02) או שם (Beta, beta trading, Bta) ומחזיר (supplier_id, error)."""
    sup = data()["suppliers"]
    t = str(text).strip().lower()
    if not t:
        return None, "לא צוין ספק."
    by_id = sup[sup.supplier_id.str.lower() == t]
    if len(by_id):
        return by_id.iloc[0].supplier_id, None
    names = sup.name.str.lower()
    hits = sup[names.str.startswith(t) | names.str.split().str[0].eq(t)]
    if len(hits) == 1:
        return hits.iloc[0].supplier_id, None
    close = difflib.get_close_matches(t, list(names) + list(names.str.split().str[0]), n=1, cutoff=0.6)
    if close:
        row = sup[(names == close[0]) | (names.str.split().str[0] == close[0])]
        return row.iloc[0].supplier_id, None
    return None, f"הספק '{text}' לא נמצא. ספקים קיימים: " + ", ".join(
        f"{r.supplier_id} {r['name']}" for _, r in sup.iterrows()
    )


def _resolve_item(text: str):
    items = data()["items"]
    t = str(text).strip().upper().replace(" ", "")
    if t and not t.startswith("P-") and t.startswith("P"):
        t = "P-" + t[1:]
    hit = items[items["item"] == t]
    if len(hit):
        return hit.iloc[0]["item"], None
    hit = items[items["name"].str.contains(str(text).strip(), regex=False)]
    if len(hit) == 1:
        return hit.iloc[0]["item"], None
    return None, f"הפריט '{text}' לא נמצא. פריטים קיימים: " + ", ".join(
        f"{r['item']} ({r['name']})" for _, r in items.iterrows()
    )


def _parse_date(text: str):
    try:
        return date.fromisoformat(str(text).strip()), None
    except ValueError:
        return None, f"תאריך לא תקין: '{text}'. יש להעביר תאריך בפורמט YYYY-MM-DD."


def _supplier_name(sid: str) -> str:
    sup = data()["suppliers"]
    return sup[sup.supplier_id == sid].iloc[0]["name"]


# ------------------------------------------------------------------ כלי 1

def get_supplier_kpis(supplier_id: str, months: int = 12) -> dict:
    """מדדי אספקה של ספק ב-months החודשים האחרונים: עמידה בזמנים עם רווח וילסון, פגומים ב-PPM."""
    sid, err = _resolve_supplier(supplier_id)
    if err:
        return {"error": err}
    try:
        months = int(months)
    except (TypeError, ValueError):
        return {"error": "months חייב להיות מספר שלם."}
    if months <= 0:
        return {"error": "months חייב להיות גדול מ-0."}

    since = pd.Timestamp(AS_OF - timedelta(days=round(months * 30.44)))
    d = data()["deliveries"]
    d = d[(d.supplier_id == sid) & (d.promised_date >= since)]
    n = len(d)
    on_time = int((d.delivered_date <= d.promised_date).sum())
    lo, hi = wilson(on_time, n)
    qty = int(d.qty.sum())
    defective = int(d.defective_qty.sum())
    late = d[d.delivered_date > d.promised_date]
    avg_delay = float((late.delivered_date - late.promised_date).dt.days.mean()) if len(late) else 0.0

    result = {
        "supplier_id": sid,
        "name": _supplier_name(sid),
        "months": months,
        "deliveries": n,
        "on_time": on_time,
        "on_time_rate": round(on_time / n, 3) if n else None,
        "on_time_wilson_95": [round(lo, 3), round(hi, 3)],
        "defect_ppm": round(defective / qty * 1_000_000) if qty else None,
        "avg_delay_days_when_late": round(avg_delay, 1),
        "low_data": n < LOW_DATA_THRESHOLD,
    }
    if n == 0:
        result["warning"] = "אין לספק אספקות בתקופה הזו, ולכן אי אפשר להעריך אותו."
    elif n < LOW_DATA_THRESHOLD:
        result["warning"] = (
            f"רק {n} אספקות. רווח וילסון רחב ({lo:.0%} עד {hi:.0%}), "
            "ולכן אי אפשר לקבוע שהספק אמין."
        )
    return result


# ------------------------------------------------------------------ כלי 2

def get_quotes(item: str, qty: int, need_by: str) -> dict:
    """הצעות המחיר לפריט: אילו עומדות בדרישות החובה (תוקף, MOQ, זמן אספקה) ואילו נפסלו ולמה."""
    item_id, err = _resolve_item(item)
    if err:
        return {"error": err}
    try:
        qty = int(qty)
    except (TypeError, ValueError):
        return {"error": "qty חייב להיות מספר שלם."}
    if qty <= 0:
        return {"error": "הכמות חייבת להיות גדולה מ-0."}
    need, err = _parse_date(need_by)
    if err:
        return {"error": err}
    if need <= AS_OF:
        return {"error": f"תאריך היעד {need} כבר עבר או שהוא היום (היום הוא {AS_OF})."}

    q = data()["quotes"]
    q = q[q["item"] == item_id]
    valid, rejected = [], []
    for _, r in q.iterrows():
        reasons = []
        if r.valid_until.date() < AS_OF:
            reasons.append(f"ההצעה פגה ב-{r.valid_until.date()}")
        if qty < r.moq:
            reasons.append(f"כמות מינימום {r.moq}, והוזמנו {qty}")
        arrival = AS_OF + timedelta(days=int(r.lead_time_days))
        if arrival > need:
            reasons.append(
                f"זמן אספקה {r.lead_time_days} ימים: יגיע ב-{arrival}, אחרי תאריך היעד {need}"
            )
        row = {
            "supplier_id": r.supplier_id,
            "name": _supplier_name(r.supplier_id),
            "unit_price": float(r.unit_price),
            "total_price": round(float(r.unit_price) * qty, 2),
            "moq": int(r.moq),
            "lead_time_days": int(r.lead_time_days),
            "valid_until": r.valid_until.date().isoformat(),
        }
        if reasons:
            rejected.append({**row, "reasons": reasons})
        else:
            valid.append(row)
    valid.sort(key=lambda x: x["unit_price"])
    out = {"item": item_id, "qty": qty, "need_by": need.isoformat(), "as_of": AS_OF.isoformat(),
           "valid": valid, "rejected": rejected}
    if not valid:
        out["warning"] = "אין אף הצעה שעומדת בכל דרישות החובה."
    return out


# ------------------------------------------------------------------ כלי 3

def _normalize_weights(weights):
    if weights is None:
        weights = dict(DEFAULT_WEIGHTS)
    if not isinstance(weights, dict):
        return None, "weights חייב להיות מילון עם המפתחות price, on_time, quality, lead_time."
    unknown = set(weights) - set(CRITERIA)
    if unknown:
        return None, f"קריטריונים לא מוכרים: {sorted(unknown)}. מותר: {CRITERIA}."
    w = {c: float(weights.get(c, 0)) for c in CRITERIA}
    if any(v < 0 for v in w.values()):
        return None, "משקל לא יכול להיות שלילי."
    total = sum(w.values())
    if total == 0:
        return None, "סכום המשקלים הוא 0."
    return {c: round(v / total, 4) for c, v in w.items()}, None


def rank_suppliers(item: str, qty: int, need_by: str, weights: dict | None = None) -> dict:
    """סינון לפי דרישות חובה ואז ציון משוקלל S_i = sum_j w_j * s_ij לכל ספק שעבר.

    ציונים לכל קריטריון (0 עד 1, גבוה = טוב):
      price     = המחיר הזול ביותר / מחיר הספק
      on_time   = הגבול התחתון של רווח וילסון לעמידה בזמנים
                  (שמרני: ספק עם מעט אספקות לא מקבל ציון גבוה רק כי היה לו מזל)
      quality   = 1 - PPM/10,000  (1% פגומים ומעלה = 0)
      lead_time = זמן האספקה הקצר ביותר / זמן האספקה של הספק
    """
    w, err = _normalize_weights(weights)
    if err:
        return {"error": err}
    quotes = get_quotes(item, qty, need_by)
    if "error" in quotes:
        return quotes

    rows = []
    for qrow in quotes["valid"]:
        k = get_supplier_kpis(qrow["supplier_id"])
        rows.append({**qrow, "kpis": k})

    ranking = []
    if rows:
        min_price = min(r["unit_price"] for r in rows)
        min_lead = min(r["lead_time_days"] for r in rows)
        for r in rows:
            k = r["kpis"]
            ppm = k["defect_ppm"] if k["defect_ppm"] is not None else 10_000
            scores = {
                "price": round(min_price / r["unit_price"], 3),
                "on_time": round(k["on_time_wilson_95"][0], 3),
                "quality": round(max(0.0, 1 - ppm / 10_000), 3),
                "lead_time": round(min_lead / r["lead_time_days"], 3),
            }
            total = round(sum(w[c] * scores[c] for c in CRITERIA), 3)
            ranking.append({
                "supplier_id": r["supplier_id"],
                "name": r["name"],
                "unit_price": r["unit_price"],
                "total_price": r["total_price"],
                "lead_time_days": r["lead_time_days"],
                "deliveries": k["deliveries"],
                "on_time_rate": k["on_time_rate"],
                "on_time_wilson_95": k["on_time_wilson_95"],
                "defect_ppm": k["defect_ppm"],
                "low_data": k["low_data"],
                "scores": scores,
                "total_score": total,
            })
        ranking.sort(key=lambda x: (-x["total_score"], x["unit_price"], x["supplier_id"]))
        for i, r in enumerate(ranking, 1):
            r["rank"] = i

    out = {
        "item": quotes["item"], "qty": quotes["qty"], "need_by": quotes["need_by"],
        "weights": w, "ranking": ranking,
        "rejected": [{"supplier_id": r["supplier_id"], "name": r["name"], "reasons": r["reasons"]}
                     for r in quotes["rejected"]],
    }
    warnings = [f"{r['name']} ({r['supplier_id']}): רק {r['deliveries']} אספקות, ההערכה לא אמינה."
                for r in ranking if r["low_data"]]
    if not ranking:
        warnings.append("אין אף ספק שעומד בדרישות החובה.")
    if warnings:
        out["warnings"] = warnings
    return out


# ------------------------------------------------------------------ כלי 4 (פעולת כתיבה)

PO_FILE = "purchase_order_drafts.csv"


def draft_purchase_order(supplier_id: str, item: str, qty: int, need_by: str, reason: str) -> dict:
    """כותב טיוטת הזמנה לקובץ CSV מקומי. לא שולח דבר החוצה.

    הסוכן לא מפעיל את הכלי הזה ישירות: לולאת הסוכן עוצרת ומבקשת מהמשתמש
    ללחוץ "אשר" (ראו REQUIRES_CONFIRMATION ב-agent.py).
    """
    quotes = get_quotes(item, qty, need_by)
    if "error" in quotes:
        return quotes
    sid, err = _resolve_supplier(supplier_id)
    if err:
        return {"error": err}
    match = [q for q in quotes["valid"] if q["supplier_id"] == sid]
    if not match:
        why = [r["reasons"] for r in quotes["rejected"] if r["supplier_id"] == sid]
        msg = f"אי אפשר להזמין מ-{sid}: אין לו הצעה בתוקף שעומדת בדרישות"
        return {"error": msg + (f" ({'; '.join(why[0])})." if why else ".")}
    q = match[0]

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUTPUT_DIR / PO_FILE
    new = not path.exists()
    n_existing = 0 if new else sum(1 for _ in open(path, encoding="utf-8")) - 1
    po_id = f"DRAFT-{n_existing + 1:04d}"
    with open(path, "a", newline="", encoding="utf-8") as f:
        wr = csv.writer(f)
        if new:
            wr.writerow(["draft_id", "created_as_of", "supplier_id", "item", "qty",
                         "unit_price", "total_price", "need_by", "reason"])
        wr.writerow([po_id, AS_OF.isoformat(), sid, quotes["item"], quotes["qty"],
                     q["unit_price"], q["total_price"], quotes["need_by"], reason])
    return {"draft_id": po_id, "supplier_id": sid, "name": q["name"], "item": quotes["item"],
            "qty": quotes["qty"], "total_price": q["total_price"], "file": f"data/output/{PO_FILE}"}


TOOL_FUNCTIONS = {
    "get_supplier_kpis": get_supplier_kpis,
    "get_quotes": get_quotes,
    "rank_suppliers": rank_suppliers,
    "draft_purchase_order": draft_purchase_order,
}
