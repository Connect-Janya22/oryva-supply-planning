"""CLI for generating, planning and validating CSV inputs."""
import argparse
import json
from pathlib import Path
import sys

from .engine import Planner
from .generate import generate, PROFILES, SEED
from .input import load
from .schema import OUTPUT_FIELDS, serialize, write_csv
from .validate import load_truth, reconcile, reconcile_actions, replay_cases

LEDGER_FIELDS = ("mitigation_id", "record_id", "sku_id", "location_id", "record_type",
                 "before_date", "after_date", "before_quantity", "after_quantity")


def save_json(path, contents):
    path.write_text(json.dumps(contents, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def save_rows(folder, table, columns, rows):
    write_csv(folder / f"{table}.csv", columns, (serialize(row) for row in rows))


def run_plan(engine, output, export=True):
    before = engine.shortages()
    reconciled_before = reconcile(engine)
    if export:
        save_rows(output, "weekly_baseline", OUTPUT_FIELDS["weekly"], engine.weekly())
        save_rows(output, "shortages", OUTPUT_FIELDS["shortages"], before)
        save_receipts(engine, output, "receipts_baseline")
    options = list(engine.recommend(before))
    after = engine.shortages()
    reconciled_after = reconcile(engine)
    action_rows = reconcile_actions(engine, options)
    if export:
        save_rows(output, "weekly_after", OUTPUT_FIELDS["weekly"], engine.weekly())
        save_rows(output, "shortages_after", OUTPUT_FIELDS["shortages"], after)
        save_rows(output, "mitigation_options", OUTPUT_FIELDS["mitigation_options"],
                  (option.export() for option in options))
        save_rows(output, "action_ledger", LEDGER_FIELDS, engine.ledger)
        save_rows(output, "input_issues", ("source_id", "code", "reason"), engine.issues.values())
        save_receipts(engine, output, "receipts_after")
    metrics = {
        "shortage_count_before": len(before), "shortage_count_after": len(after),
        "new_on_time_units_unmet_before": sum(row["quantity"] for row in before),
        "new_on_time_units_unmet_after": sum(row["quantity"] for row in after),
        "incremental_cost_inr": sum(option.incremental_cost for option in options if option.recommended),
        "actions_reconciled": action_rows, "input_issues": len(engine.issues),
        "weekly_rows_reconciled_before": reconciled_before, "weekly_rows_reconciled_after": reconciled_after,
    }
    if export:
        save_json(output / "metrics.json", metrics)
    return metrics


def save_receipts(engine, output, label):
    names = ("receipt_id", "sku_id", "location_id", "date", "quantity", "kind")
    rows = (dict(zip(names, (r.id, *r.pair, r.date, r.quantity, r.kind), strict=True))
            for key in engine.pairs for r in engine.receipts[key].values())
    save_rows(output, label, names, rows)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="operation", required=True)
    gen = commands.add_parser("generate", help="generate a synthetic profile and separate expected outcomes")
    gen.add_argument("--profile", choices=PROFILES, default="starter")
    gen.add_argument("--seed", type=int, default=SEED)
    gen.add_argument("--out", type=Path, required=True)
    for cmd in ("plan", "validate"):
        command = commands.add_parser(cmd)
        command.add_argument("--data", type=Path, required=True)
        command.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.operation == "generate":
        print(json.dumps(generate(args.out, args.profile, args.seed), sort_keys=True))
        return 0
    args.out.mkdir(parents=True, exist_ok=True)
    try:
        data = load(args.data)
        engine = Planner(data)
        metrics = run_plan(engine, args.out, export=args.operation == "plan")
        if args.operation == "plan":
            print(json.dumps(metrics, sort_keys=True))
            return 0
        del engine
        results = replay_cases(data, load_truth(args.data))
        save_rows(args.out, "exceptions", tuple(results[0]), results)
        passed = sum(r["passed"] for r in results)
        summary = {**metrics, "source_table_rows": {name: len(rows) for name, rows in data.items()},
                   "structural_checks": "pass", "seeded_cases_passed": passed,
                   "seeded_cases_total": len(results), "passed": passed == len(results) and not metrics["input_issues"]}
        save_json(args.out / "validation.json", summary)
        print(json.dumps(summary, sort_keys=True))
        return 0 if summary["passed"] else 1
    except (ValueError, OSError, AssertionError) as exc:
        message = {"passed": False, "error": str(exc)}
        if args.operation == "validate":
            save_json(args.out / "validation.json", message)
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
