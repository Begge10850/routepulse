"""Build the public dashboard aggregates from the retained VBB collection."""

import argparse
import json
import tempfile
from pathlib import Path

import duckdb
import numpy as np
from shapely import intersects_xy, prepare
from shapely.geometry import shape

ROOT = Path(__file__).resolve().parents[1]


def build_snapshot(realtime: Path, gtfs: Path, output: Path) -> None:
    # Keep any spill files outside the repository and avoid a second raw-data copy.
    with (
        tempfile.TemporaryDirectory(prefix="routepulse-build-") as scratch,
        duckdb.connect(config={
            "threads": 2, "memory_limit": "2GB", "temp_directory": scratch,
            "max_temp_directory_size": "1GB", "preserve_insertion_order": False,
        }) as db,
    ):
        source_parts = sorted((realtime / "stop_time_updates").glob("*.parquet"))
        if not source_parts:
            raise ValueError("No retained stop-update Parquet files were found.")
        db.execute(
            "CREATE TEMP TABLE snapshots AS SELECT snapshot_id, request_started_at FROM read_parquet(?)",
            [str(realtime / "feed_snapshots/*.parquet")],
        )
        # First reduce each input partition. Combining the partial maxima
        # avoids spilling repeated updates to disk. For equal snapshot keys,
        # keep the first stored source row to make the rebuild deterministic.
        for index, part in enumerate(source_parts):
            db.execute(
                """
                COPY (
                    SELECT trip_id, start_date, stop_sequence, stop_id,
                        arg_max(
                            struct_pack(route_id := s.route_id, observed := f.request_started_at,
                                snapshot := s.snapshot_id, part := ?::INTEGER,
                                row_index := s.file_row_number,
                                delay := coalesce(s.arrival_delay_seconds, s.departure_delay_seconds)),
                            struct_pack(observed := f.request_started_at, snapshot := s.snapshot_id,
                                source_order := -s.file_row_number)
                        ) AS latest
                    FROM read_parquet(?, file_row_number = true) s JOIN snapshots f USING (snapshot_id)
                    GROUP BY trip_id, start_date, stop_sequence, stop_id
                ) TO ? (FORMAT PARQUET, COMPRESSION ZSTD)
                """, [index, str(part), str(Path(scratch) / f"partial-{index:04d}.parquet")],
            )
        db.execute(
            """
            CREATE TEMP TABLE events AS
            SELECT trip_id, start_date, stop_sequence, stop_id,
                arg_max(latest, struct_pack(observed := latest.observed, snapshot := latest.snapshot,
                    part_order := -latest.part, source_order := -latest.row_index)) AS latest
            FROM read_parquet(?)
            GROUP BY trip_id, start_date, stop_sequence, stop_id
            """,
            [str(Path(scratch) / "partial-*.parquet")],
        )
        stops = db.execute(
            """
            SELECT stop_id, stop_name, try_cast(stop_lon AS DOUBLE) AS longitude,
                try_cast(stop_lat AS DOUBLE) AS latitude
            FROM read_csv(?, all_varchar = true)
            """, [str(gtfs / "stops.txt")],
        ).fetchdf()
        boundaries = json.loads((gtfs / "berlin_brandenburg_boundaries.geojson").read_text())
        stops["region"] = "Outside Berlin-Brandenburg"
        for name, feature in zip(("Berlin", "Brandenburg"), boundaries["features"], strict=True):
            assert name in feature["properties"].values(), feature["properties"]
            geometry = shape(feature["geometry"])
            prepare(geometry)
            covers_stop = intersects_xy(
                geometry, stops["longitude"].to_numpy(), stops["latitude"].to_numpy(),
            )
            stops.loc[np.asarray(covers_stop), "region"] = name
        db.register("static_stops", stops)
        db.execute(
            """
            CREATE TEMP TABLE routes AS
            SELECT route_id,
                coalesce(nullif(route_short_name, ''), nullif(route_long_name, ''), route_id) AS line,
                CASE route_type
                    WHEN '3' THEN 'Bus' WHEN '700' THEN 'Bus'
                    WHEN '100' THEN 'Regional rail' WHEN '106' THEN 'Regional rail'
                    WHEN '109' THEN 'S-Bahn' WHEN '400' THEN 'U-Bahn'
                    WHEN '900' THEN 'Tram'
                    ELSE 'Needs review'
                END AS mode
            FROM read_csv(?, all_varchar = true)
            """, [str(gtfs / "routes.txt")],
        )
        for table, key in (("static_stops", "stop_id"), ("routes", "route_id")):
            row_count, key_count = db.execute(
                f"SELECT count(*), count(DISTINCT {key}) FROM {table}"
            ).fetchone()
            if row_count != key_count:
                raise ValueError(f"{table} has duplicate or missing identifiers.")
        db.execute(
            """
            CREATE TEMP TABLE dashboard AS
            WITH stops AS (
                SELECT *,
                    ltrim(CASE WHEN contains(stop_id, ':') THEN split_part(stop_id, ':', 3)
                               ELSE stop_id END, '0') AS normalized
                FROM static_stops
            ), recovered_regions AS (
                SELECT normalized, min(region) AS region
                FROM stops WHERE normalized <> ''
                GROUP BY normalized HAVING count(DISTINCT region) = 1
            )
            SELECT
                coalesce(s.region, recovered.region, 'Unmatched/unknown') AS region,
                coalesce(r.mode, 'Needs review') AS mode,
                r.line,
                s.stop_name AS station,
                round(s.longitude, 5) AS longitude,
                round(s.latitude, 5) AS latitude,
                cast(date_trunc('hour', timezone('Europe/Berlin', e.latest.observed))
                    AS TIMESTAMP) AS observed_hour,
                count(*) AS visits,
                count(e.latest.delay) AS timed,
                count(*) FILTER (WHERE e.latest.delay < -60) AS early,
                count(*) FILTER (WHERE e.latest.delay BETWEEN -60 AND 60) AS near_schedule,
                count(*) FILTER (WHERE e.latest.delay > 60 AND e.latest.delay <= 300) AS minor_delay,
                count(*) FILTER (WHERE e.latest.delay > 300) AS late
            FROM events e
            LEFT JOIN stops s ON e.stop_id = s.stop_id
            LEFT JOIN recovered_regions recovered
                ON s.stop_id IS NULL AND ltrim(
                    CASE WHEN contains(e.stop_id, ':') THEN split_part(e.stop_id, ':', 3)
                         ELSE e.stop_id END, '0') = recovered.normalized
            LEFT JOIN routes r ON replace(e.latest.route_id, '-', '_') = r.route_id
            GROUP BY ALL
            """
        )
        expected = db.execute("SELECT count(*) FROM events").fetchone()[0]
        count, visits, timed, early, near, minor, late, invalid = db.execute(
            """
            SELECT count(*), sum(visits), sum(timed), sum(early), sum(near_schedule),
                sum(minor_delay), sum(late),
                count(*) FILTER (WHERE timed <> early + near_schedule + minor_delay + late OR timed > visits)
            FROM dashboard
            """
        ).fetchone()
        if not count or visits != expected or invalid:
            raise ValueError("Dashboard totals do not reconcile with deduplicated stop visits.")
        output.parent.mkdir(parents=True, exist_ok=True)
        db.execute(
            """
            COPY (
                SELECT * FROM dashboard
                ORDER BY region, mode, line, station, longitude, latitude, observed_hour
            ) TO ? (FORMAT PARQUET, COMPRESSION ZSTD)
            """, [str(output)],
        )
        print(f"{count:,} aggregate rows. Visits {visits:,}; timed {timed:,}; "
              f"early {early:,}; near schedule {near:,}; minor delay {minor:,}; late {late:,}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--realtime", type=Path, default=ROOT / "data/processed/realtime")
    parser.add_argument("--gtfs", type=Path, default=ROOT / "data/gtfs")
    parser.add_argument("--output", type=Path, default=ROOT / "app/data/routepulse_snapshot.parquet")
    args = parser.parse_args()
    build_snapshot(args.realtime, args.gtfs, args.output)
