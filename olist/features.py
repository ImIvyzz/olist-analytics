"""Features for the delivery models, all of them known at the moment the customer pays.

History features (a seller's past lateness, a route's past delivery times, the recent late
rate in the customer's state) only use orders that had already been DELIVERED before the
purchase being scored. Using "orders purchased before" would leak: an order bought yesterday
whose delivery happens next week is not known today.
"""
import numpy as np
import pandas as pd

from olist import config, db

CATEGORICAL = ["customer_state", "seller_state", "main_category", "main_payment_type", "route"]
NUMERIC = [
    "olist_promised_days", "distance_km", "same_state", "items_value", "freight_value", "freight_ratio",
    "n_items", "n_sellers", "n_products", "weight_g", "volume_cm3", "installments",
    "customer_lat", "customer_lng", "seller_lat", "seller_lng",
    "purchase_hour", "purchase_weekday", "purchase_month_num", "days_to_black_friday",
    "seller_prior_orders", "seller_prior_deliveries", "seller_prior_late_rate", "seller_prior_delivery_days",
    "seller_prior_handling_days", "route_prior_deliveries", "route_prior_delivery_days",
    "state_recent_late_rate", "state_recent_delivery_days", "route_recent_delivery_days",
]
FEATURES = NUMERIC + CATEGORICAL

BLACK_FRIDAYS = pd.to_datetime(["2016-11-25", "2017-11-24", "2018-11-23"])


def load_orders() -> pd.DataFrame:
    """Every order with a main seller (needed for history), delivered or not."""
    df = db.query("""
        SELECT order_id, purchased_at, delivered_at, estimated_at, carrier_at, approved_at,
               is_delivered, has_dq_issue, customer_state, seller_state, main_seller_id, main_category,
               main_payment_type, installments, distance_km, same_state, items_value, freight_value,
               freight_ratio, n_items, n_sellers, n_products, weight_g, volume_cm3,
               customer_lat, customer_lng, seller_lat, seller_lng, is_late, review_score
        FROM order_facts
        WHERE main_seller_id IS NOT NULL
    """)
    for col in ["purchased_at", "delivered_at", "estimated_at", "carrier_at", "approved_at"]:
        df[col] = pd.to_datetime(df[col])
    df["route"] = df["seller_state"].fillna("?") + ">" + df["customer_state"].fillna("?")
    # calendar-day durations: the promise is a date, so lateness is judged on dates
    purchase_day = df["purchased_at"].dt.normalize()
    df["olist_promised_days"] = (df["estimated_at"].dt.normalize() - purchase_day).dt.days
    df["delivery_days"] = (df["delivered_at"].dt.normalize() - purchase_day).dt.days
    df["handling_days"] = (df["carrier_at"] - df["approved_at"]).dt.total_seconds() / 86400
    df["late"] = df["delivery_days"] > df["olist_promised_days"]
    return df


def _prior_stats(df: pd.DataFrame, key: str, prefix: str, window_days: int | None = None) -> pd.DataFrame:
    """Mean delivery days / late rate / handling of `key`'s orders delivered BEFORE each purchase.

    Built with a cumulative table indexed by delivery time and an as-of join on purchase time.
    With `window_days`, only deliveries in the last `window_days` count (cumulative difference).
    """
    done = df[df["is_delivered"] & ~df["has_dq_issue"] & df[key].notna()].sort_values("delivered_at")
    done = done.assign(n=1, late_i=done["late"].astype(float), hd=done["handling_days"].fillna(0),
                       hd_n=done["handling_days"].notna().astype(int))
    cum = done.groupby(key)[["n", "delivery_days", "late_i", "hd", "hd_n"]].cumsum()
    events = pd.concat([done[[key, "delivered_at"]], cum], axis=1).rename(columns={"delivered_at": "t"})

    left = df[["order_id", key, "purchased_at"]].dropna(subset=[key]).sort_values("purchased_at")

    def asof(at: pd.Series) -> pd.DataFrame:
        l = left.assign(t=at.loc[left.index])
        m = pd.merge_asof(l.sort_values("t"), events.sort_values("t"), on="t", by=key,
                          direction="backward", allow_exact_matches=False)
        return m.set_index("order_id")[["n", "delivery_days", "late_i", "hd", "hd_n"]].fillna(0)

    now = asof(left["purchased_at"])
    if window_days:
        before = asof(left["purchased_at"] - pd.Timedelta(days=window_days))
        now = now - before.reindex(now.index).fillna(0)
    n = now["n"].replace(0, np.nan)
    return pd.DataFrame({
        f"{prefix}_deliveries": now["n"],
        f"{prefix}_delivery_days": now["delivery_days"] / n,
        f"{prefix}_late_rate": now["late_i"] / n,
        f"{prefix}_handling_days": now["hd"] / now["hd_n"].replace(0, np.nan),
    })


