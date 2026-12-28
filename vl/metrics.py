"""Výpočet rankov, indexov a projekcií v štýle Value Line.

Ranky sú RELATÍVNE – každá akcia sa porovnáva s ostatnými v zozname.
Rozdelenie rankov 1–5 kopíruje Value Line (100/300/900/300/100 z 1700):
6 % / 18 % / 52 % / 18 % / 6 %.
"""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from .util import HISTORY, num

DIST = [0.06, 0.18, 0.52, 0.18, 0.06]
TECH_WINDOWS = [4, 8, 13, 17, 21, 26, 30, 35, 43, 52]  # týždne
FS_GRADES = [(0.95, "A++"), (0.85, "A+"), (0.70, "A"), (0.50, "B++"), (0.30, "B+"),
             (0.15, "B"), (0.07, "C++"), (0.02, "C+"), (0.0, "C")]


# ------------------------------------------------------------------ pomocné
def pct(s: pd.Series, higher_better: bool = True) -> pd.Series:
    """Percentil 0–1 v rámci zoznamu (NaN zostáva NaN)."""
    return pd.to_numeric(s, errors="coerce").rank(pct=True, ascending=higher_better)


def rowmean(*series: pd.Series) -> pd.Series:
    return pd.concat(series, axis=1).mean(axis=1, skipna=True)


