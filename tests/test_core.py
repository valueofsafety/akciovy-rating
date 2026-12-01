"""Testy jadra: parser SEC, úprava o splity, ranky. Spusti: python -m pytest tests"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from vl import metrics, sec  # noqa: E402


def fact(val, frame, filed, form="10-K", fp="FY"):
    return {"val": val, "frame": frame, "filed": filed, "form": form, "fp": fp, "fy": int(filed[:4])}


def companyfacts():
    # EPS: roky 2019–2021 z podaní pred splitom 4:1 (2022-06-01), 2022–2023 po splite
    return {"facts": {
        "us-gaap": {
            "Revenues": {"units": {"USD": [fact(100e6, "CY2019", "2020-02-01"), fact(110e6, "CY2020", "2021-02-01")]}},
            "RevenueFromContractWithCustomerExcludingAssessedTax": {"units": {"USD": [
                fact(999e6, "CY2020", "2021-02-01"),  # Revenues má prednosť pre 2020
                fact(130e6, "CY2021", "2022-02-01"), fact(150e6, "CY2022", "2023-02-01"),
                fact(170e6, "CY2023", "2024-02-01")]}},
            "NetIncomeLoss": {"units": {"USD": [
                fact(10e6, "CY2019", "2020-02-01"), fact(12e6, "CY2020", "2021-02-01"),
                fact(14e6, "CY2021", "2022-02-01"), fact(16e6, "CY2022", "2023-02-01"),
                fact(20e6, "CY2023", "2024-02-01"),
                {"val": 3e6, "filed": "2023-05-01", "form": "10-Q", "fp": "Q1"},  # bez frame -> ignorovať
            ]}},
            "EarningsPerShareDiluted": {"units": {"USD/shares": [
                fact(1.00, "CY2019", "2020-02-01"), fact(1.20, "CY2020", "2021-02-01"),
                fact(1.40, "CY2021", "2022-02-01"),
                fact(0.40, "CY2022", "2023-02-01"), fact(0.50, "CY2023", "2024-02-01")]}},
            "WeightedAverageNumberOfDilutedSharesOutstanding": {"units": {"shares": [
                fact(10e6, "CY2019", "2020-02-01"), fact(10e6, "CY2020", "2021-02-01"),
                fact(10e6, "CY2021", "2022-02-01"),
                fact(40e6, "CY2022", "2023-02-01"), fact(40e6, "CY2023", "2024-02-01")]}},
            "StockholdersEquity": {"units": {"USD": [
                fact(50e6, "CY2022Q4I", "2023-02-01"), fact(60e6, "CY2023Q4I", "2024-02-01"),
                fact(1e6, "CY2023Q2I", "2023-08-01", form="10-Q", fp="Q2")]}},
        }}}


def test_extract_prefers_first_concept_and_ignores_unframed():
    a = sec.build_annual(companyfacts(), [])
    assert a[2020]["revenue"] == 110e6          # Revenues má prednosť
    assert a[2021]["revenue"] == 130e6          # doplnené z druhého konceptu
    assert a[2023]["equity"] == 60e6            # len Q4 instant
    assert 2019 in a and a[2019]["net_income"] == 10e6


def test_split_adjustment():
    a = sec.build_annual(companyfacts(), [("2022-06-01", 4.0)])
    # pred splitom: EPS / 4, akcie × 4
    assert np.isclose(a[2019]["eps"], 0.25)
    assert np.isclose(a[2021]["shares"], 40e6)
    # po splite (podané po 2022-06-01): bez zmeny
    assert np.isclose(a[2022]["eps"], 0.40)
    assert np.isclose(a[2023]["shares"], 40e6)
    # konzistentný rad EPS
    eps = [a[y]["eps"] for y in range(2019, 2024)]
    assert all(b > a_ for a_, b in zip(eps, eps[1:]))


def test_buckets_distribution():
    s = pd.Series(np.arange(1700, dtype=float))
    b = metrics.buckets(s)
    counts = b.value_counts().sort_index().tolist()
    assert counts == [102, 306, 884, 306, 102]
    assert b.iloc[-1] == 1 and b.iloc[0] == 5   # najvyššie skóre = rank 1


def test_buckets_ignores_nan():
    s = pd.Series([1.0, np.nan, 3.0, 2.0])
    b = metrics.buckets(s)
    assert np.isnan(b.iloc[1])
    assert b.notna().sum() == 3


def test_composite_reweights_missing():
    a = pd.Series([1.0, 1.0, np.nan])
    b = pd.Series([0.0, np.nan, np.nan])
    c = metrics.composite([(a, 0.5), (b, 0.5)], min_share=0.5)
    assert np.isclose(c.iloc[0], 0.5)
    assert np.isclose(c.iloc[1], 1.0)          # chýbajúca zložka preváhovaná
    assert np.isnan(c.iloc[2])                 # chýba všetko


def test_cagr_uses_averages():
    by = {2014 + i: 1.1 ** i for i in range(11)}
    g = metrics.cagr(by, 10, 3)
    assert abs(g - 0.10) < 1e-9
    assert metrics.cagr({2020: -1.0, 2021: 1, 2022: 2, 2023: 3, 2024: 4, 2025: 5}, 5, 2) is None


def test_index_scale():
    p = pd.Series([0.0, 0.5, 1.0])
    assert metrics.index_5_100(p).tolist() == [5, 50, 100]


def _stmt(rows, ends):
    """Výkaz vo formáte yfinance: riadky = položky, stĺpce = dátumy konca fiškálneho roka."""
    return pd.DataFrame({pd.Timestamp(e): {k: v[i] for k, v in rows.items()} for i, e in enumerate(ends)})


def test_yahoo_statements_mapping_and_fiscal_years():
    from vl import yahoo
    ends = ["2026-01-31", "2025-01-31", "2024-01-31", "2023-01-31"]   # fiškálny rok končiaci v januári
    inc = _stmt({"TotalRevenue": [400, 300, 200, 100], "NetIncomeCommonStockholders": [40, 30, 20, 10],
                 "DilutedEPS": [4.0, 3.0, 2.0, 1.0], "DilutedAverageShares": [10, 10, 10, 10],
                 "ReconciledDepreciation": [5, 5, 5, 5]}, ends)
    bal = _stmt({"StockholdersEquity": [100, 90, 80, 70]}, ends)
    cf = _stmt({"CapitalExpenditure": [-7, -6, -5, -4]}, ends)
    a = yahoo.statements_to_annual(inc, bal, cf)
    assert sorted(a) == [2022, 2023, 2024, 2025]          # január 2026 -> rok 2025
    assert a[2025]["revenue"] == 400 and a[2025]["capex"] == 7 and a[2025]["da"] == 5
    assert a[2022]["equity"] == 70


def test_yahoo_fix_splits_detects_unadjusted_years():
    from vl import yahoo
    annual = {
        2022: {"_end": "2023-01-31", "eps": 10.0, "shares": 2.5e9},   # pred splitom 10:1, neupravené
        2023: {"_end": "2024-01-31", "eps": 1.2, "shares": 24.9e9},   # už upravené
        2024: {"_end": "2025-01-31", "eps": 2.9, "shares": 24.8e9},
    }
    out = yahoo.fix_splits(annual, [("2024-06-10", 10.0)])
    assert np.isclose(out[2022]["eps"], 1.0) and np.isclose(out[2022]["shares"], 25e9)
    assert out[2023]["eps"] == 1.2                       # upravený rok sa nemení


def test_sec_blocked_stops_requests(monkeypatch, tmp_path):
    from vl import sec as secmod
    monkeypatch.setattr(secmod, "CACHE", tmp_path)
    calls = []

    class R:
        status_code = 403
        def raise_for_status(self):
            raise secmod.requests.HTTPError("403 Forbidden")
        def json(self):
            return {}

    def get(self, url, timeout=30):
        calls.append(url)
        return R()
    monkeypatch.setattr(secmod.requests.Session, "get", get)
    sc = secmod.SecClient("Test Osoba test@example.com")
    assert sc.annual("AAPL") is None
    assert sc.blocked
    n = len(calls)
    assert sc.annual("MSFT") is None and len(calls) == n   # už žiadne ďalšie požiadavky
