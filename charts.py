import streamlit as st

PRIMARY_COLOR = "#a63737"


def lap_time_chart(lap_times):
    st.subheader("Lap Times Comparison")
    st.line_chart(lap_times, x="LapNumber", x_label="Lap Number", y_label="Lap Time (s)")


def telemetry_charts(telemetry, driver_count):
    """Throttle and speed traces against distance, one line per driver."""
    # A single driver gets the brand colour; several drivers get Streamlit's palette.
    color = PRIMARY_COLOR if driver_count == 1 else None

    for title, metric, unit in (("Throttle Application", "Throttle", "%"), ("Speed", "Speed", "km/h")):
        st.subheader(title)
        st.line_chart(
            telemetry,
            x="Distance",
            y=[f"Driver {i} {metric}" for i in range(1, driver_count + 1)],
            x_label="Distance (m)",
            y_label=f"{metric} ({unit})",
            height=400,
            color=color,
        )
