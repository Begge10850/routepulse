"""Interactive portfolio dashboard over compact, archived VBB aggregates."""

import re
from pathlib import Path

import altair as alt
import pandas as pd
import pydeck as pdk
import streamlit as st

COUNTS = ["visits", "timed", "early", "near_schedule", "minor_delay", "late"]
MODE_COLORS = {
    "Bus": [244, 166, 64],
    "Regional rail": [111, 180, 255],
    "S-Bahn": [73, 217, 148],
    "Tram": [249, 114, 123],
    "U-Bahn": [189, 151, 255],
}
TIMING_LABELS = {
    "early": "More than 1 min early",
    "near_schedule": "Within 1 min of schedule",
    "minor_delay": "Over 1 to 5 min late",
    "late": "More than 5 min late",
}


@st.cache_data(show_spinner=False)
def load_snapshot(path: Path) -> pd.DataFrame:
    return pd.read_parquet(path)


def station_matches(names: pd.Series, query: str) -> pd.Series:
    words = re.findall(r"\w+", query.casefold())
    if not words:
        return names.notna()
    aliases = {
        "hbf": "(?:hbf|hauptbahnhof)",
        "hauptbahnhof": "(?:hbf|hauptbahnhof)",
        "bhf": "(?:bhf|bahnhof)",
        "bahnhof": "(?:bhf|bahnhof)",
    }
    pattern = r"\b" + r"\W+".join(aliases.get(word, re.escape(word)) for word in words) + r"\b"
    return names.str.casefold().str.contains(pattern, na=False)


@st.cache_data(show_spinner=False)
def load_network(path: Path) -> pd.DataFrame:
    routes = pd.read_parquet(path)
    routes["service"] = routes["mode"] + " · " + routes["line"]
    return routes


def network_scope(routes: pd.DataFrame, region: str, mode: str) -> pd.DataFrame:
    if region != "All areas":
        routes = routes[routes[region.lower()]]
    if mode != "All modes":
        routes = routes[routes["mode"].eq(mode)]
    return routes


