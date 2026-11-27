"""Seller acquisition funnel: from marketing lead to closed deal to actual sales.

Most analyses of this data stop at conversion rate. Conversion alone rewards channels that
close many deals with sellers who never sell. Here every lead is followed through to its
first 90 days of sales, so channels and sales reps are compared on value per lead.
"""
import numpy as np
import pandas as pd

from olist import config, db
from olist.customers import wilson_interval

ACTIVATION_DAYS = 90
# sales data is complete up to DATA_CUTOFF, so only deals won early enough have a full 90-day window
LAST_OBSERVABLE_WIN = (pd.Timestamp(config.DATA_CUTOFF) - pd.Timedelta(days=ACTIVATION_DAYS)).date()


def lead_table() -> pd.DataFrame:
    """One row per lead, with the deal (if any) and the seller's first-90-day results."""
    return db.query(f"""
        WITH seller_sales AS (
            SELECT d.mql_id,
                   count(*) FILTER (WHERE f.is_sale)                         AS orders_90d,
                   coalesce(sum(f.items_value) FILTER (WHERE f.is_sale), 0)  AS gmv_90d,
                   avg(f.review_score)                                       AS avg_review_90d,
                   avg(f.is_late::INT)                                       AS late_rate_90d
            FROM closed_deals d
            JOIN order_facts f ON f.main_seller_id = d.seller_id
             AND f.purchased_at >= d.won_date
             AND f.purchased_at <  d.won_date + INTERVAL {ACTIVATION_DAYS} DAY
            GROUP BY 1
        )
        SELECT l.mql_id, l.first_contact_date, l.origin, l.landing_page_id,
               d.seller_id IS NOT NULL                          AS won,
               d.won_date, d.sdr_id, d.sr_id, d.business_segment, d.lead_type,
               d.lead_behaviour_profile, d.business_type,
               CASE WHEN NOT coalesce(d.dq_won_before_contact, false)
                    THEN date_diff('day', l.first_contact_date, d.won_date::DATE) END AS days_to_close,
               d.won_date::DATE <= DATE '{LAST_OBSERVABLE_WIN}'  AS full_window,
               coalesce(s.orders_90d, 0)                        AS orders_90d,
               coalesce(s.gmv_90d, 0)                           AS gmv_90d,
               s.avg_review_90d, s.late_rate_90d
        FROM leads l
        LEFT JOIN closed_deals d USING (mql_id)
        LEFT JOIN seller_sales s USING (mql_id)
    """)


def by_dimension(leads: pd.DataFrame, dim: str, min_won: int = 10) -> pd.DataFrame:
    """Conversion, activation and value per lead for one dimension (origin, sdr_id, ...).

    Activation and GMV only use deals with a full 90-day window; value per lead =
    conversion x average 90-day GMV per won deal.
    """
    rows = []
    for level, g in leads.groupby(dim, dropna=False):
        won = g[g["won"]]
        observable = won[won["full_window"].fillna(False).astype(bool)]
        if len(won) < min_won and dim != "origin":
            continue
        activated = int((observable["orders_90d"] > 0).sum())
        act_lo, act_hi = wilson_interval(activated, len(observable)) if len(observable) else (np.nan, np.nan)
        rows.append({
            dim: level if pd.notna(level) else "unknown",
            "leads": len(g) if dim == "origin" else np.nan,
            "won": len(won),
            "conversion": len(won) / len(g) if dim == "origin" else np.nan,
            "median_days_to_close": won["days_to_close"].median(),
            "won_with_full_window": len(observable),
            "activation_rate": activated / len(observable) if len(observable) else np.nan,
            "activation_ci_low": act_lo, "activation_ci_high": act_hi,
            "avg_gmv_90d": observable["gmv_90d"].mean() if len(observable) else np.nan,
            "median_gmv_90d_active": observable.loc[observable["orders_90d"] > 0, "gmv_90d"].median(),
        })
    out = pd.DataFrame(rows)
    if dim == "origin":
        out["value_per_lead"] = out["conversion"] * out["avg_gmv_90d"]
        # 90-day GMV is heavy-tailed (one large seller can triple a channel's mean), so rank
        # channels on a robust version: conversion x activation x median GMV of active sellers
        out["typical_value_per_lead"] = (out["conversion"] * out["activation_rate"]
                                         * out["median_gmv_90d_active"].fillna(0))
        return out.sort_values("typical_value_per_lead", ascending=False)
    return out.sort_values("avg_gmv_90d", ascending=False)


def funnel_totals(leads: pd.DataFrame) -> dict:
    won = leads[leads["won"]]
    obs = won[won["full_window"].fillna(False).astype(bool)]
    return {
        "leads": len(leads), "won": len(won), "conversion": len(won) / len(leads),
        "won_with_full_window": len(obs),
        "activated": int((obs["orders_90d"] > 0).sum()),
        "activation_rate": (obs["orders_90d"] > 0).mean(),
        "gmv_90d_total": obs["gmv_90d"].sum(),
        "median_days_to_close": won["days_to_close"].median(),
    }
