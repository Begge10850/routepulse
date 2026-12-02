from itertools import pairwise
from pathlib import Path

import pyarrow.compute as pc
import pyarrow.parquet as pq
import pytest


@pytest.fixture(scope="module")
def snapshot():
    root = Path(__file__).resolve().parents[2]
    return pq.read_table(root / "app/data/routepulse_snapshot.parquet")


def test_snapshot_counts_reconcile_at_each_aggregate(snapshot):
    categories = pc.add(
        pc.add(snapshot["early"], snapshot["near_schedule"]),
        pc.add(snapshot["minor_delay"], snapshot["late"]),
    )
    assert pc.all(pc.equal(categories, snapshot["timed"])).as_py()
    assert pc.all(pc.less_equal(snapshot["timed"], snapshot["visits"])).as_py()
    assert pc.sum(snapshot["visits"]).as_py() == 1_755_847
    assert pc.sum(snapshot["timed"]).as_py() == 1_528_688
    assert pc.sum(snapshot["late"]).as_py() == 87_587


def test_snapshot_scope_counts_match_recorded_dashboard_checks(snapshot):
    bus = snapshot.filter(pc.equal(snapshot["mode"], "Bus"))
    brandenburg = bus.filter(pc.equal(bus["region"], "Brandenburg"))
    subway = snapshot.filter(pc.equal(snapshot["mode"], "U-Bahn"))
    assert pc.sum(bus["visits"]).as_py() == 1_197_111
    assert pc.sum(brandenburg["visits"]).as_py() == 289_860
    assert pc.sum(subway["visits"]).as_py() == 121_874


def test_network_snapshot_preserves_modes_and_cross_border_s7():
    root = Path(__file__).resolve().parents[2]
    routes = pq.read_table(root / "app/data/routepulse_network.parquet").to_pylist()
    assert {route["mode"] for route in routes} == {
        "Bus", "Regional rail", "S-Bahn", "Tram", "U-Bahn",
    }
    assert all(route["berlin"] or route["brandenburg"] for route in routes)
    s7 = [
        route for route in routes
        if route["mode"] == "S-Bahn" and route["line"] == "S7"
        and route["origin"] == "S Potsdam Hauptbahnhof" and "Ahrensfelde" in route["destination"]
    ]
    assert s7
    for route in s7:
        assert route["berlin"] and route["brandenburg"]
        path, = route["full_paths"]
        assert len(path) > 2
        assert path[0][0] < 13.1 and path[-1][0] > 13.5
        assert route["stops"][0]["name"] == route["origin"]
        assert route["stops"][-1]["name"] == route["destination"]
        assert len(route["stops"]) > 20
        assert min(point[0] for segment in route["berlin_paths"] for point in segment) > 13.1
        assert max(point[0] for segment in route["brandenburg_paths"] for point in segment) < 13.5

    assert all(len(route["stops"]) >= 2 for route in routes)
    for route in routes:
        for area in ("berlin", "brandenburg"):
            if not route[area]:
                assert not route[f"{area}_paths"]


def test_re1_archive_keeps_western_and_eastern_service_patterns():
    root = Path(__file__).resolve().parents[2]
    routes = pq.read_table(root / "app/data/routepulse_network.parquet").to_pylist()
    re1 = [route for route in routes if route["mode"] == "Regional rail" and route["line"] == "RE1"]

    west = next(
        route for route in re1
        if "Magdeburg, Hauptbahnhof" == route["origin"] and "Charlottenburg" in route["destination"]
    )
    east = next(
        route for route in re1
        if "Ostbahnhof" in route["origin"] and "Eisenhüttenstadt" in route["destination"]
    )
    assert any("Potsdam Hauptbahnhof" in stop["name"] for stop in west["stops"])
    assert any("Frankfurt (Oder)" in stop["name"] for stop in east["stops"])
    path, = west["full_paths"]
    assert west["infrago_reference"] and not west["geometry_gap"]
    assert path[0][0] < 12 and path[-1][0] > 13.3
    assert any(11.84 < longitude < 12.13 for longitude, _ in path)
    assert east["full_paths"][0][0][0] < 13.5 and east["full_paths"][-1][-1][0] > 14.5


def test_regional_rail_shape_jumps_leave_gaps():
    root = Path(__file__).resolve().parents[2]
    routes = pq.read_table(root / "app/data/routepulse_network.parquet").to_pylist()
    for line in ("RB21", "RE7", "RE8"):
        flagged = [
            route for route in routes
            if route["mode"] == "Regional rail" and route["line"] == line and route["geometry_gap"]
        ]
        assert flagged
        assert all(route["stops"] for route in flagged)
        for route in flagged:
            for field in ("full_paths", "berlin_paths", "brandenburg_paths"):
                for segment in route[field]:
                    assert all(abs(a[0] - b[0]) < 0.15 for a, b in pairwise(segment))


def test_network_state_membership_uses_termini_for_all_modes():
    root = Path(__file__).resolve().parents[2]
    routes = pq.read_table(root / "app/data/routepulse_network.parquet").to_pylist()
    for route in routes:
        origin = route["stops"][0]["region"]
        destination = route["stops"][-1]["region"]
        local = origin if origin == destination and origin in ("Berlin", "Brandenburg") else None
        assert route["local_region"] == local
        for state in ("Berlin", "Brandenburg"):
            eligible = state == local if local else any(stop["region"] == state for stop in route["stops"])
            assert route[state.lower()] == eligible

    potsdam_bus = [route for route in routes if route["mode"] == "Bus" and route["line"] == "694"]
    assert any(stop["region"] == "Berlin" for route in potsdam_bus for stop in route["stops"])
    assert all(route["brandenburg"] and not route["berlin"] for route in potsdam_bus)
    cross_border_bus = [
        route for route in routes if route["mode"] == "Bus" and route["line"] == "316"
    ]
    assert cross_border_bus
    assert all(
        route["berlin"] and route["brandenburg"] and route["local_region"] is None
        for route in cross_border_bus
    )
