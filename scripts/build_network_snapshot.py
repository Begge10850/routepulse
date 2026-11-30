"""Package scheduled VBB route paths and termini for the archived dashboard."""

import argparse
from pathlib import Path

import duckdb
import numpy as np
from build_dashboard_snapshot import ROOT, load_static_reference
from shapely.geometry import LineString


def build_network(gtfs: Path, output: Path) -> None:
    with duckdb.connect(config={"threads": 2, "memory_limit": "1GB"}) as db:
        load_static_reference(db, gtfs)
        db.execute(
            """
            CREATE TEMP TABLE patterns AS
            SELECT routes.mode, routes.line, t.route_id, t.shape_id,
                   min(t.trip_id) AS trip_id, count(*) AS trip_count,
                   min(t.direction_id) AS direction
            FROM read_csv(?, all_varchar = true) t JOIN routes USING (route_id)
            WHERE t.shape_id IS NOT NULL AND routes.mode <> 'Needs review'
            GROUP BY ALL
            """, [str(gtfs / "trips.txt")],
        )
        db.execute(
            """
            CREATE TEMP TABLE mapped_patterns AS
            SELECT p.mode, p.line, p.shape_id, p.trip_id, p.trip_count, p.direction,
                   count(*) AS stop_count,
                   arg_min(s.stop_name, a.stop_sequence::INTEGER) AS origin,
                   arg_max(s.stop_name, a.stop_sequence::INTEGER) AS destination,
                   coalesce(bool_or(s.region = 'Berlin'), false) AS berlin,
                   coalesce(bool_or(s.region = 'Brandenburg'), false) AS brandenburg
            FROM read_csv(?, all_varchar = true) a
            JOIN patterns p USING (trip_id)
            JOIN static_stops s USING (stop_id)
            GROUP BY ALL
            HAVING berlin OR brandenburg
            """, [str(gtfs / "stop_times.txt")],
        )
        frame = db.execute(
            """
            WITH representative AS (
                SELECT * FROM mapped_patterns
                QUALIFY row_number() OVER (
                    PARTITION BY mode, line, direction, berlin, brandenburg
                    ORDER BY stop_count DESC, trip_count DESC, shape_id, trip_id
                ) = 1
            ), paths AS (
                SELECT shape_id,
                       list([shape_pt_lon::DOUBLE, shape_pt_lat::DOUBLE]
                            ORDER BY shape_pt_sequence::INTEGER) AS path
                FROM read_csv(?, all_varchar = true)
                SEMI JOIN representative USING (shape_id)
                GROUP BY shape_id
                HAVING count(*) >= 2
            )
            SELECT mode, line, shape_id, origin, destination, berlin, brandenburg,
                   any_value(path) AS path
            FROM representative JOIN paths USING (shape_id)
            GROUP BY mode, line, shape_id, origin, destination, berlin, brandenburg
            ORDER BY mode, line, max(stop_count) DESC, max(trip_count) DESC, shape_id,
                     origin, destination
            """, [str(gtfs / "shapes.txt")],
        ).fetchdf()
    if frame.empty:
        raise ValueError("The VBB reference contains no mapped routes in Berlin or Brandenburg.")
    # Preserve endpoints and branches while reducing the public map payload.
    frame["path"] = [
        np.round(LineString(np.stack(path)).simplify(0.00012).coords, 5).tolist()
        for path in frame["path"]
    ]
    frame.drop(columns="shape_id").to_parquet(output, compression="zstd", index=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gtfs", type=Path, default=ROOT / "data/gtfs")
    parser.add_argument("--output", type=Path, default=ROOT / "app/data/routepulse_network.parquet")
    arguments = parser.parse_args()
    build_network(arguments.gtfs, arguments.output)
