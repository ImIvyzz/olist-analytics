# Olist Ops: delivery promises, late-risk and marketplace analytics on 100k real orders

[![Tests](https://github.com/ImIvyzz/olist-analytics/actions/workflows/tests.yml/badge.svg)](https://github.com/ImIvyzz/olist-analytics/actions/workflows/tests.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-lightgrey)

**[Open the app →](https://imivyzz.github.io/olist-analytics/)** · **[Read the case study (PDF, 14 slides)](olist-case-study.pdf)** · an operations cockpit built from the raw export of Olist, a Brazilian marketplace: 11 messy CSV files in, KPIs, recommended actions, a delivery promise engine and a late-risk model out.

## Headline results

| Question | Answer |
|---|---|
| **Can Olist promise faster without more late deliveries?** | Yes. On 25,676 orders from months the models never saw (Apr–Jul 2018), the promise engine was late **3.3%** of the time vs. **4.0%** with Olist's promise, while promising **22.1 days instead of 24.1**. At exactly Olist's late rate it promises **3 days less (−12.6%)**. |
| **Is the current promise fair across Brazil?** | No. It is late 12.6% of the time in Bahia and 2.6% in São Paulo. The engine **halves the spread between states** (std 3.8 → 1.6 pts) by promising longer in the north-east and shorter in the south-east. |
| **What does a late delivery cost in reviews?** | Late orders average **2.3★ vs. 4.3★**; 62% get 1–2 stars. Arriving 1–3 days late already drops the average to 3.3★. |
| **Who is to blame?** | 72% of late orders had a seller who shipped on time: the carrier leg is where promises break. Sellers who ship late, though, are 4× as likely to be late. |
| **Can we spot late orders at checkout?** | The riskiest 10% of orders are late **3.8× as often** as average and hold 38% of all late orders. Acting on the score pays only for near-free actions (≤ R$0.50, e.g. an automatic message), not discounts. |
| **Do customers come back?** | Only **2.2%** buy again on a later day (not the 3% a naive count gives: a quarter of "repeat" orders are one cart split across sellers). A late first order cuts that by ~20%. |
| **Does seller acquisition work?** | 10.5% of 8,000 leads sign, but **57% of signed sellers make no sale in their first 90 days**: the bottleneck is onboarding, not sales. |

## What this project does differently

Most public work on this dataset predicts review scores or a yes/no "late" flag with a random split. This project:

1. **Changes the decision, not just the prediction.** A quantile gradient-boosting model plus split-conformal calibration sets each order's promise, backtested month by month the way it would run in production: train on old months, calibrate on the next three, skip the month whose deliveries aren't finished, promise the next one.
2. **Avoids leakage the usual way doesn't.** History features (a seller's past lateness, a route's past delivery times, the recent late rate in a state) only use orders already *delivered* before the purchase being scored, not merely *bought* before it. A brute-force test checks this.
3. **Lets the data pick the model.** A tuned gradient-boosting classifier lost to a logistic regression on the validation months and on the test months, so the simpler model ships.
4. **Reports the uncomfortable parts.** The forecast's 20% error, a calibration that got *worse* when fitted on a disrupted period, a funnel ranking that hides channels with too few deals, and why promising the minimum would backfire (customers reward "chegou antes do prazo", *arrived before the deadline*).
5. **Gets the basics right** where common notebooks don't:

| Trap in the raw data | What goes wrong if ignored | Handling |
|---|---|---|
| `customer_id` changes with every order | Everyone looks like a one-time buyer | Customers counted by `customer_unique_id` |
| Same-day orders by one person | Split carts counted as repeat purchases (3.0% vs. 2.2%) | Repeat = purchase on a later day |
| Orders with several items and several payments | Revenue counted several times in a row-level join | Payments aggregated to one row per order first |
| Export cut on 21 Aug 2018 (~250 → ~0 orders a day) | August shows a fake 20% drop | Trends use complete months; windows stop at the cutoff |
| 26% duplicate geolocation rows, points outside Brazil | Distorted distances | Deduplicated, bounded, one median point per zip prefix |
| Impossible timelines (e.g. shipped before bought) | Polluted delivery models | Flagged, kept in KPIs, excluded from models |

All 25 checks are in [`reports/data_quality.md`](reports/data_quality.md) and on the app's *Data quality* page.

## The app: one screen for managers, eight for analysts

- **Month at a glance.** Opens on one real order (a present to Bahia that arrived 6 days late, in the customer's own words) and what the promise engine would have changed. Then the month in four plain sentences, the alerts that need a decision, the phrases customers write most when an order is late vs. on time with 5 stars (ranked over 22,000 review comments, with counts), six real reviews, and the orders the risk model would flag. No jargon, no model metrics.
- **Orders.** All 26,271 orders from the test months (Apr–Jul 2018) in an interactive table: search, filter by status, state, category and late risk, sort, page, export to CSV. Each order opens a detail panel that compares Olist's promise, the engine's promise and the real delivery, and explains its risk score in one sentence.
- **Analyst pages.** Monthly KPIs, delivery promise, late-risk model, customers, seller funnel, reviews, forecast and data quality, with the methods behind each number.

The colours follow Olist's own palette (navy, royal blue, amber). This is an independent case study on Olist's public dataset, not affiliated with Olist.

## How it works

```
data/raw/*.csv (11 files, 1.56M rows)
   │  sql/01_staging.sql   explicit types, nothing fixed yet ("before")
   │  sql/02_clean.sql     one clean table per entity, problems flagged
   │  sql/03_facts.sql     order_facts: one row per order, no double counting
   ▼
DuckDB ──► olist/ (Python)
             quality · metrics · actions · customers · logistics · reviews · funnel
             features (leakage-free history) · promise (engine) · risk · forecast
   ▼
docs/data/*.json ──► docs/ (the app, static, GitHub Pages; orders.json = test-month order book)
models/*.joblib  ──► predict.py (score new orders)
```

## Repository

```
├── olist-case-study.pdf    # the findings as a 14-slide presentation
├── notebooks/olist_analysis.ipynb   # the analysis as a story, with every chart and table
├── run_pipeline.py        # everything, end to end (~2 min)
├── predict.py             # promise and late risk for given orders
├── sql/                   # staging, cleaning and the order fact table
├── olist/                 # analysis and modelling package
├── tests/                 # 18 tests on a synthetic export with the real traps planted
├── models/                # tuned hyperparameters and the trained models
├── reports/               # data quality report
└── docs/                  # the app (HTML, CSS, JS) and its JSON data
```

## Run it

1. Download [Brazilian E-Commerce Public Dataset by Olist](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) and [Marketing Funnel by Olist](https://www.kaggle.com/datasets/olistbr/marketing-funnel-olist) and unzip all 11 CSVs into `data/raw/` (they are 126 MB, so they aren't in the repo).
2. Then:

```bash
pip install -r requirements.txt     # Python 3.11+
python run_pipeline.py              # add --tune to redo the hyperparameter searches
pytest                              # runs without the Kaggle data
python predict.py --month 2018-07   # score orders with the saved models
cd docs && python -m http.server    # open http://localhost:8000
```

## Method notes

**Promise engine.** Target: days from purchase to delivery. A `HistGradientBoostingRegressor` with quantile loss (τ = 0.9, tuned by time-series cross-validation on pinball loss) predicts a high quantile per order from 35 checkout-time features. A split-conformal shift computed on the three most recent finished months turns that into a promise with a chosen late-rate target. Compared against Olist's actual promise, one promise for everyone, and a per-route quantile table. The route table gets most of the gain; the model adds ~0.9 days at equal lateness.
*Caveat:* conformal guarantees assume the future looks like the calibration window. After the Feb–Mar 2018 disruption (late rate 14–19%), the engine over-delivered on reliability (safer, but longer promises than needed).

**Late-risk model.** Target: delivered after Olist's promised date. Train Jan 2017–Jan 2018, validation Feb–Mar 2018 (model choice and thresholds), test Apr–Jul 2018. Logistic regression: ROC-AUC 0.77, PR-AUC 0.13 at a 4% base rate. The decision threshold comes from a cost model (action cost, cost of a late order, share avoided) whose assumptions live in `olist/config.py`.

**Recommended actions.** Plain rules in `olist/actions.py`: a state's late rate doubling vs. its 3-month baseline, a category's reviews dropping 0.35★, sellers with 25%+ late or 30%+ bad reviews, demand swings of ±25%. They flag Mar 2018 (Bahia 31% late, 41 problem sellers) and Black Friday 2017.

**Forecast.** Weekly orders; a 4-week moving average beat Holt's damped trend and a naive forecast in a 16-origin backtest (WAPE 20%). With 20 months of data there's no yearly seasonality to learn, so the app shows a range.

## Limitations

- Observational data: drivers are associations; every recommendation should be tested with a control group.
- The cost model behind the late-risk threshold uses assumed costs; with real ones the threshold changes.
- Data ends in Aug 2018. The method transfers; the numbers would need refreshing.
- Reviews' text analysis uses an auditable Portuguese keyword dictionary (covers 71% of negative comments), not a language model.

## Data and license

Data: [Olist Brazilian E-Commerce](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) and [Marketing Funnel](https://www.kaggle.com/datasets/olistbr/marketing-funnel-olist) datasets, real anonymised data published by Olist under CC BY-NC-SA 4.0. Code under the [MIT License](LICENSE).

## About me

I'm Ivan Ignacio Velazquez, a data analyst working with SQL, Python, Power BI and workflow automation.

[GitHub](https://github.com/ImIvyzz) · [LinkedIn](https://www.linkedin.com/in/ivan-ignacio-velazquez-b436362b6/) · [Portfolio](https://imivyzz.github.io)
