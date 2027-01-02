from __future__ import annotations

import sqlite3

from app.field import DEFAULT_FIELD_SITE, normalize_field_gps

GPS_FIX = {
    "fix": True,
    "latitude": 12.345678,
    "longitude": -67.890123,
    "altitude_m": 120.5,
    "speed_kmh": 4.2,
    "course_deg": 180.0,
    "satellites": 9,
    "hdop": 0.9,
    "age_ms": 850,
}


def telemetry(**overrides):
    payload = {
        "device_id": "esp8266-test01",
        "site": "North ridge",
        "firmware_version": "1.0.0-test",
        "ip": "192.168.1.77",
        "rssi_dbm": -55,
        "uptime_ms": 12000,
        "free_heap": 30120,
        "sound_raw": 120,
        "sound_percent": 12.0,
        "threshold_percent": 30.0,
        "sound_detected": False,
        "buzzer_on": False,
        "gps": GPS_FIX,
    }
    payload.update(overrides)
    return payload


def field_event(**overrides):
    payload = telemetry(
        sound_raw=760,
        sound_percent=74.3,
        peak_raw=820,
        duration_ms=120,
        sound_detected=True,
        kind="sound_threshold",
    )
    payload.update(overrides)
    return payload


def test_normalize_field_gps_drops_coordinates_without_fix():
    normalized = normalize_field_gps(
        {"fix": False, "latitude": 10.0, "longitude": 20.0, "satellites": 4, "hdop": 1.2}
    )
    assert normalized["fix"] is False
    assert normalized["latitude"] is None
    assert normalized["longitude"] is None
    assert normalized["satellites"] == 4
    assert normalized["hdop"] == 1.2


def test_normalize_field_gps_rejects_out_of_range_coordinates():
    normalized = normalize_field_gps(
        {"fix": True, "latitude": 91.0, "longitude": 20.0, "satellites": 7}
    )
    assert normalized["fix"] is False
    assert normalized["latitude"] is None


def test_normalize_field_gps_keeps_valid_fix():
    normalized = normalize_field_gps(GPS_FIX)
    assert normalized["fix"] is True
    assert normalized["latitude"] == 12.345678
    assert normalized["longitude"] == -67.890123
    assert normalized["satellites"] == 9


def test_telemetry_registers_device_and_delivers_buzzer_command(client):
    assert client.get("/api/esp/devices").json() == []

    response = client.post("/api/esp/telemetry", json=telemetry())
    assert response.status_code == 200
    ack = response.json()
    assert ack["ok"] is True
    assert ack["buzzer_ms"] == 0

    devices = client.get("/api/esp/devices").json()
    assert len(devices) == 1
    device = devices[0]
    assert device["device_id"] == "esp8266-test01"
    assert device["site"] == "North ridge"
    assert device["online"] is True
    assert device["sound_percent"] == 12.0
    assert device["gps"]["fix"] is True
    assert device["gps"]["latitude"] == 12.345678
    assert device["event_count"] == 0
    assert device["pending_commands"] == 0
    assert client.get("/api/esp/devices/esp8266-test01").status_code == 200

    queued = client.post(
        "/api/esp/devices/esp8266-test01/buzzer", json={"duration_ms": 1200}
    )
    assert queued.status_code == 202
    assert queued.json()["pending_commands"] == 1
    assert client.get("/api/esp/devices").json()[0]["pending_commands"] == 1

    next_ack = client.post("/api/esp/telemetry", json=telemetry()).json()
    assert next_ack["buzzer_ms"] == 1200
    after = client.post("/api/esp/telemetry", json=telemetry()).json()
    assert after["buzzer_ms"] == 0
    assert client.get("/api/esp/devices").json()[0]["pending_commands"] == 0


def test_buzzer_duration_is_capped_and_unknown_device_is_404(client):
    assert client.post("/api/esp/devices/missing/buzzer", json={}).status_code == 404
    client.post("/api/esp/telemetry", json=telemetry())
    response = client.post(
        "/api/esp/devices/esp8266-test01/buzzer", json={"duration_ms": 9999}
    )
    assert response.status_code == 202
    assert response.json()["duration_ms"] == 5000


def test_device_goes_offline_when_telemetry_is_stale(client):
    client.post("/api/esp/telemetry", json=telemetry())
    assert client.get("/api/esp/devices").json()[0]["online"] is True
    with sqlite3.connect(client.app.state.storage.db_path) as connection:
        connection.execute("UPDATE field_devices SET last_seen_epoch = 0")
    offline = client.get("/api/esp/devices").json()[0]
    assert offline["online"] is False
    assert offline["age_s"] > 30


