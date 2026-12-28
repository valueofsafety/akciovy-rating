"""Ceny a verejný konsenzus analytikov z Yahoo Finance (cez knižnicu yfinance)."""
from __future__ import annotations

import time

import numpy as np
import pandas as pd

from .util import CACHE, is_fresh, log, num, read_json, retry, write_json

INFO_KEYS = [
    "longName", "shortName", "sector", "industry", "marketCap", "currentPrice",
    "regularMarketPrice", "trailingEps", "forwardEps", "recommendationMean",
    "recommendationKey", "numberOfAnalystOpinions", "targetMeanPrice",
    "targetMedianPrice", "targetHighPrice", "targetLowPrice", "beta",
    "fiftyTwoWeekHigh", "fiftyTwoWeekLow", "currency", "financialCurrency", "quoteType",
    "trailingPE", "country", "exchange",
    # marže za posledných 12 mesiacov (Yahoo), tržby a voľný cash flow za 12 mesiacov
    "grossMargins", "operatingMargins", "profitMargins", "totalRevenue", "freeCashflow",
    # kalendár: výsledky a dividendy (unix čas v sekundách)
    "earningsTimestamp", "earningsTimestampStart", "earningsTimestampEnd", "earningsCallTimestampStart",
    "isEarningsDateEstimate", "exDividendDate", "dividendDate", "lastDividendValue", "lastDividendDate",
]

