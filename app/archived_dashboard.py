"""Interactive portfolio dashboard over compact, archived VBB aggregates."""

import re
from colorsys import hls_to_rgb
from html import escape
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
DELAY_COLORS = {
    "Under 10%": [255, 206, 153],
    "10–25%": [237, 112, 62],
    "25% or more": [155, 33, 65],
    "Fewer than 10 timed visits": [139, 151, 167],
}
STOP_DIMENSIONS = ["mode", "region", "station", "longitude", "latitude"]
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


def load_network(path: Path) -> pd.DataFrame:
    routes = pd.read_parquet(path)
    routes["service"] = routes["mode"] + " · " + routes["line"]
    # Assign colors before area filtering so a line keeps its color across views.
    services = routes[["mode", "service"]].drop_duplicates().sort_values("service")
    colors = {}
    for _, group in services.groupby("mode"):
        for index, service in enumerate(group["service"]):
            hue = (0.03 + index * 0.61803398875) % 1
            lightness = (0.64, 0.73, 0.56)[index % 3]
            colors[service] = [round(channel * 255) for channel in hls_to_rgb(hue, lightness, 0.79)]
    routes["line_color"] = routes["service"].map(colors)
    return routes


def network_scope(routes: pd.DataFrame, region: str, mode: str) -> pd.DataFrame:
    if region != "All areas":
        routes = routes[routes[region.lower()]]
    if mode != "All modes":
        routes = routes[routes["mode"].eq(mode)]
    return routes


def stop_delay_counts(observations: pd.DataFrame) -> dict:
    by_stop = observations.groupby(STOP_DIMENSIONS, observed=True)[["timed", "late"]].sum()
    return dict(zip(by_stop.index, by_stop.itertuples(index=False, name=None), strict=True))


def stop_delay_style(timed: int, late: int) -> tuple[list[int], str]:
    if not timed:
        return DELAY_COLORS["Fewer than 10 timed visits"], "No matched timing data"
    rate = late / timed
    if timed < 10:
        band = "Fewer than 10 timed visits"
    elif rate < 0.10:
        band = "Under 10%"
    elif rate < 0.25:
        band = "10–25%"
    else:
        band = "25% or more"
    return DELAY_COLORS[band], f"{late:,} of {timed:,} timed visits over 5 min late ({rate:.1%})"


def route_map_data(
    routes: pd.DataFrame, delays: dict | None, *, focused: bool, color_by_line: bool
) -> tuple[list[dict], list[dict]]:
    paths = []
    stops = {}
    for route in routes.itertuples(index=False):
        color = route.line_color if color_by_line else MODE_COLORS[route.mode]
        local_region = route.local_region if pd.notna(route.local_region) else None
        segments = getattr(route, f"{local_region.lower()}_paths") if local_region else route.full_paths
        for segment in segments:
            paths.append({
                "path": [coordinate.tolist() for coordinate in segment],
                "color": color,
                "label": route.service,
                "detail": f"{route.origin} → {route.destination}",
            })
        for number, stop in enumerate(route.stops, start=1):
            if local_region and stop["region"] != local_region:
                continue
            if None in (stop["longitude"], stop["latitude"]):
                continue
            terminal = number in (1, len(route.stops))
            position = [stop["longitude"], stop["latitude"]]
            key = number if focused else (route.mode, stop["name"], *position)
            detail = f"{route.service} · Stop {number} of {len(route.stops)}" if focused else route.mode
            stop_color = color if focused and terminal else [235, 241, 252]
            radius = 6 if focused and terminal else 3 if focused else 1.5
            if delays is not None:
                match = (route.mode, stop["region"], stop["name"], stop["delay_lon"], stop["delay_lat"])
                timed, late = delays.get(match, (0, 0))
                stop_color, observation = stop_delay_style(timed, late)
                detail += f"\n{observation}"
                radius = max(radius, 3 if timed >= 10 else 1.5)
            stops[key] = {
                "position": position,
                "label": stop["name"],
                "detail": detail,
                "radius": radius,
                "color": stop_color,
                "number": number if focused else 0,
            }
    return paths, list(stops.values())


