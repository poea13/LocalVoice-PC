"""Tests for velvet pad chord cues, 160ms trailing silence padding, and 3-band energy meter."""

from __future__ import annotations

import numpy as np
import pytest

from localvoice_pc.asr import TRAILING_SILENCE_SAMPLES, pad_trailing_silence
from localvoice_pc.audio import CUE_SAMPLE_RATE, SAMPLE_RATE, compute_energy_bands, synthesize_cue


@pytest.mark.parametrize("kind,expected_ms", [("start", 340), ("stop", 300), ("cancel", 240)])
def test_velvet_pad_chord_synthesis(kind: str, expected_ms: int) -> None:
    pcm = synthesize_cue(kind, sample_rate=CUE_SAMPLE_RATE)
    expected_len = int(round(CUE_SAMPLE_RATE * expected_ms / 1000.0))
    assert pcm.ndim == 1
    assert pcm.dtype == np.float32
    assert pcm.shape == (expected_len,)
    assert np.all(np.isfinite(pcm))
    max_amp = float(np.max(np.abs(pcm)))
    assert 0.05 <= max_amp <= 0.25


def test_synthesize_cue_unknown_raises() -> None:
    with pytest.raises(ValueError):
        synthesize_cue("unknown")


def test_synthesize_cue_cached_returns_independent_copy() -> None:
    first = synthesize_cue("start", sample_rate=CUE_SAMPLE_RATE)
    first_copy = first.copy()
    first[:] = 0.0
    second = synthesize_cue("start", sample_rate=CUE_SAMPLE_RATE)
    assert second is not first
    assert np.array_equal(second, first_copy)


def test_trailing_silence_padding_160ms() -> None:
    samples = np.ones(1600, dtype=np.float32) * 0.25
    padded = pad_trailing_silence(samples, sample_rate=SAMPLE_RATE, silence_ms=160)
    assert padded.dtype == np.float32
    assert padded.shape == (1600 + TRAILING_SILENCE_SAMPLES,)
    assert TRAILING_SILENCE_SAMPLES == 2560
    assert np.all(padded[:1600] == 0.25)
    assert np.all(padded[1600:] == 0.0)


def test_energy_bands_output_shape_and_bounds() -> None:
    empty = compute_energy_bands(np.empty(0, dtype=np.float32))
    assert set(empty.keys()) == {"level", "low", "mid", "high"}
    assert all(v == 0.0 for v in empty.values())

    t = np.arange(480, dtype=np.float32) / float(SAMPLE_RATE)
    tone_low = 0.5 * np.sin(2.0 * np.pi * 200.0 * t)
    bands = compute_energy_bands(tone_low, sample_rate=SAMPLE_RATE)
    assert set(bands.keys()) == {"level", "low", "mid", "high"}
    for v in bands.values():
        assert 0.0 <= v <= 1.0
    assert bands["level"] > 0.5
    assert bands["low"] > bands["high"]
