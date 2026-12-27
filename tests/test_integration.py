"""Integration tests against the real YAMNet ONNX model and demo recordings.

These tests are skipped automatically when the model files have not been downloaded.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.audio import load_audio
from app.config import PROJECT_ROOT, Settings
from app.detector import YamnetDetector
from app.main import create_app

DEMO_DIR = PROJECT_ROOT / "app" / "static" / "demo"
MODEL_PATH = PROJECT_ROOT / "models" / "yamnet.onnx"
CLASS_MAP_PATH = PROJECT_ROOT / "models" / "yamnet_class_map.csv"

pytestmark = pytest.mark.skipif(
    not (MODEL_PATH.is_file() and CLASS_MAP_PATH.is_file()),
    reason="YAMNet model files are not present; run scripts/download_model.py",
)


@pytest.fixture(scope="module")
def real_detector():
    return YamnetDetector(MODEL_PATH, CLASS_MAP_PATH, inference_threads=1)


def analyze_demo(detector, filename: str):
    decoded = load_audio(DEMO_DIR / filename)
    return detector.analyze(decoded.samples, decoded.duration_s)


def test_chainsaw_demo_raises_high_priority_chainsaw_alerts(real_detector):
    result = analyze_demo(real_detector, "chainsaw_sector.wav")
    assert result.risk_level == "high"
    chainsaw_alerts = [event for event in result.events if event.category == "chainsaw" and event.alert]
    assert len(chainsaw_alerts) == 2
    assert all(event.label == "Chainsaw" for event in chainsaw_alerts)
    assert all(event.confidence >= 0.28 for event in chainsaw_alerts)
    assert max(event.confidence for event in chainsaw_alerts) == pytest.approx(0.4177, abs=0.02)
    # The same clip also contains an engine-like signature, which is reported at medium severity.
    vehicle_alerts = [event for event in result.events if event.category == "vehicle" and event.alert]
    assert len(vehicle_alerts) == 1
    assert all(event.severity in {"high", "medium"} for event in result.events)


def test_gunshot_demo_raises_critical_alert(real_detector):
    result = analyze_demo(real_detector, "gunshot_incident.wav")
    assert result.risk_level == "critical"
    assert result.alert_count == 1
    alert = result.events[0]
    assert alert.category == "gunshot"
    assert alert.severity == "critical"
    assert alert.alert is True
    assert alert.label in {"Explosion", "Fireworks", "Gunshot, gunfire", "Machine gun", "Artillery fire", "Firecracker", "Cap gun"}
    assert alert.confidence >= 0.45
    assert alert.start_s < 0.6 and alert.end_s > 1.9


def test_vehicle_demo_raises_medium_alert(real_detector):
    result = analyze_demo(real_detector, "engine_vehicle.wav")
    assert result.risk_level == "medium"
    assert result.alert_count == 1
    assert result.events[0].category == "vehicle"
    assert result.events[0].label == "Vehicle"
    assert result.events[0].severity == "medium"
    assert result.events[0].alert is True
    assert result.events[0].confidence >= 0.55


def test_forest_ambience_demo_raises_no_alerts(real_detector):
    result = analyze_demo(real_detector, "forest_ambience.wav")
    assert result.events == []
    assert result.risk_level == "none"
    assert result.alert_count == 0
    assert result.risk_score == 0.0


def test_end_to_end_http_analysis_with_real_model(settings):
    app = create_app(settings=settings, detector=None)
    with TestClient(app) as client:
        health = client.get("/api/health").json()
        assert health["model_available"] is True
        assert health["model_info"]["name"] == "YAMNet"

        with (DEMO_DIR / "gunshot_incident.wav").open("rb") as handle:
            response = client.post(
                "/api/analyses",
                files={"file": ("gunshot_incident.wav", handle, "audio/wav")},
                data={"site": "Demo - Patrol sector 4"},
            )
        assert response.status_code == 201
        payload = response.json()
        assert payload["risk_level"] == "critical"
        assert payload["risk_label"] == "Critical signature detected"
        assert payload["alert_count"] == 1
        assert len(payload["waveform"]) == 160
        assert payload["alerts"][0]["title"] == "Possible gunshot or explosive"
        assert payload["alerts"][0]["status"] == "unacknowledged"
        assert payload["duration_s"] == pytest.approx(2.8, abs=0.01)

        stats = client.get("/api/stats").json()
        assert stats == {"analyses": 1, "alerts": 1, "open_alerts": 1, "critical_alerts": 1, "events": 1}

        audio = client.get(f"/api/analyses/{payload['id']}/audio")
        assert audio.status_code == 200
        assert audio.headers["content-type"] == "audio/wav"
        assert len(audio.content) > 200_000
