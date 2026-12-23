"""History & Charts tab content."""
from __future__ import annotations

from datetime import datetime

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from app.data_loader import first_data_year
from app.excel_download import render_excel_download
from src.core.periods import quarter_datetime_bounds
from src.database import get_transaction_date_bounds
from src.payments.aggregator import (
    calculate_grand_totals,
    calculate_regional_totals,
    get_transaction_count,
)
from src.payments.excel_exporter import generate_report_filename
from src.payments.payments_loader import get_classified_for_period


def _quarters_to_load() -> list[tuple[int, int]]:
    """Every (year, quarter) from the first stored transaction up to the current quarter."""
    current_year = datetime.now().year
    min_tx_dt, _ = get_transaction_date_bounds()
    first_year = first_data_year(min_tx_dt)
    first_quarter = (min_tx_dt.month - 1) // 3 + 1 if min_tx_dt else 1

    all_quarters = []
    for y in range(first_year, current_year + 1):
        start_q = first_quarter if y == first_year else 1
        end_q = (datetime.now().month - 1) // 3 + 1 if y == current_year else 4
        for q in range(start_q, end_q + 1):
            all_quarters.append((y, q))
    return all_quarters


def _load_history(all_quarters: list[tuple[int, int]], *, mode: str) -> None:
    """Classify every quarter and store the per-quarter summaries in session state."""
    progress = st.progress(0, text="Loading quarters...")
    history = {}
    for i, (y, q) in enumerate(all_quarters):
        s, e = quarter_datetime_bounds(y, q)
        label = f"Q{q} {y}"
        try:
            payments = get_classified_for_period(
                y,
                q,
                s,
                e,
                input_mode=mode,
            )
            grand = calculate_grand_totals(payments)
            regional = calculate_regional_totals(payments)
            counts = get_transaction_count(payments)
            history[label] = {
                "year": y, "quarter": q,
                "start": s.date().isoformat(),
                "end": e.date().isoformat(),
                "total_income": round(grand.get("total_income", 0), 2),
                "total_fee": round(grand.get("total_fee", 0), 2),
                "coaching": round(grand.get("coaching", 0), 2),
                "newsletter": round(grand.get("newsletter", 0), 2),
                "illustrations": round(grand.get("illustrations", 0), 2),
                "transactions": counts.get("total", 0),
                "regional": regional,
                "payments": payments,
                "data_source": mode,
            }
        except Exception as exc:
            history[label] = {"year": y, "quarter": q, "error": str(exc)}
        progress.progress((i + 1) / len(all_quarters), text=f"Loaded {label}")
    st.session_state["history_data"] = history
    progress.empty()


def render() -> None:
    """Render the History & Charts tab."""
    all_quarters = _quarters_to_load()

    # Default behaviour: on first visit, load from SQLite.
    if "history_data" not in st.session_state:
        with st.spinner("Loading from SQLite..."):
            _load_history(all_quarters, mode="db")

    refresh_api = st.button("Refresh history from API", type="primary", key="hist_refresh_api")
    if refresh_api:
        _load_history(all_quarters, mode="api")
        st.success("History refreshed from Stripe API.")

    history = st.session_state.get("history_data", {})
    if not history:
        return

    valid_quarters = {k: v for k, v in history.items() if "error" not in v}

    if not valid_quarters:
        st.warning("No valid quarter data found.")
        return

    _render_summary_table(valid_quarters)

    chronological = sorted(
        valid_quarters.items(),
        key=lambda kv: (kv[1].get("year", 0), kv[1].get("quarter", 0)),
    )
    sorted_labels = [label for label, _ in chronological]
    sorted_data = [data for _, data in chronological]

    _render_activity_chart(sorted_labels, sorted_data)
    _render_geo_chart(sorted_labels, sorted_data)
    _render_export(valid_quarters)


