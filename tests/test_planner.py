from datetime import timedelta
import shutil

import pytest

from planner.__main__ import main
from planner.engine import Planner, pair
from planner.generate import demo_delay, generate
from planner.input import InvalidInput, load
from planner.schema import monday
from planner.validate import DEMO_PAIR, load_truth, reconcile, replay_cases

MYSURU = ("SKU-000001", "LOC-002")
DOCK = ("SKU-000004", "LOC-003")


@pytest.fixture(scope="module")
def starter(tmp_path_factory):
    directory = tmp_path_factory.mktemp("starter")
    generate(directory)
    return directory


@pytest.fixture
def data(starter):
    return load(starter)


def charger_shortage(engine, week=10):
    return next(row for row in engine.shortages() if pair(row) == DEMO_PAIR and row["week"] == week)


def option(engine, shortage, kind):
    return next(o for o in engine.options(shortage) if o.kind == kind)


def update(data, table, key, value, **patch):
    return {**data, table: [{**r, **patch} if r[key] == value else r for r in data[table]]}


def test_charger_and_delay(data):
    base = Planner(data)
    row = base.balance(DEMO_PAIR, 10)
    assert (row.opening, row.receipts, row.demand, row.closing, row.new_unmet) == (40, 80, 100, 20, 0)
    assert base.supplier_booked["SUP-0001", 9] == base.supplier_caps["SUP-0001", 9] == 30
    scenario = demo_delay(data)
    delayed = Planner(scenario)
    row = delayed.balance(DEMO_PAIR, 10)
    assert (row.opening, row.receipts, row.demand, row.closing, row.new_unmet) == (40, 30, 100, -30, 30)
    assert delayed.balance(DEMO_PAIR, 11).receipts == 50
    assert delayed.balance(DEMO_PAIR, 11).new_unmet == 0
    assert delayed.balance(DEMO_PAIR, 11).opening_backlog == 30
    assert scenario["purchase_orders"] == data["purchase_orders"]
    assert len(scenario["purchase_order_events"]) == len(data["purchase_order_events"]) + 1
    shortage = charger_shortage(delayed)
    assert shortage["shortage_id"] == "SHORT-2026-000010"
    assert shortage["quantity"] == 30 and "PO delay" in shortage["cause"]
    assert {"PO-2026-000002", "EVT-999999"} <= set(shortage["source_ids"].split("|"))
    assert reconcile(delayed) == 832


@pytest.mark.parametrize(("kind", "cost", "covered", "remaining", "receipt_11"), [
    ("transfer", 600, 30, 0, 50),
    ("expedite", 400, 20, 10, 30),
])
def test_action_replay(data, kind, cost, covered, remaining, receipt_11):
    delayed = Planner(demo_delay(data))
    shortage = charger_shortage(delayed)
    before_source = delayed.available(MYSURU, 10)
    chosen = option(delayed, shortage, kind)
    assert chosen.feasible
    assert (chosen.incremental_cost, chosen.covered, chosen.remaining) == (cost, covered, remaining)
    assert chosen.recommended is (kind == "transfer")
    rejected = option(delayed, shortage, "substitute")
    assert not rejected.feasible and rejected.reason == "Substitute approval missing"
    changes = delayed.apply(shortage, chosen)
    assert delayed.balance(DEMO_PAIR, 10).new_unmet == remaining
    assert delayed.balance(DEMO_PAIR, 11).receipts == receipt_11
    if kind == "transfer":
        assert before_source - delayed.available(MYSURU, 10) == 30
        assert delayed.balance(MYSURU, 10).debits == 30
    else:
        assert changes[0]["before_quantity"] == 50 and changes[0]["after_quantity"] == 30
        assert delayed.balance(DEMO_PAIR, 10).receipts == 50
    with pytest.raises(ValueError, match="one current"):
        delayed.apply(shortage, chosen)
    assert Planner(data).balance(DEMO_PAIR, 10).closing == 20


