"""Výkazy zo SEC EDGAR (companyfacts API) – 10+ rokov ročných čísel.

Každý fakt v companyfacts, ktorý SEC priradil ku kalendárnemu obdobiu,
má atribút "frame" (napr. "CY2023" pre ročný tok, "CY2023Q4I" pre stav
ku koncu roka). SEC pre každý frame vyberie posledné podanie, takže
duplicity medzi 10-K podaniami sú vyriešené.

Úprava o splity: staršie výkazy uvádzajú počet akcií a EPS pred splitom.
Hodnotu upravíme o všetky splity, ktoré nastali PO dátume podania (filed).
Podania po splite už bývajú spätne prepočítané.
"""
from __future__ import annotations

import re
import time
from datetime import date, timedelta
from typing import Iterable

import requests

from .util import CACHE, is_fresh, log, read_json, write_json

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"

USD = ("USD",)
PER_SHARE = ("USD/shares",)
SHARES = ("shares",)

# pole -> (druh, jednotky, [(taxonómia, koncept), ...]) ; prvý nájdený koncept pre daný rok vyhráva
CONCEPTS: dict[str, tuple[str, tuple[str, ...], list[tuple[str, str]]]] = {
    "revenue": ("duration", USD, [
        ("us-gaap", "Revenues"),
        ("us-gaap", "RevenueFromContractWithCustomerExcludingAssessedTax"),
        ("us-gaap", "RevenueFromContractWithCustomerIncludingAssessedTax"),
        ("us-gaap", "SalesRevenueNet"),
        ("us-gaap", "SalesRevenueGoodsNet"),
        ("us-gaap", "RevenuesNetOfInterestExpense"),
        ("ifrs-full", "Revenue"),
        ("ifrs-full", "RevenueFromContractsWithCustomers"),
    ]),
    "net_income": ("duration", USD, [
        ("us-gaap", "NetIncomeLoss"),
        ("us-gaap", "NetIncomeLossAvailableToCommonStockholdersBasic"),
        ("us-gaap", "ProfitLoss"),
        ("ifrs-full", "ProfitLossAttributableToOwnersOfParent"),
        ("ifrs-full", "ProfitLoss"),
    ]),
    "gross_profit": ("duration", USD, [
        ("us-gaap", "GrossProfit"),
        ("ifrs-full", "GrossProfit"),
    ]),
    "op_income": ("duration", USD, [
        ("us-gaap", "OperatingIncomeLoss"),
        ("ifrs-full", "ProfitLossFromOperatingActivities"),
    ]),
    "da": ("duration", USD, [
        ("us-gaap", "DepreciationDepletionAndAmortization"),
        ("us-gaap", "DepreciationAmortizationAndAccretionNet"),
        ("us-gaap", "DepreciationAndAmortization"),
        ("us-gaap", "Depreciation"),
        ("ifrs-full", "DepreciationAndAmortisationExpense"),
    ]),
    "ocf": ("duration", USD, [
        ("us-gaap", "NetCashProvidedByUsedInOperatingActivities"),
        ("us-gaap", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"),
        ("ifrs-full", "CashFlowsFromUsedInOperatingActivities"),
    ]),
    "capex": ("duration", USD, [
        ("us-gaap", "PaymentsToAcquirePropertyPlantAndEquipment"),
        ("us-gaap", "PaymentsToAcquireProductiveAssets"),
        ("ifrs-full", "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"),
    ]),
    "interest": ("duration", USD, [
        ("us-gaap", "InterestExpense"),
        ("us-gaap", "InterestExpenseNonoperating"),
        ("us-gaap", "InterestExpenseDebt"),
        ("us-gaap", "InterestPaidNet"),
        ("ifrs-full", "InterestExpense"),
    ]),
    "eps": ("duration", PER_SHARE, [
        ("us-gaap", "EarningsPerShareDiluted"),
        ("us-gaap", "EarningsPerShareBasicAndDiluted"),
        ("us-gaap", "EarningsPerShareBasic"),
        ("ifrs-full", "DilutedEarningsLossPerShare"),
        ("ifrs-full", "BasicEarningsLossPerShare"),
    ]),
    "shares": ("duration", SHARES, [
        ("us-gaap", "WeightedAverageNumberOfDilutedSharesOutstanding"),
        ("us-gaap", "WeightedAverageNumberOfShareOutstandingBasicAndDiluted"),
        ("us-gaap", "WeightedAverageNumberOfSharesOutstandingBasic"),
        ("ifrs-full", "AdjustedWeightedAverageShares"),
        ("ifrs-full", "WeightedAverageShares"),
    ]),
    "equity": ("instant", USD, [
        ("us-gaap", "StockholdersEquity"),
        ("us-gaap", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"),
        ("ifrs-full", "EquityAttributableToOwnersOfParent"),
        ("ifrs-full", "Equity"),
    ]),
    "ltd": ("instant", USD, [
        ("us-gaap", "LongTermDebtNoncurrent"),
        ("us-gaap", "LongTermDebt"),
        ("us-gaap", "LongTermDebtAndCapitalLeaseObligations"),
        ("us-gaap", "LongTermDebtAndCapitalLeaseObligationsNoncurrent"),
        ("ifrs-full", "NoncurrentPortionOfNoncurrentBorrowings"),
        ("ifrs-full", "LongtermBorrowings"),
    ]),
    "cash": ("instant", USD, [
        ("us-gaap", "CashAndCashEquivalentsAtCarryingValue"),
        ("us-gaap", "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"),
        ("us-gaap", "Cash"),
        ("ifrs-full", "CashAndCashEquivalents"),
    ]),
    "assets": ("instant", USD, [
        ("us-gaap", "Assets"),
        ("ifrs-full", "Assets"),
    ]),
    "cur_assets": ("instant", USD, [
        ("us-gaap", "AssetsCurrent"),
        ("ifrs-full", "CurrentAssets"),
    ]),
    "cur_liab": ("instant", USD, [
        ("us-gaap", "LiabilitiesCurrent"),
        ("ifrs-full", "CurrentLiabilities"),
    ]),
}

_DUR = re.compile(r"^CY(\d{4})$")
_INST = re.compile(r"^CY(\d{4})Q4I$")


def extract_series(facts: dict, kind: str, units: Iterable[str],
                   concepts: list[tuple[str, str]]) -> dict[int, tuple[float, str]]:
    """Vráti {rok: (hodnota, dátum_podania)} – prvý koncept v zozname má prednosť."""
    pat = _DUR if kind == "duration" else _INST
    out: dict[int, tuple[float, str]] = {}
    for tax, concept in concepts:
        node = facts.get(tax, {}).get(concept)
        if not node:
            continue
        for unit, arr in node.get("units", {}).items():
            if unit not in units:
                continue
            for f in arr:
                m = pat.match(f.get("frame") or "")
                if not m:
                    continue
                y = int(m.group(1))
                if y in out:
                    continue
                try:
                    out[y] = (float(f["val"]), str(f.get("filed", "")))
                except (KeyError, TypeError, ValueError):
                    continue
    return out


def split_factor(splits: list[tuple[str, float]], filed: str) -> float:
    """Súčin pomerov všetkých splitov, ktoré nastali po dátume podania."""
    f = 1.0
    for d, ratio in splits:
        if ratio and ratio > 0 and d > filed:
            f *= ratio
    return f


def build_annual(companyfacts: dict, splits: list[tuple[str, float]] | None = None) -> dict[int, dict]:
    """Z celého companyfacts JSON vytvorí {rok: {pole: hodnota}} s úpravou o splity."""
    facts = companyfacts.get("facts", {})
    splits = sorted(splits or [])
    annual: dict[int, dict] = {}
    for field, (kind, units, concepts) in CONCEPTS.items():
        for y, (val, filed) in extract_series(facts, kind, units, concepts).items():
            if field == "shares":
                val = val * split_factor(splits, filed)
            elif field == "eps":
                val = val / split_factor(splits, filed)
            annual.setdefault(y, {})[field] = val
    # EPS dopočítaj z čistého zisku, ak chýba
    for y, row in annual.items():
        if row.get("eps") is None and row.get("net_income") is not None and row.get("shares"):
            row["eps"] = row["net_income"] / row["shares"]
    return dict(sorted(annual.items()))


# ------------------------------------------------------------------ kvartály
# Kvartálne čísla nemajú vo frame-och spoľahlivé pokrytie: 4. kvartál firmy nevykazujú zvlášť
# a cash flow je v 10-Q len kumulatívne od začiatku roka (6 a 9 mesiacov). Kvartály preto
# skladáme zo surových faktov: 3-mesačné hodnoty priamo, ostatné ako rozdiel dvoch
# kumulatívnych hodnôt s rovnakým začiatkom fiškálneho roka (Q2 = 6M − 3M, Q4 = 12M − 9M).
Q_FIELDS = ("revenue", "gross_profit", "op_income", "net_income", "eps", "ocf", "capex", "ltd", "cash")
QV = 2                      # verzia kvartálneho výpočtu (zmena -> nové stiahnutie)
_Q_FORMS = {"10-Q", "10-Q/A", "10-K", "10-K/A", "10-KT", "10-KT/A"}


def _days(a: str, b: str) -> int:
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def quarter_label(end: str) -> str:
    """Kalendárny kvartál podľa stredu obdobia (koniec − 45 dní), aby sedeli aj posunuté fiškálne
    roky (Nvidia: koniec 26. 10. = 3. kvartál) a 52/53-týždňové roky (koniec 3. 1. = 4. kvartál)."""
    d = date.fromisoformat(end) - timedelta(days=45)
    return f"{d.year}Q{(d.month - 1) // 3 + 1}"


def quarter_series(facts: dict, kind: str, units: Iterable[str], concepts: list[tuple[str, str]],
                   adjust=None) -> dict[str, float]:
    """Vráti {koniec_obdobia: hodnota} pre jednotlivé kvartály; prvý koncept v zozname má prednosť."""
    out: dict[str, float] = {}
    for tax, concept in concepts:
        node = facts.get(tax, {}).get(concept)
        if not node:
            continue
        q: dict[str, float] = {}
        inst: dict[str, tuple[float, str]] = {}
        cum: dict[tuple[str, str], tuple[float, str]] = {}
        for unit, arr in node.get("units", {}).items():
            if unit not in units:
                continue
            for f in arr:
                if f.get("form") not in _Q_FORMS:
                    continue
                end, filed = f.get("end"), str(f.get("filed", ""))
                try:
                    val = float(f["val"])
                except (KeyError, TypeError, ValueError):
                    continue
                if not end:
                    continue
                if adjust:
                    val = adjust(val, filed)
                if kind == "instant":
                    if end not in inst or filed > inst[end][1]:
                        inst[end] = (val, filed)
                    continue
                start = f.get("start")
                if not start:
                    continue
                try:
                    d = _days(start, end)
                except ValueError:
                    continue
                if 80 <= d <= 380 and ((start, end) not in cum or filed > cum[(start, end)][1]):
                    cum[(start, end)] = (val, filed)
        if kind == "instant":
            q = {e: v for e, (v, _) in inst.items()}
        else:
            by_start: dict[str, list[tuple[str, float]]] = {}
            for (s0, e), (v, _) in cum.items():
                by_start.setdefault(s0, []).append((e, v))
            three = {e: v for (s0, e), (v, _) in cum.items() if 80 <= _days(s0, e) <= 100}
            q.update(three)
            for s0, lst in by_start.items():
                lst.sort()
                prev = None
                for e, v in lst:
                    if prev is not None and 80 <= _days(prev[0], e) <= 100 and e not in q:
                        q[e] = v - prev[1]
                    prev = (e, v)
        for e, v in q.items():
            out.setdefault(e, v)
    return out


def build_quarterly(companyfacts: dict, splits: list[tuple[str, float]] | None = None,
                    keep: int = 20) -> list[dict]:
    """Posledných `keep` kvartálov: tržby, hrubý a prevádzkový zisk, čistý zisk, EPS, OCF, capex, FCF,
    dlh, hotovosť (USD)."""
    facts = companyfacts.get("facts", {})
    splits = sorted(splits or [])
    rows: dict[str, dict] = {}
    for field in Q_FIELDS:
        kind, units, concepts = CONCEPTS[field]
        adj = (lambda v, filed: v / split_factor(splits, filed)) if field == "eps" else None
        for end, val in quarter_series(facts, kind, units, concepts, adj).items():
            lab = quarter_label(end)
            r = rows.setdefault(lab, {"p": lab, "end": end})
            if end > r["end"] and kind == "duration":
                r["end"] = end
            if field not in r or kind == "duration":
                r[field] = val
    out = []
    for lab in sorted(rows, reverse=True):
        r = rows[lab]
        if r.get("revenue") is None and r.get("net_income") is None:
            continue
        if r.get("ocf") is not None:
            r["fcf"] = r["ocf"] - (r.get("capex") or 0)
        out.append(r)
        if len(out) >= keep:
            break
    return out


class SecClient:
    def __init__(self, user_agent: str, refresh_days: float = 14):
        if not user_agent or "VYPLN" in user_agent or "@" not in user_agent:
            raise SystemExit(
                "\nChýba identifikácia pre SEC. Otvor config.toml a v sekcii [sec]\n"
                "vyplň user_agent, napr.:  user_agent = \"Jan Novak jan@example.com\"\n")
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": user_agent, "Accept-Encoding": "gzip, deflate"})
        self.refresh_days = refresh_days
        self._last = 0.0
        self._map: dict[str, int] | None = None
        self.blocked = False   # SEC odmietol prístup -> ďalšie požiadavky už neposielame

    def _get(self, url: str) -> dict:
        wait = 0.15 - (time.time() - self._last)   # SEC povoľuje max. 10 požiadaviek/s
        if wait > 0:
            time.sleep(wait)
        self._last = time.time()
        r = self.s.get(url, timeout=30)
        if r.status_code == 404:
            return {}
        if r.status_code == 403 and not self.blocked:
            self.blocked = True
            log("SEC odmietol prístup (403). Výkazy sa zoberú z Yahoo (posledné 4–5 rokov). "
                "Pre 10-ročnú históriu nastav v SEC_USER_AGENT svoje meno a skutočný e-mail.")
        r.raise_for_status()
        return r.json()

    def cik_map(self) -> dict[str, int]:
        if self._map is None:
            path = CACHE / "sec_tickers.json"
            data = read_json(path) if is_fresh(path, 7) else None
            if not data:
                data = self._get(TICKERS_URL)
                write_json(path, data)
            self._map = {v["ticker"].upper(): int(v["cik_str"]) for v in data.values()}
        return self._map

    def annual(self, ticker: str, splits: list[tuple[str, float]] | None = None) -> dict | None:
        """Vráti {"name":..., "annual": {rok: {...}}} – s cache."""
        path = CACHE / "sec" / f"{ticker}.json"
        splits = [[str(d), float(r)] for d, r in (splits or [])]
        cached = read_json(path)
        if (cached is not None and is_fresh(path, self.refresh_days) and cached.get("splits") == splits
                and cached.get("qv") == QV):
            return cached
        if self.blocked:
            return cached
        try:
            cik = self.cik_map().get(ticker.upper().replace(".", "-"))
        except requests.RequestException as e:
            if not self.blocked:
                log(f"  {ticker}: zoznam firiem zo SEC nedostupný ({e})")
            return cached
        if cik is None:
            log(f"  {ticker}: nie je v SEC (preskakujem výkazy)")
            return None
        try:
            cf = self._get(FACTS_URL.format(cik=cik))
        except requests.RequestException as e:
            if not self.blocked:
                log(f"  {ticker}: SEC chyba {e}")
            return cached
        if not cf:
            return cached
        result = {
            "name": cf.get("entityName"),
            "cik": cik,
            "splits": splits,
            "annual": build_annual(cf, [tuple(s) for s in splits]),
            "quarters": build_quarterly(cf, [tuple(s) for s in splits]),
            "qv": QV,
        }
        write_json(path, result)
        return result
