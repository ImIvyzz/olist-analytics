"""A tiny fake Olist export with the traps of the real one built in.

The real data is ~126 MB and can't live in the repo, so the tests run the actual SQL and
Python on these few hand-made rows, where the right answer is known:
- order o1 has 2 items AND 2 payments (the classic revenue double-count trap)
- o1 has two reviews; only the most recently answered one must survive
- o1 and o2 were bought on the same day by the same person (a split cart, not a repeat)
- o3 was handed to the carrier before it was bought (impossible timeline)
- o4 arrived on the promised calendar day, a few hours after midnight (not late)
- o5 was canceled and has no items
- the geolocation has exact duplicates and a point in Europe
"""
import pandas as pd
import pytest

from olist import config, db

ORDERS = [
    # order, customer, status, purchase, approved, carrier, delivered, estimated
    ("o1", "c1", "delivered", "2018-01-10 10:00", "2018-01-10 10:30", "2018-01-12 09:00", "2018-01-20 12:00", "2018-01-25"),
    ("o2", "c2", "delivered", "2018-01-10 15:00", "2018-01-10 15:20", "2018-01-15 09:00", "2018-01-30 12:00", "2018-01-25"),
    ("o3", "c3", "delivered", "2018-01-20 09:00", "2018-01-20 09:10", "2018-01-19 09:00", "2018-02-01 12:00", "2018-02-10"),
    ("o4", "c4", "delivered", "2018-02-01 09:00", "2018-02-01 09:10", "2018-02-03 09:00", "2018-02-26 15:00", "2018-02-26"),
    ("o5", "c5", "canceled", "2018-02-05 09:00", None, None, None, "2018-02-20"),
]


@pytest.fixture(scope="session")
def fixture_db(tmp_path_factory):
    raw = tmp_path_factory.mktemp("raw")
    pd.DataFrame(ORDERS, columns=["order_id", "customer_id", "order_status", "order_purchase_timestamp",
                                  "order_approved_at", "order_delivered_carrier_date",
                                  "order_delivered_customer_date", "order_estimated_delivery_date"]
                 ).to_csv(raw / "olist_orders_dataset.csv", index=False)
    pd.DataFrame([
        ("o1", 1, "p1", "s1", "2018-01-12 00:00", 100.0, 10.0),
        ("o1", 2, "p2", "s2", "2018-01-12 00:00", 50.0, 5.0),
        ("o2", 1, "p1", "s1", "2018-01-13 00:00", 80.0, 8.0),
        ("o3", 1, "p3", "s1", "2018-01-22 00:00", 30.0, 3.0),
        ("o4", 1, "p2", "s2", "2018-02-04 00:00", 60.0, 6.0),
    ], columns=["order_id", "order_item_id", "product_id", "seller_id", "shipping_limit_date", "price", "freight_value"]
    ).to_csv(raw / "olist_order_items_dataset.csv", index=False)
    pd.DataFrame([
        ("o1", 1, "credit_card", 3, 100.0), ("o1", 2, "voucher", 1, 65.0),
        ("o2", 1, "boleto", 1, 88.0), ("o3", 1, "credit_card", 1, 33.0), ("o4", 1, "credit_card", 2, 66.0),
    ], columns=["order_id", "payment_sequential", "payment_type", "payment_installments", "payment_value"]
    ).to_csv(raw / "olist_order_payments_dataset.csv", index=False)
    pd.DataFrame([
        ("r1", "o1", 2, None, "demorou", "2018-01-21", "2018-01-22 10:00"),
        ("r2", "o1", 5, None, "tudo certo", "2018-01-21", "2018-01-24 10:00"),
        ("r3", "o2", 1, None, "ainda não recebi o produto", "2018-01-26", "2018-01-27 10:00"),
        ("r4", "o3", 4, None, None, "2018-02-02", "2018-02-03 10:00"),
        ("r5", "o4", 5, None, "chegou antes do prazo", "2018-02-27", "2018-02-28 10:00"),
    ], columns=["review_id", "order_id", "review_score", "review_comment_title", "review_comment_message",
                "review_creation_date", "review_answer_timestamp"]).to_csv(raw / "olist_order_reviews_dataset.csv", index=False)
    pd.DataFrame([
        ("c1", "u1", "01001", "São Paulo", "SP"), ("c2", "u1", "01001", "sao paulo", "SP"),
        ("c3", "u1", "01001", "sao paulo", "SP"), ("c4", "u2", "20001", "rio de janeiro", "RJ"),
        ("c5", "u3", "99999", "nowhere", "AM"),
    ], columns=["customer_id", "customer_unique_id", "customer_zip_code_prefix", "customer_city", "customer_state"]
    ).to_csv(raw / "olist_customers_dataset.csv", index=False)
    pd.DataFrame([("s1", "01001", "sao paulo", "SP"), ("s2", "20001", "rio de janeiro", "RJ")],
                 columns=["seller_id", "seller_zip_code_prefix", "seller_city", "seller_state"]
                 ).to_csv(raw / "olist_sellers_dataset.csv", index=False)
    pd.DataFrame([
        ("p1", "cama_mesa_banho", 40, 300, 2, 500, 20, 10, 15),
        ("p2", "pc_gamer", 40, 300, 2, 1500, 30, 20, 20),
        ("p3", None, None, None, None, 0, 10, 10, 10),
    ], columns=["product_id", "product_category_name", "product_name_lenght", "product_description_lenght",
                "product_photos_qty", "product_weight_g", "product_length_cm", "product_height_cm", "product_width_cm"]
    ).to_csv(raw / "olist_products_dataset.csv", index=False)
    pd.DataFrame([("cama_mesa_banho", "bed_bath_table")],
                 columns=["product_category_name", "product_category_name_english"]
                 ).to_csv(raw / "product_category_name_translation.csv", index=False)
    pd.DataFrame([
        ("01001", -23.55, -46.63, "são paulo", "SP"), ("01001", -23.55, -46.63, "são paulo", "SP"),
        ("01001", -23.57, -46.65, "sao paulo", "SP"), ("01001", 40.0, -3.0, "madrid", "SP"),
        ("20001", -22.90, -43.20, "rio de janeiro", "RJ"),
    ], columns=["geolocation_zip_code_prefix", "geolocation_lat", "geolocation_lng", "geolocation_city", "geolocation_state"]
    ).to_csv(raw / "olist_geolocation_dataset.csv", index=False)
    pd.DataFrame([("m1", "2018-01-01", "lp1", "paid_search"), ("m2", "2018-01-05", "lp2", None),
                  ("m3", "2018-01-06", "lp3", "social")],
                 columns=["mql_id", "first_contact_date", "landing_page_id", "origin"]
                 ).to_csv(raw / "olist_marketing_qualified_leads_dataset.csv", index=False)
    pd.DataFrame([("m1", "s1", "sdr1", "sr1", "2018-01-08 10:00", "home_decor", "online_medium", "cat",
                   None, None, None, "reseller", None, 0.0)],
                 columns=["mql_id", "seller_id", "sdr_id", "sr_id", "won_date", "business_segment", "lead_type",
                          "lead_behaviour_profile", "has_company", "has_gtin", "average_stock", "business_type",
                          "declared_product_catalog_size", "declared_monthly_revenue"]
                 ).to_csv(raw / "olist_closed_deals_dataset.csv", index=False)

    path = db.build_database(tmp_path_factory.mktemp("db") / "test.duckdb", raw)
    original = config.DB_PATH
    config.DB_PATH = path
    yield path
    config.DB_PATH = original
