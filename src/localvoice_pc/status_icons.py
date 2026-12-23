"""User-artwork state icons with smooth inner-orb rotational transitions (deadlock-free).

Design:
- Uses the 3 flagship 512x512 transparent squircle artworks directly:
  - idle       -> assets/localvoice_idle.png (Electric Blue)
  - recording  -> assets/localvoice_recording.png (Crimson Red)
  - processing -> assets/localvoice_processing.png (Golden Amber)
- On state changes, plays a brief pre-rendered 3-frame rotational transition where the
  outer obsidian squircle stays stationary while ONLY the circular inner glass orb spins
  and crossfades (with a soft violet-magenta sweep between Blue and Red).
- Zero-lag & deadlock-free:
  - All steady-state & transition HICONs are pre-rendered once in memory via
    CreateIconFromResourceEx (zero temp .ico files on disk, 0% CPU when idle).
  - Strictly uses bounded SendMessageTimeoutW(WM_SETICON, ..., SMTO_ABORTIFHUNG, 100) —
    NO synchronous SetWindowPos, NO cross-thread COM ITaskbarList3.
  - Preemptible worker thread: any newer state immediately cancels in-flight frames.
"""

from __future__ import annotations

from dataclasses import dataclass
import io
import math
from pathlib import Path
import sys
import threading
import time
from typing import Any, Callable

import numpy as np
from PIL import Image, ImageDraw

VALID_STATES = ("idle", "recording", "processing")

# Steady-state artworks & tooltips
STATE_STYLES: dict[str, dict[str, str]] = {
    "idle": {
        "asset": "localvoice_idle.png",
        "tooltip": "LocalVoice PC · 待机就绪",
    },
    "recording": {
        "asset": "localvoice_recording.png",
        "tooltip": "LocalVoice PC · 正在录音...",
    },
    "processing": {
        "asset": "localvoice_processing.png",
        "tooltip": "LocalVoice PC · 正在识别处理...",
    },
}

# Prewarmed transition pairs: 3 quick frames (50ms each = ~150ms crisp spin morph)
TRANSITION_PAIRS: tuple[tuple[str, str], ...] = (
    ("idle", "recording"),
    ("recording", "idle"),
    ("recording", "processing"),
    ("processing", "idle"),
)
TRANSITION_STEPS: tuple[tuple[float, float], ...] = (
    (0.25, 22.0),
    (0.52, 52.0),
    (0.78, 76.0),
)
TRANSITION_FRAME_SEC = 0.05

_WM_SETICON = 0x0080
_ICON_SMALL = 0
_ICON_BIG = 1
_SMTO_ABORTIFHUNG = 0x0002
_SM_CXICON = 11
_SM_CXSMICON = 49
_ICON_SEND_TIMEOUT_MS = 100


def normalize_icon_state(state: str | None) -> str:
    s = (state or "").strip().lower()
    return s if s in STATE_STYLES else "idle"


def get_state_tooltip(state: str | None) -> str:
    return STATE_STYLES[normalize_icon_state(state)]["tooltip"]


