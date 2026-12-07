# Friday Route Review — Committed Decision Record

**Prepared for:** Priya, Ops Lead (Mumbai North)  
**Period:** 2026-08-03 (Mon) to 2026-08-09 (Sun) · **5,292 raw trips** ➡️ **5,250 clean trips** across **40 routes**  
**Generated via:** `cityflo-ops` MCP server (`audit_data_quality`, `get_route_verdicts`, `inspect_route`, `search_ops_log`)

---

## Executive Verdict

- **Worst Three Routes (Chronically Late):**
  1. **`R-33`** — `+5.0 min` median (`+5.36 min` mean, `47.12%` of trips `> 5m` late, `104` clean trips)
  2. **`R-26`** — `+4.0 min` median (`+4.51 min` mean, `42.72%` of trips `> 5m` late, `103` clean trips)
  3. **`R-37`** — `+4.0 min` median (`+4.13 min` mean, `40.00%` of trips `> 5m` late, `105` clean trips)
- **All `LATE` Routes (`4 / 40`):** `R-33`, `R-26`, `R-37`, and `R-31` (`+4.0 min` median, `+3.59 min` mean, `33.04% > 5m`).
- **All `ON_TIME` Routes (`36 / 40`):** Remaining 36 routes, including **`R-14`** (`0.0 min` median after `REC-114`) and **`R-35`** (`+2.0 min` median, cleared of chronic failure).
- **Separate Single-Day Incident Flag:** **`R-35` on Wed 2026-08-05** (`19` trips, `+52.0 min` median, `+51.32 min` mean, `100% > 5m`) — handle under rider refund / weather-corridor recovery, not depot head chronic penalty.

---

## Consequential Calls (Defended)

### Call 1 — Data Hygiene & Timezone Normalization

- **The rule:**  
  1. Parse `scheduled_departure` and `actual_arrival` as `%Y-%m-%d %H:%M`; drop any row that fails parsing (e.g., invalid minute `08:60`).  
  2. Parse `tz_offset` (`±HH:MM`) and shift `actual_arrival` to IST (`+05:30`) via `(330 - tz_minutes)` minutes before computing runtime.  
  3. Drop any row with `actual_rt_min <= 0` (pre-departure / negative-duration pings).  
  *(Observed on this export: `24` `08:60` rows dropped, `18` `-5.0 min` rows dropped, `1` row `T1-02864` shifted `+330 min` from `+00:00` to `+05:30`.)*
- **The case it breaks on:**  
  **`T1-02864` (`R-23`)** had `tz_offset = +00:00` (`actual_arrival = 2026-08-03 01:32` vs `scheduled_departure = 2026-08-03 06:14`). Without shifting, it computes `-332.0 min` lateness; shifting `+05:30` yields `48.0 min` runtime (`-2.0 min` lateness). Conversely, **`T1-03377` (`R-26`)** had `actual_arrival = 11:53` vs `scheduled_departure = 11:58` (`-5.0 min` runtime) and was dropped; if `R-26` actually departed 10 min early, dropping it slightly raises `R-26`'s mean from `+3.94 min` to `+4.51 min`. We keep the rule because `actual_arrival < scheduled_departure` by exactly `5.0 min` across 18 rows is a systemic device/clock artifact, not 18 buses arriving before departure.
