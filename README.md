# F1VizTool

A Streamlit web app for comparing Formula 1 drivers: throttle and speed traces for any lap, lap times across a session, and session results.

**Live site:** [f1viztool.streamlit.app](https://f1viztool.streamlit.app)

## What it shows

- **Telemetry** – throttle and speed against distance for up to 3 drivers on the same lap (or each driver's fastest lap).
- **Lap Time Comparison** – every lap time for the selected drivers, lined up by lap number.
- **Session Results** – final classification; qualifying shows Q1/Q2/Q3 times.

Data comes from the free [OpenF1 API](https://openf1.org), which covers **2023 onwards** and needs no account.

## Running it locally

```bash
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
streamlit run main.py
```

## Project layout

| File | What it does |
|---|---|
| `main.py` | Page layout, sidebar options and tabs |
| `data_collection_preprocessing.py` | Talks to OpenF1 and turns the responses into tables |
| `charts.py` | Lap time and telemetry charts |
| `animation.py` | Loads the sidebar loading animation |

## Good to know

- **Speed:** API responses are cached for an hour, so after the first load, changing the lap or driver usually takes about a second.
- **Timing logs:** the terminal running Streamlit prints each API request (rows, size, time) and a per-page summary showing time spent waiting on the API vs in our code.
- **Lap 1 of races and sprints is left blank**, because OpenF1's time for the standing-start lap can be up to 0.5 s off. In a check against official timing for the 2024 Monaco and British GPs, every other lap matched to the millisecond. Other races haven't been checked yet.
- **Gaps in the lap chart are deliberate**: missing laps (e.g. after a retirement) are shown as gaps rather than filled in.
- **Distance is calculated** from speed and time, since OpenF1 doesn't provide it, so lap lengths can be a little off the official track length.
