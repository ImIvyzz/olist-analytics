"""Data quality checks on the raw tables, and how each finding is handled downstream.

Every check is one SQL query that counts affected rows, so the report can be re-run on a
new export of the data and the numbers update themselves.
"""
from dataclasses import dataclass

import pandas as pd

from olist import config, db


@dataclass(frozen=True)
class Check:
    area: str
    issue: str
    sql: str            # returns a single number: affected rows
    severity: str       # high / medium / low
    handling: str       # what the pipeline does about it


B = config.BRAZIL_BBOX
CHECKS = [
    Check("Geolocation", "Exact duplicate rows",
          "SELECT count(*) - (SELECT count(*) FROM (SELECT DISTINCT * FROM raw_geolocation)) FROM raw_geolocation",
          "medium", "Deduplicated, then one median point per zip prefix (geo_zip)."),
    Check("Geolocation", "Points outside Brazil",
          f"SELECT count(*) FROM raw_geolocation WHERE geolocation_lat NOT BETWEEN {B['lat_min']} AND {B['lat_max']} "
          f"OR geolocation_lng NOT BETWEEN {B['lng_min']} AND {B['lng_max']}",
          "low", "Dropped before computing the point per zip prefix."),
    Check("Geolocation", "Same city spelled with and without accents ('são paulo' vs 'sao paulo')",
          "SELECT count(*) FROM raw_geolocation WHERE geolocation_city <> strip_accents(geolocation_city)",
          "low", "Geolocation city is not used; customer and seller cities are lower-cased and accent-stripped."),
    Check("Customers", "Zip prefixes with no coordinates",
          "SELECT count(DISTINCT customer_zip_code_prefix) FROM raw_customers WHERE customer_zip_code_prefix NOT IN "
          "(SELECT geolocation_zip_code_prefix FROM raw_geolocation)",
          "low", "Kept; distance is left empty for those orders."),
    Check("Customers", "customer_id is per order, not per person (repeat buyers hidden)",
          "SELECT count(*) - count(DISTINCT customer_unique_id) FROM raw_customers",
          "high", "All customer metrics (RFM, cohorts, repeat rate) use customer_unique_id."),
    Check("Orders", "Handed to the carrier before the purchase",
          "SELECT count(*) FROM raw_orders WHERE order_delivered_carrier_date < order_purchase_timestamp",
          "medium", "Flagged (has_dq_issue) and excluded from delivery models."),
    Check("Orders", "Delivered to the customer before reaching the carrier",
          "SELECT count(*) FROM raw_orders WHERE order_delivered_customer_date < order_delivered_carrier_date",
          "medium", "Flagged and excluded from delivery models."),
    Check("Orders", "Status 'delivered' without a delivery date",
          "SELECT count(*) FROM raw_orders WHERE order_status = 'delivered' AND order_delivered_customer_date IS NULL",
          "low", "Flagged; not counted as delivered."),
    Check("Orders", "Status 'canceled' with a delivery date",
          "SELECT count(*) FROM raw_orders WHERE order_status = 'canceled' AND order_delivered_customer_date IS NOT NULL",
          "low", "Flagged; treated as canceled (not a sale)."),
    Check("Orders", "Orders with no items",
          "SELECT count(*) FROM raw_orders WHERE order_id NOT IN (SELECT order_id FROM raw_order_items)",
          "low", "Almost all canceled/unavailable; excluded from revenue."),
    Check("Orders", "Almost-empty months at the edges of the data (< 500 orders)",
          "SELECT count(*) FROM (SELECT date_trunc('month', order_purchase_timestamp) m, count(*) n "
          "FROM raw_orders GROUP BY 1 HAVING n < 500)",
          "high", f"Trends use {config.ANALYSIS_START} to {config.ANALYSIS_END} only, so they don't fake a collapse."),
    Check("Orders", f"Orders after the export cutoff ({config.DATA_CUTOFF}), when daily volume collapses from ~250 to ~0",
          f"SELECT count(*) FROM raw_orders WHERE order_purchase_timestamp >= DATE '{config.DATA_CUTOFF}' + INTERVAL 1 DAY",
          "high", "Monthly trends stop at the last complete month (Jul 2018); weekly series, customers and "
                  "the funnel stop at the cutoff. Otherwise Aug 2018 shows a fake ~20% drop."),
    Check("Payments", "Order with no payment record",
          "SELECT count(*) FROM raw_orders WHERE order_id NOT IN (SELECT order_id FROM raw_order_payments)",
          "low", "Revenue comes from items, not payments."),
    Check("Payments", "Payment type 'not_defined'",
          "SELECT count(*) FROM raw_order_payments WHERE payment_type = 'not_defined'",
          "low", "Kept as its own category."),
    Check("Payments", "Paid amount differs from items + freight by more than 1 BRL",
          "WITH it AS (SELECT order_id, sum(price + freight_value) v FROM raw_order_items GROUP BY 1), "
          "pa AS (SELECT order_id, sum(payment_value) v FROM raw_order_payments GROUP BY 1) "
          "SELECT count(*) FROM it JOIN pa USING (order_id) WHERE abs(pa.v - it.v) > 1",
          "low", "Mostly installment interest; revenue uses item prices, which is what sellers earn."),
    Check("Payments", "Joining items to payments row by row multiplies revenue",
          "SELECT count(*) FROM (SELECT order_id FROM raw_order_payments GROUP BY 1 HAVING count(*) > 1) p "
          "JOIN (SELECT order_id FROM raw_order_items GROUP BY 1 HAVING count(*) > 1) i USING (order_id)",
          "high", "Payments are aggregated to one row per order before any join."),
    Check("Reviews", "Orders with more than one review",
          "SELECT count(*) FROM (SELECT order_id FROM raw_order_reviews GROUP BY 1 HAVING count(*) > 1)",
          "medium", "Kept the most recently answered review per order."),
    Check("Reviews", "review_id shared by several orders",
          "SELECT count(*) FROM (SELECT review_id FROM raw_order_reviews GROUP BY 1 HAVING count(DISTINCT order_id) > 1)",
          "low", "Fine once reviews are keyed by order (one survey covered a multi-order purchase)."),
    Check("Reviews", "Review created before the purchase",
          "SELECT count(*) FROM raw_order_reviews r JOIN raw_orders o USING (order_id) "
          "WHERE r.review_creation_date < o.order_purchase_timestamp",
          "low", "Flagged and excluded from models."),
    Check("Products", "Products with no category",
          "SELECT count(*) FROM raw_products WHERE product_category_name IS NULL",
          "low", "Labelled 'unknown'."),
    Check("Products", "Categories missing from the translation file",
          "SELECT count(DISTINCT product_category_name) FROM raw_products WHERE product_category_name NOT IN "
          "(SELECT product_category_name FROM raw_category_translation)",
          "low", "Translated by hand (pc_gamer, portable kitchen food preparers)."),
    Check("Products", "Weight of 0 g",
          "SELECT count(*) FROM raw_products WHERE product_weight_g = 0",
          "low", "Treated as unknown."),
    Check("Sales funnel", "Deals with declared monthly revenue = 0",
          "SELECT count(*) FROM raw_closed_deals WHERE declared_monthly_revenue = 0",
          "medium", "Field not used; seller value is measured with real sales instead."),
    Check("Sales funnel", "Deal won before the lead's first contact",
          "SELECT count(*) FROM raw_closed_deals d JOIN raw_leads l USING (mql_id) WHERE d.won_date < l.first_contact_date",
          "low", "Flagged; excluded from time-to-close."),
    Check("Sales funnel", "Leads with no origin",
          "SELECT count(*) FROM raw_leads WHERE origin IS NULL",
          "low", "Merged into the existing 'unknown' origin."),
]


