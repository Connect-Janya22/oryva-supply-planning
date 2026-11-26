"""The reviewer-facing scenario. All quantities and reasons come from Planner."""
from html import escape
from pathlib import Path

import plotly.graph_objects as go
import streamlit as st

from planner.engine import Planner, pair
from planner.generate import demo_delay
from planner.input import load
from planner.schema import serialize, week_label, week_of
from planner.validate import DEMO_PAIR, evaluate_case, load_truth

DATA = Path(__file__).parent / "data" / "starter"
KINDS = {
    "transfer": "Transfer", "expedite": "Expedite", "substitute": "Substitute",
    "new_order": "New supplier order", "production": "Production",
}
EXCEPTIONS = {
    "inbound_twice": "Count inbound inventory twice",
    "unapproved_substitute": "Use an unapproved substitute",
    "supplier_capacity": "Exceed supplier capacity",
    "ignored_lead_time": "Ignore supplier lead time",
    "uom_mismatch": "Mix boxes and individual units",
}
st.set_page_config(page_title="Supply Planning Lab", page_icon="📦", layout="wide")
st.html("""
<style>
.stApp {background: #f6f8fb;}
[data-testid=stMainBlockContainer] {padding-top: 1.2rem; padding-bottom: 1rem;
    max-width: 1320px;}
[data-testid=stMetric] {background: white; border: 1px solid #dde5ef;
    border-radius: 12px; padding: .65rem .9rem;}
[data-testid=stMetricValue] {font-weight: 650; font-size: 1.55rem;}
[data-testid=stVerticalBlockBorderWrapper] {background: white; border-radius: 12px;}
.planner-table {border-collapse: collapse; width: 100%; font-size: .79rem;
    background: white; color: #20344c; line-height: 1.25;}
.planner-table td, .planner-table th {border: 1px solid #dfe6ef;
    padding: .38rem .45rem; text-align: left; vertical-align: top;}
.planner-table th {background: #eef3f8;}
.planner-table td {overflow-wrap: anywhere;}
.kicker {font-size: .76rem; font-weight: 720; letter-spacing: .09em; color: #08786e;
    text-transform: uppercase; margin-bottom: .15rem;}
</style>
""")


@st.cache_data
def inputs():
    return load(DATA)


def change_delay():
    st.session_state["applied"] = None


def action_label(option, source_names):
    return f"{KINDS[option.kind]} · {source_names.get(option.source_id, option.source_id)}"


def compact_table(rows):
    headers = "".join(f'<th scope="col">{escape(key)}</th>' for key in rows[0])
    body = "".join(
        "<tr>" + "".join(f"<td>{escape(str(value))}</td>" for value in row.values()) + "</tr>"
        for row in rows
    )
    st.html(f'<table class="planner-table"><thead><tr>{headers}</tr></thead><tbody>{body}</tbody></table>')


def plot(baseline, delayed, after):
    figure = go.Figure()
    weeks = list(range(8, 13))
    for label, engine, color, dash, symbol in (
        ("Baseline", baseline, "#126652", "solid", "circle"),
        ("Delayed", delayed, "#bd5034", "dash", "diamond"),
        ("After action", after, "#3359d4", "dot", "square"),
    ):
        if engine is None:
            continue
        balances = [engine.balance(DEMO_PAIR, week) for week in weeks]
        figure.add_trace(go.Scatter(
            name=label, x=weeks, y=[row.closing for row in balances], mode="lines+markers",
            line=dict(color=color, width=3, dash=dash), marker=dict(size=9, symbol=symbol),
            customdata=[[r.opening, r.receipts, r.demand, r.new_unmet] for r in balances],
            hovertemplate=("Week %{x} · closing %{y} EA<br>Opening %{customdata[0]} · receipts "
                           "%{customdata[1]} · demand %{customdata[2]}<br>"
                           "New unmet %{customdata[3]} EA"),
        ))
    figure.add_vrect(x0=9.65, x1=10.35, fillcolor="#fcdfd6", line_width=0, layer="below")
    figure.add_hline(y=0, line_color="#8a97aa", line_width=1)
    figure.update_layout(
        template="plotly_white", xaxis=dict(tickmode="array", tickvals=weeks,
                                           ticktext=[f"Week {w}" for w in weeks], fixedrange=True),
        yaxis=dict(title="Closing balance (EA)", fixedrange=True), hovermode="x unified",
        margin=dict(l=10, r=10, t=12, b=12), height=225,
        legend=dict(orientation="h", x=0, y=1.12), font=dict(color="#263b56"),
    )
    return figure


