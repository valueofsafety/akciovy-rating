"""Test celého reálneho reťazca (universe -> SEC -> Yahoo -> ranky -> report)
s podvrhnutými odpoveďami namiesto internetu. Overuje formáty dát a cache."""
import json
import sys
import zlib
import types
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from vl import metrics, report, sec, universe, util, yahoo  # noqa: E402

TICKERS = [f"T{i:02d}" for i in range(30)] + ["BRK-B"]


class FakeTicker:
    def __init__(self, t):
        self.t = t
        rng = np.random.default_rng(zlib.crc32(t.encode()))
        self.price = float(rng.uniform(20, 300))
        self.info = {"longName": f"{t} Inc.", "sector": ["Tech", "Health", "Energy"][len(t) % 3],
                     "industry": "Ind" + str(len(t) % 4), "marketCap": self.price * 1e9,
                     "currentPrice": self.price, "trailingEps": self.price / 20,
                     "recommendationMean": 2.1, "recommendationKey": "buy", "numberOfAnalystOpinions": 20,
                     "targetMeanPrice": self.price * 1.1, "targetLowPrice": self.price * .8,
                     "targetHighPrice": self.price * 1.4}
        self.earnings_estimate = pd.DataFrame(
            {"avg": [1.0, 1.1, self.price / 18, self.price / 16], "numberOfAnalysts": [10, 10, 12, 12],
             "growth": [.05, .06, .1, .12]}, index=pd.Index(["0q", "+1q", "0y", "+1y"], name="period"))
        self.eps_trend = pd.DataFrame(
            {"current": [1, 1, 2.0, 2.2], "7daysAgo": [1, 1, 2, 2.2], "30daysAgo": [1, 1, 1.95, 2.1],
             "60daysAgo": [1, 1, 1.9, 2.1], "90daysAgo": [1, 1, 1.85, 2.0]},
            index=pd.Index(["0q", "+1q", "0y", "+1y"], name="period"))
        self.growth_estimates = pd.DataFrame({"stockTrend": [.05, .1, .12, None], "indexTrend": [.1, .1, .1, .1]},
                                             index=pd.Index(["0q", "0y", "+1y", "+5y"], name="period"))
        self.earnings_history = pd.DataFrame(
            {"epsActual": [1.1, 1.0, .9, .95], "epsEstimate": [1.0, 1.0, .92, .9],
             "surprisePercent": [.1, 0, -.02, .05]},
            index=pd.to_datetime(["2026-09-30", "2026-06-30", "2026-03-31", "2025-12-31"]))
        cols = pd.to_datetime(["2026-09-30", "2026-06-30", "2026-03-31", "2025-12-31", "2025-09-30"])
        self.quarterly_income_stmt = pd.DataFrame(
            [[5e8, 4.8e8, 4.5e8, 4.6e8, 4.0e8], [5e9] * 5, [1.2, 1.1, 1.0, 1.05, .9]],
            index=["Net Income", "Total Revenue", "Diluted EPS"], columns=cols)
        self.fast_info = types.SimpleNamespace(market_cap=self.price * 1e9)


def fake_download(tickers, period, interval, auto_adjust, actions, group_by, threads, progress):
    idx = pd.date_range(end="2026-11-27", periods=11 * 52, freq="W-FRI")
    data = {}
    for t in tickers:
        rng = np.random.default_rng(zlib.crc32(t.encode()))
        p = 50 * np.exp(np.cumsum(rng.normal(.002, .03, len(idx))))
        div = np.zeros(len(idx)); div[::13] = .2
        spl = np.zeros(len(idx))
        if t == "T01":
            spl[-60] = 10.0
        for k, v in {"Close": p, "Adj Close": p * 1.01, "Dividends": div, "Stock Splits": spl,
                     "Open": p, "High": p, "Low": p, "Volume": p}.items():
            data[(k, t)] = v
    df = pd.DataFrame(data, index=idx)
    df.columns = pd.MultiIndex.from_tuples(df.columns, names=["Price", "Ticker"])
    return df