# Po vyčerpaní časového limitu behu (FETCH_BUDGET_MIN) sa už nesťahuje nič nové,
# použijú sa len dáta z cache (aj staršie). Nastavuje run.py.
OFFLINE = False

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
    # staršia cache bez dátumov do kalendára sa raz stiahne znova
    complete = cached is not None and (cached.get("v_events") or not cached.get("info"))
    if cached is not None and (OFFLINE or (complete and is_fresh(path, max_age_days))):
        return cached
    if OFFLINE:
        return {}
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
    out["v_events"] = 1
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
        gp = row("Gross Profit")
        op = row("Operating Income")
        for col in q.columns:
            quarters.append({
                "date": pd.Timestamp(col).strftime("%Y-%m-%d"),
                "net_income": num(ni[col]) if ni is not None else None,
                "revenue": num(rev[col]) if rev is not None else None,
                "eps": num(eps[col]) if eps is not None else None,
                "gross_profit": num(gp[col]) if gp is not None else None,
                "op_income": num(op[col]) if op is not None else None,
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


def fx_now() -> dict[str, float]:
    """Aktuálne kurzy: koľko USD stojí 1 jednotka meny (EUR, GBP, …)."""
    from .fx import FX_TICKERS
    yf = _yf()
    out = {"USD": 1.0}
    try:
        df = retry(lambda: yf.download(list(FX_TICKERS.values()), period="1mo", interval="1d",
                                       progress=False, auto_adjust=False), "kurzy")
        close = df["Close"]
        for c, t in FX_TICKERS.items():
            if t in close.columns and close[t].dropna().size:
                out[c] = float(close[t].dropna().iloc[-1])
    except Exception as e:  # noqa: BLE001
        log(f"Kurzy mien sa nepodarilo stiahnuť ({str(e)[:80]})")
    return out


def market_cap_usd(ticker: str, rates: dict[str, float]) -> float | None:
    """Trhová kapitalizácia v USD (fast_info je v mene kotácie, pri Londýne v pencách)."""
    from .fx import major
    yf = _yf()
    try:
        fi = yf.Ticker(ticker).fast_info
        cap = num(getattr(fi, "market_cap", None))
        ccy, k = major(getattr(fi, "currency", None) or "USD")
    except Exception:  # noqa: BLE001
        return None
    r = rates.get(ccy or "USD")
    return cap * k * r if (cap and r) else None


# ---------------------------------------------------------------- ročné výkazy (záloha, keď SEC nie je dostupné)
# pole -> (výkaz, [kľúče Yahoo v poradí priority])
STMT_MAP = {
    "revenue": ("inc", ["TotalRevenue", "OperatingRevenue"]),
    "gross_profit": ("inc", ["GrossProfit"]),
    "net_income": ("inc", ["NetIncomeCommonStockholders", "NetIncome"]),
    "op_income": ("inc", ["OperatingIncome"]),
    "eps": ("inc", ["DilutedEPS", "BasicEPS"]),
    "shares": ("inc", ["DilutedAverageShares", "BasicAverageShares"]),
    "interest": ("inc", ["InterestExpense"]),
    "da": ("cf", ["DepreciationAndAmortization", "DepreciationAmortizationDepletion"]),
    "ocf": ("cf", ["OperatingCashFlow"]),
    "capex": ("cf", ["CapitalExpenditure"]),
    "equity": ("bal", ["StockholdersEquity"]),
    "ltd": ("bal", ["LongTermDebt"]),
    "cash": ("bal", ["CashAndCashEquivalents"]),
    "assets": ("bal", ["TotalAssets"]),
    "cur_assets": ("bal", ["CurrentAssets"]),
    "cur_liab": ("bal", ["CurrentLiabilities"]),
}


def fiscal_to_calendar(ts) -> int:
    """Fiškálny rok -> kalendárny (ako SEC): rok končiaci v januári 2024 je 2023."""
    ts = pd.Timestamp(ts)
    return ts.year if ts.month >= 6 else ts.year - 1


def statements_to_annual(inc, bal, cf) -> dict[int, dict]:
    frames = {"inc": inc, "bal": bal, "cf": cf}
    out: dict[int, dict] = {}
    for field, (src, keys) in STMT_MAP.items():
        df = frames.get(src)
        if not isinstance(df, pd.DataFrame) or df.empty:
            continue
        for key in keys:
            if key not in df.index:
                continue
            for col, val in df.loc[key].items():
                v = num(val)
                if v is None:
                    continue
                y = fiscal_to_calendar(col)
                row = out.setdefault(y, {"_end": pd.Timestamp(col).strftime("%Y-%m-%d")})
                if field not in row:
                    row[field] = abs(v) if field == "capex" else v
    # európske firmy často nemajú v Yahoo priemerný počet akcií ani EPS -> počet akcií zo súvahy (koniec roka)
    if isinstance(bal, pd.DataFrame):
        for key in ("OrdinarySharesNumber", "ShareIssued"):
            if key not in bal.index:
                continue
            for col, val in bal.loc[key].items():
                y, v = fiscal_to_calendar(col), num(val)
                if v and y in out and not out[y].get("shares"):
                    out[y]["shares"] = v
    if isinstance(inc, pd.DataFrame) and "ReconciledDepreciation" in inc.index:
        for col, val in inc.loc["ReconciledDepreciation"].items():
            y, v = fiscal_to_calendar(col), num(val)
            if v is not None and y in out and "da" not in out[y]:
                out[y]["da"] = v
    for row in out.values():
        if row.get("eps") is None and row.get("net_income") is not None and row.get("shares"):
            row["eps"] = row["net_income"] / row["shares"]
    return dict(sorted(out.items()))


def fix_splits(annual: dict[int, dict], splits: list[tuple[str, float]]) -> dict[int, dict]:
    """Ak Yahoo uvádza staršie roky pred splitom, prepočíta EPS a počet akcií.

    Rozhoduje počet akcií: ten sa medzi rokmi bežne nemení o násobky,
    takže ak je bližšie k poslednému roku až po vynásobení pomerom splitu,
    hodnoty ešte neboli upravené."""
    if not splits or not annual:
        return annual

    def factor(end: str) -> float:
        f = 1.0
        for d, r in splits:
            if r and r > 0 and d > end:
                f *= r
        return f

    latest = [r.get("shares") for y, r in sorted(annual.items()) if r.get("shares") and factor(r.get("_end", "")) == 1.0]
    if not latest:
        return annual
    ref = latest[-1]
    for r in annual.values():
        f = factor(r.get("_end", ""))
        sh = r.get("shares")
        if f == 1.0 or not sh:
            continue
        if abs(np.log(sh * f / ref)) < abs(np.log(sh / ref)):
            r["shares"] = sh * f
            if r.get("eps") is not None:
                r["eps"] = r["eps"] / f
    return annual


def fetch_statements(ticker: str, pause: float, max_age_days: float) -> dict[int, dict]:
    path = CACHE / "yahoo_fin" / f"{ticker}.json"
    cached = read_json(path)
    # výkazy bez tržieb (neúplná odpoveď Yahoo) skúsime stiahnuť znova už po dni, nie až po max_age_days
    has_rev = bool(cached) and any((v or {}).get("revenue") is not None for v in cached.values())
    if cached is not None and (OFFLINE or (is_fresh(path, max_age_days) and (has_rev or is_fresh(path, 1)))):
        return {int(k): v for k, v in cached.items()}
    if OFFLINE:
        return {int(k): v for k, v in cached.items()} if cached else {}
    yf = _yf()
    tk = yf.Ticker(ticker)

    def safe(name, fn):
        try:
            return retry(fn, f"{ticker} {name}")
        except Exception as e:  # noqa: BLE001
            log(f"  {ticker}: {name} nedostupné ({str(e)[:80]})")
            return None

    inc = safe("výsledovka", lambda: tk.get_income_stmt(pretty=False))
    bal = safe("súvaha", lambda: tk.get_balance_sheet(pretty=False))
    cf = safe("cash flow", lambda: tk.get_cash_flow(pretty=False))
    annual = statements_to_annual(inc, bal, cf)
    has_income = any(r.get("net_income") is not None for r in annual.values())
    if annual and has_income:
        write_json(path, annual)
    elif cached is not None:          # neúplná odpoveď (napr. pribrzdenie Yahoo) -> radšej staršie úplné dáta
        annual = {int(k): v for k, v in cached.items()}
    elif annual:
        log(f"  {ticker}: výsledovka chýba, ukladám len dočasne")
    time.sleep(pause)
    return annual


def events(info: dict, today) -> dict:
    """Najbližšie a posledné výsledky, ex-dividend a výplata dividendy z polí Yahoo (dátumy ISO)."""
    from datetime import datetime, timezone

    def day(ts):
        v = num(ts)
        return datetime.fromtimestamp(v, tz=timezone.utc).date() if v and v > 0 else None

    out: dict = {}
    earn = [day(info.get(k)) for k in ("earningsTimestamp", "earningsTimestampStart", "earningsCallTimestampStart")]
    fut = sorted(x for x in earn if x and x >= today)
    past = sorted(x for x in earn if x and x < today)
    if fut:
        out["earn"] = fut[0].isoformat()
        if info.get("isEarningsDateEstimate"):
            out["earn_est"] = True
    if past:
        out["earn_last"] = past[-1].isoformat()
    for key, name in (("exDividendDate", "exdiv"), ("dividendDate", "divpay")):
        d = day(info.get(key))
        if d:
            out[name] = d.isoformat()
    last = num(info.get("lastDividendValue"))
    if last and last > 0 and (info.get("currency") or "USD") not in ("GBp", "GBX", "ZAc", "ILA"):
        out["divlast"] = last                 # v mene kotácie; pri pencách sa radšej neuvádza
    return out
