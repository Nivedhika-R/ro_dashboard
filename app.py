from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
import requests
from pathlib import Path
from datetime import datetime, timedelta

app = FastAPI(title="Smart RO Plant Dashboard API (ThingSpeak)")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Paste your Read API Keys from ThingSpeak here
THINGSPEAK_CHANNELS = {
    "telemetry_a": {"id": "3605923", "read_key": "QUOF6CSYXN8R9TEX"},
    "telemetry_b": {"id": "3605928", "read_key": "PEDOXBQBI9FV02CJ"},
    "prediction":  {"id": "3605933", "read_key": "KFFNB07BXFFUW5DZ"},
}

STATUS_MAP = {
    1: "Healthy",
    2: "Warning",
    3: "Replace Soon",
}

def to_float(val, default=0.0):
    try:
        return round(float(val), 4) if val is not None else default
    except (ValueError, TypeError):
        return default

def fetch_feeds(channel_key: str, results: int = 50):
    cfg = THINGSPEAK_CHANNELS[channel_key]
    url = f"https://api.thingspeak.com/channels/{cfg['id']}/feeds.json"
    params = {"api_key": cfg["read_key"], "results": results}
    resp = requests.get(url, params=params, timeout=10)
    resp.raise_for_status()
    return resp.json().get("feeds", [])

def build_combined_data(limit: int = 50):
    feeds_a = fetch_feeds("telemetry_a", results=limit)
    feeds_b = fetch_feeds("telemetry_b", results=limit)
    feeds_p = fetch_feeds("prediction", results=30)

    # Merge Channel A (3605923) and Channel B (3605928) entry-by-entry
    telemetry_rows = []
    for a, b in zip(feeds_a, feeds_b):
        telemetry_rows.append({
            "timestamp": a.get("created_at", ""),
            # Channel 3605923 (RO Plant Telemetry A)
            "inlet_flow_mgf": to_float(a.get("field1")),
            "inlet_turbidity": to_float(a.get("field2")),
            "inlet_tds": to_float(a.get("field3")),
            "pressure_drop_mgf": to_float(a.get("field4")),
            "outlet_flow_mgf": to_float(a.get("field5")),
            "micron_pressure_drop": to_float(a.get("field6")),
            "outlet_flow_micron": to_float(a.get("field7")),
            "pressure_drop_membrane": to_float(a.get("field8")),
            # Channel 3605928 (RO Plant Telemetry B)
            "permeate_flow": to_float(b.get("field1")),
            "reject_flow": to_float(b.get("field2")),
            "outlet_turbidity": to_float(b.get("field3")),
            "outlet_tds": to_float(b.get("field4")),
        })

    # Format Channel 3605933 (Filter Prediction: Micron + RO Membrane)
    prediction_rows = []
    base_date = None

    for idx, p in enumerate(feeds_p):
        day_num = int(to_float(p.get("field1"), idx + 1))
        micron_life = int(to_float(p.get("field2")))
        micron_rul = int(to_float(p.get("field3")))
        mem_life = int(to_float(p.get("field4")))
        mem_rul = int(to_float(p.get("field5")))

        # Anchor the start date to the first ThingSpeak entry's date
        if base_date is None and p.get("created_at"):
            base_date = datetime.strptime(p["created_at"][:10], "%Y-%m-%d").date()

        if base_date is not None:
            sim_date = (base_date + timedelta(days=day_num - 1)).isoformat()
        else:
            sim_date = p.get("created_at", "")[:10]

        micron_status = "Replace Soon" if micron_rul <= 0 else ("Warning" if micron_rul <= 15 else "Healthy")
        mem_status = "Replace Soon" if mem_rul <= 0 else ("Warning" if mem_rul <= 30 else "Healthy")

        prediction_rows.append({
            "prediction_date": sim_date,
            "day_in_cycle": day_num,
            "predicted_cycle_life": micron_life,
            "predicted_rul": micron_rul,
            "filter_status": micron_status,
            "membrane_cycle_life": mem_life,
            "membrane_rul": mem_rul,
            "membrane_status": mem_status,
        })

    return telemetry_rows, prediction_rows

@app.get("/")
def serve_dashboard():
    """Serves the main HTML dashboard."""
    html_path = Path(__file__).resolve().parent / "index.html"
    return FileResponse(html_path)

@app.get("/api/latest")
def get_latest_telemetry():
    """Fetches the most recent reading and latest ML prediction from ThingSpeak."""
    telemetry_rows, prediction_rows = build_combined_data(limit=1)
    return {
        "telemetry": telemetry_rows[-1] if telemetry_rows else None,
        "prediction": prediction_rows[-1] if prediction_rows else None,
    }

@app.get("/api/history")
def get_telemetry_history(limit: int = 50):
    """Fetches recent readings for live trend charts from ThingSpeak."""
    telemetry_rows, prediction_rows = build_combined_data(limit=limit)
    return {
        "telemetry": telemetry_rows,
        "predictions": prediction_rows,
    }
