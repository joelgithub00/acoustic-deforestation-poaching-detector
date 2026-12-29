"""Raspberry Pi AI Camera (Sony IMX500) vision integration.

The IMX500 runs object detection on its on-camera neural accelerator. The Pi
receives only bounding boxes, labels, scores, and the ISP image, so vision
inference does not compete with the YAMNet audio model for CPU time.

The hardware provider is imported lazily and degrades cleanly when the camera,
Picamera2, or the IMX500 runtime is not present. Pure classification helpers
below are shared by the API and unit tests.
"""

from __future__ import annotations

import io
import platform
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

VISION_BACKEND = "Sony IMX500 on-camera NPU"
DEFAULT_IMX500_MODEL = (
    "/usr/share/imx500-models/imx500_network_ssd_mobilenetv2_fpnlite_320x320_pp.rpk"
)
DEFAULT_MODEL_LABEL = "SSD MobileNetV2 FPNLite 320x320 (COCO)"
SYSTEM_DIST_PACKAGES = "/usr/lib/python3/dist-packages"

# The official Picamera2 IMX500 object-detection demo labels (90 slots, with
# "-" placeholders where the COCO model has no class). Used only when the RPK
# does not carry its own labels.
COCO_LABELS: tuple[str, ...] = tuple(
    """
person
bicycle
car
motorcycle
airplane
bus
train
truck
boat
traffic light
fire hydrant
-
stop sign
parking meter
bench
bird
cat
dog
horse
sheep
cow
elephant
bear
zebra
giraffe
-
backpack
umbrella
-
-
handbag
tie
suitcase
frisbee
skis
snowboard
sports ball
kite
baseball bat
baseball glove
skateboard
surfboard
tennis racket
bottle
-
wine glass
cup
fork
knife
spoon
bowl
banana
apple
sandwich
orange
broccoli
carrot
hot dog
pizza
donut
cake
chair
couch
potted plant
bed
-
dining table
-
-
toilet
-
tv
laptop
mouse
remote
keyboard
cell phone
microwave
oven
toaster
sink
refrigerator
-
book
clock
vase
scissors
teddy bear
hair drier
toothbrush
""".strip().splitlines()
)

SEVERITY_ORDER = {"low": 1, "medium": 2, "high": 3, "critical": 4}


class VisionError(RuntimeError):
    """Base class for AI camera errors."""


class VisionUnavailableError(VisionError):
    """The AI camera or its runtime is not available."""


class VisionCaptureError(VisionError):
    """The AI camera is available but a capture or inference failed."""


@dataclass(frozen=True)
class VisionCategorySpec:
    """Maps COCO detector labels to a conservation-relevant visual signal."""

    key: str
    label: str
    description: str
    severity: str
    classes: tuple[str, ...]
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
            "alert_threshold": self.alert_threshold,
            "alerts_enabled": self.alerts_enabled,
        }


