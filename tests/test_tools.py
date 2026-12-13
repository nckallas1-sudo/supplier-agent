"""בדיקות לכלים. הרצה: python -m pytest -q

כל מקרה שהוכנס בכוונה לנתונים (ראו data/generate.py) נבדק כאן.
"""
import csv

import pytest

from src import tools
from src.tools import draft_purchase_order, get_quotes, get_supplier_kpis, rank_suppliers, wilson

NEED_BY = "2027-01-05"


# ---------------- wilson

def test_wilson_matches_known_value():
    lo, hi = wilson(3, 3)
    assert lo == pytest.approx(0.4385, abs=1e-3)
    assert hi == 1.0


def test_wilson_zero_n():
    assert wilson(0, 0) == (0.0, 1.0)


# ---------------- get_supplier_kpis

def test_kpis_by_id_and_by_name_are_equal():
    assert get_supplier_kpis("S02") == get_supplier_kpis("beta")


def test_kpis_tolerates_typo_in_name():
    assert get_supplier_kpis("Bta")["supplier_id"] == "S02"


def test_kpis_low_data_supplier_has_warning():
    k = get_supplier_kpis("S10")
    assert k["deliveries"] == 3 and k["on_time"] == 3
    assert k["low_data"] is True
    assert "warning" in k


def test_kpis_unknown_supplier_returns_error_not_exception():
    assert "error" in get_supplier_kpis("NoSuchSupplier")


def test_kpis_bad_months():
    assert "error" in get_supplier_kpis("S01", months=0)


# ---------------- get_quotes

def test_quotes_rejections_have_reasons():
    q = get_quotes("P-200", 500, NEED_BY)
    rejected = {r["supplier_id"]: r["reasons"] for r in q["rejected"]}
    assert "פגה" in rejected["S03"][0]          # הצעה שפג תוקפה
    assert "כמות מינימום" in rejected["S04"][0]  # MOQ
    assert "זמן אספקה" in rejected["S05"][0]     # זמן אספקה ארוך מדי


def test_quotes_valid_sorted_by_price():
    prices = [v["unit_price"] for v in get_quotes("P-200", 500, NEED_BY)["valid"]]
    assert prices == sorted(prices)


def test_quotes_item_by_hebrew_name():
    assert get_quotes("סוכר", 500, NEED_BY)["item"] == "P-200"


def test_quotes_no_valid_offer():
    q = get_quotes("P-600", 500, "2027-03-01")
    assert q["valid"] == [] and "warning" in q


@pytest.mark.parametrize("args", [
    ("P-999", 500, NEED_BY),       # פריט לא קיים
    ("P-200", 0, NEED_BY),         # כמות לא חוקית
    ("P-200", 500, "2026-12-01"),  # תאריך שעבר
    ("P-200", 500, "next week"),   # תאריך לא בפורמט
])
def test_quotes_bad_input_returns_error(args):
    assert "error" in get_quotes(*args)


# ---------------- rank_suppliers

def test_rank_is_sorted_and_scores_sum_correctly():
    r = rank_suppliers("P-200", 500, NEED_BY)
    totals = [x["total_score"] for x in r["ranking"]]
    assert totals == sorted(totals, reverse=True)
    for x in r["ranking"]:
        expected = sum(r["weights"][c] * x["scores"][c] for c in tools.CRITERIA)
        assert x["total_score"] == pytest.approx(expected, abs=1e-3)


def test_rank_cheapest_supplier_wins_only_on_price_weight():
    r = rank_suppliers("P-200", 500, NEED_BY, {"price": 1})
    assert r["ranking"][0]["supplier_id"] == "S02"  # Beta הכי זול


def test_rank_cheap_but_late_supplier_drops_with_default_weights():
    r = rank_suppliers("P-200", 500, NEED_BY)
    assert r["ranking"][0]["supplier_id"] != "S02"


def test_rank_low_data_supplier_not_first_on_reliability_and_warned():
    r = rank_suppliers("P-200", 500, NEED_BY, {"on_time": 1})
    assert r["ranking"][0]["supplier_id"] != "S10"
    assert any("Kappa" in w for w in r["warnings"])


def test_rank_weights_are_normalized():
    r = rank_suppliers("P-200", 500, NEED_BY, {"price": 2, "on_time": 2})
    assert r["weights"]["price"] == 0.5


@pytest.mark.parametrize("weights", [{"color": 1}, {"price": -1}, {"price": 0}])
def test_rank_bad_weights(weights):
    assert "error" in rank_suppliers("P-200", 500, NEED_BY, weights)


# ---------------- draft_purchase_order

@pytest.fixture
def tmp_output(tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "OUTPUT_DIR", tmp_path)
    return tmp_path


def test_draft_po_writes_row(tmp_output):
    res = draft_purchase_order("S01", "P-200", 500, NEED_BY, "בדיקה")
    assert res["draft_id"] == "DRAFT-0001"
    rows = list(csv.DictReader(open(tmp_output / tools.PO_FILE, encoding="utf-8")))
    assert rows[0]["supplier_id"] == "S01" and rows[0]["qty"] == "500"
    assert draft_purchase_order("S01", "P-200", 600, NEED_BY, "שוב")["draft_id"] == "DRAFT-0002"


def test_draft_po_refuses_rejected_supplier(tmp_output):
    res = draft_purchase_order("S03", "P-200", 500, NEED_BY, "בדיקה")
    assert "error" in res and "פגה" in res["error"]
    assert not (tmp_output / tools.PO_FILE).exists()
