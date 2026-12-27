from __future__ import annotations

import numpy as np
import pytest
import soundfile as sf

from app.audio import AudioError, compute_waveform_peaks, load_audio, validate_extension


def test_validate_extension_normalizes_case():
    assert validate_extension("Field Recording.WAV") == ".wav"
    assert validate_extension("clip.flac") == ".flac"
    with pytest.raises(AudioError, match="Unsupported file type"):
        validate_extension("notes.txt")
    with pytest.raises(AudioError, match="Unsupported file type"):
        validate_extension("no_extension")


def test_load_audio_resamples_and_downmixes(tmp_path):
    sample_rate = 44100
    seconds = 1.0
    timeline = np.arange(int(sample_rate * seconds), dtype=np.float32) / sample_rate
    mono = 0.4 * np.sin(2 * np.pi * 440.0 * timeline)
    stereo = np.column_stack([mono, mono]).astype(np.float32)
    path = tmp_path / "stereo.wav"
    sf.write(path, stereo, sample_rate, subtype="PCM_16")

    decoded = load_audio(path, target_sr=16000, max_duration_s=10.0)
    assert decoded.original_sample_rate == 44100
    assert decoded.original_channels == 2
    assert decoded.target_sample_rate == 16000
    assert decoded.duration_s == pytest.approx(1.0, abs=0.01)
    assert decoded.samples.ndim == 1
    assert decoded.samples.dtype == np.float32
    assert len(decoded.samples) == pytest.approx(16000, abs=2)
    assert float(np.sqrt(np.mean(decoded.samples**2))) == pytest.approx(0.28, abs=0.03)
    assert float(np.abs(decoded.samples).max()) <= 1.0
    assert len(decoded.peaks) == 160
    assert max(decoded.peaks) == pytest.approx(1.0)


@pytest.mark.parametrize("fmt", ["WAV", "FLAC", "OGG"])
def test_load_audio_accepts_common_formats(tmp_path, fmt):
    sample_rate = 16000
    timeline = np.arange(sample_rate, dtype=np.float32) / sample_rate
    data = (0.2 * np.sin(2 * np.pi * 220.0 * timeline)).astype(np.float32)
    path = tmp_path / f"tone.{fmt.lower()}"
    sf.write(path, data, sample_rate, format=fmt)

    decoded = load_audio(path, target_sr=16000, max_duration_s=5.0)
    assert decoded.duration_s == pytest.approx(1.0, abs=0.05)
    assert 0.05 < float(np.sqrt(np.mean(decoded.samples**2))) < 0.25


def test_load_audio_rejects_corrupt_file(tmp_path):
    path = tmp_path / "broken.wav"
    path.write_bytes(b"this is definitely not audio")
    with pytest.raises(AudioError, match="Could not decode"):
        load_audio(path)


def test_load_audio_rejects_empty_file(tmp_path):
    path = tmp_path / "empty.wav"
    path.write_bytes(b"")
    with pytest.raises(AudioError, match="empty"):
        load_audio(path)


def test_load_audio_rejects_recording_over_limit(tmp_path):
    sample_rate = 8000
    path = tmp_path / "long.wav"
    sf.write(path, np.zeros(sample_rate * 2, dtype=np.float32) + 0.1, sample_rate)
    with pytest.raises(AudioError, match="limit is 1s"):
        load_audio(path, max_duration_s=1.0)


def test_compute_waveform_peaks_is_fixed_length_and_normalized():
    zeros = compute_waveform_peaks(np.zeros(1000, dtype=np.float32), buckets=20)
    assert len(zeros) == 20
    assert max(zeros) == 0.0

    signal = np.zeros(1000, dtype=np.float32)
    signal[500] = 0.25
    peaks = compute_waveform_peaks(signal, buckets=20)
    assert len(peaks) == 20
    assert max(peaks) == pytest.approx(1.0)
    assert peaks[10] == pytest.approx(1.0)
    assert all(0.0 <= value <= 1.0 for value in peaks)

    uneven = compute_waveform_peaks(np.arange(1, 101, dtype=np.float32), buckets=160)
    assert len(uneven) == 160
    assert max(uneven) == pytest.approx(1.0)