def fake_companyfacts(cik):
    def f(v, fr, filed):
        return {"val": v, "frame": fr, "filed": filed, "form": "10-K", "fp": "FY"}
    yrs = range(2015, 2026)
    return {"entityName": f"Co {cik}", "facts": {"us-gaap": {
        "Revenues": {"units": {"USD": [f(1e9 * 1.08 ** (y - 2015), f"CY{y}", f"{y + 1}-02-15") for y in yrs]}},
        "NetIncomeLoss": {"units": {"USD": [f(1e8 * 1.1 ** (y - 2015), f"CY{y}", f"{y + 1}-02-15") for y in yrs]}},
        "EarningsPerShareDiluted": {"units": {"USD/shares": [f(1.0 * 1.1 ** (y - 2015), f"CY{y}", f"{y + 1}-02-15") for y in yrs]}},
        "WeightedAverageNumberOfDilutedSharesOutstanding": {"units": {"shares": [f(1e8, f"CY{y}", f"{y + 1}-02-15") for y in yrs]}},
        "StockholdersEquity": {"units": {"USD": [f(5e8, f"CY{y}Q4I", f"{y + 1}-02-15") for y in yrs]}},
        "LongTermDebt": {"units": {"USD": [f(2e8, f"CY{y}Q4I", f"{y + 1}-02-15") for y in yrs]}},
        "OperatingIncomeLoss": {"units": {"USD": [f(1.5e8, f"CY{y}", f"{y + 1}-02-15") for y in yrs]}},
        "GrossProfit": {"units": {"USD": [f(4e8 * 1.08 ** (y - 2015), f"CY{y}", f"{y + 1}-02-15") for y in yrs]}},
        "InterestExpense": {"units": {"USD": [f(1e7, f"CY{y}", f"{y + 1}-02-15") for y in yrs]}},
        "NetCashProvidedByUsedInOperatingActivities": {"units": {"USD": [f(1.6e8, f"CY{y}", f"{y + 1}-02-15") for y in yrs]}},
        "PaymentsToAcquirePropertyPlantAndEquipment": {"units": {"USD": [f(4e7, f"CY{y}", f"{y + 1}-02-15") for y in yrs]}},
        "CashAndCashEquivalentsAtCarryingValue": {"units": {"USD": [f(5e7, f"CY{y}Q4I", f"{y + 1}-02-15") for y in yrs]}},
    }}}


class FakeResp:
    def __init__(self, data, status=200, text=""):
        self._d, self.status_code, self.text = data, status, text

    def json(self):
        return self._d

    def raise_for_status(self):
        pass


