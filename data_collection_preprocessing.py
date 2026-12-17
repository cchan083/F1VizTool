"""Fetch F1 data from the OpenF1 API (https://openf1.org) and shape it for charting.

OpenF1's free tier covers 2023 onwards and needs no account.

Timing output (in the terminal running Streamlit):
- every API request logs its row count, size, and how long the server took;
- every step logs how much of its time was waiting on the API vs running our code;
- main.py prints a per-page summary of both.
"""
import time
from dataclasses import dataclass
from functools import wraps
from urllib.parse import quote

import numpy as np
import pandas as pd
import requests
import streamlit as st

API_URL = "https://api.openf1.org/v1"
MAX_ATTEMPTS = 5
CACHE_SECONDS = 60 * 60  # past sessions never change; 1 hour keeps the current season fresh
STANDING_START_SESSIONS = {"Race", "Sprint"}  # OpenF1's lap 1 time is unreliable in these
http = requests.Session()  # keeps the connection open between requests

# Running totals for the current page render; main.py resets and prints them.
stats = {}


def reset_stats():
    stats.update(requests=0, cache_hits=0, rows=0, bytes=0, api_seconds=0.0, rate_limit_seconds=0.0)


reset_stats()


def log(message):
    print(f"[F1Viz] {message}", flush=True)


def waiting_seconds():
    """Time spent waiting on OpenF1 so far: requests plus rate-limit back-off."""
    return stats["api_seconds"] + stats["rate_limit_seconds"]


def timed_step(name):
    """Log how long a function took, split into API wait vs our own code."""
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            start, waited_before = time.perf_counter(), waiting_seconds()
            result = func(*args, **kwargs)
            total = time.perf_counter() - start
            api = waiting_seconds() - waited_before
            log(f"STEP {name}: {total:.2f}s ({api:.2f}s waiting on API, {total - api:.3f}s our code)")
            return result
        return wrapper
    return decorator


def api_get(endpoint, params, date_range=None):
    """GET an OpenF1 endpoint and return its rows (a list of dicts).

    date_range=(start, end) adds date>=start&date<end, as naive UTC ISO strings.
    Responses are cached, so Streamlit reruns don't repeat identical requests.
    """
    query = "&".join(f"{key}={quote(str(value))}" for key, value in params.items())
    if date_range:
        query += f"&date>={quote(date_range[0])}&date<{quote(date_range[1])}"

    requests_before = stats["requests"]
    try:
        rows = fetch(f"{API_URL}/{endpoint}?{query}")
    except NoData:
        rows = []
    stats["rows"] += len(rows)
    if stats["requests"] == requests_before:  # fetch() didn't run, so the cache answered
        stats["cache_hits"] += 1
        log(f"CACHE /{endpoint}?{query}: {len(rows)} rows")
    return rows


class NoData(Exception):
    """OpenF1 had no rows for a request. Raised so the empty answer isn't cached."""


@st.cache_data(ttl=CACHE_SECONDS, max_entries=500, show_spinner=False)
def fetch(url):
    """Download one URL, retrying when rate limited. Only runs on a cache miss.

    Streamlit never caches a call that raised, so errors are raised, and so are empty
    responses (NoData). Otherwise a session opened before OpenF1 published its data
    would keep showing "no data" for the whole cache period.
    """
    for attempt in range(1, MAX_ATTEMPTS + 1):
        start = time.perf_counter()
        response = http.get(url, timeout=60)
        stats["api_seconds"] += time.perf_counter() - start
        stats["requests"] += 1
        if response.status_code != 429 or attempt == MAX_ATTEMPTS:
            break
        wait = float(response.headers.get("Retry-After", attempt))
        log(f"RATE LIMITED - waiting {wait:.1f}s (attempt {attempt}): {url}")
        time.sleep(wait)
        stats["rate_limit_seconds"] += wait
    request_seconds = time.perf_counter() - start

    if response.status_code == 404:  # OpenF1 answers "No results found" with a 404
        rows = []
    else:
        response.raise_for_status()
        rows = response.json()

    stats["bytes"] += len(response.content)
    log(f"API {url.removeprefix(API_URL)}: {len(rows)} rows, "
        f"{len(response.content) / 1024:.0f} KB in {request_seconds:.2f}s")
    if not rows:
        raise NoData(url)
    return rows


