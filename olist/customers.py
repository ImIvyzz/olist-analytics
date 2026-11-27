"""Customers: one row per person, retention cohorts, segments, and what drives a second purchase.

Customers are counted by customer_unique_id. customer_id changes with every order, so using
it (a common mistake with this dataset) makes every customer look like a one-time buyer.
"""
import numpy as np
import pandas as pd

from olist import config, db

AS_OF = pd.Timestamp(config.DATA_CUTOFF)


def customer_table() -> pd.DataFrame:
    """One row per customer: first and last purchase, orders, spend and first-order experience."""
    return db.query(f"""
        WITH sales AS (
            SELECT * FROM order_facts
            WHERE is_sale AND purchased_at < DATE '{config.DATA_CUTOFF}' + INTERVAL 1 DAY
        ), firsts AS (
            SELECT customer_unique_id,
                   arg_min(order_id, purchased_at)            AS first_order_id,
                   min(purchased_at)::DATE                    AS first_date
            FROM sales GROUP BY 1
        )
        SELECT s.customer_unique_id,
               any_value(s.customer_state)                    AS state,
               min(s.purchased_at)                            AS first_purchase,
               max(s.purchased_at)                            AS last_purchase,
               count(*)                                       AS orders,
               -- several orders on the same day are one shopping trip split across sellers,
               -- not a returning customer: repeat behaviour is counted in distinct days
               count(DISTINCT s.purchased_at::DATE)           AS purchase_days,
               sum(s.items_value)                             AS spend,
               -- what happened on the first order
               any_value(f1.is_late)                          AS first_late,
               any_value(f1.review_score)                     AS first_review,
               any_value(f1.main_category)                    AS first_category,
               any_value(f1.items_value)                      AS first_value,
               any_value(f1.delivery_days)                    AS first_delivery_days,
               any_value(f1.main_payment_type)                AS first_payment_type,
               -- days to the first purchase on a later day (NULL when there isn't one)
               date_diff('day', any_value(fi.first_date),
                         min(s.purchased_at::DATE) FILTER (WHERE s.purchased_at::DATE > fi.first_date)
                        ) AS days_to_second
        FROM sales s
        JOIN firsts fi USING (customer_unique_id)
        JOIN order_facts f1 ON f1.order_id = fi.first_order_id
        GROUP BY s.customer_unique_id
    """)


def cohort_retention(customers: pd.DataFrame | None = None, months: int = 12) -> pd.DataFrame:
    """Share of each monthly acquisition cohort that bought again k months later (k = 1..months)."""
    orders = db.query(f"""
        SELECT customer_unique_id, date_trunc('month', purchased_at)::DATE AS month
        FROM order_facts WHERE is_sale
          AND purchase_month BETWEEN DATE '{config.ANALYSIS_START}' AND DATE '{config.ANALYSIS_END}'
    """)
    orders["month"] = pd.to_datetime(orders["month"])
    first = orders.groupby("customer_unique_id")["month"].min().rename("cohort")
    orders = orders.join(first, on="customer_unique_id")
    orders["k"] = ((orders["month"].dt.year - orders["cohort"].dt.year) * 12
                   + orders["month"].dt.month - orders["cohort"].dt.month)
    size = orders.groupby("cohort")["customer_unique_id"].nunique()
    active = (orders[orders["k"].between(1, months)]
              .groupby(["cohort", "k"])["customer_unique_id"].nunique().unstack(fill_value=0))
    table = active.div(size, axis=0).reindex(columns=range(1, months + 1))
    # a cohort can only be observed up to the end of the data: blank the future cells
    last = pd.Timestamp(config.ANALYSIS_END).to_period("M")
    for cohort in table.index:
        observable = (last - cohort.to_period("M")).n
        table.loc[cohort, [k for k in table.columns if k > observable]] = np.nan
    table.insert(0, "customers", size)
    return table