# Thresholds are starting points for a general-purpose COCO object detector,
# not field-calibrated values. Visual alerts are decision support only.
VISION_CATEGORIES: tuple[VisionCategorySpec, ...] = (
    VisionCategorySpec(
        key="person",
        label="Person",
        description=(
            "A person detected by the camera. Could be a ranger, researcher, or "
            "an unauthorized intruder; review the snapshot before acting."
        ),
        severity="high",
        classes=("person",),
        alert_threshold=0.55,
        alerts_enabled=True,
        alert_title="Person detected by AI camera",
        alert_message=(
            "AI camera detected {count_noun} in the snapshot (top label: {label}, "
            "{confidence:.0%} confidence). Could be a ranger, researcher, or "
            "unauthorized intruder; review the snapshot before acting."
        ),
    ),
    VisionCategorySpec(
        key="vehicle",
        label="Vehicle",
        description=(
            "Cars, trucks, motorcycles, bicycles, boats, trains, and aircraft. "
            "An access indicator that also occurs on public roads."
        ),
        severity="medium",
        classes=(
            "bicycle",
            "car",
            "motorcycle",
            "airplane",
            "bus",
            "train",
            "truck",
            "boat",
        ),
        alert_threshold=0.55,
        alerts_enabled=True,
        alert_title="Vehicle detected by AI camera",
        alert_message=(
            "AI camera detected {count_noun} in the snapshot (top label: {label}, "
            "{confidence:.0%} confidence). Could indicate access into a restricted "
            "area; review the snapshot in context."
        ),
    ),
    VisionCategorySpec(
        key="animal",
        label="Animal",
        description="Wildlife or domestic animals seen by the camera. Context only.",
        severity="low",
        classes=(
            "bird",
            "cat",
            "dog",
            "horse",
            "sheep",
            "cow",
            "elephant",
            "bear",
            "zebra",
            "giraffe",
        ),
        alert_threshold=0.65,
        alerts_enabled=False,
        alert_title="Animal detected by AI camera",
        alert_message=(
            "AI camera detected {count_noun} (top label: {label}, "
            "{confidence:.0%} confidence). Context only."
        ),
    ),
    VisionCategorySpec(
        key="equipment",
        label="Equipment / carried item",
        description=(
            "Backpacks, bags, knives, and similar carried items. Context only; "
            "general-purpose object detection is not a weapon classifier."
        ),
        severity="low",
        classes=("backpack", "handbag", "suitcase", "knife", "scissors", "baseball bat"),
        alert_threshold=0.65,
        alerts_enabled=False,
        alert_title="Equipment detected by AI camera",
        alert_message=(
            "AI camera detected {count_noun} (top label: {label}, "
            "{confidence:.0%} confidence). Context only."
        ),
    ),
    VisionCategorySpec(
        key="object",
        label="Other object",
        description="Other COCO object classes. Context only.",
        severity="low",
        classes=(),
        alert_threshold=1.0,
        alerts_enabled=False,
        alert_title="Object detected by AI camera",
        alert_message=(
            "AI camera detected {count_noun} (top label: {label}, "
            "{confidence:.0%} confidence). Context only."
        ),
    ),
)

VISION_CATEGORY_BY_KEY: dict[str, VisionCategorySpec] = {
    spec.key: spec for spec in VISION_CATEGORIES
}

VISION_LABEL_TO_CATEGORY: dict[str, VisionCategorySpec] = {}
for _spec in VISION_CATEGORIES:
    for _label in _spec.classes:
        VISION_LABEL_TO_CATEGORY[_label.casefold()] = _spec

VISION_RISK_COPY: dict[str, dict[str, str]] = {
    "high": {
        "label": "High-priority visual signature detected",
        "summary": "A person was detected by the AI camera. Review the snapshot and verify before acting.",
    },
    "medium": {
        "label": "Elevated visual activity detected",
        "summary": "A vehicle was detected by the AI camera. Review the snapshot in context.",
    },
    "low": {
        "label": "Low-level visual context only",
        "summary": "Objects were detected, but no visual alert threshold was crossed.",
    },
    "none": {
        "label": "No visual threats detected",
        "summary": "The camera snapshot did not contain any recognized alert-class objects.",
    },
}


def vision_risk_copy(risk_level: str) -> dict[str, str]:
    return VISION_RISK_COPY.get(risk_level, VISION_RISK_COPY["none"])


def category_for_label(label: str) -> VisionCategorySpec:
    return VISION_LABEL_TO_CATEGORY.get(label.strip().casefold(), VISION_CATEGORY_BY_KEY["object"])


@dataclass(frozen=True)
class RawVisualDetection:
    """A single detector output with a normalized (x, y, w, h) bounding box."""

    label: str
    confidence: float
    bbox: tuple[float, float, float, float]


@dataclass(frozen=True)
class VisionCapture:
    """Raw capture returned by a vision provider before persistence."""

    image_bytes: bytes
    width: int
    height: int
    detections: tuple[RawVisualDetection, ...]
    camera_model: str
    network_name: str
    backend: str = VISION_BACKEND
    model_label: str = DEFAULT_MODEL_LABEL
    metadata: dict[str, Any] = field(default_factory=dict)


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return low
    if not np.isfinite(number):
        return low
    return max(low, min(high, number))


