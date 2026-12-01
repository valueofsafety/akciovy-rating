"""Ceny a verejný konsenzus analytikov z Yahoo Finance (cez knižnicu yfinance)."""
from __future__ import annotations

import time

import pandas as pd

from .util import CACHE, is_fresh, log, num, read_json, retry, write_json

INFO_KEYS = [
    "longName", "shortName", "sector", "industry", "marketCap", "currentPrice",
    "regularMarketPrice", "trailingEps", "forwardEps", "recommendationMean",
    "recommendationKey", "numberOfAnalystOpinions", "targetMeanPrice",
    "targetMedianPrice", "targetHighPrice", "targetLowPrice", "beta",
    "fiftyTwoWeekHigh", "fiftyTwoWeekLow", "currency", "financialCurrency", "quoteType",
]

PRICE_FILES = {"Close": "close", "Adj Close": "adj", "Dividends": "dividends", "Stock Splits": "splits"}


def _yf():
    import yfinance as yf  # import až tu, aby demo bežalo aj bez yfinance
    return yf


# ---------------------------------------------------------------- ceny
def download_prices(tickers: list[str], years: int, max_age_days: float = 1.0) -> dict[str, pd.DataFrame]:
    """Týždenné ceny (Close = upravené o splity, Adj Close = aj o dividendy), dividendy, splity."""
    paths = {k: CACHE / "prices" / f"{v}.csv" for k, v in PRICE_FILES.items()}
    if all(is_fresh(p, max_age_days) for p in paths.values()):
        frames = {k: pd.read_csv(p, index_col=0, parse_dates=True) for k, p in paths.items()}
        if set(tickers) <= set(frames["Close"].columns):
            return frames
    yf = _yf()
    parts: dict[str, list[pd.DataFrame]] = {k: [] for k in PRICE_FILES}
    chunk = 80
    for i in range(0, len(tickers), chunk):
        batch = tickers[i:i + chunk]
        log(f"Ceny: {i + 1}–{i + len(batch)} z {len(tickers)}")
        df = retry(lambda: yf.download(batch, period=f"{years}y", interval="1wk", auto_adjust=False,
                                       actions=True, group_by="column", threads=True, progress=False),
                   "ceny")
        if df is None or df.empty:
            log("  Yahoo nevrátil žiadne ceny pre túto dávku (možné obmedzenie požiadaviek)")
            continue
        for k in PRICE_FILES:
            if k in df.columns.get_level_values(0):
                sub = df[k]
                if isinstance(sub, pd.Series):
                    sub = sub.to_frame(batch[0])
                parts[k].append(sub)
        time.sleep(2)
    frames = {}
    for k, lst in parts.items():
        f = pd.concat(lst, axis=1) if lst else pd.DataFrame()
        f = f.loc[:, ~f.columns.duplicated()]
        f.index = pd.to_datetime(f.index).tz_localize(None) if getattr(f.index, "tz", None) else pd.to_datetime(f.index)
        frames[k] = f.sort_index()
        paths[k].parent.mkdir(parents=True, exist_ok=True)
        frames[k].to_csv(paths[k])
    return frames


def splits_from_frame(splits: pd.DataFrame, ticker: str) -> list[tuple[str, float]]:
    if splits is None or ticker not in splits.columns:
        return []
    s = splits[ticker].dropna()
    s = s[s > 0]
    return [(d.strftime("%Y-%m-%d"), float(r)) for d, r in s.items() if abs(r - 1.0) > 1e-9]


# ---------------------------------------------------------------- konsenzus
def _df_to_periods(df) -> dict:
    if df is None or not isinstance(df, pd.DataFrame) or df.empty:
        return {}
    out = {}
    for period, row in df.iterrows():
        out[str(period)] = {str(k): num(v) for k, v in row.items() if num(v) is not None}
    return out


def fetch_consensus(ticker: str, pause: float, max_age_days: float) -> dict:
    """Konsenzus, odhady EPS, revízie, prekvapenia a posledné kvartály – s cache."""
    path = CACHE / "yahoo" / f"{ticker}.json"
    cached = read_json(path)
    if cached is not None and is_fresh(path, max_age_days):
        return cached
    yf = _yf()
    tk = yf.Ticker(ticker)
    out: dict = {"ticker": ticker}

    def safe(name, fn):
        try:
            return retry(fn, f"{ticker} {name}")
        except Exception as e:  # noqa: BLE001
            log(f"  {ticker}: {name} nedostupné ({str(e)[:80]})")
            return None

    info = safe("info", lambda: tk.info) or {}
    out["info"] = {k: info.get(k) for k in INFO_KEYS if info.get(k) is not None}
    out["estimates"] = _df_to_periods(safe("odhady", lambda: tk.earnings_estimate))
    out["eps_trend"] = _df_to_periods(safe("revízie", lambda: tk.eps_trend))
    out["growth"] = _df_to_periods(safe("rast", lambda: tk.growth_estimates))

    hist = safe("prekvapenia", lambda: tk.earnings_history)
    sur = []
    if isinstance(hist, pd.DataFrame) and not hist.empty:
        for d, row in hist.iterrows():
            a, e = num(row.get("epsActual")), num(row.get("epsEstimate"))
            if a is not None and e is not None:
                sur.append({"date": pd.Timestamp(d).strftime("%Y-%m-%d"), "actual": a, "estimate": e})
    out["surprises"] = sorted(sur, key=lambda r: r["date"], reverse=True)

    q = safe("kvartály", lambda: tk.quarterly_income_stmt)
    quarters = []
    if isinstance(q, pd.DataFrame) and not q.empty:
        def row(*names):
            for n in names:
                if n in q.index:
                    return q.loc[n]
            return None
        ni = row("Net Income Common Stockholders", "Net Income")
        rev = row("Total Revenue", "Operating Revenue")
        eps = row("Diluted EPS", "Basic EPS")
        for col in q.columns:
            quarters.append({
                "date": pd.Timestamp(col).strftime("%Y-%m-%d"),
                "net_income": num(ni[col]) if ni is not None else None,
                "revenue": num(rev[col]) if rev is not None else None,
                "eps": num(eps[col]) if eps is not None else None,
            })
    out["quarters"] = sorted(quarters, key=lambda r: r["date"], reverse=True)

    if out["info"]:                 # neúspešné stiahnutie neukladaj, nech sa nabudúce skúsi znova
        write_json(path, out)
    elif cached is not None:
        out = cached
    time.sleep(pause)
    return out


def market_cap(ticker: str) -> float | None:
    yf = _yf()
    try:
        fi = yf.Ticker(ticker).fast_info
        return num(getattr(fi, "market_cap", None) or fi["marketCap"])
    except Exception:  # noqa: BLE001
        return None
