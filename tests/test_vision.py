from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import create_app
from app.vision import (
    COCO_LABELS,
    VISION_CATEGORIES,
    RawVisualDetection,
    VisionCapture,
    VisionUnavailableError,
    analyze_visual_detections,
)

JPEG_BYTES = b"\xff\xd8\xff\xe0fake-imx500-snapshot\xff\xd9"


class FakeVisionProvider:
    """Deterministic IMX500 double used to test the API without hardware."""

    def __init__(self, *, available: bool = True, detections=None, error: str = "No camera connected"):
        self.available = available
        self.detections = tuple(
            detections
            if detections is not None
            else (
                RawVisualDetection("person", 0.82, (0.1, 0.2, 0.3, 0.5)),
                RawVisualDetection("car", 0.61, (0.5, 0.45, 0.35, 0.25)),
                RawVisualDetection("dog", 0.7, (0.05, 0.7, 0.2, 0.2)),
            )
        )
        self.error = error
        self.capture_calls = 0
        self.closed = False

    def status(self, *, refresh: bool = False):
        base = {
            "backend": "Sony IMX500 on-camera NPU",
            "camera_model": None,
            "camera_id": None,
            "network_name": None,
            "model_label": "SSD MobileNetV2 FPNLite 320x320 (COCO)",
            "model_path": "/usr/share/imx500-models/fake.rpk",
            "labels_count": len(COCO_LABELS),
            "threshold": 0.5,
            "error": None,
            "hint": None,
            "categories": [spec.public_dict() for spec in VISION_CATEGORIES],
        }
        if not self.available:
            base.update({"available": False, "error": self.error, "hint": "Connect the camera and reboot."})
            return base
        base.update(
            {
                "available": True,
                "camera_model": "Sony IMX500 AI Camera",
                "network_name": "imx500_network_ssd_mobilenetv2_fpnlite_320x320_pp",
            }
        )
        return base

    def capture(self):
        if not self.available:
            raise VisionUnavailableError(self.error)
        self.capture_calls += 1
        return VisionCapture(
            image_bytes=JPEG_BYTES,
            width=640,
            height=480,
            detections=self.detections,
            camera_model="Sony IMX500 AI Camera",
            network_name="imx500_network_ssd_mobilenetv2_fpnlite_320x320_pp",
            backend="Sony IMX500 on-camera NPU",
            model_label="SSD MobileNetV2 FPNLite 320x320 (COCO)",
            metadata={"labels_count": len(COCO_LABELS), "inference_rate": 15},
        )

    def close(self):
        self.closed = True


def test_analyze_visual_detections_groups_alerts_and_risk():
    result = analyze_visual_detections(
        [
            RawVisualDetection("person", 0.82, (0.1, 0.2, 0.3, 0.5)),
            RawVisualDetection("person", 0.58, (0.4, 0.2, 0.2, 0.5)),
            RawVisualDetection("car", 0.61, (0.5, 0.45, 0.35, 0.25)),
            RawVisualDetection("dog", 0.90, (0.05, 0.7, 0.2, 0.2)),
            RawVisualDetection("chair", 0.51, (0.7, 0.7, 0.2, 0.2)),
            RawVisualDetection("person", 0.40, (0.8, 0.8, 0.1, 0.1)),
            RawVisualDetection("-", 0.99, (0.1, 0.1, 0.1, 0.1)),
        ],
        observation_id="obs001",
        created_at="2026-12-30T12:00:00Z",
    )

    assert result["risk_level"] == "high"
    assert result["risk_score"] == 0.82
    assert len(result["detections"]) == 6
    assert all(detection["label"] != "-" for detection in result["detections"])

    alerts = result["alerts"]
    assert [alert["category"] for alert in alerts] == ["person", "vehicle"]
    person_alert, vehicle_alert = alerts
    assert person_alert["id"] == "obs001-v01"
    assert person_alert["source"] == "vision"
    assert person_alert["analysis_id"] is None
    assert person_alert["observation_id"] == "obs001"
    assert person_alert["severity"] == "high"
    assert person_alert["confidence"] == 0.82
    assert "2 people" in person_alert["message"]
    assert "82%" in person_alert["message"]
    assert vehicle_alert["id"] == "obs001-v02"
    assert vehicle_alert["severity"] == "medium"
    assert vehicle_alert["confidence"] == 0.61
    assert "1 vehicle" in vehicle_alert["message"]

    dog = next(detection for detection in result["detections"] if detection["label"] == "dog")
    assert dog["category"] == "animal"
    assert dog["alert"] is False
    chair = next(detection for detection in result["detections"] if detection["label"] == "chair")
    assert chair["category"] == "object"
    assert chair["alert"] is False


def test_analyze_visual_detections_context_only_and_empty():
    context = analyze_visual_detections(
        [
            RawVisualDetection("elephant", 0.88, (0.1, 0.1, 0.5, 0.5)),
            RawVisualDetection("backpack", 0.62, (0.6, 0.6, 0.2, 0.2)),
        ],
        observation_id="obs002",
        created_at="2026-12-30T12:00:01Z",
    )
    assert context["alerts"] == []
    assert context["risk_level"] == "low"
    assert context["risk_score"] == 0.88

    empty = analyze_visual_detections([], observation_id="obs003", created_at="2026-12-30T12:00:02Z")
    assert empty["detections"] == []
    assert empty["alerts"] == []
    assert empty["risk_level"] == "none"
    assert empty["risk_score"] == 0.0


