"""Z report.html vytvorí malé súbory s podkladmi pre grafy v portfolio trackeri.

  python tools/fund_json.py report.html out_dir

Pre každú akciu: ročné a kvartálne výkazy (tržby, čistý zisk, EPS, OCF, FCF, dlh, hotovosť),
mesačné ceny a P/E. Akcie sú rozdelené podľa prvého písmena tickera do súborov fund-A.json …
fund-Z.json (fund-0.json pre ostatné), aby tracker načítal len ten, ktorý potrebuje.
Čísla sa neprepočítavajú, len sa zaokrúhľujú; peniaze sú v miliónoch meny kotácie.
"""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime
from pathlib import Path


def _r(x, d):
    if x is None or isinstance(x, bool):
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if v != v or v in (float("inf"), float("-inf")):
        return None
    return round(v, d)


def _sig(x, n=5):
    """Zaokrúhli na n platných číslic (ceny akcií od centov po tisíce)."""
    v = _r(x, 10)
    if v is None or v == 0:
        return v
    from math import floor, log10
    return round(v, max(0, n - 1 - floor(log10(abs(v)))))


def ratio(rows: list, k: str) -> list:
    """Marža k / tržby pre každý kvartál (len pri kladných tržbách)."""
    out = []
    for x in rows:
        a, b = _r(x.get(k), 2), _r(x.get("revenue"), 2)
        out.append(round(a / b, 4) if (a is not None and b and b > 0) else None)
    return out


def shard(t: str) -> str:
    c = (t or "0")[0].upper()
    return c if "A" <= c <= "Z" else "0"


def stock(row: dict, det: dict) -> dict | None:
    years = det.get("years") or {}
    ys = sorted(years, key=int)
    a = None
    if ys:
        col = lambda k, d: [_r(years[y].get(k), d) for y in ys]   # noqa: E731
        a = {"y": [int(y) for y in ys],
             "rev": col("revenue_m", 1), "ni": col("net_income_m", 1), "eps": col("eps", 3),
             "ocf": col("ocf_m", 1), "fcf": col("fcf_m", 1), "ltd": col("ltd_m", 1),
             "cash": col("cash_m", 1), "nd": col("nd_m", 1), "dps": col("dps", 3),
             "sh": col("shares_m", 2), "hp": [_sig(years[y].get("hi_price")) for y in ys],
             "lp": [_sig(years[y].get("lo_price")) for y in ys], "ap": [_sig(years[y].get("avg_price")) for y in ys],
             "gm": col("gross_margin", 4), "om": col("op_margin", 4), "nm": col("net_margin", 4),
             "fm": col("fcf_margin", 4)}
    fq = sorted(det.get("fq") or [], key=lambda q: q.get("p") or "")
    q = None
    if fq:
        m = lambda k: [_r(x.get(k) / 1e6, 1) if _r(x.get(k), 2) is not None else None for x in fq]  # noqa: E731
        q = {"p": [x["p"] for x in fq], "end": [x.get("end") for x in fq],
             "rev": m("revenue"), "ni": m("net_income"), "eps": [_r(x.get("eps"), 3) for x in fq],
             "ocf": m("ocf"), "fcf": m("fcf"), "ltd": m("ltd"), "cash": m("cash"),
             "gm": ratio(fq, "gross_profit"), "om": ratio(fq, "op_income"), "nm": ratio(fq, "net_income"),
             "fm": ratio(fq, "fcf")}
    ch = det.get("chart") or {}
    if not a and not q and not ch.get("m"):
        return None
    comp = det.get("comp") or {}
    price, pe = _r(row.get("price"), 6), _r(row.get("pe"), 6)
    return {
        "ccy": row.get("ccy") or "USD",
        "src": row.get("src"),
        "a": a, "q": q,
        "mt": {k: _r(v, 4) for k, v in (det.get("ttm") or {}).items()
               if _r(v, 4) is not None and abs(v) <= 3} or None,
        "m": ch.get("m") or [], "px": [_sig(v) for v in ch.get("p") or []],
        "pe": {"med": _r(comp.get("pe_med"), 2), "cur": _r(pe, 2),
               "teps": _r(price / pe, 4) if (price and pe) else None, "price": _sig(price)},
    }


def main(src: str, dst: str) -> None:
    html = Path(src).read_text(encoding="utf-8")
    mt = re.search(r'<script id="data" type="application/json">(.*?)</script>', html, re.S)
    if not mt:
        sys.exit("V reporte chýbajú vložené dáta (script#data).")
    data = json.loads(mt.group(1))
    if not data or data.get("demo"):
        sys.exit("Report je ukážka s fiktívnymi dátami, nepoužijem ho.")
    rows, det = data.get("rows") or [], data.get("details") or {}
    gen = datetime.strptime(data["generated"], "%d.%m.%Y %H:%M").strftime("%Y-%m-%dT%H:%M")
    shards: dict[str, dict] = {}
    for r in rows:
        s = stock(r, det.get(r["t"]) or {})
        if s:
            shards.setdefault(shard(r["t"]), {})[r["t"]] = s
    out = Path(dst)
    out.mkdir(parents=True, exist_ok=True)
    total = 0
    for k, items in sorted(shards.items()):
        p = out / f"fund-{k}.json"
        p.write_text(json.dumps({"v": 1, "generated": gen, "items": items}, ensure_ascii=False,
                                separators=(",", ":")), encoding="utf-8")
        total += p.stat().st_size
    n = sum(len(v) for v in shards.values())
    print(f"OK {gen} · {n} akcií v {len(shards)} súboroch · {total // 1024} kB → {out}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
