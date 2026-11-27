"""Real customer voices for the app: one late order told as a story, and a few review comments in the
customers' own words.

The comments are real, anonymised reviews from the Olist dataset, picked by hand for being short and typical
of their group (late with 1 star, early with 5 stars). The English lines are my translations; the app always
shows the Portuguese original beside them.
"""
import pandas as pd

from olist import db

# one late order, told from purchase to review: a present that missed its date (Bahia, May 2018)
STORY_ORDER = "2815a204994b6f6e3eece71ab035d5ae"
STORY_EN = "This product was a present for my wife. Unfortunately, it still hasn't arrived."

# review_id -> English translation
VOICES = {
    "a5510f97c58b6b720d1dd57f070cad96": "I haven't received my product, and nobody has explained the delay.",
    "edbcb4e64a7459c916c159e9283b9517": "I don't know what happened, or even when it will be delivered.",
    "3d2eb84738ec67cee204e322b2294ab5": "I want to cancel this purchase: the deadline has passed.",
    "9b379a0384924da4b9b2cf7089bb0463": "The product arrived before the deadline. I'm very happy.",
    "d893c91bbe3a17088ad854621e32f40e": "Before the deadline and all fine. I'll buy again.",
    "7968fb23803c69d0dbb64ddc0e6637ea": "It arrived before the deadline, just like the photo. I loved it.",
}


def _clean(text: str) -> str:
    return " ".join(str(text).split())


def story() -> dict:
    r = db.query(f"""
        SELECT f.order_id, f.customer_city, f.customer_state, f.seller_state, f.main_category, f.order_value,
               f.purchased_at::DATE AS purchased, f.carrier_at::DATE AS handed_to_carrier,
               f.estimated_at::DATE AS promised, f.delivered_at::DATE AS delivered,
               round(f.promised_days) AS promised_days, round(f.delivery_days) AS delivery_days,
               f.days_vs_promise, rv.review_score, rv.review_comment_message AS text_pt
        FROM order_facts f JOIN order_reviews rv USING (order_id)
        WHERE f.order_id = '{STORY_ORDER}'
    """).iloc[0]
    out = {k: (v.strftime("%Y-%m-%d") if isinstance(v, pd.Timestamp) else v) for k, v in r.items()}
    out.update(id=STORY_ORDER[:10], text_pt=_clean(out["text_pt"]), text_en=STORY_EN)
    return out


def voices() -> list[dict]:
    ids = ", ".join(f"'{i}'" for i in VOICES)
    df = db.query(f"""
        SELECT rv.review_id, rv.review_score, rv.review_comment_message AS text_pt,
               f.customer_city, f.customer_state, f.main_category, f.days_vs_promise
        FROM order_reviews rv JOIN order_facts f USING (order_id)
        WHERE rv.review_id IN ({ids})
    """)
    df["text_pt"] = df["text_pt"].map(_clean)
    df["text_en"] = df["review_id"].map(VOICES)
    df["side"] = df["days_vs_promise"].gt(0).map({True: "late", False: "early"})
    return df.drop(columns="review_id").sort_values(["side", "days_vs_promise"], ascending=[False, False]).to_dict("records")