def to_utc(column):
    return pd.to_datetime(column, format="ISO8601", utc=True)


def to_query_date(timestamp):
    return timestamp.tz_convert(None).strftime("%Y-%m-%dT%H:%M:%S.%f")


@dataclass
class Session:
    key: int
    name: str              # "Practice 1", "Qualifying", "Race", ...
    drivers: pd.DataFrame  # one row per driver: driver_number, name_acronym, broadcast_name, ...
    laps: pd.DataFrame     # one row per driver lap: driver, lap_number, lap_duration, date_start, ...


@timed_step("Event list")
def get_events(year):
    """{meeting name: meeting_key} for a season, in calendar order."""
    meetings = api_get("meetings", {"year": year})
    return {m["meeting_name"]: m["meeting_key"] for m in meetings}


@timed_step("Session list")
def get_sessions(meeting_key):
    """{session name ("Practice 1", "Qualifying", "Race", ...): session_key}."""
    sessions = sorted(api_get("sessions", {"meeting_key": meeting_key}), key=lambda s: s["date_start"])
    return {s["session_name"]: s["session_key"] for s in sessions}


@timed_step("Session load")
def load_session(session_key, session_name):
    """Drivers and every lap of a session. Telemetry is fetched later, per lap."""
    drivers = pd.DataFrame(api_get("drivers", {"session_key": session_key}))
    laps = pd.DataFrame(api_get("laps", {"session_key": session_key}))
    if laps.empty:
        raise ValueError(f"OpenF1 has no lap data for session {session_key}")

    drivers = drivers.drop_duplicates("driver_number")
    duplicates = laps.duplicated(["driver_number", "lap_number"], keep="last")
    if duplicates.any():
        log(f"Dropped {duplicates.sum()} duplicate lap rows")
        laps = laps[~duplicates].copy()
    laps["date_start"] = to_utc(laps["date_start"])
    laps["driver"] = laps["driver_number"].map(drivers.set_index("driver_number")["name_acronym"])
    return Session(session_key, session_name, drivers, laps)


def get_lap_count_and_drivers(session):
    max_lap = int(session.laps["lap_number"].max())
    drivers = sorted(session.laps["driver"].dropna().unique().tolist())
    return max_lap, drivers


@timed_step("Results")
def get_results(session):
    """Session classification. Qualifying gets Q1/Q2/Q3 columns, other sessions a time and gap."""
    results = pd.DataFrame(api_get("session_result", {"session_key": session.key}))
    if results.empty:
        return results

    driver_info = session.drivers.set_index("driver_number")
    table = pd.DataFrame({
        "Position": results["position"],
        "Driver": results["driver_number"].map(driver_info["name_acronym"]),
        "BroadcastName": results["driver_number"].map(driver_info["broadcast_name"]),
        "Laps": results["number_of_laps"],
    })

    durations = results["duration"]
    if durations.map(lambda d: isinstance(d, list)).any():  # qualifying: [Q1, Q2, Q3]
        for i, part in enumerate(["Q1", "Q2", "Q3"]):
            table[part] = durations.map(lambda d, i=i: d[i] if isinstance(d, list) and len(d) > i else None)
    else:
        table["Time (s)"] = durations
        # Gap can be seconds or text like "+1 LAP", so show it as text.
        table["Gap to leader"] = results["gap_to_leader"].map(lambda g: "" if g is None else str(g))

    table["Status"] = results.apply(
        lambda r: "DSQ" if r.get("dsq") else "DNS" if r.get("dns") else "DNF" if r.get("dnf") else "",
        axis=1,
    )
    return table.sort_values("Position", na_position="last")


