"""Pydantic response and request schemas for the HTTP API."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class EventOut(BaseModel):
    id: str
    category: str
    category_label: str
    label: str
    start_s: float
    end_s: float
    confidence: float
    severity: str
    alert: bool


class AlertOut(BaseModel):
    id: str
    analysis_id: str | None = None
    source: Literal["audio", "field"] = "audio"
    event_id: str | None = None
    device_id: str | None = None
    category: str
    category_label: str
    label: str
    severity: str
    title: str
    message: str
    start_s: float
    end_s: float
    confidence: float
    status: Literal["unacknowledged", "acknowledged"]
    created_at: str
    acknowledged_at: str | None = None
    filename: str | None = None
    site: str | None = None


class AnalysisOut(BaseModel):
    id: str
    filename: str
    site: str
    created_at: str
    duration_s: float
    sample_rate_hz: int
    channels: int
    risk_level: str
    risk_score: float
    risk_label: str
    risk_summary: str
    alert_count: int
    event_count: int
    events: list[EventOut] = Field(default_factory=list)
    waveform: list[float] = Field(default_factory=list)
    model_info: dict[str, Any] = Field(default_factory=dict)
    alerts: list[AlertOut] = Field(default_factory=list)


class StatsOut(BaseModel):
    analyses: int
    alerts: int
    open_alerts: int
    critical_alerts: int
    events: int


class AlertUpdate(BaseModel):
    status: Literal["acknowledged", "unacknowledged"] = "acknowledged"


class CategoryOut(BaseModel):
    key: str
    label: str
    description: str
    severity: str
    classes: list[str]
    event_threshold: float
    alert_threshold: float
    alerts_enabled: bool


class LimitsOut(BaseModel):
    max_upload_mb: int
    max_duration_s: float
    supported_extensions: list[str]
    target_sample_rate_hz: int


class DemoClipOut(BaseModel):
    id: str
    name: str
    description: str
    file: str
    site: str
    expected: str


class HealthOut(BaseModel):
    status: Literal["ok", "degraded"]
    model_available: bool
    model_error: str | None = None
    model_info: dict[str, Any] = Field(default_factory=dict)
    categories: list[CategoryOut] = Field(default_factory=list)
    limits: LimitsOut
    demo_clips: list[DemoClipOut] = Field(default_factory=list)


class FieldGps(BaseModel):
    fix: bool = False
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    altitude_m: float | None = Field(default=None, ge=-500, le=10000)
    speed_kmh: float | None = Field(default=None, ge=0, le=1000)
    course_deg: float | None = Field(default=None, ge=0, le=360)
    satellites: int = Field(default=0, ge=0, le=64)
    hdop: float | None = Field(default=None, ge=0, le=100)
    age_ms: int | None = Field(default=None, ge=0)


class FieldTelemetryIn(BaseModel):
    device_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9._:-]+$")
    site: str | None = Field(default=None, max_length=80)
    firmware_version: str | None = Field(default=None, max_length=40)
    ip: str | None = Field(default=None, max_length=64)
    rssi_dbm: int | None = Field(default=None, ge=-150, le=0)
    uptime_ms: int | None = Field(default=None, ge=0)
    free_heap: int | None = Field(default=None, ge=0)
    sound_raw: int | None = Field(default=None, ge=0, le=4095)
    sound_percent: float | None = Field(default=None, ge=0, le=100)
    threshold_percent: float | None = Field(default=None, ge=0, le=100)
    sound_detected: bool = False
    buzzer_on: bool = False
    gps: FieldGps = Field(default_factory=FieldGps)


class FieldEventIn(FieldTelemetryIn):
    kind: Literal["sound_threshold"] = "sound_threshold"
    peak_raw: int | None = Field(default=None, ge=0, le=4095)
    duration_ms: int | None = Field(default=None, ge=0, le=600000)


class FieldDeviceOut(BaseModel):
    device_id: str
    site: str
    firmware_version: str | None = None
    ip: str | None = None
    online: bool
    age_s: float
    last_seen_at: str
    first_seen_at: str
    rssi_dbm: int | None = None
    uptime_ms: int | None = None
    free_heap: int | None = None
    sound_raw: int | None = None
    sound_percent: float | None = None
    threshold_percent: float | None = None
    sound_detected: bool = False
    buzzer_on: bool = False
    gps: FieldGps = Field(default_factory=FieldGps)
    gps_updated_at: str | None = None
    event_count: int = 0
    last_event_at: str | None = None
    pending_commands: int = 0


class FieldEventOut(BaseModel):
    id: str
    device_id: str
    site: str
    created_at: str
    kind: str
    severity: str
    title: str
    message: str
    sound_raw: int | None = None
    sound_percent: float
    threshold_percent: float | None = None
    peak_raw: int | None = None
    duration_ms: int | None = None
    gps: FieldGps = Field(default_factory=FieldGps)
    firmware_version: str | None = None
    uptime_ms: int | None = None
    alert: AlertOut | None = None
    buzzer_ms: int = 0


class FieldTelemetryAck(BaseModel):
    ok: bool = True
    device_id: str
    server_time: str
    buzzer_ms: int = 0


class FieldBuzzerRequest(BaseModel):
    duration_ms: int = Field(default=1000, ge=100, le=10000)


class FieldBuzzerAck(BaseModel):
    ok: bool = True
    device_id: str
    queued: bool = True
    duration_ms: int
    pending_commands: int = 0
