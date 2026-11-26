"""Weekly projections and deterministic, reservation-aware mitigation."""
from collections import Counter, defaultdict
from dataclasses import dataclass, asdict
from datetime import timedelta

from .input import index
from .schema import START, WEEKS, monday, week_of


def group(rows, *fields):
    result = defaultdict(list)
    for row in rows:
        result[tuple(row[field] for field in fields)].append(row)
    return result


def active(row, day):
    return row["valid_from"] <= day < row["valid_to"]


def pair(row):
    return row["sku_id"], row["location_id"]


@dataclass(frozen=True)
class Receipt:
    id: str
    pair: tuple
    date: object
    quantity: int
    kind: str


@dataclass(frozen=True)
class Balance:
    opening: int
    receipts: int
    debits: int
    demand: int
    closing: int
    new_unmet: int
    opening_backlog: int
    receipt_ids: str


@dataclass
class Option:
    mitigation_id: str
    shortage_id: str
    kind: str
    source_id: str
    feasible: bool
    covered: int
    remaining: int
    incremental_cost: int
    action_quantity: int
    dispatch_date: object
    arrival_date: object
    reason: str
    recommended: bool = False
    donor: tuple = ()
    booking: tuple = ()
    components: tuple = ()

    def export(self):
        internal = {"donor", "booking", "components"}
        return {key: value for key, value in asdict(self).items() if key not in internal}


