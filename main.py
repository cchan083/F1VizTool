import datetime
import time

import streamlit as st
from streamlit_lottie import st_lottie

from animation import load_lottiefile
from charts import PRIMARY_COLOR, lap_time_chart, telemetry_charts
from data_collection_preprocessing import (
    build_lap_time_table,
    build_telemetry_table,
    get_events,
    get_lap_count_and_drivers,
    get_results,
    get_sessions,
    load_session,
    log,
    reset_stats,
    stats,
    waiting_seconds,
)

LOADING_ANIMATION = "loading.json"
YEAR_RANGE = range(2023, datetime.date.today().year + 1)  # OpenF1 data starts in 2023
DEFAULT_SESSION = "Race"
DRIVER_COUNTS = {"1 Driver": 1, "2 Drivers": 2, "3 Drivers": 3}
INVALID_INPUT_MESSAGE = "Invalid Inputs - Check that Grand Prix has finished and that the driver has driven it"


def show_header():
    st.title("F1 Visualisation Tool - Hybrid Era")
    st.caption("Note - Visualisations can take a while to load due to data collection and processing")
    st.sidebar.title("Options for visualisations")


def show_loading_animation():
    """Show a spinner in the sidebar; call .empty() on the result to hide it."""
    placeholder = st.sidebar.empty()
    with placeholder.container():
        st_lottie(load_lottiefile(LOADING_ANIMATION), height=200)
    return placeholder


def configure_tab_styles():
    st.markdown(f"""
    <style>
        .stTabs [data-baseweb="tab-list"] {{ gap: 10px; }}
        .stTabs [data-baseweb="tab"] {{
            padding: 10px 15px;
            border-radius: 5px 5px 0px 0px;
            color: white;
        }}
        .stTabs [aria-selected="true"] {{
            background-color: {PRIMARY_COLOR};
            color: white;
        }}
    </style>
    """, unsafe_allow_html=True)


def select_session():
    """Sidebar pickers for year / Grand Prix / session, then load that session once."""
    year = st.sidebar.selectbox("Select Year", options=YEAR_RANGE)
    events = get_events(year)
    grand_prix = st.sidebar.selectbox("Select Grand Prix", options=list(events))

    sessions = get_sessions(events[grand_prix])
    names = list(sessions)
    default = names.index(DEFAULT_SESSION) if DEFAULT_SESSION in names else 0
    session_name = st.sidebar.selectbox("Select Session", options=names, index=default)
    return load_session(sessions[session_name], session_name)


def select_drivers_and_lap(max_lap, drivers):
    """Sidebar pickers for the drivers to compare and which lap to show telemetry for."""
    comparison = st.sidebar.selectbox("Types of Comparisons", options=list(DRIVER_COUNTS))
    labels = ["Select Driver", "Select Second Driver", "Select Third Driver"]
    chosen = [
        st.sidebar.selectbox(label, options=drivers)
        for label in labels[:DRIVER_COUNTS[comparison]]
    ]
    lap_number = st.sidebar.slider("Lap Number", min_value=1, max_value=max_lap, value=min(5, max_lap))
    fastest_lap = st.sidebar.checkbox("Fastest Lap")
    return chosen, lap_number, fastest_lap


def main():
    run_start = time.perf_counter()
    reset_stats()
    show_header()
    loading = show_loading_animation()
    configure_tab_styles()

    try:
        session = select_session()
        max_lap, all_drivers = get_lap_count_and_drivers(session)
    except Exception as e:
        log(f"Could not load session: {e}")
        st.error(f"Couldn't load this session from OpenF1: {e}")
        loading.empty()
        log_page_summary(run_start)
        return

    drivers, lap_number, fastest_lap = select_drivers_and_lap(max_lap, all_drivers)

    telemetry_tab, lap_time_tab, results_tab = st.tabs([
        "📊 Telemetry",
        "🏎️ Lap Time Comparison",
        "Session Results",
    ])

    # Each tab builds its own data so one failure doesn't blank the others.
    with telemetry_tab:
        try:
            telemetry = build_telemetry_table(session, drivers, lap_number, fastest_lap)
            telemetry_charts(telemetry, driver_count=len(drivers))
        except Exception as e:
            log(f"Telemetry failed: {e}")
            st.write(INVALID_INPUT_MESSAGE)

    with lap_time_tab:
        try:
            lap_time_chart(build_lap_time_table(session, drivers))
        except Exception as e:
            log(f"Lap times failed: {e}")
            st.write(INVALID_INPUT_MESSAGE)

    with results_tab:
        try:
            st.dataframe(get_results(session), width="stretch")
        except Exception as e:
            log(f"Results failed: {e}")
            st.write(INVALID_INPUT_MESSAGE)

    loading.empty()
    log_page_summary(run_start)


def log_page_summary(run_start):
    """One line per page render: where did the time go?"""
    total = time.perf_counter() - run_start
    waiting = waiting_seconds()
    log(
        f"PAGE {total:.2f}s total | {stats['requests']} API requests, {stats['cache_hits']} cache hits, {stats['rows']} rows, "
        f"{stats['bytes'] / 1024:.0f} KB | waiting on API {stats['api_seconds']:.2f}s"
        f" + rate-limit back-off {stats['rate_limit_seconds']:.2f}s"
        f" | our code + Streamlit {total - waiting:.2f}s"
    )


if __name__ == "__main__":
    main()
