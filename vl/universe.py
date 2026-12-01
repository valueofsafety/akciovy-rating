"""Zoznam sledovaných firiem: top N z S&P 500 + top M z S&P 600 podľa trhovej kapitalizácie."""
from __future__ import annotations

import time
from io import StringIO

import pandas as pd
import requests

from .util import CACHE, is_fresh, log, read_json, write_json

WIKI_500 = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
WIKI_600 = "https://en.wikipedia.org/wiki/List_of_S%26P_600_companies"
CSV_500 = "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AkciovyRating/1.0"}


def _norm(sym: str) -> str:
    return str(sym).strip().upper().replace(".", "-")


def _wiki_table(url: str) -> pd.DataFrame:
    html = requests.get(url, headers=UA, timeout=30).text
    for t in pd.read_html(StringIO(html)):
        cols = [str(c) for c in t.columns]
        if any(c in ("Symbol", "Ticker symbol", "Ticker") for c in cols):
            return t
    raise RuntimeError(f"Na stránke {url} som nenašiel tabuľku s tickermi")


def _members(url: str, fallback_csv: str | None = None) -> pd.DataFrame:
    try:
        t = _wiki_table(url)
    except Exception as e:  # noqa: BLE001
        if not fallback_csv:
            raise
        log(f"Wikipedia nedostupná ({e}); používam záložný zoznam")
        t = pd.read_csv(fallback_csv)
    sym = next(c for c in t.columns if str(c) in ("Symbol", "Ticker symbol", "Ticker"))
    name = next((c for c in t.columns if str(c) in ("Security", "Company")), sym)
    sector = next((c for c in t.columns if "Sector" in str(c)), None)
    df = pd.DataFrame({
        "ticker": t[sym].map(_norm),
        "name": t[name].astype(str),
        "sector": t[sector].astype(str) if sector is not None else "",
    })
    # odstráň duplicitné triedy akcií (GOOGL/GOOG, FOXA/FOX, NWSA/NWS)
    df["base"] = df["name"].str.replace(r"\s*\(.*?\)", "", regex=True).str.strip()
    return df.drop_duplicates("base").drop(columns="base")


def build(cfg: dict, force: bool = False) -> list[dict]:
    from .yahoo import market_cap

    ucfg = cfg["universe"]
    path = CACHE / "universe.json"
    cached = read_json(path)
    if cached and not force and is_fresh(path, ucfg.get("refresh_days", 30)):
        uni = cached
    else:
        log("Zostavujem zoznam firiem (raz za mesiac, trvá pár minút)…")
        sp500 = _members(WIKI_500, CSV_500)
        try:
            sp600 = _members(WIKI_600)
        except Exception as e:  # noqa: BLE001
            log(f"Zoznam S&P 600 sa nepodarilo stiahnuť ({e}); pokračujem bez small capov")
            sp600 = pd.DataFrame(columns=["ticker", "name", "sector"])
        caps: dict[str, float] = {}
        allt = list(sp500["ticker"]) + list(sp600["ticker"])
        for i, t in enumerate(allt, 1):
            if i % 100 == 0:
                log(f"  kapitalizácia {i}/{len(allt)}")
            caps[t] = market_cap(t) or 0.0
            time.sleep(0.15)
        sp500["mcap"] = sp500["ticker"].map(caps)
        sp600["mcap"] = sp600["ticker"].map(caps)
        large = sp500.sort_values("mcap", ascending=False).head(ucfg["large_count"])
        small = sp600.sort_values("mcap", ascending=False).head(ucfg["small_count"])
        uni = ([{"ticker": r.ticker, "segment": "large", "sector": r.sector} for r in large.itertuples()]
               + [{"ticker": r.ticker, "segment": "small", "sector": r.sector} for r in small.itertuples()])
        write_json(path, uni)

    have = {u["ticker"] for u in uni}
    for t in list(ucfg.get("moje", [])) + list(ucfg.get("extra", [])):
        t = _norm(t)
        if t not in have:
            uni.append({"ticker": t, "segment": "extra", "sector": ""})
            have.add(t)
    moje = {_norm(t) for t in ucfg.get("moje", [])}
    for u in uni:
        u["moje"] = u["ticker"] in moje
    return uni
