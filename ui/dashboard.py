"""Home: key numbers, demo buttons and charts (Module 5)."""
from __future__ import annotations

from datetime import timedelta

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from core.config import to_local, utcnow
from data import seed
from services import analytics
from ui import common, system

BLUE, GRAY = "#257de0", "#9aa5b1"
INK, MUTED, GRID = "#191919", "#666666", "#e7e7e7"


def _bar(df: pd.DataFrame, title: str, colors: list[str] | None = None) -> None:
    """Horizontal bars with the value at the end of each bar."""
    with st.container(border=True):
        st.markdown(f"**{title}**")
        if df.empty:
            st.caption("No data for these filters.")
            return
        data = df.iloc[::-1]
        fig = go.Figure(go.Bar(x=data["count"], y=data["label"], orientation="h", text=data["count"], textposition="outside",
                               cliponaxis=False, marker={"color": (colors[::-1] if colors else BLUE), "cornerradius": 4},
                               textfont={"color": INK}, hovertemplate="%{y}: %{x} enquiries<extra></extra>"))
        fig.update_layout(height=70 + 30 * len(data), margin={"l": 0, "r": 30, "t": 5, "b": 5}, bargap=0.35,
                          plot_bgcolor="white", paper_bgcolor="white", font={"color": MUTED, "size": 13},
                          xaxis={"showgrid": True, "gridcolor": GRID, "rangemode": "tozero", "tickformat": "d", "nticks": 6,
                                 "zeroline": False},
                          yaxis={"showgrid": False, "automargin": True, "type": "category"})
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False}, key=f"chart_{title}")


def render() -> None:
    common.header("Home", "Today's key numbers for sales, service and support.")
    a, b, _ = st.columns([1, 1, 1])
    with a:
        common.simulate_button("home_sim")
    loaded = seed.is_loaded()
    if b.button("Demo data is loaded" if loaded else "Load demo data", disabled=loaded, width="stretch",
                help="Adds 30 invented enquiries and a demo machine manual"):
        with st.spinner("Loading..."):
            seed.seed()
        common.flash("Demo data loaded: 30 enquiries and 1 machine manual.")
        st.rerun()
    everything = analytics.load()
    if everything.empty:
        st.info("There is no data yet. Click **Load demo data** or **Simulate incoming email** to start.")
    else:
        _numbers(everything)
    with st.expander("System details (checks, retry queue, team, log, settings)"):
        if st.toggle("Show", key="show_system"):
            system.render()


def _numbers(everything: pd.DataFrame) -> None:
    urgent, waiting = analytics.work_waiting()
    if urgent:
        common.urgent(f"{urgent} urgent complaint(s) waiting. Open the Emails page.")
    today = to_local(utcnow()).date()
    a, b = st.columns([1, 2])
    period = a.date_input("Enquiry date", (min(everything["date"].min(), today - timedelta(days=60)), today), max_value=today)
    owners = b.multiselect("Salesperson", sorted(everything["owner"].unique()), placeholder="All salespeople")
    if not isinstance(period, tuple) or len(period) != 2:
        st.info("Choose an end date.")
        return
    df = analytics.load(period[0], period[1], owners)
    m = analytics.metrics(df)

    cards = [*st.columns(3), *st.columns(3)]
    cards[0].metric("Total enquiries", m.total, border=True)
    cards[1].metric("Follow-ups due", m.pending, border=True, help="Open leads with a follow-up due today or earlier")
    cards[2].metric("Average first reply", f"{m.avg_response_hours} h" if m.avg_response_hours is not None else "-", border=True,
                    help=f"Based on {m.responded} enquiries that have a first response, including simulated replies")
    cards[3].metric("Deals won", f"{m.won} of {m.won + m.lost}", border=True,
                    help=f"Conversion rate {m.conversion:.0%}" if m.conversion is not None else "No closed deals")
    cards[4].metric("Not contacted yet", m.no_followup, border=True, help="Open leads that nobody has contacted yet")

    cards[5].metric("Emails to approve", waiting, border=True, help="Drafts that wait for a person, for all dates")

    left, right = st.columns(2)
    with left:
        _bar(analytics.counts(df, "country"), "Enquiries by country")
        _bar(analytics.counts(df, "owner"), "Enquiries by salesperson")
    with right:
        _bar(analytics.counts(df, "machine_category"), "Enquiries by machine category")
        _bar(pd.DataFrame({"label": ["Won", "Lost"], "count": [m.won, m.lost]}), "Deals won and lost",
             [BLUE, GRAY])

    with st.expander(f"Leads that nobody has contacted yet ({m.no_followup})"):
        st.dataframe(analytics.without_followup(df)[["ref", "date", "customer", "company", "country", "priority", "owner"]],
                     hide_index=True, width="stretch")
    with st.expander("Data behind the charts"):
        st.dataframe(df.drop(columns=["id", "enquiry_at"]), hide_index=True, width="stretch")
