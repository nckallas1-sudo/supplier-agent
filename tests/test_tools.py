import csv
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
    for name in ("suppliers.csv", "quotes.csv"):
        (tmp_path / name).write_text((tools.DATA / name).read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(tools, "DATA", tmp_path)
    r = tools.draft_purchase_order("S01", "P-200", 500, "best score")
    assert r["status"] == "draft created"
    assert (tmp_path / "purchase_orders.csv").exists()
    assert "error" in tools.draft_purchase_order("S01", "P-200", -5, "x")


# ---- fixes from review of PR #1 ----

def test_low_data_supplier_cannot_win_on_reliability():
    """S07 has 3/3 on time. Scored by the Wilson lower bound (0.438) it must not rank first."""
    r = tools.rank_suppliers("P-200", 500, "2027-01-01")
    assert r["ranking"][0]["supplier_id"] != "S07"
    s07 = next(x for x in r["ranking"] if x["supplier_id"] == "S07")
    assert s07["scores"]["on_time"] == pytest.approx(0.438, abs=1e-3)
    assert any("S07" in w for w in r["warnings"])


def test_on_time_score_is_wilson_lower_bound():
    r = tools.rank_suppliers("P-200", 500, "2027-01-01")
    for x in r["ranking"]:
        assert x["scores"]["on_time"] == x["on_time_wilson95"][0]


@pytest.mark.parametrize("name", ["S02", "s02", "Beta", "beta industries", "Bta"])
def test_supplier_by_name_or_id(name):
    assert tools.get_supplier_kpis(name)["supplier_id"] == "S02"


def test_numbers_sent_as_strings_are_accepted():
    assert tools.get_quotes("P-200", "500", "2027-01-01")["qty"] == 500
    assert tools.get_supplier_kpis("S01", months="6")["months"] == 6
    assert "error" in tools.get_quotes("P-200", "five hundred", "2027-01-01")


@pytest.fixture
def tmp_data(tmp_path, monkeypatch):
    for name in ("suppliers.csv", "quotes.csv"):
        (tmp_path / name).write_text((tools.DATA / name).read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(tools, "DATA", tmp_path)
    return tmp_path


def test_draft_refuses_expired_quote(tmp_data):
    r = tools.draft_purchase_order("S05", "P-200", 500, "x")
    assert "error" in r and "expired" in r["error"]
    assert not (tmp_data / "purchase_orders.csv").exists()


def test_draft_refuses_moq_and_late_delivery(tmp_data):
    assert "MOQ" in tools.draft_purchase_order("S08", "P-200", 500, "x")["error"]
    late = tools.draft_purchase_order("S03", "P-200", 500, "x", need_by="2026-12-10")
    assert "error" in late


def test_draft_ids_are_sequential(tmp_data):
    a = tools.draft_purchase_order("S01", "P-200", 500, "a")
    b = tools.draft_purchase_order("Alpha", "P-200", 600, "b")
    assert (a["draft_id"], b["draft_id"]) == ("DRAFT-0001", "DRAFT-0002")
    lines = (tmp_data / "purchase_orders.csv").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 3 and lines[0].startswith("draft_id")


# ---------- percent_split (display of the wizard weights) ----------

def test_percent_split_always_sums_to_100():
    steps = [i / 20 for i in range(0, 21, 4)] + [0.05, 0.55]
    for p in steps:
        for o in steps:
            for q in steps:
                for t in steps:
                    w = {"price": p, "on_time": o, "quality": q, "lead_time": t}
                    pct = tools.percent_split(w)
                    assert sum(pct.values()) == (100 if any(w.values()) else 0)
                    assert all(abs(pct[c] - 100 * w[c] / sum(w.values())) < 1 for c in w if any(w.values()))


def test_percent_split_defaults_and_single_criterion():
    d = {"price": 0.4, "on_time": 0.3, "quality": 0.2, "lead_time": 0.1}
    assert tools.percent_split(d) == {"price": 40, "on_time": 30, "quality": 20, "lead_time": 10}
    one = {"price": 0.0, "on_time": 1.0, "quality": 0.0, "lead_time": 0.0}
    assert tools.percent_split(one) == {"price": 0, "on_time": 100, "quality": 0, "lead_time": 0}


def test_drafts_csv_opens_in_excel(tmp_data):
    assert len(tools.drafts_csv().decode("utf-8-sig").splitlines()) == 1        # no drafts: header only
    tools.draft_purchase_order("S01", "P-200", 1500, 'מקום 1, ציון "0.842"')
    tools.draft_purchase_order("S01", "P-200", 500, "=1+1")
    raw = tools.drafts_csv()
    assert raw.startswith(b"\xef\xbb\xbf")                                      # BOM
    rows = list(csv.reader(raw.decode("utf-8-sig").splitlines()))
    assert rows[1] == ["DRAFT-0001", "01/12/2026", "S01", "Alpha Components", "P-200", "1500", 'מקום 1, ציון "0.842"']
    assert rows[2][-1] == "'=1+1"
    assert "drafts_csv" not in tools.FUNCTIONS                                  # the model cannot call it
