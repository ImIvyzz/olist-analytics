"""Run the whole project end to end: database, quality report, analysis, models and app data.

    python run_pipeline.py            # uses the tuned hyperparameters saved in models/
    python run_pipeline.py --tune     # re-run the hyperparameter searches first (~5 min)
"""
import argparse
import json
import time
import warnings

import numpy as np
import pandas as pd

from olist import (actions, config, customers, db, export, features, forecast, funnel, logistics, metrics,
                   orderbook, promise, quality, reviews, risk, stories)
from olist.features import FEATURES

# Portuguese words in the review-term analysis, glossed for English readers
GLOSS = {
    "recebi": "I received", "comprei": "I bought", "veio": "it came", "recebi produto": "I received the product",
    "agora": "now", "apenas": "only", "dois": "two", "pedido": "order", "nada": "nothing", "quero": "I want",
    "contato": "contact", "outro": "another", "nem": "not even", "dia": "day", "aguardando": "waiting",
    "prazo": "deadline", "antes": "before", "bom": "good", "recomendo": "I recommend",
    "antes prazo": "before the deadline", "tudo": "everything", "otimo": "great", "super": "super",
    "chegou antes": "arrived early", "entrega": "delivery", "rapida": "fast", "excelente": "excellent",
    "chegou": "arrived", "rapido": "fast", "qualidade": "quality", "produto": "product", "entregue": "delivered",
    "ainda": "still", "nao recebi": "didn't receive", "loja": "store", "vendedor": "seller",
}


def step(msg: str) -> float:
    print(f"\n== {msg}")
    return time.time()


def load_params(name: str) -> dict:
    return json.loads((config.MODELS_DIR / f"{name}.json").read_text())


def save_params(name: str, params: dict) -> None:
    config.MODELS_DIR.mkdir(exist_ok=True)
    (config.MODELS_DIR / f"{name}.json").write_text(json.dumps(params, indent=2))


