"""Typed CSV loading and structural validation."""
from collections import defaultdict
from datetime import date
from pathlib import Path
import re

from .schema import SCHEMA, UNIQUE, EFFECTIVE_KEYS, START, END, columns, read_raw, week_label


class InvalidInput(ValueError):
    pass


def parse(value, field):
    if value in (None, ""):
        if field.optional and value == "":
            return value
        raise ValueError("required field is missing")
    if field.kind == "id" and not re.fullmatch(field.values, value):
        raise ValueError("invalid ID format")
    if field.kind == "enum" and value not in field.values.split("|"):
        raise ValueError("invalid allowed value")
    if field.kind == "date":
        day = date.fromisoformat(value)
        if day.isoformat() != value:
            raise ValueError("expected ISO date YYYY-MM-DD")
        return day
    if field.kind == "int":
        quantity = int(value)
        if (field.values == "1..52" and not 1 <= quantity <= 52 or
                field.values == ">=0" and quantity < 0 or
                field.values == ">0" and quantity <= 0):
            raise ValueError("value outside allowed range")
        return quantity
    return value


def load(directory):
    data, errors = {}, []
    for table, fields in SCHEMA.items():
        header, rows = read_raw(Path(directory) / f"{table}.csv")
        if header != columns(table):
            raise InvalidInput(f"{table}: unexpected header {header}")
        data[table] = []
        for line, raw in enumerate(rows, 2):
            try:
                if None in raw:
                    raise ValueError("extra CSV columns")
                data[table].append({field.name: parse(raw[field.name], field)
                                    for field in fields})
            except ValueError as exc:
                errors.append(f"{table}:{line}: {exc}")
    if not errors:
        errors = structure_errors(data)
    if errors:
        raise InvalidInput("\n".join(errors[:30]))
    return data


def index(data, table):
    primary = columns(table)[0]
    return {row[primary]: row for row in data[table]}


def structure_errors(data):
    indexes = {table: index(data, table) for table in SCHEMA}
    errors = []

    def check_unique(table, fields):
        seen = set()
        for row in data[table]:
            key = tuple(row[field] for field in fields)
            if key in seen:
                errors.append(f"{table}: duplicate {fields} {key}")
            seen.add(key)

    for table, fields in SCHEMA.items():
        primary = fields[0].name
        check_unique(table, (primary,))
        for row in data[table]:
            for field in fields:
                value = row[field.name]
                if field.fk and value and value not in indexes[field.fk]:
                    errors.append(f"{table}/{row[primary]}: missing FK {field.name}={value}")
            if "valid_from" in row and row["valid_from"] >= row["valid_to"]:
                errors.append(f"{table}/{row[primary]}: invalid effective interval")
        if table in UNIQUE:
            check_unique(table, UNIQUE[table])
        if table in EFFECTIVE_KEYS:
            intervals = defaultdict(list)
            for row in data[table]:
                intervals[tuple(row[key] for key in EFFECTIVE_KEYS[table])].append(
                    (row["valid_from"], row["valid_to"]))
            for key, dates in intervals.items():
                dates.sort()
                if any(a[1] > b[0] for a, b in zip(dates, dates[1:])):
                    errors.append(f"{table}: overlapping effective intervals for {key}")
    if errors:
        return errors

    for demand in data["forecast_demand"]:
        expected = f"DEM-{demand['sku_id']}-{demand['location_id']}-{week_label(demand['week'])}"
        if demand["demand_id"] != expected:
            errors.append(f"{demand['demand_id']}: demand ID does not encode its key")
    for snapshot in data["inventory"]:
        if snapshot["snapshot_date"] != START:
            errors.append(f"{snapshot['inventory_id']}: expected a horizon-start snapshot")
        if bool(snapshot["source_po_id"]) != (snapshot["kind"] == "inbound"):
            errors.append(f"{snapshot['inventory_id']}: only inbound rows require a PO")
    for po in data["purchase_orders"]:
        placed, arrival = po["order_date"], po["committed_date"]
        historical = po["status"] == "received"
        valid_dates = placed <= arrival and (
            arrival < START if historical else START <= placed < END)
        if not valid_dates:
            errors.append(f"{po['po_id']}: dates do not match the order lifecycle")
    for job in data["production_plan"]:
        placed, arrival = job["start_date"], job["completion_date"]
        historical = job["status"] == "completed"
        valid_dates = placed <= arrival and (
            arrival < START if historical else START <= placed < END)
        if not valid_dates:
            errors.append(f"{job['production_id']}: dates do not match the job lifecycle")
    for row in data["bom"]:
        skus = indexes["skus"]
        if skus[row["sku_id"]]["category"] != "finished" or skus[row["component_sku_id"]]["category"] != "component":
            errors.append(f"{row['bom_id']}: expected a finished SKU and a component")
    for row in data["substitutes"]:
        if row["sku_id"] == row["alternate_sku_id"]:
            errors.append(f"{row['substitute_id']}: cannot substitute a SKU for itself")
    for row in data["transfer_routes"]:
        if row["source_id"] == row["location_id"]:
            errors.append(f"{row['route_id']}: source and destination must differ")
    for table in ("production_capacity", "production_lanes"):
        primary = SCHEMA[table][0].name
        for row in data[table]:
            if indexes["locations"][row["location_id"]]["type"] != "plant":
                errors.append(f"{row[primary]}: production requires a plant")
    allowed_targets = {
        "inbound_twice": ("inventory", "copy_as", "receipt_issue"),
        "unapproved_substitute": ("purchase_orders", "delay_to", "substitute"),
        "supplier_capacity": ("supplier_capacity", "quantity", "receipt_issue"),
        "ignored_lead_time": ("purchase_orders", "order_date", "receipt_issue"),
        "uom_mismatch": ("purchase_orders", "uom", "receipt_issue"),
    }
    for case in data["case_inputs"]:
        table = case["target_table"]
        spec = (table, case["field"], case["observe_type"])
        if spec != allowed_targets[case["issue_type"]]:
            errors.append(f"{case['case_id']}: invalid exception replay operation")
        if case["target_id"] not in indexes.get(table, {}):
            errors.append(f"{case['case_id']}: case target not found")
    return errors
