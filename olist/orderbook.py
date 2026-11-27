"""Order book for the app's Orders page: every order bought in the models' test months,
with its status, Olist's promise, the engine's promise and the late-risk score it got at checkout.

Rows are compact arrays (cities and categories as lookup indexes) to keep the file small.
"""
import numpy as np
import pandas as pd

from olist import db
from olist.features import FEATURES

START, END = "2018-04-01", "2018-08-01"  # Apr-Jul 2018: neither model saw these months in training
COLUMNS = ["id", "purchased", "state", "city", "category", "items", "value", "status",
           "olist_promise", "engine_promise", "delivery_days", "review", "risk"]


def _status(df: pd.DataFrame) -> pd.Series:
    canceled = df["order_status"].isin(["canceled", "unavailable"]).to_numpy()
    delivered = df["delivery_days"].notna().to_numpy()
    shipped = df["carrier_at"].notna().to_numpy()
    late = df["is_late"].fillna(False).astype(bool).to_numpy()
    return pd.Series(np.select(
        [canceled, delivered & late, delivered, shipped],
        ["Canceled", "Late", "On time", "In transit"], default="Processing"), index=df.index)


def build(feats: pd.DataFrame, model, engine: pd.DataFrame) -> dict:
    """feats: build_features() output; model: the chosen late-risk model; engine: backtest rows of the chosen policy."""
    facts = db.query(f"""
        SELECT order_id, order_status, purchased_at, carrier_at, customer_state, customer_city, main_category,
               n_items, order_value, promised_days, delivery_days, is_late, review_score
        FROM order_facts
        WHERE purchased_at >= '{START}' AND purchased_at < '{END}'
    """)
    window = feats[(feats["purchased_at"] >= START) & (feats["purchased_at"] < END)]
    # scored with the features known at checkout, by a model trained on data up to Jan 2018
    risk = pd.DataFrame({"order_id": window["order_id"].to_numpy(),
                         "risk": model.predict_proba(window[FEATURES])[:, 1]})
    df = (facts.merge(risk, on="order_id", how="left")
               .merge(engine[["order_id", "promise"]].rename(columns={"promise": "engine_promise"}), on="order_id", how="left")
               .sort_values("purchased_at", ascending=False))
    df["status"] = _status(df)
    df["main_category"] = df["main_category"].fillna("unknown")
    df["customer_city"] = df["customer_city"].fillna("unknown")

    cities = sorted(df["customer_city"].unique())
    cats = sorted(df["main_category"].unique())
    city_ix = {c: i for i, c in enumerate(cities)}
    cat_ix = {c: i for i, c in enumerate(cats)}

    def num(v, d=0):
        return None if pd.isna(v) else (int(round(v)) if d == 0 else round(float(v), d))

    rows = [[r.order_id[:10], pd.Timestamp(r.purchased_at).strftime("%Y-%m-%d"), r.customer_state,
             city_ix[r.customer_city], cat_ix[r.main_category], num(r.n_items), num(r.order_value, 2), r.status,
             num(r.promised_days), num(r.engine_promise), num(r.delivery_days), num(r.review_score), num(r.risk, 3)]
            for r in df.itertuples(index=False)]
    scored = df["risk"].dropna()
    return {"columns": COLUMNS, "cities": cities, "categories": cats, "rows": rows,
            # risk bands: top 10% of scores = high (3.8x the average late rate), next 20% = medium
            "risk_cutoffs": {"high": float(scored.quantile(0.9)), "medium": float(scored.quantile(0.7))},
            "window": {"from": START, "to": "2018-07-31"}}