def test_full_pipeline(tmp_path, monkeypatch):
    for mod in (util, sec, yahoo, universe):
        monkeypatch.setattr(mod, "CACHE", tmp_path / "cache", raising=False)
    monkeypatch.setattr(report, "OUTPUT", tmp_path / "out")
    monkeypatch.setattr(metrics, "HISTORY", tmp_path / "hist")

    fake_yf = types.SimpleNamespace(download=fake_download, Ticker=FakeTicker)
    monkeypatch.setattr(yahoo, "_yf", lambda: fake_yf)
    monkeypatch.setattr(yahoo.time, "sleep", lambda s: None)
    monkeypatch.setattr(universe.time, "sleep", lambda s: None)

    rows500 = "".join(f"<tr><td>{t.replace('-', '.')}</td><td>{t} Inc.</td><td>Tech</td></tr>" for t in TICKERS[:20] + ["BRK-B"])
    rows500 += "<tr><td>T00X</td><td>T00 Inc. (Class C)</td><td>Tech</td></tr>"  # duplicitná trieda
    rows600 = "".join(f"<tr><td>{t}</td><td>{t} Small</td><td>Energy</td></tr>" for t in TICKERS[20:30])
    html500 = f"<table><tr><th>Symbol</th><th>Security</th><th>GICS Sector</th></tr>{rows500}</table>"
    html600 = f"<table><tr><th>Symbol</th><th>Company</th><th>GICS Sector</th></tr>{rows600}</table>"
    monkeypatch.setattr(universe.requests, "get",
                        lambda url, **k: FakeResp(None, text=html500 if "500" in url else html600))

    tickers_json = {str(i): {"cik_str": 1000 + i, "ticker": t, "title": t} for i, t in enumerate(TICKERS)}

    def sec_get(self, url, timeout=30):
        if url == sec.TICKERS_URL:
            return FakeResp(tickers_json)
        cik = int(url.split("CIK")[1][:10])
        return FakeResp(fake_companyfacts(cik))
    monkeypatch.setattr(sec.requests.Session, "get", sec_get)

    cfg = {"universe": {"large_count": 15, "small_count": 8, "moje": ["T01", "XYZ"], "extra": []}}
    uni = universe.build(cfg)
    tick = [u["ticker"] for u in uni]
    assert "T00X" not in tick                      # duplicitná trieda odstránená
    assert "BRK-B" in tick or len([u for u in uni if u["segment"] == "large"]) == 15
    assert any(u["ticker"] == "XYZ" and u["segment"] == "extra" for u in uni)
    assert sum(u["segment"] == "small" for u in uni) == 8

    tick = [t for t in tick if t != "XYZ"]
    frames = yahoo.download_prices(tick + ["SPY"], 11)
    assert set(frames) == {"Close", "Adj Close", "Dividends", "Stock Splits"}
    spl = yahoo.splits_from_frame(frames["Stock Splits"], "T01")
    assert len(spl) == 1 and spl[0][1] == 10.0

    sc = sec.SecClient("Test Osoba test@example.com", 14)
    annual, cons = {}, {}
    for t in tick:
        s = sc.annual(t, yahoo.splits_from_frame(frames["Stock Splits"], t))
        annual[t] = (s or {}).get("annual", {})
        cons[t] = yahoo.fetch_consensus(t, 0, 6)
    # T01: všetky podania pred splitom 10:1 -> EPS / 10
    assert np.isclose(annual["T01"][2015]["eps"], 0.1)
    # cache round-trip (kľúče rokov ako text)
    s2 = sc.annual("T01", yahoo.splits_from_frame(frames["Stock Splits"], "T01"))
    assert "2015" in s2["annual"]
    c2 = yahoo.fetch_consensus("T02", 0, 6)
    assert c2["estimates"]["+1y"]["avg"] > 0 and len(c2["surprises"]) == 4 and len(c2["quarters"]) == 5

    today = date(2026, 12, 1)
    close, adj, divs = frames["Close"], frames["Adj Close"], frames["Dividends"]
    mets = [metrics.ticker_metrics(t, annual[t], cons[t], close[t], adj[t], divs[t], adj["SPY"], today)
            for t in tick]
    for mm_ in mets:
        mm_["fq"] = metrics.quarter_rows(None, cons[mm_["ticker"]], "USD")
    y0 = mets[0]["years"][2024]
    assert np.isclose(y0["fcf_m"], 120) and np.isclose(y0["nd_m"], 150)
    assert y0["hi_pe"] >= y0["avg_pe"] >= y0["lo_pe"] > 0
    assert np.isclose(y0["gross_margin"], 0.4) and np.isclose(y0["fcf_margin"], 120 / y0["revenue_m"])
    assert len(mets[0]["fq"]) == 5 and mets[0]["fq"][0]["p"]
    m = mets[0]
    assert m["q_yoy"] is not None and m["rev90"] is not None and m["surprise"] is not None
    assert m["proj"] and m["proj"]["price_low"] < m["proj"]["price_high"]
    assert {"fcf", "fcf3", "nd", "g"} <= set(m["dcf"])
    assert np.isclose(m["dcf"]["fcf"], 1.2) and np.isclose(m["dcf"]["fcf3"], 1.2)   # (160 − 40) mil. / 100 mil. akcií
    assert np.isclose(m["dcf"]["nd"], 1.5) and m["dcf"]["g"] is not None             # (200 − 50) mil. / 100 mil.
    df = metrics.rank_all(mets, uni, adj)
    assert df["timeliness"].notna().all() and df["safety"].notna().all()
    metrics.save_history(df, today)
    out = report.build(df, mets, frames, metrics.relative_pe_by_year(mets), metrics.load_history(today),
                       None, False, datetime(2026, 12, 1, 12, 0))
    html = out.read_text(encoding="utf-8")
    payload = html.split('type="application/json">')[1].split("</script>")[0]
    data = json.loads(payload)
    assert len(data["rows"]) == len(tick)
    assert all("fcf" in r and "nd" in r and "g" in r for r in data["rows"])
    assert (tmp_path / "out" / "ranking.csv").exists()
    t0 = data["rows"][0]["t"]
    assert data["details"][t0]["fq"] and "fcf_m" in data["details"][t0]["years"]["2024"]

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    import fund_json  # noqa: E402
    fund_json.main(str(out), str(tmp_path / "fund"))
    files = sorted((tmp_path / "fund").glob("fund-*.json"))
    assert files
    items = {}
    for f in files:
        items.update(json.loads(f.read_text(encoding="utf-8"))["items"])
    assert set(items) == {r["t"] for r in data["rows"]}
    s0 = items[t0]
    assert len(s0["a"]["y"]) == len(s0["a"]["rev"]) and s0["a"]["fcf"][-2] == 120.0
    assert len(s0["m"]) == len(s0["px"]) > 100 and s0["q"]["p"] == sorted(s0["q"]["p"])
    assert s0["pe"]["teps"] and s0["pe"]["med"]
    assert s0["a"]["gm"][-2] == 0.4 and s0["a"]["om"][-2] is not None and len(s0["q"]["nm"]) == len(s0["q"]["p"])
