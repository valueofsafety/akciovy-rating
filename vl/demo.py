"""Fiktívne dáta na ukážku a test celého reťazca bez internetu.

Všetky firmy aj čísla sú vymyslené (tickery DMxxx).
"""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

SECTORS = {
    "Technology": ["Software", "Semiconductors", "IT Services"],
    "Healthcare": ["Drug Manufacturers", "Medical Devices"],
    "Industrials": ["Aerospace & Defense", "Machinery", "Railroads"],
    "Consumer Cyclical": ["Specialty Retail", "Restaurants"],
    "Financial Services": ["Banks", "Insurance", "Capital Markets"],
    "Energy": ["Oil & Gas", "Midstream"],
    "Utilities": ["Utilities - Regulated"],
}
NAMES = ["Alfa", "Beta", "Gama", "Delta", "Epsilon", "Zeta", "Eta", "Theta", "Iota", "Kappa", "Lambda",
         "Mu", "Nu", "Xi", "Omikron", "Pi", "Rho", "Sigma", "Tau", "Ypsilon", "Fi", "Chi", "Psi", "Omega"]


def generate(n_large: int = 50, n_small: int = 30, seed: int = 7, today: date | None = None):
    today = today or date.today()
    rng = np.random.default_rng(seed)
    weeks = pd.date_range(end=pd.Timestamp(today), periods=11 * 52, freq="W-FRI")
    nW = len(weeks)

    universe, annual, cons = [], {}, {}
    close, adj, divs, splits = {}, {}, {}, {}

    # trh (SPY)
    mret = rng.normal(0.10 / 52, 0.16 / np.sqrt(52), nW)
    spy = 200 * np.exp(np.cumsum(mret))
    close["SPY"] = adj["SPY"] = spy
    divs["SPY"] = np.zeros(nW)
    splits["SPY"] = np.zeros(nW)

    sector_list = list(SECTORS)
    for i in range(n_large + n_small):
        small = i >= n_large
        t = f"DM{i + 1:03d}"
        sec = sector_list[i % len(sector_list)]
        ind = SECTORS[sec][(i // len(sector_list)) % len(SECTORS[sec])]
        name = f"{NAMES[i % len(NAMES)]} {ind.split()[0]} {'Holdings' if small else 'Corp'} (DEMO)"
        universe.append({"ticker": t, "segment": "small" if small else "large", "sector": sec,
                         "moje": i in (0, 3, 8, 12)})

        g = rng.normal(0.09 if not small else 0.07, 0.07)
        shares = rng.uniform(80, 900) * 1e6 if not small else rng.uniform(20, 120) * 1e6
        eps0 = rng.uniform(1, 8)
        pe_base = float(np.clip(rng.normal(20, 7), 8, 45))
        margin = rng.uniform(0.05, 0.3)
        lev = rng.uniform(0.0, 0.7)
        y0 = today.year - 11
        eps_by = {}
        e = eps0
        for k in range(11):
            e = e * (1 + g + rng.normal(0, 0.12 if small else 0.06))
            if small and rng.random() < 0.08:
                e = -abs(e) * 0.3
            eps_by[y0 + k] = e
        ann = {}
        for y, ev in eps_by.items():
            ni = ev * shares
            rev = abs(ni) / margin
            eq = shares * abs(ev) * rng.uniform(3, 8)
            ann[y] = {
                "revenue": rev, "net_income": ni, "op_income": ni * 1.3, "da": rev * 0.04,
                "ocf": ni * 1.2, "capex": rev * 0.05, "interest": max(rev * lev * 0.01, 1.0),
                "eps": ev, "shares": shares * (1 - 0.01 * (y - y0)), "equity": eq,
                "ltd": eq * lev, "cash": rev * rng.uniform(0.05, 0.3), "assets": eq * (1 + lev) * 1.4,
                "cur_assets": rev * 0.4, "cur_liab": rev * rng.uniform(0.2, 0.45),
            }
        annual[t] = ann

        # cena ~ P/E × EPS s náhodnou zložkou
        idio = np.cumsum(rng.normal(0, (0.30 if small else 0.18) / np.sqrt(52), nW))
        beta = rng.uniform(0.6, 1.6)
        eps_w = np.array([max(eps_by.get(d.year, eps_by[max(eps_by)]), 0.2) for d in weeks])
        p = pe_base * eps_w * np.exp(idio * 0.6 + beta * (np.log(spy / spy[0]) - np.linspace(0, np.log(spy[-1] / spy[0]), nW)))
        p = pd.Series(p).rolling(4, min_periods=1).mean().to_numpy()
        dy = rng.uniform(0, 0.035)
        d = np.zeros(nW)
        d[::13] = p[::13] * dy / 4
        close[t] = p
        adj[t] = p * np.cumprod(1 + d / p)
        divs[t] = d
        splits[t] = np.zeros(nW)

        price = float(p[-1])
        last_eps = eps_by[max(eps_by)]
        est0 = last_eps * (1 + g)
        est1 = est0 * (1 + g)
        n_an = int(rng.integers(3, 12) if small else rng.integers(12, 45))
        cons[t] = {
            "ticker": t,
            "info": {
                "longName": name, "sector": sec, "industry": ind, "marketCap": price * shares,
                "currentPrice": price, "trailingEps": last_eps * (1 + g / 2),
                "recommendationMean": float(np.clip(rng.normal(2.2, 0.5), 1, 4.5)),
                "recommendationKey": "buy", "numberOfAnalystOpinions": n_an,
                "targetMeanPrice": price * (1 + rng.normal(0.1, 0.12)),
                "targetLowPrice": price * 0.8, "targetHighPrice": price * 1.4,
            },
            "estimates": {"0y": {"avg": est0, "numberOfAnalysts": n_an, "growth": g},
                          "+1y": {"avg": est1, "numberOfAnalysts": n_an, "growth": g}},
            "eps_trend": {"0y": {"current": est0, "7daysAgo": est0, "30daysAgo": est0 * 0.99,
                                 "60daysAgo": est0 * 0.98, "90daysAgo": est0 * (1 - rng.normal(0, 0.05))},
                          "+1y": {"current": est1, "30daysAgo": est1, "90daysAgo": est1 * 0.97}},
            "growth": {"+5y": {"stockTrend": g}},
            "surprises": [{"date": str((pd.Timestamp(today) - pd.DateOffset(months=3 * k)).date()),
                           "estimate": est0 / 4, "actual": est0 / 4 * (1 + rng.normal(0.03, 0.06))}
                          for k in range(4)],
            "quarters": [{"date": str((pd.Timestamp(today) - pd.DateOffset(months=3 * k + 1)).date()),
                          "net_income": last_eps * shares / 4 * (1 + rng.normal(g, 0.1)) * (1 - 0.02 * k),
                          "revenue": last_eps * shares / margin / 4, "eps": last_eps / 4}
                         for k in range(5)],
        }

    frames = {
        "Close": pd.DataFrame(close, index=weeks),
        "Adj Close": pd.DataFrame(adj, index=weeks),
        "Dividends": pd.DataFrame(divs, index=weeks),
        "Stock Splits": pd.DataFrame(splits, index=weeks),
    }
    return universe, annual, cons, frames
