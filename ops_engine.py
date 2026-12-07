"""Core data hygiene and route analytics engine for Cityflo Ops MCP."""

from pathlib import Path
import re
import pandas as pd

IST_OFFSET_MIN = 330  # +05:30
_TZ_RE = re.compile(r"^([+-])(\d{2}):(\d{2})$")


def _parse_tz_minutes(tz_str: object) -> int | None:
    """Parse timezone offset string like '+05:30' or '+00:00' into minutes, or None if invalid."""
    if pd.isna(tz_str):
        return None
    s = str(tz_str).strip()
    m = _TZ_RE.fullmatch(s)
    if not m:
        return None
    sign = -1 if m.group(1) == "-" else 1
    hours, mins = int(m.group(2)), int(m.group(3))
    if hours > 23 or mins > 59:
        return None
    return sign * (hours * 60 + mins)


def load_and_clean(
    data_dir: Path,
    apply_rec114: bool = True,
    respect_effective_date: bool = False,
) -> tuple[pd.DataFrame, dict]:
    """Load trips.csv + schedule_v2.csv, audit anomalies, normalize TZ, and compute lateness."""
    df = pd.read_csv(data_dir / "trips.csv")
    df["dep_dt"] = pd.to_datetime(df["scheduled_departure"], errors="coerce")
    df["arr_dt"] = pd.to_datetime(df["actual_arrival"], errors="coerce")

    bad_ts_mask = df["dep_dt"].isna() | df["arr_dt"].isna()

    # Normalize non-IST timestamps (e.g. +00:00 -> +05:30)
    tz_min = df["tz_offset"].map(_parse_tz_minutes)
    bad_tz_mask = tz_min.isna()
    bad_input_mask = bad_ts_mask | bad_tz_mask
    bad_tz_only_mask = (~bad_ts_mask) & bad_tz_mask

    tz_delta_min = IST_OFFSET_MIN - tz_min.fillna(IST_OFFSET_MIN)
    tz_norm_mask = (~bad_input_mask) & (tz_delta_min != 0)

    df["arr_norm"] = df["arr_dt"] + pd.to_timedelta(tz_delta_min, unit="m")
    df["actual_rt"] = (df["arr_norm"] - df["dep_dt"]).dt.total_seconds() / 60.0

    neg_rt_mask = (~bad_input_mask) & (df["actual_rt"] <= 0)
    clean = df[(~bad_input_mask) & (~neg_rt_mask)].copy()

    # Apply REC-114 schedule reconciliation if enabled
    clean["effective_runtime_min"] = clean["scheduled_runtime_min"].astype(float)
    sched_path = data_dir / "schedule_v2.csv"
    if apply_rec114 and sched_path.exists():
        sched = pd.read_csv(sched_path)
        for _, row in sched.iterrows():
            if str(row.get("note", "")).strip().lower() == "no change":
                continue
            mask = clean["route"] == row["route"]
            if respect_effective_date and "effective_date" in row and pd.notna(row["effective_date"]):
                eff_dt = pd.to_datetime(row["effective_date"], errors="coerce")
                if pd.notna(eff_dt):
                    mask = mask & (clean["dep_dt"].dt.normalize() >= eff_dt.normalize())
            clean.loc[mask, "effective_runtime_min"] = float(row["revised_runtime_min"])

    clean["lateness_min"] = clean["actual_rt"] - clean["effective_runtime_min"]

    suspected_stuck_units = []
    for (route, actual_arrival), grp in clean.groupby(["route", "actual_arrival"], sort=True):
        if len(grp) >= 3:
            suspected_stuck_units.append({
                "route": str(route),
                "actual_arrival": str(actual_arrival),
                "count": int(len(grp)),
                "trip_ids": grp["trip_id"].astype(str).tolist(),
            })

    dropped_records = []
    for _, r in df[bad_ts_mask].iterrows():
        dropped_records.append({
            "trip_id": r["trip_id"],
            "route": r["route"],
            "reason": "unparseable_timestamp",
            "scheduled_departure": r["scheduled_departure"],
            "actual_arrival": r["actual_arrival"],
        })
    for _, r in df[bad_tz_only_mask].iterrows():
        dropped_records.append({
            "trip_id": r["trip_id"],
            "route": r["route"],
            "reason": "invalid_tz_offset",
            "scheduled_departure": r["scheduled_departure"],
            "actual_arrival": r["actual_arrival"],
            "tz_offset": None if pd.isna(r["tz_offset"]) else str(r["tz_offset"]),
        })
    for _, r in df[neg_rt_mask].iterrows():
        dropped_records.append({
            "trip_id": r["trip_id"],
            "route": r["route"],
            "reason": "non_positive_runtime",
            "scheduled_departure": r["scheduled_departure"],
            "actual_arrival": r["actual_arrival"],
            "actual_rt_min": round(float(r["actual_rt"]), 2),
        })

    audit = {
        "total_raw_rows": int(len(df)),
        "clean_rows": int(len(clean)),
        "unparseable_timestamps": {
            "count": int(bad_ts_mask.sum()),
            "trip_ids": df.loc[bad_ts_mask, "trip_id"].tolist(),
        },
        "invalid_tz_offset": {
            "count": int(bad_tz_only_mask.sum()),
            "trip_ids": df.loc[bad_tz_only_mask, "trip_id"].tolist(),
        },
        "negative_pre_departure_pings": {
            "count": int(neg_rt_mask.sum()),
            "trip_ids": df.loc[neg_rt_mask, "trip_id"].tolist(),
        },
        "timezone_normalized": {
            "count": int(tz_norm_mask.sum()),
            "trip_ids": df.loc[tz_norm_mask, "trip_id"].tolist(),
        },
        "suspected_stuck_units": suspected_stuck_units,
        "dropped_records": dropped_records,
    }
    return clean, audit