def test_field_event_creates_alert_event_and_updates_unified_feed(client):
    created = client.post("/api/esp/events", json=field_event())
    assert created.status_code == 201
    event = created.json()
    assert event["device_id"] == "esp8266-test01"
    assert event["site"] == "North ridge"
    assert event["kind"] == "sound_threshold"
    assert event["severity"] == "medium"
    assert event["sound_percent"] == 74.3
    assert event["gps"]["fix"] is True
    assert event["gps"]["latitude"] == 12.345678
    assert event["alert"]["source"] == "field"
    assert event["alert"]["analysis_id"] is None
    assert event["alert"]["device_id"] == "esp8266-test01"
    assert event["alert"]["event_id"] == event["id"]
    assert event["alert"]["status"] == "unacknowledged"
    assert "North ridge" in event["alert"]["message"]
    assert "GPS fix at 12.34568, -67.89012" in event["alert"]["message"]

    device = client.get("/api/esp/devices/esp8266-test01").json()
    assert device["event_count"] == 1
    assert device["last_event_at"] == event["created_at"]

    events = client.get("/api/esp/events?device_id=esp8266-test01&limit=5").json()
    assert [item["id"] for item in events] == [event["id"]]
    assert client.get("/api/esp/events?device_id=other").json() == []

    alerts = client.get("/api/alerts?source=field").json()
    assert len(alerts) == 1
    assert alerts[0]["id"] == event["alert"]["id"]
    assert alerts[0]["source"] == "field"
    assert client.get("/api/alerts?source=audio").json() == []

    stats = client.get("/api/stats").json()
    assert stats["analyses"] == 0
    assert stats["alerts"] == 1
    assert stats["open_alerts"] == 1
    assert stats["critical_alerts"] == 0
    assert stats["events"] == 1

    acked = client.patch(
        f"/api/alerts/{event['alert']['id']}", json={"status": "acknowledged"}
    )
    assert acked.status_code == 200
    assert acked.json()["status"] == "acknowledged"
    assert acked.json()["acknowledged_at"] is not None
    assert client.get("/api/alerts?status=unacknowledged&source=field").json() == []
    refreshed = client.get(f"/api/esp/events?device_id=esp8266-test01").json()[0]
    assert refreshed["alert"]["status"] == "acknowledged"
    assert client.get("/api/stats").json()["open_alerts"] == 0


def test_field_event_without_gps_fix_has_clean_note(client):
    payload = field_event(
        gps={"fix": True, "latitude": None, "longitude": None, "satellites": 0}
    )
    created = client.post("/api/esp/events", json=payload)
    assert created.status_code == 201
    event = created.json()
    assert event["gps"]["fix"] is False
    assert event["gps"]["latitude"] is None
    assert "GPS fix unavailable." in event["alert"]["message"]


def test_field_and_audio_alerts_share_stats_and_filtering(client, wav_factory):
    assert client.post("/api/esp/events", json=field_event()).status_code == 201
    audio = client.post(
        "/api/analyses",
        files={"file": ("patrol.wav", wav_factory(duration_s=1.0), "audio/wav")},
        data={"site": "Reserve sector 7"},
    )
    assert audio.status_code == 201

    all_alerts = client.get("/api/alerts").json()
    assert {alert["source"] for alert in all_alerts} == {"audio", "field"}
    audio_alerts = client.get("/api/alerts?source=audio").json()
    field_alerts = client.get("/api/alerts?source=field").json()
    assert len(audio_alerts) == 1
    assert len(field_alerts) == 1
    assert audio_alerts[0]["analysis_id"] == audio.json()["id"]

    stats = client.get("/api/stats").json()
    assert stats["analyses"] == 1
    assert stats["alerts"] == 2
    assert stats["open_alerts"] == 2
    assert stats["critical_alerts"] == 0
    assert stats["events"] == 3


def test_field_payload_validation(client):
    bad_device = client.post("/api/esp/telemetry", json=telemetry(device_id="bad id!"))
    assert bad_device.status_code == 422
    bad_percent = client.post("/api/esp/telemetry", json=telemetry(sound_percent=150))
    assert bad_percent.status_code == 422
    bad_latitude = client.post(
        "/api/esp/events",
        json=field_event(gps={"fix": True, "latitude": 200, "longitude": 0}),
    )
    assert bad_latitude.status_code == 422
    assert client.get("/api/alerts?source=invalid").status_code == 422


def test_event_without_site_uses_default_and_preserves_existing_site(client):
    payload = field_event(site=None)
    created = client.post("/api/esp/events", json=payload)
    assert created.status_code == 201
    assert created.json()["site"] == DEFAULT_FIELD_SITE
    second = client.post("/api/esp/telemetry", json=telemetry(site="New name"))
    assert second.status_code == 200
    assert client.get("/api/esp/devices/esp8266-test01").json()["site"] == "New name"
    third = client.post("/api/esp/telemetry", json=telemetry(site=None))
    assert third.status_code == 200
    assert client.get("/api/esp/devices/esp8266-test01").json()["site"] == "New name"
