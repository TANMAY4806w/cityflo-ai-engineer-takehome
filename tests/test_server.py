"""Tests for Cityflo Ops MCP server and analytics engine."""

from pathlib import Path
import sys
import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import ops_engine
import server

DATA_DIR = ROOT / "data"


def test_audit_data_quality_counts_and_tz():
    audit = ops_engine.audit_data_quality(DATA_DIR)
    assert audit["unparseable_timestamps"]["count"] == 24
    assert audit["negative_pre_departure_pings"]["count"] == 18
    assert audit["timezone_normalized"]["count"] == 1
    assert audit["timezone_normalized"]["trip_ids"] == ["T1-02864"]
    assert audit["clean_rows"] == audit["total_raw_rows"] - 24 - 18


def test_t1_02864_timezone_normalization_produces_valid_runtime():
    clean, _ = ops_engine.load_and_clean(DATA_DIR, apply_rec114=True)
    row = clean[clean["trip_id"] == "T1-02864"].iloc[0]
    assert row["arr_norm"].strftime("%Y-%m-%d %H:%M") == "2026-08-03 07:02"
    assert row["actual_rt"] == pytest.approx(48.0)
    assert row["lateness_min"] == pytest.approx(-2.0)


def test_rec114_reconciles_r14_to_53m():
    raw = ops_engine.get_route_verdicts(DATA_DIR, late_threshold_min=3.0, apply_rec114=False)
    rec = ops_engine.get_route_verdicts(DATA_DIR, late_threshold_min=3.0, apply_rec114=True)

    r14_raw = next(r for r in raw["routes"] if r["route"] == "R-14")
    r14_rec = next(r for r in rec["routes"] if r["route"] == "R-14")

    assert r14_raw["median_lateness_min"] == pytest.approx(8.0)
    assert r14_raw["verdict"] == "LATE"
    assert r14_rec["median_lateness_min"] == pytest.approx(0.0)
    assert r14_rec["verdict"] == "ON_TIME"


def test_worst_three_and_four_late_routes():
    verdicts = ops_engine.get_route_verdicts(DATA_DIR, late_threshold_min=3.0, apply_rec114=True)
    assert verdicts["worst_three"] == ["R-33", "R-26", "R-37"]
    assert verdicts["late_count"] == 4
    assert verdicts["late_routes"] == ["R-33", "R-26", "R-37", "R-31"]


def test_r35_wednesday_spike():
    verdicts = ops_engine.get_route_verdicts(DATA_DIR, late_threshold_min=3.0, apply_rec114=True)
    r35 = next(r for r in verdicts["routes"] if r["route"] == "R-35")
    assert r35["median_lateness_min"] == pytest.approx(2.0)
    assert r35["mean_lateness_min"] == pytest.approx(8.05, abs=0.05)
    assert "R-35" in verdicts["single_day_incidents"]

    detail = ops_engine.inspect_route(DATA_DIR, "R-35", apply_rec114=True)
    wed = next(d for d in detail["daily_breakdown"] if d["day"] == "Wed")
    assert wed["median"] == pytest.approx(52.0)
    assert wed["mean"] > 50.0
    assert len(detail["top_5_worst_trips"]) == 5


def test_search_ops_log():
    res = ops_engine.search_ops_log(DATA_DIR, keyword="Wed")
    assert res["match_count"] == 2
    assert any("SV Road waterlogged" in line for line in res["matches"])


def test_fresh_slice_via_env_var(tmp_path, monkeypatch):
    trips_csv = tmp_path / "trips.csv"
    trips_csv.write_text(
        "\n".join([
            "trip_id,route,vehicle_series,scheduled_departure,scheduled_runtime_min,actual_arrival,tz_offset,scheduled_lateness_min",
            "S-1,R-99,01,2026-09-01 08:00,30,2026-09-01 08:36,+05:30,",
            "S-2,R-99,01,2026-09-01 09:00,30,2026-09-01 09:34,+05:30,",
            "S-3,R-99,01,2026-09-01 10:00,30,2026-09-01 08:60,+05:30,",
            "S-4,R-99,01,2026-09-01 11:00,30,2026-09-01 10:55,+05:30,",
            "S-5,R-88,01,2026-09-01 08:00,40,2026-09-01 03:10,+00:00,",
        ]),
        encoding="utf-8",
    )
    (tmp_path / "ops_log.txt").write_text("Tue 08:15  fresh slice test\n", encoding="utf-8")

    monkeypatch.setenv("CITYFLO_DATA_DIR", str(tmp_path))

    audit = server.audit_data_quality()
    assert audit["unparseable_timestamps"]["trip_ids"] == ["S-3"]
    assert audit["negative_pre_departure_pings"]["trip_ids"] == ["S-4"]
    assert audit["timezone_normalized"]["trip_ids"] == ["S-5"]
    assert audit["clean_rows"] == 3

    verdicts = server.get_route_verdicts(late_threshold_min=3.0, apply_rec114=True)
    assert verdicts["late_routes"] == ["R-99"]
    assert verdicts["routes"][0]["median_lateness_min"] == pytest.approx(5.0)

    detail = server.inspect_route("R-99")
    assert detail["clean_trips"] == 2
    assert len(detail["dropped_anomalies"]) == 2

    logs = server.search_ops_log("fresh")
    assert logs["match_count"] == 1


