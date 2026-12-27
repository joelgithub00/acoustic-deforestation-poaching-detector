from __future__ import annotations

import numpy as np
import pytest

from app.config import CATEGORIES, PROJECT_ROOT, CategorySpec
from app.detector import (
    DetectorError,
    DetectionEvent,
    build_detection_result,
    describe_alert,
    events_from_scores,
    frame_windows,
    load_class_names,
    validate_categories,
)

TOY_CLASSES = ["Gunshot, gunfire", "Chainsaw", "Speech", "Silence"]
TOY_CATEGORIES = (
    CategorySpec(
        key="gunshot",
        label="Blast",
        description="",
        severity="critical",
        classes=("Gunshot, gunfire",),
        event_threshold=0.25,
        alert_threshold=0.45,
        alerts_enabled=True,
        alert_title="Blast",
        alert_message="{start} {end}",
    ),
    CategorySpec(
        key="chainsaw",
        label="Saw",
        description="",
        severity="high",
        classes=("Chainsaw",),
        event_threshold=0.15,
        alert_threshold=0.35,
        alerts_enabled=True,
        alert_title="Saw",
        alert_message="{start} {end}",
    ),
    CategorySpec(
        key="human",
        label="Voices",
        description="",
        severity="low",
        classes=("Speech",),
        event_threshold=0.45,
        alert_threshold=0.80,
        alerts_enabled=False,
        alert_title="Voices",
        alert_message="{start} {end}",
    ),
)


def make_scores(frames: int = 8) -> np.ndarray:
    return np.zeros((frames, len(TOY_CLASSES)), dtype=np.float32)


def test_frame_windows_clip_to_duration():
    windows = frame_windows(5, 2.8)
    assert windows.shape == (5, 2)
    assert windows[0].tolist() == pytest.approx([0.0, 0.96])
    assert windows[-1].tolist() == pytest.approx([1.92, 2.8])


def test_frame_windows_ignore_frames_starting_after_audio():
    windows = frame_windows(3, 0.3)
    assert windows.shape == (1, 2)
    assert windows[0].tolist() == pytest.approx([0.0, 0.3])
    assert frame_windows(0, 1.0).shape == (0, 2)


def test_contiguous_frames_with_one_missing_frame_merge_into_one_event():
    scores = make_scores(8)
    scores[2, 0] = 0.50
    scores[3, 0] = 0.70
    scores[5, 0] = 0.30  # frame 4 is empty, but frame 5 touches frame 3's end

    events = events_from_scores(scores, 4.0, TOY_CLASSES, TOY_CATEGORIES)
    assert len(events) == 1
    event = events[0]
    assert event.category == "gunshot"
    assert event.category_label == "Blast"
    assert event.label == "Gunshot, gunfire"
    assert event.start_s == pytest.approx(0.96)
    assert event.end_s == pytest.approx(3.36)
    assert event.confidence == pytest.approx(0.70)
    assert event.severity == "critical"
    assert event.alert is True


def test_events_separated_by_more_than_gap_become_distinct_events():
    scores = make_scores(9)
    scores[1, 0] = 0.50
    scores[5, 0] = 0.30
    scores[6, 0] = 0.60

    events = events_from_scores(scores, 4.3, TOY_CLASSES, TOY_CATEGORIES)
    gunshots = [event for event in events if event.category == "gunshot"]
    assert len(gunshots) == 2
    assert (gunshots[0].start_s, gunshots[0].end_s) == pytest.approx((0.48, 1.44))
    assert gunshots[0].confidence == pytest.approx(0.50)
    assert (gunshots[1].start_s, gunshots[1].end_s) == pytest.approx((2.40, 3.84))
    assert gunshots[1].confidence == pytest.approx(0.60)


def test_below_alert_threshold_events_do_not_raise_alerts():
    scores = make_scores(6)
    scores[1, 0] = 0.30  # event but below 0.45 alert threshold
    events = events_from_scores(scores, 3.0, TOY_CLASSES, TOY_CATEGORIES)
    assert len(events) == 1
    assert events[0].alert is False

    result = build_detection_result(events)
    assert result.risk_level == "low"
    assert result.risk_score == pytest.approx(0.30)
    assert result.alert_count == 0


