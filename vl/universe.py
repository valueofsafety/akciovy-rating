"""Zoznam sledovaných firiem podľa trhovej kapitalizácie (v USD):
top N z S&P 500, top M z S&P 600 (americké small capy) a top E zo STOXX Europe 600."""
from __future__ import annotations

import re
import time
from io import StringIO

import pandas as pd
import requests

from .util import CACHE, is_fresh, log, read_json, write_json

WIKI_500 = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
WIKI_600 = "https://en.wikipedia.org/wiki/List_of_S%26P_600_companies"
CSV_500 = "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"
WIKI_STOXX600 = "https://en.wikipedia.org/wiki/STOXX_Europe_600"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AkciovyRating/1.0"}


# Yahoo prípony európskych búrz
EU_SUFFIXES = (".L", ".DE", ".PA", ".AS", ".SW", ".MI", ".MC", ".ST", ".CO", ".HE", ".OL", ".BR",
               ".LS", ".IR", ".VI", ".WA", ".AT", ".PR", ".F")
# hlavná burza zo STOXX 600 (podreťazec) -> prípona; poradie je dôležité
LISTING_SUFFIX = [
    ("london", ".L"), ("xetra", ".DE"), ("frankfurt", ".DE"), ("deutsche b", ".DE"), ("paris", ".PA"),
    ("amsterdam", ".AS"), ("six", ".SW"), ("swiss", ".SW"), ("zurich", ".SW"), ("italiana", ".MI"),
    ("milan", ".MI"), ("madrid", ".MC"), ("bme", ".MC"), ("spanish", ".MC"), ("stockholm", ".ST"),
    ("copenhagen", ".CO"), ("helsinki", ".HE"), ("oslo", ".OL"), ("brussels", ".BR"), ("lisbon", ".LS"),
    ("dublin", ".IR"), ("irish", ".IR"), ("vienna", ".VI"), ("wiener", ".VI"), ("warsaw", ".WA"),
    ("athens", ".AT"), ("prague", ".PR"),
]
COUNTRY_SUFFIX = {
    "united kingdom": ".L", "germany": ".DE", "france": ".PA", "netherlands": ".AS", "switzerland": ".SW",
    "italy": ".MI", "spain": ".MC", "sweden": ".ST", "denmark": ".CO", "finland": ".HE", "norway": ".OL",
    "belgium": ".BR", "portugal": ".LS", "ireland": ".IR", "austria": ".VI", "poland": ".WA", "greece": ".AT",
    "luxembourg": ".AS",
}


def _norm(sym: str) -> str:
    """Americký ticker: BRK.B -> BRK-B. Európsky si ponechá príponu burzy: ERIC.B.ST -> ERIC-B.ST."""
    s = str(sym).strip().upper()
    for suf in EU_SUFFIXES:
        if s.endswith(suf.upper()) and len(s) > len(suf):
            return s[:-len(suf)].replace(".", "-").replace(" ", "-") + suf
    return s.replace(".", "-")


def _yahoo_eu(ticker: str, listing: str, country: str) -> str | None:
    """Ticker zo STOXX 600 + hlavná burza -> symbol na Yahoo (SAP + Xetra -> SAP.DE)."""
    t = re.sub(r"\[.*?\]", "", str(ticker)).strip().upper().rstrip(".")
    if not t or t == "NAN":
        return None
    lst = str(listing).lower()
    if "new york" in lst or "nyse" in lst or lst.strip() == "nasdaq":
        return None                      # primárne kótované v USA – patrí do amerického zoznamu
    suf = next((v for k, v in LISTING_SUFFIX if k in lst), None) or COUNTRY_SUFFIX.get(str(country).strip().lower())
    if not suf:
        return None
    return re.sub(r"[\s.]+", "-", t) + suf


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