def _count_noun(spec: VisionCategorySpec, count: int) -> str:
    if spec.key == "person":
        return "1 person" if count == 1 else f"{count} people"
    if spec.key == "vehicle":
        return "1 vehicle" if count == 1 else f"{count} vehicles"
    singular = spec.label.casefold()
    return f"1 {singular}" if count == 1 else f"{count} {singular}s"


def analyze_visual_detections(
    raw_detections: tuple[RawVisualDetection, ...] | list[RawVisualDetection],
    *,
    observation_id: str,
    created_at: str,
) -> dict[str, Any]:
    """Group raw COCO detections into visual signals and alert payloads."""

    detections: list[dict[str, Any]] = []
    for raw in raw_detections:
        label = str(raw.label or "").strip()
        if not label or label == "-":
            continue
        confidence = _clamp(raw.confidence)
        if confidence <= 0:
            continue
        x, y, w, h = raw.bbox
        x0 = _clamp(x)
        y0 = _clamp(y)
        width = _clamp(w, 0.0, 1.0 - x0)
        height = _clamp(h, 0.0, 1.0 - y0)
        if width <= 0 or height <= 0:
            continue
        spec = category_for_label(label)
        alert = bool(spec.alerts_enabled and confidence >= spec.alert_threshold)
        detections.append(
            {
                "label": label,
                "category": spec.key,
                "category_label": spec.label,
                "confidence": round(confidence, 4),
                "severity": spec.severity,
                "alert": alert,
                "bbox": {
                    "x": round(x0, 4),
                    "y": round(y0, 4),
                    "w": round(width, 4),
                    "h": round(height, 4),
                },
            }
        )

    detections.sort(key=lambda item: item["confidence"], reverse=True)
    detections = detections[:20]

    grouped: dict[str, list[dict[str, Any]]] = {}
    for detection in detections:
        if detection["alert"]:
            grouped.setdefault(detection["category"], []).append(detection)

    alerts: list[dict[str, Any]] = []
    for spec in VISION_CATEGORIES:
        group = grouped.get(spec.key)
        if not group:
            continue
        top = max(group, key=lambda item: item["confidence"])
        count = len(group)
        message = spec.alert_message.format(
            count_noun=_count_noun(spec, count),
            label=top["label"],
            confidence=top["confidence"],
        )
        alerts.append(
            {
                "id": f"{observation_id}-v{len(alerts) + 1:02d}",
                "analysis_id": None,
                "observation_id": observation_id,
                "source": "vision",
                "category": spec.key,
                "category_label": spec.label,
                "label": top["label"],
                "severity": spec.severity,
                "title": spec.alert_title,
                "message": message,
                "start_s": 0.0,
                "end_s": 0.0,
                "confidence": top["confidence"],
                "status": "unacknowledged",
                "created_at": created_at,
                "acknowledged_at": None,
            }
        )

    alerting = [detection for detection in detections if detection["alert"]]
    if alerting:
        risk_level = max(alerting, key=lambda item: SEVERITY_ORDER.get(item["severity"], 0))["severity"]
        risk_score = max(item["confidence"] for item in alerting)
    elif detections:
        risk_level = "low"
        risk_score = max(item["confidence"] for item in detections)
    else:
        risk_level = "none"
        risk_score = 0.0

    return {
        "detections": detections,
        "alerts": alerts,
        "risk_level": risk_level,
        "risk_score": float(risk_score),
    }


# ------------------------------------------------------------------ provider
def _import_imx500():
    """Import Raspberry Pi OS Picamera2/IMX500 modules inside the project venv."""
    if Path(SYSTEM_DIST_PACKAGES).is_dir() and SYSTEM_DIST_PACKAGES not in sys.path:
        # Picamera2, libcamera Python bindings, PIL, and OpenCV are installed by
        # apt for the system Python; the app runs in .venv on the same Python.
        sys.path.append(SYSTEM_DIST_PACKAGES)
    from picamera2 import Picamera2  # type: ignore[import-not-found]
    from picamera2.devices import IMX500  # type: ignore[import-not-found]
    from picamera2.devices.imx500 import NetworkIntrinsics  # type: ignore[import-not-found]

    return Picamera2, IMX500, NetworkIntrinsics