def show_routes_on_map(
    routes: pd.DataFrame, region: str, mode: str, *, focused: bool, key: str, delays: dict | None = None
) -> None:
    if routes.empty:
        st.info("No scheduled route paths match these filters.")
        return
    index = 0
    highlighted = None
    if focused:
        patterns = [
            f"{i}. {route.origin} → {route.destination} ({len(route.stops)} stops)"
            for i, route in enumerate(routes.itertuples(index=False), start=1)
        ]
        if len(patterns) > 1:
            index = st.selectbox(
                "Route pattern", range(len(patterns)), format_func=patterns.__getitem__, key=f"{key}:pattern",
            )
        routes = routes.iloc[[index]]
        route = routes.iloc[0]
        st.markdown(f"**Scheduled termini**    {route['origin']} → {route['destination']}")
    else:
        services = sorted(routes["service"].unique())
        if len(services) > 1:
            highlighted = st.selectbox(
                "Highlight a line", [None, *services],
                format_func=lambda value: value or "None",
                help="Trace a line on shared tracks while keeping the rest of the network in view.",
                key=f"{key}:highlight",
            )

    color_by_line = mode != "All modes"
    paths, stops = route_map_data(routes, delays, focused=focused, color_by_line=color_by_line)
    if not paths and not stops:
        st.info("No scheduled route paths or stops in this area.")
        return

    highlight_paths = [path for path in paths if path["label"] == highlighted] if highlighted else []
    fit_network = mode in ("S-Bahn", "U-Bahn")
    if focused or highlight_paths or fit_network:
        coordinates = [point for path in (highlight_paths or paths) for point in path["path"]] + [
            stop["position"] for stop in stops if not highlight_paths
        ]
        view = pdk.data_utils.compute_view(coordinates, view_proportion=0.8)
        view.zoom = min(view.zoom - 0.4, 13)
    elif region == "Berlin" and mode not in ("Regional rail", "All modes"):
        view = pdk.ViewState(latitude=52.52, longitude=13.405, zoom=9.4)
    else:
        view = pdk.ViewState(latitude=52.47, longitude=13.34, zoom=7.1)

    width = 4 if focused else 3 if color_by_line else 2
    path_layer = pdk.Layer(
        "PathLayer", paths, get_path="path", get_color="color",
        width_min_pixels=width, width_max_pixels=width,
        pickable=True, auto_highlight=True, joint_rounded=True,
        opacity=0.25 if highlighted else 1,
    )
    layers = [path_layer]
    if highlighted:
        if highlight_paths:
            layers.append(pdk.Layer(
                "PathLayer", highlight_paths, get_path="path", get_color="color",
                width_min_pixels=6, width_max_pixels=6,
                pickable=True, auto_highlight=True, joint_rounded=True,
            ))
        else:
            st.info(f"No usable path for {highlighted} in this area. Its scheduled stops are shown.")
    stop_layer = pdk.Layer(
        "ScatterplotLayer", stops, get_position="position", get_fill_color="color",
        radius_units='"pixels"', get_radius="radius", radius_min_pixels=1,
        stroked=True, get_line_color=[20, 25, 34], line_width_min_pixels=1,
        pickable=True, auto_highlight=True,
    )
    st.pydeck_chart(
        pdk.Deck(
            layers=[*layers, stop_layer],
            initial_view_state=view,
            map_style=pdk.map_styles.CARTO_DARK,
            tooltip={"text": "{label}\n{detail}"},
        ),
        key=f"{key}:{index}:{highlighted}",
    )
    if not focused:
        if not color_by_line:
            legend_colors = {name: MODE_COLORS[name] for name in sorted(set(routes["mode"]))}
        elif routes["line"].nunique() <= 24:
            legend_colors = dict(zip(routes["line"], routes["line_color"], strict=True))
        else:
            legend_colors = {}
        if legend_colors:
            legend = " &nbsp; ".join(
                f'<span style="color:rgb({r},{g},{b})">●</span> {escape(name)}'
                for name, (r, g, b) in legend_colors.items()
            )
            st.markdown(legend, unsafe_allow_html=True)
    if delays is not None:
        delay_legend = " &nbsp; ".join(
            f'<span style="color:rgb({r},{g},{b})">●</span> {label}'
            for label, (r, g, b) in DELAY_COLORS.items()
        )
        st.markdown(f"**Stop visits over 5 min late** &nbsp; {delay_legend}", unsafe_allow_html=True)
    if routes["infrago_reference"].any():
        st.caption(
            "Two RE1 sections near Magdeburg use "
            "[DB InfraGO AG track geometry](https://data.gov.de/suche/daten/infrastrukturdaten-der-db-infrago), "
            "extracted and reprojected under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)."
        )
    if routes["geometry_gap"].any():
        st.caption("Some archived route patterns have gaps in their geometry. Scheduled stops remain visible.")
    scope = "Services serving " + (region if region != "All areas" else "Berlin or Brandenburg")
    if focused:
        local_region = routes.iloc[0]["local_region"]
        scope = f"Stops in {local_region}" if pd.notna(local_region) else "Full route"
    count = f"{len(stops):,} stops"
    if not focused:
        count = f'{routes["service"].nunique():,} lines · {count}'
    st.caption(f"{scope} · {count} · Archived VBB timetable. Hover over a stop for its name.")
    if focused:
        with st.expander("Stops in route order"):
            st.dataframe(
                [{"Stop": stop["number"], "Station": stop["label"]} for stop in stops],
                hide_index=True,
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
            help="Routes with both termini in one state are listed in that state. Cross-state routes appear for the areas they serve.",
        )
        mode = st.selectbox(
            "Transport mode", ["All modes", *sorted(MODE_COLORS)],
            key="snapshot_mode",
        )
        if view == "Network map":
            routes = load_network(path.with_name("routepulse_network.parquet"))
            scoped_routes = network_scope(routes, region, mode)
            all_lines = "All lines"
            service = st.selectbox(
                "Line", [all_lines, *sorted(scoped_routes["service"].unique())],
                format_func=lambda value: value.split(" · ", 1)[-1] if mode != "All modes" else value,
                key=f"network_service:{region}:{mode}",
            )
            shade_delays = st.checkbox(
                "Shade stops by delay", value=True, key="network_delays",
                help="Darker stops have a higher share of timed visits reported over five minutes late.",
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

    title = f"{region} · {mode}"
    if view == "Network map" and service != all_lines:
        selected = selected[(selected["mode"] + " · " + selected["line"]).eq(service)]
        title = f"{region} · {service}"
    totals = selected[COUNTS].sum()
    st.subheader(title)
    visits, coverage, delay = st.columns(3)
    visits.metric("Observed stop visits", f'{totals["visits"]:,}')
    coverage_rate = f'{totals["timed"] / totals["visits"]:.1%}' if totals["visits"] else "—"
    coverage.metric("Visits with timing data", coverage_rate)
    late_rate = f'{totals["late"] / totals["timed"]:.1%}' if totals["timed"] else "—"
    delay.metric("Over 5 min late", late_rate, help="Share of visits with timing data.")

    if view == "Network map":
        st.subheader("Network map")
        focused = service != all_lines
        if region != "All areas":
            st.caption(
                f"Showing local routes in {region} and full cross-state routes that stop there. "
                f"Metrics above use {region} stops."
            )
        if focused:
            scoped_routes = scoped_routes[scoped_routes["service"].eq(service)]
        observations = across_areas
        if focused:
            observations = across_areas[(across_areas["mode"] + " · " + across_areas["line"]).eq(service)]
        delays = stop_delay_counts(observations) if shade_delays else None
        show_routes_on_map(
            scoped_routes, region, mode, focused=focused, key=f"network:{region}:{mode}:{service}",
            delays=delays,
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
        lines["service"] = lines["mode"] + " · " + lines["line"]
        routes = load_network(path.with_name("routepulse_network.parquet"))
        scoped_routes = network_scope(routes, region, mode)
        excluded_services = set(routes["service"]) - set(scoped_routes["service"])
        lines = lines[~lines["service"].isin(excluded_services)]
        if lines.empty:
            st.info("No matched lines for this selection.")
        else:
            service = st.selectbox(
                "Choose a line", ["All matched lines", *sorted(lines["service"].unique())],
                key="observed_service",
            )
            if service != "All matched lines":
                line = lines[lines["service"].eq(service)]
                route = scoped_routes[scoped_routes["service"].eq(service)]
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
