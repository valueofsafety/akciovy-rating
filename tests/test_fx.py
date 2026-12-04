"""Meny a európske tickery (hodnoty podľa skutočných odpovedí Yahoo z 2. 12. 2026)."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from vl import fx as fxm  # noqa: E402
from vl import metrics, universe  # noqa: E402


def _fx():
    idx = pd.date_range("2016-01-04", "2026-11-30", freq="W-MON")
    close = pd.DataFrame({"GBPUSD=X": 1.30, "EURUSD=X": 1.10, "NOKUSD=X": 0.10}, index=idx)
    close.loc[close.index.year == 2024, "GBPUSD=X"] = 1.25
    return fxm.FX(close)


def test_major_currency():
    assert fxm.major("GBp") == ("GBP", 0.01)
    assert fxm.major("EUR") == ("EUR", 1.0)


def test_normalize_shell_gbp_pence_with_usd_reports():
    fx = _fx()
    cons = {"info": {"currency": "GBp", "financialCurrency": "USD", "currentPrice": 3813.5,
                     "targetMeanPrice": 4275.557, "trailingEps": 4.3, "trailingPE": 8.868604,
                     "marketCap": 214656401408},
            "estimates": {"+1y": {"avg": 5.94602}}, "quarters": [], "surprises": []}
    annual = {2024: {"eps": 2.6, "net_income": 16094e6, "shares": 6.2e9}, 2025: {"eps": 3.0}}
    c, a, meta = fxm.normalize(cons, annual, fx)
    i = c["info"]
    assert meta["ccy"] == "GBP" and meta["fin_ccy"] == "USD" and meta["minor"] == 0.01
    assert np.isclose(i["currentPrice"], 38.135) and np.isclose(i["targetMeanPrice"], 42.75557)
    assert np.isclose(i["currentPrice"] / i["trailingEps"], 8.868604)          # P/E sedí s Yahoo
    assert np.isclose(i["marketCap"], 214656401408 * 1.30)                    # v USD
    assert np.isclose(c["estimates"]["+1y"]["avg"], 5.94602 / 1.30)          # USD -> GBP
    assert np.isclose(a[2024]["eps"], 2.6 / 1.25)                             # kurz roka 2024
    assert a[2024]["shares"] == 6.2e9                                         # počet akcií sa neprepočítava
    assert cons["info"]["currentPrice"] == 3813.5                             # vstup sa nezmenil


def test_normalize_usd_is_untouched():
    cons = {"info": {"currency": "USD", "financialCurrency": "USD", "currentPrice": 10.0}}
    c, a, meta = fxm.normalize(cons, {2024: {"eps": 1.0}}, _fx())
    assert c is cons and a[2024]["eps"] == 1.0 and meta["ok"]


def test_normalize_unknown_currency_drops_valuation():
    cons = {"info": {"currency": "EUR", "financialCurrency": "JPY", "currentPrice": 10.0},
            "estimates": {"+1y": {"avg": 100.0}}}
    c, a, meta = fxm.normalize(cons, {2024: {"eps": 1.0}}, _fx())
    assert not meta["ok"] and a == {} and c["estimates"] == {}


def test_europe_tickers():
    assert universe._yahoo_eu("SAP", "Xetra", "Germany") == "SAP.DE"
    assert universe._yahoo_eu("ERIC B", "Nasdaq Stockholm", "Sweden") == "ERIC-B.ST"
    assert universe._yahoo_eu("BT.A", "London Stock Exchange", "United Kingdom") == "BT-A.L"
    assert universe._yahoo_eu("RR.", "London Stock Exchange", "United Kingdom") == "RR.L"
    assert universe._yahoo_eu("NOVO B", "Nasdaq Copenhagen", "Denmark") == "NOVO-B.CO"
    assert universe._yahoo_eu("CRH", "New York Stock Exchange", "Ireland") is None
    assert universe._norm("RHM.DE") == "RHM.DE" and universe._norm("ERIC.B.ST") == "ERIC-B.ST"
    assert universe._norm("BRK.B") == "BRK-B"


def test_returns_in_usd_volatility_local():
    idx = pd.date_range("2021-01-04", periods=300, freq="W-MON")
    local = pd.Series(100.0, index=idx)                       # cena v EUR stojí
    usd = local * np.linspace(1.0, 1.2, 300)                  # euro posilnilo o 20 %
    spy = pd.Series(np.linspace(100, 130, 300), index=idx)
    m = metrics.ticker_metrics("X.DE", {}, {"info": {}}, local, local, None, spy, idx[-1].date(), usd)
    assert m["mom_12_1"] > 0                                  # výnos v USD
    assert m["vol"] == 0.0                                    # domáca cena sa nehýbe


def test_events_dates():
    from datetime import date
    from vl import yahoo
    info = {"earningsTimestamp": 1793232000, "earningsTimestampStart": 1801008000, "isEarningsDateEstimate": True,
            "exDividendDate": 1764547200, "dividendDate": 1765411200, "lastDividendValue": 0.26, "currency": "USD"}
    e = yahoo.events(info, date(2026, 12, 4))
    assert e["earn_last"] == "2026-10-29" and e["earn"] == "2027-01-27" and e["earn_est"]
    assert e["exdiv"] == "2025-12-01" and e["divpay"] == "2025-12-11" and e["divlast"] == 0.26
    assert "divlast" not in yahoo.events({"lastDividendValue": 79.5, "currency": "GBp"}, date(2026, 12, 4))
