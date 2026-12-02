"""Overenie európskej časti na reálnych dátach (dočasné)."""
import json, sys, time
from io import StringIO
from pathlib import Path
import pandas as pd, requests
sys.path.insert(0, ".")
from vl import universe, yahoo
from vl.util import write_json, CACHE

out = []
def p(*a):
    s = " ".join(str(x) for x in a); print(s, flush=True); out.append(s)

html = requests.get(universe.WIKI_STOXX600, headers=universe.UA, timeout=30).text
t = next(x for x in pd.read_html(StringIO(html)) if "Main listing" in [str(c) for c in x.columns])
p("listings:", t["Main listing"].value_counts().to_dict())
eu = universe._europe_members()
p("mapped:", len(eu), "of", len(t))
rates = yahoo.fx_now(); p("rates:", rates)
caps = {}
for i, tk in enumerate(eu["ticker"]):
    caps[tk] = yahoo.market_cap_usd(tk, rates) or 0.0
    time.sleep(0.05)
for tk in ["MT.AS", "ML.PA"]:
    p("alt check", tk, yahoo.market_cap_usd(tk, rates))
eu["mcap"] = eu["ticker"].map(caps)
miss = eu[eu["mcap"] <= 0]
p("missing:", len(miss), miss[["ticker", "name"]].values.tolist())
top = eu[eu["mcap"] > 0].sort_values("mcap", ascending=False)
p("top 200 cutoff USD bn:", round(top["mcap"].iloc[199] / 1e9, 1) if len(top) >= 200 else None)
p("top 25:", [(r.ticker, r.name, round(r.mcap / 1e9)) for r in top.head(25).itertuples()])
p("ranks 190-210:", [(r.ticker, r.name, round(r.mcap / 1e9, 1)) for r in top.iloc[189:210].itertuples()])

us_large = ["AAPL", "NVDA", "MSFT", "GOOGL", "AMZN", "META", "AVGO", "TSLA", "JPM", "LLY", "V", "XOM", "WMT",
            "MA", "UNH", "COST", "NFLX", "PG", "JNJ", "HD"]
us_small = ["CVS", "PAYC", "FORM", "CWST", "UCB"]
uni = ([{"ticker": x, "segment": "large", "sector": ""} for x in us_large]
       + [{"ticker": x, "segment": "small", "sector": ""} for x in us_small]
       + [{"ticker": r.ticker, "segment": "europe", "sector": r.sector, "country": r.country} for r in top.head(30).itertuples()])
write_json(CACHE / "universe.json", uni)
cfg = Path("config.toml").read_text()
cfg = cfg.replace("large_count = 500", "large_count = 20").replace("small_count = 150", "small_count = 5") \
         .replace("europe_count = 200", "europe_count = 30").replace('extra = ["SOFI", "NU"]', 'extra = ["SOFI", "NU", "RHM.DE", "EQNR.OL", "NOVO-B.CO"]')
Path("config.toml").write_text(cfg)
Path("diag_out.txt").write_text("\n".join(out))