def run_checks() -> pd.DataFrame:
    """Run every check and return one row per finding, most severe first."""
    rows = []
    with db.connect() as con:
        for c in CHECKS:
            rows.append({"area": c.area, "issue": c.issue, "rows_affected": int(con.execute(c.sql).fetchone()[0]),
                         "severity": c.severity, "handling": c.handling})
    order = {"high": 0, "medium": 1, "low": 2}
    return (pd.DataFrame(rows).sort_values(["severity", "rows_affected"], key=lambda s: s.map(order) if s.name == "severity" else -s)
              .reset_index(drop=True))


def table_profile() -> pd.DataFrame:
    """Rows and columns of each raw table."""
    with db.connect() as con:
        tables = [r[0] for r in con.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_name LIKE 'raw_%' ORDER BY 1").fetchall()]
        return pd.DataFrame([{
            "table": t.removeprefix("raw_"),
            "rows": con.execute(f"SELECT count(*) FROM {t}").fetchone()[0],
            "columns": len(con.execute(f"DESCRIBE {t}").fetchall()),
        } for t in tables])


def to_markdown(checks: pd.DataFrame, profile: pd.DataFrame) -> str:
    lines = ["# Data quality report", "",
             "Generated by `olist/quality.py` from the raw Kaggle files. Every number is a live query, "
             "so re-running the pipeline on a new export updates this report.", "",
             f"**{len(profile)} tables, {profile['rows'].sum():,} rows.** "
             f"**{len(checks)} checks, {int((checks.rows_affected > 0).sum())} with findings.**", "",
             "## Tables", "", "| Table | Rows | Columns |", "|---|---:|---:|"]
    lines += [f"| {r.table} | {r.rows:,} | {r.columns} |" for r in profile.itertuples()]
    lines += ["", "## Findings and how they are handled", "",
              "| Severity | Area | Issue | Rows affected | Handling |", "|---|---|---|---:|---|"]
    lines += [f"| {r.severity} | {r.area} | {r.issue} | {r.rows_affected:,} | {r.handling} |" for r in checks.itertuples()]
    return "\n".join(lines) + "\n"
