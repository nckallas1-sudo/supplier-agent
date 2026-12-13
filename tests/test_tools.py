import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tools  # noqa: E402


def test_wilson_known_values():
    lo, hi = tools.wilson(3, 3)
    assert lo == pytest.approx(0.438, abs=1e-3) and hi == 1.0
    assert tools.wilson(0, 0) == (0.0, 1.0)


def test_kpis_low_data_supplier_is_flagged():
    k = tools.get_supplier_kpis("S07")
    assert k["deliveries"] == 3 and k["on_time_rate"] == 1.0
    assert k["low_data_warning"] is True


def test_kpis_unknown_supplier_returns_error():
    assert "error" in tools.get_supplier_kpis("S99")


def test_quotes_reject_expired_and_moq():
    q = tools.get_quotes("P-200", 500, "2027-01-01")
    rejected = {r["supplier_id"]: r["reasons"] for r in q["rejected"]}
    assert "expired" in rejected["S05"][0]
    assert "MOQ" in rejected["S08"][0]


def test_quotes_reject_late_arrival():
    q = tools.get_quotes("P-200", 500, "2026-12-15")   # only lead time <= 14 days fits
    assert all(v["lead_time_days"] <= 14 for v in q["valid"])
    assert any("after need_by" in " ".join(r["reasons"]) for r in q["rejected"])


@pytest.mark.parametrize("args", [("P-999", 500, "2027-01-01"),
                                  ("P-200", 0, "2027-01-01"),
                                  ("P-200", 500, "next week")])
def test_quotes_bad_input_returns_error(args):
    assert "error" in tools.get_quotes(*args)


def test_rank_is_sorted_and_weights_normalised():
    r = tools.rank_suppliers("P-200", 500, "2027-01-01", {"price": 2, "on_time": 2})
    scores = [x["total_score"] for x in r["ranking"]]
    assert scores == sorted(scores, reverse=True)
    assert sum(r["weights"].values()) == pytest.approx(1.0)


def test_rank_price_only_puts_cheapest_first():
    r = tools.rank_suppliers("P-200", 500, "2027-01-01", {"price": 1})
    cheapest = min(r["ranking"], key=lambda x: x["unit_price"])
    assert r["ranking"][0]["supplier_id"] == cheapest["supplier_id"]


def test_rank_bad_weights_returns_error():
    assert "error" in tools.rank_suppliers("P-200", 500, "2027-01-01", {"color": 1})
    assert "error" in tools.rank_suppliers("P-200", 500, "2027-01-01", {"price": -1})


def test_rank_no_valid_quotes():
    r = tools.rank_suppliers("P-200", 500, "2026-12-02")
    assert r["ranking"] == [] and r["rejected"]


def test_draft_purchase_order(tmp_path, monkeypatch):
    for name in ("suppliers.csv",):
        (tmp_path / name).write_text((tools.DATA / name).read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(tools, "DATA", tmp_path)
    r = tools.draft_purchase_order("S01", "P-200", 500, "best score")
    assert r["status"] == "draft created"
    assert (tmp_path / "purchase_orders.csv").exists()
    assert "error" in tools.draft_purchase_order("S01", "P-200", -5, "x")
