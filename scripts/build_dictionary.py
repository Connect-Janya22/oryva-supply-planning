"""Export schema.py's field contracts and the derived report contracts."""
from pathlib import Path

from planner.__main__ import LEDGER_FIELDS
from planner.generate import GROUND_FIELDS
from planner.schema import EFFECTIVE_KEYS, OUTPUT_FIELDS, SCHEMA, UNIQUE, write_csv

FIELDS = ("table", "field", "type", "required", "allowed_values", "units",
          "uniqueness", "foreign_key", "validation_or_derivation")
SPECIAL = {
    ("forecast_demand", "demand_id"): "Encodes the exact SKU, location and 2026 ISO week.",
    ("forecast_demand", "uom"): "Must equal the SKU base UOM.",
    ("inventory", "snapshot_date"): "Equals horizon start, 2025-12-29.",
    ("inventory", "source_po_id"): "Required for an inbound mirror, blank for on-hand stock.",
    ("inventory", "quantity"): "Inbound mirror must equal source PO quantity. Never added twice.",
    ("inventory", "uom"): "Must equal the SKU base UOM.",
    ("supplier_skus", "moq"): "Purchase quantity must be at least this amount.",
    ("supplier_skus", "expedite_limit"): "Maximum cumulative quantity expedited from one PO.",
    ("purchase_orders", "order_date"): "Bookings are against this date's ISO week.",
    ("purchase_orders", "committed_date"): "At least placement date plus effective lead time. Original date is immutable.",
    ("purchase_orders", "quantity"): "Must clear MOQ and shared weekly supplier capacity.",
    ("purchase_orders", "status"): "Only open/in-transit POs contribute. Received records belong to pre-horizon history.",
    ("purchase_orders", "uom"): "Must equal the effective offer SKU's base UOM.",
    ("purchase_order_events", "event_date"): "Within placement and prior arrival, strictly increasing per PO.",
    ("purchase_order_events", "previous_date"): "Equals the prior effective arrival before this event.",
    ("purchase_order_events", "revised_date"): "Strictly later than previous_date.",
    ("production_plan", "completion_date"): "At least job start plus effective lane lead time.",
    ("production_plan", "quantity"): "Must fit plant launch capacity and available effective BOM components.",
    ("production_plan", "status"): "Only firm jobs contribute. Completed records belong to pre-horizon history.",
    ("production_lanes", "location_id"): "Plant providing shared production capacity.",
    ("transfer_routes", "source_id"): "Source differs from destination.",
    ("bom", "sku_id"): "Must be a finished SKU.",
    ("bom", "component_sku_id"): "Must be a component SKU.",
    ("substitutes", "alternate_sku_id"): "Differs from requested SKU. Base UOM must match to use the option.",
    ("case_inputs", "target_table"): "Determined by the named issue type.",
    ("case_inputs", "target_id"): "Existing primary key of target_table.",
    ("case_inputs", "field"): "Type-specific field or isolated replay operation.",
    ("case_inputs", "value"): "Typed replacement value, duplicate ID or revised date for the replay.",
    ("case_inputs", "observe_type"): "receipt_issue or substitute, as specified by issue_type.",
    ("case_inputs", "observe_id"): "Source PO, injected inventory ID or substitution mapping.",
}

