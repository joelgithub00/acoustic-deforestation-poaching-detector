"""SQLite persistence for analyses and alerts."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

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

CREATE TABLE IF NOT EXISTS vision_observations (
    id TEXT PRIMARY KEY,
    stored_filename TEXT NOT NULL,
    site TEXT NOT NULL,
    created_at TEXT NOT NULL,
    width INTEGER NOT NULL,
    height INTEGER NOT NULL,
    camera_model TEXT NOT NULL,
    network_name TEXT NOT NULL,
    backend TEXT NOT NULL,
    risk_level TEXT NOT NULL,
    risk_score REAL NOT NULL,
    detection_count INTEGER NOT NULL DEFAULT 0,
    alert_count INTEGER NOT NULL DEFAULT 0,
    detections_json TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS vision_alerts (
    id TEXT PRIMARY KEY,
    observation_id TEXT NOT NULL REFERENCES vision_observations(id) ON DELETE CASCADE,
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

CREATE INDEX IF NOT EXISTS idx_analyses_created ON analyses(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_alerts_analysis ON alerts(analysis_id);
CREATE INDEX IF NOT EXISTS idx_alerts_created ON alerts(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_alerts_status ON alerts(status);
CREATE INDEX IF NOT EXISTS idx_vision_observations_created ON vision_observations(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_vision_alerts_observation ON vision_alerts(observation_id);
CREATE INDEX IF NOT EXISTS idx_vision_alerts_created ON vision_alerts(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_vision_alerts_status ON vision_alerts(status);
"""

ALERT_COLUMNS = (
    "id, analysis_id, category, category_label, label, severity, title, message, "
    "start_s, end_s, confidence, status, created_at, acknowledged_at"
)

