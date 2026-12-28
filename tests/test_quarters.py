"""Kvartály zo SEC: 3-mesačné hodnoty, Q4 = rok − 9M, cash flow z kumulatívnych YTD hodnôt."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from vl import sec  # noqa: E402


def fact(start, end, val, form="10-Q", filed=None):
    f = {"end": end, "val": val, "form": form, "filed": filed or end}
    if start:
        f["start"] = start
    return f


def facts():
    # fiškálny rok október 2024 – september 2025 (ako Apple), 52/53-týždňové konce
    rev = [fact("2024-09-29", "2024-12-28", 100), fact("2024-12-29", "2025-03-29", 90),
           fact("2024-09-29", "2025-03-29", 190), fact("2025-03-30", "2025-06-28", 95),
           fact("2024-09-29", "2025-06-28", 285), fact("2024-09-29", "2025-09-27", 400, "10-K", "2025-10-31")]
    ocf = [fact("2024-09-29", "2024-12-28", 30), fact("2024-09-29", "2025-03-29", 50),
           fact("2024-09-29", "2025-06-28", 80), fact("2024-09-29", "2025-09-27", 120, "10-K", "2025-10-31")]
    capex = [fact("2024-09-29", "2024-12-28", 5), fact("2024-09-29", "2025-03-29", 9),
             fact("2024-09-29", "2025-06-28", 14), fact("2024-09-29", "2025-09-27", 20, "10-K", "2025-10-31")]
    # EPS pred splitom 2:1 (split 2025-06-10): Q1, Q2 podané pred splitom
    eps = [fact("2024-09-29", "2024-12-28", 2.0, filed="2025-01-30"),
           fact("2024-12-29", "2025-03-29", 1.8, filed="2025-05-01"),
           fact("2025-03-30", "2025-06-28", 0.95, filed="2025-08-01"),
           fact("2024-09-29", "2025-06-28", 2.85, filed="2025-08-01"),
           fact("2024-09-29", "2025-09-27", 4.0, "10-K", "2025-10-31")]
    debt = [fact(None, "2025-06-28", 500), fact(None, "2025-09-27", 480, "10-K", "2025-10-31")]
    return {"facts": {"us-gaap": {
        "Revenues": {"units": {"USD": rev}},
        "NetCashProvidedByUsedInOperatingActivities": {"units": {"USD": ocf}},
        "PaymentsToAcquirePropertyPlantAndEquipment": {"units": {"USD": capex}},
        "EarningsPerShareDiluted": {"units": {"USD/shares": eps}},
        "LongTermDebtNoncurrent": {"units": {"USD": debt}},
    }}}


def test_quarters():
    q = sec.build_quarterly(facts(), [("2025-06-10", 2.0)])
    by = {r["p"]: r for r in q}
    assert [r["p"] for r in q] == ["2025Q3", "2025Q2", "2025Q1", "2024Q4"]
    assert by["2025Q3"]["revenue"] == 115          # 400 − 285
    assert by["2025Q1"]["revenue"] == 90
    assert by["2025Q2"]["ocf"] == 30               # 80 − 50
    assert by["2025Q3"]["ocf"] == 40               # 120 − 80
    assert by["2025Q3"]["fcf"] == 40 - 6           # capex 20 − 14
    assert by["2024Q4"]["fcf"] == 25
    assert abs(by["2024Q4"]["eps"] - 1.0) < 1e-9   # 2.0 / 2 (split po podaní)
    assert abs(by["2025Q3"]["eps"] - (4.0 - 2.85)) < 1e-9
    assert by["2025Q3"]["ltd"] == 480 and by["2025Q2"]["ltd"] == 500
    assert sum(by[p]["revenue"] for p in ("2024Q4", "2025Q1", "2025Q2", "2025Q3")) == 400


def test_label():
    assert sec.quarter_label("2025-01-03") == "2024Q4"
    assert sec.quarter_label("2025-03-31") == "2025Q1"
    assert sec.quarter_label("2025-09-27") == "2025Q3"
    assert sec.quarter_label("2026-10-26") == "2026Q3"       # Nvidia, fiškálny Q3
    assert sec.quarter_label("2026-02-01") == "2025Q4"
