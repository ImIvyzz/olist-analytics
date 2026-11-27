"""Recommended actions: rules that turn each month's numbers into a short to-do list.

Each rule compares the month with the average of the 3 months before it (a single prior
month is too noisy), needs a minimum volume, and says who should act and why. Rules are
plain code so an operations team can read, argue with and tune them.
"""
import pandas as pd

from olist import config, db

MIN_STATE_ORDERS = 150
MIN_CATEGORY_ORDERS = 150
MIN_SELLER_ORDERS = 15


def _monthly(dim: str, extra_filter: str = "TRUE") -> pd.DataFrame:
    return db.query(f"""
        SELECT purchase_month AS month, {dim} AS key,
               count(*) FILTER (WHERE is_sale)            AS orders,
               sum(items_value) FILTER (WHERE is_sale)    AS gmv,
               avg(is_late::INT)                          AS late_rate,
               avg(review_score)                          AS avg_review,
               avg((review_score <= 2)::INT)              AS bad_review_rate,
               avg((NOT is_sale)::INT)                    AS cancel_rate
        FROM order_facts
        WHERE purchase_month BETWEEN DATE '{config.ANALYSIS_START}' AND DATE '{config.ANALYSIS_END}'
          AND {dim} IS NOT NULL AND {extra_filter}
        GROUP BY 1, 2
    """).assign(month=lambda d: pd.to_datetime(d["month"]))


def _with_baseline(df: pd.DataFrame, cols: list[str]) -> pd.DataFrame:
    """Add the average of the previous 3 months for each key (NaN when there's no history)."""
    df = df.sort_values(["key", "month"]).copy()
    for c in cols:
        df[f"{c}_base"] = (df.groupby("key")[c].transform(lambda s: s.shift(1).rolling(3, min_periods=2).mean()))
    return df


def _fmt_pct(x: float) -> str:
    return f"{x * 100:.0f}%"


def build_actions() -> pd.DataFrame:
    """All actions for all months: month, severity, owner, title, detail, metric."""
    rows = []

    # 1. a state's late deliveries jump (logistics)
    st = _with_baseline(_monthly("customer_state"), ["late_rate", "orders"])
    hit = st[(st["orders"] >= MIN_STATE_ORDERS) & (st["late_rate"] >= 0.10)
             & (st["late_rate"] >= 2 * st["late_rate_base"]) & (st["late_rate"] - st["late_rate_base"] >= 0.05)]
    for r in hit.itertuples():
        rows.append({"month": r.month, "severity": "high" if r.late_rate >= 0.2 else "medium", "owner": "Logistics",
                     "title": f"Late deliveries to {r.key} jumped to {_fmt_pct(r.late_rate)}",
                     "detail": f"Up from {_fmt_pct(r.late_rate_base)} in the previous 3 months, on {r.orders:,} orders. "
                               f"Check carrier capacity on routes into {r.key} and warn customers already waiting.",
                     "metric": r.late_rate, "key": r.key})

    # 2. a category's reviews drop (category / quality)
    ca = _with_baseline(_monthly("main_category"), ["avg_review", "bad_review_rate"])
    hit = ca[(ca["orders"] >= MIN_CATEGORY_ORDERS) & (ca["avg_review_base"] - ca["avg_review"] >= 0.35)]
    for r in hit.itertuples():
        rows.append({"month": r.month, "severity": "medium", "owner": "Category management",
                     "title": f"Reviews for {r.key.replace('_', ' ')} fell to {r.avg_review:.2f}",
                     "detail": f"From {r.avg_review_base:.2f}; {_fmt_pct(r.bad_review_rate)} of orders got 1-2 stars. "
                               "Read the 1-star comments and audit the top sellers in the category.",
                     "metric": r.avg_review, "key": r.key})

    # 3. sellers who are hurting customers this month (seller success)
    se = _monthly("main_seller_id")
    bad = se[(se["orders"] >= MIN_SELLER_ORDERS) & ((se["late_rate"] >= 0.25) | (se["bad_review_rate"] >= 0.30))]
    for month, g in bad.groupby("month"):
        worst = g.sort_values("orders", ascending=False)
        rows.append({"month": month, "severity": "high" if len(g) >= 5 else "medium", "owner": "Seller success",
                     "title": f"{len(g)} seller{'s' if len(g) > 1 else ''} with 25%+ late or 30%+ bad reviews",
                     "detail": f"Together {int(g['orders'].sum()):,} orders this month. Biggest: seller "
                               f"{worst.iloc[0]['key'][:8]} ({int(worst.iloc[0]['orders'])} orders, "
                               f"{_fmt_pct(worst.iloc[0]['late_rate'])} late). Contact them before next month's peak.",
                     "metric": float(len(g)), "key": ",".join(g["key"].str[:8])})

    # 4. demand swings (commercial)
    total = _with_baseline(_monthly("'all'"), ["orders", "gmv", "cancel_rate"])
    for r in total.itertuples():
        if pd.notna(r.orders_base) and abs(r.orders / r.orders_base - 1) >= 0.25:
            up = r.orders > r.orders_base
            rows.append({"month": r.month, "severity": "medium" if up else "high",
                         "owner": "Commercial" if not up else "Operations",
                         "title": f"Orders {'up' if up else 'down'} {abs(r.orders / r.orders_base - 1) * 100:.0f}% vs. the last 3 months",
                         "detail": (f"{r.orders:,} orders. Make sure sellers and carriers have capacity: "
                                    "late deliveries rose in every past peak.") if up else
                                   (f"{r.orders:,} orders. Check traffic, conversion and stock in the top categories."),
                         "metric": r.orders / r.orders_base - 1, "key": "all"})
        if pd.notna(r.cancel_rate_base) and r.cancel_rate >= 0.02 and r.cancel_rate >= 1.5 * r.cancel_rate_base:
            rows.append({"month": r.month, "severity": "medium", "owner": "Operations",
                         "title": f"Cancellations rose to {r.cancel_rate * 100:.1f}%",
                         "detail": f"From {r.cancel_rate_base * 100:.1f}%. Look for unavailable stock and sellers not confirming orders.",
                         "metric": r.cancel_rate, "key": "all"})

    out = pd.DataFrame(rows)
    sev = {"high": 0, "medium": 1, "low": 2}
    return out.sort_values(["month", "severity", "metric"], key=lambda s: s.map(sev) if s.name == "severity" else s,
                           ascending=[True, True, False]).reset_index(drop=True)