def test_all_exception_cases_and_answer_key_isolation(starter, data, tmp_path):
    reports = replay_cases(data, load_truth(starter))
    assert len(reports) == 5 and all(row["passed"] for row in reports)
    copy = tmp_path / "data"
    shutil.copytree(starter, copy)
    (copy / "ground_truth.csv").unlink()
    assert main(["plan", "--data", str(copy), "--out", str(tmp_path / "reports")]) == 0


def test_cutoff_sunday_and_monday(data):
    for offset, expected in [(6, 20), (7, -10)]:
        changed = update(data, "purchase_orders", "po_id", "PO-2026-000001",
                         committed_date=monday(10) + timedelta(days=offset))
        assert Planner(changed).balance(DEMO_PAIR, 10).closing == expected


def test_rejected_order_does_not_consume_capacity(data):
    late = update(data, "purchase_orders", "po_id", "PO-2026-000001",
                  order_date=monday(9) + timedelta(days=1))
    p = Planner(late)
    assert p.issues["PO-2026-000001"]["code"] == "lead_time"
    assert p.supplier_booked["SUP-0001", 9] == 0
    fixed = Planner(data)
    assert fixed.supplier_booked["SUP-0001", 9] == 30


def test_lifecycle_bad_delay_includes_valid_history(data):
    delayed = demo_delay(data)
    event = delayed["purchase_order_events"][-1]
    invalid = {**event, "event_id": "EVT-999998", "event_date": monday(10) + timedelta(days=1)}
    delayed["purchase_order_events"].append(invalid)
    p = Planner(delayed)
    assert p.issues[invalid["event_id"]]["code"] == "invalid_transition"
    assert p.balance(DEMO_PAIR, 11).receipts == 50


def test_capacity_reservation_and_rejected_option_leave_no_debit(data):
    # Reduce supplier 1 capacity to its existing booking and supplier 2 to 10 units of headroom.
    delayed = demo_delay(data)
    delayed = {**delayed, "supplier_capacity": [
        {**r, "quantity": 60} if (r["supplier_id"], r["week"]) == ("SUP-0002", 9) else r
        for r in delayed["supplier_capacity"]]}
    p = Planner(delayed)
    shortage = charger_shortage(p)
    options = p.options(shortage)
    rejected = next(o for o in options if o.kind == "new_order" and o.source_id == "OFF-000001")
    assert not rejected.feasible
    old = p.supplier_booked.copy()
    with pytest.raises(ValueError, match="infeasible"):
        p.apply(shortage, rejected)
    assert old == p.supplier_booked and not p.ledger
    feasible = next(o for o in options if o.kind == "new_order" and o.source_id == "OFF-000002")
    assert feasible.covered == 10
    p.apply(shortage, feasible)
    assert p.supplier_booked["SUP-0002", 9] == 60


def test_production_and_component_reservation(data):
    p = Planner(data)
    assert p.production_booked["LOC-003", 5] == 12
    assert p.balance(("SKU-000003", "LOC-003"), 5).debits == 24
    assert "PROD-000001" in p.balance(DOCK, 5).receipt_ids
    shortage = next(r for r in p.shortages() if pair(r) == DOCK and r["week"] == 6)
    proposed = option(p, shortage, "production")
    assert proposed.feasible
    p.apply(shortage, proposed)
    assert p.production_booked[proposed.booking] == proposed.action_quantity
    assert p.balance(("SKU-000003", "LOC-003"), proposed.booking[1]).debits == 2 * proposed.action_quantity
    low = {**data, "inventory": [
        {**r, "quantity": 23} if pair(r) == ("SKU-000003", "LOC-003") else r
        for r in data["inventory"]]}
    constrained = Planner(low)
    assert "components insufficient" in constrained.issues["PROD-000001"]["reason"]
    assert constrained.production_booked["LOC-003", 5] == 0


