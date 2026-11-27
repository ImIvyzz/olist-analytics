"""Delivery promise engine: how many days to promise at checkout.

Olist promises ~24 days and delivers in ~12, yet some orders still arrive late. A good
promise is as short as possible while keeping late deliveries under a target. This module:

1. predicts a high quantile of delivery time per order with gradient boosting (quantile loss),
2. shifts it with split-conformal calibration so the late rate hits the target on recent data,
3. backtests month by month the way it would run in production: train on old months, calibrate
   on the next two, skip one month (those deliveries aren't finished yet), promise the next.

It is compared with Olist's actual promise and two simpler baselines (one number for everyone,
and a per-route table).
"""
from dataclasses import dataclass

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.metrics import mean_pinball_loss
from sklearn.model_selection import ParameterSampler, TimeSeriesSplit

from olist import config
from olist.features import FEATURES

BASE_QUANTILE = 0.9
TEST_MONTHS = pd.period_range("2018-04", config.MODEL_PURCHASE_END[:7], freq="M")

PARAM_GRID = {
    "learning_rate": [0.03, 0.05, 0.08, 0.12],
    "max_leaf_nodes": [15, 31, 63],
    "min_samples_leaf": [40, 100, 200],
    "l2_regularization": [0.0, 1.0, 5.0],
    "max_iter": [300, 500, 800],
}


def make_model(quantile: float = BASE_QUANTILE, **params) -> HistGradientBoostingRegressor:
    return HistGradientBoostingRegressor(loss="quantile", quantile=quantile, categorical_features="from_dtype",
                                         early_stopping=False, random_state=config.RANDOM_STATE, **params)


def tune(train: pd.DataFrame, n_iter: int = 12, quantile: float = BASE_QUANTILE) -> tuple[dict, pd.DataFrame]:
    """Random search with time-series cross-validation on the training months only."""
    train = train.sort_values("purchased_at")
    X, y = train[FEATURES], train["delivery_days"]
    rows = []
    for params in ParameterSampler(PARAM_GRID, n_iter=n_iter, random_state=config.RANDOM_STATE):
        losses = []
        for fit_idx, val_idx in TimeSeriesSplit(n_splits=3).split(X):
            m = make_model(quantile, **params).fit(X.iloc[fit_idx], y.iloc[fit_idx])
            losses.append(mean_pinball_loss(y.iloc[val_idx], m.predict(X.iloc[val_idx]), alpha=quantile))
        rows.append({**params, "pinball_loss": float(np.mean(losses))})
    results = pd.DataFrame(rows).sort_values("pinball_loss")
    best = results.iloc[0].drop("pinball_loss").to_dict()
    best = {k: (int(v) if k in ("max_leaf_nodes", "min_samples_leaf", "max_iter") else float(v)) for k, v in best.items()}
    return best, results


def conformal_shift(y_cal: np.ndarray, pred_cal: np.ndarray, late_target: float) -> float:
    """Smallest shift so that at most `late_target` of calibration orders exceed prediction + shift.

    Split-conformal quantile with the finite-sample correction (n + 1).
    """
    scores = np.sort(np.asarray(y_cal) - np.asarray(pred_cal))
    n = len(scores)
    k = int(np.ceil((n + 1) * (1 - late_target))) - 1
    return float(scores[min(max(k, 0), n - 1)])


def to_promise(days: np.ndarray, floor: int = 2) -> np.ndarray:
    """Promises are whole calendar days, never shorter than `floor`."""
    return np.maximum(np.ceil(days), floor).astype(int)


@dataclass
class MonthWindows:
    month: pd.Period
    train: pd.DataFrame
    calib: pd.DataFrame
    test: pd.DataFrame


CALIB_MONTHS = 3   # 1, 2 and 3 months were compared: 3 is the most stable after the Feb-Mar 2018 disruption


def monthly_windows(frame: pd.DataFrame, months=TEST_MONTHS) -> list[MonthWindows]:
    """For test month m: train before the calibration window, calibrate on the 3 months
    ending at m-2, skip m-1 (its deliveries aren't finished when m starts), test on m."""
    p = frame["purchased_at"].dt.to_period("M")
    out = []
    for m in months:
        cal_start = m - 1 - CALIB_MONTHS
        out.append(MonthWindows(m, frame[p < cal_start], frame[(p >= cal_start) & (p < m - 1)], frame[p == m]))
    return out


