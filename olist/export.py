"""Write the JSON files the app reads: aggregates, plus the anonymised test-month order book (orderbook.py)."""
import json
import math
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from olist import config


def _clean(v):
    # missing values first: NaT is also an instance of datetime and would break strftime
    if v is pd.NA or v is pd.NaT or v is None:
        return None
    if isinstance(v, (pd.Timestamp, datetime, date)):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, pd.Period):
        return str(v)
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating, float)):
        return None if (v is None or math.isnan(v) or math.isinf(v)) else round(float(v), 4)
    if isinstance(v, (np.bool_,)):
        return bool(v)
    return v


def records(df: pd.DataFrame) -> list[dict]:
    """DataFrame → list of dicts with JSON-safe, rounded values."""
    return [{k: _clean(v) for k, v in row.items()} for row in df.reset_index(drop=False if df.index.name else True).to_dict("records")]


def write(name: str, payload: dict, out_dir: Path = config.APP_DATA_DIR) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{name}.json"

    def default(o):
        c = _clean(o)
        if c is o:
            raise TypeError(f"not serialisable: {type(o)}")
        return c

    path.write_text(json.dumps(payload, default=default, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return path


def meta() -> dict:
    return {"analysis_start": config.ANALYSIS_START, "analysis_end": config.ANALYSIS_END,
            "data_cutoff": config.DATA_CUTOFF, "generated": date.today().isoformat(),
            "source": "Olist Brazilian E-Commerce + Marketing Funnel (Kaggle, CC BY-NC-SA 4.0)"}
