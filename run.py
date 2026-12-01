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
        log(f"Firiem na spracovanie: {len(tickers)}")
        frames = yahoo.download_prices(tickers + ["SPY"], cfg["data"]["history_years"])
        annual, cons = {}, {}
        pause = cfg["data"]["yahoo_pause_sec"]
        for i, t in enumerate(tickers, 1):
            log(f"[{i}/{len(tickers)}] {t}")
            spl = yahoo.splits_from_frame(frames.get("Stock Splits"), t)
            s = sc.annual(t, spl)
            ann = (s or {}).get("annual", {})
            src = "SEC" if ann else None
            if not ann:   # SEC nedostupné -> výkazy z Yahoo
                ann = yahoo.fix_splits(yahoo.fetch_statements(t, pause, cfg["data"]["fundamentals_refresh_days"]), spl)
                src = "Yahoo" if ann else None
            annual[t], source[t] = ann, src
            cons[t] = yahoo.fetch_consensus(t, pause, cfg["data"]["consensus_refresh_days"])

    close, adj, divs = frames["Close"], frames["Adj Close"], frames["Dividends"]
    if "SPY" not in adj.columns:
        sys.exit("Chýbajú ceny SPY (S&P 500) – skús beh znova o pár minút.")
    spy = adj["SPY"]

    log("Počítam metriky…")
    mets = []
    for u in uni:
        t = u["ticker"]
        if t not in close.columns or close[t].dropna().empty:
            log(f"  {t}: chýbajú ceny, preskakujem")
            continue
        mets.append(metrics.ticker_metrics(t, annual.get(t), cons.get(t, {}), close[t], adj[t],
                                           divs[t] if t in divs.columns else None, spy, today))
        mets[-1]["fin_source"] = source.get(t, "DEMO" if args.demo else None)
    if len(mets) < 10:
        sys.exit("Príliš málo firiem s dátami na relatívne ranky (potrebných aspoň 10).")

    df = metrics.rank_all(mets, uni, adj)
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