def set_process_app_user_model_id(app_id: str = "LocalVoice.PC.Desktop") -> bool:
    """Assign explicit AppUserModelID before window creation for live Windows 11 taskbar icons."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        shell32.SetCurrentProcessExplicitAppUserModelID.argtypes = [ctypes.c_wchar_p]
        shell32.SetCurrentProcessExplicitAppUserModelID.restype = ctypes.c_long
        hr = shell32.SetCurrentProcessExplicitAppUserModelID(str(app_id))
        return hr == 0
    except Exception:
        return False


def _asset_candidates(filename: str) -> list[Path]:
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "assets" / filename)
    candidates.append(Path(__file__).resolve().parents[2] / "assets" / filename)
    return candidates


def load_base_icon_image() -> Image.Image:
    """Locate the primary Liquid Prism idle artwork preserving exact 512x512 RGBA framing."""
    for name in ("localvoice_idle.png", "localvoice.png", "localvoice.ico"):
        for cand in _asset_candidates(name):
            if cand.exists():
                try:
                    with Image.open(cand) as opened:
                        return opened.convert("RGBA")
                except Exception:
                    pass

    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((8, 8, size - 8, size - 8), radius=56, fill=(14, 18, 34, 255))
    draw.ellipse((56, 56, size - 56, size - 56), outline=(56, 189, 248, 230), width=12)
    return img


def load_state_icon_image(state: str | None) -> Image.Image:
    """Load the dedicated transparent RGBA artwork for idle / recording / processing."""
    norm = normalize_icon_state(state)
    asset_name = STATE_STYLES[norm]["asset"]
    for cand in _asset_candidates(asset_name):
        if cand.exists():
            try:
                with Image.open(cand) as opened:
                    return opened.convert("RGBA")
            except Exception:
                pass
    return load_base_icon_image()


def render_status_icon(
    base_icon: Image.Image | None,
    state: str,
    size: int,
    *,
    variant: str = "taskbar",
) -> Image.Image:
    """Render the dedicated state artwork cleanly resized to (size, size) RGBA."""
    del variant  # Dedicated full-size artwork fits both taskbar & tray cleanly.
    target_size = max(16, int(size))
    src = (load_state_icon_image(state) if base_icon is None else base_icon).convert("RGBA")
    if src.size != (target_size, target_size):
        src = src.resize((target_size, target_size), Image.Resampling.LANCZOS)
    return src.copy()


def _make_orb_mask(size: int, inner_ratio: float = 0.72, outer_ratio: float = 0.80) -> np.ndarray:
    """Feathered circular mask isolating the inner glass orb while keeping outer squircle static."""
    coords = np.arange(size, dtype=np.float32) + 0.5
    center = size * 0.5
    yy, xx = np.meshgrid(coords, coords, indexing="ij")
    r = np.hypot(xx - center, yy - center) / max(1.0, center)
    span = max(1e-3, outer_ratio - inner_ratio)
    return np.clip((outer_ratio - r) / span, 0.0, 1.0)


def render_transition_frame(
    src_img: Image.Image,
    dst_img: Image.Image,
    progress: float,
    size: int,
    *,
    angle_deg: float = 0.0,
    magenta_boost: bool = False,
) -> Image.Image:
    """Render a mid-transition frame: stationary squircle + rotating inner orb + smooth crossfade."""
    target_size = max(16, int(size))
    work_size = max(target_size, 128)
    t = max(0.0, min(1.0, float(progress)))
    smooth_t = t * t * (3.0 - 2.0 * t)

    src = src_img.convert("RGBA").resize((work_size, work_size), Image.Resampling.LANCZOS)
    dst = dst_img.convert("RGBA").resize((work_size, work_size), Image.Resampling.LANCZOS)

    src_arr = np.array(src, dtype=np.float32) / 255.0
    dst_arr = np.array(dst, dtype=np.float32) / 255.0
    outer_alpha = np.maximum(src_arr[:, :, 3], dst_arr[:, :, 3])

    # Stationary squircle crossfade
    base_rgb = src_arr[:, :, :3] * (1.0 - smooth_t) + dst_arr[:, :, :3] * smooth_t

    # Rotate ONLY the inner glass orb region
    src_rot = src.rotate(angle_deg, resample=Image.Resampling.BICUBIC, expand=False)
    dst_rot = dst.rotate(angle_deg - 90.0, resample=Image.Resampling.BICUBIC, expand=False)
    src_rot_rgb = np.array(src_rot, dtype=np.float32)[:, :, :3] / 255.0
    dst_rot_rgb = np.array(dst_rot, dtype=np.float32)[:, :, :3] / 255.0
    orb_rgb = src_rot_rgb * (1.0 - smooth_t) + dst_rot_rgb * smooth_t

    mask = _make_orb_mask(work_size)[:, :, None]
    out_rgb = base_rgb * (1.0 - mask) + orb_rgb * mask

    # Optional brief violet-magenta sweep matching the reference video between Blue <-> Red
    if magenta_boost:
        pulse = math.sin(math.pi * t) * 0.24
        coords = np.arange(work_size, dtype=np.float32) + 0.5
        center = work_size * 0.5
        yy, xx = np.meshgrid(coords, coords, indexing="ij")
        r = np.hypot(xx - center, yy - center) / max(1.0, center)
        halo = np.exp(-((r / 0.72) ** 2.2)) * pulse
        mag_vec = np.array([0.91, 0.36, 0.96], dtype=np.float32)
        bloom = np.clip(mag_vec * halo[:, :, None], 0.0, 1.0)
        out_rgb = 1.0 - (1.0 - np.clip(out_rgb, 0.0, 1.0)) * (1.0 - bloom)

    out_rgba = np.empty((work_size, work_size, 4), dtype=np.float32)
    out_rgba[:, :, :3] = np.clip(out_rgb, 0.0, 1.0)
    out_rgba[:, :, 3] = outer_alpha
    img = Image.fromarray(np.rint(out_rgba * 255.0).astype(np.uint8), mode="RGBA")
    if target_size != work_size:
        img = img.resize((target_size, target_size), Image.Resampling.LANCZOS)
    return img


# ==================== Win32 HICON Helpers (64-bit safe, strictly bounded) ====================

_WIN32_READY = False
_USER32: Any = None
_CTYPES: Any = None
_WINTYPES: Any = None


def _init_win32() -> bool:
    global _WIN32_READY, _USER32, _CTYPES, _WINTYPES
    if sys.platform != "win32":
        return False
    if _WIN32_READY:
        return True
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.CreateIconFromResourceEx.argtypes = [
            ctypes.c_char_p,
            wintypes.DWORD,
            wintypes.BOOL,
            wintypes.DWORD,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        user32.CreateIconFromResourceEx.restype = wintypes.HICON
        user32.DestroyIcon.argtypes = [wintypes.HICON]
        user32.DestroyIcon.restype = wintypes.BOOL
        user32.GetSystemMetrics.argtypes = [ctypes.c_int]
        user32.GetSystemMetrics.restype = ctypes.c_int
        user32.SendMessageTimeoutW.argtypes = [
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
            wintypes.UINT,
            wintypes.UINT,
            ctypes.POINTER(ctypes.c_size_t),
        ]
        user32.SendMessageTimeoutW.restype = ctypes.c_size_t

        _CTYPES = ctypes
        _WINTYPES = wintypes
        _USER32 = user32
        _WIN32_READY = True
        return True
    except Exception:
        return False


def get_native_icon_sizes() -> tuple[int, int]:
    """Return DPI-aware (big_size, small_size) clamped to crisp bounds."""
    if not _init_win32():
        return (64, 32)
    try:
        big = int(_USER32.GetSystemMetrics(_SM_CXICON))
        small = int(_USER32.GetSystemMetrics(_SM_CXSMICON))
    except Exception:
        return (64, 32)
    big_clamped = max(48, min(96, big if big > 0 else 64))
    small_clamped = max(24, min(48, small if small > 0 else 32))
    return (big_clamped, small_clamped)


def create_hicon_from_image(img: Image.Image) -> int:
    """Create a Win32 HICON from an RGBA Pillow image in memory (no disk I/O)."""
    if not _init_win32():
        return 0
    buf = io.BytesIO()
    img.convert("RGBA").save(buf, format="PNG")
    raw = buf.getvalue()
    w, h = img.size
    try:
        handle = _USER32.CreateIconFromResourceEx(
            raw, len(raw), True, 0x00030000, int(w), int(h), 0
        )
        return int(handle) if handle else 0
    except Exception:
        return 0


def destroy_hicon(hicon: int) -> None:
    if not hicon or not _init_win32():
        return
    try:
        _USER32.DestroyIcon(_WINTYPES.HICON(hicon))
    except Exception:
        pass


def apply_window_hicons(hwnd: int, hicon_big: int, hicon_small: int) -> bool:
    """Apply ICON_BIG/ICON_SMALL via bounded SendMessageTimeoutW (zero deadlock risk)."""
    if not hwnd or not _init_win32():
        return False
    ok = False
    res = _CTYPES.c_size_t(0)
    try:
        if hicon_big:
            r_big = _USER32.SendMessageTimeoutW(
                _WINTYPES.HWND(hwnd),
                _WM_SETICON,
                _ICON_BIG,
                hicon_big,
                _SMTO_ABORTIFHUNG,
                _ICON_SEND_TIMEOUT_MS,
                _CTYPES.byref(res),
            )
            ok = bool(r_big) or ok
        if hicon_small:
            r_small = _USER32.SendMessageTimeoutW(
                _WINTYPES.HWND(hwnd),
                _WM_SETICON,
                _ICON_SMALL,
                hicon_small,
                _SMTO_ABORTIFHUNG,
                _ICON_SEND_TIMEOUT_MS,
                _CTYPES.byref(res),
            )
            ok = bool(r_small) or ok
    except Exception:
        return False
    return ok


@dataclass
class StatusIconBundle:
    state: str
    taskbar_img: Image.Image
    tray_img: Image.Image
    hicon_big: int
    hicon_small: int
    tooltip: str


@dataclass
class _TransitionFrame:
    taskbar_img: Image.Image
    tray_img: Image.Image
    hicon_big: int
    hicon_small: int


class StatusIconController:
    """Prewarms 3 user artworks + rotational transition frames; switches via bounded WM_SETICON."""

    def __init__(
        self,
        base_icon: Image.Image | None = None,
        *,
        create_hicons: bool | None = None,
        window_applier: Callable[[int, int, int], Any] | None = None,
        enable_transitions: bool = True,
    ) -> None:
        self._override_base = base_icon.convert("RGBA") if base_icon is not None else None
        self._use_hicons = (sys.platform == "win32") if create_hicons is None else bool(create_hicons)
        self._window_applier = window_applier or apply_window_hicons
        self._enable_transitions = bool(enable_transitions)
        self._big_size, self._small_size = get_native_icon_sizes()

        self._cache_lock = threading.Lock()
        self._state_src: dict[str, Image.Image] = {}
        self._bundles: dict[str, StatusIconBundle] = {}
        self._transitions: dict[tuple[str, str], list[_TransitionFrame]] = {}

        self._cond = threading.Condition()
        self._pending_state: str = "idle"
        self._desired_version: int = 0
        self._applied_tuple: tuple[str, int, bool] | None = None
        self._last_state: str | None = None
        self._hwnd: int = 0
        self._tray_icon: Any = None
        self._closed: bool = False
        self._worker: threading.Thread | None = None
        self._prewarm_thread: threading.Thread | None = None

    def _get_src_image(self, norm_state: str) -> Image.Image:
        img = self._state_src.get(norm_state)
        if img is None:
            img = self._override_base if self._override_base is not None else load_state_icon_image(norm_state)
            self._state_src[norm_state] = img
        return img

    def get_bundle(self, state: str | None) -> StatusIconBundle:
        norm = normalize_icon_state(state)
        with self._cache_lock:
            existing = self._bundles.get(norm)
            if existing is not None:
                return existing
            src = self._get_src_image(norm)
            taskbar_img = render_status_icon(src, norm, self._big_size, variant="taskbar")
            tray_img = render_status_icon(src, norm, self._small_size, variant="tray")
            hicon_big = create_hicon_from_image(taskbar_img) if self._use_hicons else 0
            hicon_small = create_hicon_from_image(tray_img) if self._use_hicons else 0
            bundle = StatusIconBundle(
                state=norm,
                taskbar_img=taskbar_img,
                tray_img=tray_img,
                hicon_big=hicon_big,
                hicon_small=hicon_small,
                tooltip=get_state_tooltip(norm),
            )
            self._bundles[norm] = bundle
            return bundle

    def _get_cached_transition_frames(self, src_state: str, dst_state: str) -> list[_TransitionFrame]:
        if not self._enable_transitions:
            return []
        with self._cache_lock:
            return list(self._transitions.get((src_state, dst_state), ()))

    def _build_transition_pair(self, src_state: str, dst_state: str) -> None:
        with self._cache_lock:
            if self._closed or (src_state, dst_state) in self._transitions:
                return
            src_img = self._get_src_image(src_state)
            dst_img = self._get_src_image(dst_state)

        magenta = {src_state, dst_state} == {"idle", "recording"}
        frames: list[_TransitionFrame] = []
        for progress, angle in TRANSITION_STEPS:
            if self._closed:
                break
            tb = render_transition_frame(
                src_img, dst_img, progress, self._big_size, angle_deg=angle, magenta_boost=magenta
            )
            tr = render_transition_frame(
                src_img, dst_img, progress, self._small_size, angle_deg=angle, magenta_boost=magenta
            )
            h_big = create_hicon_from_image(tb) if self._use_hicons else 0
            h_small = create_hicon_from_image(tr) if self._use_hicons else 0
            frames.append(
                _TransitionFrame(taskbar_img=tb, tray_img=tr, hicon_big=h_big, hicon_small=h_small)
            )

        with self._cache_lock:
            if self._closed or (src_state, dst_state) in self._transitions:
                if self._use_hicons:
                    for f in frames:
                        if f.hicon_big:
                            destroy_hicon(f.hicon_big)
                        if f.hicon_small and f.hicon_small != f.hicon_big:
                            destroy_hicon(f.hicon_small)
                return
            self._transitions[(src_state, dst_state)] = frames

    def prewarm_async(self) -> None:
        with self._cache_lock:
            if self._closed or (self._prewarm_thread is not None and self._prewarm_thread.is_alive()):
                return

            def _warm() -> None:
                for st in VALID_STATES:
                    if self._closed:
                        return
                    try:
                        self.get_bundle(st)
                    except Exception:
                        pass
                if self._enable_transitions:
                    for src_st, dst_st in TRANSITION_PAIRS:
                        if self._closed:
                            return
                        try:
                            self._build_transition_pair(src_st, dst_st)
                        except Exception:
                            pass

            t = threading.Thread(target=_warm, daemon=True, name="localvoice-icon-prewarm")
            self._prewarm_thread = t
            t.start()

    def _ensure_worker_locked(self) -> None:
        if self._closed:
            return
        if self._worker is None or not self._worker.is_alive():
            self._worker = threading.Thread(
                target=self._worker_loop, daemon=True, name="localvoice-icon-worker"
            )
            self._worker.start()

    def attach_hwnd(self, hwnd: int) -> None:
        with self._cond:
            if self._closed:
                return
            self._hwnd = int(hwnd or 0)
            self._desired_version += 1
            self._ensure_worker_locked()
            self._cond.notify_all()

    def attach_tray(self, tray_icon: Any) -> None:
        with self._cond:
            if self._closed:
                return
            self._tray_icon = tray_icon
            self._desired_version += 1
            self._ensure_worker_locked()
            self._cond.notify_all()

    def set_state(self, state: str | None) -> None:
        norm = normalize_icon_state(state)
        with self._cond:
            if self._closed:
                return
            self._pending_state = norm
            self._desired_version += 1
            self._ensure_worker_locked()
            self._cond.notify_all()

    def _apply_targets(
        self,
        hwnd: int,
        tray: Any,
        hicon_big: int,
        hicon_small: int,
        tray_img: Image.Image,
        tooltip: str,
    ) -> None:
        if hwnd:
            try:
                self._window_applier(hwnd, hicon_big, hicon_small)
            except Exception:
                pass
        if tray is not None:
            try:
                if hasattr(tray, "apply_cached_icon"):
                    tray.apply_cached_icon(hicon_small, tooltip, tray_img)
                else:
                    tray.icon = tray_img
                    tray.title = tooltip
            except Exception:
                pass

    def _worker_loop(self) -> None:
        while True:
            with self._cond:
                while not self._closed:
                    state = self._pending_state
                    hwnd = self._hwnd
                    tray = self._tray_icon
                    key = (state, hwnd, tray is not None)
                    if key != self._applied_tuple and (hwnd or tray is not None):
                        break
                    self._cond.wait()
                if self._closed:
                    return
                state = self._pending_state
                prev_state = self._last_state
                hwnd = self._hwnd
                tray = self._tray_icon
                version = self._desired_version
                key = (state, hwnd, tray is not None)

            # Play prewarmed rotational transition frames (preemptible on any newer state).
            if prev_state is not None and prev_state != state:
                frames = self._get_cached_transition_frames(prev_state, state)
                tooltip = get_state_tooltip(state)
                preempted = False
                for frame in frames:
                    self._apply_targets(
                        hwnd, tray, frame.hicon_big, frame.hicon_small, frame.tray_img, tooltip
                    )
                    with self._cond:
                        if self._closed:
                            return
                        if self._desired_version != version:
                            preempted = True
                            break
                        self._cond.wait(timeout=TRANSITION_FRAME_SEC)
                        if self._closed:
                            return
                        if self._desired_version != version:
                            preempted = True
                            break
                if preempted:
                    continue

            try:
                bundle = self.get_bundle(state)
            except Exception:
                with self._cond:
                    self._applied_tuple = key
                continue

            self._apply_targets(
                hwnd, tray, bundle.hicon_big, bundle.hicon_small, bundle.tray_img, bundle.tooltip
            )

            with self._cond:
                self._applied_tuple = key
                self._last_state = state

    def close(self) -> None:
        with self._cond:
            if self._closed:
                return
            self._closed = True
            self._hwnd = 0
            self._tray_icon = None
            worker = self._worker
            self._cond.notify_all()

        if worker is not None and worker.is_alive():
            worker.join(timeout=0.5)

        prewarm = self._prewarm_thread
        if prewarm is not None and prewarm.is_alive():
            prewarm.join(timeout=0.5)

        with self._cache_lock:
            bundles = list(self._bundles.values())
            self._bundles.clear()
            all_frames = [f for seq in self._transitions.values() for f in seq]
            self._transitions.clear()
            self._state_src.clear()

        if self._use_hicons:
            destroyed: set[int] = set()
            for bundle in bundles:
                for h in (bundle.hicon_big, bundle.hicon_small):
                    if h and h not in destroyed:
                        destroy_hicon(h)
                        destroyed.add(h)
            for frame in all_frames:
                for h in (frame.hicon_big, frame.hicon_small):
                    if h and h not in destroyed:
                        destroy_hicon(h)
                        destroyed.add(h)


def create_tray_icon(
    name: str,
    title: str,
    menu: Any,
    status_icons: StatusIconController,
) -> Any:
    """Create a pystray Icon reusing cached Win32 HICONs (zero temp .ico writes on toggle)."""
    import pystray

    idle_bundle = status_icons.get_bundle("idle")

    if sys.platform == "win32" and idle_bundle.hicon_small:
        try:
            from pystray import _win32 as pystray_win32

            if issubclass(pystray.Icon, pystray_win32.Icon):

                class _FastWin32TrayIcon(pystray.Icon):
                    def __init__(self, *args: Any, external_hicon: int = 0, **kwargs: Any) -> None:
                        self._external_hicon = int(external_hicon or 0)
                        super().__init__(*args, **kwargs)

                    def _assert_icon_handle(self) -> None:
                        if self._external_hicon:
                            self._icon_handle = self._external_hicon
                            return
                        super()._assert_icon_handle()

                    def _release_icon(self) -> None:
                        if self._icon_handle and self._external_hicon and self._icon_handle == self._external_hicon:
                            self._icon_handle = None
                            return
                        super()._release_icon()

                    def apply_cached_icon(
                        self,
                        hicon: int,
                        new_title: str,
                        fallback_img: Image.Image | None = None,
                    ) -> None:
                        if not hicon:
                            if fallback_img is not None:
                                self.icon = fallback_img
                            self.title = new_title
                            return
                        self._external_hicon = int(hicon)
                        self._icon_handle = self._external_hicon
                        self._title = new_title
                        if getattr(self, "_hwnd", None) and self.visible:
                            self._message(
                                pystray_win32.win32.NIM_MODIFY,
                                pystray_win32.win32.NIF_ICON | pystray_win32.win32.NIF_TIP,
                                hIcon=self._external_hicon,
                                szTip=new_title,
                            )
                            self._icon_valid = True

                return _FastWin32TrayIcon(
                    name,
                    idle_bundle.tray_img,
                    title,
                    menu,
                    external_hicon=idle_bundle.hicon_small,
                )
        except Exception:
            pass

    return pystray.Icon(name, idle_bundle.tray_img, title, menu)
