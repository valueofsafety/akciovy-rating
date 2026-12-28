"""Zostaví samostatný HTML report (dáta vložené priamo v súbore) + CSV pre Excel."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from .util import OUTPUT, _clean, num

TEMPLATE = Path(__file__).with_name("template.html")


def _f(x):
    v = num(x)
    return None if v is None else round(v, 6)


def chart_series(close: pd.Series, adj: pd.Series, spy: pd.Series, eps_by: dict, trailing_eps, pe_med) -> dict:
    if close is None or close.dropna().empty:
        return {}
    c = close.dropna()
    per = c.index.to_period("M")
    cm = c.groupby(per).last()
    a = adj.dropna()
    am = a.groupby(a.index.to_period("M")).last()
    sm = spy.dropna().groupby(spy.dropna().index.to_period("M")).last() if spy is not None else None
    rs = None
    if sm is not None:
        j = pd.concat([am, sm], axis=1, join="inner").dropna()
        if len(j):
            r = j.iloc[:, 0] / j.iloc[:, 1]
            rs = (r / r.iloc[0]).reindex(cm.index)
    vline = []
    for p in cm.index:
        e = eps_by.get(p.year)
        if e is None and p.year >= max(eps_by, default=0):
            e = trailing_eps
        vline.append(_f(e * pe_med) if (e and e > 0 and pe_med) else None)
    return {
        "m": [str(p) for p in cm.index],
        "p": [_f(v) for v in cm.values],
        "v": vline,
        "rs": [_f(v) for v in rs.values] if rs is not None else [],
    }


def build(df: pd.DataFrame, metrics: list[dict], frames: dict, pe_year_med: dict, history: dict,
          prev: pd.DataFrame | None, demo: bool, run_dt: datetime) -> Path:
    close = frames["Close"]
    adj = frames.get("Adj USD", frames["Adj Close"])     # relatívna sila voči S&P 500 v USD
    spy = adj["SPY"] if "SPY" in adj.columns else None
    mm = {m["ticker"]: m for m in metrics}

    rows, details = [], {}
    for t, r in df.iterrows():
        m = mm[t]
        p = m.get("proj", {})
        c = m["consensus"]
        dT = dS = None
        if prev is not None and t in prev.index:
            pt, ps_ = num(prev.at[t, "timeliness"]), num(prev.at[t, "safety"])
            if pt is not None and num(r["timeliness"]) is not None:
                dT = int(pt - r["timeliness"])          # + = zlepšenie
            if ps_ is not None and num(r["safety"]) is not None:
                dS = int(ps_ - r["safety"])
        rows.append({
            "t": t, "name": m["name"], "sector": r.get("sector"), "industry": m.get("industry"),
            "seg": r["segment"], "moje": bool(r["moje"]),
            "price": _f(r["price"]), "mcap": _f(r["mcap"]),
            "T": _f(r["timeliness"]), "S": _f(r["safety"]), "Tech": _f(r["technical"]),
            "dT": dT, "dS": dS, "FS": r["fin_strength"], "beta": _f(r["beta"]),
            "pe": _f(r["cur_pe"]), "rel_pe": _f(r["rel_pe"]), "pe_hist": _f(r["pe_rel_hist"]),
            "dy": _f(r["div_yield"]), "rec": _f(c["rec_mean"]), "rec_key": c["rec_key"],
            "n": _f(c["n"]), "up": _f(c["upside"]),
            "rlo": _f(p.get("ret_low")), "rhi": _f(p.get("ret_high")),
            "ind_rank": _f(r["ind_rank"]), "ind_n": _f(r["ind_n"]), "ind": r["ind_group"],
            "mom": _f(r["mom_12_1"]), "ps": _f(r["price_stability"]),
            "ep": _f(r["earn_pred"]), "gp": _f(r["growth_persist"]),
            "years": int(r["data_years"]) if num(r["data_years"]) is not None else 0,
            "src": m.get("fin_source"),
            "ccy": m.get("ccy") or "USD", "country": m.get("country"),
            **{k: _f((m.get("dcf") or {}).get(src)) for k, src in (("fcf", "fcf"), ("fcf3", "fcf3"), ("nd", "nd"), ("g", "g"))},
            "fcf_y": (m.get("dcf") or {}).get("fcf_year"),
            **(m.get("events") or {}),
        })
        eps_by = {int(y): v["eps"] for y, v in m["years"].items() if v.get("eps") is not None}
        years = {}
        for y, v in m["years"].items():
            vv = dict(v)
            med = pe_year_med.get(int(y))
            vv["rel_pe"] = (v["avg_pe"] / med) if (v.get("avg_pe") and med) else None
            years[str(y)] = vv
        details[t] = {
            "years": years,
            "growth": m["growth_hist"],
            "cons": c,
            "proj": p,
            "quarters": m["quarters"],
            "fq": [{k: (_f(v) if isinstance(v, (int, float)) else v) for k, v in q.items()}
                   for q in (m.get("fq") or [])],
            "ttm": {k: _f(v) for k, v in (m.get("ttm") or {}).items()},
            "comp": {
                "eps_vs_price": m["eps_vs_price"], "eps_cagr10": m["eps_cagr10"],
                "price_cagr10": m["price_cagr10"], "pe_rel_hist": m["pe_rel_hist"],
                "pe_med": m["pe_med"], "mom_12_1": m["mom_12_1"], "mom_6": m["mom_6"],
                "q_yoy": m["q_yoy"], "rev90": m["rev90"], "surprise": m["surprise"],
                "t_score": _f(r["t_score"]), "s_score": _f(r["s_score"]),
                "tech_score": _f(r["tech_score"]), "vol": m["vol"],
                "debt_cap": m["debt_cap"], "int_cov": m["int_cov"], "cur_ratio": m["cur_ratio"],
                "cash_assets": m["cash_assets"], "pos_years": m["pos_years"],
            },
            "chart": chart_series(close.get(t), adj.get(t), spy, eps_by, m["trailing_eps"], m["pe_med"]),
            "hist": history.get(t, []),
        }

    payload = {
        "generated": run_dt.strftime("%d.%m.%Y %H:%M"),
        "demo": demo,
        "rows": rows,
        "details": details,
    }
    data = json.dumps(_clean(payload), ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = TEMPLATE.read_text(encoding="utf-8").replace("/*__DATA__*/null", data)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    out = OUTPUT / ("demo_report.html" if demo else "report.html")
    out.write_text(html, encoding="utf-8")

    csv_cols = ["name", "segment", "sector", "price", "timeliness", "safety", "technical",
                "fin_strength", "beta", "cur_pe", "rel_pe", "pe_rel_hist", "div_yield",
                "price_stability", "earn_pred", "growth_persist", "ind_group", "ind_rank", "mom_12_1"]
    csv = df.reindex(columns=csv_cols).copy()
    csv.insert(4, "mena", [mm[t].get("ccy") or "USD" for t in csv.index])
    csv["konsenzus"] = [mm[t]["consensus"]["rec_mean"] for t in csv.index]
    csv["ciel_upside"] = [mm[t]["consensus"]["upside"] for t in csv.index]
    csv["vynos_3_5r_low"] = [mm[t]["proj"].get("ret_low") for t in csv.index]
    csv["vynos_3_5r_high"] = [mm[t]["proj"].get("ret_high") for t in csv.index]
    csv = csv.replace([np.inf, -np.inf], np.nan)
    for c in ("timeliness", "safety", "technical", "price_stability", "earn_pred", "growth_persist", "ind_rank"):
        csv[c] = pd.to_numeric(csv[c], errors="coerce").round().astype("Int64")
    num_cols = csv.select_dtypes(include="float").columns
    csv[num_cols] = csv[num_cols].round(4)
    csv.sort_values(["timeliness", "safety"]).to_csv(
        OUTPUT / ("demo_ranking.csv" if demo else "ranking.csv"), sep=";", decimal=",", encoding="utf-8-sig")
    return out
