-- 02_clean.sql
-- One clean table per entity. Every fix here answers a finding in the data quality
-- report (reports/data_quality.md); rows are flagged rather than silently dropped.

-- Geolocation: 1,000,163 rows for 19,015 zip prefixes, 26% exact duplicates and a few
-- points outside Brazil. Collapse to one point per prefix with the median, which is
-- robust to the remaining outliers.
CREATE OR REPLACE TABLE geo_zip AS
SELECT
    geolocation_zip_code_prefix          AS zip_prefix,
    median(geolocation_lat)              AS lat,
    median(geolocation_lng)              AS lng,
    count(*)                             AS raw_points
FROM (SELECT DISTINCT * FROM raw_geolocation)
WHERE geolocation_lat BETWEEN {lat_min} AND {lat_max}
  AND geolocation_lng BETWEEN {lng_min} AND {lng_max}
GROUP BY 1;

-- Customers: customer_id is a per-order key; customer_unique_id is the person.
CREATE OR REPLACE TABLE customers AS
SELECT
    c.customer_id,
    c.customer_unique_id,
    c.customer_zip_code_prefix           AS zip_prefix,
    lower(trim(strip_accents(c.customer_city))) AS city,
    upper(trim(c.customer_state))        AS state,
    g.lat, g.lng
FROM raw_customers c
LEFT JOIN geo_zip g ON g.zip_prefix = c.customer_zip_code_prefix;

CREATE OR REPLACE TABLE sellers AS
SELECT
    s.seller_id,
    s.seller_zip_code_prefix             AS zip_prefix,
    lower(trim(strip_accents(s.seller_city))) AS city,
    upper(trim(s.seller_state))          AS state,
    g.lat, g.lng
FROM raw_sellers s
LEFT JOIN geo_zip g ON g.zip_prefix = s.seller_zip_code_prefix;

-- Products: translate categories (two are missing from the translation file), give the
-- 610 uncategorised products an explicit label, fix the column-name typos and treat a
-- weight of 0 g as unknown.
CREATE OR REPLACE TABLE products AS
SELECT
    p.product_id,
    coalesce(p.product_category_name, 'unknown')  AS category_pt,
    coalesce(t.product_category_name_english,
             CASE p.product_category_name
                 WHEN 'portateis_cozinha_e_preparadores_de_alimentos' THEN 'portable_kitchen_food_preparers'
                 WHEN 'pc_gamer' THEN 'pc_gamer'
             END,
             'unknown')                            AS category,
    p.product_name_lenght                          AS name_length,
    p.product_description_lenght                   AS description_length,
    p.product_photos_qty                           AS photos_qty,
    nullif(p.product_weight_g, 0)                  AS weight_g,
    p.product_length_cm                            AS length_cm,
    p.product_height_cm                            AS height_cm,
    p.product_width_cm                             AS width_cm,
    p.product_length_cm * p.product_height_cm * p.product_width_cm AS volume_cm3
FROM raw_products p
LEFT JOIN raw_category_translation t USING (product_category_name);

-- Orders: keep every order, add flags for the impossible timelines found in the report
CREATE OR REPLACE TABLE orders AS
SELECT
    o.*,
    o.order_status NOT IN ('canceled', 'unavailable')                          AS is_sale,
    o.order_status = 'delivered' AND o.order_delivered_customer_date IS NOT NULL AS is_delivered,
    o.order_delivered_carrier_date < o.order_purchase_timestamp                AS dq_carrier_before_purchase,
    o.order_delivered_customer_date < o.order_delivered_carrier_date           AS dq_delivered_before_carrier,
    o.order_status = 'delivered' AND o.order_delivered_customer_date IS NULL   AS dq_delivered_without_date,
    o.order_status = 'canceled' AND o.order_delivered_customer_date IS NOT NULL AS dq_canceled_but_delivered
FROM raw_orders o;

CREATE OR REPLACE TABLE order_items AS
SELECT *, price + freight_value AS item_total FROM raw_order_items;

-- Payments: one row per order. Never join raw payments to items directly: an order with
-- 2 items and 2 payments would count its revenue 4 times.
CREATE OR REPLACE TABLE order_payments AS
SELECT
    order_id,
    sum(payment_value)                                        AS paid_value,
    count(*)                                                  AS n_payments,
    arg_max(payment_type, payment_value)                      AS main_payment_type,
    max(payment_installments)                                 AS installments,
    bool_or(payment_type = 'voucher')                         AS used_voucher
FROM raw_order_payments
GROUP BY 1;

-- Reviews: 547 orders have more than one review. Keep the most recently answered one.
-- 789 review_ids are shared by several orders (one survey covering a multi-order
-- purchase), which is fine once the table is keyed by order.
CREATE OR REPLACE TABLE order_reviews AS
SELECT
    r.order_id,
    r.review_id,
    r.review_score,
    r.review_comment_title,
    r.review_comment_message,
    r.review_comment_message IS NOT NULL AND length(trim(r.review_comment_message)) > 0 AS has_comment,
    r.review_creation_date,
    r.review_answer_timestamp,
    r.review_creation_date < o.order_purchase_timestamp AS dq_review_before_purchase
FROM raw_order_reviews r
JOIN raw_orders o USING (order_id)
QUALIFY row_number() OVER (PARTITION BY r.order_id ORDER BY r.review_answer_timestamp DESC, r.review_id) = 1;

-- Sales funnel: lowercase the free-text categories; a missing origin becomes 'unknown'
-- (the source already uses that label for 1,099 leads).
CREATE OR REPLACE TABLE leads AS
SELECT
    mql_id,
    first_contact_date,
    landing_page_id,
    coalesce(lower(trim(origin)), 'unknown') AS origin
FROM raw_leads;

CREATE OR REPLACE TABLE closed_deals AS
SELECT
    d.mql_id, d.seller_id, d.sdr_id, d.sr_id, d.won_date,
    coalesce(d.business_segment, 'unknown')       AS business_segment,
    coalesce(d.lead_type, 'unknown')              AS lead_type,
    coalesce(d.lead_behaviour_profile, 'unknown') AS lead_behaviour_profile,
    coalesce(d.business_type, 'unknown')          AS business_type,
    -- 797 of 842 deals declare 0 revenue: the field is unreliable, keep it only when > 0
    nullif(d.declared_monthly_revenue, 0)         AS declared_monthly_revenue,
    d.won_date < l.first_contact_date             AS dq_won_before_contact
FROM raw_closed_deals d
LEFT JOIN raw_leads l USING (mql_id);
