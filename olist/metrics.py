"""Business KPIs: monthly trend, and breakdowns by state, category and seller.

Definitions used everywhere (and in the app):
- sale = any order not canceled or unavailable
- GMV = item prices of sales (what sellers earn, freight excluded)
- late = delivered on a calendar day after the promised date
"""
import pandas as pd

from olist import config, db

WINDOW = f"purchase_month BETWEEN DATE '{config.ANALYSIS_START}' AND DATE '{config.ANALYSIS_END}'"


def monthly_kpis() -> pd.DataFrame:
    """One row per month in the analysis window."""
    return db.query(f"""
        WITH first_purchase AS (
            SELECT customer_unique_id, min(purchased_at) AS first_at
            FROM order_facts WHERE is_sale GROUP BY 1
        )
        SELECT
            f.purchase_month                                              AS month,
            count(*) FILTER (WHERE f.is_sale)                             AS orders,
            sum(f.items_value) FILTER (WHERE f.is_sale)                   AS gmv,
            sum(f.freight_value) FILTER (WHERE f.is_sale)                 AS freight,
            avg(f.items_value) FILTER (WHERE f.is_sale)                   AS avg_order_value,
            count(DISTINCT f.customer_unique_id) FILTER (WHERE f.is_sale) AS customers,
            count(DISTINCT f.customer_unique_id) FILTER (
                WHERE f.is_sale AND f.purchased_at = fp.first_at)         AS new_customers,
            avg(CASE WHEN f.is_sale THEN (f.purchased_at > fp.first_at)::INT END) AS repeat_order_share,
            avg((NOT f.is_sale)::INT)                                     AS cancel_rate,
            avg(f.is_late::INT)                                           AS late_rate,
            avg(f.delivery_days)  FILTER (WHERE f.is_delivered)           AS avg_delivery_days,
            avg(f.promised_days)  FILTER (WHERE f.is_delivered)           AS avg_promised_days,
            avg(f.review_score)                                           AS avg_review,
            avg((f.review_score <= 2)::INT)                               AS bad_review_rate
        FROM order_facts f
        LEFT JOIN first_purchase fp USING (customer_unique_id)
        WHERE {WINDOW}
        GROUP BY 1 ORDER BY 1
    """)


def by_state(month: str | None = None) -> pd.DataFrame:
    """Customer-state view: demand, delivery performance and satisfaction."""
    where = f"purchase_month = DATE '{month}'" if month else WINDOW
    return db.query(f"""
        SELECT customer_state AS state,
               count(*) FILTER (WHERE is_sale)                      AS orders,
               sum(items_value) FILTER (WHERE is_sale)              AS gmv,
               avg(freight_ratio) FILTER (WHERE is_sale)            AS freight_ratio,
               avg(is_late::INT)                                    AS late_rate,
               avg(delivery_days) FILTER (WHERE is_delivered)       AS avg_delivery_days,
               avg(promised_days) FILTER (WHERE is_delivered)       AS avg_promised_days,
               avg(review_score)                                    AS avg_review
        FROM order_facts WHERE {where} AND customer_state IS NOT NULL
        GROUP BY 1 ORDER BY orders DESC
    """)


def by_category(min_orders: int = 200) -> pd.DataFrame:
    return db.query(f"""
        SELECT main_category AS category,
               count(*) FILTER (WHERE is_sale)                AS orders,
               sum(items_value) FILTER (WHERE is_sale)        AS gmv,
               avg(items_value) FILTER (WHERE is_sale)        AS avg_price,
               avg(freight_ratio) FILTER (WHERE is_sale)      AS freight_ratio,
               avg(is_late::INT)                              AS late_rate,
               avg(review_score)                              AS avg_review,
               avg((review_score <= 2)::INT)                  AS bad_review_rate
        FROM order_facts WHERE {WINDOW} AND main_category IS NOT NULL
        GROUP BY 1 HAVING count(*) FILTER (WHERE is_sale) >= {min_orders}
        ORDER BY gmv DESC
    """)


def by_seller(min_orders: int = 30) -> pd.DataFrame:
    """Seller scorecard. Orders are attributed to the seller of the order's main item."""
    return db.query(f"""
        SELECT main_seller_id AS seller_id, any_value(seller_state) AS seller_state,
               count(*) FILTER (WHERE is_sale)                AS orders,
               sum(items_value) FILTER (WHERE is_sale)        AS gmv,
               avg(is_late::INT)                              AS late_rate,
               avg(seller_shipped_late::INT)                  AS shipped_late_rate,
               avg(seller_handling_days)                      AS avg_handling_days,
               avg(review_score)                              AS avg_review,
               avg((review_score <= 2)::INT)                  AS bad_review_rate,
               avg((NOT is_sale)::INT)                        AS cancel_rate
        FROM order_facts WHERE {WINDOW} AND main_seller_id IS NOT NULL
        GROUP BY 1 HAVING count(*) FILTER (WHERE is_sale) >= {min_orders}
        ORDER BY gmv DESC
    """)


def concentration(series: pd.Series) -> dict:
    """Share of the total held by the top 1%, 10% and 20% of rows (e.g. sellers by GMV)."""
    s = series.sort_values(ascending=False).reset_index(drop=True)
    total = s.sum()
    return {f"top_{int(p * 100)}pct_share": s.head(max(1, round(len(s) * p))).sum() / total for p in (0.01, 0.1, 0.2)}
