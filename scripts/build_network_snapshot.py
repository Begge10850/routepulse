"""Package scheduled VBB paths, state segments and ordered stops."""

import argparse
import json
from pathlib import Path

import duckdb
import numpy as np
from build_dashboard_snapshot import ROOT, load_static_reference
from shapely import line_merge, prepare
from shapely.geometry import LineString, MultiLineString, shape


def route_segments(geometry):
    if geometry.geom_type == "LineString":
        if geometry.length:
            yield geometry
    elif hasattr(geometry, "geoms"):
        for part in geometry.geoms:
            yield from route_segments(part)


def clipped_paths(path, boundary) -> list:
    if boundary.covers(path):
        return [np.round(path.coords, 5).tolist()]
    intersection = path.intersection(boundary)
    merged = line_merge(MultiLineString(list(route_segments(intersection))))
    return [np.round(segment.coords, 5).tolist() for segment in route_segments(merged)]


def split_shape(points, references):
    coordinates = np.stack(points)
    steps = np.diff(coordinates, axis=0)
    # A missing rail or road alignment can appear as a straight hop between
    # distant GTFS vertices. Keep known sections and fill only matched gaps.
    longitude_scale = 111.2 * np.cos(np.radians(coordinates[:-1, 1]))
    distance_km = np.hypot(steps[:, 0] * longitude_scale, steps[:, 1] * 111.2)
    cuts = np.flatnonzero(distance_km > 6) + 1
    sections = []
    section = []
    repaired = False
    start = 0
    for end in cuts:
        section.extend(coordinates[start:end])
        key = (tuple(np.round(coordinates[end - 1], 5)), tuple(np.round(coordinates[end], 5)))
        if key in references:
            section.extend(references[key])
            repaired = True
        else:
            sections.append(section)
            section = []
        start = end
    section.extend(coordinates[start:])
    sections.append(section)
    paths = [LineString(section).simplify(0.00012) for section in sections if len(section) >= 2]
    return paths, len(sections) > 1, repaired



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
            WITH trip_stops AS (
                SELECT p.mode, p.line, p.shape_id, p.trip_id, p.trip_count, p.direction,
                       count(*) AS stop_count,
                       list(struct_pack(name := s.stop_name, region := s.region,
                                        longitude := s.longitude, latitude := s.latitude,
                                        delay_lon := round(s.longitude, 5), delay_lat := round(s.latitude, 5))
                            ORDER BY a.stop_sequence::INTEGER) AS stops,
                       arg_min(s.stop_name, a.stop_sequence::INTEGER) AS origin,
                       arg_max(s.stop_name, a.stop_sequence::INTEGER) AS destination,
                       arg_min(s.region, a.stop_sequence::INTEGER) AS origin_region,
                       arg_max(s.region, a.stop_sequence::INTEGER) AS destination_region,
                       bool_or(s.region = 'Berlin') AS serves_berlin,
                       bool_or(s.region = 'Brandenburg') AS serves_brandenburg
                FROM read_csv(?, all_varchar = true) a
                JOIN patterns p USING (trip_id)
                JOIN static_stops s USING (stop_id)
                GROUP BY ALL
                HAVING serves_berlin OR serves_brandenburg
            ), classified AS (
                SELECT *, CASE WHEN origin_region = destination_region
                              AND origin_region IN ('Berlin', 'Brandenburg')
                          THEN origin_region END AS local_region
                FROM trip_stops
            )
            SELECT *, coalesce(local_region = 'Berlin', serves_berlin) AS berlin,
                      coalesce(local_region = 'Brandenburg', serves_brandenburg) AS brandenburg
            FROM classified
            """, [str(gtfs / "stop_times.txt")],
        )
        # Keep the long routes first, then include variants that serve stops
        # the routes already selected for this line and direction leave out.
        candidates = db.execute(
            """
            SELECT mode, line, direction, shape_id, trip_id,
                   list_transform(stops, lambda stop: stop.name) AS names,
                   row_number() OVER (
                       PARTITION BY mode, line, direction, local_region, berlin, brandenburg
                       ORDER BY stop_count DESC, trip_count DESC, shape_id, trip_id
                   ) = 1 AS primary_pattern
            FROM mapped_patterns
            ORDER BY mode, line, direction, primary_pattern DESC,
                     stop_count DESC, trip_count DESC, shape_id, trip_id
            """
        ).fetchall()
        served = {}
        selected = []
        for mode, line, direction, shape_id, trip_id, names, primary in candidates:
            known = served.setdefault((mode, line, direction), set())
            if primary or not known.issuperset(names):
                selected.append((shape_id, trip_id))
                known.update(names)
        db.execute("CREATE TEMP TABLE selected (shape_id VARCHAR, trip_id VARCHAR)")
        db.executemany("INSERT INTO selected VALUES (?, ?)", selected)
        frame = db.execute(
            """
            WITH representative AS (
                SELECT m.* FROM mapped_patterns m SEMI JOIN selected USING (shape_id, trip_id)
            ), paths AS (
                SELECT shape_id,
                       list([shape_pt_lon::DOUBLE, shape_pt_lat::DOUBLE]
                            ORDER BY shape_pt_sequence::INTEGER) AS path
                FROM read_csv(?, all_varchar = true)
                SEMI JOIN representative USING (shape_id)
                GROUP BY shape_id
                HAVING count(*) >= 2
            )
            SELECT mode, line, shape_id, origin, destination, local_region, berlin, brandenburg,
                   any_value(path) AS path,
                   arg_max(stops, struct_pack(stop_count := stop_count,
                                             trip_count := trip_count, trip_id := trip_id)) AS stops
            FROM representative JOIN paths USING (shape_id)
            GROUP BY mode, line, shape_id, origin, destination, local_region, berlin, brandenburg
            ORDER BY mode, line, max(stop_count) DESC, max(trip_count) DESC, shape_id,
                     origin, destination
            """, [str(gtfs / "shapes.txt")],
        ).fetchdf()
    if frame.empty:
        raise ValueError("The VBB reference contains no mapped routes in Berlin or Brandenburg.")
    reference = json.loads((ROOT / "app/data/re1_track_sections.json").read_text())
    matches = {}
    for section in reference["sections"]:
        start, end = tuple(section["start"]), tuple(section["end"])
        matches[start, end] = section["coordinates"]
        matches[end, start] = section["coordinates"][::-1]
    split = [
        split_shape(row.path, matches if (row.mode, row.line) == ("Regional rail", "RE1") else {})
        for row in frame.itertuples(index=False)
    ]
    simplified, gaps, repairs = zip(*split, strict=True)
    frame["geometry_gap"] = gaps
    frame["infrago_reference"] = repairs
    boundaries = json.loads((gtfs / "berlin_brandenburg_boundaries.geojson").read_text())
    for name, feature in zip(("Berlin", "Brandenburg"), boundaries["features"], strict=True):
        assert name in feature["properties"].values(), feature["properties"]
        boundary = shape(feature["geometry"])
        prepare(boundary)
        frame[f"{name.lower()}_paths"] = [
            [segment for path in sections for segment in clipped_paths(path, boundary)] if serves_area else []
            for sections, serves_area in zip(simplified, frame[name.lower()], strict=True)
        ]
    frame["full_paths"] = [[np.round(path.coords, 5).tolist() for path in sections] for sections in simplified]
    frame.drop(columns=["shape_id", "path"]).to_parquet(output, compression="zstd", index=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gtfs", type=Path, default=ROOT / "data/gtfs")
    parser.add_argument("--output", type=Path, default=ROOT / "app/data/routepulse_network.parquet")
    arguments = parser.parse_args()
    build_network(arguments.gtfs, arguments.output)
