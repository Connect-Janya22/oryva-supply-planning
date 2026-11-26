# Assignment coverage

| PDF section | Implementation and evidence |
| --- | --- |
| 1–3 · Weekly workflow and traceability | planner/engine.py, weekly_baseline.csv, shortages.csv, purchase_order_events.csv, action_ledger.csv |
| 4 · Entities, relationships and IDs | planner/schema.py, docs/schema.md, docs/data_dictionary.csv, tests/test_planner.py |
| 5 · Dependency order, profiles and reproducibility | planner/generate.py, data/starter, full export, reports/reproducibility.json |
| 5, 9 · Separate labels and provenance | ground_truth.csv, docs/source_manifest.md |
| 6 · Five isolated anomalies | case_inputs.csv, planner/validate.py, exceptions.csv, demo exception tab |
| 7–8 · Rule and arithmetic assertions, priorities, metrics | validate CLI, pytest, validation.json, metrics.json, mitigation_options.csv |
| 10 · Reproducible review and repository | README.md, requirements.txt, generated exports and this coverage map. The candidate publishes and submits. |
