"""יצירת הנתונים הסינתטיים של הפרויקט.

הרצה:  python data/generate.py

הסקריפט משתמש ב-seed קבוע, ולכן כל הרצה מייצרת בדיוק אותם קבצים.
התרחיש: מחלקת רכש במפעל מזון שקונה חומרי גלם ואריזות מ-10 ספקים.

מקרים שהוכנסו בכוונה (כדי שלסוכן יהיה מה למצוא):
  * S02 Beta   - הספק הזול ביותר, אבל עמידה גרועה בזמנים (~60%).
  * S10 Kappa  - רק 3 אספקות, כולן בזמן. הסוכן חייב להסתייג ולא לקרוא לו "הכי אמין".
  * S03 Gamma  - ההצעה שלו ל-P-200 פגה לפני תאריך AS_OF.
  * S04 Delta  - כמות מינימום (MOQ) של 2000 ל-P-200, גדולה מרוב ההזמנות.
  * S05 Epsilon - זמן אספקה של 30 יום, ולכן נפסל בהזמנות דחופות.
  * P-600      - פריט שאף ספק לא נתן עליו הצעה בתוקף.
"""
import csv
import sys
from datetime import timedelta
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.config import AS_OF, DATA_DIR  # noqa: E402

SEED = 42

ITEMS = [
    # item, name, unit, base_price
    ("P-100", "קמח לבן", "ק\"ג", 2.10),
    ("P-200", "סוכר לבן", "ק\"ג", 3.40),
    ("P-300", "אבקת קקאו", "ק\"ג", 18.50),
    ("P-400", "שמן קנולה", "ליטר", 7.80),
    ("P-500", "סרט אריזה", "גליל", 0.95),
    ("P-600", "וניל טבעי", "ק\"ג", 260.00),
]

# supplier_id, name, country, on_time_p, defect_rate, n_deliveries, price_factor, lead_time, items
SUPPLIERS = [
    ("S01", "Alpha Foods", "Israel", 0.92, 0.003, 40, 1.00, 7, ["P-100", "P-200", "P-400"]),
    ("S02", "Beta Trading", "Turkey", 0.60, 0.012, 45, 0.85, 14, ["P-100", "P-200", "P-300"]),
    ("S03", "Gamma Ingredients", "Netherlands", 0.88, 0.004, 35, 1.02, 10, ["P-200", "P-300"]),
    ("S04", "Delta Commodities", "Brazil", 0.80, 0.006, 30, 0.90, 21, ["P-200", "P-400"]),
    ("S05", "Epsilon Agro", "India", 0.85, 0.008, 28, 0.88, 30, ["P-200", "P-300", "P-600"]),
    ("S06", "Zeta Supply", "Israel", 0.83, 0.005, 38, 0.98, 5, ["P-100", "P-200", "P-500"]),
    ("S07", "Eta Premium", "Germany", 0.97, 0.001, 42, 1.15, 9, ["P-200", "P-300", "P-500"]),
    ("S08", "Theta Packaging", "Israel", 0.90, 0.004, 33, 1.00, 4, ["P-500"]),
    ("S09", "Iota Oils", "Spain", 0.86, 0.005, 25, 0.97, 12, ["P-400"]),
    ("S10", "Kappa Fresh", "Israel", 1.00, 0.000, 3, 0.93, 6, ["P-200"]),
]

MOQ_CHOICES = [100, 200, 500]
HISTORY_DAYS = 360  # כ-12 חודשים של היסטוריית אספקות


def write_csv(path: Path, header, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def main():
    rng = np.random.default_rng(SEED)
    base_price = {i[0]: i[3] for i in ITEMS}

    write_csv(DATA_DIR / "items.csv", ["item", "name", "unit"], [i[:3] for i in ITEMS])
    write_csv(
        DATA_DIR / "suppliers.csv",
        ["supplier_id", "name", "country"],
        [s[:3] for s in SUPPLIERS],
    )

    # ---------- הצעות מחיר ----------
    quotes = []
    for sid, _, _, _, _, _, factor, lead, items in SUPPLIERS:
        for item in items:
            price = round(base_price[item] * factor * (1 + rng.uniform(0, 0.03)), 2)
            moq = int(rng.choice(MOQ_CHOICES))
            valid_until = AS_OF + timedelta(days=int(rng.integers(30, 121)))
            if sid == "S03" and item == "P-200":
                valid_until = AS_OF - timedelta(days=10)  # הצעה שפג תוקפה
            if sid == "S04" and item == "P-200":
                moq = 2000  # MOQ גדול מהכמות המבוקשת
            if item == "P-600":
                valid_until = AS_OF - timedelta(days=45)  # אין אף הצעה בתוקף לפריט הזה
            quotes.append([sid, item, f"{price:.2f}", moq, lead, valid_until.isoformat()])
    write_csv(
        DATA_DIR / "quotes.csv",
        ["supplier_id", "item", "unit_price", "moq", "lead_time_days", "valid_until"],
        quotes,
    )

    # ---------- היסטוריית אספקות ----------
    deliveries = []
    po_counter = 5000
    for sid, _, _, on_time_p, defect_rate, n, _, lead, items in SUPPLIERS:
        for _ in range(n):
            po_counter += 1
            item = str(rng.choice(items))
            promised = AS_OF - timedelta(days=int(rng.integers(7, HISTORY_DAYS)))
            if rng.random() < on_time_p:
                delivered = promised - timedelta(days=int(rng.integers(0, 3)))
            else:
                delivered = promised + timedelta(days=int(rng.integers(1, 11)))
            qty = int(rng.integers(2, 21)) * 100
            defective = int(rng.binomial(qty, defect_rate))
            deliveries.append(
                [sid, f"PO-{po_counter}", item, promised.isoformat(),
                 delivered.isoformat(), qty, defective]
            )
    deliveries.sort(key=lambda r: r[3])
    write_csv(
        DATA_DIR / "deliveries.csv",
        ["supplier_id", "po_id", "item", "promised_date", "delivered_date", "qty", "defective_qty"],
        deliveries,
    )

    print(f"נוצרו {len(quotes)} הצעות מחיר ו-{len(deliveries)} אספקות ב-{DATA_DIR}")


if __name__ == "__main__":
    main()
