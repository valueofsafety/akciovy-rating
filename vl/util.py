"""Pomocné funkcie: cache, logovanie, opakovanie požiadaviek."""
from __future__ import annotations

import json
import math
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "cache"
OUTPUT = ROOT / "output"
HISTORY = ROOT / "history"


def log(msg: str) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


def _clean(obj: Any) -> Any:
    """Nahradí NaN/inf za None, aby bol JSON validný."""
    if isinstance(obj, float):
        return None if (math.isnan(obj) or math.isinf(obj)) else obj
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    if hasattr(obj, "item") and not isinstance(obj, (str, bytes)):
        try:
            return _clean(obj.item())
        except Exception:
            return obj
    return obj


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(_clean(data), ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def read_json(path: Path) -> Any | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def is_fresh(path: Path, days: float) -> bool:
    if not path.exists():
        return False
    age = datetime.now() - datetime.fromtimestamp(path.stat().st_mtime)
    return age < timedelta(days=days)


def retry(fn: Callable[[], Any], what: str, tries: int = 4, base_wait: float = 20.0) -> Any:
    """Zavolá fn; pri chybe typu 'rate limit' počká a skúsi znova."""
    for attempt in range(1, tries + 1):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            rate = "rate" in msg.lower() or "too many" in msg.lower() or "429" in msg
            if attempt == tries or not rate:
                raise
            wait = base_wait * (2 ** (attempt - 1))
            log(f"  {what}: limit požiadaviek, čakám {wait:.0f} s (pokus {attempt}/{tries})")
            time.sleep(wait)
    return None


def num(x: Any) -> float | None:
    """Bezpečne prevedie na float; None ak to nejde alebo je NaN."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if math.isnan(v) or math.isinf(v):
        return None
    return v