def show_routes_on_map(
    routes: pd.DataFrame, region: str, mode: str, *, focused: bool, key: str
) -> None:
    if routes.empty:
        st.info("No scheduled route paths match these filters.")
        return
    paths = routes[["service", "mode", "origin", "destination", "path"]].copy()
    paths["path"] = paths["path"].map(lambda path: [pair.tolist() for pair in path])
    paths["color"] = paths["mode"].map(MODE_COLORS)
    if focused:
        points = [point for path in paths["path"] for point in path]
        view = pdk.data_utils.compute_view(points, view_proportion=0.8)
        view.zoom = min(view.zoom - 0.4, 13)
        first = paths.iloc[0]
        st.markdown(f"**{first['origin']} → {first['destination']}**")
    elif region == "Berlin":
        view = pdk.ViewState(latitude=52.52, longitude=13.405, zoom=9.4)
    else:
        view = pdk.ViewState(latitude=52.39, longitude=13.22, zoom=7.3)

    width = 4 if focused else 2
    st.pydeck_chart(
        pdk.Deck(
            layers=[
                pdk.Layer(
                    "PathLayer", paths.drop(columns="mode"),
                    get_path="path", get_color="color",
                    width_min_pixels=width, width_max_pixels=width,
                    pickable=True, auto_highlight=True,
                    joint_rounded=True,
                )
            ],
            initial_view_state=view,
            map_style=pdk.map_styles.CARTO_DARK,
            tooltip={"text": "{service}\n{origin} → {destination}"},
        ),
        key=key,
    )
    if mode == "All modes" and not focused:
        legend = " &nbsp; ".join(
            f'<span style="color:rgb({r},{g},{b})">●</span> {name}'
            for name, (r, g, b) in MODE_COLORS.items()
            if name in set(routes["mode"])
        )
        st.markdown(legend, unsafe_allow_html=True)
    st.caption(
        "Scheduled route paths from the archived VBB timetable. "
        "The area filter includes services with stops in that area and retains their full paths."
    )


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
    st.map(points, latitude="latitude", longitude="longitude", size=35,
           zoom=13 if len(points) == 1 else None)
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
    routes = load_network(path.with_name("routepulse_network.parquet"))
    dates = data["observed_hour"].dt.date
    first, last = dates.min(), dates.max()
    st.title("RoutePulse: Berlin–Brandenburg")
    st.caption(
        f"Archived VBB observations · {first:%d %b %Y} to {last:%d %b %Y} · Berlin time"
    )
    with st.sidebar:
        st.header("Explore RoutePulse")
        view = st.radio(
            "View", ["Network map", "Overview", "Stations", "Lines", "Data quality"], key="snapshot_view",
        )
        region = st.selectbox(
            "Area", ["All areas", "Berlin", "Brandenburg"], key="snapshot_region",
            help="Filters observations by stop location and the network map by the areas a line serves.",
        )
        mode = st.selectbox(
            "Transport mode", ["All modes", *sorted(MODE_COLORS)],
            key="snapshot_mode",
        )
        period = st.date_input(
            "Observation dates", (first, last), min_value=first, max_value=last, key="snapshot_dates",
        )
    if len(period) != 2:
        st.info("Select a start and end date to continue.")
        return
    mask = dates.between(*period)
    if mode != "All modes":
        mask &= data["mode"].eq(mode)
    across_areas = data.loc[mask]
    selected = across_areas if region == "All areas" else across_areas[across_areas["region"].eq(region)]

    totals = selected[COUNTS].sum()
    st.subheader(f"{region} · {mode}")
    visits, coverage, delay = st.columns(3)
    visits.metric("Observed stop visits", f'{totals["visits"]:,}')
    coverage_rate = f'{totals["timed"] / totals["visits"]:.1%}' if totals["visits"] else "—"
    coverage.metric("Visits with timing data", coverage_rate)
    late_rate = f'{totals["late"] / totals["timed"]:.1%}' if totals["timed"] else "—"
    delay.metric("Over 5 min late", late_rate, help="Share of visits with timing data.")

    if view == "Network map":
        st.subheader("Network map")
        scoped_routes = network_scope(routes, region, mode)
        all_lines = "All lines"
        service = st.selectbox(
            "Show a line", [all_lines, *sorted(scoped_routes["service"].unique())], key="network_service",
        )
        focused = service != all_lines
        if focused:
            scoped_routes = scoped_routes[scoped_routes["service"].eq(service)]
        show_routes_on_map(
            scoped_routes, region, mode, focused=focused, key=f"network:{region}:{mode}:{service}",
        )
    elif selected.empty and view != "Stations":
        st.info("No observed stop visits match these filters.")
    elif view == "Overview":
        st.subheader("How early or late were the timed visits?")
        distribution = totals[list(TIMING_LABELS)].rename(index=TIMING_LABELS)
        st.bar_chart(distribution.rename("Timed visits"), horizontal=True)
        st.subheader("When were visits observed?")
        show_hourly_chart(selected)
    elif view == "Stations":
        st.subheader("Find a station")
        query = st.text_input("Station name", placeholder="e.g. Potsdam Hbf")
        stations = selected[station_matches(selected["station"], query)]
        if stations.empty:
            other_matches = across_areas[station_matches(across_areas["station"], query)]
            alternatives = sorted(set(other_matches["region"]) & {"Berlin", "Brandenburg"})
            if region != "All areas" and alternatives:
                st.info(f'No matching stations in {region}. Change Area to {" or ".join(alternatives)}.')
            else:
                st.info("No observed stations match this search and the selected filters.")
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
            service = st.selectbox(
                "Choose a line", ["All matched lines", *sorted(lines["service"].unique())],
                key="observed_service",
            )
            if service != "All matched lines":
                line = lines[lines["service"].eq(service)]
                route = network_scope(routes[routes["service"].eq(service)], region, mode)
                show_routes_on_map(route, region, mode, focused=True, key=f"line:{region}:{service}")
                show_hourly_chart(line)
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
