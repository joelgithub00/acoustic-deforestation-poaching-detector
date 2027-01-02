"""SQLite persistence for analyses and alerts."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .field import DEFAULT_FIELD_SITE

SCHEMA = """
CREATE TABLE IF NOT EXISTS analyses (
    id TEXT PRIMARY KEY,
    filename TEXT NOT NULL,
    stored_filename TEXT NOT NULL,
    site TEXT NOT NULL,
    created_at TEXT NOT NULL,
    duration_s REAL NOT NULL,
    sample_rate_hz INTEGER NOT NULL,
    channels INTEGER NOT NULL,
    risk_level TEXT NOT NULL,
    risk_score REAL NOT NULL,
    alert_count INTEGER NOT NULL DEFAULT 0,
    event_count INTEGER NOT NULL DEFAULT 0,
    events_json TEXT NOT NULL,
    waveform_json TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS alerts (
    id TEXT PRIMARY KEY,
    analysis_id TEXT NOT NULL REFERENCES analyses(id) ON DELETE CASCADE,
    category TEXT NOT NULL,
    category_label TEXT NOT NULL,
    label TEXT NOT NULL,
    severity TEXT NOT NULL,
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    start_s REAL NOT NULL,
    end_s REAL NOT NULL,
    confidence REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'unacknowledged'
        CHECK (status IN ('unacknowledged', 'acknowledged')),
    created_at TEXT NOT NULL,
    acknowledged_at TEXT
);

CREATE TABLE IF NOT EXISTS field_devices (
    device_id TEXT PRIMARY KEY,
    site TEXT NOT NULL,
    firmware_version TEXT,
    ip TEXT,
    rssi_dbm INTEGER,
    uptime_ms INTEGER,
    free_heap INTEGER,
    sound_raw INTEGER,
    sound_percent REAL,
    threshold_percent REAL,
    sound_detected INTEGER NOT NULL DEFAULT 0,
    buzzer_on INTEGER NOT NULL DEFAULT 0,
    gps_json TEXT NOT NULL DEFAULT '{}',
    gps_updated_at TEXT,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    last_seen_epoch REAL NOT NULL,
    event_count INTEGER NOT NULL DEFAULT 0,
    last_event_at TEXT
);

CREATE TABLE IF NOT EXISTS field_events (
    id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL REFERENCES field_devices(device_id) ON DELETE CASCADE,
    site TEXT NOT NULL,
    created_at TEXT NOT NULL,
    kind TEXT NOT NULL,
    severity TEXT NOT NULL,
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    sound_raw INTEGER,
    sound_percent REAL NOT NULL DEFAULT 0,
    threshold_percent REAL,
    peak_raw INTEGER,
    duration_ms INTEGER,
    gps_json TEXT NOT NULL DEFAULT '{}',
    firmware_version TEXT,
    uptime_ms INTEGER
);

CREATE TABLE IF NOT EXISTS field_alerts (
    id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL REFERENCES field_events(id) ON DELETE CASCADE,
    device_id TEXT NOT NULL,
    category TEXT NOT NULL,
    category_label TEXT NOT NULL,
    label TEXT NOT NULL,
    severity TEXT NOT NULL,
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    confidence REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'unacknowledged'
        CHECK (status IN ('unacknowledged', 'acknowledged')),
    created_at TEXT NOT NULL,
    acknowledged_at TEXT
);

CREATE TABLE IF NOT EXISTS field_commands (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id TEXT NOT NULL,
    command TEXT NOT NULL,
    duration_ms INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    delivered_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_analyses_created ON analyses(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_alerts_analysis ON alerts(analysis_id);
CREATE INDEX IF NOT EXISTS idx_alerts_created ON alerts(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_alerts_status ON alerts(status);
CREATE INDEX IF NOT EXISTS idx_field_devices_seen ON field_devices(last_seen_epoch DESC);
CREATE INDEX IF NOT EXISTS idx_field_events_created ON field_events(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_field_events_device ON field_events(device_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_field_alerts_event ON field_alerts(event_id);
CREATE INDEX IF NOT EXISTS idx_field_alerts_created ON field_alerts(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_field_alerts_status ON field_alerts(status);
CREATE INDEX IF NOT EXISTS idx_field_commands_device ON field_commands(device_id, delivered_at);
"""

ALERT_COLUMNS = (
    "id, analysis_id, category, category_label, label, severity, title, message, "
    "start_s, end_s, confidence, status, created_at, acknowledged_at"
)

FIELD_ALERT_COLUMNS = (
    "id, event_id, device_id, category, category_label, label, severity, title, message, "
    "confidence, status, created_at, acknowledged_at"
)

FIELD_DEVICE_SELECT = """
    SELECT d.*,
           (SELECT COUNT(*) FROM field_commands c
            WHERE c.device_id = d.device_id AND c.delivered_at IS NULL) AS pending_commands
    FROM field_devices d
"""


def _loads(value: str | None, fallback: Any) -> Any:
    if not value:
        return fallback
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return fallback


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


class Storage:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.db_path, timeout=10.0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def init(self) -> None:
        with self._connect() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(SCHEMA)

    # ------------------------------------------------------------------ analyses
    def save_analysis(
        self,
        analysis: dict[str, Any],
        events: list[dict[str, Any]],
        alerts: list[dict[str, Any]],
        waveform: list[float],
        metadata: dict[str, Any],
    ) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO analyses (
                    id, filename, stored_filename, site, created_at, duration_s,
                    sample_rate_hz, channels, risk_level, risk_score, alert_count,
                    event_count, events_json, waveform_json, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    analysis["id"],
                    analysis["filename"],
                    analysis["stored_filename"],
                    analysis["site"],
                    analysis["created_at"],
                    float(analysis["duration_s"]),
                    int(analysis["sample_rate_hz"]),
                    int(analysis["channels"]),
                    analysis["risk_level"],
                    float(analysis["risk_score"]),
                    int(analysis["alert_count"]),
                    int(analysis["event_count"]),
                    _dumps(events),
                    _dumps(waveform),
                    _dumps(metadata),
                ),
            )
            for alert in alerts:
                connection.execute(
                    f"""
                    INSERT INTO alerts ({ALERT_COLUMNS})
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        alert["id"],
                        alert["analysis_id"],
                        alert["category"],
                        alert["category_label"],
                        alert["label"],
                        alert["severity"],
                        alert["title"],
                        alert["message"],
                        float(alert["start_s"]),
                        float(alert["end_s"]),
                        float(alert["confidence"]),
                        alert["status"],
                        alert["created_at"],
                        alert.get("acknowledged_at"),
                    ),
                )

    def _alert_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        data: dict[str, Any] = {
            "id": row["id"],
            "analysis_id": row["analysis_id"],
            "source": "audio",
            "event_id": None,
            "device_id": None,
            "category": row["category"],
            "category_label": row["category_label"],
            "label": row["label"],
            "severity": row["severity"],
            "title": row["title"],
            "message": row["message"],
            "start_s": row["start_s"],
            "end_s": row["end_s"],
            "confidence": row["confidence"],
            "status": row["status"],
            "created_at": row["created_at"],
            "acknowledged_at": row["acknowledged_at"],
        }
        keys = row.keys()
        if "filename" in keys:
            data["filename"] = row["filename"]
        if "site" in keys:
            data["site"] = row["site"]
        return data

    def _alerts_for_analysis(
        self, connection: sqlite3.Connection, analysis_id: str
    ) -> list[dict[str, Any]]:
        rows = connection.execute(
            f"""
            SELECT {ALERT_COLUMNS} FROM alerts
            WHERE analysis_id = ?
            ORDER BY start_s ASC, rowid ASC
            """,
            (analysis_id,),
        ).fetchall()
        return [self._alert_dict(row) for row in rows]

    def _analysis_dict(
        self, row: sqlite3.Row, alerts: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        metadata = _loads(row["metadata_json"], {})
        return {
            "id": row["id"],
            "filename": row["filename"],
            "stored_filename": row["stored_filename"],
            "site": row["site"],
            "created_at": row["created_at"],
            "duration_s": row["duration_s"],
            "sample_rate_hz": row["sample_rate_hz"],
            "channels": row["channels"],
            "risk_level": row["risk_level"],
            "risk_score": row["risk_score"],
            "alert_count": row["alert_count"],
            "event_count": row["event_count"],
            "events": _loads(row["events_json"], []),
            "waveform": _loads(row["waveform_json"], []),
            "model_info": metadata.get("model_info", {}) if isinstance(metadata, dict) else {},
            "alerts": alerts or [],
        }

    def get_analysis(self, analysis_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM analyses WHERE id = ?", (analysis_id,)
            ).fetchone()
            if row is None:
                return None
            alerts = self._alerts_for_analysis(connection, analysis_id)
            return self._analysis_dict(row, alerts)

    def list_analyses(self, limit: int = 20) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 200))
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM analyses
                ORDER BY created_at DESC, rowid DESC
                LIMIT ?
                """,
                (safe_limit,),
            ).fetchall()
            return [self._analysis_dict(row) for row in rows]

    # --------------------------------------------------------------------- field
    def _field_device_dict(
        self, row: sqlite3.Row, now_epoch: float, offline_after_s: float
    ) -> dict[str, Any]:
        age_s = round(max(0.0, float(now_epoch) - float(row["last_seen_epoch"])), 1)
        keys = row.keys()
        return {
            "device_id": row["device_id"],
            "site": row["site"],
            "firmware_version": row["firmware_version"],
            "ip": row["ip"],
            "online": age_s <= float(offline_after_s),
            "age_s": age_s,
            "last_seen_at": row["last_seen_at"],
            "first_seen_at": row["first_seen_at"],
            "rssi_dbm": row["rssi_dbm"],
            "uptime_ms": row["uptime_ms"],
            "free_heap": row["free_heap"],
            "sound_raw": row["sound_raw"],
            "sound_percent": row["sound_percent"],
            "threshold_percent": row["threshold_percent"],
            "sound_detected": bool(row["sound_detected"]),
            "buzzer_on": bool(row["buzzer_on"]),
            "gps": _loads(row["gps_json"], {}),
            "gps_updated_at": row["gps_updated_at"],
            "event_count": int(row["event_count"] or 0),
            "last_event_at": row["last_event_at"],
            "pending_commands": int(row["pending_commands"]) if "pending_commands" in keys else 0,
        }

    def _field_device_row(
        self, connection: sqlite3.Connection, device_id: str
    ) -> sqlite3.Row | None:
        return connection.execute(
            FIELD_DEVICE_SELECT + " WHERE d.device_id = ?", (device_id,)
        ).fetchone()

    def upsert_field_device(
        self,
        device: dict[str, Any],
        *,
        gps: dict[str, Any],
        site: str | None,
        now_iso: str,
        now_epoch: float,
        offline_after_s: float = 30.0,
    ) -> dict[str, Any]:
        device_id = str(device["device_id"])
        with self._connect() as connection:
            existing = connection.execute(
                "SELECT site FROM field_devices WHERE device_id = ?", (device_id,)
            ).fetchone()
            resolved_site = site or (existing["site"] if existing is not None else DEFAULT_FIELD_SITE)
            connection.execute(
                """
                INSERT INTO field_devices (
                    device_id, site, firmware_version, ip, rssi_dbm, uptime_ms, free_heap,
                    sound_raw, sound_percent, threshold_percent, sound_detected, buzzer_on,
                    gps_json, gps_updated_at, first_seen_at, last_seen_at, last_seen_epoch
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(device_id) DO UPDATE SET
                    site = excluded.site,
                    firmware_version = COALESCE(excluded.firmware_version, field_devices.firmware_version),
                    ip = COALESCE(excluded.ip, field_devices.ip),
                    rssi_dbm = COALESCE(excluded.rssi_dbm, field_devices.rssi_dbm),
                    uptime_ms = COALESCE(excluded.uptime_ms, field_devices.uptime_ms),
                    free_heap = COALESCE(excluded.free_heap, field_devices.free_heap),
                    sound_raw = COALESCE(excluded.sound_raw, field_devices.sound_raw),
                    sound_percent = COALESCE(excluded.sound_percent, field_devices.sound_percent),
                    threshold_percent = COALESCE(excluded.threshold_percent, field_devices.threshold_percent),
                    sound_detected = excluded.sound_detected,
                    buzzer_on = excluded.buzzer_on,
                    gps_json = excluded.gps_json,
                    gps_updated_at = excluded.gps_updated_at,
                    last_seen_at = excluded.last_seen_at,
                    last_seen_epoch = excluded.last_seen_epoch
                """,
                (
                    device_id,
                    resolved_site,
                    device.get("firmware_version"),
                    device.get("ip"),
                    device.get("rssi_dbm"),
                    device.get("uptime_ms"),
                    device.get("free_heap"),
                    device.get("sound_raw"),
                    device.get("sound_percent"),
                    device.get("threshold_percent"),
                    int(bool(device.get("sound_detected"))),
                    int(bool(device.get("buzzer_on"))),
                    _dumps(gps),
                    now_iso,
                    now_iso,
                    now_iso,
                    float(now_epoch),
                ),
            )
            row = self._field_device_row(connection, device_id)
            assert row is not None
            return self._field_device_dict(row, now_epoch, offline_after_s)

    def get_field_device(
        self, device_id: str, now_epoch: float, offline_after_s: float
    ) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = self._field_device_row(connection, device_id)
            if row is None:
                return None
            return self._field_device_dict(row, now_epoch, offline_after_s)

    def list_field_devices(
        self, now_epoch: float, offline_after_s: float
    ) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                FIELD_DEVICE_SELECT + " ORDER BY d.last_seen_epoch DESC, d.device_id ASC"
            ).fetchall()
            return [self._field_device_dict(row, now_epoch, offline_after_s) for row in rows]

    def queue_field_command(
        self, device_id: str, command: str, duration_ms: int, now_iso: str
    ) -> int:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO field_commands (device_id, command, duration_ms, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (device_id, command, int(duration_ms), now_iso),
            )
            row = connection.execute(
                """
                SELECT COUNT(*) AS count FROM field_commands
                WHERE device_id = ? AND delivered_at IS NULL
                """,
                (device_id,),
            ).fetchone()
            return int(row["count"])

    def pop_field_command(self, device_id: str, now_iso: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT id, command, duration_ms FROM field_commands
                WHERE device_id = ? AND delivered_at IS NULL
                ORDER BY id ASC LIMIT 1
                """,
                (device_id,),
            ).fetchone()
            if row is None:
                return None
            connection.execute(
                "UPDATE field_commands SET delivered_at = ? WHERE id = ?",
                (now_iso, row["id"]),
            )
            return {
                "id": int(row["id"]),
                "command": row["command"],
                "duration_ms": int(row["duration_ms"]),
            }

    def save_field_event(self, event: dict[str, Any], alert: dict[str, Any]) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO field_events (
                    id, device_id, site, created_at, kind, severity, title, message,
                    sound_raw, sound_percent, threshold_percent, peak_raw, duration_ms,
                    gps_json, firmware_version, uptime_ms
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event["id"],
                    event["device_id"],
                    event["site"],
                    event["created_at"],
                    event["kind"],
                    event["severity"],
                    event["title"],
                    event["message"],
                    event.get("sound_raw"),
                    event.get("sound_percent", 0.0),
                    event.get("threshold_percent"),
                    event.get("peak_raw"),
                    event.get("duration_ms"),
                    _dumps(event.get("gps", {})),
                    event.get("firmware_version"),
                    event.get("uptime_ms"),
                ),
            )
            connection.execute(
                f"""
                INSERT INTO field_alerts ({FIELD_ALERT_COLUMNS})
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    alert["id"],
                    alert["event_id"],
                    alert["device_id"],
                    alert["category"],
                    alert["category_label"],
                    alert["label"],
                    alert["severity"],
                    alert["title"],
                    alert["message"],
                    alert["confidence"],
                    alert["status"],
                    alert["created_at"],
                    alert.get("acknowledged_at"),
                ),
            )
            connection.execute(
                """
                UPDATE field_devices
                SET event_count = event_count + 1, last_event_at = ?
                WHERE device_id = ?
                """,
                (event["created_at"], event["device_id"]),
            )

    def _field_alert_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        keys = row.keys()
        return {
            "id": row["id"],
            "analysis_id": None,
            "source": "field",
            "event_id": row["event_id"],
            "device_id": row["device_id"],
            "category": row["category"],
            "category_label": row["category_label"],
            "label": row["label"],
            "severity": row["severity"],
            "title": row["title"],
            "message": row["message"],
            "start_s": 0.0,
            "end_s": 0.0,
            "confidence": row["confidence"],
            "status": row["status"],
            "created_at": row["created_at"],
            "acknowledged_at": row["acknowledged_at"],
            "filename": "ESP8266 field node",
            "site": row["site"] if "site" in keys else None,
        }

    def _get_field_alert(
        self, connection: sqlite3.Connection, alert_id: str
    ) -> dict[str, Any] | None:
        row = connection.execute(
            f"""
            SELECT {", ".join("fa." + column.strip() for column in FIELD_ALERT_COLUMNS.split(","))},
                   fe.site AS site
            FROM field_alerts fa
            JOIN field_events fe ON fe.id = fa.event_id
            WHERE fa.id = ?
            """,
            (alert_id,),
        ).fetchone()
        return self._field_alert_dict(row) if row is not None else None

    def _field_alert_for_event(
        self, connection: sqlite3.Connection, event_id: str
    ) -> dict[str, Any] | None:
        row = connection.execute(
            f"""
            SELECT {", ".join("fa." + column.strip() for column in FIELD_ALERT_COLUMNS.split(","))},
                   fe.site AS site
            FROM field_alerts fa
            JOIN field_events fe ON fe.id = fa.event_id
            WHERE fa.event_id = ?
            ORDER BY fa.rowid ASC
            LIMIT 1
            """,
            (event_id,),
        ).fetchone()
        return self._field_alert_dict(row) if row is not None else None

    def _field_event_dict(
        self, row: sqlite3.Row, alert: dict[str, Any] | None
    ) -> dict[str, Any]:
        return {
            "id": row["id"],
            "device_id": row["device_id"],
            "site": row["site"],
            "created_at": row["created_at"],
            "kind": row["kind"],
            "severity": row["severity"],
            "title": row["title"],
            "message": row["message"],
            "sound_raw": row["sound_raw"],
            "sound_percent": row["sound_percent"],
            "threshold_percent": row["threshold_percent"],
            "peak_raw": row["peak_raw"],
            "duration_ms": row["duration_ms"],
            "gps": _loads(row["gps_json"], {}),
            "firmware_version": row["firmware_version"],
            "uptime_ms": row["uptime_ms"],
            "alert": alert,
        }

    def get_field_event(self, event_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM field_events WHERE id = ?", (event_id,)
            ).fetchone()
            if row is None:
                return None
            return self._field_event_dict(row, self._field_alert_for_event(connection, event_id))

    def list_field_events(
        self, limit: int = 50, device_id: str | None = None
    ) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 200))
        query = "SELECT * FROM field_events"
        params: list[Any] = []
        if device_id:
            query += " WHERE device_id = ?"
            params.append(device_id)
        query += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
        params.append(safe_limit)
        with self._connect() as connection:
            rows = connection.execute(query, params).fetchall()
            return [
                self._field_event_dict(row, self._field_alert_for_event(connection, row["id"]))
                for row in rows
            ]

    # -------------------------------------------------------------------- alerts
    def _get_alert(self, connection: sqlite3.Connection, alert_id: str) -> dict[str, Any] | None:
        row = connection.execute(
            f"""
            SELECT {", ".join("al." + column.strip() for column in ALERT_COLUMNS.split(","))},
                   an.filename AS filename, an.site AS site
            FROM alerts al
            JOIN analyses an ON an.id = al.analysis_id
            WHERE al.id = ?
            """,
            (alert_id,),
        ).fetchone()
        return self._alert_dict(row) if row is not None else None

    def _audio_alerts(
        self, connection: sqlite3.Connection, limit: int, status: str | None
    ) -> list[dict[str, Any]]:
        query = f"""
            SELECT {", ".join("al." + column.strip() for column in ALERT_COLUMNS.split(","))},
                   an.filename AS filename, an.site AS site
            FROM alerts al
            JOIN analyses an ON an.id = al.analysis_id
        """
        params: list[Any] = []
        if status is not None:
            query += " WHERE al.status = ?"
            params.append(status)
        query += " ORDER BY an.created_at DESC, an.rowid DESC, al.start_s ASC, al.id ASC LIMIT ?"
        params.append(limit)
        return [self._alert_dict(row) for row in connection.execute(query, params).fetchall()]

    def _field_alerts(
        self, connection: sqlite3.Connection, limit: int, status: str | None
    ) -> list[dict[str, Any]]:
        query = f"""
            SELECT {", ".join("fa." + column.strip() for column in FIELD_ALERT_COLUMNS.split(","))},
                   fe.site AS site
            FROM field_alerts fa
            JOIN field_events fe ON fe.id = fa.event_id
        """
        params: list[Any] = []
        if status is not None:
            query += " WHERE fa.status = ?"
            params.append(status)
        query += " ORDER BY fa.created_at DESC, fa.rowid DESC LIMIT ?"
        params.append(limit)
        return [self._field_alert_dict(row) for row in connection.execute(query, params).fetchall()]

    def list_alerts(
        self, limit: int = 50, status: str | None = None, source: str | None = None
    ) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 200))
        if status is not None and status not in {"acknowledged", "unacknowledged"}:
            raise ValueError("status must be 'acknowledged' or 'unacknowledged'")
        if source is not None and source not in {"audio", "field"}:
            raise ValueError("source must be 'audio' or 'field'")
        with self._connect() as connection:
            items: list[dict[str, Any]] = []
            if source in (None, "audio"):
                items.extend(self._audio_alerts(connection, safe_limit, status))
            if source in (None, "field"):
                items.extend(self._field_alerts(connection, safe_limit, status))
        items.sort(key=lambda item: (str(item.get("created_at") or ""), str(item.get("id") or "")), reverse=True)
        return items[:safe_limit]

    def set_alert_status(
        self, alert_id: str, status: str, now_iso: str
    ) -> dict[str, Any] | None:
        if status not in {"acknowledged", "unacknowledged"}:
            raise ValueError("status must be 'acknowledged' or 'unacknowledged'")
        with self._connect() as connection:
            audio_exists = connection.execute(
                "SELECT 1 FROM alerts WHERE id = ?", (alert_id,)
            ).fetchone()
            if audio_exists is not None:
                table = "alerts"
                getter = self._get_alert
            else:
                field_exists = connection.execute(
                    "SELECT 1 FROM field_alerts WHERE id = ?", (alert_id,)
                ).fetchone()
                if field_exists is None:
                    return None
                table = "field_alerts"
                getter = self._get_field_alert
            if status == "acknowledged":
                connection.execute(
                    f"""
                    UPDATE {table}
                    SET status = 'acknowledged', acknowledged_at = COALESCE(acknowledged_at, ?)
                    WHERE id = ?
                    """,
                    (now_iso, alert_id),
                )
            else:
                connection.execute(
                    f"""
                    UPDATE {table}
                    SET status = 'unacknowledged', acknowledged_at = NULL
                    WHERE id = ?
                    """,
                    (alert_id,),
                )
            return getter(connection, alert_id)

    # --------------------------------------------------------------------- stats
    def stats(self) -> dict[str, int]:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT
                    (SELECT COUNT(*) FROM analyses) AS analyses,
                    (SELECT COUNT(*) FROM alerts) + (SELECT COUNT(*) FROM field_alerts) AS alerts,
                    (SELECT COUNT(*) FROM alerts WHERE status = 'unacknowledged')
                        + (SELECT COUNT(*) FROM field_alerts WHERE status = 'unacknowledged') AS open_alerts,
                    (SELECT COUNT(*) FROM alerts WHERE severity = 'critical')
                        + (SELECT COUNT(*) FROM field_alerts WHERE severity = 'critical') AS critical_alerts,
                    (SELECT COALESCE(SUM(event_count), 0) FROM analyses)
                        + (SELECT COUNT(*) FROM field_events) AS events
                """
            ).fetchone()
        return {
            "analyses": int(row["analyses"]),
            "alerts": int(row["alerts"]),
            "open_alerts": int(row["open_alerts"]),
            "critical_alerts": int(row["critical_alerts"]),
            "events": int(row["events"]),
        }
