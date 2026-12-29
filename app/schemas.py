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
    observation_id: str | None = None
    source: Literal["audio", "vision"] = "audio"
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


class VisionCategoryOut(BaseModel):
    key: str
    label: str
    description: str
    severity: str
    classes: list[str] = Field(default_factory=list)
    alert_threshold: float
    alerts_enabled: bool


class VisionStatusOut(BaseModel):
    available: bool
    backend: str = "Sony IMX500 on-camera NPU"
    camera_model: str | None = None
    camera_id: str | None = None
    network_name: str | None = None
    model_label: str | None = None
    model_path: str | None = None
    labels_count: int = 0
    threshold: float = 0.5
    error: str | None = None
    hint: str | None = None
    categories: list[VisionCategoryOut] = Field(default_factory=list)


class BBoxOut(BaseModel):
    x: float
    y: float
    w: float
    h: float


class VisionDetectionOut(BaseModel):
    label: str
    category: str
    category_label: str
    confidence: float
    severity: str
    alert: bool
    bbox: BBoxOut


class VisionObservationOut(BaseModel):
    id: str
    site: str
    created_at: str
    width: int
    height: int
    camera_model: str
    network_name: str
    backend: str
    risk_level: str
    risk_score: float
    risk_label: str
    risk_summary: str
    detection_count: int
    alert_count: int
    detections: list[VisionDetectionOut] = Field(default_factory=list)
    alerts: list[AlertOut] = Field(default_factory=list)
    model_info: dict[str, Any] = Field(default_factory=dict)
    image_url: str


class HealthOut(BaseModel):
    status: Literal["ok", "degraded"]
    model_available: bool
    model_error: str | None = None
    model_info: dict[str, Any] = Field(default_factory=dict)
    categories: list[CategoryOut] = Field(default_factory=list)
    limits: LimitsOut
    demo_clips: list[DemoClipOut] = Field(default_factory=list)
    vision: VisionStatusOut | None = None