def main(tune: bool) -> None:
    warnings.filterwarnings("ignore")
    t0 = step("1. Database")
    db.build_database()

    step("2. Data quality")
    checks, profile = quality.run_checks(), quality.table_profile()
    config.REPORTS_DIR.mkdir(exist_ok=True)
    (config.REPORTS_DIR / "data_quality.md").write_text(quality.to_markdown(checks, profile), encoding="utf-8")
    export.write("quality", {"meta": export.meta(), "checks": export.records(checks), "tables": export.records(profile)})
    print(f"{len(checks)} checks, {int((checks.rows_affected > 0).sum())} with findings")

    step("3. Business overview and recommended actions")
    months = metrics.monthly_kpis()
    acts = actions.build_actions()
    month_list = pd.to_datetime(months["month"]).dt.strftime("%Y-%m-%d").tolist()
    states = pd.concat([metrics.by_state(m).assign(month=m) for m in month_list], ignore_index=True)
    sellers = metrics.by_seller(min_orders=1)
    export.write("overview", {
        "meta": export.meta(), "months": export.records(months), "actions": export.records(acts),
        "states": export.records(states), "categories": export.records(metrics.by_category()),
        "seller_concentration": metrics.concentration(sellers["gmv"]), "sellers_active": len(sellers),
    })

    step("4. Customers")
    cust = customers.customer_table()
    seg = customers.segments(cust)
    cohorts = customers.cohort_retention()
    cohorts.index = cohorts.index.strftime("%Y-%m")
    export.write("customers", {
        "meta": export.meta(), "customers": len(cust),
        "repeat_rate": float((cust["purchase_days"] > 1).mean()),
        "multi_order_rate": float((cust["orders"] > 1).mean()),
        "median_days_to_second": float(cust["days_to_second"].median()),
        "segments": export.records(customers.segment_summary(seg).reset_index()),
        "cohorts": {"rows": cohorts.index.tolist(), "sizes": cohorts["customers"].tolist(),
                    "matrix": [[export._clean(v) for v in row] for row in cohorts.drop(columns="customers").to_numpy()]},
        "repeat_drivers": export.records(customers.repeat_drivers(cust)),
    })

    step("5. Logistics and reviews")
    rv = reviews.reviews_frame()
    terms = reviews.distinctive_terms(rv).assign(gloss=lambda d: d["term"].map(GLOSS))
    export.write("reviews", {
        "meta": export.meta(), "themes": export.records(reviews.theme_summary(rv)), "terms": export.records(terms),
        "score_by_delay": export.records(reviews.score_by_delay()),
        "score_distribution": export.records(rv["review_score"].value_counts(normalize=True).sort_index()
                                             .rename("share").rename_axis("score").reset_index()),
    })

    # the human side of the same numbers: what customers write, in their words
    export.write("voices", {"meta": export.meta(), "phrases": export.records(reviews.delivery_phrases(rv)),
                            "story": {k: export._clean(v) for k, v in stories.story().items()},
                            "voices": [{k: export._clean(v) for k, v in r.items()} for r in stories.voices()]})

    step("6. Seller funnel")
    leads = funnel.lead_table()
    sr = funnel.by_dimension(leads, "sr_id", min_won=15)
    sr["sr_id"] = "SR-" + sr["sr_id"].str[:4]
    export.write("funnel", {
        "meta": export.meta(), "totals": {k: export._clean(v) for k, v in funnel.funnel_totals(leads).items()},
        "by_origin": export.records(funnel.by_dimension(leads, "origin")),
        "by_sales_rep": export.records(sr),
        "by_segment": export.records(funnel.by_dimension(leads, "business_segment", min_won=25)),
    })

    step("7. Features (leakage-free history)")
    feats = features.build_features()
    frame = features.model_frame(feats)

    step("8. Delivery promise engine")
    if tune:
        p_params, _ = promise.tune(frame[frame["purchased_at"] < "2018-01-01"])
        save_params("promise_params", p_params)
    p_params = load_params("promise_params")
    bt = promise.backtest(frame, p_params)
    summary = promise.summarise(bt)
    chosen = 0.10
    engine = bt[(bt["policy"] == "Promise engine (GBM)") & (bt["late_target"] == chosen)]
    olist = bt[bt["policy"] == "Olist (actual)"]
    sample = (engine.merge(olist[["order_id", "promise"]].rename(columns={"promise": "olist"}), on="order_id")
                    .sample(40, random_state=config.RANDOM_STATE)[["month", "customer_state", "delivery_days", "olist", "promise"]])
    promise.fit_production(frame, p_params)
    export.write("delivery", {
        "meta": export.meta(), "chosen_target": chosen,
        "promise_gap": export.records(logistics.promise_gap()),
        "late_attribution": export.records(logistics.late_attribution()),
        "routes": export.records(logistics.by_route().head(15)),
        "monthly_late": export.records(logistics.monthly_late()),
        "engine_summary": export.records(summary),
        "matched": export.records(promise.matched_comparison(bt)),
        "frontier_at_olist": {pol: promise.frontier_at(bt, pol, olist["late"].mean())
                              for pol in ["One promise for all", "Route table", "Promise engine (GBM)"]},
        "olist_test": {"late_rate": olist["late"].mean(), "avg_promise": olist["promise"].mean(), "orders": len(olist)},
        "by_state": export.records(promise.reliability_by_state(bt, "Promise engine (GBM)", chosen).reset_index()),
        "by_month": export.records(engine.groupby("month").agg(late_rate=("late", "mean"), avg_promise=("promise", "mean"),
                                                                olist_promise=("olist_promise", "mean")).reset_index()
                                   .merge(olist.groupby("month")["late"].mean().rename("olist_late_rate").reset_index())),
        "examples": export.records(sample),
    })
    print(promise.matched_comparison(bt)[["policy", "late_rate", "avg_promise", "days_shorter_than_olist"]].to_string())

    step("9. Late-risk model")
    sp = features.split(frame)
    if tune:
        search = risk.tune_gbm(sp["train"])
        save_params("risk_params", search.best_params_)
    r_params = load_params("risk_params")
    gbm = risk.HistGradientBoostingClassifier(categorical_features="from_dtype", early_stopping=False,
                                              random_state=config.RANDOM_STATE, **r_params)
    gbm.fit(sp["train"][FEATURES], sp["train"]["late"].astype(int))
    logit = risk.logistic_baseline().fit(sp["train"][FEATURES], sp["train"]["late"].astype(int))
    gbm_calibrated = risk.calibrate(gbm, sp["valid"])
    y_valid = sp["valid"]["late"].astype(int).to_numpy()
    y_test = sp["test"]["late"].astype(int).to_numpy()
    # model selection happens on the validation months, never on test
    selection = pd.DataFrame({
        "Logistic regression": risk.evaluate(y_valid, logit.predict_proba(sp["valid"][FEATURES])[:, 1]),
        "Gradient boosting (tuned)": risk.evaluate(y_valid, gbm.predict_proba(sp["valid"][FEATURES])[:, 1]),
    }).T.rename_axis("model").reset_index()
    chosen_model = selection.sort_values("pr_auc", ascending=False).iloc[0]["model"]
    final = logit if chosen_model == "Logistic regression" else gbm
    probs = {"Logistic regression": logit.predict_proba(sp["test"][FEATURES])[:, 1],
             "Gradient boosting (tuned)": gbm.predict_proba(sp["test"][FEATURES])[:, 1],
             "Gradient boosting, calibrated on Feb-Mar": gbm_calibrated.predict_proba(sp["test"][FEATURES])[:, 1]}
    evals = pd.DataFrame({k: risk.evaluate(y_test, p) for k, p in probs.items()}).T.rename_axis("model").reset_index()
    p_valid = final.predict_proba(sp["valid"][FEATURES])[:, 1]
    p_test = final.predict_proba(sp["test"][FEATURES])[:, 1]
    sweep = risk.cost_sweep(y_valid, p_valid, y_test, p_test)
    threshold, thr_table = risk.best_threshold(y_valid, p_valid)
    deciles = (pd.DataFrame({"p": p_test, "y": y_test}).assign(decile=lambda d: pd.qcut(d["p"].rank(method="first"), 10, labels=False))
                 .groupby("decile").agg(orders=("y", "size"), late_rate=("y", "mean"), mean_p=("p", "mean"))
                 .sort_index(ascending=False).reset_index())
    risk_metrics = evals.set_index("model").loc[chosen_model].to_dict()
    risk.save(final, threshold, risk_metrics)
    export.write("risk", {
        "meta": export.meta(), "chosen_model": chosen_model,
        "selection": export.records(selection), "models": export.records(evals),
        "reliability": export.records(risk.reliability(y_test, p_test)),
        "reliability_gbm_calibrated": export.records(risk.reliability(y_test, probs["Gradient boosting, calibrated on Feb-Mar"])),
        "importance": export.records(risk.importance(final, sp["test"])),
        "cost_sweep": export.records(sweep),
        "test": {"orders": int(len(y_test)), "late_rate": float(y_test.mean()),
                 "mean_predicted": float(p_test.mean())},
        "deciles": export.records(deciles),
        "assumptions": {"cost_action": config.COST_PROACTIVE_ACTION, "cost_late": config.COST_LATE_ORDER,
                        "effectiveness": config.ACTION_EFFECTIVENESS},
        "split": {k: {"orders": len(v), "late_rate": float(v["late"].mean()),
                      "from": v["purchased_at"].min().strftime("%Y-%m-%d"), "to": v["purchased_at"].max().strftime("%Y-%m-%d")}
                  for k, v in sp.items()},
    })
    print(evals.to_string(index=False))
    # order book for the app: test-month orders with both promises and the checkout risk score
    export.write("orders", orderbook.build(feats, final, engine))

    step("10. Weekly forecast")
    weekly = forecast.weekly_orders()
    fbt = forecast.backtest(weekly)
    acc = forecast.accuracy(fbt)
    export.write("forecast", {
        "meta": export.meta(), "weekly": export.records(weekly.rename("orders").rename_axis("week").reset_index()),
        "accuracy": export.records(acc.reset_index()), "best": acc.index[0],
        "ahead": export.records(forecast.forecast_ahead(weekly, acc.index[0], 8, fbt)),
    })
    print(f"\nDone in {time.time() - t0:.0f} s. App data in {config.APP_DATA_DIR}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tune", action="store_true", help="re-run the hyperparameter searches")
    main(ap.parse_args().tune)
