"""YAMNet inference and threat-event post-processing."""

from __future__ import annotations

import csv
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, Sequence

import numpy as np

from .config import (
    CATEGORIES,
    CATEGORY_BY_KEY,
    FRAME_HOP_S,
    FRAME_PATCH_S,
    MERGE_GAP_S,
    SEVERITY_ORDER,
    TARGET_SAMPLE_RATE,
    CategorySpec,
)

logger = logging.getLogger("acoustic_sentinel")


class DetectorError(RuntimeError):
    """Raised when the model cannot be loaded or inference fails."""


@dataclass
class DetectionEvent:
    category: str
    category_label: str
    label: str
    start_s: float
    end_s: float
    confidence: float
    severity: str
    alert: bool

    def to_dict(self, event_id: str | None = None) -> dict[str, Any]:
        data: dict[str, Any] = {
            "category": self.category,
            "category_label": self.category_label,
            "label": self.label,
            "start_s": self.start_s,
            "end_s": self.end_s,
            "confidence": self.confidence,
            "severity": self.severity,
            "alert": self.alert,
        }
        if event_id is not None:
            data = {"id": event_id, **data}
        return data


@dataclass
class DetectionResult:
    events: list[DetectionEvent] = field(default_factory=list)
    risk_level: str = "none"
    risk_score: float = 0.0
    alert_count: int = 0
    model_name: str = "YAMNet"


class Detector(Protocol):
    """Interface implemented by the real detector and test doubles."""

    model_name: str

    def info(self) -> dict[str, Any]: ...

    def analyze(self, waveform: np.ndarray, duration_s: float) -> DetectionResult: ...


