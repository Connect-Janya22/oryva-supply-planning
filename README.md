# What happens if this order is late?

Bengaluru needs **100 USB-C chargers in Week 10**. It opens with **40** and expects two POs for **30** and **50** units. On plan, it closes at **+20**. Move the 50-unit PO to Week 11 and the same week closes at **−30**.

Open the demo, switch on **Delay the 50-unit order to Week 11**, and hover over Week 10 in the chart. Open the source records to see the two original POs and the appended delay. Compare the **Mysuru transfer** (30 on time, ₹600) with the **expedite** (20 on time, ₹400). The alternate charger is blocked with **Substitute approval missing**. Apply each action, inspect the receipt and stock changes, and use **Reset action** between runs. **Test an exception** replays the five seeded failures against separate expected outcomes.

![Streamlit charger scenario after applying the Mysuru transfer](docs/demo.png)

## Run the demo

Use Python 3.12 from the repository root. Install once in a virtual environment. On Windows PowerShell, activate it with `.venv\Scripts\Activate.ps1`.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Start the demo with the committed starter data. Open [http://localhost:8501](http://localhost:8501).

```bash
python -m streamlit run app.py
```

The demo needs no credentials or full dataset. Optional hosting can use the same `app.py`, dependency list and starter CSVs on a Python host that runs Streamlit. A hosted instance is unnecessary for review.

## Generate, plan, validate

The planner and generator use the Python standard library. The command-line tool and the demo both call `planner.engine.Planner`.

```bash
python -m planner generate --profile starter --seed 20261022 --out data/starter
python -m planner plan --data data/starter --out reports/starter
python -m planner validate --data data/starter --out reports/starter
python -m pytest -q
```

- **generate** writes the related input tables and a separate `ground_truth.csv`.
- **plan** writes the baseline projection, prioritized shortages, feasible and rejected alternatives, applied-action ledger, after-action projection and metrics. It can run with the answer key removed.
- **validate** checks the baseline input and decisions, reconciles balances, replays the five isolated cases and compares their actual outputs against the answer key. It exits nonzero on failure.

Full profile and repeatability check.

```bash
python -m planner generate --profile full --seed 20261022 --out data/full
python -m planner plan --data data/full --out reports/full
python -m planner validate --data data/full --out reports/full
python -m scripts.verify_reproducibility
```

For direct access to the generated full-profile CSVs and reports, extract [full_csv.zip](exports/full_csv.zip) from the repository root. The archive contains `data/full/` and `reports/full/`. The loose full directories are ignored by Git. The starter CSVs are checked in directly.

```bash
python -m zipfile -e exports/full_csv.zip .
```

The full profile contains **3,000 SKUs, 50 locations, 500 suppliers, 52 weeks, and 10,000 inbound POs**. Each SKU is planned at two stocked locations, for **6,000 SKU/location pairs and 312,000 forecast rows**. This reflects stocked assortment rather than all possible SKU–location combinations. Both profiles use the same generator and seed.

## What the planner does

1. **Project.** For each SKU/location, carry forward the previous closing balance and add eligible PO and production receipts. Subtract scheduled source or BOM debits and forecast demand. Sunday is the weekly cutoff. Carried backlog gets first claim on new supply, and an overdue unit counts as newly unmet only in its original demand week.
2. **Explain and prioritize.** Each shortage links to its forecast and supporting records. Sort by earliest week, higher criticality, larger quantity and then stable ID.
3. **Check options.** Evaluate transfers, expediting, authorized substitutes, new supplier POs and production where configured. Screen timing, UOM, MOQ, approvals, source stock, capacity and BOM availability. Reserve shared resources as each recommended action is applied. A transfer or substitute debits its source. An expedite splits an existing PO receipt.
4. **Compare.** Recommend the most current-week units covered on time, then the lowest incremental cost. Recompute remaining shortages after each decision. A low-cost option that absorbs only older backlog has zero current-week coverage. The rule is greedy and applies at most one option per shortage. It is intended to make each decision explainable.

In the demo, the transfer wins on on-time coverage and costs less than a new order providing the same 30 units. Applying it reduces available Mysuru stock from 30 to 0. The expedite costs ₹200 less but leaves 10 Bengaluru units unmet in Week 10 and 30 units on the original Week 11 receipt.

## Verified outputs

| Metric | Starter | Full |
| --- | ---: | ---: |
| Weekly balances reconciled per scenario | 832 | 312,000 |
| Shortages before → after | 114 → 0 | 114,717 → 5 |
| Newly unmet units before → after | 539 → 0 | 498,732 → 23 |
| Incremental mitigation cost | ₹54,611 | ₹47,399,774 |
| Seeded exceptions passed | 5/5 | 5/5 |

The totals summarize the complete baseline profiles and their recommended plans. The interactive delay is a separate scenario. Both profiles were regenerated twice and compared against the delivered CSVs by actual row count and SHA-256.

- [Requirements map](docs/requirements.md), [schema and planning assumptions](docs/schema.md), [field dictionary](docs/data_dictionary.csv), and [synthetic source manifest](docs/source_manifest.md)
- [Starter validation](reports/starter/validation.json), [full validation summary](reports/full_validation.json), [reproducibility report](reports/reproducibility.json), and [verification log](reports/checks.md)
