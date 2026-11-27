"""Weekly order forecast, with an honest backtest.

With 20 months of history there is no full second year to learn yearly seasonality (Black
Friday shows up once), so the candidates are simple and the winner is picked by a rolling-
origin backtest, not by assumption:
- naive: next weeks = last week
- 4-week moving average
- Holt's damped trend (exponential smoothing)
"""
import warnings

import numpy as np
import pandas as pd
from statsmodels.tsa.holtwinters import ExponentialSmoothing

from olist import config, db


def weekly_orders() -> pd.Series:
    df = db.query(f"""
        SELECT date_trunc('week', purchased_at)::DATE AS week, count(*) AS orders
        FROM order_facts
        WHERE is_sale AND purchased_at >= DATE '{config.ANALYSIS_START}'
          AND purchased_at < DATE '{config.DATA_CUTOFF}' + INTERVAL 1 DAY
        GROUP BY 1 ORDER BY 1
    """)
    s = df.set_index(pd.to_datetime(df["week"]))["orders"].asfreq("W-MON")
    # drop a partial last week so the series doesn't end with a fake dip
    last_day = pd.Timestamp(config.DATA_CUTOFF)
    if (last_day - s.index[-1]).days < 6:
        s = s.iloc[:-1]
    return s.iloc[1:]  # the first week of the window is partial too


def _forecast(history: pd.Series, method: str, horizon: int) -> np.ndarray:
    if method == "naive":
        return np.repeat(history.iloc[-1], horizon)
    if method == "moving_average_4w":
        return np.repeat(history.iloc[-4:].mean(), horizon)
    if method == "holt_damped":
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            fit = ExponentialSmoothing(history, trend="add", damped_trend=True, initialization_method="estimated").fit()
        return fit.forecast(horizon).to_numpy()
    raise ValueError(method)


METHODS = ["naive", "moving_average_4w", "holt_damped"]


def backtest(series: pd.Series, horizon: int = 4, origins: int = 16) -> pd.DataFrame:
    """Rolling origin: for each of the last `origins` weeks, forecast the next `horizon` weeks."""
    rows = []
    last_origin = len(series) - horizon
    for o in range(last_origin - origins + 1, last_origin + 1):
        hist, actual = series.iloc[:o], series.iloc[o:o + horizon]
        for m in METHODS:
            pred = _forecast(hist, m, horizon)
            rows += [{"method": m, "origin": series.index[o - 1], "step": h + 1, "actual": a, "forecast": p}
                     for h, (a, p) in enumerate(zip(actual, pred))]
    return pd.DataFrame(rows)


def accuracy(bt: pd.DataFrame) -> pd.DataFrame:
    """WAPE (total absolute error / total actual) and bias, per method."""
    g = bt.assign(abs_err=lambda d: (d["actual"] - d["forecast"]).abs(), err=lambda d: d["forecast"] - d["actual"])
    out = g.groupby("method").agg(wape=("abs_err", "sum"), bias=("err", "sum"), actual=("actual", "sum"))
    out["wape"] = out["wape"] / out["actual"]
    out["bias"] = out["bias"] / out["actual"]
    return out.drop(columns="actual").sort_values("wape")


def forecast_ahead(series: pd.Series, method: str, horizon: int = 8, bt: pd.DataFrame | None = None) -> pd.DataFrame:
    """Point forecast plus an 80% band from the backtest's relative errors at each step."""
    pred = _forecast(series, method, horizon)
    idx = pd.date_range(series.index[-1] + pd.Timedelta(weeks=1), periods=horizon, freq="W-MON")
    out = pd.DataFrame({"week": idx, "forecast": pred})
    if bt is not None:
        rel = bt[bt["method"] == method].assign(r=lambda d: d["actual"] / d["forecast"])
        q = rel.groupby("step")["r"].quantile([0.1, 0.9]).unstack()
        steps = np.minimum(np.arange(1, horizon + 1), q.index.max())
        out["low"] = pred * q.loc[steps, 0.1].to_numpy()
        out["high"] = pred * q.loc[steps, 0.9].to_numpy()
    return out
