"""Generate explicit, deterministic inputs for the fictional Nandi Electronics."""
from collections import Counter
from datetime import timedelta
from pathlib import Path
from random import Random

from .schema import SCHEMA, START, END, WEEKS, monday, week_label, columns, write_csv

SEED = 20261022
PROFILES = {"starter": (8, 3, 4, 16), "full": (3000, 50, 500, 10000)}
GROUND_FIELDS = ("case_id", "expected_code", "expected_week10_receipts",
                 "expected_week10_unmet", "expected_reason")


def generate(destination, profile="starter", seed=SEED):
    sku_count, location_count, supplier_count, order_count = PROFILES[profile]
    rng = Random(seed)
    data = {name: [] for name in SCHEMA}

    def add(table, *values):
        row = dict(zip(columns(table), values, strict=True))
        data[table].append(row)
        return row

    def sid(i):
        return f"SKU-{i:06}"

    def lid(i):
        return f"LOC-{i:03}"

    def supplier(i):
        return f"SUP-{i:04}"

    def next_id(table, prefix):
        return f"{prefix}-{len(data[table]) + 1:06}"

    names = ["USB-C charger", "Travel charger", "Power module", "Desk charging dock"]
    cities = ["Bengaluru", "Mysuru", "Hubballi"]
    for index in range(1, sku_count + 1):
        add("skus", sid(index), names[index - 1] if index <= 4 else f"Accessory {index:04}",
            "EA", 3 if index == 1 else rng.randint(1, 3),
            "component" if index == 3 else "finished")
    for index in range(1, location_count + 1):
        add("locations", lid(index), cities[index - 1] if index <= 3 else f"Regional hub {index:02}",
            "plant" if index == 3 else "warehouse")
    for index in range(1, supplier_count + 1):
        add("suppliers", supplier(index), f"Nandi Partner {index:03}")

    effective = (START, END)
    pairs = {1: [1, 2], 2: [1, 2], 3: [2, 3], 4: [1, 3]}
    for index in range(5, sku_count + 1):
        pairs[index] = sorted(rng.sample(range(1, location_count + 1), 2))

    for index, locations in pairs.items():
        for loc in locations:
            on_hand = {(1, 1): 40, (1, 2): 40, (2, 1): 40, (2, 2): 35,
                       (3, 2): 20, (3, 3): 100, (4, 3): 12}
            stock = on_hand.get((index, loc), rng.randint(30, 120))
            add("inventory", next_id("inventory", "INV"), sid(index), lid(loc),
                START, "on_hand", stock, "EA", "")
            rate = rng.randint(1, 5)
            for week in range(1, WEEKS + 1):
                if index <= 3:
                    demand = {(1, 1, 10): 100, (1, 2, 10): 10}.get((index, loc, week), 0)
                else:
                    demand = max(0, rate + rng.randint(-2, 2))
                    if rng.random() < 0.035:
                        demand *= 4
                    if (index, loc, week) == (4, 3, 6):
                        demand = 55
                add("forecast_demand", f"DEM-{sid(index)}-{lid(loc)}-{week_label(week)}",
                    sid(index), lid(loc), week, demand, "EA")

    offers = {}
    offer_specs = [(1, 1), (1, 2)] + [
        (index, 1 + (index - 2) % supplier_count) for index in range(2, sku_count + 1)]
    for index, source in offer_specs:
        key = next_id("supplier_skus", "OFF")
        moq = 10 if index <= 4 else rng.choice([5, 10, 20])
        days = 7 if index <= 4 else rng.choice([7, 10, 14])
        offers[(index, source)] = key, moq, days
        add("supplier_skus", key, supplier(source), sid(index), moq,
            100 if index == 1 else rng.randint(25, 180), 20, 20, 0, *effective)
        add("lead_times", next_id("lead_times", "LT"), key, days, *effective)

    for source in range(1, supplier_count + 1):
        for week in range(1, WEEKS + 1):
            cap = 30 if (source, week) == (1, 9) else 160 + (source % 7) * 30
            add("supplier_capacity", next_id("supplier_capacity", "CAP"),
                supplier(source), week, cap)

    booked = Counter()

    def order(index, source, loc, order_week, quantity):
        offer, _, days = offers[(index, source)]
        order_date = monday(order_week)
        po = add("purchase_orders", next_id("purchase_orders", "PO-2026"), offer,
                 lid(loc), order_date, order_date + timedelta(days=days), quantity, "EA", "open")
        booked[(source, order_week)] += quantity
        return po

    first = order(1, 1, 1, 9, 30)
    second = order(1, 2, 1, 9, 50)
    attempts = 0
    while len(data["purchase_orders"]) < order_count:
        attempts += 1
        if attempts > order_count * 50:
            raise ValueError("Profile has insufficient admissible supplier capacity")
        index = rng.randint(4, sku_count)
        loc = rng.choice(pairs[index])
        source = 1 + (index - 2) % supplier_count
        week = rng.randint(1, 48)
        _, moq, _ = offers[(index, source)]
        quantity = moq * rng.randint(1, 4)
        cap = 30 if (source, week) == (1, 9) else 160 + (source % 7) * 30
        if booked[(source, week)] + quantity > cap:
            continue
        po = order(index, source, loc, week, quantity)
        if rng.random() < 0.12:
            committed = po["committed_date"]
            add("purchase_order_events", next_id("purchase_order_events", "EVT"),
                po["po_id"], committed, "delayed", committed, committed + timedelta(days=7))

    inbound = add("inventory", next_id("inventory", "INV"), sid(1), lid(1), START,
                  "inbound", 30, "EA", first["po_id"])
    add("transfer_routes", "TR-000001", lid(2), lid(1), 20, 2, *effective)
    add("substitutes", "SUB-000001", sid(1), sid(2), 8, *effective)
    add("approvals", "APP-000001", "SUB-000001", lid(2), *effective)
    add("production_lanes", "PL-000001", sid(4), lid(3), 24, 3, *effective)
    add("bom", "BOM-000001", sid(4), sid(3), 2, *effective)
    for week in range(1, WEEKS + 1):
        add("production_capacity", next_id("production_capacity", "PC"), lid(3), week, 12)
    add("production_plan", "PROD-000001", "PL-000001", monday(5),
        monday(5) + timedelta(days=3), 12, "firm")

    # Isolated overlays. Baseline data stays valid. These inputs contain no expected results.
    cap = next(row for row in data["supplier_capacity"]
               if row["supplier_id"] == supplier(1) and row["week"] == 9)
    po_id = first["po_id"]
    for record in [
        ("CASE-01", "inbound_twice", "inventory", inbound["inventory_id"],
         "copy_as", "INV-999999", "receipt_issue", "INV-999999"),
        ("CASE-02", "unapproved_substitute", "purchase_orders", "PO-2026-000002",
         "delay_to", monday(11), "substitute", "SUB-000001"),
        ("CASE-03", "supplier_capacity", "supplier_capacity", cap["capacity_id"],
         "quantity", "29", "receipt_issue", po_id),
        ("CASE-04", "ignored_lead_time", "purchase_orders", po_id,
         "order_date", monday(9) + timedelta(days=1), "receipt_issue", po_id),
        ("CASE-05", "uom_mismatch", "purchase_orders", po_id,
         "uom", "BOX", "receipt_issue", po_id),
    ]:
        add("case_inputs", *record)

    # Independent fixture arithmetic. The first nine weeks have zero charger
    # demand in Bengaluru, and no prior receipts. Only the two fixture POs
    # can supply Week 10. A mirror never adds supply. Each other replay
    # delays the second PO or excludes the first PO for a single reason.
    opening = next(r["quantity"] for r in data["inventory"]
                   if (r["sku_id"], r["location_id"], r["kind"]) == (sid(1), lid(1), "on_hand"))
    demand_id = f"DEM-{sid(1)}-{lid(1)}-{week_label(10)}"
    demand = next(r["quantity"] for r in data["forecast_demand"] if r["demand_id"] == demand_id)
    first_qty, second_qty = first["quantity"], second["quantity"]
    expected = [
        ("CASE-01", "duplicate_inbound", first_qty + second_qty, "Inbound mirror already recorded for this PO"),
        ("CASE-02", "unapproved_substitute", first_qty, "Substitute approval missing"),
        ("CASE-03", "supplier_capacity", second_qty, "Supplier booking-week capacity exceeded"),
        ("CASE-04", "lead_time", second_qty, "Committed date violates supplier lead time"),
        ("CASE-05", "uom_mismatch", second_qty, "Purchase order UOM differs from SKU base UOM"),
    ]
    truth = [(case, code, receipts, max(0, demand - opening - receipts), reason)
             for case, code, receipts, reason in expected]
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    for table, rows in data.items():
        write_csv(destination / f"{table}.csv", columns(table), rows)
    write_csv(destination / "ground_truth.csv", GROUND_FIELDS,
              (dict(zip(GROUND_FIELDS, values, strict=True)) for values in truth))
    return {table: len(rows) for table, rows in data.items()}


def demo_delay(data, po_id="PO-2026-000002", revised=None):
    """Return an overlay sharing untouched tables and appending one delay event."""
    po = next(row for row in data["purchase_orders"] if row["po_id"] == po_id)
    events = data["purchase_order_events"]
    previous = po["committed_date"]
    event_date = previous
    existing = sorted((row for row in events if row["po_id"] == po_id),
                      key=lambda row: row["event_date"])
    if existing:
        previous = existing[-1]["revised_date"]
        event_date = existing[-1]["event_date"] + timedelta(days=1)
    event = dict(zip(columns("purchase_order_events"),
                     ("EVT-999999", po_id, event_date, "delayed", previous,
                      revised or monday(11)), strict=True))
    return {**data, "purchase_order_events": [*events, event]}
