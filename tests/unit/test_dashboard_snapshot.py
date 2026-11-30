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