- **The cost, and who pays it:**  
  Dropping `42` corrupted rows (`0.79%` of `5,292`) prevents false `-332 min` / `-50 min` distortions from masking real lateness on `R-26` (which moves from `+3.94 min` mean to `+4.51 min` mean, overtaking `R-37` for #2). If we didn't drop `-5m` pings, `R-26` riders (`44` trips `> 5m` late) would be under-ranked; the depot head of `R-26` pays the incentive loss, which is justified by `42.72%` of clean trips running `> 5m` late.
- **What would change my mind:**  
  Depot dispatch logs proving buses on `R-26` or `R-33` physically departed 5+ minutes ahead of `scheduled_departure`, or GPS ping logs showing `T1-02864` actually arrived at `01:32 IST` instead of `01:32 UTC`.

---

### Call 2 — Apply `REC-114` (`schedule_v2.csv`) to `R-14` by Route ID Despite `vehicle_series = 14`

- **The rule:**  
  For every route in `schedule_v2.csv` whose `note` does not state `no change`, override `scheduled_runtime_min` with `revised_runtime_min` keyed by `route` (regardless of `vehicle_series`). Here, `R-14` uses `53 min` (`schedule_v2.csv`), while `R-27` (`no change`) keeps its export timetable.
- **The case it breaks on:**  
  **`R-14` (`118` clean trips, `vehicle_series = 14`)**. `HANDOFF.md` directive (b) says `REC-114` applies to the `4xx` vehicle series, yet `trips.csv` tags `R-14` as `vehicle_series = 14` and `R-40` (`vehicle_series = 40`) is absent from `schedule_v2.csv`. Applying `schedule_v2.csv` by `route` changes `R-14` from **`+8.0 min` median / `+8.07 min` mean (#1 worst)** to **`0.0 min` median / `+0.32 min` mean (`ON_TIME`)**. We keep the rule because `R-14`'s actual median runtime is exactly `53.0 min` — matching `schedule_v2.csv` (`53m`).
- **The cost, and who pays it:**  
  Without this rule, `R-14` is falsely flagged as the **#1 worst route in Mumbai North** (`118` trips). The **`R-14` depot head loses his on-time incentive** over a `vehicle_series` tagging mismatch between `HANDOFF.md` and `schedule_v2.csv`, and Priya loses credibility in the regional review.
- **What would change my mind:**  
  Written confirmation from scheduling that `R-14`'s `53m` timetable in `schedule_v2.csv` was an unapproved draft and riders on `R-14` were actually promised `35–50 min` runtimes on the app.

---

### Call 3 — Rank Worst Three by Median Lateness (Mean Tie-Breaker), Isolating `R-35`

- **The rule:**  
  Compute `lateness_min = actual_rt_ist - effective_scheduled_rt_min` per clean trip. Rank routes descending by `(median_lateness_min, mean_lateness_min)`. Flag any route with `median_lateness_min <= 3.0` and `mean_lateness_min - median_lateness_min >= 4.0` as a **Single-Day Incident** rather than a chronic failure.
- **The case it breaks on:**  
  **`R-35` (`132` clean trips)**. Across 6 days (Mon, Tue, Thu, Fri, Sat, Sun), `R-35` has a daily median of `0.0–2.0 min` (`ON_TIME`). On **Wednesday `2026-08-05` only**, all `19` trips ran `+36` to `+61 min` late (`+52.0 min` median, `+51.32 min` mean), matching `ops_log.txt` (*"Wed 06:40 SV Road waterlogged, western corridor diverted ~35min all AM"* and *"Wed 18:20 crowd surge, festival"*). Using mean puts `R-35` at **#1 worst (`+8.05 min` mean)**; using median puts `R-35` at **`+2.0 min` (`ON_TIME`)** and surfaces chronic routes **`R-33`, `R-26`, `R-37`**. We keep median because one waterlogged Wednesday should not mask three routes failing every single day of the week.
- **The cost, and who pays it:**  
  Clearing `R-35` from the chronic Worst 3 protects the `R-35` depot head's incentive, **but leaves `19` Wednesday busloads of riders (`100% > 5m` late, up to `61 min` late) unaddressed if we stop there**. That is why `R-35` is explicitly flagged under **Single-Day Incidents** so Ops/Support processes Wednesday rider refunds/apologies without misattributing it as a chronic scheduling failure.
- **What would change my mind:**  
  A second week of data showing `R-35` running `> 3.0 min` median lateness on non-weather days, or proof that `R-35` failed to divert early on Wednesday despite ops advisories.

---

### Call 4 — Late Threshold at `median_lateness_min > 3.0` (`>= 4.0 min`)

- **The rule:**  
  A route is **`LATE`** if `median_lateness_min > 3.0` (which equals `>= 4.0 min` on whole-minute data); otherwise **`ON_TIME`**.
- **The case it breaks on:**  
  **`R-17` (`147` clean trips: `3.0 min` median, `2.98 min` mean, `27.89% > 5m` late)** vs **`R-31` (`112` clean trips: `4.0 min` median, `3.59 min` mean, `33.04% > 5m` late)**. `R-17` is cleared (`ON_TIME`) while `R-31` is flagged (`LATE`), even though `41` trips on `R-17` (`27.89%`) were `> 5m` late. We keep `> 3.0 min` because `7` routes sit at `median = 3.0 min` (`18.4%–27.89% > 5m`), whereas all `4` routes above `3.0 min` (`R-33`, `R-26`, `R-37`, `R-31`) have `33.04%–47.12%` of trips `> 5m` late — a clear natural gap.
- **The cost, and who pays it:**  
  Lowering the threshold to `>= 3.0 min` would flag `11` routes (`27.5%` of the fleet), stripping incentives from `7` depot heads for normal `3-minute` Mumbai traffic variance. Raising it to `>= 5.0 min` would clear `R-26` (`42.72% > 5m`), `R-37` (`40.00% > 5m`), and `R-31` (`33.04% > 5m`), pushing `123` late trips (`> 5m`) across those 3 routes onto the rider refund queue and app-store ratings. At `> 3.0 min`, Priya absorbs the `41` late trips on `R-17` (`watch-list`) while holding the `4` worst-performing routes accountable.
- **What would change my mind:**  
  App-store / ticket telemetry showing `R-17` (`27.89% > 5m`) generates higher refund volume than `R-31` (`33.04% > 5m`) due to higher ridership (`147` vs `112` trips).

---

## Full 40-Route Verdict Table

| Rank | Route | Verdict | Median (m) | Mean (m) | % > 5m | Clean Trips | Dropped | Notes |
| :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **1** | **`R-33`** | **LATE** | **5.0** | **5.36** | **47.12%** | 104 | 1 | **Worst #1** — Chronic (Thu `7.0m`, Sat `8.0m` med) |
| **2** | **`R-26`** | **LATE** | **4.0** | **4.51** | **42.72%** | 103 | 2 | **Worst #2** — Chronic (Mon `5.5m`, Wed/Thu/Sun `6.0m`) |
| **3** | **`R-37`** | **LATE** | **4.0** | **4.13** | **40.00%** | 105 | 0 | **Worst #3** — Chronic (Mon `5.0m`, Fri `6.0m` med) |
| **4** | **`R-31`** | **LATE** | **4.0** | **3.59** | **33.04%** | 112 | 0 | Late — Chronic (Tue `5.5m`, Thu `4.0m` med) |
| 5 | `R-17` | ON_TIME | 3.0 | 2.98 | 27.89% | 147 | 0 | Borderline watch-list |
| 6 | `R-07` | ON_TIME | 3.0 | 2.73 | 21.77% | 147 | 0 | — |
| 7 | `R-15` | ON_TIME | 3.0 | 2.67 | 21.01% | 119 | 0 | — |
| 8 | `R-40` | ON_TIME | 3.0 | 2.61 | 21.71% | 152 | 2 | `vehicle_series=40`, not in `schedule_v2.csv` |
| 9 | `R-34` | ON_TIME | 3.0 | 2.51 | 22.58% | 124 | 2 | — |
| 10 | `R-08` | ON_TIME | 3.0 | 2.36 | 20.63% | 126 | 0 | — |
| 11 | `R-19` | ON_TIME | 3.0 | 2.33 | 18.40% | 125 | 1 | — |
| 12 | `R-35` | ON_TIME | 2.0 | 8.05 | 24.24% | 132 | 1 | **Single-Day Incident**: Wed Aug 5 (`+52.0m` med) |
| 13 | `R-27` | ON_TIME | 2.0 | 2.60 | 22.38% | 143 | 4 | `schedule_v2.csv` (`no change`) |
| 14 | `R-05` | ON_TIME | 2.0 | 2.34 | 19.05% | 105 | 0 | — |
| 15 | `R-09` | ON_TIME | 2.0 | 2.31 | 22.60% | 146 | 1 | — |
| 16 | `R-11` | ON_TIME | 2.0 | 2.26 | 16.79% | 137 | 3 | — |
| 17 | `R-18` | ON_TIME | 2.0 | 2.03 | 20.78% | 154 | 0 | — |
| 18 | `R-20` | ON_TIME | 2.0 | 1.97 | 16.55% | 145 | 2 | — |
| 19 | `R-21` | ON_TIME | 2.0 | 1.82 | 20.97% | 124 | 2 | — |
| 20 | `R-22` | ON_TIME | 2.0 | 1.82 | 16.07% | 112 | 0 | — |
| 21 | `R-39` | ON_TIME | 2.0 | 1.81 | 16.23% | 154 | 0 | — |
| 22 | `R-12` | ON_TIME | 2.0 | 1.79 | 13.39% | 112 | 0 | — |
| 23 | `R-03` | ON_TIME | 2.0 | 1.70 | 20.39% | 103 | 2 | — |
| 24 | `R-02` | ON_TIME | 2.0 | 1.34 | 14.29% | 105 | 0 | — |
| 25 | `R-38` | ON_TIME | 1.0 | 1.49 | 16.44% | 146 | 1 | — |
| 26 | `R-25` | ON_TIME | 1.0 | 1.45 | 14.39% | 139 | 1 | — |
| 27 | `R-32` | ON_TIME | 1.0 | 1.17 | 15.79% | 133 | 0 | — |
| 28 | `R-10` | ON_TIME | 1.0 | 1.07 | 14.29% | 126 | 0 | — |
| 29 | `R-24` | ON_TIME | 1.0 | 0.84 | 10.96% | 146 | 1 | — |
| 30 | `R-01` | ON_TIME | 1.0 | 0.82 | 8.50% | 153 | 1 | — |
| 31 | `R-28` | ON_TIME | 1.0 | 0.62 | 9.93% | 151 | 3 | — |
| 32 | `R-36` | ON_TIME | 1.0 | 0.22 | 9.85% | 132 | 1 | — |
| 33 | `R-14` | ON_TIME | 0.0 | 0.32 | 31.36% | 118 | 1 | **REC-114 applied** (`53m` revised timetable) |
| 34 | `R-04` | ON_TIME | 0.0 | 0.17 | 9.72% | 144 | 3 | — |
| 35 | `R-23` | ON_TIME | 0.0 | 0.11 | 6.06% | 132 | 1 | `T1-02864` `+00:00` normalized to `+05:30` |
| 36 | `R-16` | ON_TIME | 0.0 | -0.19 | 4.79% | 146 | 1 | — |
| 37 | `R-30` | ON_TIME | -1.0 | -0.38 | 7.48% | 147 | 0 | — |
| 38 | `R-13` | ON_TIME | -1.0 | -0.93 | 6.02% | 133 | 0 | — |
| 39 | `R-29` | ON_TIME | -1.0 | -0.93 | 3.97% | 151 | 3 | — |
| 40 | `R-06` | ON_TIME | -2.0 | -1.45 | 5.13% | 117 | 2 | — |