OUTPUT = {
    "shortage_id": ("id", "SHORT-2026-######", "", "Stable 1-based counter for covered SKU/location/week."),
    "demand_id": ("id", "DEM-<sku>-<loc>-2026W##", "", "Forecast responsible for new unmet demand."),
    "sku_id": ("id", "SKU-######", "", "SKU of the affected projection or record."),
    "location_id": ("id", "LOC-###", "", "Location of the affected record."),
    "week": ("int", "1..52", "ISO week of 2026", "Demand or projection week."),
    "quantity": ("int", ">=0", "base units", "Positive newly unmet for a shortage, or nonnegative receipt quantity."),
    "priority": ("int", ">0", "rank", "Week asc, criticality desc, quantity desc, stable ID asc."),
    "criticality": ("int", "1|2|3", "rank", "From the SKU master. 3 is highest."),
    "cause": ("str", "derived text", "", "Delay, input rejection, backlog and/or insufficient eligible supply."),
    "source_ids": ("str", "pipe-delimited record IDs", "", "Forecast, stock, receipt, excluded input and delay evidence."),
    "mitigation_id": ("id", "MIT-<shortage-id>-##", "", "Stable candidate ordinal for the shortage and configured source."),
    "kind": ("enum", "transfer|expedite|substitute|new_order|production", "", "Selects the source entity for an option."),
    "source_id": ("id", "typed source key", "", "PO, route, substitute mapping, supplier offer, plant lane or input record."),
    "feasible": ("bool", "True|False", "", "Satisfies timing, terms and resources and improves on-time demand."),
    "covered": ("int", ">=0", "base units", "Reduction in current-week newly unmet demand if applied."),
    "remaining": ("int", ">=0", "base units", "Current unmitigated new unmet minus covered."),
    "incremental_cost": ("int", ">=0", "INR", "Action quantity times incremental unit cost. Zero for a rejected action."),
    "action_quantity": ("int", ">=0", "base units", "Full quantity reserved and received. Can exceed units covered."),
    "dispatch_date": ("date", "YYYY-MM-DD", "", "Planned dispatch/start. Blank if no date was selected."),
    "arrival_date": ("date", "YYYY-MM-DD", "", "Planned receipt date. Blank if no date was selected."),
    "reason": ("str", "derived text", "", "Policy reason, rejection explanation or decision rule."),
    "recommended": ("bool", "True|False", "", "At most one candidate per shortage, selected by coverage then cost."),
    "opening": ("int", "signed", "base units", "First-week snapshot or previous week's closing."),
    "receipts": ("int", ">=0", "base units", "Sum of accepted supply arrivals in the week."),
    "debits": ("int", ">=0", "base units", "Outbound transfer, substitute or BOM withdrawal."),
    "demand": ("int", ">=0", "base units", "Forecast in the week."),
    "closing": ("int", "signed", "base units", "Opening plus receipts minus debits and demand."),
    "new_unmet": ("int", ">=0", "base units", "min(demand, max(0, -closing))."),
    "opening_backlog": ("int", ">=0", "base units", "max(0, -opening)."),
    "receipt_ids": ("str", "pipe-delimited receipt IDs", "", "Individual eligible receipts during the week. Blank if none."),
    "receipt_id": ("id", "PO|PROD|MIT identifier", "", "Accepted source record or applied action."),
    "date": ("date", "YYYY-MM-DD", "", "Effective receipt date derived from order, events or action."),
    "record_id": ("id", "typed source key", "", "Original receipt, supply source or applied action."),
    "record_type": ("enum", "source_available|component_available|original_PO_receipt|action_receipt", "", "Audited kind of movement."),
    "before_date": ("date", "YYYY-MM-DD", "", "Original availability/receipt date. Blank for a newly created receipt."),
    "after_date": ("date", "YYYY-MM-DD", "", "Updated availability/receipt date."),
    "before_quantity": ("int", ">=0", "base units", "Prior quantity of audited availability or receipt."),
    "after_quantity": ("int", ">=0", "base units", "Quantity after the action."),
    "code": ("str", "input issue code", "", "Rule violated on the cited input."),
    "passed": ("bool", "True|False", "", "All actual values equal the independent expected values."),
}
for prefix in ("expected", "actual"):
    OUTPUT[f"{prefix}_code"] = ("str", "issue or decision code", "", "Rule observed in the specified case.")
    OUTPUT[f"{prefix}_week10_receipts"] = ("int", ">=0", "base units", "Week 10 charger receipts.")
    OUTPUT[f"{prefix}_week10_unmet"] = ("int", ">=0", "base units", "Week 10 newly unmet charger demand.")
    OUTPUT[f"{prefix}_reason"] = ("str", "decision reason", "", "Expected rationale or rationale emitted by the engine.")