@timed_step("Lap telemetry")
def get_lap_telemetry(session, driver, lap_number, fastest):
    """Car telemetry for one driver's lap, with Speed, Throttle and a computed Distance (m)."""
    laps = session.laps[session.laps["driver"] == driver].sort_values("lap_number").reset_index(drop=True)
    if fastest:
        position = laps["lap_duration"].idxmin()
    else:
        matches = laps.index[laps["lap_number"] == lap_number]
        if matches.empty:
            raise ValueError(f"{driver} has no lap {lap_number}")
        position = matches[0]

    lap = laps.loc[position]
    start = lap["date_start"]
    if pd.notna(lap["lap_duration"]):
        end = start + pd.to_timedelta(lap["lap_duration"], unit="s")
    elif position + 1 < len(laps):  # no lap time (e.g. lap 1): run until the next lap starts
        end = laps.loc[position + 1, "date_start"]
    else:
        end = pd.NaT
    if pd.isna(start) or pd.isna(end):
        raise ValueError(f"No timing for {driver} lap {lap['lap_number']}")

    rows = api_get(
        "car_data",
        {"session_key": session.key, "driver_number": lap["driver_number"]},
        date_range=(to_query_date(start), to_query_date(end)),
    )
    telemetry = pd.DataFrame(rows)
    telemetry["date"] = to_utc(telemetry["date"])
    telemetry = telemetry.sort_values("date").reset_index(drop=True)

    # OpenF1 has no distance column: integrate speed (km/h -> m/s) over time.
    seconds_between_samples = telemetry["date"].diff().dt.total_seconds().fillna(0)
    telemetry["Distance"] = (telemetry["speed"] / 3.6 * seconds_between_samples).cumsum()
    return telemetry.rename(columns={"speed": "Speed", "throttle": "Throttle"})


@timed_step("Lap time table")
def build_lap_time_table(session, drivers):
    """One row per lap number, one column of lap times (seconds) per driver.

    Columns: LapNumber, "Driver 1", "Driver 2", ...
    Times are lined up by lap number, and every lap any selected driver completed is kept.
    Missing times (laps after a retirement, untimed laps) stay blank rather than guessed,
    so the chart shows a gap instead of a made-up value.

    Checked against official timing (2024 Monaco and British GPs): every lap matches
    to the millisecond except race lap 1, where OpenF1 is up to 0.5s off because of
    the standing start. Lap 1 of races and sprints is therefore left blank.
    """
    columns = {
        f"Driver {i}": session.laps[session.laps["driver"] == driver]
        .set_index("lap_number")["lap_duration"].astype(float)
        for i, driver in enumerate(drivers, start=1)
    }
    table = pd.DataFrame(columns).sort_index()  # aligns the drivers on lap number
    if session.name in STANDING_START_SESSIONS:
        table.loc[table.index == 1] = np.nan
    return table.rename_axis("LapNumber").reset_index()


@timed_step("Telemetry table")
def build_telemetry_table(session, drivers, lap_number, fastest):
    """Side-by-side telemetry for each driver on the chosen lap.

    Columns: Distance (driver 1's), "Driver N Throttle", "Driver N Speed".
    Drivers are matched by track position: each lap's distance is scaled to driver 1's
    lap length (removing small integration differences), then interpolated onto
    driver 1's distance points.
    """
    laps = [get_lap_telemetry(session, driver, lap_number, fastest) for driver in drivers]
    distance = laps[0]["Distance"].to_numpy()

    table = pd.DataFrame({"Distance": distance})
    for i, lap in enumerate(laps, start=1):
        scaled = lap["Distance"].to_numpy() * distance[-1] / lap["Distance"].iloc[-1]
        for metric in ("Throttle", "Speed"):
            table[f"Driver {i} {metric}"] = np.interp(distance, scaled, lap[metric].to_numpy(dtype=float))
    return table
