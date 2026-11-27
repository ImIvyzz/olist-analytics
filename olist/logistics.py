"""Delivery performance: where orders are late, and whose fault it is (seller or carrier)."""
import pandas as pd

from olist import config, db

DELIVERED = (f"is_delivered AND NOT has_dq_issue "
             f"AND purchase_month BETWEEN DATE '{config.ANALYSIS_START}' AND DATE '{config.ANALYSIS_END}'")


def promise_gap() -> pd.DataFrame:
    """How the promised date compares with reality, in buckets of days early/late."""
    return db.query(f"""
        SELECT CASE WHEN days_vs_promise <= -21 THEN '21+ days early'
                    WHEN days_vs_promise <= -14 THEN '14-20 days early'
                    WHEN days_vs_promise <= -7  THEN '7-13 days early'
                    WHEN days_vs_promise <= 0   THEN '0-6 days early'
                    WHEN days_vs_promise <= 3   THEN '1-3 days late'
                    WHEN days_vs_promise <= 7   THEN '4-7 days late'
                    ELSE '8+ days late' END                AS bucket,
               min(days_vs_promise)                        AS sort_key,
               count(*)                                    AS orders,
               avg(review_score)                           AS avg_review,
               avg((review_score <= 2)::INT)               AS bad_review_rate
        FROM order_facts WHERE {DELIVERED}
        GROUP BY 1 ORDER BY sort_key
    """).assign(share=lambda d: d["orders"] / d["orders"].sum())


def late_attribution() -> pd.DataFrame:
    """Split late orders by where the time was lost.

    - seller: handed the parcel to the carrier after the platform's shipping deadline
    - carrier: the seller was on time, the transit took too long
    """
    return db.query(f"""
        SELECT CASE WHEN seller_shipped_late THEN 'Seller shipped late' ELSE 'Seller on time' END AS seller,
               count(*)                          AS orders,
               sum(is_late::INT)                 AS late_orders,
               avg(is_late::INT)                 AS late_rate,
               avg(seller_handling_days)         AS avg_handling_days,
               avg(carrier_transit_days)         AS avg_transit_days
        FROM order_facts WHERE {DELIVERED} AND seller_shipped_late IS NOT NULL
        GROUP BY 1
    """).assign(share_of_late=lambda d: d["late_orders"] / d["late_orders"].sum())


def by_route(min_orders: int = 300) -> pd.DataFrame:
    """Seller state → customer state lanes: volume, speed and lateness."""
    return db.query(f"""
        SELECT seller_state || ' → ' || customer_state     AS route,
               seller_state, customer_state,
               count(*)                                    AS orders,
               avg(distance_km)                            AS avg_distance_km,
               avg(delivery_days)                          AS avg_delivery_days,
               quantile_cont(delivery_days, 0.9)           AS p90_delivery_days,
               avg(promised_days)                          AS avg_promised_days,
               avg(is_late::INT)                           AS late_rate
        FROM order_facts WHERE {DELIVERED} AND seller_state IS NOT NULL
        GROUP BY 1, 2, 3 HAVING count(*) >= {min_orders}
        ORDER BY orders DESC
    """)


def monthly_late() -> pd.DataFrame:
    return db.query(f"""
        SELECT purchase_month AS month, count(*) AS delivered, avg(is_late::INT) AS late_rate,
               avg(delivery_days) AS avg_delivery_days, avg(promised_days) AS avg_promised_days,
               avg(seller_shipped_late::INT) AS seller_late_rate
        FROM order_facts WHERE {DELIVERED} GROUP BY 1 ORDER BY 1
    """)
