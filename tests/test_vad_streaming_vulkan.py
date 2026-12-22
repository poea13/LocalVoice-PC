"""Tests for VAD endpointing, Paraformer-Streaming metadata, UI mode config, and bundled Vulkan runtime."""

from __future__ import annotations

import re
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from localvoice_pc.audio import AudioRecorder, SAMPLE_RATE
from localvoice_pc.config import ConfigStore, find_vulkan_lib_dir, is_vulkan_available
from localvoice_pc.models import MODEL_SPECS, PARAFORMER_STREAMING_SPEC, download_model, get_all_models_status

_HEX64 = re.compile(r"^[0-9a-f]{64}$")


def test_bundled_vulkan_runtime_is_lean_and_found() -> None:
    vk_dir = find_vulkan_lib_dir()
    assert vk_dir is not None
    assert (vk_dir / "ggml-vulkan.dll").exists()
    assert (vk_dir / "llama.dll").exists()
    assert (vk_dir / "ggml-base.dll").exists()
    assert (vk_dir / "ggml.dll").exists()
    if "vendor" in str(vk_dir):
        names = {p.name.lower() for p in vk_dir.glob("*.dll")}
        assert "vulkan-1.dll" not in names
        cpu_dlls = [n for n in names if n.startswith("ggml-cpu-")]
        assert cpu_dlls == ["ggml-cpu-x64.dll"]
    assert isinstance(is_vulkan_available(), bool)


def test_paraformer_streaming_spec_and_model_specs_preserved(tmp_path: Path) -> None:
    assert set(MODEL_SPECS.keys()) == {"sensevoice", "paraformer", "firered", "qwen3"}
    assert PARAFORMER_STREAMING_SPEC.model_type == "paraformer_streaming"
    assert len(PARAFORMER_STREAMING_SPEC.ms_files) == 3
    for fspec in PARAFORMER_STREAMING_SPEC.ms_files:
        assert fspec.url.startswith("https://modelscope.cn/")
        assert _HEX64.match(fspec.sha256)
    all_status = get_all_models_status(models_dir=tmp_path)
    assert "paraformer_streaming" in all_status


def test_download_model_never_deletes_local_qwen_vulkan(tmp_path: Path) -> None:
    fake_dir = tmp_path / "qwen3_17b_vulkan"
    fake_dir.mkdir(parents=True)
    sentinel = fake_dir / "qwen3_asr_llm.q8_0.gguf"
    sentinel.write_bytes(b"ok")
    with pytest.raises(ValueError):
        download_model("qwen3_17b_vulkan", models_dir=tmp_path)
    assert sentinel.exists()


def test_config_validates_simple_pro_and_vad_bounds(tmp_path: Path) -> None:
    store = ConfigStore(data_dir=tmp_path)
    cfg = store.update_config(
        {
            "ui_mode": "pro",
            "auto_vad": True,
            "vad_continuous": True,
            "vad_silence_ms": 100,
            "vad_threshold": 0.99,
            "active_model": "paraformer_streaming",
        }
    )
    assert cfg.ui_mode == "pro"
    assert cfg.auto_vad is True
    assert cfg.vad_continuous is True
    assert cfg.vad_silence_ms == 500
    assert cfg.vad_threshold == 0.12
    assert cfg.active_model == "paraformer_streaming"

    with pytest.raises(ValueError):
        store.update_config({"ui_mode": "invalid"})


def test_audio_recorder_vad_fires_speech_end() -> None:
    evt = threading.Event()
    reasons: list[str] = []

    def _on_vad(reason: str) -> None:
        reasons.append(reason)
        evt.set()

    rec = AudioRecorder(skip_initial_ms=0, on_vad_endpoint=_on_vad)
    rec.configure_vad(enabled=True, silence_ms=500, threshold=0.008, idle_timeout_ms=10000)
    with rec._lock:
        rec._recording = True
        rec._started_at = time.monotonic()

    # 300ms loud speech (480 samples = 30ms per chunk; requires >=240ms)
    speech = np.full((480, 1), 0.1, dtype=np.float32)
    for _ in range(10):
        rec._callback(speech, 480, None, None)
    assert not evt.is_set()

    # 780ms silence (covers EMA hysteresis tail + 500ms silence_ms) should trigger speech_end
    silence = np.zeros((480, 1), dtype=np.float32)
    for _ in range(26):
        rec._callback(silence, 480, None, None)

    assert evt.wait(timeout=1.5)
    assert reasons == ["speech_end"]
    rec.cancel()


def test_audio_recorder_vad_idle_timeout() -> None:
    evt = threading.Event()
    reasons: list[str] = []

    def _on_vad(reason: str) -> None:
        reasons.append(reason)
        evt.set()

    rec = AudioRecorder(skip_initial_ms=0, on_vad_endpoint=_on_vad)
    rec.configure_vad(enabled=True, silence_ms=500, threshold=0.02, idle_timeout_ms=5000)
    with rec._lock:
        rec._recording = True
        rec._started_at = time.monotonic() - 6.0

    silence = np.zeros((480, 1), dtype=np.float32)
    rec._callback(silence, 480, None, None)
    assert evt.wait(timeout=1.5)
    assert reasons == ["idle_timeout"]
    rec.cancel()


def test_audio_recorder_vad_continuous_disables_idle_timeout() -> None:
    evt = threading.Event()
    rec = AudioRecorder(skip_initial_ms=0, on_vad_endpoint=lambda _r: evt.set())
    rec.configure_vad(enabled=True, silence_ms=500, threshold=0.02, idle_timeout_ms=0)
    with rec._lock:
        rec._recording = True
        rec._started_at = time.monotonic() - 120.0

    silence = np.zeros((480, 1), dtype=np.float32)
    for _ in range(5):
        rec._callback(silence, 480, None, None)
    assert not evt.wait(timeout=0.15)
    rec.cancel()