def audit_data_quality(data_dir: Path) -> dict:
    """Return data quality audit counts and affected trip_ids."""
    _, audit = load_and_clean(data_dir, apply_rec114=True)
    return {
        "total_raw_rows": audit["total_raw_rows"],
        "clean_rows": audit["clean_rows"],
        "unparseable_timestamps": audit["unparseable_timestamps"],
        "invalid_tz_offset": audit["invalid_tz_offset"],
        "negative_pre_departure_pings": audit["negative_pre_departure_pings"],
        "timezone_normalized": audit["timezone_normalized"],
        "suspected_stuck_units": audit["suspected_stuck_units"],
    }


def get_route_verdicts(
    data_dir: Path,
    late_threshold_min: float = 3.0,
    apply_rec114: bool = True,
    respect_effective_date: bool = False,
) -> dict:
    """Rank all routes by (median_lateness_min, mean_lateness_min) desc and flag LATE routes."""
    clean, audit = load_and_clean(
        data_dir,
        apply_rec114=apply_rec114,
        respect_effective_date=respect_effective_date,
    )
    dropped_counts: dict[str, int] = {}
    for rec in audit["dropped_records"]:
        dropped_counts[rec["route"]] = dropped_counts.get(rec["route"], 0) + 1

    rows = []
    for route, grp in clean.groupby("route"):
        med = round(float(grp["lateness_min"].median()), 2)
        mean = round(float(grp["lateness_min"].mean()), 2)
        pct_gt_5m = round(float((grp["lateness_min"] > 5.0).mean() * 100.0), 2)
        verdict = "LATE" if med > late_threshold_min else "ON_TIME"
        rows.append({
            "route": str(route),
            "verdict": verdict,
            "median_lateness_min": med,
            "mean_lateness_min": mean,
            "pct_gt_5m": pct_gt_5m,
            "clean_trips": int(len(grp)),
            "dropped_trips": dropped_counts.get(str(route), 0),
        })

    rows.sort(key=lambda r: (-r["median_lateness_min"], -r["mean_lateness_min"], r["route"]))
    late_routes = [r["route"] for r in rows if r["verdict"] == "LATE"]
    worst_three = [r["route"] for r in rows[:3]]
    single_day_incidents = [
        r["route"] for r in rows if (r["mean_lateness_min"] - r["median_lateness_min"]) >= 4.0
    ]

    return {
        "late_threshold_min": late_threshold_min,
        "apply_rec114": apply_rec114,
        "respect_effective_date": respect_effective_date,
        "total_routes": len(rows),
        "late_count": len(late_routes),
        "late_routes": late_routes,
        "worst_three": worst_three,
        "single_day_incidents": single_day_incidents,
        "routes": rows,
    }


def inspect_route(data_dir: Path, route: str, apply_rec114: bool = True) -> dict:
    """Return daily breakdown, top 5 worst trips, and dropped anomalies for a route."""
    clean, audit = load_and_clean(data_dir, apply_rec114=apply_rec114)
    sub = clean[clean["route"] == route].copy()
    dropped = [r for r in audit["dropped_records"] if r["route"] == route]

    if sub.empty and not dropped:
        return {"error": f"Route '{route}' not found."}

    daily_breakdown = []
    if not sub.empty:
        sub["date"] = sub["dep_dt"].dt.strftime("%Y-%m-%d")
        sub["day"] = sub["dep_dt"].dt.strftime("%a")
        for (date_str, day_str), grp in sub.groupby(["date", "day"], sort=True):
            daily_breakdown.append({
                "date": date_str,
                "day": day_str,
                "trips": int(len(grp)),
                "median": round(float(grp["lateness_min"].median()), 2),
                "mean": round(float(grp["lateness_min"].mean()), 2),
                "max": round(float(grp["lateness_min"].max()), 2),
                "pct_gt_5m": round(float((grp["lateness_min"] > 5.0).mean() * 100.0), 2),
            })

    worst = sub.sort_values("lateness_min", ascending=False).head(5)
    top_5_worst_trips = [
        {
            "trip_id": str(r["trip_id"]),
            "scheduled_departure": str(r["scheduled_departure"]),
            "actual_arrival": r["arr_norm"].strftime("%Y-%m-%d %H:%M"),
            "lateness_min": round(float(r["lateness_min"]), 2),
        }
        for _, r in worst.iterrows()
    ]

    return {
        "route": route,
        "apply_rec114": apply_rec114,
        "clean_trips": int(len(sub)),
        "daily_breakdown": daily_breakdown,
        "top_5_worst_trips": top_5_worst_trips,
        "dropped_anomalies": dropped,
    }


def search_ops_log(data_dir: Path, keyword: str = "") -> dict:
    """Search ops_log.txt for lines matching keyword (case-insensitive)."""
    log_path = data_dir / "ops_log.txt"
    if not log_path.exists():
        return {"keyword": keyword, "match_count": 0, "matches": []}

    lines = [line.strip() for line in log_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    kw = keyword.strip().lower()
    matches = [line for line in lines if not kw or kw in line.lower()]
    return {
        "keyword": keyword,
        "match_count": len(matches),
        "matches": matches,
    }
