"""Interactive portfolio dashboard over compact, archived VBB aggregates."""

from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

COUNTS = ["visits", "timed", "early", "near_schedule", "minor_delay", "late"]
TIMING_LABELS = {
    "early": "More than 1 min early",
    "near_schedule": "Within 1 min of schedule",
    "minor_delay": "Over 1 to 5 min late",
    "late": "More than 5 min late",
}


@st.cache_data(show_spinner=False)
def load_snapshot(path: Path) -> pd.DataFrame:
    return pd.read_parquet(path)


def aggregate(rows: pd.DataFrame, dimensions: list[str]) -> pd.DataFrame:
    result = rows.groupby(dimensions, as_index=False, observed=True)[COUNTS].sum()
    result["Timings available (%)"] = result["timed"].div(result["visits"]).mul(100).round(1)
    result["Over 5 min late (%)"] = (
        result["late"].div(result["timed"].where(result["timed"] > 0)).mul(100).round(1)
    )
    return result


def show_ranking(rows: pd.DataFrame, labels: dict[str, str]) -> None:
    columns = [*labels, "visits", "timed", "late", "Timings available (%)", "Over 5 min late (%)"]
    st.dataframe(
        rows.sort_values("visits", ascending=False)[columns].rename(
            columns={**labels, "visits": "Observed visits", "timed": "Timed visits", "late": "Late visits"}
        ),
        hide_index=True,
    )


def show_stops_on_map(rows: pd.DataFrame) -> None:
    stops = rows.dropna(subset=["latitude", "longitude"])
    if stops.empty:
        st.info("No mapped stops match these filters.")
        return
    points = aggregate(stops, ["latitude", "longitude"]).nlargest(400, "visits")
    st.map(points, latitude="latitude", longitude="longitude", size=35)
    st.caption("Up to 400 mapped stops with the most observed visits in this selection.")


def show_hourly_chart(rows: pd.DataFrame) -> None:
    hours = aggregate(rows, ["observed_hour"])
    chart = (
        alt.Chart(hours)
        .mark_bar()
        .encode(
            x=alt.X("observed_hour:T", title="Observation hour (Berlin time)"),
            y=alt.Y("visits:Q", title="Observed stop visits"),
            tooltip=[
                alt.Tooltip("observed_hour:T", title="Hour", format="%d %b %H:%M"),
                alt.Tooltip("visits:Q", title="Observed visits", format=","),
                alt.Tooltip("timed:Q", title="Timed visits", format=","),
                alt.Tooltip("late:Q", title="More than 5 min late", format=","),
            ],
        )
        .properties(height=250)
    )
    st.altair_chart(chart, use_container_width=True)


def render_snapshot(path: Path) -> None:
    data = load_snapshot(path)
    dates = data["observed_hour"].dt.date
    first, last = dates.min(), dates.max()
    st.title("RoutePulse: Berlin–Brandenburg")
    st.caption(
        f"Archived VBB observations · {first:%d %b %Y} to {last:%d %b %Y} · Berlin time"
    )
    with st.sidebar:
        st.header("Explore RoutePulse")
        view = st.radio("View", ["Overview", "Stations", "Lines", "Data quality"], key="snapshot_view")
        region = st.selectbox(
            "Observed stop area", ["All areas", "Berlin", "Brandenburg"], key="snapshot_region"
        )
        mode = st.selectbox(
            "Transport mode", ["All modes", *sorted(set(data["mode"]) - {"Needs review"})],
            key="snapshot_mode",
        )
        period = st.date_input(
            "Observation dates", (first, last), min_value=first, max_value=last, key="snapshot_dates",
        )
    if len(period) != 2:
        st.info("Select a start and end date to continue.")
        return
    mask = dates.between(*period)
    if region != "All areas":
        mask &= data["region"].eq(region)
    if mode != "All modes":
        mask &= data["mode"].eq(mode)
    selected = data.loc[mask]
    if selected.empty:
        st.info("No observed stop visits match these filters.")
        return

    totals = selected[COUNTS].sum()
    st.subheader(f"{region} · {mode}")
    visits, coverage, delay = st.columns(3)
    visits.metric("Observed stop visits", f'{totals["visits"]:,}')
    coverage.metric("Visits with timing data", f'{totals["timed"] / totals["visits"]:.1%}')
    late_rate = f'{totals["late"] / totals["timed"]:.1%}' if totals["timed"] else "—"
    delay.metric("Over 5 min late", late_rate, help="Share of visits with timing data.")

    if view == "Overview":
        st.subheader("How early or late were the timed visits?")
        distribution = totals[list(TIMING_LABELS)].rename(index=TIMING_LABELS)
        st.bar_chart(distribution.rename("Timed visits"), horizontal=True)
        st.subheader("When were visits observed?")
        show_hourly_chart(selected)
    elif view == "Stations":
        st.subheader("Find a station")
        query = st.text_input("Station name", placeholder="e.g. Alexanderplatz")
        stations = selected.dropna(subset=["station"])
        stations = stations[stations["station"].str.contains(query.strip(), case=False, regex=False)]
        if stations.empty:
            st.info("No stations match this selection.")
        else:
            show_stops_on_map(stations)
            show_ranking(aggregate(stations, ["station", "region"]), {"station": "Station", "region": "Area"})
    elif view == "Lines":
        st.subheader("Compare lines")
        lines = selected.dropna(subset=["line"]).copy()
        if lines.empty:
            st.info("No matched lines for this selection.")
        else:
            lines["service"] = lines["mode"] + " · " + lines["line"]
            service = st.selectbox("Choose a line", ["All matched lines", *sorted(lines["service"].unique())])
            if service != "All matched lines":
                line = lines[lines["service"].eq(service)]
                show_hourly_chart(line)
                show_stops_on_map(line)
            else:
                show_ranking(aggregate(lines, ["service"]), {"service": "Line"})
    else:
        st.subheader("Timing coverage by observed stop area")
        show_ranking(aggregate(selected, ["region"]), {"region": "Area"})
        st.caption(f'{totals["visits"] - totals["timed"]:,} visits in this selection had no reported timing.')

    st.caption(
        "A visit is the latest retained update for a trip, service date, stop sequence and stop. "
        "Missing realtime observations cannot establish that a service was cancelled."
    )
    st.markdown(
        "Data: [Verkehrsverbund Berlin-Brandenburg](https://unternehmen.vbb.de/digitale-services/datensaetze/) "
        "under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). "
        "RoutePulse deduplicated, joined and aggregated the archived data. "
        "[Project walkthrough](https://trevaogwang.com/projects/routepulse-mobility-analytics)"
    )