def load_class_names(class_map_path: str | Path) -> list[str]:
    path = Path(class_map_path)
    if not path.is_file():
        raise DetectorError(
            f"YAMNet class map not found at {path}. Run `python scripts/download_model.py`."
        )
    try:
        with path.open("r", encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
    except OSError as exc:
        raise DetectorError(f"Could not read YAMNet class map: {exc}") from exc

    names: list[str] = []
    for expected_index, row in enumerate(rows):
        try:
            index = int(row["index"])
            name = str(row["display_name"]).strip()
        except (KeyError, TypeError, ValueError) as exc:
            raise DetectorError("YAMNet class map has an unexpected format.") from exc
        if index != expected_index or not name:
            raise DetectorError("YAMNet class map indices are invalid or out of order.")
        names.append(name)

    if len(names) != 521:
        raise DetectorError(f"Expected 521 YAMNet classes, found {len(names)}.")
    return names


def validate_categories(
    class_names: Sequence[str], categories: Sequence[CategorySpec] = CATEGORIES
) -> None:
    known = set(class_names)
    seen: dict[str, str] = {}
    for spec in categories:
        if spec.severity not in SEVERITY_ORDER:
            raise DetectorError(f"Category '{spec.key}' has invalid severity '{spec.severity}'.")
        if not spec.classes:
            raise DetectorError(f"Category '{spec.key}' has no YAMNet classes.")
        for class_name in spec.classes:
            if class_name not in known:
                raise DetectorError(
                    f"Category '{spec.key}' references unknown YAMNet class '{class_name}'."
                )
            if class_name in seen:
                raise DetectorError(
                    f"YAMNet class '{class_name}' is assigned to both '{seen[class_name]}' "
                    f"and '{spec.key}'."
                )
            seen[class_name] = spec.key


def frame_windows(
    n_frames: int,
    duration_s: float,
    patch_s: float = FRAME_PATCH_S,
    hop_s: float = FRAME_HOP_S,
) -> np.ndarray:
    """Return [start, end] seconds for YAMNet frames, clipped to the audio duration."""
    if n_frames <= 0 or duration_s <= 0:
        return np.empty((0, 2), dtype=np.float64)
    starts = np.arange(n_frames, dtype=np.float64) * hop_s
    starts = starts[starts < duration_s]
    ends = np.minimum(starts + patch_s, duration_s)
    if starts.size == 0:
        return np.empty((0, 2), dtype=np.float64)
    return np.stack([starts, ends], axis=1)


def events_from_scores(
    scores: np.ndarray,
    duration_s: float,
    class_names: Sequence[str],
    categories: Sequence[CategorySpec] = CATEGORIES,
    merge_gap_s: float = MERGE_GAP_S,
) -> list[DetectionEvent]:
    """Convert per-frame YAMNet scores to merged, category-level detection events.

    For each category and frame the highest-scoring class in that category is used.
    Active frames (score >= category event threshold) are merged into events while
    the gap between their time windows is at most ``merge_gap_s``. A category can
    produce an alert when its event confidence reaches the category alert threshold.
    """
    score_matrix = np.asarray(scores, dtype=np.float32)
    if score_matrix.ndim != 2 or score_matrix.shape[1] != len(class_names):
        raise DetectorError(
            f"Unexpected YAMNet score shape {score_matrix.shape}; expected (*, {len(class_names)})."
        )
    if duration_s <= 0 or score_matrix.shape[0] == 0:
        return []

    # Frames whose window starts after the recording ends are not meaningful.
    n_valid = int(np.sum(np.arange(score_matrix.shape[0], dtype=np.float64) * FRAME_HOP_S < duration_s))
    score_matrix = score_matrix[:n_valid]
    windows = frame_windows(n_valid, float(duration_s))
    if n_valid == 0 or windows.shape[0] == 0:
        return []

    class_index = {name: index for index, name in enumerate(class_names)}
    frame_numbers = np.arange(n_valid)
    events: list[DetectionEvent] = []

    for spec in categories:
        try:
            column_indices = np.array([class_index[name] for name in spec.classes], dtype=np.int64)
        except KeyError as exc:
            raise DetectorError(f"Unknown YAMNet class in category '{spec.key}': {exc}") from exc

        subset = score_matrix[:, column_indices]
        local_best = np.argmax(subset, axis=1)
        confidence = subset[frame_numbers, local_best]
        active_frames = np.flatnonzero(confidence >= spec.event_threshold)
        if active_frames.size == 0:
            continue

        runs: list[dict[str, Any]] = []
        for frame in active_frames:
            start_s = float(windows[frame, 0])
            end_s = float(windows[frame, 1])
            if runs and start_s - runs[-1]["end_s"] <= merge_gap_s + 1e-9:
                runs[-1]["frames"].append(int(frame))
                runs[-1]["end_s"] = max(runs[-1]["end_s"], end_s)
            else:
                runs.append({"frames": [int(frame)], "start_s": start_s, "end_s": end_s})

        for run in runs:
            run_frames = run["frames"]
            best_frame = max(run_frames, key=lambda frame: float(confidence[frame]))
            event_confidence = round(float(confidence[best_frame]), 4)
            label = spec.classes[int(local_best[best_frame])]
            events.append(
                DetectionEvent(
                    category=spec.key,
                    category_label=spec.label,
                    label=label,
                    start_s=round(float(run["start_s"]), 2),
                    end_s=round(float(run["end_s"]), 2),
                    confidence=event_confidence,
                    severity=spec.severity,
                    alert=bool(spec.alerts_enabled and event_confidence >= spec.alert_threshold),
                )
            )

    events.sort(key=lambda event: (event.start_s, -SEVERITY_ORDER.get(event.severity, 0), event.category))
    return events


def build_detection_result(events: Sequence[DetectionEvent], model_name: str = "YAMNet") -> DetectionResult:
    """Summarize events into an overall risk level, score, and alert count."""
    event_list = list(events)
    alerts = [event for event in event_list if event.alert]
    if alerts:
        risk_level = max(alerts, key=lambda event: SEVERITY_ORDER.get(event.severity, 0)).severity
        risk_score = max(event.confidence for event in alerts)
    elif event_list:
        risk_level = "low"
        risk_score = max(event.confidence for event in event_list)
    else:
        risk_level = "none"
        risk_score = 0.0

    return DetectionResult(
        events=event_list,
        risk_level=risk_level,
        risk_score=round(float(risk_score), 4),
        alert_count=len(alerts),
        model_name=model_name,
    )


class YamnetDetector:
    """YAMNet AudioSet tagger running locally through ONNX Runtime."""

    model_name = "YAMNet (ONNX)"

    def __init__(
        self,
        model_path: str | Path,
        class_map_path: str | Path,
        categories: Sequence[CategorySpec] = CATEGORIES,
        inference_threads: int = 2,
    ) -> None:
        model_file = Path(model_path)
        if not model_file.is_file():
            raise DetectorError(
                f"YAMNet model not found at {model_file}. Run `python scripts/download_model.py`."
            )

        self.class_names = load_class_names(class_map_path)
        validate_categories(self.class_names, categories)
        self.categories = tuple(categories)

        try:
            import onnxruntime as ort
        except ImportError as exc:
            raise DetectorError(
                "onnxruntime is not installed. Run `pip install -r requirements.txt`."
            ) from exc

        try:
            options = ort.SessionOptions()
            options.intra_op_num_threads = max(1, int(inference_threads))
            options.inter_op_num_threads = 1
            options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            self._session = ort.InferenceSession(
                str(model_file), sess_options=options, providers=["CPUExecutionProvider"]
            )
        except Exception as exc:
            raise DetectorError(f"Could not load YAMNet ONNX model: {exc}") from exc

        inputs = self._session.get_inputs()
        outputs = self._session.get_outputs()
        if not inputs or not outputs:
            raise DetectorError("YAMNet ONNX model has an unexpected signature.")
        self._input_name = inputs[0].name
        self._output_name = outputs[0].name
        logger.info("Loaded YAMNet ONNX model from %s", model_file)

    def info(self) -> dict[str, Any]:
        return {
            "name": "YAMNet",
            "backend": "ONNX Runtime (CPU)",
            "model": "Google YAMNet, AudioSet 521 classes",
            "sample_rate_hz": TARGET_SAMPLE_RATE,
            "frame_patch_s": FRAME_PATCH_S,
            "frame_hop_s": FRAME_HOP_S,
            "categories": [spec.key for spec in self.categories],
        }

    def score(self, waveform: np.ndarray) -> np.ndarray:
        """Run YAMNet and return per-frame class probabilities [frames, 521]."""
        samples = np.asarray(waveform, dtype=np.float32).reshape(-1)
        if samples.size == 0:
            raise DetectorError("Cannot analyze an empty waveform.")
        # YAMNet expects at least one full 0.96 s analysis patch.
        minimum_samples = int(round(FRAME_PATCH_S * TARGET_SAMPLE_RATE))
        if samples.size < minimum_samples:
            samples = np.pad(samples, (0, minimum_samples - samples.size))
        try:
            outputs = self._session.run([self._output_name], {self._input_name: samples})
        except Exception as exc:
            raise DetectorError(f"YAMNet inference failed: {exc}") from exc
        scores = np.asarray(outputs[0], dtype=np.float32)
        if scores.ndim != 2 or scores.shape[1] != len(self.class_names):
            raise DetectorError(f"YAMNet returned an unexpected score shape: {scores.shape}.")
        return scores

    def analyze(self, waveform: np.ndarray, duration_s: float) -> DetectionResult:
        if duration_s <= 0:
            raise DetectorError("Cannot analyze audio with zero duration.")
        scores = self.score(waveform)
        events = events_from_scores(scores, float(duration_s), self.class_names, self.categories)
        return build_detection_result(events, model_name=self.model_name)


def describe_alert(event: DetectionEvent) -> tuple[str, str]:
    """Return the alert title and human-readable message for an alerting event."""
    try:
        spec = CATEGORY_BY_KEY[event.category]
    except KeyError as exc:
        raise DetectorError(f"Unknown event category '{event.category}'.") from exc
    message = spec.alert_message.format(
        start=event.start_s,
        end=event.end_s,
        label=event.label,
        confidence=event.confidence,
    )
    return spec.alert_title, message