def _model_label_for(path: Path) -> str:
    name = path.name.lower()
    if "ssd_mobilenetv2" in name and "fpnlite" in name:
        return DEFAULT_MODEL_LABEL
    if "efficientdet_lite0" in name:
        return "EfficientDet-Lite0 (COCO)"
    if "nanodet" in name:
        return "NanoDet-Plus (COCO)"
    return path.stem


class Imx500VisionProvider:
    """On-demand capture and on-camera object detection with the IMX500."""

    def __init__(
        self,
        model_path: str | Path = DEFAULT_IMX500_MODEL,
        *,
        threshold: float = 0.5,
        max_detections: int = 12,
        enabled: bool = True,
        status_cache_s: float = 15.0,
    ) -> None:
        self.model_path = Path(model_path).expanduser()
        self.threshold = max(0.0, min(1.0, float(threshold)))
        self.max_detections = max(1, int(max_detections))
        self.enabled = bool(enabled)
        self.status_cache_s = float(status_cache_s)
        self._lock = threading.Lock()
        self._status: dict[str, Any] | None = None
        self._status_at = 0.0
        self._picam2: Any = None
        self._imx500: Any = None
        self._intrinsics: Any = None
        self._camera_model: str | None = None
        self._network_name: str | None = None
        self._labels_count = len(COCO_LABELS)

    # -------------------------------------------------------------- status
    def _base_status(self) -> dict[str, Any]:
        return {
            "available": False,
            "backend": VISION_BACKEND,
            "camera_model": None,
            "camera_id": None,
            "network_name": None,
            "model_label": _model_label_for(self.model_path),
            "model_path": str(self.model_path),
            "labels_count": self._labels_count,
            "threshold": self.threshold,
            "error": None,
            "hint": None,
            "categories": [spec.public_dict() for spec in VISION_CATEGORIES],
        }

    def _available_status(self) -> dict[str, Any]:
        status = self._base_status()
        status.update(
            {
                "available": True,
                "camera_model": "Sony IMX500 AI Camera",
                "camera_id": None,
                "network_name": self._network_name or self.model_path.stem,
                "labels_count": self._labels_count,
            }
        )
        return status

    def _unavailable(self, error: str, hint: str | None = None) -> dict[str, Any]:
        status = self._base_status()
        status["error"] = error
        status["hint"] = hint
        return status

    def _probe_locked(self) -> dict[str, Any]:
        if not self.enabled:
            return self._unavailable("AI camera vision is disabled (ACOUSTIC_VISION_ENABLED=0).")
        if platform.system() != "Linux":
            return self._unavailable(
                "The Sony IMX500 AI Camera is supported on Raspberry Pi OS / Linux only."
            )
        hint_install = (
            "On Raspberry Pi OS run `sudo apt install imx500-all python3-opencv` "
            "and restart the service."
        )
        if not self.model_path.is_file():
            return self._unavailable(
                f"IMX500 model file was not found at {self.model_path}.",
                "Install the camera models with `sudo apt install imx500-all`, or set "
                "ACOUSTIC_VISION_MODEL to an IMX500 object-detection RPK file.",
            )
        try:
            Picamera2, _, _ = _import_imx500()
        except Exception as exc:
            return self._unavailable(
                f"Picamera2 / IMX500 Python support is not available: {exc}", hint_install
            )
        try:
            cameras = Picamera2.global_camera_info()
        except Exception as exc:
            return self._unavailable(f"Could not query Raspberry Pi cameras: {exc}", hint_install)
        camera = next(
            (
                item
                for item in cameras
                if "imx500" in str(item.get("Model", "")).casefold()
            ),
            None,
        )
        if camera is None:
            return self._unavailable(
                "No Sony IMX500 AI Camera detected on this Raspberry Pi.",
                "Power off the Pi, connect the AI Camera ribbon cable to a CAM/DISP port, "
                "and boot again (Pi 5 does not detect CSI cameras plugged in while running). "
                "Then check `rpicam-hello --list-cameras` and restart the service.",
            )
        status = self._available_status()
        status["camera_id"] = str(camera.get("Id", "")) or None
        return status

    def _get_status_locked(self, force: bool = False) -> dict[str, Any]:
        now = time.monotonic()
        if (
            not force
            and self._status is not None
            and now - self._status_at < self.status_cache_s
        ):
            return self._status
        if self._picam2 is not None:
            status = self._available_status()
        else:
            status = self._probe_locked()
        self._status = status
        self._status_at = now
        return status

    def status(self, *, refresh: bool = False) -> dict[str, Any]:
        with self._lock:
            result = self._get_status_locked(force=refresh)
            # Return a shallow copy so callers cannot mutate the cache.
            return dict(result)

    # --------------------------------------------------------------- camera
    def _close_camera_locked(self) -> None:
        picam2 = self._picam2
        self._picam2 = None
        self._imx500 = None
        self._intrinsics = None
        if picam2 is not None:
            try:
                picam2.stop()
            except Exception:
                pass
            try:
                picam2.close()
            except Exception:
                pass

    def _ensure_camera_locked(self) -> None:
        if self._picam2 is not None:
            return
        Picamera2, IMX500, NetworkIntrinsics = _import_imx500()
        picam2 = None
        try:
            imx = IMX500(str(self.model_path))
            intrinsics = imx.network_intrinsics
            if not intrinsics:
                intrinsics = NetworkIntrinsics()
                intrinsics.task = "object detection"
            elif intrinsics.task != "object detection":
                raise VisionUnavailableError(
                    f"IMX500 model {self.model_path.name} is not an object-detection network "
                    f"(task: {intrinsics.task})."
                )
            if intrinsics.labels is None:
                intrinsics.labels = list(COCO_LABELS)
            intrinsics.update_with_defaults()
            labels = intrinsics.labels if intrinsics.labels is not None else list(COCO_LABELS)

            picam2 = Picamera2(imx.camera_num)
            config = picam2.create_preview_configuration(
                controls={"FrameRate": intrinsics.inference_rate},
                buffer_count=12,
            )
            picam2.start(config, show_preview=False)
            if intrinsics.preserve_aspect_ratio:
                imx.set_auto_aspect_ratio()
        except VisionUnavailableError:
            if picam2 is not None:
                try:
                    picam2.stop()
                    picam2.close()
                except Exception:
                    pass
            raise
        except Exception as exc:
            if picam2 is not None:
                try:
                    picam2.stop()
                    picam2.close()
                except Exception:
                    pass
            raise VisionUnavailableError(f"Could not start the IMX500 AI Camera: {exc}") from exc

        self._picam2 = picam2
        self._imx500 = imx
        self._intrinsics = intrinsics
        self._camera_model = "Sony IMX500 AI Camera"
        self._network_name = self.model_path.stem
        self._labels_count = len(labels)
        self._status = self._available_status()
        self._status_at = time.monotonic()

    def _parse_outputs_locked(
        self,
        outputs: Any,
        metadata: dict[str, Any],
        picam2: Any,
        imx: Any,
        intrinsics: Any,
    ) -> tuple[RawVisualDetection, ...]:
        boxes = np.asarray(outputs[0][0], dtype=np.float32)
        scores = np.asarray(outputs[1][0], dtype=np.float32).reshape(-1)
        classes = np.asarray(outputs[2][0], dtype=np.float32).reshape(-1)
        input_w, input_h = imx.get_input_size()
        if intrinsics.bbox_normalization:
            boxes = boxes / float(input_h)
        if intrinsics.bbox_order == "xy":
            boxes = boxes[:, [1, 0, 3, 2]]

        labels = list(intrinsics.labels) if intrinsics.labels is not None else list(COCO_LABELS)
        main_size = picam2.camera_configuration()["main"]["size"]
        out_w, out_h = float(main_size[0]), float(main_size[1])

        detections: list[RawVisualDetection] = []
        for box, score, category in zip(boxes, scores, classes):
            confidence = float(score)
            if not np.isfinite(confidence) or confidence < self.threshold:
                continue
            class_index = int(round(float(category)))
            if class_index < 0 or class_index >= len(labels):
                continue
            label = str(labels[class_index]).strip()
            if not label or label == "-":
                continue
            y0, x0, y1, x1 = (float(value) for value in box[:4])
            y0 = _clamp(y0)
            x0 = _clamp(x0)
            y1 = _clamp(y1)
            x1 = _clamp(x1)
            if x1 <= x0 or y1 <= y0:
                continue
            try:
                box_x, box_y, box_w, box_h = imx.convert_inference_coords(
                    (y0, x0, y1, x1), metadata, picam2, stream="main"
                )
            except Exception:
                continue
            bx = _clamp(box_x / out_w)
            by = _clamp(box_y / out_h)
            bw = _clamp(box_w / out_w, 0.0, 1.0 - bx)
            bh = _clamp(box_h / out_h, 0.0, 1.0 - by)
            if bw <= 0.002 or bh <= 0.002:
                continue
            detections.append(
                RawVisualDetection(
                    label=label,
                    confidence=_clamp(confidence),
                    bbox=(bx, by, bw, bh),
                )
            )

        detections.sort(key=lambda item: item.confidence, reverse=True)
        return tuple(detections[: self.max_detections])

    def _capture_locked(self) -> VisionCapture:
        if not self.enabled:
            raise VisionUnavailableError("AI camera vision is disabled (ACOUSTIC_VISION_ENABLED=0).")
        if self._picam2 is None:
            status = self._get_status_locked()
            if not status.get("available"):
                message = status.get("error") or "Sony IMX500 AI Camera is not available."
                if status.get("hint"):
                    message = f"{message} {status['hint']}"
                raise VisionUnavailableError(message)
        try:
            self._ensure_camera_locked()
        except VisionUnavailableError:
            raise
        except Exception as exc:
            raise VisionUnavailableError(f"Could not initialize the IMX500 AI Camera: {exc}") from exc

        picam2 = self._picam2
        imx = self._imx500
        intrinsics = self._intrinsics
        request = None
        outputs = None
        metadata: dict[str, Any] = {}
        image_bytes = b""
        width = 0
        height = 0
        detections: tuple[RawVisualDetection, ...] = ()
        try:
            for _ in range(40):
                request = picam2.capture_request()
                metadata = request.get_metadata()
                outputs = imx.get_outputs(metadata, add_batch=True)
                if outputs is not None and len(outputs) >= 3:
                    image = request.make_image("main")
                    try:
                        buffer = io.BytesIO()
                        image.save(buffer, format="JPEG", quality=88)
                        image_bytes = buffer.getvalue()
                        width, height = image.size
                    finally:
                        try:
                            image.close()
                        except Exception:
                            pass
                    detections = self._parse_outputs_locked(
                        outputs, metadata, picam2, imx, intrinsics
                    )
                    break
                request.release()
                request = None
                time.sleep(0.05)
        except VisionError:
            raise
        except Exception as exc:
            self._close_camera_locked()
            raise VisionCaptureError(f"AI camera capture failed: {exc}") from exc
        finally:
            if request is not None:
                try:
                    request.release()
                except Exception:
                    pass

        if not image_bytes or width <= 0 or height <= 0:
            raise VisionCaptureError(
                "The IMX500 did not return an image and detection tensors. "
                "Try scanning again; restart the service if the problem persists."
            )
        if outputs is None:
            raise VisionCaptureError(
                "The IMX500 returned no object-detection tensors. Try scanning again."
            )

        status = self._available_status()
        self._status = status
        self._status_at = time.monotonic()
        return VisionCapture(
            image_bytes=image_bytes,
            width=int(width),
            height=int(height),
            detections=detections,
            camera_model=self._camera_model or "Sony IMX500 AI Camera",
            network_name=self._network_name or self.model_path.stem,
            backend=VISION_BACKEND,
            model_label=_model_label_for(self.model_path),
            metadata={
                "network": self._network_name or self.model_path.stem,
                "labels_count": self._labels_count,
                "threshold": self.threshold,
                "input_size": list(imx.get_input_size()),
                "inference_rate": getattr(intrinsics, "inference_rate", None),
                "postprocess": getattr(intrinsics, "postprocess", None),
            },
        )

    def capture(self) -> VisionCapture:
        with self._lock:
            return self._capture_locked()

    def close(self) -> None:
        with self._lock:
            self._close_camera_locked()
            self._status = None
            self._status_at = 0.0