def _europe_members() -> pd.DataFrame:
    html = requests.get(WIKI_STOXX600, headers=UA, timeout=30).text
    t = next((x for x in pd.read_html(StringIO(html))
              if {"Company", "Ticker", "Main listing"} <= {str(c) for c in x.columns} and len(x) >= 300), None)
    if t is None:
        raise RuntimeError("Na stránke STOXX Europe 600 som nenašiel tabuľku firiem")
    rows = []
    for r in t.itertuples(index=False):
        d = dict(zip([str(c) for c in t.columns], r))
        y = _yahoo_eu(d.get("Ticker"), d.get("Main listing", ""), d.get("Country", ""))
        if y:
            rows.append({"ticker": y, "name": str(d.get("Company")), "sector": str(d.get("Supersector", "")),
                         "country": str(d.get("Country", ""))})
    df = pd.DataFrame(rows)
    # rovnaká firma s viacerými triedami akcií (A/B) -> nechaj prvú
    df["base"] = df["name"].str.lower().str.replace(r"\s*\(.*?\)|\s+(class|ser\.?|series)?\s*[ab]$", "", regex=True).str.strip()
    return df.drop_duplicates("base").drop_duplicates("ticker").drop(columns="base")


def _counts(uni: list[dict]) -> dict[str, int]:
    out: dict[str, int] = {}
    for u in uni:
        out[u["segment"]] = out.get(u["segment"], 0) + 1
    return out


def build(cfg: dict, force: bool = False) -> list[dict]:
    from .yahoo import fx_now, market_cap_usd

    ucfg = cfg["universe"]
    path = CACHE / "universe.json"
    cached = read_json(path)
    want = {"large": ucfg["large_count"], "small": ucfg["small_count"], "europe": ucfg.get("europe_count", 0)}
    # zmena počtov v config.toml -> zoznam treba zostaviť znova
    stale = bool(cached) and any(n > 0 and abs(_counts(cached).get(k, 0) - n) > n * 0.1 for k, n in want.items())
    if cached and not force and not stale and is_fresh(path, ucfg.get("refresh_days", 30)):
        uni = [u for u in cached if u.get("segment") != "extra"]
    else:
        log("Zostavujem zoznam firiem (raz za mesiac, trvá pár minút)…")
        sp500 = _members(WIKI_500, CSV_500)
        try:
            sp600 = _members(WIKI_600)
        except Exception as e:  # noqa: BLE001
            log(f"Zoznam S&P 600 sa nepodarilo stiahnuť ({e}); pokračujem bez small capov")
            sp600 = pd.DataFrame(columns=["ticker", "name", "sector"])
        eu = pd.DataFrame(columns=["ticker", "name", "sector", "country"])
        if want["europe"]:
            try:
                eu = _europe_members()
                log(f"STOXX Europe 600: {len(eu)} firiem s tickerom na Yahoo")
            except Exception as e:  # noqa: BLE001
                log(f"Zoznam STOXX Europe 600 sa nepodarilo stiahnuť ({e}); pokračujem bez Európy")
        rates = fx_now()
        caps: dict[str, float] = {}
        allt = list(sp500["ticker"]) + list(sp600["ticker"]) + list(eu["ticker"])
        for i, t in enumerate(allt, 1):
            if i % 100 == 0:
                log(f"  kapitalizácia {i}/{len(allt)}")
            caps[t] = market_cap_usd(t, rates) or 0.0
            time.sleep(0.15)
        # „Euronext“ bez mesta: ak Yahoo ticker nepozná, skús ostatné burzy Euronextu
        alt = (".PA", ".AS", ".BR", ".LS", ".IR")
        for j, t in enumerate(list(eu["ticker"])):
            base, dot, suf = t.rpartition(".")
            if caps.get(t) or "." + suf not in alt:
                continue
            for a in alt:
                if a != "." + suf:
                    c = market_cap_usd(base + a, rates)
                    if c:
                        eu.iloc[j, eu.columns.get_loc("ticker")] = base + a
                        caps[base + a] = c
                        break
        for df in (sp500, sp600, eu):
            df["mcap"] = df["ticker"].map(caps).fillna(0.0)
        missing = [t for t in eu["ticker"] if not caps.get(t)]
        if missing:
            log(f"  Európa: Yahoo nepozná {len(missing)} tickerov: {', '.join(missing[:40])}")
        large = sp500.sort_values("mcap", ascending=False).head(want["large"])
        small = sp600.sort_values("mcap", ascending=False).head(want["small"])
        europe = eu[eu["mcap"] > 0].sort_values("mcap", ascending=False).head(want["europe"])
        uni = ([{"ticker": r.ticker, "segment": "large", "sector": r.sector} for r in large.itertuples()]
               + [{"ticker": r.ticker, "segment": "small", "sector": r.sector} for r in small.itertuples()]
               + [{"ticker": r.ticker, "segment": "europe", "sector": r.sector, "country": r.country}
                  for r in europe.itertuples()])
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