def evidence(data, engine, week):
    names = ["forecast_demand", "inventory", "purchase_orders", "purchase_order_events"]
    receipts = engine.receipts[DEMO_PAIR]
    orders = [row for row in data["purchase_orders"]
              if row["po_id"] in receipts and (week_of(row["committed_date"]) <= week or
                                              week_of(receipts[row["po_id"]].date) == week)]
    order_ids = {row["po_id"] for row in orders}
    records = [
        [row for row in data["forecast_demand"] if pair(row) == DEMO_PAIR and row["week"] == week],
        [row for row in data["inventory"] if pair(row) == DEMO_PAIR],
        orders,
        [row for row in data["purchase_order_events"] if row["po_id"] in order_ids],
    ]
    for name, rows in zip(names, records, strict=True):
        st.markdown(f"**{name.replace('_', ' ').title()}**")
        if rows:
            st.dataframe([serialize(row) for row in rows], hide_index=True, width="stretch")
        else:
            st.caption("No source records for this week.")
    st.markdown("**Projected receipts through this week**")
    st.dataframe([
        {"Receipt": row.id, "Date": row.date.isoformat(), "Quantity (EA)": row.quantity,
         "Type": row.kind} for row in receipts.values() if week_of(row.date) <= week
    ], hide_index=True, width="stretch")