def test_vision_capture_api_persists_snapshot_and_unified_alert(settings, fake_detector):
    provider = FakeVisionProvider()
    app = create_app(settings=settings, detector=fake_detector, vision_provider=provider)
    with TestClient(app) as client:
        health = client.get("/api/health").json()
        assert health["status"] == "ok"
        assert health["vision"]["available"] is True
        assert health["vision"]["camera_model"] == "Sony IMX500 AI Camera"
        assert {category["key"] for category in health["vision"]["categories"]} >= {
            "person",
            "vehicle",
            "animal",
            "equipment",
            "object",
        }

        status = client.get("/api/vision/status").json()
        assert status["available"] is True
        assert status["network_name"].startswith("imx500_network_")

        response = client.post("/api/vision/capture", data={"site": "  Tambopata Trail 3  "})
        assert response.status_code == 201
        observation = response.json()
        assert observation["site"] == "Tambopata Trail 3"
        assert observation["camera_model"] == "Sony IMX500 AI Camera"
        assert observation["width"] == 640
        assert observation["height"] == 480
        assert observation["risk_level"] == "high"
        assert observation["risk_score"] == 0.82
        assert observation["detection_count"] == 3
        assert observation["alert_count"] == 2
        assert observation["model_info"]["backend"] == "Sony IMX500 on-camera NPU"
        assert observation["model_info"]["threshold"] == 0.5
        assert observation["alerts"][0]["source"] == "vision"
        assert observation["alerts"][0]["observation_id"] == observation["id"]
        assert observation["image_url"] == f"/api/vision/observations/{observation['id']}/image"
        assert provider.capture_calls == 1

        # The snapshot stored on disk is served by the image route.
        image = client.get(observation["image_url"])
        assert image.status_code == 200
        assert image.headers["content-type"] == "image/jpeg"
        assert image.content == JPEG_BYTES
        assert len(list(settings.vision_dir.glob("*.jpg"))) == 1

        listed = client.get("/api/vision/observations").json()
        assert [item["id"] for item in listed] == [observation["id"]]
        detail = client.get(f"/api/vision/observations/{observation['id']}").json()
        assert detail["detections"][0]["label"] == "person"
        assert detail["detections"][0]["bbox"] == {"x": 0.1, "y": 0.2, "w": 0.3, "h": 0.5}

        # Visual alerts join the unified alert feed and can be acknowledged.
        alerts = client.get("/api/alerts?status=unacknowledged").json()
        assert [alert["source"] for alert in alerts] == ["vision", "vision"]
        assert {alert["filename"] for alert in alerts} == {"IMX500 snapshot"}
        assert client.get("/api/alerts?source=vision").json()
        assert client.get("/api/alerts?source=audio").json() == []

        alert_id = observation["alerts"][0]["id"]
        patched = client.patch(f"/api/alerts/{alert_id}", json={"status": "acknowledged"})
        assert patched.status_code == 200
        assert patched.json()["status"] == "acknowledged"
        assert patched.json()["source"] == "vision"
        assert patched.json()["acknowledged_at"] is not None

        open_alerts = client.get("/api/alerts?status=unacknowledged").json()
        assert [alert["id"] for alert in open_alerts] == [observation["alerts"][1]["id"]]

        stats = client.get("/api/stats").json()
        assert stats == {
            "analyses": 0,
            "alerts": 2,
            "open_alerts": 1,
            "critical_alerts": 0,
            "events": 3,
        }

    assert provider.closed is True


def test_vision_unavailable_capture_returns_503(settings, fake_detector):
    provider = FakeVisionProvider(available=False, error="No IMX500 camera detected")
    app = create_app(settings=settings, detector=fake_detector, vision_provider=provider)
    with TestClient(app) as client:
        health = client.get("/api/health").json()
        assert health["status"] == "ok"
        assert health["vision"]["available"] is False
        assert "No IMX500 camera detected" in health["vision"]["error"]
        assert health["vision"]["hint"]

        response = client.post("/api/vision/capture", data={"site": "Sector 1"})
        assert response.status_code == 503
        assert "No IMX500 camera detected" in response.json()["detail"]
        assert client.get("/api/vision/observations").json() == []
        assert list(settings.vision_dir.glob("*.jpg")) == []


def test_vision_observation_missing_returns_404(settings, fake_detector):
    provider = FakeVisionProvider()
    app = create_app(settings=settings, detector=fake_detector, vision_provider=provider)
    with TestClient(app) as client:
        assert client.get("/api/vision/observations/nope").status_code == 404
        assert client.get("/api/vision/observations/nope/image").status_code == 404
        assert client.patch("/api/alerts/nope", json={"status": "acknowledged"}).status_code == 404
