"""Build and open the DuckDB database: raw tables, clean tables and order_facts."""
from pathlib import Path

import duckdb
import pandas as pd

from olist import config

SQL_FILES = ["01_staging.sql", "02_clean.sql", "03_facts.sql"]
RAW_FILES = [
    "olist_orders_dataset.csv", "olist_order_items_dataset.csv", "olist_order_payments_dataset.csv",
    "olist_order_reviews_dataset.csv", "olist_customers_dataset.csv", "olist_sellers_dataset.csv",
    "olist_products_dataset.csv", "product_category_name_translation.csv",
    "olist_geolocation_dataset.csv", "olist_marketing_qualified_leads_dataset.csv",
    "olist_closed_deals_dataset.csv",
]


def check_raw_files(raw_dir: Path | None = None) -> None:
    """Fail early, with a useful message, if the Kaggle files are not where they should be."""
    raw_dir = raw_dir or config.RAW_DIR
    missing = [f for f in RAW_FILES if not (raw_dir / f).exists()]
    if missing:
        raise FileNotFoundError(
            f"Missing {len(missing)} raw file(s) in {raw_dir}: {', '.join(missing)}. "
            "Download both Olist datasets from Kaggle and unzip them there (see README)."
        )


def _render(sql: str, raw_dir: Path) -> str:
    bbox = config.BRAZIL_BBOX
    # forward slashes keep the path valid inside a SQL string on Windows too
    return (sql.replace("{raw}", raw_dir.as_posix())
               .replace("{lat_min}", str(bbox["lat_min"])).replace("{lat_max}", str(bbox["lat_max"]))
               .replace("{lng_min}", str(bbox["lng_min"])).replace("{lng_max}", str(bbox["lng_max"])))


def build_database(db_path: Path | None = None, raw_dir: Path | None = None) -> Path:
    """Run the SQL layers in order and write the database file. Safe to re-run."""
    db_path, raw_dir = db_path or config.DB_PATH, raw_dir or config.RAW_DIR
    check_raw_files(raw_dir)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(db_path)) as con:
        for name in SQL_FILES:
            con.execute(_render((config.SQL_DIR / name).read_text(encoding="utf-8"), raw_dir))
    return db_path


def connect(db_path: Path | None = None, read_only: bool = True) -> duckdb.DuckDBPyConnection:
    # the path is looked up at call time, so tests can point config.DB_PATH at a small fixture database
    db_path = db_path or config.DB_PATH
    if not db_path.exists():
        raise FileNotFoundError(f"{db_path} not found: run `python run_pipeline.py` first.")
    return duckdb.connect(str(db_path), read_only=read_only)


def query(sql: str, db_path: Path | None = None) -> pd.DataFrame:
    """Run one query and return a DataFrame (the connection is closed afterwards)."""
    with connect(db_path) as con:
        return con.execute(sql).df()
