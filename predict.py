"""Score orders with the saved models: the promise to show at checkout and the late risk.

    python predict.py --month 2018-07 --limit 10     # orders bought in a given month
    python predict.py --order-id <id> [<id> ...]     # specific orders

Needs the database (run_pipeline.py builds it) and the models in models/.
"""
import argparse

import joblib
import numpy as np
import pandas as pd

from olist import config, features, promise


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--month", help="YYYY-MM: score orders bought in this month")
    ap.add_argument("--order-id", nargs="+", help="score these orders")
    ap.add_argument("--limit", type=int, default=10)
    args = ap.parse_args()

    feats = features.build_features()
    if args.order_id:
        rows = feats[feats["order_id"].isin(args.order_id)]
    else:
        month = args.month or config.ANALYSIS_END[:7]
        rows = feats[feats["purchased_at"].dt.strftime("%Y-%m") == month].head(args.limit)
    if rows.empty:
        raise SystemExit("No matching orders.")

    engine = joblib.load(config.MODELS_DIR / "promise_engine.joblib")
    late = joblib.load(config.MODELS_DIR / "late_risk.joblib")
    out = pd.DataFrame({
        "order_id": rows["order_id"].str[:12],
        "route": rows["route"].astype(str),
        "olist_promise_days": rows["olist_promised_days"],
        "engine_promise_days": promise.promise_days(engine, rows),
        "late_risk": np.round(late["model"].predict_proba(rows[late["features"]])[:, 1], 3),
        "actual_days": rows["delivery_days"],
    })
    out["flag"] = np.where(out["late_risk"] >= late["threshold"], "act", "")
    print(out.to_string(index=False))
    print(f"\nPromise engine trained until {engine['trained_until']}, calibrated on {engine['calibrated_on']} "
          f"(late target {engine['late_target']:.0%}). Late-risk threshold {late['threshold']:.2f}.")


if __name__ == "__main__":
    main()
