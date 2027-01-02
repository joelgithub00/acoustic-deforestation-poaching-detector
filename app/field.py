"""ESP8266 field-node normalization, alert copy, and small shared helpers."""

from __future__ import annotations

from typing import Any

FIELD_ALERT_SEVERITY = "medium"
FIELD_CATEGORY = "field_sound"
FIELD_CATEGORY_LABEL = "ESP8266 sound sensor"
FIELD_LABEL = "Loud sound"
FIELD_TITLE = "Field sound threshold exceeded"
DEFAULT_FIELD_SITE = "Field sensor node"


def _number(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def _integer(value: Any, default: int = 0) -> int:
    if value is None or value == "":
        return default
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return default


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def normalize_field_gps(gps: Any) -> dict[str, Any]:
    """Return a clean GPS dict; coordinates are only trusted when fix is true."""
    data: dict[str, Any] = {}
    if gps is None:
        gps = {}
    if isinstance(gps, dict):
        data = gps
    elif hasattr(gps, "model_dump"):
        try:
            data = gps.model_dump()
        except Exception:
            data = {}
    else:
        data = {
            key: getattr(gps, key, None)
            for key in (
                "fix",
                "latitude",
                "longitude",
                "altitude_m",
                "speed_kmh",
                "course_deg",
                "satellites",
                "hdop",
                "age_ms",
            )
        }

    fix = bool(data.get("fix", False))
    latitude = _number(data.get("latitude"))
    longitude = _number(data.get("longitude"))
    if (
        latitude is None
        or longitude is None
        or latitude < -90
        or latitude > 90
        or longitude < -180
        or longitude > 180
    ):
        fix = False

    altitude = _number(data.get("altitude_m"))
    speed = _number(data.get("speed_kmh"))
    course = _number(data.get("course_deg"))
    satellites = max(0, min(64, _integer(data.get("satellites"), 0)))
    hdop = _number(data.get("hdop"))
    age_ms = data.get("age_ms")
    age = max(0, _integer(age_ms, 0)) if age_ms is not None else None

    if not fix:
        return {
            "fix": False,
            "latitude": None,
            "longitude": None,
            "altitude_m": None,
            "speed_kmh": None,
            "course_deg": None,
            "satellites": satellites,
            "hdop": round(max(0.0, hdop), 2) if hdop is not None else None,
            "age_ms": age,
        }

    return {
        "fix": True,
        "latitude": round(latitude, 6),  # type: ignore[arg-type]
        "longitude": round(longitude, 6),  # type: ignore[arg-type]
        "altitude_m": round(altitude, 2) if altitude is not None else None,
        "speed_kmh": round(max(0.0, speed), 2) if speed is not None else None,
        "course_deg": round(_clamp(course, 0.0, 360.0), 2) if course is not None else None,
        "satellites": satellites,
        "hdop": round(max(0.0, hdop), 2) if hdop is not None else None,
        "age_ms": age,
    }


def gps_message(gps: dict[str, Any]) -> str:
    if gps.get("fix") and gps.get("latitude") is not None and gps.get("longitude") is not None:
        satellites = int(gps.get("satellites") or 0)
        sat_text = f", {satellites} satellite{'s' if satellites != 1 else ''}" if satellites else ""
        return (
            f"GPS fix at {float(gps['latitude']):.5f}, {float(gps['longitude']):.5f}"
            f"{sat_text}."
        )
    return "GPS fix unavailable."


def field_event_message(
    *,
    device_id: str,
    site: str,
    sound_percent: float,
    peak_raw: int | None,
    gps: dict[str, Any],
) -> tuple[str, str]:
    percent = _clamp(float(sound_percent or 0.0), 0.0, 100.0)
    peak_text = f", peak {int(peak_raw)}" if peak_raw is not None else ""
    message = (
        f"ESP8266 field node at {site} ({device_id}) detected a loud sound at "
        f"{percent:.0f}% level{peak_text}. {gps_message(gps)} Review the node reading before acting."
    )
    return FIELD_TITLE, message


def build_field_alert(
    *,
    event_id: str,
    device_id: str,
    site: str,
    sound_percent: float,
    peak_raw: int | None,
    gps: dict[str, Any],
    created_at: str,
) -> dict[str, Any]:
    """Build the unified-alert payload for a field sound event."""
    percent = _clamp(float(sound_percent or 0.0), 0.0, 100.0)
    title, message = field_event_message(
        device_id=device_id,
        site=site,
        sound_percent=percent,
        peak_raw=peak_raw,
        gps=gps,
    )
    return {
        "id": f"{event_id}-a01",
        "analysis_id": None,
        "event_id": event_id,
        "device_id": device_id,
        "source": "field",
        "category": FIELD_CATEGORY,
        "category_label": FIELD_CATEGORY_LABEL,
        "label": FIELD_LABEL,
        "severity": FIELD_ALERT_SEVERITY,
        "title": title,
        "message": message,
        "start_s": 0.0,
        "end_s": 0.0,
        "confidence": round(percent / 100.0, 4),
        "status": "unacknowledged",
        "created_at": created_at,
        "acknowledged_at": None,
        "filename": "ESP8266 field node",
        "site": site,
    }
