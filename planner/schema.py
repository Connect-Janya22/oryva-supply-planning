"""CSV contracts. Every first field is the table's primary key."""
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
import csv

START = date.fromisocalendar(2026, 1, 1)
END = START + timedelta(weeks=52)
WEEKS = 52


def monday(week):
    return START + timedelta(weeks=week - 1)


def week_of(day):
    return (day - START).days // 7 + 1


def week_label(week):
    return f"2026W{week:02d}"


@dataclass(frozen=True)
class Field:
    name: str
    kind: str = "str"
    values: str = ""
    units: str = ""
    fk: str = ""
    optional: bool = False


def fk(name, table, optional=False):
    return Field(name, fk=table, optional=optional)


def number(name, units="base units", zero=False):
    return Field(name, "int", ">=0" if zero else ">0", units)


def day(name):
    return Field(name, "date", "ISO YYYY-MM-DD")


def enum(name, values):
    return Field(name, "enum", values)


def pk(name, pattern):
    return Field(name, "id", pattern)


def effective():
    return day("valid_from"), day("valid_to")


SKU = fk("sku_id", "skus")
LOC = fk("location_id", "locations")
SUP = fk("supplier_id", "suppliers")
UOM = enum("uom", "EA|BOX")
QTY = number("quantity", zero=True)
WEEK = Field("week", "int", "1..52", "ISO week of 2026")
COST = number("unit_cost", "INR per base unit", zero=True)
SCHEMA = {
    "skus": (pk("sku_id", r"SKU-\d{6}"), Field("name"), UOM,
             enum("criticality", "1|2|3"), enum("category", "finished|component")),
    "locations": (pk("location_id", r"LOC-\d{3}"), Field("name"),
                  enum("type", "warehouse|plant")),
    "suppliers": (pk("supplier_id", r"SUP-\d{4}"), Field("name")),
    "forecast_demand": (pk("demand_id", r"DEM-SKU-\d{6}-LOC-\d{3}-2026W\d{2}"),
                        SKU, LOC, WEEK, QTY, UOM),
    "inventory": (pk("inventory_id", r"INV-\d{6}"), SKU, LOC, day("snapshot_date"),
                  enum("kind", "on_hand|inbound"), QTY, UOM,
                  fk("source_po_id", "purchase_orders", optional=True)),
    "supplier_skus": (pk("offer_id", r"OFF-\d{6}"), SUP, SKU,
                      number("moq"), COST, number("expedite_limit"),
                      number("expedite_unit_cost", "INR per base unit", zero=True),
                      number("expedite_days", "calendar days", zero=True), *effective()),
    "supplier_capacity": (pk("capacity_id", r"CAP-\d{6}"), SUP, WEEK, QTY),
    "lead_times": (pk("lead_time_id", r"LT-\d{6}"), fk("offer_id", "supplier_skus"),
                   number("days", "calendar days", zero=True), *effective()),
    "purchase_orders": (pk("po_id", r"PO-2026-\d{6}"), fk("offer_id", "supplier_skus"),
                        LOC, day("order_date"), day("committed_date"), QTY, UOM,
                        enum("status", "open|in_transit|cancelled|received")),
    "purchase_order_events": (pk("event_id", r"EVT-\d{6}"), fk("po_id", "purchase_orders"),
                              day("event_date"), enum("type", "delayed"),
                              day("previous_date"), day("revised_date")),
    "production_capacity": (pk("production_capacity_id", r"PC-\d{6}"), LOC, WEEK, QTY),
    "production_lanes": (pk("lane_id", r"PL-\d{6}"), SKU, LOC, COST,
                         number("days", "calendar days", zero=True), *effective()),
    "bom": (pk("bom_id", r"BOM-\d{6}"), SKU, fk("component_sku_id", "skus"),
            number("units_per", "component base units per finished unit"), *effective()),
    "production_plan": (pk("production_id", r"PROD-\d{6}"), fk("lane_id", "production_lanes"),
                        day("start_date"), day("completion_date"), QTY,
                        enum("status", "firm|cancelled|completed")),
    "transfer_routes": (pk("route_id", r"TR-\d{6}"), fk("source_id", "locations"),
                        LOC, COST, number("days", "calendar days", zero=True), *effective()),
    "substitutes": (pk("substitute_id", r"SUB-\d{6}"), SKU,
                    fk("alternate_sku_id", "skus"), COST, *effective()),
    "approvals": (pk("approval_id", r"APP-\d{6}"), fk("substitute_id", "substitutes"),
                  LOC, *effective()),
    "case_inputs": (pk("case_id", r"CASE-\d{2}"), enum("issue_type",
                    "inbound_twice|unapproved_substitute|supplier_capacity|ignored_lead_time|uom_mismatch"),
                    Field("target_table"), Field("target_id"), Field("field"),
                    Field("value"), Field("observe_type"), Field("observe_id")),
}

UNIQUE = {
    "forecast_demand": ("sku_id", "location_id", "week"),
    "inventory": ("sku_id", "location_id", "snapshot_date", "kind", "source_po_id"),
    "supplier_capacity": ("supplier_id", "week"),
    "production_capacity": ("location_id", "week"),
    "purchase_order_events": ("po_id", "event_date"),
}
EFFECTIVE_KEYS = {
    "supplier_skus": ("supplier_id", "sku_id"),
    "lead_times": ("offer_id",),
    "production_lanes": ("sku_id", "location_id"),
    "bom": ("sku_id", "component_sku_id"),
    "transfer_routes": ("source_id", "location_id"),
    "substitutes": ("sku_id", "alternate_sku_id"),
    "approvals": ("substitute_id", "location_id"),
}

OUTPUT_FIELDS = {
    "shortages": ("shortage_id", "demand_id", "sku_id", "location_id", "week",
                  "quantity", "priority", "criticality", "cause", "source_ids"),
    "mitigation_options": ("mitigation_id", "shortage_id", "kind", "source_id",
                          "feasible", "covered", "remaining", "incremental_cost",
                          "action_quantity", "dispatch_date", "arrival_date",
                          "reason", "recommended"),
    "weekly": ("sku_id", "location_id", "week", "opening", "receipts", "debits",
               "demand", "closing", "new_unmet", "opening_backlog", "receipt_ids"),
}


def columns(table):
    return [field.name for field in SCHEMA[table]]


def write_csv(path, names, rows):
    with Path(path).open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=names, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def read_raw(path):
    with Path(path).open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        return reader.fieldnames, list(reader)


def serialize(row):
    return {key: (value.isoformat() if isinstance(value, date) else value)
            for key, value in row.items()}
