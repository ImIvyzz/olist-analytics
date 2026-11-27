"""Paths, analysis window and the business assumptions used across the project."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
PROCESSED_DIR = ROOT / "data" / "processed"
DB_PATH = ROOT / "data" / "olist.duckdb"
SQL_DIR = ROOT / "sql"
REPORTS_DIR = ROOT / "reports"
FIGURES_DIR = REPORTS_DIR / "figures"
MODELS_DIR = ROOT / "models"
APP_DATA_DIR = ROOT / "docs" / "data"   # the app lives in docs/ so GitHub Pages can serve it

RANDOM_STATE = 42

# The raw data runs from Sep 2016 to Oct 2018, but the first months (4, 324, 0 and
# 1 orders) are almost empty, and daily orders fall from ~250 to near zero after
# 21 Aug 2018: the export was cut, the business didn't collapse. Monthly trends use
# complete months only; customer and funnel windows stop at the cutoff.
ANALYSIS_START = "2017-01-01"
ANALYSIS_END = "2018-07-31"   # last complete month (inclusive)
DATA_CUTOFF = "2018-08-21"    # last day with normal order volume (inclusive)

# Orders bought after this date may still be in transit when the data was exported,
# so the slow ones are missing (right-censoring). Delivery models stop here.
MODEL_PURCHASE_END = "2018-07-31"

# Time-based split for the delivery models: train on the past, test on the future.
TRAIN_END = "2018-01-31"       # train: Jan 2017 - Jan 2018
VALID_END = "2018-03-31"       # calibration / tuning: Feb - Mar 2018
# test: Apr - Jul 2018 (never seen while building the model)

# Brazil's bounding box, used to drop geolocation points that fall outside the country
BRAZIL_BBOX = {"lat_min": -33.8, "lat_max": 5.3, "lng_min": -74.0, "lng_max": -34.7}

# Business assumptions for the delivery-risk threshold. They're inputs, not results:
# change them to match a real cost structure.
COST_PROACTIVE_ACTION = 5.0     # BRL: e.g. an expedited-shipping upgrade or a proactive message + coupon
COST_LATE_ORDER = 25.0          # BRL: support contact, refunds/coupons and lost repeat business
ACTION_EFFECTIVENESS = 0.5      # share of a late order's cost the proactive action avoids

# Late-delivery target for the promise engine (share of orders allowed to arrive after the promised date)
PROMISE_TARGET_LATE_RATE = 0.05

# Colours shared with the rest of the portfolio
ORANGE = "#E4572E"   # problems, late, churn
BLUE = "#5880C0"     # on time, healthy
GREY = "#9CA3AF"
INK = "#18191D"