def scenario(data):
    delayed_data = demo_delay(data)
    baseline, delayed = Planner(data), Planner(delayed_data)
    shortage = next(row for row in delayed.shortages() if pair(row) == DEMO_PAIR and row["week"] == 10)
    st.session_state.setdefault("applied", None)
    delay_on = st.toggle("Delay the 50-unit order to Week 11", key="delay", on_change=change_delay)
    options = delayed.options(shortage) if delay_on else []
    locations = {row["location_id"]: row["name"] for row in data["locations"]}
    source_names = {route["route_id"]: locations[route["source_id"]] for route in data["transfer_routes"]}
    suppliers = {row["supplier_id"]: row["name"] for row in data["suppliers"]}
    source_names.update({offer["offer_id"]: suppliers[offer["supplier_id"]]
                         for offer in data["supplier_skus"]})
    skus = {row["sku_id"]: row["name"] for row in data["skus"]}
    source_names.update({sub["substitute_id"]: skus[sub["alternate_sku_id"]]
                         for sub in data["substitutes"]})
    choices = {action_label(option, source_names): option for option in options if option.feasible}
    if delay_on:
        chooser, buttons = st.columns([3, 2], vertical_alignment="bottom")
        selected = chooser.selectbox("Choose an action to replay", list(choices))
        apply_col, reset_col = buttons.columns(2)
        if apply_col.button("Apply action", type="primary", width="stretch"):
            st.session_state["applied"] = selected
        if reset_col.button("Reset action", width="stretch"):
            st.session_state["applied"] = None

    after, changes = None, []
    active_label = st.session_state["applied"]
    if delay_on and active_label in choices:
        after = Planner(delayed_data)
        changes = after.apply(shortage, choices[active_label])

    current = after or (delayed if delay_on else baseline)
    week10 = current.balance(DEMO_PAIR, 10)
    column1, column2, column3, column4 = st.columns(4)
    column1.metric("Week 10 demand", f"{week10.demand} EA")
    column2.metric("Week 10 receipts", f"{week10.receipts} EA")
    column3.metric("Week 10 closing balance", f"{week10.closing:+d} EA")
    column4.metric("New units unmet", f"{week10.new_unmet} EA")

    left, right = st.columns([3, 2])
    with left.container(border=True):
        st.markdown("**Bengaluru · USB-C charger**")
        st.plotly_chart(plot(baseline, delayed, after), use_container_width=True, config={"displayModeBar": False})
    with right.container(border=True):
        week = st.selectbox("Inspect a week", [10, 11, 8, 9, 12], format_func=lambda w: f"Week {w}")
        balance = current.balance(DEMO_PAIR, week)
        st.caption(f"{week_label(week)} · {active_label if after else 'Delayed order' if delay_on else 'Baseline'}")
        st.markdown(
            f"**{balance.opening}** opening + **{balance.receipts}** eligible receipts "
            f"− **{balance.debits}** outbound / BOM − **{balance.demand}** demand "
            f"= **{balance.closing:+d} EA** closing"
        )
        st.caption(f"{balance.opening_backlog} EA carried backlog · {balance.new_unmet} EA newly unmet")
        if week == 10 and balance.new_unmet:
            st.caption(shortage["cause"])
        with st.expander("Forecast, inventory, POs and event records"):
            evidence(delayed_data if delay_on else data, current, week)

    actions, audit = st.columns([3, 2])
    with actions:
        st.subheader("Compare actions")
        if not delay_on:
            st.caption("Delay the order to compare alternatives for Week 10.")
        else:
            compact_table([{
                "Action": action_label(option, source_names),
                "Feasible": "Yes" if option.feasible else "No",
                "On time (EA)": option.covered,
                "Still unmet (EA)": option.remaining,
                "Extra cost": f"₹{option.incremental_cost:,}" if option.feasible else "—",
                "Decision": option.reason,
            } for option in options])
    with audit:
        st.subheader("Receipt and stock changes")
        if not delay_on:
            st.caption("The original PO is scheduled for Week 10.")
        else:
            event = delayed_data["purchase_order_events"][-1]
            po = delayed.orders[event["po_id"]]
            st.caption(f"{po['po_id']} · {po['quantity']} EA · "
                       f"Week {week_of(event['previous_date'])} → Week {week_of(event['revised_date'])}")
        if changes:
            chart_rows = []
            for raw in changes:
                row = serialize(raw)
                record = row["record_id"]
                label = locations[row["location_id"]]
                chart_rows.append({
                    "Record": f"{label} · {row['record_type'].replace('_', ' ')} · {record}",
                    "Before": f"{row['before_quantity']} EA · {row['before_date'] or '—'}",
                    "After": f"{row['after_quantity']} EA · {row['after_date']}",
                })
            compact_table(chart_rows)
            st.caption(f"Applied {active_label} · ₹{choices[active_label].incremental_cost:,}")


def exceptions(data):
    cases = {EXCEPTIONS[row["issue_type"]]: row for row in data["case_inputs"]}
    selected = st.selectbox("Exception to replay", list(cases))
    case = cases[selected]
    actual = evaluate_case(data, case, load_truth(DATA)[case["case_id"]])
    st.success("PASS") if actual["passed"] else st.error("FAIL")
    columns = ["code", "week10_receipts", "week10_unmet", "reason"]
    labels = ["Decision code", "Week 10 receipts (EA)", "Week 10 newly unmet (EA)", "Reason"]
    st.dataframe([{"Check": label, "Actual": str(actual[f"actual_{field}"]),
                   "Expected": str(actual[f"expected_{field}"])}
                  for label, field in zip(labels, columns, strict=True)],
                 hide_index=True, width="stretch")
    st.markdown("**Injected input and source record**")
    st.json(case, expanded=True)
    source = next(row for row in data[case["target_table"]]
                  if next(iter(row.values())) == case["target_id"])
    st.json(serialize(source), expanded=False)


st.html('<div class="kicker">Nandi Electronics / Supply Planning Lab</div>')
st.title("What happens if this order is late?")
st.caption("Delay the order, inspect the shortage, compare the options, then apply one and replay the decision.")
scenario_tab, exception_tab = st.tabs(["Charger scenario", "Test an exception"])
starter = inputs()
with scenario_tab:
    scenario(starter)
with exception_tab:
    exceptions(starter)