def row(table, field, kind, required, values, units, unique, foreign, rule):
    return dict(zip(FIELDS, (table, field, kind, required, values, units, unique, foreign, rule), strict=True))


def dictionary():
    rows = []
    for table, fields in SCHEMA.items():
        for position, field in enumerate(fields):
            name = field.name
            unique = "PK" if position == 0 else ""
            if name in UNIQUE.get(table, ()):
                unique = f"Composite UQ ({', '.join(UNIQUE[table])})"
            if name in EFFECTIVE_KEYS.get(table, ()):
                unique = f"Non-overlapping intervals per ({', '.join(EFFECTIVE_KEYS[table])})"
            foreign = f"{field.fk}.{SCHEMA[field.fk][0].name}" if field.fk else ""
            rule = SPECIAL.get((table, name), "")
            if name in {"valid_from", "valid_to"}:
                rule = "Half-open date interval with valid_from strictly earlier than valid_to."
            rows.append(row(table, name, field.kind, "no" if field.optional else "yes",
                            field.values or ("existing parent ID" if foreign else "nonempty text"),
                            field.units, unique, foreign, rule or "Follow type, allowed values and key rules."))
    tables = {
        "shortages": OUTPUT_FIELDS["shortages"], "shortages_after": OUTPUT_FIELDS["shortages"],
        "mitigation_options": OUTPUT_FIELDS["mitigation_options"],
        "weekly_baseline": OUTPUT_FIELDS["weekly"], "weekly_after": OUTPUT_FIELDS["weekly"],
        "receipts_baseline": ("receipt_id", "sku_id", "location_id", "date", "quantity", "kind"),
        "receipts_after": ("receipt_id", "sku_id", "location_id", "date", "quantity", "kind"),
        "action_ledger": LEDGER_FIELDS, "input_issues": ("source_id", "code", "reason"),
        "ground_truth": GROUND_FIELDS,
        "exceptions": tuple(field.name for field in SCHEMA["case_inputs"]) +
                      ("actual_code", "actual_week10_receipts", "actual_week10_unmet", "actual_reason") +
                      GROUND_FIELDS[1:] + ("passed",),
    }
    parents = {"demand_id": "forecast_demand.demand_id", "sku_id": "skus.sku_id",
               "location_id": "locations.location_id", "shortage_id": "shortages.shortage_id",
               "mitigation_id": "mitigation_options.mitigation_id", "case_id": "case_inputs.case_id"}
    for table, fields in tables.items():
        composite = fields[:3] if table.startswith("weekly_") else ()
        if table == "action_ledger":
            composite = ("mitigation_id", "record_type", "record_id", "sku_id", "location_id")
        for position, name in enumerate(fields):
            kind, values, units, rule = OUTPUT.get(name, ("str", "case input field", "", "Copied from case_inputs."))
            if table.startswith("receipts_") and name == "kind":
                values = "purchase_order|production|transfer|expedite|substitute|new_order"
                rule = "Origin of the eligible or scenario receipt."
            optional = name in {"dispatch_date", "arrival_date", "before_date", "receipt_ids", "actual_code", "actual_reason"}
            unique = "PK" if position == 0 and not composite else ""
            if name in composite:
                unique = f"Composite PK ({', '.join(composite)})"
            foreign = parents.get(name, "")
            if (position == 0 and not composite and not table.startswith(("ground_truth", "exceptions"))) or (
                    table.startswith("shortages") and name == "shortage_id"):
                foreign = ""
            rows.append(row(table, name, kind, "no" if optional else "yes", values,
                            units, unique, foreign, rule))
    return rows


if __name__ == "__main__":
    write_csv(Path("docs/data_dictionary.csv"), FIELDS, dictionary())
