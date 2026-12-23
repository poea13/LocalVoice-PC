"""FastAPI server strictly bound to 127.0.0.1:18765 with REST API, WS broadcast, and static UI."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
import queue
import sys
import threading
import time
from typing import Any, Callable

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
import numpy as np
from pydantic import BaseModel

from .asr import OfflineAsrEngine, normalize_arabic_digits
from .audio import AudioRecorder, play_cue, warmup_audio
from .config import (
    DEFAULT_HOST,
    DEFAULT_HOTWORDS,
    DEFAULT_PORT,
    ConfigStore,
    get_hardware_profile,
)
from .hotkey import (
    GlobalHotkeyManager,
    get_foreground_hwnd,
    is_external_valid_hwnd,
    paste_text_preserving_clipboard,
    type_unicode_text,
)
from .hotword_packs import HotwordPackStore
from .llm import (
    LLM_PRESETS,
    delete_ollama_model,
    ensure_ollama_running,
    get_ollama_status,
    install_ollama_winget,
    polish_text,
    pull_ollama_model,
    test_llm_connection,
    warm_ollama_model,
)
from .models import ALL_DOWNLOADABLE_SPECS, MODEL_SPECS, delete_model, download_model, get_all_models_status
from .security import PrivacyBlockedError, normalize_privacy_mode

def _resolve_web_dir() -> Path:
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        cand = Path(meipass) / "localvoice_pc" / "web"
        if cand.exists():
            return cand
    return Path(__file__).resolve().parent / "web"


WEB_DIR = _resolve_web_dir()

ALLOWED_ORIGINS = [
    f"http://127.0.0.1:{DEFAULT_PORT}",
    f"http://localhost:{DEFAULT_PORT}",
    f"http://[::1]:{DEFAULT_PORT}",
]


class PrivacyRequest(BaseModel):
    privacy_mode: str


class StopRecordRequest(BaseModel):
    auto_paste: bool | None = None


class ModelDownloadRequest(BaseModel):
    model_type: str
    source: str = "modelscope"
    custom_url: str | None = None


class ModelDeleteRequest(BaseModel):
    model_type: str
    confirm_external: bool = False


class OllamaPullRequest(BaseModel):
    model: str


class HotwordPackImportRequest(BaseModel):
    filename: str
    content: str


class HotwordPackToggleRequest(BaseModel):
    id: str
    enabled: bool


class HotwordPackDeleteRequest(BaseModel):
    id: str


class WsHub:
    """Thread-safe WebSocket client registry & JSON event broadcaster."""

    def __init__(self) -> None:
        self._clients: set[WebSocket] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._lock = threading.Lock()

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        with self._lock:
            self._loop = loop

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        with self._lock:
            self._clients.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        with self._lock:
            self._clients.discard(ws)

    async def broadcast_async(self, payload: dict[str, Any]) -> None:
        with self._lock:
            clients = list(self._clients)
        if not clients:
            return
        dead: list[WebSocket] = []
        for ws in clients:
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        if dead:
            with self._lock:
                for ws in dead:
                    self._clients.discard(ws)

    def broadcast(self, payload: dict[str, Any]) -> None:
        with self._lock:
            loop = self._loop
        if loop is None or loop.is_closed():
            return
        try:
            running = asyncio.get_running_loop()
            if running is loop:
                loop.create_task(self.broadcast_async(payload))
                return
        except RuntimeError:
            pass
        try:
            asyncio.run_coroutine_threadsafe(self.broadcast_async(payload), loop)
        except Exception:
            pass


class VoiceController:
    """Orchestrates recording, offline ASR, Gemma 4 / LLM polishing, hotkeys, and WS events."""

    def __init__(self, config_store: ConfigStore | None = None) -> None:
        self.store = config_store or ConfigStore()
        self.hotword_packs = HotwordPackStore(data_dir=self.store.data_dir)
        self.ws_hub = WsHub()
        self.asr = OfflineAsrEngine(
            model_type=self.store.get_config().active_model,
            num_threads=self.store.get_config().asr_threads,
        )
        self.recorder = AudioRecorder(
            on_level=self._on_audio_level,
            on_chunk=self._on_audio_chunk,
            on_vad_endpoint=self._on_vad_endpoint,
        )
        self._state_lock = threading.Lock()
        self._recording_state = "idle"  # idle | recording | processing
        self._state_listeners: list[Callable[[str], None]] = []
        self._downloading_models: set[str] = set()
        self._hardware_cache = get_hardware_profile()
        self._last_external_hwnd: int = 0
        self._focus_stop = threading.Event()
        self._stream_queue: queue.Queue[np.ndarray | None] | None = None
        self._stream_session: Any = None
        self._stream_thread: threading.Thread | None = None
        self._stream_last_emit: str = ""
        self._stream_committed_text: str = ""
        self._stream_typed_any: bool = False
        self._stream_alt_released: bool = False
        self._continuous_active: bool = False
        self._last_continuous_event: str = ""
        self._cache_lock = threading.Lock()
        self._models_status_cache: tuple[float, dict[str, Any]] | None = None
        self._ollama_status_cache: tuple[float, str, dict[str, Any]] | None = None
        cfg = self.store.get_config()
        self.hotkeys = GlobalHotkeyManager(
            hotkey=cfg.hotkey,
            capture_mode=cfg.capture_mode,
            on_start=self._hotkey_start,
            on_stop=self._hotkey_stop,
            on_toggle=self._hotkey_toggle,
            on_cancel=self._hotkey_cancel,
        )

    @property
    def recording_state(self) -> str:
        with self._state_lock:
            return self._recording_state

    def add_state_listener(self, callback: Callable[[str], None]) -> None:
        with self._state_lock:
            if callback not in self._state_listeners:
                self._state_listeners.append(callback)

    def _notify_state_listeners(self, state: str) -> None:
        with self._state_lock:
            listeners = list(self._state_listeners)
        for cb in listeners:
            try:
                cb(state)
            except Exception:
                pass

    def _set_state(self, state: str, extra: dict[str, Any] | None = None) -> None:
        with self._state_lock:
            self._recording_state = state
        msg: dict[str, Any] = {"type": "state_changed", "recording_state": state}
        if extra:
            msg.update(extra)
        self.ws_hub.broadcast(msg)
        self._notify_state_listeners(state)

    def _on_audio_level(self, bands: dict[str, float]) -> None:
        self.ws_hub.broadcast(
            {
                "type": "audio_level",
                "level": bands.get("level", 0.0),
                "low": bands.get("low", 0.0),
                "mid": bands.get("mid", 0.0),
                "high": bands.get("high", 0.0),
                "state": self.recording_state,
            }
        )

    def _on_audio_chunk(self, chunk: np.ndarray) -> None:
        q = self._stream_queue
        if q is not None:
            try:
                q.put_nowait(chunk)
            except Exception:
                pass

    def _on_vad_endpoint(self, reason: str) -> None:
        cfg = self.store.get_config()
        if not cfg.auto_vad:
            return
        if self.recording_state != "recording":
            return
        if reason == "idle_timeout":
            if self._continuous_active:
                return
            self.cancel_recording()
            return
        if reason == "speech_end":
            keep_open = self._continuous_active and cfg.vad_continuous and cfg.auto_vad
            self._last_continuous_event = f"vad_speech_end(keep={keep_open})"
            self.stop_recording(from_vad=True)
            if keep_open and self._continuous_active and self.recording_state == "idle":
                # Retry reopening mic briefly in case Windows MME releases device slightly slowly.
                for delay in (0.08, 0.2, 0.35):
                    time.sleep(delay)
                    if not self._continuous_active or self.recording_state != "idle":
                        break
                    res = self.start_recording(from_continuous=True)
                    if res.get("ok"):
                        self._last_continuous_event = "vad_reopened_ok"
                        break
                    self._last_continuous_event = f"vad_reopen_err:{res.get('error','')}"

    def _start_streaming_session(self, cfg: Any) -> None:
        self._stop_streaming_session(discard=True)
        if cfg.active_model != "paraformer_streaming":
            return
        q: queue.Queue[np.ndarray | None] = queue.Queue(maxsize=1200)
        self._stream_queue = q
        self._stream_last_emit = ""
        self._stream_committed_text = ""
        self._stream_typed_any = False
        self._stream_alt_released = False
        model_type = cfg.active_model
        threads = cfg.asr_threads
        live_type = bool(cfg.auto_paste) and not (cfg.llm_enabled and cfg.llm_polish_mode != "RAW")

        def _worker() -> None:
            # Load lazily INSIDE the worker thread so the mic opens immediately with zero clipped start.
            try:
                sess = self.asr.create_online_session(model_type=model_type, num_threads=threads)
            except Exception:
                return
            if sess is None:
                return
            if self._stream_queue is not q:
                return
            self._stream_session = sess
            while True:
                item = q.get()
                if item is None:
                    break
                try:
                    partial = sess.feed(item)
                    if partial and partial != self._stream_last_emit:
                        self._stream_last_emit = partial
                        self.ws_hub.broadcast({"type": "partial_transcript", "text": partial})
                        if live_type and len(partial) > len(self._stream_committed_text):
                            delta = partial[len(self._stream_committed_text) :]
                            if delta:
                                release = not self._stream_alt_released
                                if type_unicode_text(delta, target_hwnd=self._last_external_hwnd, release_alt=release):
                                    self._stream_alt_released = True
                                    self._stream_committed_text = partial
                                    self._stream_typed_any = True
                except Exception:
                    pass

        t = threading.Thread(target=_worker, daemon=True, name="asr-stream-worker")
        self._stream_thread = t
        t.start()

    def _stop_streaming_session(self, *, discard: bool = False) -> dict[str, Any] | None:
        q = self._stream_queue
        t = self._stream_thread
        sess = self._stream_session
        self._stream_queue = None
        self._stream_thread = None
        self._stream_session = None
        if q is not None:
            try:
                q.put_nowait(None)
            except Exception:
                pass
        if t is not None and t.is_alive():
            t.join(timeout=2.0)
        if sess is None or discard:
            return None
        try:
            return sess.finish()
        except Exception:
            return None

    def invalidate_caches(self, *, models: bool = False, ollama: bool = False) -> None:
        with self._cache_lock:
            if models:
                self._models_status_cache = None
            if ollama:
                self._ollama_status_cache = None

    def _get_models_status_cached(self, *, force: bool = False, ttl_sec: float = 3.0) -> dict[str, Any]:
        now = time.monotonic()
        if not force:
            with self._cache_lock:
                if self._models_status_cache is not None and (now - self._models_status_cache[0]) < ttl_sec:
                    return self._models_status_cache[1]
        data = get_all_models_status()
        with self._cache_lock:
            self._models_status_cache = (now, data)
        return data

    def _get_ollama_status_cached(
        self,
        endpoint: str,
        *,
        force: bool = False,
        ttl_sec: float = 5.0,
        timeout_sec: float = 0.5,
    ) -> dict[str, Any]:
        now = time.monotonic()
        if not force:
            with self._cache_lock:
                if (
                    self._ollama_status_cache is not None
                    and self._ollama_status_cache[1] == endpoint
                    and (now - self._ollama_status_cache[0]) < ttl_sec
                ):
                    return self._ollama_status_cache[2]
        data = get_ollama_status(endpoint, timeout_sec=timeout_sec)
        with self._cache_lock:
            self._ollama_status_cache = (now, endpoint, data)
        return data

    def get_state_snapshot(self) -> dict[str, Any]:
        cfg = self.store.get_config()
        ollama_ep = cfg.llm_base_url if ":11434" in (cfg.llm_base_url or "") else "http://127.0.0.1:11434"
        return {
            "config": cfg.to_public_dict(),
            "hardware": self._hardware_cache,
            "models_status": self._get_models_status_cached(),
            "ollama_status": self._get_ollama_status_cached(ollama_ep, timeout_sec=0.5),
            "recording_state": self.recording_state,
            "continuous_active": self._continuous_active,
            "last_continuous_event": self._last_continuous_event,
            "history": self.store.load_history(),
            "api_key_masks": self.store.get_api_key_masks(),
            "llm_presets": list(LLM_PRESETS.values()),
            "default_hotwords": DEFAULT_HOTWORDS,
        }

    def start_recording(self, *, from_continuous: bool = False) -> dict[str, Any]:
        cfg = self.store.get_config()
        with self._state_lock:
            if self._recording_state == "recording":
                return {"ok": True, "recording_state": "recording"}
            if self._recording_state == "processing":
                return {"ok": False, "recording_state": "processing", "error": "Busy processing previous utterance."}
            self._recording_state = "recording"

        if not from_continuous:
            self._continuous_active = bool(cfg.auto_vad and cfg.vad_continuous and cfg.capture_mode == "toggle")
            self._last_continuous_event = f"manual_start(cont={self._continuous_active})"
            if cfg.sound_cues:
                play_cue("start")

        self.recorder.configure_vad(
            enabled=cfg.auto_vad and cfg.capture_mode == "toggle",
            silence_ms=cfg.vad_silence_ms,
            threshold=cfg.vad_threshold,
            idle_timeout_ms=0 if self._continuous_active else 20000,
        )
        # Start microphone FIRST so zero opening syllables are ever lost while a model warms up.
        try:
            self.recorder.start()
        except Exception as exc:
            self._continuous_active = False
            self._set_state("idle", {"continuous_active": False})
            return {"ok": False, "recording_state": "idle", "error": f"Microphone error: {exc}"}

        self._start_streaming_session(cfg)
        self.ws_hub.broadcast({"type": "partial_transcript", "text": ""})
        self.ws_hub.broadcast(
            {"type": "state_changed", "recording_state": "recording", "continuous_active": self._continuous_active}
        )
        self._notify_state_listeners("recording")
        return {"ok": True, "recording_state": "recording", "continuous_active": self._continuous_active}

    def cancel_recording(self) -> dict[str, Any]:
        cfg = self.store.get_config()
        self._continuous_active = False
        self.recorder.cancel()
        self._stop_streaming_session(discard=True)
        if cfg.sound_cues:
            play_cue("cancel")
        self._set_state("idle", {"continuous_active": False})
        self.ws_hub.broadcast({"type": "partial_transcript", "text": ""})
        self.ws_hub.broadcast(
            {"type": "audio_level", "level": 0.0, "low": 0.0, "mid": 0.0, "high": 0.0, "state": "idle"}
        )
        return {"ok": True, "recording_state": "idle"}

    def stop_recording(self, auto_paste_override: bool | None = None, *, from_vad: bool = False) -> dict[str, Any]:
        # Atomic guard prevents VAD endpoint + manual hotkey from double-stopping or racing.
        if not from_vad:
            self._continuous_active = False
            self._last_continuous_event = "manual_stop"
        with self._state_lock:
            if self._recording_state != "recording":
                return {
                    "ok": True,
                    "raw_text": "",
                    "final_text": "",
                    "asr_ms": 0.0,
                    "polish_ms": 0.0,
                    "endpoint_scope": "LOCAL_BYPASS",
                    "warning": "",
                }
            self._recording_state = "processing"
        cfg = self.store.get_config()
        audio = self.recorder.stop()
        stream_active = self._stream_queue is not None or self._stream_session is not None
        if cfg.sound_cues and (not from_vad or not self._continuous_active):
            play_cue("stop")

        if audio.size == 0 and not stream_active:
            self._set_state("idle")
            return {
                "ok": True,
                "raw_text": "",
                "final_text": "",
                "asr_ms": 0.0,
                "polish_ms": 0.0,
                "endpoint_scope": "LOCAL_BYPASS",
                "warning": "No audio captured.",
            }

        self.ws_hub.broadcast({"type": "state_changed", "recording_state": "processing"})
        self._notify_state_listeners("processing")
        self.ws_hub.broadcast(
            {"type": "audio_level", "level": 0.0, "low": 0.0, "mid": 0.0, "high": 0.0, "state": "processing"}
        )

        effective_hw = self.hotword_packs.get_merged_hotwords(cfg.hotwords)
        warning = ""
        try:
            try:
                stream_res = self._stop_streaming_session(discard=False) if stream_active else None
                if stream_res is not None:
                    asr_res = stream_res
                else:
                    # Keep hotwords strictly for LLM polish (not Qwen3-ASR system prompt)
                    # to prevent 400-char verbatim hotword-list hallucinations on short/quiet clips.
                    asr_res = self.asr.transcribe(
                        audio,
                        model_type=cfg.active_model,
                        num_threads=cfg.asr_threads,
                        use_vulkan=cfg.use_vulkan,
                        hotwords="",
                    )
                raw_text = str(asr_res.get("text") or "").strip()
                if cfg.force_arabic_digits and raw_text:
                    raw_text = normalize_arabic_digits(raw_text)
                asr_ms = float(asr_res.get("asr_ms") or 0.0)
            finally:
                audio.fill(0.0)

            final_text = raw_text
            polish_ms = 0.0
            endpoint_scope = "LOCAL_BYPASS"

            if raw_text and cfg.llm_enabled and cfg.llm_polish_mode != "RAW":
                if ":11434" in (cfg.llm_base_url or ""):
                    ensure_ollama_running(cfg.llm_base_url, wait_sec=8.0, use_vulkan=cfg.use_vulkan)
                api_key = self.store.get_api_key(cfg.llm_preset)
                polish_res = polish_text(
                    raw_text,
                    base_url=cfg.llm_base_url,
                    model=cfg.llm_model,
                    privacy_mode=cfg.privacy_mode,
                    polish_mode=cfg.llm_polish_mode,
                    custom_prompt=cfg.llm_custom_prompt,
                    hotwords=effective_hw,
                    api_key=api_key,
                    preset_id=cfg.llm_preset,
                    timeout_sec=cfg.llm_timeout_sec,
                )
                final_text = str(polish_res.get("text") or raw_text).strip()
                if cfg.force_arabic_digits and final_text:
                    final_text = normalize_arabic_digits(final_text)
                polish_ms = float(polish_res.get("polish_ms") or 0.0)
                endpoint_scope = str(polish_res.get("endpoint_scope") or "LOCAL_BYPASS")
                warning = str(polish_res.get("warning") or "")
                if ":11434" in (cfg.llm_base_url or "") and not warning:
                    threading.Thread(
                        target=warm_ollama_model,
                        args=(cfg.llm_base_url, cfg.llm_model),
                        kwargs={"keep_alive": "30m"},
                        daemon=True,
                        name="ollama-keepalive",
                    ).start()

            should_paste = cfg.auto_paste if auto_paste_override is None else bool(auto_paste_override)
            already_typed = self._stream_typed_any
            committed = self._stream_committed_text
            self._stream_typed_any = False
            self._stream_committed_text = ""
            if final_text and should_paste:
                if already_typed and not (cfg.llm_enabled and cfg.llm_polish_mode != "RAW"):
                    # Only append remaining tail delta so live-typed words are never doubled.
                    if len(final_text) > len(committed):
                        tail_delta = final_text[len(committed) :]
                        if tail_delta:
                            type_unicode_text(tail_delta, target_hwnd=self._last_external_hwnd, release_alt=False)
                else:
                    paste_text_preserving_clipboard(final_text, target_hwnd=self._last_external_hwnd)

            entry = {
                "raw_text": raw_text,
                "final_text": final_text,
                "asr_ms": asr_ms,
                "polish_ms": polish_ms,
                "endpoint_scope": endpoint_scope,
                "model_type": cfg.active_model,
                "polish_mode": cfg.llm_polish_mode if cfg.llm_enabled else "RAW",
                "warning": warning,
            }
            if raw_text or final_text:
                self.store.append_history(entry)

            self.ws_hub.broadcast({"type": "transcript", **entry})
            return {"ok": True, **entry}
        except Exception as exc:
            err = f"ASR error: {exc}"
            self.ws_hub.broadcast(
                {
                    "type": "transcript",
                    "raw_text": "",
                    "final_text": "",
                    "asr_ms": 0.0,
                    "polish_ms": 0.0,
                    "endpoint_scope": "LOCAL_BYPASS",
                    "warning": err,
                }
            )
            return {
                "ok": False,
                "raw_text": "",
                "final_text": "",
                "asr_ms": 0.0,
                "polish_ms": 0.0,
                "endpoint_scope": "LOCAL_BYPASS",
                "warning": err,
            }
        finally:
            self._set_state("idle")

    def start_model_download(
        self,
        model_type: str,
        source: str = "modelscope",
        custom_url: str | None = None,
        *,
        privacy_mode: str = "STRICT_LOCAL",
    ) -> dict[str, Any]:
        mt = (model_type or "").strip().lower()
        if mt not in ALL_DOWNLOADABLE_SPECS:
            raise ValueError(f"Unknown model_type: {model_type!r}")
        if custom_url and normalize_privacy_mode(privacy_mode) != "CUSTOM_API":
            raise PrivacyBlockedError(
                "Custom download URLs are only allowed in CUSTOM_API privacy mode."
            )
        with self._state_lock:
            if mt in self._downloading_models:
                return {"ok": True, "status": "already_downloading", "model_type": mt}
            self._downloading_models.add(mt)

        def _worker() -> None:
            def _progress(pct: int, msg: str) -> None:
                self.ws_hub.broadcast(
                    {"type": "model_progress", "model_type": mt, "percent": pct, "message": msg}
                )

            try:
                _progress(1, f"Starting {mt} download ({source})...")
                download_model(mt, source=source, custom_url=custom_url, progress_cb=_progress)
                self.invalidate_caches(models=True)
                self.ws_hub.broadcast(
                    {
                        "type": "state_changed",
                        "recording_state": self.recording_state,
                        "models_status": self._get_models_status_cached(force=True),
                    }
                )
            except Exception as exc:
                self.ws_hub.broadcast(
                    {"type": "model_progress", "model_type": mt, "percent": -1, "message": f"Download failed: {exc}"}
                )
            finally:
                with self._state_lock:
                    self._downloading_models.discard(mt)

        threading.Thread(target=_worker, daemon=True, name=f"dl-{mt}").start()
        return {"ok": True, "status": "started", "model_type": mt, "source": source}

    def _hotkey_start(self) -> None:
        self.start_recording()

    def _hotkey_stop(self) -> None:
        if self.recording_state == "recording":
            self.stop_recording()

    def _hotkey_toggle(self) -> None:
        if self.recording_state == "recording":
            self.stop_recording()
        elif self.recording_state == "processing" and self._continuous_active:
            self._continuous_active = False
            self._last_continuous_event = "manual_hangup_while_processing"
            if self.store.get_config().sound_cues:
                play_cue("stop")
            self.ws_hub.broadcast(
                {"type": "state_changed", "recording_state": self.recording_state, "continuous_active": False}
            )
        elif self.recording_state == "idle":
            self.start_recording()

    def _hotkey_cancel(self) -> None:
        if self.recording_state == "recording":
            self.cancel_recording()


def create_app(controller: VoiceController | None = None, *, enable_hotkeys: bool = False) -> FastAPI:
    ctrl = controller or VoiceController()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        ctrl.ws_hub.bind_loop(asyncio.get_running_loop())
        if enable_hotkeys:
            ctrl.hotkeys.start()
            # Warm PortAudio + cached cues immediately so the very first toggle is instantaneous.
            threading.Thread(target=warmup_audio, daemon=True, name="audio-warmup").start()

            # Staggered sequential warmup avoids concurrent 7GB Vulkan loading on 4GB iGPUs.
            def _staggered_warmup() -> None:
                time.sleep(0.45)
                try:
                    cfg = ctrl.store.get_config()
                    ctrl.asr.ensure_loaded(
                        model_type=cfg.active_model,
                        num_threads=cfg.asr_threads,
                        use_vulkan=cfg.use_vulkan,
                    )
                except Exception:
                    pass
                time.sleep(0.25)
                try:
                    cfg = ctrl.store.get_config()
                    if cfg.llm_enabled and ":11434" in (cfg.llm_base_url or ""):
                        if ensure_ollama_running(cfg.llm_base_url, wait_sec=8.0, use_vulkan=cfg.use_vulkan):
                            warm_ollama_model(cfg.llm_base_url, cfg.llm_model, keep_alive="30m")
                            ctrl.invalidate_caches(ollama=True)
                except Exception:
                    pass

            threading.Thread(target=_staggered_warmup, daemon=True, name="staggered-warmup").start()

            def _track_focus() -> None:
                while not ctrl._focus_stop.is_set():
                    try:
                        hwnd = get_foreground_hwnd()
                        if is_external_valid_hwnd(hwnd):
                            ctrl._last_external_hwnd = hwnd
                    except Exception:
                        pass
                    ctrl._focus_stop.wait(0.25)

            ctrl._focus_stop.clear()
            threading.Thread(target=_track_focus, daemon=True, name="focus-tracker").start()
        try:
            yield
        finally:
            ctrl._focus_stop.set()
            if enable_hotkeys:
                ctrl.hotkeys.stop()
            ctrl.recorder.cancel()
            ctrl.asr.unload()

    app = FastAPI(title="LocalVoice PC API", version="0.1.0", lifespan=lifespan)
    app.state.controller = ctrl

    app.add_middleware(
        CORSMiddleware,
        allow_origins=ALLOWED_ORIGINS,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type"],
    )

    @app.middleware("http")
    async def security_guard_middleware(request: Request, call_next):
        if request.method == "POST" and request.url.path.startswith("/api/"):
            origin = request.headers.get("origin")
            if origin and origin not in ALLOWED_ORIGINS:
                return JSONResponse({"detail": "Cross-origin POST blocked."}, status_code=403)
            cl_raw = request.headers.get("content-length")
            if cl_raw:
                try:
                    cl_val = int(cl_raw)
                    if cl_val > 512 * 1024:
                        return JSONResponse({"detail": "Request payload too large (max 512 KB)."}, status_code=413)
                    if cl_val > 0:
                        ctype = (request.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
                        if ctype != "application/json":
                            return JSONResponse({"detail": "Content-Type must be application/json."}, status_code=415)
                except ValueError:
                    return JSONResponse({"detail": "Invalid Content-Length header."}, status_code=400)
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        return response

    @app.get("/api/health")
    async def api_health():
        return {"ok": True}

    @app.get("/api/state")
    async def api_state():
        return await asyncio.to_thread(ctrl.get_state_snapshot)

    @app.post("/api/config")
    async def api_config(request: Request):
        try:
            patch = await request.json()
            if not isinstance(patch, dict):
                raise ValueError("JSON body must be an object.")
            prev_cfg = ctrl.store.get_config()
            updated = ctrl.store.update_config(patch)
            if updated.hotkey != prev_cfg.hotkey or updated.capture_mode != prev_cfg.capture_mode:
                ctrl.hotkeys.update(updated.hotkey, updated.capture_mode)
            if updated.active_model != prev_cfg.active_model or updated.use_vulkan != prev_cfg.use_vulkan:
                ctrl.asr.unload()
                # Pre-warm newly selected model in background so first dictation has zero lag.
                def _rewarm() -> None:
                    try:
                        ctrl.asr.ensure_loaded(
                            model_type=updated.active_model,
                            num_threads=updated.asr_threads,
                            use_vulkan=updated.use_vulkan,
                        )
                    except Exception:
                        pass

                threading.Thread(target=_rewarm, daemon=True, name="asr-rewarm").start()
            llm_changed = (
                updated.llm_enabled != prev_cfg.llm_enabled
                or updated.llm_base_url != prev_cfg.llm_base_url
                or updated.llm_model != prev_cfg.llm_model
                or updated.use_vulkan != prev_cfg.use_vulkan
            )
            if llm_changed and updated.llm_enabled and ":11434" in (updated.llm_base_url or ""):
                ctrl.invalidate_caches(ollama=True)

                def _start_and_warm() -> None:
                    if ensure_ollama_running(updated.llm_base_url, wait_sec=8.0, use_vulkan=updated.use_vulkan):
                        warm_ollama_model(updated.llm_base_url, updated.llm_model, keep_alive="30m")
                        ctrl.invalidate_caches(ollama=True)

                threading.Thread(
                    target=_start_and_warm,
                    daemon=True,
                    name="ollama-autostart",
                ).start()
            masks = ctrl.store.get_api_key_masks()
            ctrl.ws_hub.broadcast(
                {
                    "type": "state_changed",
                    "recording_state": ctrl.recording_state,
                    "config": updated.to_public_dict(),
                    "api_key_masks": masks,
                }
            )
            return {
                "ok": True,
                "config": updated.to_public_dict(),
                "api_key_masks": masks,
            }
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/privacy")
    async def api_privacy(body: PrivacyRequest):
        try:
            mode = normalize_privacy_mode(body.privacy_mode)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        updated = ctrl.store.update_config({"privacy_mode": mode})
        ctrl.ws_hub.broadcast(
            {
                "type": "state_changed",
                "recording_state": ctrl.recording_state,
                "config": updated.to_public_dict(),
            }
        )
        return {"ok": True, "privacy_mode": updated.privacy_mode, "config": updated.to_public_dict()}

    @app.post("/api/record/start")
    async def api_record_start():
        return await asyncio.to_thread(ctrl.start_recording)

    @app.post("/api/record/stop")
    async def api_record_stop(body: StopRecordRequest | None = None):
        auto_paste = body.auto_paste if body is not None else None
        return await asyncio.to_thread(ctrl.stop_recording, auto_paste)

    @app.post("/api/record/cancel")
    async def api_record_cancel():
        return await asyncio.to_thread(ctrl.cancel_recording)

    @app.post("/api/models/download")
    async def api_models_download(body: ModelDownloadRequest):
        try:
            cfg = ctrl.store.get_config()
            return ctrl.start_model_download(
                body.model_type,
                source=body.source,
                custom_url=body.custom_url,
                privacy_mode=cfg.privacy_mode,
            )
        except (ValueError, PrivacyBlockedError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/models/delete")
    async def api_models_delete(body: ModelDeleteRequest):
        try:
            mt = body.model_type.strip().lower()
            status = delete_model(mt, allow_external=body.confirm_external)
            if ctrl.asr.loaded_model == mt:
                ctrl.asr.unload()
            ctrl.invalidate_caches(models=True)
            models_status = ctrl._get_models_status_cached(force=True)
            cfg = ctrl.store.get_config()
            if cfg.active_model == mt:
                fallback = next(
                    (
                        k
                        for k, v in models_status.items()
                        if v.get("installed") and k not in ("firered2_llm_8b", "whisper_large_v3_turbo")
                    ),
                    "sensevoice",
                )
                cfg = ctrl.store.update_config({"active_model": fallback})
            ctrl.ws_hub.broadcast(
                {
                    "type": "state_changed",
                    "recording_state": ctrl.recording_state,
                    "models_status": models_status,
                    "config": cfg.to_public_dict(),
                }
            )
            return {"ok": True, "model": status, "models_status": models_status, "config": cfg.to_public_dict()}
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/llm/test")
    async def api_llm_test(request: Request):
        body: dict[str, Any] = {}
        try:
            raw = await request.body()
            if raw:
                parsed = await request.json()
                if isinstance(parsed, dict):
                    body = parsed
        except Exception:
            body = {}

        cfg = ctrl.store.get_config()
        base_url = str(body.get("llm_base_url") or body.get("base_url") or cfg.llm_base_url)
        model = str(body.get("llm_model") or body.get("model") or cfg.llm_model)
        preset_id = str(body.get("llm_preset") or body.get("preset_id") or cfg.llm_preset)
        privacy_mode = str(body.get("privacy_mode") or cfg.privacy_mode)
        override_key = body.get("llm_api_key") or body.get("api_key")
        if override_key and "***" not in str(override_key):
            api_key = str(override_key).strip()
        else:
            api_key = ctrl.store.get_api_key(preset_id)

        result = await asyncio.to_thread(
            test_llm_connection,
            base_url=base_url,
            model=model,
            privacy_mode=privacy_mode,
            api_key=api_key,
            preset_id=preset_id,
            timeout_sec=min(30.0, cfg.llm_timeout_sec),
        )
        return result

    @app.get("/api/ollama/status")
    async def api_ollama_status():
        cfg = ctrl.store.get_config()
        ep = cfg.llm_base_url if ":11434" in (cfg.llm_base_url or "") else "http://127.0.0.1:11434"
        return await asyncio.to_thread(ctrl._get_ollama_status_cached, ep, force=True, timeout_sec=1.5)

    @app.post("/api/ollama/start")
    async def api_ollama_start():
        cfg = ctrl.store.get_config()
        ep = cfg.llm_base_url if ":11434" in (cfg.llm_base_url or "") else "http://127.0.0.1:11434"
        ok = await asyncio.to_thread(ensure_ollama_running, ep, wait_sec=10.0)
        ctrl.invalidate_caches(ollama=True)
        status = await asyncio.to_thread(ctrl._get_ollama_status_cached, ep, force=True, timeout_sec=1.5)
        ctrl.ws_hub.broadcast(
            {"type": "state_changed", "recording_state": ctrl.recording_state, "ollama_status": status}
        )
        return {"ok": ok, "ollama_status": status}

    @app.post("/api/ollama/install")
    async def api_ollama_install():
        with ctrl._state_lock:
            if "ollama" in ctrl._downloading_models:
                return {"ok": True, "status": "already_installing"}
            ctrl._downloading_models.add("ollama")

        def _worker() -> None:
            def _progress(pct: int, msg: str) -> None:
                ctrl.ws_hub.broadcast(
                    {"type": "model_progress", "model_type": "ollama", "percent": pct, "message": msg}
                )

            try:
                status = install_ollama_winget(progress_cb=_progress)
                ctrl.invalidate_caches(ollama=True)
                ctrl.ws_hub.broadcast(
                    {"type": "state_changed", "recording_state": ctrl.recording_state, "ollama_status": status}
                )
            except Exception as exc:
                ctrl.ws_hub.broadcast(
                    {"type": "model_progress", "model_type": "ollama", "percent": -1, "message": f"Install failed: {exc}"}
                )
            finally:
                with ctrl._state_lock:
                    ctrl._downloading_models.discard("ollama")

        threading.Thread(target=_worker, daemon=True, name="install-ollama").start()
        return {"ok": True, "status": "started"}

    @app.post("/api/ollama/pull")
    async def api_ollama_pull(body: OllamaPullRequest):
        model_name = (body.model or "").strip()
        if not model_name:
            raise HTTPException(status_code=400, detail="Model name is required.")
        cfg = ctrl.store.get_config()
        ep = cfg.llm_base_url if ":11434" in (cfg.llm_base_url or "") else "http://127.0.0.1:11434"
        with ctrl._state_lock:
            if model_name in ctrl._downloading_models:
                return {"ok": True, "status": "already_pulling", "model": model_name}
            ctrl._downloading_models.add(model_name)

        def _worker() -> None:
            def _progress(pct: int, msg: str) -> None:
                ctrl.ws_hub.broadcast(
                    {"type": "model_progress", "model_type": model_name, "percent": pct, "message": msg}
                )

            try:
                status = pull_ollama_model(model_name, endpoint=ep, progress_cb=_progress)
                ctrl.invalidate_caches(ollama=True)
                ctrl.ws_hub.broadcast(
                    {"type": "state_changed", "recording_state": ctrl.recording_state, "ollama_status": status}
                )
            except Exception as exc:
                ctrl.ws_hub.broadcast(
                    {"type": "model_progress", "model_type": model_name, "percent": -1, "message": f"Pull failed: {exc}"}
                )
            finally:
                with ctrl._state_lock:
                    ctrl._downloading_models.discard(model_name)

        threading.Thread(target=_worker, daemon=True, name=f"pull-{model_name}").start()
        return {"ok": True, "status": "started", "model": model_name}

    @app.post("/api/ollama/delete")
    async def api_ollama_delete(body: OllamaPullRequest):
        model_name = (body.model or "").strip()
        if not model_name:
            raise HTTPException(status_code=400, detail="Model name is required.")
        cfg = ctrl.store.get_config()
        ep = cfg.llm_base_url if ":11434" in (cfg.llm_base_url or "") else "http://127.0.0.1:11434"
        try:
            status = await asyncio.to_thread(delete_ollama_model, model_name, ep)
            ctrl.invalidate_caches(ollama=True)
            if cfg.llm_model == model_name and ":11434" in (cfg.llm_base_url or ""):
                cfg = ctrl.store.update_config({"llm_enabled": False})
            ctrl.ws_hub.broadcast(
                {
                    "type": "state_changed",
                    "recording_state": ctrl.recording_state,
                    "ollama_status": status,
                    "config": cfg.to_public_dict(),
                }
            )
            return {"ok": True, "ollama_status": status, "config": cfg.to_public_dict()}
        except (ValueError, PrivacyBlockedError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.post("/api/history/clear")
    async def api_history_clear():
        ctrl.store.clear_history()
        ctrl.ws_hub.broadcast({"type": "state_changed", "recording_state": ctrl.recording_state, "history": []})
        return {"ok": True, "history": []}

    @app.get("/api/hotwords/packs")
    async def api_hotword_packs_list():
        cfg = ctrl.store.get_config()
        return {
            "ok": True,
            "packs": ctrl.hotword_packs.list_packs(),
            "merged_preview": ctrl.hotword_packs.get_merged_hotwords(cfg.hotwords),
        }

    @app.post("/api/hotwords/packs/import")
    async def api_hotword_packs_import(body: HotwordPackImportRequest):
        try:
            meta = ctrl.hotword_packs.import_pack(body.filename, body.content)
            return {"ok": True, "pack": meta, "packs": ctrl.hotword_packs.list_packs()}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/hotwords/packs/toggle")
    async def api_hotword_packs_toggle(body: HotwordPackToggleRequest):
        try:
            res = ctrl.hotword_packs.toggle_pack(body.id, body.enabled)
            return {**res, "packs": ctrl.hotword_packs.list_packs()}
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/hotwords/packs/delete")
    async def api_hotword_packs_delete(body: HotwordPackDeleteRequest):
        try:
            res = ctrl.hotword_packs.delete_pack(body.id)
            return {**res, "packs": ctrl.hotword_packs.list_packs()}
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/hotwords/packs/{pack_id}/export")
    async def api_hotword_packs_export(pack_id: str):
        try:
            data = ctrl.hotword_packs.export_pack(pack_id)
            return JSONResponse(
                content=data,
                headers={"Content-Disposition": f'attachment; filename="{pack_id}.json"'},
            )
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket):
        origin = ws.headers.get("origin")
        if origin and origin not in ALLOWED_ORIGINS:
            await ws.close(code=1008)
            return
        await ctrl.ws_hub.connect(ws)
        try:
            await ws.send_json(
                {
                    "type": "state_changed",
                    "recording_state": ctrl.recording_state,
                }
            )
            while True:
                # Keep socket open; allow optional ping messages from frontend
                await ws.receive_text()
        except WebSocketDisconnect:
            pass
        except Exception:
            pass
        finally:
            ctrl.ws_hub.disconnect(ws)

    @app.get("/")
    async def index():
        index_path = WEB_DIR / "index.html"
        if index_path.exists():
            return FileResponse(index_path, headers={"Cache-Control": "no-store"})
        return JSONResponse({"ok": True, "service": "LocalVoice PC", "message": "web/index.html not found"})

    @app.get("/{asset_path:path}")
    async def static_asset(asset_path: str):
        if asset_path.startswith("api/") or asset_path == "ws":
            raise HTTPException(status_code=404, detail="Not found")
        if not WEB_DIR.exists():
            raise HTTPException(status_code=404, detail="Web UI directory not found")
        root = WEB_DIR.resolve()
        candidate = (root / asset_path).resolve()
        if not candidate.is_relative_to(root) or not candidate.is_file():
            raise HTTPException(status_code=404, detail="Asset not found")
        return FileResponse(candidate, headers={"Cache-Control": "no-store"})

    return app


app = create_app()


def run_server(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT, *, enable_hotkeys: bool = True) -> None:
    """Strictly bind uvicorn to loopback only (127.0.0.1)."""
    import uvicorn

    if host not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError(f"Refusing to bind LocalVoice PC server to non-loopback host: {host!r}")
    server_app = create_app(enable_hotkeys=enable_hotkeys)
    uvicorn.run(server_app, host=host, port=port, log_level="warning")
