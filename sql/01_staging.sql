-- 01_staging.sql
-- Load the 11 raw CSVs as-is, with explicit types. Nothing is fixed here: this layer
-- is the "before" picture that the data quality report is run against.
-- {raw} is replaced by the raw data folder at run time.

CREATE OR REPLACE TABLE raw_orders AS
SELECT * FROM read_csv('{raw}/olist_orders_dataset.csv', header = true, columns = {
    'order_id': 'VARCHAR', 'customer_id': 'VARCHAR', 'order_status': 'VARCHAR',
    'order_purchase_timestamp': 'TIMESTAMP', 'order_approved_at': 'TIMESTAMP',
    'order_delivered_carrier_date': 'TIMESTAMP', 'order_delivered_customer_date': 'TIMESTAMP',
    'order_estimated_delivery_date': 'TIMESTAMP'});

CREATE OR REPLACE TABLE raw_order_items AS
SELECT * FROM read_csv('{raw}/olist_order_items_dataset.csv', header = true, columns = {
    'order_id': 'VARCHAR', 'order_item_id': 'INTEGER', 'product_id': 'VARCHAR',
    'seller_id': 'VARCHAR', 'shipping_limit_date': 'TIMESTAMP',
    'price': 'DECIMAL(10,2)', 'freight_value': 'DECIMAL(10,2)'});

CREATE OR REPLACE TABLE raw_order_payments AS
SELECT * FROM read_csv('{raw}/olist_order_payments_dataset.csv', header = true, columns = {
    'order_id': 'VARCHAR', 'payment_sequential': 'INTEGER', 'payment_type': 'VARCHAR',
    'payment_installments': 'INTEGER', 'payment_value': 'DECIMAL(10,2)'});

CREATE OR REPLACE TABLE raw_order_reviews AS
SELECT * FROM read_csv('{raw}/olist_order_reviews_dataset.csv', header = true, columns = {
    'review_id': 'VARCHAR', 'order_id': 'VARCHAR', 'review_score': 'INTEGER',
    'review_comment_title': 'VARCHAR', 'review_comment_message': 'VARCHAR',
    'review_creation_date': 'TIMESTAMP', 'review_answer_timestamp': 'TIMESTAMP'});

-- Zip prefixes stay as text: as numbers they would lose their leading zeros
CREATE OR REPLACE TABLE raw_customers AS
SELECT * FROM read_csv('{raw}/olist_customers_dataset.csv', header = true, columns = {
    'customer_id': 'VARCHAR', 'customer_unique_id': 'VARCHAR',
    'customer_zip_code_prefix': 'VARCHAR', 'customer_city': 'VARCHAR', 'customer_state': 'VARCHAR'});

CREATE OR REPLACE TABLE raw_sellers AS
SELECT * FROM read_csv('{raw}/olist_sellers_dataset.csv', header = true, columns = {
    'seller_id': 'VARCHAR', 'seller_zip_code_prefix': 'VARCHAR',
    'seller_city': 'VARCHAR', 'seller_state': 'VARCHAR'});

CREATE OR REPLACE TABLE raw_products AS
SELECT * FROM read_csv('{raw}/olist_products_dataset.csv', header = true, columns = {
    'product_id': 'VARCHAR', 'product_category_name': 'VARCHAR',
    'product_name_lenght': 'INTEGER', 'product_description_lenght': 'INTEGER',   -- typos are in the source
    'product_photos_qty': 'INTEGER', 'product_weight_g': 'INTEGER',
    'product_length_cm': 'INTEGER', 'product_height_cm': 'INTEGER', 'product_width_cm': 'INTEGER'});

CREATE OR REPLACE TABLE raw_category_translation AS
SELECT * FROM read_csv('{raw}/product_category_name_translation.csv', header = true, columns = {
    'product_category_name': 'VARCHAR', 'product_category_name_english': 'VARCHAR'});

-- The city column of this file mixes spellings ("são paulo" / "sao paulo"); it is read but never used
CREATE OR REPLACE TABLE raw_geolocation AS
SELECT * FROM read_csv('{raw}/olist_geolocation_dataset.csv', header = true, columns = {
    'geolocation_zip_code_prefix': 'VARCHAR', 'geolocation_lat': 'DOUBLE', 'geolocation_lng': 'DOUBLE',
    'geolocation_city': 'VARCHAR', 'geolocation_state': 'VARCHAR'});

CREATE OR REPLACE TABLE raw_leads AS
SELECT * FROM read_csv('{raw}/olist_marketing_qualified_leads_dataset.csv', header = true, columns = {
    'mql_id': 'VARCHAR', 'first_contact_date': 'DATE', 'landing_page_id': 'VARCHAR', 'origin': 'VARCHAR'});

CREATE OR REPLACE TABLE raw_closed_deals AS
SELECT * FROM read_csv('{raw}/olist_closed_deals_dataset.csv', header = true, columns = {
    'mql_id': 'VARCHAR', 'seller_id': 'VARCHAR', 'sdr_id': 'VARCHAR', 'sr_id': 'VARCHAR',
    'won_date': 'TIMESTAMP', 'business_segment': 'VARCHAR', 'lead_type': 'VARCHAR',
    'lead_behaviour_profile': 'VARCHAR', 'has_company': 'BOOLEAN', 'has_gtin': 'BOOLEAN',
    'average_stock': 'VARCHAR', 'business_type': 'VARCHAR',
    'declared_product_catalog_size': 'DOUBLE', 'declared_monthly_revenue': 'DOUBLE'});
