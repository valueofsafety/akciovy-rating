"""Akciový rating – spustenie.

  python run.py              plný beh (prvý beh 20–40 min, ďalšie rýchlejšie vďaka cache)
  python run.py --limit 30   rýchly test na 30 firmách + tvojich akciách
  python run.py --demo       ukážka s fiktívnymi dátami, bez internetu
"""
from __future__ import annotations

import argparse
import os
import sys
import time
import tomllib
import webbrowser
from datetime import date, datetime

import pandas as pd

from vl import fx as fxm
from vl import metrics, report
from vl.util import ROOT, log


def main() -> None:
    ap = argparse.ArgumentParser(description="Akciový rating v štýle Value Line")
    ap.add_argument("--demo", action="store_true", help="ukážka s fiktívnymi dátami (bez internetu)")
    ap.add_argument("--limit", type=int, help="len prvých N firiem (na rýchly test)")
    ap.add_argument("--refresh-universe", action="store_true", help="znovu zostaviť zoznam firiem")
    ap.add_argument("--no-open", action="store_true", help="neotvárať report v prehliadači")
    args = ap.parse_args()

    with open(ROOT / "config.toml", "rb") as f:
        cfg = tomllib.load(f)
    # Na GitHube sa citlivé údaje berú z tajných premenných (Secrets), nie zo súboru
    if os.environ.get("SEC_USER_AGENT"):
        cfg["sec"]["user_agent"] = os.environ["SEC_USER_AGENT"]
    if os.environ.get("YAHOO_PAUSE"):
        cfg["data"]["yahoo_pause_sec"] = float(os.environ["YAHOO_PAUSE"])
    today = date.today()
    t0 = time.time()

    source: dict[str, str | None] = {}
    # časový limit na sťahovanie (minúty); po ňom sa použije len cache a zvyšok sa doplní v ďalšom behu
    budget = float(os.environ.get("FETCH_BUDGET_MIN") or 0) * 60
    quarterly: dict[str, list] = {}
    if args.demo:
        from vl import demo
        uni, annual, cons, frames = demo.generate(today=today)
    else:
        from vl import sec, universe, yahoo
        sc = sec.SecClient(cfg["sec"]["user_agent"], cfg["data"]["fundamentals_refresh_days"])
        uni = universe.build(cfg, force=args.refresh_universe)
        if args.limit:
            uni = [u for u in uni if u["moje"]] + [u for u in uni if not u["moje"]][:args.limit]
        tickers = [u["ticker"] for u in uni]
        log(f"Firiem na spracovanie: {len(tickers)} " + str({s: sum(u['segment'] == s for u in uni)
                                                             for s in ("large", "small", "europe", "extra")}))
        frames = yahoo.download_prices(tickers + ["SPY"] + fxm.tickers(), cfg["data"]["history_years"])
        annual, cons, quarterly = {}, {}, {}
        pause = cfg["data"]["yahoo_pause_sec"]
        for i, t in enumerate(tickers, 1):
            if budget and not yahoo.OFFLINE and time.time() - t0 > budget:
                yahoo.OFFLINE = True
                log(f"Časový limit {budget / 60:.0f} min vyčerpaný: zvyšné firmy len z cache, doplnia sa v ďalšom behu")
            log(f"[{i}/{len(tickers)}] {t}")
            spl = yahoo.splits_from_frame(frames.get("Stock Splits"), t)
            s = sc.annual(t, spl)
            ann = (s or {}).get("annual", {})
            src = "SEC" if ann else None
            if not ann:   # SEC nedostupné -> výkazy z Yahoo
                ann = yahoo.fix_splits(yahoo.fetch_statements(t, pause, cfg["data"]["fundamentals_refresh_days"]), spl)
                src = "Yahoo" if ann else None
            annual[t], source[t] = ann, src
            if src == "SEC":
                quarterly[t] = (s or {}).get("quarters") or []
            cons[t] = yahoo.fetch_consensus(t, pause, cfg["data"]["consensus_refresh_days"])

    # kópie, aby sa úpravy (pence -> libry, prepočet na USD) nedostali do cache cien
    close, adj, divs = frames["Close"].copy(), frames["Adj Close"].copy(), frames["Dividends"].copy()
    if "SPY" not in adj.columns:
        sys.exit("Chýbajú ceny SPY (S&P 500) – skús beh znova o pár minút.")
    spy = adj["SPY"]
    fx = fxm.FX(close)
    usd_cols: dict[str, pd.Series] = {}

    log("Počítam metriky…")
    mets, skipped = [], []
    for u in uni:
        t = u["ticker"]
        if t not in close.columns or close[t].dropna().empty:
            log(f"  {t}: chýbajú ceny, preskakujem")
            continue
        c_t = cons.get(t, {})
        if not args.demo and not (c_t or {}).get("info"):
            skipped.append(t)        # bez údajov z Yahoo (napr. po vyčerpaní časového limitu)
            continue
        c_t, ann_t, meta = fxm.normalize(c_t, annual.get(t), fx)
        if not fx.known(meta["ccy"]):
            log(f"  {t}: neznámy kurz meny {meta['ccy']}, preskakujem")
            continue
        if meta["minor"] != 1.0:     # Londýn: ceny a dividendy v pencách -> v librách
            for f in (close, adj, divs):
                if t in f.columns:
                    f[t] = f[t] * meta["minor"]
        if not meta["ok"]:
            log(f"  {t}: chýba kurz {meta['fin_ccy']}→{meta['ccy']}, ocenenie sa vynechá")
        usd = fx.usd_series(meta["ccy"], adj.index)
        usd_cols[t] = adj[t] * usd
        mets.append(metrics.ticker_metrics(t, ann_t, c_t, close[t], adj[t],
                                           divs[t] if t in divs.columns else None, spy, today, usd_cols[t]))
        mets[-1]["fin_source"] = source.get(t, "DEMO" if args.demo else None)
        mets[-1]["fq"] = metrics.quarter_rows(quarterly.get(t) if not args.demo else None,
                                              c_t, meta["ccy"])
        mets[-1]["ccy"] = meta["ccy"]
        mets[-1]["country"] = u.get("country") or c_t.get("info", {}).get("country")
        if not args.demo:
            mets[-1]["events"] = yahoo.events((cons.get(t) or {}).get("info") or {}, today)
    if skipped:
        log(f"Bez dát z Yahoo (doplnia sa v ďalšom behu): {len(skipped)} firiem")
    no_rev = [t for t, a in annual.items() if a and not any((r or {}).get("revenue") is not None for r in a.values())]
    if no_rev:
        log(f"Výkazy bez tržieb (marže chýbajú): {len(no_rev)} firiem, napr. {', '.join(no_rev[:8])}")
    if len(mets) < 10:
        sys.exit("Príliš málo firiem s dátami na relatívne ranky (potrebných aspoň 10).")
    usd_cols["SPY"] = spy
    adj_usd = pd.DataFrame(usd_cols, index=adj.index)
    frames = {**frames, "Close": close, "Adj Close": adj, "Dividends": divs, "Adj USD": adj_usd}

    df = metrics.rank_all(mets, uni, adj_usd)
    pe_year = metrics.relative_pe_by_year(mets)
    if args.demo:
        prev, hist = None, {}
    else:
        prev = metrics.previous_ranks(today)
        metrics.save_history(df, today)
        hist = metrics.load_history(today)

    try:
        from zoneinfo import ZoneInfo
        now = datetime.now(ZoneInfo("Europe/Bratislava"))
    except Exception:  # noqa: BLE001 – Windows bez tzdata
        now = datetime.now()
    out = report.build(df, mets, frames, pe_year, hist, prev, args.demo, now)
    log(f"Hotovo za {(time.time() - t0) / 60:.1f} min → {out}")
    if not args.no_open:
        webbrowser.open(out.resolve().as_uri())


if __name__ == "__main__":
    main()