def test_malformed_and_nan_tz_offset_does_not_crash(tmp_path):
    (tmp_path / "trips.csv").write_text(
        "\n".join([
            "trip_id,route,vehicle_series,scheduled_departure,scheduled_runtime_min,actual_arrival,tz_offset,scheduled_lateness_min",
            "T-OK,R-1,01,2026-09-01 08:00,30,2026-09-01 08:32,+05:30,",
            "T-NAN,R-1,01,2026-09-01 09:00,30,2026-09-01 09:35,,",
            "T-BAD,R-1,01,2026-09-01 10:00,30,2026-09-01 10:35,IST,",
            "T-OOB,R-1,01,2026-09-01 11:00,30,2026-09-01 11:35,+25:00,",
        ]),
        encoding="utf-8",
    )

    audit = ops_engine.audit_data_quality(tmp_path)
    assert audit["invalid_tz_offset"]["count"] == 3
    assert audit["invalid_tz_offset"]["trip_ids"] == ["T-NAN", "T-BAD", "T-OOB"]
    assert audit["clean_rows"] == 1

    verdicts = ops_engine.get_route_verdicts(tmp_path)
    assert verdicts["total_routes"] == 1
    assert verdicts["routes"][0]["median_lateness_min"] == pytest.approx(2.0)


def test_respect_effective_date_filters_schedule_v2(tmp_path, monkeypatch):
    (tmp_path / "trips.csv").write_text(
        "\n".join([
            "trip_id,route,vehicle_series,scheduled_departure,scheduled_runtime_min,actual_arrival,tz_offset,scheduled_lateness_min",
            "E-1,R-14,01,2026-08-03 08:00,45,2026-08-03 08:53,+05:30,",
            "E-2,R-14,01,2026-08-04 08:00,45,2026-08-04 08:53,+05:30,",
            "E-3,R-14,01,2026-08-05 08:00,45,2026-08-05 08:53,+05:30,",
        ]),
        encoding="utf-8",
    )
    (tmp_path / "schedule_v2.csv").write_text(
        "\n".join([
            "route,revised_runtime_min,effective_date,note",
            "R-14,53,2026-08-05,reconciliation per REC-114",
        ]),
        encoding="utf-8",
    )
    monkeypatch.setenv("CITYFLO_DATA_DIR", str(tmp_path))

    retroactive = server.get_route_verdicts(apply_rec114=True, respect_effective_date=False)
    assert retroactive["routes"][0]["median_lateness_min"] == pytest.approx(0.0)

    effective_only = server.get_route_verdicts(apply_rec114=True, respect_effective_date=True)
    # E-1 and E-2 keep 45m (+8m late), E-3 gets 53m (0m late) -> median = +8.0
    assert effective_only["routes"][0]["median_lateness_min"] == pytest.approx(8.0)
    assert effective_only["routes"][0]["verdict"] == "LATE"


def test_suspected_stuck_units_detected_without_dropping(tmp_path):
    (tmp_path / "trips.csv").write_text(
        "\n".join([
            "trip_id,route,vehicle_series,scheduled_departure,scheduled_runtime_min,actual_arrival,tz_offset,scheduled_lateness_min",
            "G-1,R-7,01,2026-09-01 07:00,30,2026-09-01 08:00,+05:30,",
            "G-2,R-7,01,2026-09-01 07:15,30,2026-09-01 08:00,+05:30,",
            "G-3,R-7,01,2026-09-01 07:30,30,2026-09-01 08:00,+05:30,",
            "G-4,R-7,01,2026-09-01 08:00,30,2026-09-01 08:32,+05:30,",
        ]),
        encoding="utf-8",
    )

    audit = ops_engine.audit_data_quality(tmp_path)
    assert audit["clean_rows"] == 4
    assert len(audit["suspected_stuck_units"]) == 1
    stuck = audit["suspected_stuck_units"][0]
    assert stuck["route"] == "R-7"
    assert stuck["actual_arrival"] == "2026-09-01 08:00"
    assert stuck["count"] == 3
    assert stuck["trip_ids"] == ["G-1", "G-2", "G-3"]