def test_substitute_with_valid_approval_debits_alternate_stock(data):
    delayed = demo_delay(data)
    approved = update(delayed, "approvals", "approval_id", "APP-000001", location_id="LOC-001")
    p = Planner(approved)
    shortage = charger_shortage(p)
    sub = option(p, shortage, "substitute")
    assert sub.feasible and sub.covered == 30 and sub.incremental_cost == 240
    p.apply(shortage, sub)
    assert p.balance(("SKU-000002", "LOC-001"), 10).debits == 30


def test_recommendations_clear_backlog_before_covering_current_demand(data):
    # Fifty units remain late, so a new week of demand sees 30 units of carried backlog.
    extra = update(demo_delay(data, revised=monday(12)), "forecast_demand", "demand_id",
                   "DEM-SKU-000001-LOC-001-2026W11", quantity=15)
    p = Planner(extra)
    shortage = charger_shortage(p, 11)
    assert p.balance(DEMO_PAIR, 11).opening_backlog == 30
    limited = option(p, shortage, "expedite")
    assert not limited.feasible and limited.covered == 0
    assert "absorbed by carried backlog" in limited.reason
    buy = next(o for o in p.options(shortage) if o.kind == "new_order" and o.feasible)
    assert buy.action_quantity == 45 and buy.covered == 15
    p.apply(shortage, buy)
    assert p.balance(DEMO_PAIR, 10).new_unmet == 30
    assert p.balance(DEMO_PAIR, 11).new_unmet == 0


def test_priority_and_id_stability(data):
    p = Planner(demo_delay(data))
    rows = p.shortages()
    assert [r["priority"] for r in rows] == list(range(1, len(rows) + 1))
    keys = [(r["week"], -r["criticality"], -r["quantity"], r["shortage_id"]) for r in rows]
    assert keys == sorted(keys)
    shortage = charger_shortage(p)
    before = option(p, shortage, "substitute")
    approved = update(p.data, "approvals", "approval_id", "APP-000001", location_id="LOC-001")
    after = option(Planner(approved), shortage, "substitute")
    assert before.mitigation_id == after.mitigation_id


@pytest.mark.parametrize(("filename", "patch", "reason"), [
    ("skus.csv", lambda s: s + s.splitlines()[1] + "\n", "duplicate"),
    ("inventory.csv", lambda s: s.replace("SKU-000001", "SKU-999999", 1), "missing FK"),
    ("skus.csv", lambda s: s.replace(",EA,", ",KG,", 1), "invalid allowed value"),
    ("inventory.csv", lambda s: s.replace("2025-12-29", "2026-02-30", 1), "out of range"),
])
def test_structural_validation(starter, tmp_path, filename, patch, reason):
    copy = tmp_path / "bad"
    shutil.copytree(starter, copy)
    path = copy / filename
    path.write_text(patch(path.read_text()), encoding="utf-8")
    with pytest.raises(InvalidInput, match=reason):
        load(copy)


def test_two_shortages_cannot_book_same_supplier_capacity(data):
    delayed = update(demo_delay(data), "forecast_demand", "demand_id",
                     "DEM-SKU-000001-LOC-002-2026W10", quantity=60)
    delayed = {**delayed, "supplier_capacity": [
        {**r, "quantity": 80} if (r["supplier_id"], r["week"]) == ("SUP-0002", 9) else r
        for r in delayed["supplier_capacity"]]}
    p = Planner(delayed)
    shortages = [r for r in p.shortages() if r["sku_id"] == "SKU-000001"]
    assert [(r["location_id"], r["quantity"]) for r in shortages] == [("LOC-001", 30), ("LOC-002", 20)]
    mysuru = shortages[1]
    assert any(o.feasible and o.kind == "new_order" for o in p.options(mysuru))
    options = list(p.recommend(shortages))
    second_buys = [o for o in options if o.shortage_id == mysuru["shortage_id"] and o.kind == "new_order"]
    assert len(second_buys) == 2 and all(not o.feasible for o in second_buys)
    assert p.supplier_booked["SUP-0002", 9] == 80
    assert p.balance(MYSURU, 10).new_unmet == 0  # The approved alternate covers Mysuru instead.
