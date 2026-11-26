"""Replay known exceptions and independently reconcile projections and reservations."""
from collections import Counter
from datetime import date
from pathlib import Path

from .engine import Planner, pair
from .generate import demo_delay, GROUND_FIELDS
from .input import index, parse
from .schema import SCHEMA, read_raw, week_of

DEMO_PAIR = ("SKU-000001", "LOC-001")


def inject(data, case):
    table, target, field, value = (case[k] for k in ("target_table", "target_id", "field", "value"))
    row = index(data, table)[target]
    if table == "purchase_orders" and field == "delay_to":
        return demo_delay(data, target, date.fromisoformat(value))
    if table == "inventory" and field == "copy_as":
        return {**data, table: [*data[table], {**row, "inventory_id": value}]}
    rule = next(spec for spec in SCHEMA[table] if spec.name == field)
    return {**data, table: [{**r, field: parse(value, rule)} if r is row else r
                           for r in data[table]]}


def load_truth(directory):
    header, rows = read_raw(Path(directory) / "ground_truth.csv")
    if list(GROUND_FIELDS) != header or len({r["case_id"] for r in rows}) != len(rows):
        raise ValueError("Invalid ground truth header or duplicate case IDs")
    return {row["case_id"]: row for row in rows}


def evaluate_case(data, case, truth):
    engine = Planner(inject(data, case))
    balance = engine.balance(DEMO_PAIR, 10)
    code = reason = ""
    if case["observe_type"] == "receipt_issue":
        observation = engine.issues.get(case["observe_id"], {})
        code, reason = observation.get("code", ""), observation.get("reason", "")
    elif case["observe_type"] == "substitute":
        shortage = next((row for row in engine.shortages()
                         if pair(row) == DEMO_PAIR and row["week"] == 10), None)
        if shortage:
            option = next((row for row in engine.options(shortage)
                           if row.kind == "substitute" and row.source_id == case["observe_id"]), None)
            if option and not option.feasible:
                code = "unapproved_substitute" if option.reason == "Substitute approval missing" else "other"
                reason = option.reason
    actual = (code, str(balance.receipts), str(balance.new_unmet), reason)
    expected = tuple(truth[field] for field in GROUND_FIELDS[1:])
    return {**case, "actual_code": code, "actual_week10_receipts": balance.receipts,
            "actual_week10_unmet": balance.new_unmet, "actual_reason": reason,
            **truth, "passed": actual == expected}


def replay_cases(data, truth):
    issues = [case["issue_type"] for case in data["case_inputs"]]
    required = set(next(field for field in SCHEMA["case_inputs"] if field.name == "issue_type").values.split("|"))
    if set(issues) != required or len(issues) != len(required):
        raise ValueError("Expected one replay for each of the five mandated issue types")
    if {case["case_id"] for case in data["case_inputs"]} != set(truth):
        raise ValueError("Ground truth case IDs do not match replay inputs")
    return [evaluate_case(data, case, truth[case["case_id"]]) for case in data["case_inputs"]]


def reconcile(engine):
    """Rebuild totals from individual receipt records and assert weekly continuity."""
    receipt_totals = Counter()
    for key, receipts in engine.receipts.items():
        for receipt in receipts.values():
            if receipt.quantity < 0 or receipt.pair != key:
                raise AssertionError(f"Invalid receipt {receipt.id}")
            receipt_totals[key, week_of(receipt.date)] += receipt.quantity
    count = 0
    for key in engine.pairs:
        opening = engine.opening.get(key, 0)
        for week, row in enumerate(engine.balances[key], 1):
            receipts = receipt_totals[key, week]
            closing = opening + receipts - engine.debits[key, week] - row.demand
            new_unmet = row.demand - min(row.demand, max(0, opening + receipts - row.debits))
            if (row.opening, row.receipts, row.closing, row.new_unmet, row.opening_backlog) != (
                    opening, receipts, closing, new_unmet, max(0, -opening)):
                raise AssertionError(f"Weekly reconciliation failed for {key}, week {week}")
            opening = closing
            count += 1
    for booked, capacities in [(engine.supplier_booked, engine.supplier_caps),
                               (engine.production_booked, engine.production_caps)]:
        if any(used > capacities.get(key, 0) for key, used in booked.items()):
            raise AssertionError("Capacity reservations do not reconcile")
    return count


def reconcile_actions(engine, options):
    applied = {option.mitigation_id: option for option in options if option.recommended}
    ledger = {}
    for row in engine.ledger:
        ledger.setdefault(row["mitigation_id"], []).append(row)
    if set(applied) != set(ledger):
        raise AssertionError("Action ledger and recommendations differ")
    source_tables = {"transfer": "transfer_routes", "substitute": "substitutes",
                     "new_order": "supplier_skus", "production": "production_lanes"}
    costs = {kind: index(engine.data, table) for kind, table in source_tables.items()}
    shortage_ids = set()
    for identifier, option in applied.items():
        if option.shortage_id in shortage_ids or not option.feasible or option.covered <= 0:
            raise AssertionError(f"{identifier}: invalid recommendation")
        shortage_ids.add(option.shortage_id)
        if option.kind == "expedite":
            po = engine.orders[option.source_id]
            unit_cost = engine.offers[po["offer_id"]]["expedite_unit_cost"]
        else:
            unit_cost = costs[option.kind][option.source_id]["unit_cost"]
        if option.incremental_cost != option.action_quantity * unit_cost:
            raise AssertionError(f"{identifier}: incremental cost does not reconcile")
        records = ledger[identifier]
        receipts = [r for r in records if r["record_type"] == "action_receipt"]
        if len(receipts) != 1 or receipts[0]["after_quantity"] != option.action_quantity:
            raise AssertionError(f"{identifier}: action receipt does not reconcile")
        if option.kind in {"transfer", "substitute", "expedite"}:
            sources = [r for r in records if r["record_type"] != "action_receipt"]
            if len(sources) != 1 or sources[0]["before_quantity"] - sources[0]["after_quantity"] != option.action_quantity:
                raise AssertionError(f"{identifier}: redirected units do not reconcile")
    return len(applied)
