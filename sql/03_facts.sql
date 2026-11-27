-- 03_facts.sql
-- order_facts: one row per order with everything the analysis and the models need.
-- Items are aggregated first, then joined 1:1, so no value is ever double counted.

CREATE OR REPLACE TABLE order_item_summary AS
SELECT
    i.order_id,
    count(*)                                   AS n_items,
    count(DISTINCT i.product_id)               AS n_products,
    count(DISTINCT i.seller_id)                AS n_sellers,
    sum(i.price)                               AS items_value,
    sum(i.freight_value)                       AS freight_value,
    -- the seller and category of the most expensive item stand for the order
    arg_max(i.seller_id, i.price)              AS main_seller_id,
    arg_max(p.category, i.price)               AS main_category,
    max(i.shipping_limit_date)                 AS shipping_limit_date,
    sum(p.weight_g)                            AS weight_g,
    sum(p.volume_cm3)                          AS volume_cm3,
    avg(p.photos_qty)                          AS avg_photos
FROM order_items i
LEFT JOIN products p USING (product_id)
GROUP BY 1;

CREATE OR REPLACE TABLE order_facts AS
SELECT
    o.order_id,
    o.customer_id,
    c.customer_unique_id,
    c.state                                     AS customer_state,
    c.city                                      AS customer_city,
    c.lat                                       AS customer_lat,
    c.lng                                       AS customer_lng,
    o.order_status,
    o.is_sale,
    o.is_delivered,
    o.order_purchase_timestamp                  AS purchased_at,
    date_trunc('month', o.order_purchase_timestamp)::DATE AS purchase_month,
    o.order_approved_at                         AS approved_at,
    o.order_delivered_carrier_date              AS carrier_at,
    o.order_delivered_customer_date             AS delivered_at,
    o.order_estimated_delivery_date             AS estimated_at,

    s.n_items, s.n_products, s.n_sellers,
    s.items_value, s.freight_value,
    s.items_value + s.freight_value             AS order_value,
    s.freight_value / nullif(s.items_value, 0)  AS freight_ratio,
    s.main_seller_id,
    sl.state                                    AS seller_state,
    sl.lat                                      AS seller_lat,
    sl.lng                                      AS seller_lng,
    s.main_category,
    s.weight_g, s.volume_cm3, s.avg_photos,
    s.shipping_limit_date,

    pay.paid_value, pay.n_payments, pay.main_payment_type, pay.installments, pay.used_voucher,

    -- great-circle distance between customer and main seller (km)
    2 * 6371 * asin(sqrt(
        power(sin(radians(c.lat - sl.lat) / 2), 2) +
        cos(radians(sl.lat)) * cos(radians(c.lat)) * power(sin(radians(c.lng - sl.lng) / 2), 2)
    ))                                          AS distance_km,
    c.state = sl.state                          AS same_state,

    -- the promise made at checkout and what actually happened, in days
    date_diff('second', o.order_purchase_timestamp, o.order_estimated_delivery_date) / 86400.0 AS promised_days,
    date_diff('second', o.order_purchase_timestamp, o.order_delivered_customer_date) / 86400.0 AS delivery_days,
    date_diff('second', o.order_purchase_timestamp, o.order_approved_at) / 3600.0              AS approval_hours,
    date_diff('second', o.order_approved_at, o.order_delivered_carrier_date) / 86400.0         AS seller_handling_days,
    date_diff('second', o.order_delivered_carrier_date, o.order_delivered_customer_date) / 86400.0 AS carrier_transit_days,

    -- late = delivered on a calendar day after the promised one (the promise has no time of day)
    CASE WHEN o.is_delivered THEN o.order_delivered_customer_date::DATE > o.order_estimated_delivery_date::DATE END AS is_late,
    CASE WHEN o.is_delivered THEN date_diff('day', o.order_estimated_delivery_date::DATE, o.order_delivered_customer_date::DATE) END AS days_vs_promise,
    -- did the seller hand the parcel over after the deadline the platform gave them?
    CASE WHEN o.order_delivered_carrier_date IS NOT NULL THEN o.order_delivered_carrier_date > s.shipping_limit_date END AS seller_shipped_late,

    r.review_score,
    r.has_comment,
    r.review_comment_message,
    r.review_creation_date,

    -- timeline problems found in the quality report; models exclude these rows
    o.dq_carrier_before_purchase OR o.dq_delivered_before_carrier OR o.dq_delivered_without_date
        OR o.dq_canceled_but_delivered OR coalesce(r.dq_review_before_purchase, false) AS has_dq_issue
FROM orders o
LEFT JOIN customers c          USING (customer_id)
LEFT JOIN order_item_summary s USING (order_id)
LEFT JOIN sellers sl           ON sl.seller_id = s.main_seller_id
LEFT JOIN order_payments pay   USING (order_id)
LEFT JOIN order_reviews r      USING (order_id);
