"""Application settings, threat categories, and model metadata."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# YAMNet ONNX conversion of Google's AudioSet model, mirrored on Hugging Face.
# The original tfhub.dev/google/yamnet/1 endpoint is no longer available.
YAMNET_URL = "https://huggingface.co/zeropointnine/yamnet-onnx/resolve/main/yamnet.onnx"
YAMNET_CLASS_MAP_URL = (
    "https://huggingface.co/zeropointnine/yamnet-onnx/resolve/main/yamnet_class_map.csv"
)
YAMNET_SHA256 = "1510041dce24a2e9e84ec546807ac408ae496da6d1ed41bc3ccba649623f8e19"
YAMNET_CLASS_MAP_SHA256 = "cdf24d193e196d9e95912a2667051ae203e92a2ba09449218ccb40ef787c6df2"

TARGET_SAMPLE_RATE = 16_000
FRAME_PATCH_S = 0.96
FRAME_HOP_S = 0.48
MERGE_GAP_S = 0.25

DEFAULT_VISION_MODEL = (
    "/usr/share/imx500-models/imx500_network_ssd_mobilenetv2_fpnlite_320x320_pp.rpk"
)

SUPPORTED_EXTENSIONS = (".wav", ".flac", ".ogg", ".mp3", ".aiff", ".aif")
MEDIA_TYPES = {
    ".wav": "audio/wav",
    ".flac": "audio/flac",
    ".ogg": "audio/ogg",
    ".mp3": "audio/mpeg",
    ".aiff": "audio/aiff",
    ".aif": "audio/aiff",
}

SEVERITY_ORDER = {"low": 1, "medium": 2, "high": 3, "critical": 4}


@dataclass(frozen=True)
class CategorySpec:
    """Maps a group of YAMNet AudioSet classes to a conservation threat signal."""

    key: str
    label: str
    description: str
    severity: str
    classes: tuple[str, ...]
    event_threshold: float
    alert_threshold: float
    alerts_enabled: bool
    alert_title: str
    alert_message: str

    def public_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "description": self.description,
            "severity": self.severity,
            "classes": list(self.classes),
            "event_threshold": self.event_threshold,
            "alert_threshold": self.alert_threshold,
            "alerts_enabled": self.alerts_enabled,
        }


# Thresholds are a starting point for a general-purpose AudioSet model, not
# field-calibrated values. A single 0.96 s YAMNet patch is rarely 90% confident
# on real gunshots or chainsaws, so alert thresholds are intentionally modest.
# Every alert is decision support and requires human verification.
CATEGORIES: tuple[CategorySpec, ...] = (
    CategorySpec(
        key="gunshot",
        label="Gunshot / explosive",
        description=(
            "Gunshots, explosions, and other impulsive blast-like sounds. YAMNet often "
            "labels gunfire as Explosion or Fireworks, so related AudioSet classes are "
            "grouped together for poaching detection."
        ),
        severity="critical",
        classes=(
            "Gunshot, gunfire",
            "Machine gun",
            "Artillery fire",
            "Cap gun",
            "Explosion",
            "Fireworks",
            "Firecracker",
        ),
        event_threshold=0.25,
        alert_threshold=0.45,
        alerts_enabled=True,
        alert_title="Possible gunshot or explosive",
        alert_message=(
            "Impulsive gunshot- or blast-like sound detected from {start:.1f}s to {end:.1f}s "
            "(YAMNet label: {label}, {confidence:.0%} confidence). Treat as critical and "
            "verify with local rangers before acting."
        ),
    ),
    CategorySpec(
        key="chainsaw",
        label="Chainsaw / sawing",
        description=(
            "Chainsaws and sawing sounds associated with logging activity. Detections "
            "warrant review but can also come from land clearing or nearby workshops."
        ),
        severity="high",
        classes=("Chainsaw", "Sawing"),
        event_threshold=0.15,
        alert_threshold=0.28,
        alerts_enabled=True,
        alert_title="Chainsaw activity detected",
        alert_message=(
            "Chainsaw or sawing sound detected from {start:.1f}s to {end:.1f}s "
            "(YAMNet label: {label}, {confidence:.0%} confidence). Possible logging "
            "activity; verify with the nearest patrol."
        ),
    ),
    CategorySpec(
        key="vehicle",
        label="Vehicle / engine",
        description=(
            "Cars, trucks, motorcycles, boats, helicopters, and engine sounds. These "
            "are access indicators: they can signal entry into a restricted area but "
            "are common near roads and settlements."
        ),
        severity="medium",
        classes=(
            "Vehicle",
            "Boat, Water vehicle",
            "Motorboat, speedboat",
            "Motor vehicle (road)",
            "Car",
            "Car passing by",
            "Truck",
            "Bus",
            "Motorcycle",
            "Helicopter",
            "Engine",
            "Light engine (high frequency)",
            "Medium engine (mid frequency)",
            "Heavy engine (low frequency)",
            "Engine starting",
        ),
        event_threshold=0.30,
        alert_threshold=0.55,
        alerts_enabled=True,
        alert_title="Vehicle or engine activity",
        alert_message=(
            "Vehicle or engine sound detected from {start:.1f}s to {end:.1f}s "
            "(YAMNet label: {label}, {confidence:.0%} confidence). Could indicate access "
            "into a restricted area; review in context."
        ),
    ),
    CategorySpec(
        key="human",
        label="Human activity",
        description=(
            "Speech, conversation, shouting, and other human vocal activity. This is "
            "context only and does not create an alert on its own."
        ),
        severity="low",
        classes=(
            "Speech",
            "Child speech, kid speaking",
            "Conversation",
            "Shout",
            "Yell",
            "Children shouting",
            "Screaming",
            "Hubbub, speech noise, speech babble",
        ),
        event_threshold=0.45,
        alert_threshold=0.80,
        alerts_enabled=False,
        alert_title="Human voices detected",
        alert_message=(
            "Human vocal activity detected from {start:.1f}s to {end:.1f}s "
            "(YAMNet label: {label}, {confidence:.0%} confidence). Context signal only."
        ),
    ),
)

CATEGORY_BY_KEY: dict[str, CategorySpec] = {spec.key: spec for spec in CATEGORIES}

RISK_COPY: dict[str, dict[str, str]] = {
    "critical": {
        "label": "Critical signature detected",
        "summary": "A gunshot- or blast-like alert requires immediate review.",
    },
    "high": {
        "label": "High-priority signature detected",
        "summary": "Chainsaw or sawing activity was detected. Review the timeline and alert details.",
    },
    "medium": {
        "label": "Elevated activity detected",
        "summary": "Vehicle or engine activity was detected, a possible sign of access into the area.",
    },
    "low": {
        "label": "Low-level signals only",
        "summary": "Only weak or contextual acoustic events were detected; no alert threshold was crossed.",
    },
    "none": {
        "label": "No threat signatures detected",
        "summary": "No chainsaw, gunshot-like, vehicle, or human-activity signatures crossed the detection thresholds.",
    },
}


def risk_copy(risk_level: str) -> dict[str, str]:
    return RISK_COPY.get(risk_level, RISK_COPY["none"])


DEMO_CLIPS: tuple[dict[str, str], ...] = (
    {
        "id": "gunshot",
        "name": "Gunshot",
        "description": "2.8 s clip built around an impulsive gunshot-like blast.",
        "file": "gunshot_incident.wav",
        "site": "Demo - Patrol sector 4",
        "expected": "Critical blast alert",
    },
    {
        "id": "chainsaw",
        "name": "Chainsaw",
        "description": "5 s recording of a chainsaw in operation.",
        "file": "chainsaw_sector.wav",
        "site": "Demo - Logging road",
        "expected": "High-priority chainsaw alerts",
    },
    {
        "id": "vehicle",
        "name": "Vehicle",
        "description": "5 s engine recording representative of vehicle traffic.",
        "file": "engine_vehicle.wav",
        "site": "Demo - Access track",
        "expected": "Medium-priority engine alert",
    },
    {
        "id": "birds",
        "name": "Forest ambience",
        "description": "5 s birdsong clip with no threat signatures.",
        "file": "forest_ambience.wav",
        "site": "Demo - Canopy monitor",
        "expected": "No alerts",
    },
)


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    db_path: Path
    upload_dir: Path
    model_path: Path
    class_map_path: Path
    static_dir: Path
    max_upload_mb: int = 50
    max_duration_s: float = 300.0
    target_sample_rate: int = TARGET_SAMPLE_RATE
    inference_threads: int = 2
    vision_storage_dir: Path | None = None
    vision_model_path: Path = Path(DEFAULT_VISION_MODEL)
    vision_threshold: float = 0.5
    vision_enabled: bool = True

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def vision_dir(self) -> Path:
        return self.vision_storage_dir or (self.data_dir / "vision")

    def ensure_directories(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        self.vision_dir.mkdir(parents=True, exist_ok=True)

    @classmethod
    def from_env(cls) -> "Settings":
        data_dir = Path(os.getenv("ACOUSTIC_DATA_DIR", PROJECT_ROOT / "data")).expanduser().resolve()
        model_dir = Path(os.getenv("ACOUSTIC_MODEL_DIR", PROJECT_ROOT / "models")).expanduser().resolve()
        vision_enabled = os.getenv("ACOUSTIC_VISION_ENABLED", "1").strip().lower() not in {
            "0",
            "false",
            "no",
            "off",
        }
        return cls(
            data_dir=data_dir,
            db_path=Path(os.getenv("ACOUSTIC_DB_PATH", data_dir / "detector.db")).expanduser().resolve(),
            upload_dir=Path(os.getenv("ACOUSTIC_UPLOAD_DIR", data_dir / "uploads")).expanduser().resolve(),
            model_path=Path(os.getenv("ACOUSTIC_MODEL_PATH", model_dir / "yamnet.onnx")).expanduser().resolve(),
            class_map_path=Path(
                os.getenv("ACOUSTIC_CLASS_MAP_PATH", model_dir / "yamnet_class_map.csv")
            ).expanduser().resolve(),
            static_dir=PROJECT_ROOT / "app" / "static",
            max_upload_mb=int(os.getenv("ACOUSTIC_MAX_UPLOAD_MB", "50")),
            max_duration_s=float(os.getenv("ACOUSTIC_MAX_DURATION_S", "300")),
            target_sample_rate=TARGET_SAMPLE_RATE,
            inference_threads=int(os.getenv("ACOUSTIC_INFERENCE_THREADS", "2")),
            vision_storage_dir=Path(
                os.getenv("ACOUSTIC_VISION_DIR", data_dir / "vision")
            ).expanduser().resolve(),
            vision_model_path=Path(
                os.getenv("ACOUSTIC_VISION_MODEL", DEFAULT_VISION_MODEL)
            ).expanduser(),
            vision_threshold=float(os.getenv("ACOUSTIC_VISION_THRESHOLD", "0.5")),
            vision_enabled=vision_enabled,
        )
