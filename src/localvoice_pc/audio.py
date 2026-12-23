"""16kHz in-memory audio recorder, 3-band energy meter, and velvet pad chord cues."""

from __future__ import annotations

import io
import sys
import threading
import time
from typing import Any, Callable
import wave

import numpy as np

SAMPLE_RATE = 16000
CHANNELS = 1
SKIP_INITIAL_MS = 35
SKIP_INITIAL_SAMPLES = int(SAMPLE_RATE * SKIP_INITIAL_MS / 1000)  # 560 samples
TAIL_DRAIN_MS = 120
BAND_WINDOW_SAMPLES = 480  # ~30ms at 16kHz
CUE_SAMPLE_RATE = 44100


def _one_pole_lowpass(signal: np.ndarray, sample_rate: int, cutoff_hz: float = 950.0) -> np.ndarray:
    """Two-stage gentle RC lowpass filter implemented in pure numpy (no scipy needed)."""
    if signal.size == 0:
        return signal
    dt = 1.0 / float(sample_rate)
    rc = 1.0 / (2.0 * np.pi * float(cutoff_hz))
    alpha = dt / (rc + dt)

    def _pass(x: np.ndarray) -> np.ndarray:
        y = np.empty_like(x, dtype=np.float32)
        prev = 0.0
        a = float(alpha)
        b = 1.0 - a
        for i in range(x.shape[0]):
            prev = a * float(x[i]) + b * prev
            y[i] = prev
        return y

    return _pass(_pass(signal.astype(np.float32, copy=False)))


_CUE_PCM_CACHE: dict[tuple[str, int], np.ndarray] = {}
_CUE_WAV_CACHE: dict[tuple[str, int], bytes] = {}
_CUE_CACHE_LOCK = threading.Lock()
_AUDIO_WARMED = False
_AUDIO_WARM_LOCK = threading.Lock()


def _pcm_to_wav_bytes(pcm: np.ndarray, sample_rate: int) -> bytes:
    """Convert float32 mono PCM in [-1, 1] to 16-bit PCM WAV bytes for winsound."""
    int16 = np.clip(pcm * 32767.0, -32768.0, 32767.0).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(int16.tobytes())
    return buf.getvalue()