def build_features(df: pd.DataFrame | None = None) -> pd.DataFrame:
    """Model table: one row per order with features (known at purchase) and outcomes."""
    df = load_orders() if df is None else df.copy()
    df = df.set_index("order_id", drop=False)

    seller = _prior_stats(df, "main_seller_id", "seller_prior")
    route = _prior_stats(df, "route", "route_prior")
    state_recent = _prior_stats(df, "customer_state", "state_recent", window_days=30)
    route_recent = _prior_stats(df, "route", "route_recent", window_days=30)
    df = df.join(seller[["seller_prior_deliveries", "seller_prior_late_rate", "seller_prior_delivery_days",
                         "seller_prior_handling_days"]])
    df = df.join(route[["route_prior_deliveries", "route_prior_delivery_days"]])
    df = df.join(state_recent[["state_recent_late_rate", "state_recent_delivery_days"]])
    df = df.join(route_recent[["route_recent_delivery_days"]])

    # how many orders the seller had received before this one (known at purchase time)
    df = df.sort_values("purchased_at")
    df["seller_prior_orders"] = df.groupby("main_seller_id").cumcount()

    df["purchase_hour"] = df["purchased_at"].dt.hour
    df["purchase_weekday"] = df["purchased_at"].dt.weekday
    df["purchase_month_num"] = df["purchased_at"].dt.month
    # days until the next Black Friday (negative = just after), capped: the peak strains carriers
    nearest = np.array([(BLACK_FRIDAYS - t).days for t in df["purchased_at"].dt.normalize()])
    pick = np.abs(nearest).argmin(axis=1)
    df["days_to_black_friday"] = np.clip(nearest[np.arange(len(df)), pick], -60, 60)
    df["same_state"] = df["same_state"].astype(float)
    # rare routes (< 50 orders) can't teach the model anything and would exceed the 255-category
    # limit of HistGradientBoosting; their history features above still use the exact route
    counts = df["route"].value_counts()
    df["route"] = df["route"].where(df["route"].map(counts) >= 50, "other")
    for c in CATEGORICAL:
        df[c] = df[c].fillna("unknown").astype("category")
    return df.reset_index(drop=True)


def model_frame(features: pd.DataFrame) -> pd.DataFrame:
    """Rows usable for training/testing: delivered, clean, inside the modelling window."""
    m = features[features["is_delivered"] & ~features["has_dq_issue"]
                 & features["purchased_at"].between(pd.Timestamp(config.ANALYSIS_START),
                                                    pd.Timestamp(config.MODEL_PURCHASE_END) + pd.Timedelta(days=1))]
    return m.copy()


def split(frame: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Time-based split: train on the past, tune/calibrate on the next months, test on the future."""
    t = frame["purchased_at"]
    train_end = pd.Timestamp(config.TRAIN_END) + pd.Timedelta(days=1)
    valid_end = pd.Timestamp(config.VALID_END) + pd.Timedelta(days=1)
    return {"train": frame[t < train_end], "valid": frame[(t >= train_end) & (t < valid_end)],
            "test": frame[t >= valid_end]}