def backtest(frame: pd.DataFrame, params: dict,
             late_targets=(0.02, 0.03, 0.05, 0.08, 0.10, 0.12, 0.15, 0.20)) -> pd.DataFrame:
    """Promise every test order under each policy and late target. Returns one row per order x policy x target."""
    out = []
    for w in monthly_windows(frame):
        model = make_model(**params).fit(w.train[FEATURES], w.train["delivery_days"])
        pred_cal, pred_test = model.predict(w.calib[FEATURES]), model.predict(w.test[FEATURES])
        y_test = w.test["delivery_days"].to_numpy()

        # route baseline: per-route quantile from the training months (needs 30+ deliveries)
        route_q = w.train.groupby("route", observed=True)["delivery_days"].agg(["size", lambda s: s.quantile(BASE_QUANTILE)])
        route_q = route_q[route_q["size"] >= 30].iloc[:, 1]
        global_q = w.train["delivery_days"].quantile(BASE_QUANTILE)
        route_cal = w.calib["route"].astype(str).map(route_q).fillna(global_q).to_numpy()
        route_test = w.test["route"].astype(str).map(route_q).fillna(global_q).to_numpy()

        base = {"order_id": w.test["order_id"].to_numpy(), "month": str(w.month), "delivery_days": y_test,
                "olist_promise": w.test["olist_promised_days"].to_numpy(),
                "customer_state": w.test["customer_state"].astype(str).to_numpy()}
        out.append(pd.DataFrame({**base, "policy": "Olist (actual)", "late_target": np.nan,
                                 "promise": w.test["olist_promised_days"].to_numpy()}))
        for a in late_targets:
            const = to_promise(np.full(len(y_test), np.quantile(w.calib["delivery_days"], 1 - a)))
            route = to_promise(route_test + conformal_shift(w.calib["delivery_days"], route_cal, a))
            gbm = to_promise(pred_test + conformal_shift(w.calib["delivery_days"], pred_cal, a))
            for name, promise in [("One promise for all", const), ("Route table", route), ("Promise engine (GBM)", gbm)]:
                out.append(pd.DataFrame({**base, "policy": name, "late_target": a, "promise": promise}))
    res = pd.concat(out, ignore_index=True)
    res["late"] = res["delivery_days"] > res["promise"]
    res["early_3plus"] = res["promise"] - res["delivery_days"] >= 3
    return res


def summarise(res: pd.DataFrame) -> pd.DataFrame:
    """Late rate and average promise per policy and target, pooled over the test months."""
    return (res.groupby(["policy", "late_target"], dropna=False)
               .agg(orders=("late", "size"), late_rate=("late", "mean"), avg_promise=("promise", "mean"),
                    median_promise=("promise", "median"), early_3plus=("early_3plus", "mean"),
                    avg_olist_promise=("olist_promise", "mean"))
               .reset_index())


def matched_comparison(res: pd.DataFrame) -> pd.DataFrame:
    """For each policy, the target whose late rate is closest to (and not above) Olist's: same lateness, how many fewer days?"""
    s = summarise(res)
    olist = s[s["policy"] == "Olist (actual)"].iloc[0]
    rows = [olist.to_dict()]
    for pol, g in s[s["policy"] != "Olist (actual)"].groupby("policy"):
        ok = g[g["late_rate"] <= olist["late_rate"] + 1e-9]
        rows.append((ok.sort_values("avg_promise").iloc[0] if len(ok) else g.sort_values("late_rate").iloc[0]).to_dict())
    out = pd.DataFrame(rows)
    out["days_shorter_than_olist"] = olist["avg_promise"] - out["avg_promise"]
    return out


def frontier_at(res: pd.DataFrame, policy: str, late_rate: float) -> float:
    """Average promise a policy needs to reach a given late rate (linear interpolation of its curve)."""
    s = summarise(res)
    g = s[s["policy"] == policy].sort_values("late_rate")
    return float(np.interp(late_rate, g["late_rate"], g["avg_promise"]))


def reliability_by_state(res: pd.DataFrame, policy: str, late_target: float, min_orders: int = 300) -> pd.DataFrame:
    """Late rate per customer state: Olist vs. the chosen policy. A good promise is equally
    reliable everywhere, not right in Sao Paulo and wrong in the north-east."""
    olist = res[res["policy"] == "Olist (actual)"]
    ours = res[(res["policy"] == policy) & (res["late_target"] == late_target)]
    out = pd.DataFrame({
        "orders": olist.groupby("customer_state").size(),
        "olist_late_rate": olist.groupby("customer_state")["late"].mean(),
        "olist_avg_promise": olist.groupby("customer_state")["promise"].mean(),
        "engine_late_rate": ours.groupby("customer_state")["late"].mean(),
        "engine_avg_promise": ours.groupby("customer_state")["promise"].mean(),
    })
    return out[out["orders"] >= min_orders].sort_values("orders", ascending=False)


def fit_production(frame: pd.DataFrame, params: dict, late_target: float = config.PROMISE_TARGET_LATE_RATE) -> dict:
    """Final model for scoring new orders: train on all but the last 3 months, calibrate on the 2 after."""
    last = frame["purchased_at"].dt.to_period("M").max()
    w = monthly_windows(frame, months=[last + 1])[0]
    model = make_model(**params).fit(w.train[FEATURES], w.train["delivery_days"])
    shift = conformal_shift(w.calib["delivery_days"], model.predict(w.calib[FEATURES]), late_target)
    bundle = {"model": model, "shift": shift, "late_target": late_target, "features": FEATURES,
              "trained_until": str(w.train["purchased_at"].max().date()),
              "calibrated_on": f"{w.calib['purchased_at'].min().date()} to {w.calib['purchased_at'].max().date()}"}
    config.MODELS_DIR.mkdir(exist_ok=True)
    joblib.dump(bundle, config.MODELS_DIR / "promise_engine.joblib")
    return bundle


def promise_days(bundle: dict, orders: pd.DataFrame) -> np.ndarray:
    """Days to promise for new orders (feature table built with olist.features)."""
    return to_promise(bundle["model"].predict(orders[bundle["features"]]) + bundle["shift"])
