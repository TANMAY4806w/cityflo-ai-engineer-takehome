# Cityflo Ops MCP Server

Lean FastMCP server for auditing Cityflo trip data quality, ranking route lateness verdicts (with REC-114 schedule reconciliation), drilling into single-route daily/trip anomalies, and searching `ops_log.txt`.

## Setup

```bash
pip install -r requirements.txt
```

## Run

```bash
# Stdio MCP server (default data dir: ./data)
python server.py

# MCP Inspector
mcp dev server.py
```

Set `CITYFLO_DATA_DIR=/path/to/slice` to point the server at a fresh data slice.

## Tools

- `audit_data_quality()` — counts & `trip_id`s for unparseable timestamps (`08:60`), negative/zero runtimes, and `+00:00` -> `+05:30` IST normalizations.
- `get_route_verdicts(late_threshold_min=3.0, apply_rec114=True)` — all routes ranked by `(median_lateness_min, mean_lateness_min)` desc, `LATE`/`ON_TIME` verdict, `worst_three`, and `single_day_incidents`.
- `inspect_route(route, apply_rec114=True)` — daily breakdown, top 5 worst trips, and dropped anomalies.
- `search_ops_log(keyword="")` — case-insensitive search over `ops_log.txt`.

## Tests

```bash
pytest
```