class Planner:
    def __init__(self, data):
        self.data = data
        self.skus = index(data, "skus")
        self.offers = index(data, "supplier_skus")
        self.orders = index(data, "purchase_orders")
        self.order_ids_by_pair = defaultdict(list)
        for po in self.orders.values():
            offer = self.offers[po["offer_id"]]
            self.order_ids_by_pair[offer["sku_id"], po["location_id"]].append(po["po_id"])
        self.lanes = index(data, "production_lanes")
        self.events = group(data["purchase_order_events"], "po_id")
        self.leads = group(data["lead_times"], "offer_id")
        self.offers_by_sku = group(data["supplier_skus"], "sku_id")
        self.lanes_by_pair = group(data["production_lanes"], "sku_id", "location_id")
        self.routes = group(data["transfer_routes"], "location_id")
        self.substitutes = group(data["substitutes"], "sku_id")
        self.approvals = group(data["approvals"], "substitute_id", "location_id")
        self.bom = group(data["bom"], "sku_id")
        self.supplier_caps = {(r["supplier_id"], r["week"]): r["quantity"]
                              for r in data["supplier_capacity"]}
        self.production_caps = {(r["location_id"], r["week"]): r["quantity"]
                                for r in data["production_capacity"]}
        self.supplier_booked = Counter()
        self.production_booked = Counter()
        self.expedited = Counter()
        self.demand = {(pair(r), r["week"]): r for r in data["forecast_demand"]}
        self.opening = defaultdict(int)
        self.opening_ids = defaultdict(list)
        self.receipts = defaultdict(dict)
        self.debits = Counter()
        self.issues = {}
        self.excluded_by_pair = defaultdict(list)
        self.delays = defaultdict(list)
        self.balances = {}
        self.ledger = []
        self.applied = set()
        self._load_inventory()
        self._load_orders()
        self._load_production()
        self.pairs = sorted({key for key, _ in self.demand} | set(self.opening) | set(self.receipts))
        self.pair_index = {key: position for position, key in enumerate(self.pairs)}
        if len(self.pairs) * WEEKS > 999999:
            raise ValueError("Too many SKU/location pairs for the six-digit shortage ID scheme")
        for key in self.pairs:
            if key not in self.balances:
                self.project(key)

    def issue(self, record, code, reason):
        self.issues[record] = {"source_id": record, "code": code, "reason": reason}

    def _load_inventory(self):
        mirrored = set()
        for row in self.data["inventory"]:
            record = row["inventory_id"]
            if row["uom"] != self.skus[row["sku_id"]]["uom"]:
                self.issue(record, "uom_mismatch", "Inventory UOM differs from SKU base UOM")
                continue
            if row["kind"] == "on_hand":
                self.opening[pair(row)] += row["quantity"]
                self.opening_ids[pair(row)].append(record)
                continue
            po = self.orders[row["source_po_id"]]
            expected = self.offers[po["offer_id"]]["sku_id"], po["location_id"], po["quantity"]
            if (*pair(row), row["quantity"]) != expected:
                self.issue(record, "inbound_mirror", "Inbound inventory does not reconcile to its PO")
            elif po["po_id"] in mirrored:
                self.issue(record, "duplicate_inbound", "Inbound mirror already recorded for this PO")
            mirrored.add(po["po_id"])

    def _lead(self, offer_id, day):
        return next((row for row in self.leads[(offer_id,)] if active(row, day)), None)

    def _effective_po_date(self, po):
        arrival = po["committed_date"]
        last_event = None
        for event in sorted(self.events[(po["po_id"],)], key=lambda row: row["event_date"]):
            stamp = event["event_date"]
            valid = (po["status"] in {"open", "in_transit"} and
                     po["order_date"] <= stamp <= arrival and
                     (last_event is None or last_event < stamp) and
                     event["previous_date"] == arrival < event["revised_date"])
            if not valid:
                self.issue(event["event_id"], "invalid_transition", "Invalid PO delay transition")
                continue
            arrival, last_event = event["revised_date"], stamp
        return arrival, last_event

    def _load_orders(self):
        for po in sorted(self.orders.values(), key=lambda row: (row["order_date"], row["po_id"])):
            po_id = po["po_id"]
            arrival, event_date = self._effective_po_date(po)
            if po["status"] not in {"open", "in_transit"}:
                continue
            offer = self.offers[po["offer_id"]]
            sku_id = offer["sku_id"]
            key = (sku_id, po["location_id"])
            release = po["order_date"]
            lead = self._lead(po["offer_id"], release)
            booking = (offer["supplier_id"], week_of(release))
            quantity = po["quantity"]
            code, reason = "", ""
            if po["uom"] != self.skus[sku_id]["uom"]:
                code, reason = "uom_mismatch", "Purchase order UOM differs from SKU base UOM"
            elif not active(offer, release) or lead is None:
                code, reason = "missing_offer_terms", "No effective supplier offer and lead time"
            elif po["committed_date"] < release + timedelta(days=lead["days"]):
                code, reason = "lead_time", "Committed date violates supplier lead time"
            elif quantity < offer["moq"]:
                code, reason = "moq", "Purchase order is below the supplier minimum quantity"
            elif self.supplier_booked[booking] + quantity > self.supplier_caps.get(booking, 0):
                code, reason = "supplier_capacity", "Supplier booking-week capacity exceeded"
            if code:
                self.issue(po_id, code, reason)
                self.excluded_by_pair[key].append((po["committed_date"], po_id, reason))
                continue
            self.supplier_booked[booking] += quantity
            self.receipts[key][po_id] = Receipt(po_id, key, arrival, quantity, "purchase_order")
            if event_date is not None:
                self.delays[key].append((po, event_date, arrival))

    def _bom(self, sku, day):
        return tuple((r["component_sku_id"], r["units_per"])
                     for r in self.bom[(sku,)] if active(r, day))

    def _load_production(self):
        for job in sorted(self.data["production_plan"],
                          key=lambda row: (row["start_date"], row["production_id"])):
            if job["status"] != "firm":
                continue
            lane = self.lanes[job["lane_id"]]
            key = pair(lane)
            release, arrival = job["start_date"], job["completion_date"]
            booking = (key[1], week_of(release))
            job_id, qty = job["production_id"], job["quantity"]
            components = self._bom(key[0], release)
            reason = ""
            if not active(lane, release) or arrival < release + timedelta(days=lane["days"]):
                reason = "Completion violates effective production lead time"
            elif self.production_booked[booking] + qty > self.production_caps.get(booking, 0):
                reason = "Production start-week capacity exceeded"
            elif not components or any(self.available((sku, key[1]), booking[1]) < qty * ratio
                                       for sku, ratio in components):
                reason = "Effective BOM or available components insufficient"
            if reason:
                self.issue(job_id, "production_constraint", reason)
                self.excluded_by_pair[key].append((arrival, job_id, reason))
                continue
            self.production_booked[booking] += qty
            for sku, ratio in components:
                component = (sku, key[1])
                self.debits[component, booking[1]] += qty * ratio
                self.project(component)
            self.receipts[key][job_id] = Receipt(job_id, key, arrival, qty, "production")
            self.project(key)

    def project(self, key):
        by_week = defaultdict(list)
        for receipt in self.receipts.get(key, {}).values():
            by_week[week_of(receipt.date)].append(receipt)
        opening = self.opening.get(key, 0)
        result = []
        for week in range(1, WEEKS + 1):
            row = self.demand.get((key, week))
            demand = row["quantity"] if row else 0
            if row and row["uom"] != self.skus[key[0]]["uom"]:
                self.issue(row["demand_id"], "uom_mismatch", "Forecast UOM differs from SKU base UOM")
                demand = 0
            receipts = by_week[week]
            inbound = sum(receipt.quantity for receipt in receipts)
            debits = self.debits[key, week]
            closing = opening + inbound - debits - demand
            result.append(Balance(opening, inbound, debits, demand, closing,
                                  min(demand, max(0, -closing)), max(0, -opening),
                                  "|".join(sorted(r.id for r in receipts))))
            opening = closing
        self.balances[key] = result
        return result

    def balance(self, key, week):
        if key not in self.balances:
            self.project(key)
        return self.balances[key][week - 1]

    def available(self, key, week):
        opening = self.balance(key, week).opening
        future = self.balances[key][week - 1:]
        # Restrict dispatch to stock physically available before the week starts.
        # Also protect the source's own forecast throughout the rest of the horizon.
        dispatch_stock = opening - self.debits[key, week]
        return max(0, min(dispatch_stock, min(row.closing for row in future)))

    def weekly(self):
        for key in self.pairs:
            for week, row in enumerate(self.balances[key], 1):
                yield {"sku_id": key[0], "location_id": key[1], "week": week, **asdict(row)}

    def shortages(self):
        rows = []
        for key in self.pairs:
            for week, row in enumerate(self.balances[key], 1):
                if not row.new_unmet:
                    continue
                demand_id = self.demand[key, week]["demand_id"]
                cutoff = monday(week + 1) - timedelta(days=1)
                late = [(po, arrival) for po, _, arrival in self.delays[key]
                        if po["committed_date"] <= cutoff < arrival]
                rejected = [(record, reason) for day, record, reason in self.excluded_by_pair[key]
                            if day <= cutoff]
                causes = []
                sources = [demand_id, *self.opening_ids[key]]
                sources.extend(filter(None, row.receipt_ids.split("|")))
                # Previous receipts can affect the opening balance or carried backlog.
                sources.extend(r.id for r in self.receipts[key].values() if r.date < monday(week))
                if late:
                    causes.append("PO delay")
                    for po, _ in late:
                        sources.append(po["po_id"])
                        sources.extend(e["event_id"] for e in self.events[(po["po_id"],)]
                                       if e["event_id"] not in self.issues)
                if rejected:
                    causes.extend(reason for _, reason in rejected)
                    sources.extend(record for record, _ in rejected)
                if row.opening_backlog:
                    causes.append("Carried backlog consumes available supply")
                causes.append("Eligible supply insufficient for forecast")
                serial = self.pair_index[key] * WEEKS + week
                rows.append(dict(shortage_id=f"SHORT-2026-{serial:06}", sku_id=key[0],
                                 location_id=key[1], demand_id=demand_id, week=week,
                                 quantity=row.new_unmet, criticality=int(self.skus[key[0]]["criticality"]),
                                 cause="; ".join(dict.fromkeys(causes)),
                                 source_ids="|".join(sorted(set(sources)))))
        rows.sort(key=lambda row: (row["week"], -row["criticality"], -row["quantity"],
                                   row["shortage_id"]))
        for rank, row in enumerate(rows, 1):
            row["priority"] = rank
        return rows

    def options(self, shortage):
        key = pair(shortage)
        sku, loc = key
        week = shortage["week"]
        balance = self.balance(key, week)
        need = balance.new_unmet
        if not need:
            return []
        start = monday(week)
        cutoff = monday(week + 1) - timedelta(days=1)
        debt = max(0, -balance.closing - need)
        target = debt + need
        results = []

        def add(kind, source, qty, cost, dispatch, arrival, reason="", **resources):
            covered = max(0, min(need, qty - debt))
            if qty and not covered:
                reason = f"{qty} units available, all absorbed by carried backlog"
                qty = 0
            results.append(Option("", shortage["shortage_id"], kind, source, qty > 0,
                                  covered, need - covered, qty * cost, qty,
                                  dispatch, arrival, reason or "Meets timing and availability",
                                  **resources))

        for route in self.routes[(loc,)]:
            if not active(route, start):
                continue
            donor = (sku, route["source_id"])
            arrival = start + timedelta(days=route["days"])
            qty = min(target, self.available(donor, week)) if arrival <= cutoff else 0
            reason = "" if qty else ("Transfer arrives after cutoff" if arrival > cutoff
                                     else "No transferable source stock")
            add("transfer", route["route_id"], qty, route["unit_cost"], start, arrival,
                reason, donor=donor)
        for po, event_date, _ in self.delays[key]:
            receipt = self.receipts[key][po["po_id"]]
            if receipt.date <= cutoff or event_date > cutoff:
                continue
            offer = self.offers[po["offer_id"]]
            dispatch = max(start, event_date)
            arrival = dispatch + timedelta(days=offer["expedite_days"])
            limit = offer["expedite_limit"] - self.expedited[po["po_id"]]
            qty = min(target, receipt.quantity, limit) if arrival <= cutoff else 0
            add("expedite", po["po_id"], qty, offer["expedite_unit_cost"], dispatch,
                arrival, "" if qty else ("Expedite arrives after cutoff" if arrival > cutoff
                                         else "No remaining PO units or expedite allowance"))
        for sub in self.substitutes[(sku,)]:
            if not active(sub, start):
                continue
            donor = (sub["alternate_sku_id"], loc)
            approval = any(active(r, start) for r in self.approvals[(sub["substitute_id"], loc)])
            reason = ""
            if not approval:
                reason = "Substitute approval missing"
            elif self.skus[sku]["uom"] != self.skus[donor[0]]["uom"]:
                reason = "Substitute UOM differs from SKU base UOM"
            qty = 0 if reason else min(need, self.available(donor, week))
            add("substitute", sub["substitute_id"], qty, sub["unit_cost"], start, start,
                reason or ("" if qty else "No available approved substitute stock"), donor=donor)
        for offer in self.offers_by_sku[(sku,)]:
            qty, dispatch, arrival, reason, booking = self._new_order(offer, start, cutoff, target)
            add("new_order", offer["offer_id"], qty, offer["unit_cost"], dispatch,
                arrival, reason, booking=booking)
        for lane in self.lanes_by_pair[key]:
            dispatch, arrival, qty, reason, booking, bom = self._new_production(
                lane, start, cutoff, target)
            add("production", lane["lane_id"], qty, lane["unit_cost"], dispatch,
                arrival, reason, booking=booking, components=bom)

        catalog = sorted([
            *(("transfer", r["route_id"]) for r in self.routes[(loc,)]),
            *(("expedite", po_id) for po_id in self.order_ids_by_pair[key]),
            *(("substitute", r["substitute_id"]) for r in self.substitutes[(sku,)]),
            *(("new_order", r["offer_id"]) for r in self.offers_by_sku[(sku,)]),
            *(("production", r["lane_id"]) for r in self.lanes_by_pair[key]),
        ])
        if len(catalog) > 99:
            raise ValueError("Too many configured sources for the two-digit mitigation ID scheme")
        positions = {identity: position for position, identity in enumerate(catalog, 1)}
        for option in results:
            position = positions[option.kind, option.source_id]
            option.mitigation_id = f"MIT-{shortage['shortage_id']}-{position:02}"
        results.sort(key=lambda option: (not option.feasible, -option.covered,
                                         option.incremental_cost, option.kind, option.source_id))
        if results and results[0].feasible:
            results[0].recommended = True
            results[0].reason = "Recommended: most on-time units, then lowest cost"
        return results

    def _new_order(self, offer, start, cutoff, need):
        # New buys can be staged before the shortage week, but only if the
        # capacity and effective terms cover an actual planned booking date.
        seen_timing = False
        best = None
        earliest = start - timedelta(days=max(
            (row["days"] for row in self.leads[(offer["offer_id"],)]), default=0))
        day = cutoff
        while day >= max(START, earliest):
            lead = self._lead(offer["offer_id"], day)
            if lead and active(offer, day):
                arrival = day + timedelta(days=lead["days"])
                if start <= arrival <= cutoff:
                    seen_timing = True
                    booking = (offer["supplier_id"], week_of(day))
                    free = self.supplier_caps.get(booking, 0) - self.supplier_booked[booking]
                    if free >= offer["moq"]:
                        quantity = min(max(need, offer["moq"]), free)
                        candidate = (quantity, day, arrival, "", booking)
                        if quantity >= need:
                            return candidate
                        if best is None or quantity > best[0]:
                            best = candidate
            day -= timedelta(days=1)
        if best:
            return best
        reason = ("Available supplier capacity below minimum order quantity" if seen_timing
                  else "Lead time cannot meet the shortage-week cutoff")
        return 0, None, None, reason, ()

    def _new_production(self, lane, start, cutoff, need):
        key = pair(lane)
        duration = timedelta(days=lane["days"])
        first = max(START, start - duration)
        dispatch = cutoff - duration
        best, reason = None, "Production lead time or lane dates miss the cutoff"
        while dispatch >= first:
            if active(lane, dispatch):
                booking = (key[1], week_of(dispatch))
                bom = self._bom(key[0], dispatch)
                free = self.production_caps.get(booking, 0) - self.production_booked[booking]
                if not bom:
                    reason = "Effective BOM missing"
                elif free <= 0:
                    reason = "Production capacity exhausted"
                else:
                    component_limit = min(self.available((sku, key[1]), booking[1]) // ratio
                                          for sku, ratio in bom)
                    quantity = min(need, free, component_limit)
                    if quantity:
                        candidate = dispatch, dispatch + duration, quantity, "", booking, bom
                        if quantity == need:
                            return candidate
                        if best is None or quantity > best[2]:
                            best = candidate
                    else:
                        reason = "BOM components unavailable at job start"
            dispatch -= timedelta(days=1)
        return best or (None, None, 0, reason, (), ())

    def apply(self, shortage, option):
        """Apply one current option. Stale or duplicate decisions cannot consume resources."""
        key = pair(shortage)
        week = shortage["week"]
        if option.shortage_id != shortage["shortage_id"] or option.shortage_id in self.applied:
            raise ValueError("Only one current action per shortage can be applied")
        current = next((row for row in self.options(shortage)
                        if row.kind == option.kind and row.source_id == option.source_id), None)
        if not current or not current.feasible or current != option:
            raise ValueError("Action is infeasible or stale")
        qty = option.action_quantity
        action_id = option.mitigation_id
        dispatch_week = week_of(option.dispatch_date)
        changes = []

        def audit(record, location, sku, before_date, after_date, before_qty, after_qty, kind):
            changes.append(dict(mitigation_id=action_id, record_id=record,
                                sku_id=sku, location_id=location, record_type=kind,
                                before_date=before_date, after_date=after_date,
                                before_quantity=before_qty, after_quantity=after_qty))

        if option.donor:
            before = self.available(option.donor, dispatch_week)
            self.debits[option.donor, dispatch_week] += qty
            self.project(option.donor)
            remaining = self.available(option.donor, dispatch_week)
            audit(option.source_id, option.donor[1], option.donor[0], option.dispatch_date,
                  option.dispatch_date, before, remaining, "source_available")
        if option.kind == "expedite":
            self.expedited[option.source_id] += qty
            old = self.receipts[key][option.source_id]
            self.receipts[key][old.id] = Receipt(old.id, key, old.date, old.quantity - qty, old.kind)
            audit(old.id, key[1], key[0], old.date, old.date, old.quantity, old.quantity - qty,
                  "original_PO_receipt")
        if option.kind == "new_order":
            self.supplier_booked[option.booking] += qty
        if option.kind == "production":
            self.production_booked[option.booking] += qty
            for sku, ratio in option.components:
                component = (sku, key[1])
                before = self.available(component, dispatch_week)
                self.debits[component, dispatch_week] += qty * ratio
                self.project(component)
                audit(option.source_id, key[1], sku, option.dispatch_date, option.dispatch_date,
                      before, self.available(component, dispatch_week), "component_available")
        self.receipts[key][action_id] = Receipt(action_id, key, option.arrival_date, qty, option.kind)
        audit(action_id, key[1], key[0], "", option.arrival_date, 0, qty, "action_receipt")
        before_unmet = self.balance(key, week).new_unmet
        self.project(key)
        if before_unmet - self.balance(key, week).new_unmet != option.covered:
            raise AssertionError("Applied action did not reconcile to on-time coverage")
        self.ledger.extend(changes)
        self.applied.add(shortage["shortage_id"])
        return changes

    def recommend(self, shortages):
        for shortage in shortages:
            options = self.options(shortage)
            if options and options[0].recommended:
                self.apply(shortage, options[0])
            yield from options
