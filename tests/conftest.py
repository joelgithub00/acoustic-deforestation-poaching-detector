from __future__ import annotations

import io
from dataclasses import replace

import numpy as np
import pytest
import soundfile as sf

from app.config import Settings
from app.detector import DetectionEvent, DetectionResult


class FakeDetector:
    """Deterministic detector double used for API tests (no model inference)."""

    model_name = "FakeYAMNet"

    def info(self):
        return {"name": "FakeYAMNet", "backend": "unit-test", "sample_rate_hz": 16000}

    def analyze(self, waveform, duration_s):
        duration_s = float(duration_s)
        events = [
            DetectionEvent(
                category="chainsaw",
                category_label="Chainsaw / sawing",
                label="Chainsaw",
                start_s=0.0,
                end_s=round(min(duration_s, 1.0), 2),
                confidence=0.62,
                severity="high",
                alert=True,
            ),
            DetectionEvent(
                category="human",
                category_label="Human activity",
                label="Speech",
                start_s=0.0,
                end_s=round(min(duration_s, 0.5), 2),
                confidence=0.5,
                severity="low",
                alert=False,
            ),
        ]
        return DetectionResult(
            events=events,
            risk_level="high",
            risk_score=0.62,
            alert_count=1,
            model_name=self.model_name,
        )


@pytest.fixture
def settings(tmp_path):
    base = Settings.from_env()
    data_dir = tmp_path / "data"
    return replace(
        base,
        data_dir=data_dir,
        db_path=data_dir / "test.db",
        upload_dir=data_dir / "uploads",
        vision_storage_dir=data_dir / "vision",
        max_upload_mb=1,
        max_duration_s=30.0,
    )


@pytest.fixture
def fake_detector():
    return FakeDetector()


@pytest.fixture
def client(settings, fake_detector):
    from fastapi.testclient import TestClient

    from app.main import create_app

    app = create_app(settings=settings, detector=fake_detector)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def wav_factory():
    def make_wav(
        duration_s: float = 1.0,
        sample_rate: int = 16000,
        frequency: float = 440.0,
        channels: int = 1,
        amplitude: float = 0.35,
    ) -> bytes:
        sample_count = max(1, int(round(duration_s * sample_rate)))
        timeline = np.arange(sample_count, dtype=np.float32) / float(sample_rate)
        mono = (amplitude * np.sin(2 * np.pi * frequency * timeline)).astype(np.float32)
        data = np.column_stack([mono] * channels) if channels > 1 else mono
        buffer = io.BytesIO()
        sf.write(buffer, data, sample_rate, format="WAV", subtype="PCM_16")
        return buffer.getvalue()

    return make_wav