def wilson_interval(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% confidence interval for a proportion; stable for rates near 0, unlike p ± 1.96·se."""
    if n == 0:
        return (np.nan, np.nan)
    p = successes / n
    denom = 1 + z ** 2 / n
    centre = (p + z ** 2 / (2 * n)) / denom
    half = z * np.sqrt(p * (1 - p) / n + z ** 2 / (4 * n ** 2)) / denom
    # clip: at p = 0 or 1 floating-point error can push the bound a hair outside [0, 1]
    return max(0.0, centre - half), min(1.0, centre + half)


def repeat_drivers(customers: pd.DataFrame, horizon_days: int = 180) -> pd.DataFrame:
    """Repeat-purchase rate within `horizon_days`, split by what happened on the first order.

    Only customers whose first purchase was at least `horizon_days` before the end of the data are
    used, so everyone had the same chance to come back (no right-censoring).
    """
    eligible = customers[customers["first_purchase"] <= AS_OF - pd.Timedelta(days=horizon_days)].copy()
    eligible["repeat"] = eligible["days_to_second"].le(horizon_days).fillna(False).astype(int)
    eligible["first_order"] = np.where(eligible["first_late"].fillna(False).astype(bool), "Late", "On time")
    eligible["first_review_group"] = pd.cut(eligible["first_review"], [0, 2, 3, 5],
                                            labels=["1-2 stars", "3 stars", "4-5 stars"])
    rows = []
    for factor in ["first_order", "first_review_group"]:
        for level, g in eligible.groupby(factor, observed=True):
            lo, hi = wilson_interval(int(g["repeat"].sum()), len(g))
            rows.append({"factor": factor, "level": str(level), "customers": len(g),
                         "repeat_rate": g["repeat"].mean(), "ci_low": lo, "ci_high": hi})
    return pd.DataFrame(rows)


def segments(customers: pd.DataFrame) -> pd.DataFrame:
    """Actionable segments for a business where 97% of customers buy only once.

    Textbook RFM quintiles break here: frequency is 1 for almost everyone, so the "F" score
    carries no information. The segments below use what does vary: recency, spend and how
    the last experience went.
    """
    c = customers.copy()
    recency = (AS_OF - c["last_purchase"]).dt.days
    high_value = c["spend"] >= c["spend"].quantile(0.8)
    recent = recency <= 120
    # the last experience: was the most recent order late or badly reviewed?
    last = db.query("""
        SELECT customer_unique_id, arg_max(review_score, purchased_at) AS last_review,
               arg_max(is_late, purchased_at) AS last_late
        FROM order_facts WHERE is_sale GROUP BY 1
    """)
    c = c.merge(last, on="customer_unique_id", how="left")
    bad_review = c["last_review"].astype("Float64").le(2).fillna(False)
    was_late = c["last_late"].astype("boolean").fillna(False)
    unhappy = (bad_review | was_late).to_numpy(dtype=bool)
    recent, high_value = recent.to_numpy(dtype=bool), high_value.to_numpy(dtype=bool)
    c["segment"] = np.select(
        [c["purchase_days"].to_numpy() >= 2, unhappy & recent, recent & high_value, recent, high_value],
        ["Repeat buyers", "Recent, unhappy", "Recent, high value", "Recent", "Lapsed, high value"],
        default="Lapsed")
    c["recency_days"] = recency
    return c


SEGMENT_ACTIONS = {
    "Repeat buyers": "Loyalty perks and early access; the base to learn what makes people come back.",
    "Recent, unhappy": "Service recovery now: apology, coupon and a check on the order that went wrong.",
    "Recent, high value": "Cross-sell related categories while the purchase is fresh.",
    "Recent": "Second-purchase nudge with a small first-repeat discount.",
    "Lapsed, high value": "Win-back campaign with a personalised offer.",
    "Lapsed": "Low-cost reactivation (email) or let go.",
}


def segment_summary(seg: pd.DataFrame) -> pd.DataFrame:
    out = (seg.groupby("segment")
              .agg(customers=("customer_unique_id", "size"), spend=("spend", "sum"),
                   avg_spend=("spend", "mean"), avg_recency_days=("recency_days", "mean"))
              .assign(share_of_customers=lambda d: d["customers"] / d["customers"].sum(),
                      share_of_spend=lambda d: d["spend"] / d["spend"].sum())
              .sort_values("spend", ascending=False))
    out["action"] = out.index.map(SEGMENT_ACTIONS)
    return out
