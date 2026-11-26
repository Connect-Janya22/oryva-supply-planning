# Data model

The checked-in [field dictionary](data_dictionary.csv) describes every input field plus the core and audit exports. Identifiers are immutable within a master-data version. All quantities are integer SKU base units. Money is whole INR. Effective intervals are `[valid_from, valid_to)`; non-overlapping versions for one natural key receive distinct IDs.

## Entities and relationships

PK means the first CSV column unless stated otherwise. A relationship points from each child row to exactly one parent unless indicated.

| CSV | Entity and links | Cardinality and behavior |
| --- | --- | --- |
| skus | SKU master | One SKU to many forecast and inventory rows and supplier offers. Criticality 3 is highest. |
| locations | Location master | One location to many forecasts, inventory snapshots, orders and jobs through production lanes. Routes link one source and one destination location. |
| forecast_demand | ForecastDemand → SKU, location | One demand row per SKU × location × week. Zero demand is valid. The demand ID encodes all three keys. |
| inventory | Inventory → SKU, location, optional PO | One on-hand snapshot per SKU × location on the horizon start. An inbound mirror requires one PO. A PO has at most one inbound mirror. Only the PO produces a projected receipt. |
| suppliers | Supplier master | One supplier to many offers and weekly capacity rows. |
| supplier_skus | Supplier–SKU bridge → supplier, SKU | Supplier ↔ SKU is many-to-many. MOQ, costs and expedite allowance are attached to the effective offer version. |
| supplier_capacity | SupplierCapacity → supplier | One capacity row per supplier and booking week. The bucket is shared by all offers and locations for that supplier. |
| lead_times | LeadTime → supplier offer version | One offer may have multiple dated lead terms. One term at most on a given release date. |
| purchase_orders | PurchaseOrder → offer version, destination location | One order to zero or more events. SKU and supplier come from the order's offer. The original committed receipt date stays fixed. |
| purchase_order_events | PO delay history → PO | Zero or more events per PO. Each event names the prior effective arrival and a strictly later one. The event date must be between order placement and the prior arrival, and increase within each PO. |
| production_lanes | Production–SKU bridge → SKU, location | SKU ↔ plant is many-to-many. At most one effective lane per SKU × plant. |
| production_capacity | Location production capacity → location | One shared bucket per plant × launch week. |
| bom | Bill of materials → finished SKU, component SKU | Finished SKU ↔ component is many-to-many. At most one effective ratio per finished SKU × component. A component may feed several SKUs. |
| production_plan | ProductionPlan → lane version | One lane to many jobs. A job consumes shared launch capacity and component stock before any completion can enter the balance. |
| transfer_routes | Transfer route → source location, destination location | Directed, effective routes with freight per unit and transit days. |
| substitutes | Substitute mapping → requested SKU, alternate SKU | Many-to-many directed, effective mapping. Service is 1:1 within the same base UOM. |
| approvals | Substitute approval → mapping, location | One mapping can be approved at many locations, with one effective approval at a given location and date. A missing or expired record blocks use. |
| case_inputs | Isolated replay specification → polymorphic table and target IDs | Exactly one patch and observation per case. Normal planning does not apply patches. |
| shortages, shortages_after | Shortage → forecast, SKU, location | Zero or one per positive demand row when newly unmet is positive. Source IDs resolve to typed input records or projected receipt IDs. Each export is a separate scenario. |
| mitigation_options | MitigationOption → baseline shortage and typed source | One shortage to zero or more candidates. The kind selects route, PO, mapping, offer or lane. Recommendations reference the baseline shortage even if the shortage disappears after applying them. |
| weekly_baseline, weekly_after | Projection → SKU, location | Composite PK (SKU, location, week), one row per modeled pair per week. |
| receipts_baseline, receipts_after | Effective receipt → SKU, location | One row per accepted PO, firm production job or applied option. Receipt ID is the source PO, job or applied option ID. Out-of-horizon receipts remain auditable but do not contribute to the weekly export. |
| action_ledger | Action evidence → mitigation ID and typed record ID | One action to multiple audit rows. Composite key (mitigation, record type, record ID, SKU, location). Donor inventory is recorded as available before and after the debit. |
| input_issues | Rejected or inconsistent input record | One diagnostic per affected source record. |
| ground_truth, exceptions | Expected outcome and actual comparison → case ID | One row per seeded case. Neither table is passed to the planner. |

## Lifecycle and ID conventions

- POs in `open` or `in_transit` can be delayed. Those statuses represent starting lifecycle states in the input. A cancelled PO does not reserve capacity or generate a receipt. A historical `received` PO must predate the snapshot, which already includes its stock. A delay event changes the projected receipt date and preserves the accepted commitment and original booking. This prototype models delay events. It stores other lifecycle states as input snapshots.
- Production jobs in `firm` status reserve inputs. Cancelled jobs are excluded. Historical `completed` jobs predate the snapshot, which includes their output. The dataset contains only in-horizon open POs and firm production jobs.
- Shortage state is derived by scenario. A resolved shortage disappears from `shortages_after.csv`. Mitigation state is derived from feasibility, recommendation and replay. Baseline and scenario files can be inspected independently.
- Five PDF formats are `SKU-000001`, `DEM-SKU-000001-LOC-001-2026W01`, `PO-2026-000001`, `SHORT-2026-000001`, and `MIT-SHORT-2026-000001-01`. Shortage counters reserve a position for every pair-week in the sorted coverage master. This keeps the same shortage ID across scenario changes even when neighboring shortages disappear. Option counters use the configured kind/source catalog, so changes in ranking do not renumber an existing action. Gaps are expected. A different source catalog or coverage master defines a new dataset version.

## Quantity reconciliation

Week 1 starts Monday 29 Dec 2025. Week 52 ends Sunday 27 Dec 2026. ISO 2026 also has Week 53, excluded to match the 52-week brief. A receipt on Sunday qualifies for that week. A Monday receipt goes into the next week. An on-hand snapshot applies immediately before the first week's transactions.

```text
closing = opening + eligible receipts - outbound / component debits - weekly demand
newly unmet = min(weekly demand, max(0, -closing))
opening backlog = max(0, -opening)
```

Negative balances carry forward as backlog. Next week's supply serves that backlog first. A shortfall appears once in the on-time metric, in its original demand week. If an action brings supply in a later week, its on-time benefit is only the improvement to that week's new demand after backlog has first claim. Action quantity can therefore exceed on-time coverage. No forecast randomness is used inside the planner.

PO admission checks UOM, offer dates, lead time, MOQ and remaining supplier booking-week capacity. Existing commitments book in order-date/PO-ID order. Production admission checks lead time, shared start-week capacity and effective BOM stock. Inbound inventory mirrors never count again. Any invalid inbound, order, job, demand or event is logged. Validation fails for baseline input issues. Deliberate exceptions run separately.

The model is weekly. Source stock and BOM components must be available at the start of the dispatch week. The conservative availability rule also protects the source's projected demand through the end of the horizon. Previously reserved stock or capacity cannot be used again. No fractional UOM conversion, multi-level BOM, finite carrier capacity, or optimization across combinations is modeled. These are scope decisions for the assignment.