def _render_summary_table(valid_quarters: dict) -> None:
    """Quarterly summary table, newest quarter first."""
    st.subheader("Quarterly Summary")

    table_rows = []
    for label, d in sorted(valid_quarters.items(), key=lambda kv: kv[1].get("end", ""), reverse=True):
        table_rows.append({
            "Quarter": label,
            "Period": f"{d['start']} to {d['end']}",
            "Coaching EUR": d["coaching"],
            "Newsletter EUR": d["newsletter"],
            "Illustrations EUR": d["illustrations"],
            "Total Income EUR": d["total_income"],
            "Total Fees EUR": d["total_fee"],
            "Net EUR": round(d["total_income"] - d["total_fee"], 2),
            "Transactions": d["transactions"],
        })

    df_summary = pd.DataFrame(table_rows)
    st.dataframe(
        df_summary,
        width="stretch",
        hide_index=True,
        column_config={
            "Coaching EUR": st.column_config.NumberColumn(format="%.2f"),
            "Newsletter EUR": st.column_config.NumberColumn(format="%.2f"),
            "Illustrations EUR": st.column_config.NumberColumn(format="%.2f"),
            "Total Income EUR": st.column_config.NumberColumn(format="%.2f"),
            "Total Fees EUR": st.column_config.NumberColumn(format="%.2f"),
            "Net EUR": st.column_config.NumberColumn(format="%.2f"),
        },
    )

    st.markdown("---")


def _render_activity_chart(sorted_labels: list[str], sorted_data: list[dict]) -> None:
    """Stacked area chart: income by activity type."""
    st.subheader("Income by Activity Type")

    fig_activity = go.Figure()
    fig_activity.add_trace(go.Scatter(
        name="Coaching",
        x=sorted_labels,
        y=[d["coaching"] for d in sorted_data],
        mode="lines",
        stackgroup="one",
        line=dict(color="#2D4A7A"),
        hovertemplate="Coaching: %{y:,.2f} EUR<extra></extra>",
    ))
    fig_activity.add_trace(go.Scatter(
        name="Newsletter",
        x=sorted_labels,
        y=[d["newsletter"] for d in sorted_data],
        mode="lines",
        stackgroup="one",
        line=dict(color="#5B8DBE"),
        hovertemplate="Newsletter: %{y:,.2f} EUR<extra></extra>",
    ))
    fig_activity.add_trace(go.Scatter(
        name="Illustrations",
        x=sorted_labels,
        y=[d["illustrations"] for d in sorted_data],
        mode="lines",
        stackgroup="one",
        line=dict(color="#9CB8D8"),
        hovertemplate="Illustrations: %{y:,.2f} EUR<extra></extra>",
    ))
    fig_activity.update_layout(
        xaxis_title="Quarter",
        yaxis_title="Income (EUR)",
        legend_title="Activity",
        height=450,
        template="plotly_dark",
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        hovermode="x unified",
    )
    st.plotly_chart(fig_activity, width="stretch")

    st.markdown("---")


def _render_geo_chart(sorted_labels: list[str], sorted_data: list[dict]) -> None:
    """Stacked area chart: income by geographic region."""
    st.subheader("Income by Geographic Region")

    fig_geo = go.Figure()
    for region_key, region_label, color in [
        ("SPAIN", "Spain", "#2D4A7A"),
        ("EU_NOT_SPAIN", "EU (not Spain)", "#5B8DBE"),
        ("OUTSIDE_EU", "Outside EU", "#9CB8D8"),
    ]:
        incomes = [d["regional"].get(region_key, {}).get("total_income", 0) for d in sorted_data]
        fig_geo.add_trace(go.Scatter(
            name=region_label,
            x=sorted_labels,
            y=incomes,
            mode="lines",
            stackgroup="one",
            line=dict(color=color),
            hovertemplate=f"{region_label}: %{{y:,.2f}} EUR<extra></extra>",
        ))

    fig_geo.update_layout(
        xaxis_title="Quarter",
        yaxis_title="Income (EUR)",
        legend_title="Region",
        height=450,
        template="plotly_dark",
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        hovermode="x unified",
    )
    st.plotly_chart(fig_geo, width="stretch")

    st.markdown("---")


def _render_export(valid_quarters: dict) -> None:
    """Per-quarter Excel export."""
    st.subheader("Export Quarter")

    export_quarter = st.selectbox(
        "Select quarter to export",
        sorted(valid_quarters.keys(), reverse=True),
        key="hist_export_quarter",
    )
    if export_quarter and st.button("Generate Excel", type="primary", key="hist_export"):
        d = valid_quarters[export_quarter]
        payments = d.get("payments", [])
        if payments:
            filename = generate_report_filename(d["year"], d["quarter"])
            render_excel_download(payments, d["year"], d["quarter"], filename, download_key="hist_download")