VISION_ALERT_COLUMNS = (
    "id, observation_id, category, category_label, label, severity, title, message, "
    "confidence, status, created_at, acknowledged_at"
)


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
            "observation_id": None,
            "source": "audio",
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

    def _vision_alert_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        data: dict[str, Any] = {
            "id": row["id"],
            "analysis_id": None,
            "observation_id": row["observation_id"],
            "source": "vision",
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
            "filename": "IMX500 snapshot",
        }
        keys = row.keys()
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

    # ---------------------------------------------------------------- vision
    def save_vision_observation(
        self,
        observation: dict[str, Any],
        detections: list[dict[str, Any]],
        alerts: list[dict[str, Any]],
        metadata: dict[str, Any],
    ) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO vision_observations (
                    id, stored_filename, site, created_at, width, height,
                    camera_model, network_name, backend, risk_level, risk_score,
                    detection_count, alert_count, detections_json, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    observation["id"],
                    observation["stored_filename"],
                    observation["site"],
                    observation["created_at"],
                    int(observation["width"]),
                    int(observation["height"]),
                    observation["camera_model"],
                    observation["network_name"],
                    observation["backend"],
                    observation["risk_level"],
                    float(observation["risk_score"]),
                    int(observation["detection_count"]),
                    int(observation["alert_count"]),
                    _dumps(detections),
                    _dumps(metadata),
                ),
            )
            for alert in alerts:
                connection.execute(
                    f"""
                    INSERT INTO vision_alerts ({VISION_ALERT_COLUMNS})
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        alert["id"],
                        alert["observation_id"],
                        alert["category"],
                        alert["category_label"],
                        alert["label"],
                        alert["severity"],
                        alert["title"],
                        alert["message"],
                        float(alert["confidence"]),
                        alert["status"],
                        alert["created_at"],
                        alert.get("acknowledged_at"),
                    ),
                )

    def _alerts_for_observation(
        self, connection: sqlite3.Connection, observation_id: str
    ) -> list[dict[str, Any]]:
        rows = connection.execute(
            f"""
            SELECT {", ".join("va." + column.strip() for column in VISION_ALERT_COLUMNS.split(","))},
                   vo.site AS site
            FROM vision_alerts va
            JOIN vision_observations vo ON vo.id = va.observation_id
            WHERE va.observation_id = ?
            ORDER BY va.rowid ASC
            """,
            (observation_id,),
        ).fetchall()
        return [self._vision_alert_dict(row) for row in rows]

    def _vision_observation_dict(
        self, row: sqlite3.Row, alerts: list[dict[str, Any]]
    ) -> dict[str, Any]:
        metadata = _loads(row["metadata_json"], {})
        return {
            "id": row["id"],
            "stored_filename": row["stored_filename"],
            "site": row["site"],
            "created_at": row["created_at"],
            "width": row["width"],
            "height": row["height"],
            "camera_model": row["camera_model"],
            "network_name": row["network_name"],
            "backend": row["backend"],
            "risk_level": row["risk_level"],
            "risk_score": row["risk_score"],
            "detection_count": row["detection_count"],
            "alert_count": row["alert_count"],
            "detections": _loads(row["detections_json"], []),
            "model_info": metadata.get("model_info", {}) if isinstance(metadata, dict) else {},
            "alerts": alerts,
            "image_url": f"/api/vision/observations/{row['id']}/image",
        }

    def get_vision_observation(self, observation_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM vision_observations WHERE id = ?", (observation_id,)
            ).fetchone()
            if row is None:
                return None
            alerts = self._alerts_for_observation(connection, observation_id)
            return self._vision_observation_dict(row, alerts)

    def list_vision_observations(self, limit: int = 20) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 200))
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM vision_observations
                ORDER BY created_at DESC, rowid DESC
                LIMIT ?
                """,
                (safe_limit,),
            ).fetchall()
            return [
                self._vision_observation_dict(
                    row, self._alerts_for_observation(connection, row["id"])
                )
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

    def _get_vision_alert(
        self, connection: sqlite3.Connection, alert_id: str
    ) -> dict[str, Any] | None:
        row = connection.execute(
            f"""
            SELECT {", ".join("va." + column.strip() for column in VISION_ALERT_COLUMNS.split(","))},
                   vo.site AS site
            FROM vision_alerts va
            JOIN vision_observations vo ON vo.id = va.observation_id
            WHERE va.id = ?
            """,
            (alert_id,),
        ).fetchone()
        return self._vision_alert_dict(row) if row is not None else None

    def list_alerts(
        self,
        limit: int = 50,
        status: str | None = None,
        source: str | None = None,
    ) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 200))
        if status is not None and status not in {"acknowledged", "unacknowledged"}:
            raise ValueError("status must be 'acknowledged' or 'unacknowledged'")
        if source is not None and source not in {"audio", "vision"}:
            raise ValueError("source must be 'audio' or 'vision'")
        alerts: list[dict[str, Any]] = []
        with self._connect() as connection:
            if source != "vision":
                audio_query = f"""
                    SELECT {", ".join("al." + column.strip() for column in ALERT_COLUMNS.split(","))},
                           an.filename AS filename, an.site AS site
                    FROM alerts al
                    JOIN analyses an ON an.id = al.analysis_id
                """
                audio_params: list[Any] = []
                if status is not None:
                    audio_query += " WHERE al.status = ?"
                    audio_params.append(status)
                audio_query += (
                    " ORDER BY an.created_at DESC, an.rowid DESC, al.start_s ASC, al.id ASC LIMIT ?"
                )
                audio_params.append(safe_limit)
                rows = connection.execute(audio_query, audio_params).fetchall()
                alerts.extend(self._alert_dict(row) for row in rows)

            if source != "audio":
                vision_query = f"""
                    SELECT {", ".join("va." + column.strip() for column in VISION_ALERT_COLUMNS.split(","))},
                           vo.site AS site
                    FROM vision_alerts va
                    JOIN vision_observations vo ON vo.id = va.observation_id
                """
                vision_params: list[Any] = []
                if status is not None:
                    vision_query += " WHERE va.status = ?"
                    vision_params.append(status)
                vision_query += " ORDER BY vo.created_at DESC, vo.rowid DESC, va.rowid ASC LIMIT ?"
                vision_params.append(safe_limit)
                rows = connection.execute(vision_query, vision_params).fetchall()
                alerts.extend(self._vision_alert_dict(row) for row in rows)

        # Stable sort keeps the audio and vision query ordering for identical timestamps.
        alerts.sort(key=lambda item: item.get("created_at") or "", reverse=True)
        return alerts[:safe_limit]

    def set_alert_status(
        self, alert_id: str, status: str, now_iso: str
    ) -> dict[str, Any] | None:
        if status not in {"acknowledged", "unacknowledged"}:
            raise ValueError("status must be 'acknowledged' or 'unacknowledged'")
        with self._connect() as connection:
            exists = connection.execute(
                "SELECT 1 FROM alerts WHERE id = ?", (alert_id,)
            ).fetchone()
            if exists is not None:
                if status == "acknowledged":
                    connection.execute(
                        """
                        UPDATE alerts
                        SET status = 'acknowledged', acknowledged_at = COALESCE(acknowledged_at, ?)
                        WHERE id = ?
                        """,
                        (now_iso, alert_id),
                    )
                else:
                    connection.execute(
                        """
                        UPDATE alerts
                        SET status = 'unacknowledged', acknowledged_at = NULL
                        WHERE id = ?
                        """,
                        (alert_id,),
                    )
                return self._get_alert(connection, alert_id)

            vision_exists = connection.execute(
                "SELECT 1 FROM vision_alerts WHERE id = ?", (alert_id,)
            ).fetchone()
            if vision_exists is None:
                return None
            if status == "acknowledged":
                connection.execute(
                    """
                    UPDATE vision_alerts
                    SET status = 'acknowledged', acknowledged_at = COALESCE(acknowledged_at, ?)
                    WHERE id = ?
                    """,
                    (now_iso, alert_id),
                )
            else:
                connection.execute(
                    """
                    UPDATE vision_alerts
                    SET status = 'unacknowledged', acknowledged_at = NULL
                    WHERE id = ?
                    """,
                    (alert_id,),
                )
            return self._get_vision_alert(connection, alert_id)

    # --------------------------------------------------------------------- stats
    def stats(self) -> dict[str, int]:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT
                    (SELECT COUNT(*) FROM analyses) AS analyses,
                    (SELECT COUNT(*) FROM alerts) + (SELECT COUNT(*) FROM vision_alerts) AS alerts,
                    (SELECT COUNT(*) FROM alerts WHERE status = 'unacknowledged')
                        + (SELECT COUNT(*) FROM vision_alerts WHERE status = 'unacknowledged') AS open_alerts,
                    (SELECT COUNT(*) FROM alerts WHERE severity = 'critical')
                        + (SELECT COUNT(*) FROM vision_alerts WHERE severity = 'critical') AS critical_alerts,
                    (SELECT COALESCE(SUM(event_count), 0) FROM analyses)
                        + (SELECT COALESCE(SUM(detection_count), 0) FROM vision_observations) AS events
                """
            ).fetchone()
        return {
            "analyses": int(row["analyses"]),
            "alerts": int(row["alerts"]),
            "open_alerts": int(row["open_alerts"]),
            "critical_alerts": int(row["critical_alerts"]),
            "events": int(row["events"]),
        }
