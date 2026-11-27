"""Late-delivery risk at checkout: which orders will miss Olist's promised date?

Unlike the promise engine (which changes the promise), this model keeps Olist's promise and
flags the orders likely to miss it, so operations can act early (upgrade shipping, warn the
customer, nudge the seller). Built to avoid the usual shortcuts on this dataset:

- only information available at purchase time (see olist/features.py)
- time-based split: train on 2017, select the model and threshold on Feb-Mar 2018,
  test on Apr-Jul 2018, months the model never saw
- tuned gradient boosting vs. a logistic-regression baseline, chosen on the validation months
- probability calibration checked on the test months
- action thresholds chosen by cost, not by 0.5

What the data said (documented in the README): the logistic regression beat the tuned
gradient boosting on both validation and test, so it is the model in production. Calibrating
on Feb-Mar 2018 (a disruption with 3-4x the usual late rate) made probabilities worse on the
calmer test months, so the logistic model is used uncalibrated and its reliability is reported.
"""
import joblib
import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV, calibration_curve
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.frozen import FrozenEstimator
from sklearn.impute import SimpleImputer
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.model_selection import RandomizedSearchCV, TimeSeriesSplit
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from olist import config
from olist.features import CATEGORICAL, FEATURES, NUMERIC

PARAM_GRID = {
    "learning_rate": [0.03, 0.05, 0.1],
    "max_leaf_nodes": [15, 31, 63],
    "min_samples_leaf": [50, 100, 300],
    "l2_regularization": [0.0, 1.0, 10.0],
    "max_iter": [200, 400, 700],
}


def logistic_baseline() -> Pipeline:
    prep = ColumnTransformer([
        ("num", Pipeline([("impute", SimpleImputer(strategy="median")), ("scale", StandardScaler())]), NUMERIC),
        ("cat", OneHotEncoder(handle_unknown="ignore", min_frequency=50), CATEGORICAL),
    ])
    return Pipeline([("prep", prep), ("model", LogisticRegression(max_iter=3000, C=0.5))])


def tune_gbm(train: pd.DataFrame, n_iter: int = 15) -> RandomizedSearchCV:
    """Random search scored on average precision (the right metric when only ~5% are late)."""
    train = train.sort_values("purchased_at")
    search = RandomizedSearchCV(
        HistGradientBoostingClassifier(categorical_features="from_dtype", early_stopping=False,
                                       random_state=config.RANDOM_STATE),
        PARAM_GRID, n_iter=n_iter, scoring="average_precision", cv=TimeSeriesSplit(n_splits=3),
        random_state=config.RANDOM_STATE, n_jobs=-1)
    return search.fit(train[FEATURES], train["late"].astype(int))


def calibrate(model, valid: pd.DataFrame, method: str = "isotonic") -> CalibratedClassifierCV:
    """Calibrate an already-fitted model on later months it wasn't trained on."""
    return CalibratedClassifierCV(FrozenEstimator(model), method=method).fit(valid[FEATURES], valid["late"].astype(int))


def evaluate(y: np.ndarray, p: np.ndarray, top_share: float = 0.1) -> dict:
    """Ranking, probability quality and how much of the problem the top-risk orders hold."""
    y = np.asarray(y).astype(int)
    order = np.argsort(-p)
    top = order[: int(len(p) * top_share)]
    return {"orders": len(y), "late_rate": y.mean(), "roc_auc": roc_auc_score(y, p),
            "pr_auc": average_precision_score(y, p), "brier": brier_score_loss(y, p),
            "mean_predicted": p.mean(),
            f"recall_top_{int(top_share * 100)}pct": y[top].sum() / max(y.sum(), 1),
            f"precision_top_{int(top_share * 100)}pct": y[top].mean(),
            f"lift_top_{int(top_share * 100)}pct": y[top].mean() / y.mean()}


def net_savings(y: np.ndarray, flagged: np.ndarray, cost_action: float = config.COST_PROACTIVE_ACTION,
                cost_late: float = config.COST_LATE_ORDER, effectiveness: float = config.ACTION_EFFECTIVENESS) -> float:
    """BRL saved vs. doing nothing: avoided late-order cost on flagged late orders minus the cost of all actions."""
    y, flagged = np.asarray(y).astype(bool), np.asarray(flagged).astype(bool)
    return float((y & flagged).sum() * cost_late * effectiveness - flagged.sum() * cost_action)


def best_threshold(y: np.ndarray, p: np.ndarray) -> tuple[float, pd.DataFrame]:
    """Threshold that maximises net savings (picked on the calibration months, applied to test)."""
    grid = np.round(np.arange(0.02, 0.81, 0.01), 2)
    table = pd.DataFrame({"threshold": grid, "flagged_share": [(p >= t).mean() for t in grid],
                          "net_savings": [net_savings(y, p >= t) for t in grid]})
    return float(table.loc[table["net_savings"].idxmax(), "threshold"]), table


def cost_sweep(y_valid: np.ndarray, p_valid: np.ndarray, y_test: np.ndarray, p_test: np.ndarray,
               action_costs=(0.25, 0.5, 1.0, 2.0, 3.0, 5.0)) -> pd.DataFrame:
    """For each action cost: pick the threshold on validation, report what it earns on test.

    Answers the business question "at what cost per action does acting on this model pay?"
    """
    rows = []
    grid = np.round(np.arange(0.02, 0.81, 0.01), 2)
    for c in action_costs:
        valid_savings = [net_savings(y_valid, p_valid >= t, cost_action=c) for t in grid]
        t = float(grid[int(np.argmax(valid_savings))]) if max(valid_savings) > 0 else None
        flagged = (p_test >= t) if t is not None else np.zeros_like(p_test, dtype=bool)
        rows.append({"action_cost": c, "threshold": t, "flagged_share": float(flagged.mean()),
                     "late_caught": float(np.asarray(y_test)[flagged].sum() / max(np.asarray(y_test).sum(), 1)),
                     "test_net_savings": net_savings(y_test, flagged, cost_action=c),
                     "per_1000_orders": net_savings(y_test, flagged, cost_action=c) / len(y_test) * 1000})
    return pd.DataFrame(rows)


def reliability(y: np.ndarray, p: np.ndarray, bins: int = 10) -> pd.DataFrame:
    frac_pos, mean_pred = calibration_curve(np.asarray(y).astype(int), p, n_bins=bins, strategy="quantile")
    return pd.DataFrame({"mean_predicted": mean_pred, "observed_late_rate": frac_pos})


def importance(model, test: pd.DataFrame, top: int = 12) -> pd.DataFrame:
    imp = permutation_importance(model, test[FEATURES], test["late"].astype(int), scoring="average_precision",
                                 n_repeats=5, random_state=config.RANDOM_STATE, n_jobs=-1)
    return (pd.DataFrame({"feature": FEATURES, "ap_drop": imp.importances_mean, "std": imp.importances_std})
              .sort_values("ap_drop", ascending=False).head(top).reset_index(drop=True))


def save(model, threshold: float, metrics: dict) -> None:
    config.MODELS_DIR.mkdir(exist_ok=True)
    joblib.dump({"model": model, "threshold": threshold, "features": FEATURES, "test_metrics": metrics},
                config.MODELS_DIR / "late_risk.joblib")