def composite(parts: list[tuple[pd.Series, float]], min_share: float = 0.5) -> pd.Series:
    """Vážený priemer; chýbajúce zložky sa preváhujú. Ak chýba viac než (1-min_share) váh -> NaN."""
    df = pd.concat([p for p, _ in parts], axis=1).astype(float)
    w = np.array([w for _, w in parts], dtype=float)
    mask = df.notna().to_numpy()
    wsum = (mask * w).sum(axis=1)
    vals = np.nansum(np.nan_to_num(df.to_numpy(), nan=0.0) * w, axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        out = vals / wsum
    out[wsum < min_share * w.sum()] = np.nan
    return pd.Series(out, index=df.index)


def buckets(score: pd.Series, dist: list[float] = DIST) -> pd.Series:
    """Zoradí skóre a pridelí ranky 1 (najlepší) až 5 podľa rozdelenia dist."""
    s = score.dropna().sort_values(ascending=False, kind="mergesort")
    out = pd.Series(np.nan, index=score.index, dtype=float)
    cuts = np.round(np.cumsum(dist) * len(s)).astype(int)
    start = 0
    for rank, end in enumerate(cuts, 1):
        out.loc[s.index[start:end]] = rank
        start = end
    return out


def index_5_100(p: pd.Series) -> pd.Series:
    """Percentil -> index 5..100 po 5 bodoch (ako Value Line)."""
    return (((5 + p * 95) / 5).round() * 5).clip(5, 100)


def fs_grade(p: float | None) -> str | None:
    if p is None or np.isnan(p):
        return None
    for th, g in FS_GRADES:
        if p >= th:
            return g
    return "C"


def cagr(by_year: dict[int, float], span: int, avg: int, last_year: int | None = None) -> float | None:
    """CAGR medzi priemerom prvých `avg` a posledných `avg` rokov v okne `span` rokov."""
    ys = sorted(y for y, v in by_year.items() if v is not None)
    if not ys:
        return None
    last = last_year or ys[-1]
    ys = [y for y in ys if last - span <= y <= last]
    if len(ys) < max(2 * avg, span * 0.6):
        return None
    first, lastv = ys[:avg], ys[-avg:]
    a = np.mean([by_year[y] for y in first])
    b = np.mean([by_year[y] for y in lastv])
    n = np.mean(lastv) - np.mean(first)
    if a <= 0 or b <= 0 or n <= 0:
        return None
    return float((b / a) ** (1 / n) - 1)


def _div(a, b):
    a, b = num(a), num(b)
    if a is None or b is None or b == 0:
        return None
    return a / b


# ------------------------------------------------------------------ jedna akcia
def ticker_metrics(t: str, annual: dict, cons: dict, close: pd.Series, adj: pd.Series,
                   divs: pd.Series, spy_adj: pd.Series, today: date, adj_usd: pd.Series | None = None) -> dict:
    """close/adj/divs sú v mene kotácie; adj_usd je tá istá cena prepočítaná na USD
    (pre momentum, betu a relatívnu silu, aby sa dali porovnať americké a európske akcie)."""
    annual = {int(k): v for k, v in (annual or {}).items()}
    info = cons.get("info", {}) if cons else {}
    close = close.dropna() if close is not None else pd.Series(dtype=float)
    adj = adj.dropna() if adj is not None else pd.Series(dtype=float)
    ret = adj_usd.dropna() if adj_usd is not None else adj

    avg_price = close.groupby(close.index.year).mean().to_dict() if len(close) else {}
    hi_price = close.groupby(close.index.year).max().to_dict() if len(close) else {}
    lo_price = close.groupby(close.index.year).min().to_dict() if len(close) else {}
    dps_year = (divs.fillna(0).groupby(divs.index.year).sum().to_dict()
                if divs is not None and len(divs) else {})

    # ---- tabuľka rokov (statistical array)
    years: dict[int, dict] = {}
    for y, r in annual.items():
        sh = num(r.get("shares"))
        eps = num(r.get("eps"))
        ni, rev, eq = num(r.get("net_income")), num(r.get("revenue")), num(r.get("equity"))
        da = num(r.get("da"))
        ap = num(avg_price.get(y))
        dps = num(dps_year.get(y)) if y < today.year else None
        row = {
            "rev_ps": _div(rev, sh),
            "cf_ps": _div((ni or 0) + (da or 0), sh) if ni is not None else None,
            "eps": eps,
            "dps": dps,
            "bvps": _div(eq, sh),
            "shares_m": sh / 1e6 if sh else None,
            "avg_price": ap,
            "avg_pe": ap / eps if (ap and eps and eps > 0) else None,
            "div_yield": _div(dps, ap) if dps else None,
            "revenue_m": rev / 1e6 if rev is not None else None,
            "op_margin": _div(r.get("op_income"), rev),
            "gross_margin": _div(r.get("gross_profit"), rev),
            "fcf_margin": (_div(num(r.get("ocf")) - (num(r.get("capex")) or 0), rev)
                           if num(r.get("ocf")) is not None else None),
            "net_income_m": ni / 1e6 if ni is not None else None,
            "net_margin": _div(ni, rev),
            "roe": _div(ni, eq) if (eq and eq > 0) else None,
            "ltd_m": num(r.get("ltd")) / 1e6 if num(r.get("ltd")) is not None else None,
            "equity_m": eq / 1e6 if eq is not None else None,
            "ocf_m": num(r.get("ocf")) / 1e6 if num(r.get("ocf")) is not None else None,
            "fcf_m": ((num(r.get("ocf")) - (num(r.get("capex")) or 0)) / 1e6
                      if num(r.get("ocf")) is not None else None),
            "cash_m": num(r.get("cash")) / 1e6 if num(r.get("cash")) is not None else None,
            "nd_m": (((num(r.get("ltd")) or 0) - (num(r.get("cash")) or 0)) / 1e6
                     if (num(r.get("ltd")) is not None or num(r.get("cash")) is not None) else None),
            "hi_price": num(hi_price.get(y)),
            "lo_price": num(lo_price.get(y)),
            "hi_pe": num(hi_price.get(y)) / eps if (num(hi_price.get(y)) and eps and eps > 0) else None,
            "lo_pe": num(lo_price.get(y)) / eps if (num(lo_price.get(y)) and eps and eps > 0) else None,
        }
        years[y] = row
    last_year = max((y for y, r in years.items() if r["eps"] is not None), default=None)
    show_years = sorted(y for y in years if last_year and y > last_year - 11)

    eps_by = {y: years[y]["eps"] for y in show_years if years[y]["eps"] is not None}
    price_by = {y: years[y]["avg_price"] for y in show_years if years[y]["avg_price"] is not None}

    # ---- valuácia
    price = num(info.get("currentPrice")) or num(info.get("regularMarketPrice")) or (
        float(close.iloc[-1]) if len(close) else None)
    trailing_eps = num(info.get("trailingEps"))
    if trailing_eps is None and last_year:
        trailing_eps = years[last_year]["eps"]
    cur_pe = price / trailing_eps if (price and trailing_eps and trailing_eps > 0) else None
    pes = [years[y]["avg_pe"] for y in show_years[-10:] if years[y]["avg_pe"] and 0 < years[y]["avg_pe"] <= 150]
    pe_med = float(np.median(pes)) if len(pes) >= 3 else None
    pe_q25 = float(np.percentile(pes, 25)) if len(pes) >= 3 else None
    pe_q75 = float(np.percentile(pes, 75)) if len(pes) >= 3 else None
    pe_rel_hist = cur_pe / pe_med if (cur_pe and pe_med) else None

    eps_cagr10 = cagr(eps_by, 10, 3, last_year)
    price_cagr10 = cagr(price_by, 10, 3, last_year)
    eps_vs_price = (eps_cagr10 - price_cagr10) if (eps_cagr10 is not None and price_cagr10 is not None) else None

    def series_by(key):
        return {y: years[y][key] for y in show_years if years[y][key] is not None}

    growth_hist = {}
    for key in ("rev_ps", "cf_ps", "eps", "dps", "bvps"):
        s = series_by(key)
        growth_hist[key] = {"10y": cagr(s, 10, 3, last_year), "5y": cagr(s, 5, 2, last_year)}

    # ---- momentum a kvartály
    mom_12_1 = float(ret.iloc[-5] / ret.iloc[-53] - 1) if len(ret) >= 53 else None
    mom_6 = float(ret.iloc[-1] / ret.iloc[-27] - 1) if len(ret) >= 27 else None

    q = cons.get("quarters", []) if cons else []
    q_yoy = None
    if len(q) >= 5:
        n0, n4 = num(q[0].get("net_income")), num(q[4].get("net_income"))
        if n0 is not None and n4 is not None:
            if n4 > 0:
                q_yoy = n0 / n4 - 1
            elif n0 > 0:
                q_yoy = 1.0
            else:
                q_yoy = -0.5
            q_yoy = float(np.clip(q_yoy, -1, 3))

    trend = (cons or {}).get("eps_trend", {})
    rev90 = None
    for per in ("0y", "+1y"):
        tr = trend.get(per, {})
        cur, ago = num(tr.get("current")), num(tr.get("90daysAgo"))
        if cur is not None and ago is not None and abs(ago) > 0.01:
            rev90 = float(np.clip((cur - ago) / abs(ago), -0.5, 0.5))
            break

    surprises = (cons or {}).get("surprises", [])[:4]
    sv, sw = [], []
    for w, s in zip([4, 3, 2, 1], surprises):
        a, e = num(s.get("actual")), num(s.get("estimate"))
        if a is not None and e is not None and abs(e) > 0.01:
            sv.append(float(np.clip((a - e) / abs(e), -0.5, 0.5)))
            sw.append(w)
    surprise = float(np.average(sv, weights=sw)) if sv else None

    # ---- riziko a technika
    vol = beta = None
    tech = {}
    if len(adj) >= 60:                      # stabilita ceny v domácej mene (bez vplyvu kurzu)
        rl = adj.iloc[-261:].pct_change().dropna()
        if len(rl) >= 52:
            vol = float(rl.std() * np.sqrt(52))
    if len(ret) >= 60 and spy_adj is not None:
        both = pd.concat([ret, spy_adj], axis=1, join="inner").dropna().iloc[-261:]
        r = both.pct_change().dropna()
        if len(r) >= 52:
            var = r.iloc[:, 1].var()
            if var > 0:
                b = r.iloc[:, 0].cov(r.iloc[:, 1]) / var
                beta = float(0.67 * b + 0.33)
        rel = (both.iloc[:, 0] / both.iloc[:, 1])
        for w in TECH_WINDOWS:
            if len(rel) > w:
                tech[w] = float(rel.iloc[-1] / rel.iloc[-1 - w] - 1)

    # ---- finančná sila
    fy = max((y for y, rr in annual.items() if rr.get("equity") is not None), default=None)
    fr = annual.get(fy, {}) if fy else {}
    eq, ltd = num(fr.get("equity")), num(fr.get("ltd"))
    debt_cap = None
    if eq is not None:
        debt_cap = 1.0 if eq <= 0 else ((ltd or 0) / ((ltd or 0) + eq) if ltd is not None else None)
    opi, intr = num(fr.get("op_income")), num(fr.get("interest"))
    int_cov = None
    if opi is not None and intr is not None:
        int_cov = float(np.clip(opi / intr, -10, 50)) if intr > 0 else (50.0 if opi > 0 else None)
    cash_assets = _div(fr.get("cash"), fr.get("assets"))
    cur_ratio = _div(fr.get("cur_assets"), fr.get("cur_liab"))
    nis = [num(annual[y].get("net_income")) for y in sorted(annual)[-10:] if num(annual[y].get("net_income")) is not None]
    pos_years = float(np.mean([v > 0 for v in nis])) if len(nis) >= 5 else None
    mcap = num(info.get("marketCap"))

    eps_last10 = [eps_by[y] for y in sorted(eps_by)[-10:]]
    earn_cv = None
    if len(eps_last10) >= 4:
        m = np.mean(np.abs(eps_last10))
        if m > 0:
            earn_cv = float(np.std(np.diff(eps_last10)) / m)

    # ---- konsenzus
    est = (cons or {}).get("estimates", {})
    growth = (cons or {}).get("growth", {})
    est0 = num(est.get("0y", {}).get("avg"))
    est1 = num(est.get("+1y", {}).get("avg"))
    g1 = num(est.get("+1y", {}).get("growth"))
    ltg = num(growth.get("+5y", {}).get("stockTrend")) or num(growth.get("LTG", {}).get("stockTrend"))
    tmean = num(info.get("targetMeanPrice"))
    upside = (tmean / price - 1) if (tmean and price) else None
    last52 = divs.dropna().iloc[-52:].sum() if divs is not None and len(divs.dropna()) else 0.0
    div_yield = float(last52 / price) if price else None

    # ---- projekcia na 3–5 rokov
    hist_g = growth_hist["eps"]["5y"] if len(eps_by) >= 6 else None   # krátka história = nespoľahlivý rast
    # rast od posledného skutočného ročného EPS po konsenzus na budúci rok (2 roky);
    # obíde jednorazové zisky v odhade na tento rok (napr. precenenie investícií)
    last_eps = eps_by.get(last_year) if last_year else None
    g_fwd = (est1 / last_eps) ** 0.5 - 1 if (est1 and est1 > 0 and last_eps and last_eps > 0) else None
    g_parts = [x for x in (ltg, g_fwd if g_fwd is not None else g1, hist_g) if x is not None]
    g = float(np.clip(np.mean(g_parts), 0.0, 0.20)) if g_parts else None
    base = est1 or (est0 * (1 + g) if (est0 and g is not None) else None) or (
        trailing_eps * (1 + g) if (trailing_eps and g is not None) else None)
    proj = {}
    if base and base > 0 and g is not None and pe_med:
        eps_p = base * (1 + g) ** 3
        # strop P/E: o 3–5 rokov predpokladáme návrat k rozumným násobkom (25 / 30 / 35)
        lo, mid, hi = float(np.clip(pe_q25, 6, 25)), float(np.clip(pe_med, 7, 30)), float(np.clip(pe_q75, 8, 35))
        proj = {
            "years": f"{today.year + 3}–{today.year + 5}",
            "growth": g, "growth_fwd": g_fwd, "eps": eps_p, "pe_low": lo, "pe_mid": mid, "pe_high": hi,
            "price_low": eps_p * lo, "price_mid": eps_p * mid, "price_high": eps_p * hi,
        }
        if price:
            for k in ("low", "mid", "high"):
                tgt = proj[f"price_{k}"]
                proj[f"gain_{k}"] = tgt / price - 1
                proj[f"ret_{k}"] = (tgt / price) ** (1 / 4) - 1 + (div_yield or 0)

    # ---- podklady pre DCF (na akciu, v mene kotácie)
    fcf_by = {}
    for y, r in annual.items():
        o, cx, sh = num(r.get("ocf")), num(r.get("capex")), num(r.get("shares"))
        if o is not None and sh:
            fcf_by[y] = (o - (cx or 0)) / sh
    fy = sorted(fcf_by)
    fcf_ps = fcf_by[fy[-1]] if fy else None
    fcf3_ps = float(np.mean([fcf_by[y] for y in fy[-3:]])) if len(fy) >= 3 else None
    nd_ps = None
    for y in sorted(annual, reverse=True):
        r = annual[y]
        sh = num(r.get("shares"))
        if sh and (num(r.get("ltd")) is not None or num(r.get("cash")) is not None):
            nd_ps = ((num(r.get("ltd")) or 0) - (num(r.get("cash")) or 0)) / sh
            break
    dcf = {"fcf": fcf_ps, "fcf3": fcf3_ps, "nd": nd_ps, "g": g, "fcf_year": fy[-1] if fy else None}

    return {
        "ticker": t,
        "name": info.get("longName") or info.get("shortName") or t,
        "sector": info.get("sector"),
        "industry": info.get("industry"),
        "price": price, "mcap": mcap, "trailing_eps": trailing_eps,
        "cur_pe": cur_pe, "pe_med": pe_med, "pe_q25": pe_q25, "pe_q75": pe_q75,
        "pe_rel_hist": pe_rel_hist, "div_yield": div_yield,
        "eps_cagr10": eps_cagr10, "price_cagr10": price_cagr10, "eps_vs_price": eps_vs_price,
        "mom_12_1": mom_12_1, "mom_6": mom_6, "q_yoy": q_yoy, "rev90": rev90, "surprise": surprise,
        "vol": vol, "beta": beta, "tech": tech,
        "debt_cap": debt_cap, "int_cov": int_cov, "cash_assets": cash_assets,
        "cur_ratio": cur_ratio, "pos_years": pos_years, "earn_cv": earn_cv,
        "data_years": len(eps_by),
        "consensus": {
            "rec_mean": num(info.get("recommendationMean")), "rec_key": info.get("recommendationKey"),
            "n": num(info.get("numberOfAnalystOpinions")), "target_mean": tmean,
            "target_low": num(info.get("targetLowPrice")), "target_high": num(info.get("targetHighPrice")),
            "upside": upside, "est_0y": est0, "est_1y": est1, "growth_1y": g1, "ltg": ltg,
            "n_est": num(est.get("0y", {}).get("numberOfAnalysts")),
            "trend": trend, "surprises": surprises,
        },
        "proj": proj,
        "dcf": dcf,
        "ttm": {"gm": num(info.get("grossMargins")), "om": num(info.get("operatingMargins")),
                "nm": num(info.get("profitMargins")),
                "fm": _div(info.get("freeCashflow"), info.get("totalRevenue"))},
        "growth_hist": growth_hist,
        "years": {y: years[y] for y in show_years},
        "quarters": q[:8],
    }


def quarter_rows(sec_q: list | None, cons: dict | None, ccy: str) -> list[dict]:
    """Kvartály pre grafy: zo SEC (USD, až 20 kvartálov), inak z Yahoo (posledných ~5)."""
    from .sec import quarter_label
    if sec_q and ccy == "USD":
        return sec_q
    out = []
    for q in (cons or {}).get("quarters") or []:
        d = q.get("date")
        if not d:
            continue
        out.append({"p": quarter_label(d), "end": d, "revenue": num(q.get("revenue")),
                    "net_income": num(q.get("net_income")), "eps": num(q.get("eps")),
                    "gross_profit": num(q.get("gross_profit")), "op_income": num(q.get("op_income"))})
    return out


# ------------------------------------------------------------------ celý zoznam
def persistence(adj: pd.DataFrame, tickers: list[str]) -> pd.Series:
    """Podiel 52-týždňových období (posledných 10 rokov, krok 4 týždne), keď akcia porazila medián zoznamu."""
    a = adj[[t for t in tickers if t in adj.columns]].iloc[-(520 + 53):]
    r52 = (a / a.shift(52) - 1).iloc[52::4]
    med = r52.median(axis=1)
    beat = r52.gt(med, axis=0).astype(float).where(r52.notna())
    cnt = beat.notna().sum()
    frac = beat.sum() / cnt
    return frac.where(cnt >= 13)


def rank_all(metrics: list[dict], universe: list[dict], adj: pd.DataFrame) -> pd.DataFrame:
    seg = {u["ticker"]: u for u in universe}
    df = pd.DataFrame([{k: v for k, v in m.items() if not isinstance(v, (dict, list))} for m in metrics])
    df = df.set_index("ticker")
    for c in df.columns:
        if c not in ("name", "sector", "industry", "ccy", "country", "fin_source"):
            df[c] = pd.to_numeric(df[c], errors="coerce")
    df["segment"] = [seg.get(t, {}).get("segment", "extra") for t in df.index]
    df["moje"] = [bool(seg.get(t, {}).get("moje")) for t in df.index]
    df["sector"] = [m.get("sector") or seg.get(m["ticker"], {}).get("sector") for m in metrics]

    # Timeliness (6–12 mesiacov)
    A = rowmean(pct(df["eps_vs_price"]), pct(df["pe_rel_hist"], higher_better=False))
    B = pct(df["mom_12_1"])
    C = rowmean(pct(df["q_yoy"]), pct(df["rev90"]))
    D = pct(df["surprise"])
    df["t_score"] = composite([(A, .40), (B, .25), (C, .20), (D, .15)])
    df["timeliness"] = buckets(df["t_score"])

    # Bezpečnosť = stabilita ceny + finančná sila
    ps = pct(df["vol"], higher_better=False)
    fs = composite([
        (pct(np.log(df["mcap"].where(df["mcap"] > 0))), .25),
        (pct(df["debt_cap"], higher_better=False), .20),
        (pct(df["int_cov"]), .20),
        (pct(df["cash_assets"]), .10),
        (pct(df["pos_years"]), .15),
        (pct(df["cur_ratio"]), .10),
    ])
    fs_p = fs.rank(pct=True)
    df["fin_strength"] = [fs_grade(v) for v in fs_p]
    df["s_score"] = composite([(ps, .5), (fs_p, .5)])
    df["safety"] = buckets(df["s_score"])
    df["price_stability"] = index_5_100(ps)
    df["earn_pred"] = index_5_100(pct(df["earn_cv"], higher_better=False))
    pers = persistence(adj, list(df.index))
    df["growth_persist"] = index_5_100(pct(pers.reindex(df.index)))

    # Technický rank
    tech = pd.DataFrame([m["tech"] for m in metrics], index=df.index)
    if not tech.empty:
        df["tech_score"] = pd.concat([pct(tech[c]) for c in tech.columns], axis=1).mean(axis=1)
        df["technical"] = buckets(df["tech_score"])
    else:
        df["tech_score"] = np.nan
        df["technical"] = np.nan

    # Industry rank (priemer Timeliness skóre v odvetví; malé odvetvia -> sektor)
    ind = pd.Series([m.get("industry") for m in metrics], index=df.index)
    counts = ind.value_counts()
    group = [i if (i and counts.get(i, 0) >= 3) else f"Sektor: {s}" for i, s in zip(ind, df["sector"])]
    df["ind_group"] = group
    gscore = df.groupby("ind_group")["t_score"].mean().dropna().sort_values(ascending=False)
    granks = {g: i + 1 for i, g in enumerate(gscore.index)}
    df["ind_rank"] = df["ind_group"].map(granks)
    df["ind_n"] = len(granks)

    # Relatívne P/E (voči mediánu zoznamu)
    med_pe = df["cur_pe"].where(df["cur_pe"].between(0, 150)).median()
    df["rel_pe"] = df["cur_pe"] / med_pe
    return df


def relative_pe_by_year(metrics: list[dict]) -> dict[int, float]:
    by: dict[int, list[float]] = {}
    for m in metrics:
        for y, r in m["years"].items():
            pe = r.get("avg_pe")
            if pe and 0 < pe <= 150:
                by.setdefault(int(y), []).append(pe)
    return {y: float(np.median(v)) for y, v in by.items() if len(v) >= 5}


# ------------------------------------------------------------------ história rankov
def save_history(df: pd.DataFrame, run_date: date) -> None:
    HISTORY.mkdir(parents=True, exist_ok=True)
    cols = ["timeliness", "safety", "technical", "t_score", "price"]
    df[cols].to_csv(HISTORY / f"ranks_{run_date:%Y-%m-%d}.csv")


def load_history(run_date: date, keep: int = 26) -> dict[str, list[dict]]:
    files = sorted(HISTORY.glob("ranks_*.csv"))[-keep:]
    hist: dict[str, list[dict]] = {}
    for f in files:
        d = f.stem.replace("ranks_", "")
        try:
            h = pd.read_csv(f, index_col=0)
        except Exception:  # noqa: BLE001
            continue
        for t, r in h.iterrows():
            hist.setdefault(str(t), []).append({
                "date": d, "T": num(r.get("timeliness")), "S": num(r.get("safety")),
                "Tech": num(r.get("technical"))})
    return hist


def previous_ranks(run_date: date) -> pd.DataFrame | None:
    files = [f for f in sorted(HISTORY.glob("ranks_*.csv")) if f.stem < f"ranks_{run_date:%Y-%m-%d}"]
    if not files:
        return None
    return pd.read_csv(files[-1], index_col=0)
