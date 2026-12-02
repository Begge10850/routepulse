# RoutePulse

RoutePulse is an evaluated mobility-data pipeline for monitoring the
availability, freshness, and quality of public transport information.

**Interactive dashboard:**
[routepulse-qdwrvckapptwi9xp74ueuuo.streamlit.app](https://routepulse-qdwrvckapptwi9xp74ueuuo.streamlit.app/)

The hosted demo uses an archived snapshot of VBB observations. Explore Berlin
and Brandenburg by date and transport mode, follow scheduled lines on the
network map, search stations by name, and compare how often timing data was
available. The bundled Parquet data lets the demo run without Snowflake credentials.

The project will collect official VBB GTFS and GTFS-Realtime data, preserve
raw snapshots, structure selected records, load validated datasets into
Snowflake, and calculate documented data-quality and operational metrics.

## Current status

The evaluated analysis window and dashboard are complete:

- 777 audited GTFS-Realtime snapshots collected over approximately 39.5 hours;
- 94,839,920 stop-time-update observations converted to typed Parquet;
- immutable source snapshots and collection evidence preserved in Amazon S3;
- raw, analytical and presentation models built in Snowflake;
- an interactive Streamlit operations dashboard validated against additive SQL
  numerators and denominators;
- a restricted Snowflake service identity prepared for public Streamlit
  Community Cloud deployment;
- a public Streamlit Community Cloud deployment verified against the read-only
  Snowflake service identity.

## Implemented pipeline

1. Collect official VBB static and realtime transport data.
2. Audit and preserve immutable raw snapshots and collection metadata.
3. Decode selected GTFS-Realtime records and profile field availability.
4. Convert structured records to compressed Apache Parquet.
5. Upload the audited analysis window to Amazon S3.
6. Load and model raw, static and analytical data in Snowflake.
7. Validate uniqueness, reconciliation, missing-data handling and dashboard
   metric correctness.
8. Present station, line, time, network and data-quality findings in Streamlit.

## Important limitation

Realtime-feed availability does not automatically represent transport
operations. Missing realtime records must not be interpreted as proof that a
scheduled journey was cancelled or did not operate.

## Repository guide

- `src/routepulse/` — collection and storage package;
- `scripts/` — auditable collection, profiling, conversion and upload steps;
- `tests/` — unit tests for the Python pipeline;
- `evidence/` — retained collection, profiling, conversion and cloud evidence;
- `sql/` — ordered Snowflake loading, modelling and validation scripts;
- `app/streamlit_app.py` — Streamlit dashboard;
- `app/data/` — bundled observation aggregates and scheduled route paths;
- `scripts/build_dashboard_snapshot.py` and `scripts/build_network_snapshot.py` — offline archive builders;
- `docs/` — data-source, warehouse, dashboard-validation and deployment notes.

The full implementation journey, analytical decisions, validation evidence and
remaining work are preserved in
[`docs/project_journey.md`](docs/project_journey.md).
The preservation boundary is documented in
[`docs/artifact_inventory.md`](docs/artifact_inventory.md).
Reproducible setup, collection, testing, conversion, upload and deployment
commands are retained in
[`docs/reproduction_commands.md`](docs/reproduction_commands.md).
The signed timing field, early/on-schedule/late categories, denominators,
five-minute threshold and P90 interpretation are documented in
[`docs/timing_methodology.md`](docs/timing_methodology.md).

### Archived dashboard

Run `python -m pip install -r requirements.txt` and
`streamlit run app/streamlit_app.py` to use the bundled data locally. For the
original warehouse-backed dashboard, set `routepulse_data_source = "snowflake"`
in Streamlit secrets and configure the service credentials.

To regenerate the archive, install DuckDB and Shapely alongside the dashboard
requirements and run `python scripts/build_dashboard_snapshot.py` with the
retained realtime Parquet partitions, static GTFS files and state boundaries.
The archive contains counts grouped by observed hour, area, mode, line and
matched stop. Each percentage is calculated from the counts for the selected
scope.

Run `python scripts/build_network_snapshot.py` to rebuild the network map from
the same static GTFS files and state boundaries. It shows representative
scheduled paths for buses, trams, U-Bahn, S-Bahn and regional rail. The builder
selects the longest stop pattern for each line, direction and area combination,
using trip frequency to break ties. It also retains patterns that serve
additional stops, including separate sections of the same line in the archive.
The area filter classifies each archived trip pattern using its scheduled
termini. A pattern with both termini in Berlin or both in Brandenburg appears
only in that state, with its path and stops clipped to the state boundary.
Other patterns appear in each selected area where they have a stop, with the
full archived path and stops visible. Summary metrics use observed stops
in the selected area. The map uses a
color per mode in **All modes** and a color per line when one mode is selected.
Use the sidebar **Line** filter to inspect a service, or **Highlight a line**
to bring that line above other services on shared tracks. The map leaves a gap
at jumps of more than 6 km between consecutive source shape points and
continues to display the scheduled stops. The western RE1 patterns fill two
matched gaps with track 6110 from [DB InfraGO AG infrastructure data](https://data.gov.de/suche/daten/infrastrukturdaten-der-db-infrago),
November 2026, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
The bundled [reference sections](app/data/re1_track_sections.json) were
extracted between matching VBB shape anchors and reprojected to WGS84.
The map credits the track source. Stops and observations still use VBB data.

**Shade stops by delay** uses the share of timed visits reported over five
minutes late for the selected dates and line. Darker red indicates a higher
share. Grey indicates fewer than ten timed visits, including stops with no
matched timings. Hover over a stop to see the sample size and late count. The timetable covers the whole archive. The date filter
applies to observed visit metrics. Station search matches whole words and expands
abbreviations such as Hbf. For example, searching for Potsdam in Brandenburg
with S-Bahn selected finds Potsdam Hauptbahnhof.

The archive reproduces **1,755,847 observed visits**, including **289,860**
Brandenburg bus visits, and **87,587** visits reported over five minutes late.
It contains 1,528,688 timed visits, two fewer than the original Snowflake
evaluation. The rebuild uses the first stored source row to break ties within
the same snapshot and timestamp.

The source is Verkehrsverbund Berlin-Brandenburg GmbH (VBB), used under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). RoutePulse
deduplicated, joined and aggregated the source observations. See the
[data-source record](docs/data_sources.md).

## Development setup

RoutePulse targets Python 3.12. Install the pipeline package with development
dependencies using:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
pytest
```

The public dashboard has separate runtime dependencies in `requirements.txt`.
Deployment instructions are in `docs/community_cloud_deployment.md`.
