"""Meny: prevod medzi menou kotácie, menou výkazov a USD.

Yahoo pri európskych akciách mieša meny:
- cena, dividendy a cieľová cena sú v mene kotácie, pri Londýne v pencách (GBp),
- výkazy a odhady EPS analytikov sú v mene výkazov (financialCurrency),
  napr. Shell a AstraZeneca vykazujú v USD, ale obchodujú sa v GBp,
- marketCap a trailingEps sú v hlavnej mene kotácie (GBP, nie GBp).

Všetko, čo súvisí s ocenením (P/E, projekcia, cieľ), sa preto prepočíta do
hlavnej meny kotácie. Výnosy cien (momentum, relatívna sila) sa počítajú v USD,
aby sa americké a európske akcie dali porovnať na rovnakom základe.
"""
from __future__ import annotations

import pandas as pd

from .util import num

# mena -> ticker kurzu na Yahoo (koľko USD stojí 1 jednotka meny)
FX_TICKERS = {c: f"{c}USD=X" for c in ("EUR", "GBP", "CHF", "SEK", "DKK", "NOK", "PLN", "CZK", "HUF")}
# kotácie v drobných jednotkách -> (hlavná mena, násobok)
MINOR = {"GBp": ("GBP", 0.01), "GBX": ("GBP", 0.01), "ZAc": ("ZAR", 0.01), "ILA": ("ILS", 0.01)}
PRICE_KEYS = ("currentPrice", "regularMarketPrice", "targetMeanPrice", "targetMedianPrice",
              "targetHighPrice", "targetLowPrice", "fiftyTwoWeekHigh", "fiftyTwoWeekLow")
MONEY_FIELDS = ("revenue", "gross_profit", "net_income", "op_income", "eps", "interest", "da", "ocf", "capex",
                "equity", "ltd", "cash", "assets", "cur_assets", "cur_liab")


def major(ccy: str | None) -> tuple[str | None, float]:
    """'GBp' -> ('GBP', 0.01); 'EUR' -> ('EUR', 1.0); None -> (None, 1.0)."""
    if not ccy:
        return None, 1.0
    if ccy in MINOR:
        return MINOR[ccy]
    return ccy.upper(), 1.0


def tickers() -> list[str]:
    return list(FX_TICKERS.values())


class FX:
    """Týždenné kurzy voči USD z cien Yahoo (stĺpce EURUSD=X, …)."""

    def __init__(self, close: pd.DataFrame):
        self.s: dict[str, pd.Series] = {}
        for c, t in FX_TICKERS.items():
            if close is not None and t in close.columns:
                s = pd.to_numeric(close[t], errors="coerce").dropna()
                s = s[s > 0]
                if len(s):
                    self.s[c] = s

    def known(self, ccy: str | None) -> bool:
        return ccy == "USD" or ccy in self.s

    def usd_series(self, ccy: str, index: pd.Index) -> pd.Series | None:
        """Kurz USD za 1 jednotku meny zarovnaný na dané dátumy (posledný známy kurz)."""
        if ccy == "USD":
            return pd.Series(1.0, index=index)
        s = self.s.get(ccy)
        if s is None:
            return None
        return s.reindex(s.index.union(index)).sort_index().ffill().reindex(index)

    def usd_now(self, ccy: str | None) -> float | None:
        if ccy == "USD":
            return 1.0
        s = self.s.get(ccy)
        return float(s.iloc[-1]) if s is not None else None

    def usd_year(self, ccy: str | None, year: int) -> float | None:
        if ccy == "USD":
            return 1.0
        s = self.s.get(ccy)
        if s is None:
            return None
        y = s[s.index.year == year]
        if len(y) >= 10:
            return float(y.mean())
        return float(s.iloc[0]) if year < s.index[0].year else (float(s.iloc[-1]) if year > s.index[-1].year else None)

    def rate(self, frm: str | None, to: str | None, year: int | None = None) -> float | None:
        """Koľko jednotiek `to` je 1 jednotka `frm` (aktuálne, alebo priemer roka)."""
        if not frm or not to:
            return None
        if frm == to:
            return 1.0
        a = self.usd_year(frm, year) if year else self.usd_now(frm)
        b = self.usd_year(to, year) if year else self.usd_now(to)
        if not a or not b:
            return None
        return a / b


def normalize(cons: dict, annual: dict, fx: FX) -> tuple[dict, dict, dict]:
    """Prepočíta konsenzus a výkazy jednej akcie do hlavnej meny kotácie.

    Vráti (cons, annual, meta); meta = {"ccy", "fin_ccy", "minor", "ok"}.
    ok=False znamená, že chýba kurz a údaje o ocenení sa nedajú použiť."""
    info = dict((cons or {}).get("info") or {})
    px, k = major(info.get("currency") or "USD")
    fin = (info.get("financialCurrency") or px or "USD").upper()
    meta = {"ccy": px, "fin_ccy": fin, "minor": k, "ok": True}
    if px == "USD" and fin == "USD" and k == 1.0:
        return cons, annual, meta

    cons = dict(cons)
    for key in PRICE_KEYS:                      # GBp -> GBP
        if num(info.get(key)) is not None:
            info[key] = num(info[key]) * k
    price = num(info.get("currentPrice")) or num(info.get("regularMarketPrice"))
    pe = num(info.get("trailingPE"))
    if price and pe and pe > 0:                 # trailingEps zosúladený s cenou (ako počíta Yahoo P/E)
        info["trailingEps"] = price / pe
    mcap = num(info.get("marketCap"))
    usd = fx.usd_now(px)
    info["marketCap"] = mcap * usd if (mcap is not None and usd) else None
    cons["info"] = info

    r_now = fx.rate(fin, px)
    if r_now is None:
        meta["ok"] = False
        cons["estimates"] = {}
        return cons, {}, meta
    if r_now != 1.0:
        est = {}
        for per, row in (cons.get("estimates") or {}).items():
            row = dict(row)
            for f in ("avg", "low", "high", "yearAgoEps"):
                if num(row.get(f)) is not None:
                    row[f] = num(row[f]) * r_now
            est[per] = row
        cons["estimates"] = est
        cons["quarters"] = [{**q, **{f: (num(q.get(f)) * r_now if num(q.get(f)) is not None else None)
                                     for f in ("revenue", "net_income", "eps", "gross_profit", "op_income")}}
                            for q in (cons.get("quarters") or [])]
        cons["surprises"] = [{**s, "actual": num(s.get("actual")) * r_now, "estimate": num(s.get("estimate")) * r_now}
                             for s in (cons.get("surprises") or [])
                             if num(s.get("actual")) is not None and num(s.get("estimate")) is not None]

    conv = {}
    for y, row in (annual or {}).items():
        r = fx.rate(fin, px, int(y))
        if r is None:
            continue
        nr = dict(row)
        for f in MONEY_FIELDS:
            if num(nr.get(f)) is not None:
                nr[f] = num(nr[f]) * r
        conv[y] = nr
    return cons, conv, meta
