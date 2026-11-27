"""Tests on the fixture export (see conftest.py): each one guards a specific trap in this data."""
import math

import numpy as np
import pandas as pd
import pytest

from olist import customers, db, export, features, forecast, metrics, promise, quality, risk


def facts(fixture_db) -> pd.DataFrame:
    return db.query("SELECT * FROM order_facts ORDER BY order_id").set_index("order_id")


# --- cleaning ---------------------------------------------------------------------------

def test_revenue_is_not_double_counted(fixture_db):
    """o1 has 2 items and 2 payments: a row-level join would count it 4 times."""
    o1 = facts(fixture_db).loc["o1"]
    assert o1["items_value"] == 150 and o1["freight_value"] == 15
    assert o1["paid_value"] == 165 and o1["n_items"] == 2
    assert o1["main_seller_id"] == "s1"          # seller of the most expensive item


def test_one_review_per_order_keeps_the_latest(fixture_db):
    f = facts(fixture_db)
    assert db.query("SELECT count(*) n FROM order_reviews WHERE order_id = 'o1'")["n"][0] == 1
    assert f.loc["o1", "review_score"] == 5     # r2 was answered after r1


def test_late_is_judged_on_calendar_days(fixture_db):
    f = facts(fixture_db)
    assert bool(f.loc["o2", "is_late"]) and f.loc["o2", "days_vs_promise"] == 5
    assert not bool(f.loc["o4", "is_late"])      # delivered 15:00 on the promised day


def test_impossible_timelines_are_flagged_not_dropped(fixture_db):
    f = facts(fixture_db)
    assert bool(f.loc["o3", "has_dq_issue"])     # handed to carrier before purchase
    assert len(f) == 5                            # nothing silently removed


def test_canceled_orders_are_not_sales(fixture_db):
    f = facts(fixture_db)
    assert not bool(f.loc["o5", "is_sale"]) and pd.isna(f.loc["o5", "n_items"])


def test_geolocation_dedup_and_bounding_box(fixture_db):
    g = db.query("SELECT * FROM geo_zip WHERE zip_prefix = '01001'").iloc[0]
    assert g["raw_points"] == 2                   # 4 rows: 1 exact duplicate, 1 point in Madrid
    assert math.isclose(g["lat"], -23.56, abs_tol=1e-9)


def test_products_categories_and_weights(fixture_db):
    p = db.query("SELECT * FROM products").set_index("product_id")
    assert p.loc["p2", "category"] == "pc_gamer"  # missing from the translation file
    assert p.loc["p3", "category"] == "unknown" and pd.isna(p.loc["p3", "weight_g"])


def test_funnel_fields_cleaned(fixture_db):
    assert db.query("SELECT origin FROM leads WHERE mql_id = 'm2'")["origin"][0] == "unknown"
    assert pd.isna(db.query("SELECT declared_monthly_revenue v FROM closed_deals")["v"][0])


# --- quality report ---------------------------------------------------------------------

def test_quality_checks_find_the_planted_problems(fixture_db):
    checks = quality.run_checks().set_index("issue")["rows_affected"]
    assert checks["Exact duplicate rows"] == 1
    assert checks["Points outside Brazil"] == 1
    assert checks["Handed to the carrier before the purchase"] == 1
    assert checks["Orders with more than one review"] == 1
    assert checks["Joining items to payments row by row multiplies revenue"] == 1


# --- analysis ---------------------------------------------------------------------------

def test_same_day_orders_are_not_a_repeat_purchase(fixture_db):
    c = customers.customer_table().set_index("customer_unique_id")
    assert c.loc["u1", "orders"] == 3            # o1, o2 (same day) and o3 ten days later
    assert c.loc["u1", "purchase_days"] == 2
    assert c.loc["u1", "days_to_second"] == 10   # not 0: the same-day order doesn't count


def test_monthly_kpis(fixture_db):
    m = metrics.monthly_kpis().set_index("month")
    jan, feb = m.loc[pd.Timestamp("2018-01-01")], m.loc[pd.Timestamp("2018-02-01")]
    assert jan["orders"] == 3 and jan["gmv"] == 260
    assert feb["orders"] == 1 and feb["cancel_rate"] == 0.5


def test_wilson_interval_stays_in_bounds():
    lo, hi = customers.wilson_interval(0, 10)
    assert lo == 0 and 0 < hi < 0.35


# --- models -----------------------------------------------------------------------------

def test_history_features_only_use_finished_deliveries():
    """a2 was bought before a3 but delivered after it: a3 must not 'know' a2 was late."""
    t = pd.Timestamp
    df = pd.DataFrame({
        "order_id": ["a1", "a2", "a3", "a4"], "seller": "A",
        "purchased_at": [t("2018-01-01"), t("2018-01-02"), t("2018-01-10"), t("2018-01-25")],
        "delivered_at": [t("2018-01-05"), t("2018-01-20"), t("2018-01-15"), t("2018-01-30")],
        "is_delivered": True, "has_dq_issue": False,
        "delivery_days": [4, 18, 5, 5], "late": [False, True, False, False], "handling_days": [1.0, 2.0, 1.0, 1.0],
    }).set_index("order_id", drop=False)
    s = features._prior_stats(df, "seller", "prior")
    assert s.loc["a3", "prior_deliveries"] == 1 and s.loc["a3", "prior_late_rate"] == 0
    assert s.loc["a4", "prior_deliveries"] == 3 and math.isclose(s.loc["a4", "prior_late_rate"], 1 / 3)
    assert s.loc["a1", "prior_deliveries"] == 0


def test_conformal_shift_reaches_the_target_coverage():
    rng = np.random.default_rng(0)
    y, pred = rng.gamma(2, 5, 5000), np.full(5000, 8.0)
    shift = promise.conformal_shift(y[:2500], pred[:2500], late_target=0.1)
    late = (y[2500:] > pred[2500:] + shift).mean()
    assert abs(late - 0.1) < 0.02


def test_promises_are_whole_days_with_a_floor():
    assert list(promise.to_promise(np.array([0.2, 3.1, 7.0]))) == [2, 4, 7]


def test_net_savings_and_unprofitable_actions():
    y, flagged = np.array([1, 0, 1]), np.array([1, 1, 0])
    assert math.isclose(risk.net_savings(y, flagged, cost_action=5, cost_late=25, effectiveness=0.5), 2.5)
    # with an expensive action nothing is worth flagging: the sweep must say so, not pick a threshold
    sweep = risk.cost_sweep(np.array([0, 1, 0, 0]), np.array([0.1, 0.2, 0.3, 0.1]),
                            np.array([0, 1]), np.array([0.2, 0.3]), action_costs=(50.0,))
    assert sweep.loc[0, "threshold"] is None and sweep.loc[0, "test_net_savings"] == 0


def test_forecast_accuracy_metric():
    bt = pd.DataFrame({"method": ["m", "m"], "actual": [100, 100], "forecast": [90, 120], "step": [1, 1]})
    acc = forecast.accuracy(bt)
    assert math.isclose(acc.loc["m", "wape"], 0.15) and math.isclose(acc.loc["m", "bias"], 0.05)


# --- app export -------------------------------------------------------------------------

def test_export_is_json_safe():
    df = pd.DataFrame({"a": [np.int64(1), np.int64(2)], "b": [np.nan, 0.123456789],
                       "c": [pd.Timestamp("2018-01-01"), pd.NaT]})
    rows = export.records(df)
    assert rows[0] == {"a": 1, "b": None, "c": "2018-01-01"}
    assert rows[1]["b"] == 0.1235 and rows[1]["c"] is None