def test_human_category_never_raises_alert_even_with_high_score():
    scores = make_scores(4)
    scores[1, 2] = 0.95  # Speech, alerts_enabled=False
    events = events_from_scores(scores, 1.92, TOY_CLASSES, TOY_CATEGORIES)
    assert len(events) == 1
    assert events[0].category == "human"
    assert events[0].alert is False
    result = build_detection_result(events)
    assert result.risk_level == "low"
    assert result.alert_count == 0


def test_risk_level_follows_highest_severity_alert_not_weak_critical_event():
    scores = make_scores(8)
    scores[1, 0] = 0.30  # gunshot event below alert threshold
    scores[5, 1] = 0.50  # chainsaw alert
    events = events_from_scores(scores, 4.0, TOY_CLASSES, TOY_CATEGORIES)
    result = build_detection_result(events)
    assert result.alert_count == 1
    assert result.risk_level == "high"
    assert result.risk_score == pytest.approx(0.50)

    # A real critical alert outranks the chainsaw alert.
    scores[2, 0] = 0.90
    events = events_from_scores(scores, 4.0, TOY_CLASSES, TOY_CATEGORIES)
    result = build_detection_result(events)
    assert result.alert_count == 2
    assert result.risk_level == "critical"
    assert result.risk_score == pytest.approx(0.90)


def test_no_events_gives_none_risk_and_zero_score():
    scores = make_scores(5)
    scores[:, 3] = 1.0  # Silence
    events = events_from_scores(scores, 2.4, TOY_CLASSES, TOY_CATEGORIES)
    assert events == []
    result = build_detection_result(events)
    assert result.risk_level == "none"
    assert result.risk_score == 0.0
    assert result.alert_count == 0


def test_frames_starting_after_short_audio_are_ignored():
    scores = make_scores(3)
    scores[0, 0] = 0.05
    scores[2, 0] = 0.90  # frame 2 starts at 0.96 s, after the 0.3 s recording ends
    events = events_from_scores(scores, 0.3, TOY_CLASSES, TOY_CATEGORIES)
    assert events == []


def test_wrong_score_shape_raises():
    with pytest.raises(DetectorError):
        events_from_scores(np.zeros((3, 2), dtype=np.float32), 1.0, TOY_CLASSES, TOY_CATEGORIES)


def test_validate_categories_rejects_unknown_and_duplicate_classes():
    bad = (
        CategorySpec(
            key="bad",
            label="Bad",
            description="",
            severity="high",
            classes=("Not A Real Class",),
            event_threshold=0.1,
            alert_threshold=0.5,
            alerts_enabled=True,
            alert_title="",
            alert_message="",
        ),
    )
    with pytest.raises(DetectorError, match="unknown YAMNet class"):
        validate_categories(TOY_CLASSES, bad)

    duplicate_a = TOY_CATEGORIES[0]
    duplicate_b = CategorySpec(
        key="duplicate",
        label="Duplicate",
        description="",
        severity="low",
        classes=("Gunshot, gunfire",),
        event_threshold=0.1,
        alert_threshold=0.5,
        alerts_enabled=True,
        alert_title="",
        alert_message="",
    )
    with pytest.raises(DetectorError, match="assigned to both"):
        validate_categories(TOY_CLASSES, (duplicate_a, duplicate_b))


def test_configured_categories_reference_real_yamnet_classes():
    class_names = load_class_names(PROJECT_ROOT / "models" / "yamnet_class_map.csv")
    assert len(class_names) == 521
    validate_categories(class_names, CATEGORIES)
    assert {spec.key for spec in CATEGORIES} == {"gunshot", "chainsaw", "vehicle", "human"}


def test_describe_alert_formats_message():
    event = DetectionEvent(
        category="chainsaw",
        category_label="Chainsaw / sawing",
        label="Chainsaw",
        start_s=1.44,
        end_s=2.4,
        confidence=0.4177,
        severity="high",
        alert=True,
    )
    title, message = describe_alert(event)
    assert title == "Chainsaw activity detected"
    assert "1.4s to 2.4s" in message
    assert "Chainsaw" in message
    assert "42% confidence" in message


def test_describe_alert_rejects_unknown_category():
    event = DetectionEvent(
        category="unknown",
        category_label="?",
        label="?",
        start_s=0.0,
        end_s=1.0,
        confidence=0.9,
        severity="high",
        alert=True,
    )
    with pytest.raises(DetectorError):
        describe_alert(event)
