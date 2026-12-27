from __future__ import annotations

from dataclasses import replace

from fastapi.testclient import TestClient

from app.main import create_app
from app.storage import Storage

EXPECTED_CATEGORIES = {"gunshot", "chainsaw", "vehicle", "human"}


def upload_audio(client, wav_factory, filename="patrol.wav", site="Reserve sector 7", **wav_kwargs):
    wav_kwargs.setdefault("duration_s", 1.0)
    data = wav_factory(**wav_kwargs)
    return client.post(
        "/api/analyses",
        files={"file": (filename, data, "audio/wav")},
        data={"site": site},
    )


def test_health_reports_ready_model_and_limits(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["model_available"] is True
    assert payload["model_error"] is None
    assert payload["model_info"]["name"] == "FakeYAMNet"
    assert {category["key"] for category in payload["categories"]} == EXPECTED_CATEGORIES
    assert payload["limits"]["max_upload_mb"] == 1
    assert payload["limits"]["max_duration_s"] == 30.0
    assert ".wav" in payload["limits"]["supported_extensions"]
    assert len(payload["demo_clips"]) == 4
    gunshot = next(category for category in payload["categories"] if category["key"] == "gunshot")
    assert gunshot["severity"] == "critical"
    assert gunshot["alerts_enabled"] is True
    assert "Gunshot, gunfire" in gunshot["classes"]


def test_index_and_static_assets_are_served(client):
    page = client.get("/")
    assert page.status_code == 200
    assert "Acoustic Sentinel" in page.text
    assert "text/html" in page.headers["content-type"]
    script = client.get("/static/app.js")
    assert script.status_code == 200
    assert "use strict" in script.text
    assert client.get("/demo/gunshot_incident.wav").status_code == 200


def test_create_analysis_returns_result_persists_and_serves_audio(client, settings, wav_factory):
    response = upload_audio(client, wav_factory, filename="dawn patrol.WAV", site="  Reserve   sector 7  ")
    assert response.status_code == 201
    payload = response.json()

    assert payload["filename"] == "dawn patrol.WAV"
    assert payload["site"] == "Reserve sector 7"
    assert payload["duration_s"] == 1.0
    assert payload["sample_rate_hz"] == 16000
    assert payload["channels"] == 1
    assert payload["risk_level"] == "high"
    assert payload["risk_label"] == "High-priority signature detected"
    assert payload["risk_score"] == 0.62
    assert payload["alert_count"] == 1
    assert payload["event_count"] == 2
    assert payload["model_info"]["name"] == "FakeYAMNet"
    assert len(payload["waveform"]) == 160
    assert payload["events"][0] == {
        "id": f"{payload['id']}-e01",
        "category": "chainsaw",
        "category_label": "Chainsaw / sawing",
        "label": "Chainsaw",
        "start_s": 0.0,
        "end_s": 1.0,
        "confidence": 0.62,
        "severity": "high",
        "alert": True,
    }
    assert payload["events"][1]["category"] == "human"
    assert payload["events"][1]["alert"] is False

    assert len(payload["alerts"]) == 1
    alert = payload["alerts"][0]
    assert alert["id"] == f"{payload['id']}-a01"
    assert alert["analysis_id"] == payload["id"]
    assert alert["status"] == "unacknowledged"
    assert alert["severity"] == "high"
    assert alert["title"] == "Chainsaw activity detected"
    assert "Chainsaw" in alert["message"]
    assert alert["acknowledged_at"] is None

    saved = Storage(settings.db_path).get_analysis(payload["id"])
    assert saved is not None
    assert len(saved["alerts"]) == 1
    assert saved["stored_filename"] == f"{payload['id']}.wav"
    assert (settings.upload_dir / saved["stored_filename"]).is_file()

    detail = client.get(f"/api/analyses/{payload['id']}")
    assert detail.status_code == 200
    assert detail.json()["id"] == payload["id"]
    assert detail.json()["alerts"][0]["id"] == alert["id"]

    audio = client.get(f"/api/analyses/{payload['id']}/audio")
    assert audio.status_code == 200
    assert audio.headers["content-type"] == "audio/wav"
    assert audio.content.startswith(b"RIFF")


def test_alerts_can_be_listed_filtered_acknowledged_and_reopened(client, wav_factory):
    first = upload_audio(client, wav_factory, filename="first.wav").json()
    second = upload_audio(client, wav_factory, filename="second.wav").json()

    all_alerts = client.get("/api/alerts").json()
    assert len(all_alerts) == 2
    assert {alert["analysis_id"] for alert in all_alerts} == {first["id"], second["id"]}
    assert all(alert["filename"] for alert in all_alerts)
    assert all(alert["site"] for alert in all_alerts)

    alert_id = first["alerts"][0]["id"]
    patched = client.patch(f"/api/alerts/{alert_id}", json={"status": "acknowledged"})
    assert patched.status_code == 200
    body = patched.json()
    assert body["status"] == "acknowledged"
    assert body["acknowledged_at"] is not None
    first_ack_time = body["acknowledged_at"]

    open_alerts = client.get("/api/alerts", params={"status": "unacknowledged"}).json()
    assert [alert["analysis_id"] for alert in open_alerts] == [second["id"]]

    acknowledged = client.get("/api/alerts", params={"status": "acknowledged"}).json()
    assert [alert["analysis_id"] for alert in acknowledged] == [first["id"]]

    # Acknowledging again keeps the original timestamp.
    again = client.patch(f"/api/alerts/{alert_id}", json={"status": "acknowledged"}).json()
    assert again["acknowledged_at"] == first_ack_time

    reopened = client.patch(f"/api/alerts/{alert_id}", json={"status": "unacknowledged"})
    assert reopened.status_code == 200
    assert reopened.json()["status"] == "unacknowledged"
    assert reopened.json()["acknowledged_at"] is None
    assert len(client.get("/api/alerts", params={"status": "unacknowledged"}).json()) == 2


def test_stats_and_analysis_listing_reflect_activity(client, wav_factory):
    empty = client.get("/api/stats").json()
    assert empty == {"analyses": 0, "alerts": 0, "open_alerts": 0, "critical_alerts": 0, "events": 0}

    first = upload_audio(client, wav_factory, filename="first.wav").json()
    second = upload_audio(client, wav_factory, filename="second.wav").json()

    stats = client.get("/api/stats").json()
    assert stats == {"analyses": 2, "alerts": 2, "open_alerts": 2, "critical_alerts": 0, "events": 4}

    client.patch(f"/api/alerts/{first['alerts'][0]['id']}", json={"status": "acknowledged"})
    stats = client.get("/api/stats").json()
    assert stats["open_alerts"] == 1

    listed = client.get("/api/analyses", params={"limit": 10}).json()
    assert [item["id"] for item in listed] == [second["id"], first["id"]]
    assert listed[0]["risk_label"] == "High-priority signature detected"
    assert listed[0]["alerts"] == []
    limited = client.get("/api/analyses", params={"limit": 1}).json()
    assert [item["id"] for item in limited] == [second["id"]]


def test_missing_entities_return_404_and_bad_parameters_are_rejected(client):
    assert client.get("/api/analyses/does-not-exist").status_code == 404
    assert client.get("/api/analyses/does-not-exist/audio").status_code == 404
    assert client.patch("/api/alerts/does-not-exist", json={"status": "acknowledged"}).status_code == 404
    assert client.get("/api/alerts", params={"status": "closed"}).status_code == 422
    assert client.patch("/api/alerts/does-not-exist", json={"status": "closed"}).status_code == 422
    assert client.get("/api/analyses", params={"limit": 0}).status_code == 422
    assert client.get("/api/analyses", params={"limit": 101}).status_code == 422


def test_upload_validation_errors(client, wav_factory, settings):
    bad_extension = client.post(
        "/api/analyses", files={"file": ("notes.txt", b"hello", "text/plain")}
    )
    assert bad_extension.status_code == 400
    assert "Unsupported file type" in bad_extension.json()["detail"]

    empty = client.post("/api/analyses", files={"file": ("empty.wav", b"", "audio/wav")})
    assert empty.status_code == 400
    assert "empty" in empty.json()["detail"].lower()

    oversized = client.post(
        "/api/analyses",
        files={"file": ("huge.wav", b"0" * (settings.max_upload_bytes + 1), "audio/wav")},
    )
    assert oversized.status_code == 413
    assert "too large" in oversized.json()["detail"].lower()

    corrupt = client.post(
        "/api/analyses", files={"file": ("corrupt.wav", b"not audio at all", "audio/wav")}
    )
    assert corrupt.status_code == 400
    assert "decode" in corrupt.json()["detail"].lower()

    too_long = upload_audio(client, wav_factory, filename="long.wav", duration_s=31.5, sample_rate=8000)
    assert too_long.status_code == 400
    assert "limit" in too_long.json()["detail"].lower()

    # Rejected uploads should not leave stored files or records behind.
    assert list(settings.upload_dir.glob("*")) == []
    assert client.get("/api/stats").json()["analyses"] == 0


def test_filename_and_site_are_sanitized(client, wav_factory):
    response = upload_audio(
        client,
        wav_factory,
        filename="..\\..\\evil<script>.wav",
        site="   \n\t  ",
    )
    assert response.status_code == 201
    payload = response.json()
    assert payload["filename"] == "evilscript.wav"
    assert payload["site"] == "Unassigned site"

    long_site = "X" * 120
    second = upload_audio(client, wav_factory, filename="a" * 150 + ".wav", site=long_site).json()
    assert len(second["site"]) == 80
    assert len(second["filename"]) <= 84
    assert second["filename"].endswith(".wav")


def test_upload_uses_duration_from_decoded_audio(client, wav_factory):
    response = upload_audio(client, wav_factory, filename="stereo44k.wav", duration_s=1.0, sample_rate=44100, channels=2)
    assert response.status_code == 201
    payload = response.json()
    assert payload["sample_rate_hz"] == 44100
    assert payload["channels"] == 2
    assert payload["duration_s"] == 1.0
    assert payload["events"][0]["end_s"] <= payload["duration_s"]


def test_missing_model_degrades_health_and_blocks_analysis(settings, tmp_path, wav_factory):
    broken_settings = replace(settings, model_path=tmp_path / "missing.onnx")
    app = create_app(settings=broken_settings, detector=None)
    with TestClient(app) as degraded_client:
        health = degraded_client.get("/api/health")
        assert health.status_code == 200
        payload = health.json()
        assert payload["status"] == "degraded"
        assert payload["model_available"] is False
        assert "not found" in payload["model_error"]

        blocked = degraded_client.post(
            "/api/analyses",
            files={"file": ("patrol.wav", wav_factory(), "audio/wav")},
        )
        assert blocked.status_code == 503
        assert "not loaded" in blocked.json()["detail"]
        assert degraded_client.get("/api/stats").json()["analyses"] == 0
