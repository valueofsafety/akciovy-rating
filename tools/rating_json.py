"""Vytiahne súhrn rankov z report.html do malého rating.json pre portfolio tracker.

  python tools/rating_json.py report.html rating.json

Berie len tabuľku rankov (bez detailov a grafov), takže výsledok má ~100 kB.
Čísla sa neprepočítavajú, kopírujú sa 1:1 z dát vložených v reporte.
"""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime
from pathlib import Path

KEEP = ["t", "name", "sector", "ind", "seg", "price", "T", "S", "Tech", "dT", "dS", "FS",
        "beta", "pe", "dy", "rec", "rec_key", "n", "up", "rlo", "rhi", "ps", "ep", "gp",
        "mom", "ind_rank", "ind_n", "years", "src", "ccy", "country",
        "earn", "earn_est", "earn_last", "exdiv", "divpay", "divlast", "fcf", "fcf3", "nd", "g", "fcf_y"]
URL = "https://valueofsafety.github.io/akciovy-rating/"


def main(src: str, dst: str) -> None:
    html = Path(src).read_text(encoding="utf-8")
    m = re.search(r'<script id="data" type="application/json">(.*?)</script>', html, re.S)
    if not m:
        sys.exit("V reporte chýbajú vložené dáta (script#data).")
    data = json.loads(m.group(1))
    if not data or data.get("demo"):
        sys.exit("Report je ukážka s fiktívnymi dátami, nepoužijem ho.")
    rows = data.get("rows") or []
    if len(rows) < 100:
        sys.exit(f"Príliš málo akcií v reporte ({len(rows)}).")
    gen = datetime.strptime(data["generated"], "%d.%m.%Y %H:%M")
    out = {
        "v": 1,
        "generated": gen.strftime("%Y-%m-%dT%H:%M"),   # čas behu, Europe/Bratislava
        "asOf": gen.strftime("%Y-%m-%d"),
        "url": URL,
        "count": len(rows),
        "rows": [{k: r.get(k) for k in KEEP if r.get(k) is not None} for r in rows],
    }
    Path(dst).write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"OK {out['asOf']} {gen:%H:%M} · {len(rows)} akcií · {Path(dst).stat().st_size // 1024} kB → {dst}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
