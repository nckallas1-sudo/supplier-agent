"""Generate synthetic supplier data with a fixed seed.

Run:  python data/generate.py
Creates suppliers.csv, deliveries.csv, quotes.csv in this folder.

Planted cases (required by the project guidelines, Appendix A, project 8):
  S03 "Budget Parts"  - cheapest price, poor on-time rate (~55%)
  S07 "NewCo Supply"  - only 3 deliveries, all on time
  S05 quote for P-200 - expired (valid_until before TODAY)
  S08 quote for P-200 - MOQ 1000 (larger than a typical 500-unit order)
"""
import csv
import random
from datetime import date, timedelta
from pathlib import Path

SEED = 42
TODAY = date(2026, 12, 1)   # fixed reference date so results are reproducible
OUT = Path(__file__).parent
ITEMS = ["P-100", "P-200", "P-300", "P-400"]

SUPPLIERS = [
    # id, name, country, on_time_prob, defect_rate, n_deliveries, price_factor, lead_time
    ("S01", "Alpha Components", "Israel", 0.93, 0.004, 40, 1.00, 10),
    ("S02", "Beta Industries", "Germany", 0.88, 0.002, 35, 1.08, 21),
    ("S03", "Budget Parts", "China", 0.55, 0.020, 45, 0.78, 30),
    ("S04", "Delta Supply", "Israel", 0.80, 0.008, 30, 0.95, 14),
    ("S05", "Epsilon Ltd", "Italy", 0.90, 0.005, 25, 1.02, 18),
    ("S06", "Gamma Metals", "Turkey", 0.75, 0.012, 32, 0.88, 20),
    ("S07", "NewCo Supply", "Israel", 1.00, 0.000, 3, 0.97, 12),
    ("S08", "Omega Bulk", "India", 0.85, 0.010, 28, 0.84, 25),
    ("S09", "Sigma Precision", "Japan", 0.96, 0.001, 22, 1.20, 28),
    ("S10", "Zeta Trade", "Poland", 0.70, 0.015, 20, 0.92, 16),
]
BASE_PRICE = {"P-100": 4.50, "P-200": 12.00, "P-300": 27.50, "P-400": 63.00}


def main() -> None:
    rng = random.Random(SEED)

    with open(OUT / "suppliers.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["supplier_id", "name", "country"])
        for s in SUPPLIERS:
            w.writerow(s[:3])

    with open(OUT / "deliveries.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["supplier_id", "po_id", "item", "promised_date",
                    "delivered_date", "qty", "defective_qty"])
        po = 1000
        for sid, _, _, p_on_time, defect_rate, n, _, _ in SUPPLIERS:
            for _ in range(n):
                po += 1
                promised = TODAY - timedelta(days=rng.randint(5, 360))
                if sid == "S07":
                    promised = TODAY - timedelta(days=rng.randint(10, 60))
                on_time = rng.random() < p_on_time
                delay = -rng.randint(0, 3) if on_time else rng.randint(1, 15)
                delivered = promised + timedelta(days=delay)
                qty = rng.choice([100, 200, 250, 500, 800, 1000])
                defective = sum(rng.random() < defect_rate for _ in range(qty))
                w.writerow([sid, f"PO-{po}", rng.choice(ITEMS), promised.isoformat(),
                            delivered.isoformat(), qty, defective])

    with open(OUT / "quotes.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["supplier_id", "item", "unit_price", "moq",
                    "lead_time_days", "valid_until"])
        for sid, _, _, _, _, _, factor, lead in SUPPLIERS:
            for item in ITEMS:
                if rng.random() < 0.25 and item != "P-200":
                    continue  # not every supplier quotes every item
                price = round(BASE_PRICE[item] * factor * rng.uniform(0.97, 1.03), 2)
                moq = rng.choice([50, 100, 200, 300])
                valid = TODAY + timedelta(days=rng.randint(30, 120))
                if sid == "S05" and item == "P-200":
                    valid = TODAY - timedelta(days=10)       # planted: expired quote
                if sid == "S08" and item == "P-200":
                    moq = 1000                                # planted: MOQ too large
                w.writerow([sid, item, price, moq, lead, valid.isoformat()])
    print("Data written to", OUT)


if __name__ == "__main__":
    main()