def synthesize_cue(kind: str, sample_rate: int = CUE_SAMPLE_RATE) -> np.ndarray:
    """Synthesize warm velvet pad chord cues using pure numpy (cached per kind/rate).

    - start: Dmaj9/A (340ms), low-mid 220-370Hz, ~100ms swell, lowpass ~950Hz
    - stop:  D5/A    (300ms), low-mid 220-370Hz, ~100ms swell, lowpass ~950Hz
    - cancel: G/A    (240ms), low-mid 196-330Hz, ~100ms swell, lowpass ~950Hz
    """
    k = (kind or "start").strip().lower()
    sr = int(sample_rate)
    cache_key = (k, sr)
    with _CUE_CACHE_LOCK:
        cached = _CUE_PCM_CACHE.get(cache_key)
    if cached is not None:
        return cached.copy()

    if k == "start":
        duration_ms = 340
        # Dmaj9/A voiced warm in 220-370Hz: A3, D4, E4, F#4
        freqs = (220.0, 293.66, 329.63, 369.99)
        gains = (0.34, 0.28, 0.20, 0.18)
        peak = 0.20
    elif k == "stop":
        duration_ms = 300
        # D5/A voiced warm in 220-370Hz: A3, D4 (with subtle warm chorus + fifth cushion)
        freqs = (220.0, 293.66, 220.9)
        gains = (0.42, 0.40, 0.18)
        peak = 0.18
    elif k == "cancel":
        duration_ms = 240
        # G/A muted gentle resolve: A3, G3, B3, D4
        freqs = (196.0, 220.0, 246.94, 293.66)
        gains = (0.28, 0.30, 0.20, 0.22)
        peak = 0.16
    else:
        raise ValueError(f"Unknown cue kind: {kind!r}")

    n_samples = int(round(sr * duration_ms / 1000.0))
    t = np.arange(n_samples, dtype=np.float32) / float(sr)
    wave_buf = np.zeros(n_samples, dtype=np.float32)

    for freq, gain in zip(freqs, gains):
        # Soft velvet tone: fundamental + subtle 2nd/3rd warm overtones + tiny detune shimmer
        phase = 2.0 * np.pi * freq * t
        voice = (
            np.sin(phase)
            + 0.16 * np.sin(2.0 * phase + 0.15)
            + 0.05 * np.sin(3.0 * phase + 0.4)
            + 0.18 * np.sin(2.0 * np.pi * (freq * 1.003) * t + 0.7)
        )
        wave_buf += float(gain) * voice.astype(np.float32)

    # ~100ms raised-cosine swell + smooth tail fade-out
    attack_n = min(int(round(sr * 0.100)), max(1, n_samples // 2))
    release_n = max(1, n_samples - attack_n)
    env = np.empty(n_samples, dtype=np.float32)
    env[:attack_n] = np.sin(np.linspace(0.0, np.pi / 2.0, attack_n, dtype=np.float32)) ** 2
    env[attack_n:] = np.cos(np.linspace(0.0, np.pi / 2.0, release_n, dtype=np.float32)) ** 2

    shaped = wave_buf * env
    filtered = _one_pole_lowpass(shaped, sr, cutoff_hz=950.0)
    max_abs = float(np.max(np.abs(filtered))) if filtered.size else 0.0
    if max_abs > 1e-6:
        filtered = filtered * (peak / max_abs)
    out = filtered.astype(np.float32)
    wav_bytes = _pcm_to_wav_bytes(out, sr)
    with _CUE_CACHE_LOCK:
        _CUE_PCM_CACHE[cache_key] = out
        _CUE_WAV_CACHE[cache_key] = wav_bytes
    return out.copy()


def warmup_audio() -> None:
    """Pre-synthesize cached cues and initialize PortAudio once off the UI path."""
    global _AUDIO_WARMED
    with _AUDIO_WARM_LOCK:
        if _AUDIO_WARMED:
            return
        for kind in ("start", "stop", "cancel"):
            try:
                synthesize_cue(kind, CUE_SAMPLE_RATE)
            except Exception:
                pass
        try:
            import sounddevice as sd

            sd.query_devices()
        except Exception:
            pass
        _AUDIO_WARMED = True


def play_cue(kind: str, *, blocking: bool = False) -> None:
    """Play a velvet pad chord cue without blocking or contending with PortAudio input."""
    k = (kind or "start").strip().lower()
    if sys.platform == "win32" and not blocking:
        try:
            import winsound

            cache_key = (k, CUE_SAMPLE_RATE)
            with _CUE_CACHE_LOCK:
                wav_bytes = _CUE_WAV_CACHE.get(cache_key)
            if wav_bytes is None:
                synthesize_cue(k, CUE_SAMPLE_RATE)
                with _CUE_CACHE_LOCK:
                    wav_bytes = _CUE_WAV_CACHE.get(cache_key)
            if wav_bytes is not None:
                winsound.PlaySound(wav_bytes, winsound.SND_MEMORY | winsound.SND_ASYNC)
                return
        except Exception:
            pass

    def _run() -> None:
        try:
            import sounddevice as sd

            pcm = synthesize_cue(k, CUE_SAMPLE_RATE)
            sd.play(pcm, samplerate=CUE_SAMPLE_RATE, blocking=True)
        except Exception:
            pass

    if blocking:
        _run()
    else:
        t = threading.Thread(target=_run, daemon=True, name=f"cue-{k}")
        t.start()


def compute_energy_bands(chunk: np.ndarray, sample_rate: int = SAMPLE_RATE) -> dict[str, float]:
    """Compute normalized RMS level and low/mid/high spectral band energies in [0.0, 1.0]."""
    if chunk is None or chunk.size == 0:
        return {"level": 0.0, "low": 0.0, "mid": 0.0, "high": 0.0}

    x = np.asarray(chunk, dtype=np.float32).reshape(-1)
    rms = float(np.sqrt(np.mean(x * x)))
    # Perceptual boost so normal speech spans ~0.25-0.85
    level = float(np.clip(np.tanh(rms * 9.0), 0.0, 1.0))

    if x.size < 32:
        return {"level": round(level, 4), "low": round(level, 4), "mid": round(level, 4), "high": round(level, 4)}

    window = np.hanning(x.size).astype(np.float32)
    spec = np.abs(np.fft.rfft(x * window))
    freqs = np.fft.rfftfreq(x.size, d=1.0 / float(sample_rate))

    def _band(f_lo: float, f_hi: float) -> float:
        mask = (freqs >= f_lo) & (freqs < f_hi)
        if not np.any(mask):
            return 0.0
        val = float(np.sqrt(np.mean(spec[mask] ** 2))) / max(1.0, float(x.size) * 0.25)
        return float(np.clip(np.tanh(val * 12.0), 0.0, 1.0))

    low = _band(60.0, 350.0)
    mid = _band(350.0, 2000.0)
    high = _band(2000.0, 7500.0)

    return {
        "level": round(level, 4),
        "low": round(low, 4),
        "mid": round(mid, 4),
        "high": round(high, 4),
    }


def zero_buffer(buf: np.ndarray | None) -> None:
    """Securely zero out an in-memory PCM buffer."""
    if buf is None:
        return
    try:
        buf.fill(0.0)
    except Exception:
        pass


class AudioRecorder:
    """In-memory 16kHz mono float32 microphone recorder with gentle chime skip & tail drain."""

    def __init__(
        self,
        sample_rate: int = SAMPLE_RATE,
        skip_initial_ms: int = SKIP_INITIAL_MS,
        tail_drain_ms: int = TAIL_DRAIN_MS,
        on_level: Callable[[dict[str, float]], None] | None = None,
        on_chunk: Callable[[np.ndarray], None] | None = None,
        on_vad_endpoint: Callable[[str], None] | None = None,
    ) -> None:
        self.sample_rate = sample_rate
        self.skip_initial_samples = int(round(sample_rate * skip_initial_ms / 1000.0))
        self.tail_drain_ms = max(0, int(tail_drain_ms))
        self.on_level = on_level
        self.on_chunk = on_chunk
        self.on_vad_endpoint = on_vad_endpoint
        self._vad_enabled = False
        self._vad_silence_ms = 1800
        self._vad_threshold = 0.008
        self._vad_idle_timeout_ms = 20000
        self._vad_speech_ms = 0.0
        self._vad_silence_acc_ms = 0.0
        self._vad_rms_ema = 0.0
        self._vad_speech_detected = False
        self._vad_fired = False
        self._lock = threading.Lock()
        self._stream = None
        self._chunks: list[np.ndarray] = []
        self._skipped = 0
        self._recording = False
        self._started_at = 0.0
        self._last_level_emit = 0.0
        self._pending_meter = np.empty(0, dtype=np.float32)

    def configure_vad(
        self,
        *,
        enabled: bool = False,
        silence_ms: int = 1800,
        threshold: float = 0.008,
        idle_timeout_ms: int = 20000,
    ) -> None:
        with self._lock:
            self._vad_enabled = bool(enabled)
            self._vad_silence_ms = max(500, min(4000, int(silence_ms)))
            self._vad_threshold = max(0.003, min(0.12, float(threshold)))
            self._vad_idle_timeout_ms = 0 if int(idle_timeout_ms) <= 0 else max(5000, int(idle_timeout_ms))

    @property
    def is_recording(self) -> bool:
        with self._lock:
            return self._recording

    def start(self) -> None:
        import sounddevice as sd

        with self._lock:
            if self._recording:
                return
            self._clear_chunks_locked()
            self._skipped = 0
            self._pending_meter = np.empty(0, dtype=np.float32)
            self._started_at = time.monotonic()
            self._last_level_emit = 0.0
            self._vad_speech_ms = 0.0
            self._vad_silence_acc_ms = 0.0
            self._vad_rms_ema = 0.0
            self._vad_speech_detected = False
            self._vad_fired = False
            self._recording = True

            self._stream = sd.InputStream(
                samplerate=self.sample_rate,
                channels=CHANNELS,
                dtype="float32",
                blocksize=BAND_WINDOW_SAMPLES,
                callback=self._callback,
            )
            self._stream.start()

    def _callback(self, indata: np.ndarray, frames: int, time_info, status) -> None:  # noqa: ARG002
        mono = np.asarray(indata[:, 0], dtype=np.float32).copy()
        emit_payload = None
        chunk_cb = None
        vad_reason: str | None = None

        with self._lock:
            if not self._recording:
                zero_buffer(mono)
                return

            # Skip initial chime bleed window so start chime never leaks into ASR audio
            if self._skipped < self.skip_initial_samples:
                need = self.skip_initial_samples - self._skipped
                if mono.size <= need:
                    self._skipped += mono.size
                    zero_buffer(mono)
                    return
                self._skipped += need
                trimmed = mono[need:].copy()
                zero_buffer(mono)
                mono = trimmed

            self._chunks.append(mono)
            if self.on_chunk is not None and mono.size > 0:
                chunk_cb = self.on_chunk
                chunk_copy = mono.copy()
            else:
                chunk_copy = None

            now = time.monotonic()
            if self.on_level is not None and (now - self._last_level_emit) >= 0.028:
                self._last_level_emit = now
                emit_payload = compute_energy_bands(mono, self.sample_rate)

            if self._vad_enabled and not self._vad_fired and self.on_vad_endpoint is not None and mono.size > 0:
                chunk_ms = (float(mono.size) / float(self.sample_rate)) * 1000.0
                rms = float(np.sqrt(np.mean(mono * mono)))
                # Smooth short syllable dips and apply hysteresis (keep-alive threshold is 0.65x onset).
                self._vad_rms_ema = 0.45 * rms + 0.55 * self._vad_rms_ema
                active_thr = self._vad_threshold * (0.65 if self._vad_speech_detected else 1.0)
                if rms >= active_thr or self._vad_rms_ema >= active_thr:
                    self._vad_speech_ms += chunk_ms
                    self._vad_silence_acc_ms = 0.0
                    if self._vad_speech_ms >= 240.0:
                        self._vad_speech_detected = True
                elif self._vad_speech_detected:
                    self._vad_silence_acc_ms += chunk_ms
                    if self._vad_silence_acc_ms >= float(self._vad_silence_ms):
                        self._vad_fired = True
                        vad_reason = "speech_end"
                elif self._vad_idle_timeout_ms > 0:
                    elapsed_ms = (now - self._started_at) * 1000.0
                    if elapsed_ms >= float(self._vad_idle_timeout_ms):
                        self._vad_fired = True
                        vad_reason = "idle_timeout"

        if chunk_cb is not None and chunk_copy is not None:
            try:
                chunk_cb(chunk_copy)
            except Exception:
                pass

        if emit_payload is not None and self.on_level is not None:
            try:
                self.on_level(emit_payload)
            except Exception:
                pass

        if vad_reason is not None and self.on_vad_endpoint is not None:
            cb = self.on_vad_endpoint
            threading.Thread(
                target=cb,
                args=(vad_reason,),
                daemon=True,
                name=f"vad-{vad_reason}",
            ).start()

    def stop(self) -> np.ndarray:
        """Stop recording, drain trailing audio briefly, return float32 PCM, and zero internal buffers."""
        with self._lock:
            is_active = self._recording and self._stream is not None
        if is_active and self.tail_drain_ms > 0:
            time.sleep(self.tail_drain_ms / 1000.0)

        stream = None
        with self._lock:
            if not self._recording and not self._chunks:
                return np.empty(0, dtype=np.float32)
            self._recording = False
            stream = self._stream
            self._stream = None

        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass

        with self._lock:
            if not self._chunks:
                return np.empty(0, dtype=np.float32)
            audio = np.concatenate(self._chunks).astype(np.float32, copy=True)
            self._clear_chunks_locked()
            return audio

    def cancel(self) -> None:
        """Abort recording and zero out all captured audio immediately."""
        stream = None
        with self._lock:
            self._recording = False
            stream = self._stream
            self._stream = None
            self._clear_chunks_locked()

        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass

    def _clear_chunks_locked(self) -> None:
        for chunk in self._chunks:
            zero_buffer(chunk)
        self._chunks.clear()
        zero_buffer(self._pending_meter)
        self._pending_meter = np.empty(0, dtype=np.float32)
