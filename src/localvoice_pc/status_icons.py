"""Unified Liquid Prism status-ring & Windows 11 taskbar indicators.

Zero-lag architecture:
- Pre-renders all 3 states (idle / recording / processing) once in memory.
- Uses native COM ITaskbarList3 on Windows 11 taskbar buttons:
  - SetProgressState + SetProgressValue(100, 100) for a full-width colored bar & tint
    (Emerald Green = idle, Crimson Red = recording, Liquid Amber = processing).
  - SetOverlayIcon for a crisp circular corner badge (white REC dot on recording).
- Also updates window HICON (WM_SETICON) and system tray icon via cached in-memory
  Win32 HICON handles (CreateIconFromResourceEx, zero temp .ico files on disk).
- Runs all Win32/COM calls on a single coalescing worker thread so set_state()
  returns in <0.05ms and never blocks audio, hotkeys, or FastAPI.
"""

from __future__ import annotations

from dataclasses import dataclass
import io
from pathlib import Path
import sys
import threading
import time
from typing import Any, Callable
import uuid

from PIL import Image, ImageDraw, ImageFilter

VALID_STATES = ("idle", "recording", "processing")

# Win32 TBPFLAG constants for ITaskbarList3::SetProgressState
TBPF_NOPROGRESS = 0x0
TBPF_INDETERMINATE = 0x1
TBPF_NORMAL = 0x2  # Green on Windows 10/11 taskbar
TBPF_ERROR = 0x4   # Red on Windows 10/11 taskbar
TBPF_PAUSED = 0x8  # Amber/Yellow on Windows 10/11 taskbar

# Unified palette: Apple Emerald Green (idle) / Vivid Crimson Red (recording) / Liquid Amber (processing)
STATE_STYLES: dict[str, dict[str, Any]] = {
    "idle": {
        "outer_glow": (48, 209, 88, 195),
        "ring_outer": (36, 196, 78, 255),
        "ring_inner": (56, 224, 104, 255),
        "rim_highlight": (146, 245, 174, 240),
        "badge_outer": (26, 174, 66, 255),
        "badge_inner": (52, 224, 98, 255),
        "badge_center_dot": False,
        "tbp_flag": TBPF_NORMAL,
        "tooltip": "LocalVoice PC · 待机就绪",
    },
    "recording": {
        "outer_glow": (255, 45, 59, 230),
        "ring_outer": (232, 24, 42, 255),
        "ring_inner": (255, 59, 48, 255),
        "rim_highlight": (255, 146, 136, 245),
        "badge_outer": (216, 18, 34, 255),
        "badge_inner": (255, 59, 48, 255),
        "badge_center_dot": True,
        "tbp_flag": TBPF_ERROR,
        "tooltip": "LocalVoice PC · 正在录音...",
    },
    "processing": {
        "outer_glow": (255, 159, 10, 200),
        "ring_outer": (245, 130, 0, 255),
        "ring_inner": (255, 179, 26, 255),
        "rim_highlight": (255, 228, 138, 240),
        "badge_outer": (228, 122, 0, 255),
        "badge_inner": (255, 184, 34, 255),
        "badge_center_dot": False,
        "tbp_flag": TBPF_PAUSED,
        "tooltip": "LocalVoice PC · 正在识别处理...",
    },
}

_WM_SETICON = 0x0080
_ICON_SMALL = 0
_ICON_BIG = 1
_SMTO_ABORTIFHUNG = 0x0002
_SM_CXICON = 11
_SM_CXSMICON = 49
_ICON_SEND_TIMEOUT_MS = 100
_TASKBAR_REAPPLY_DELAY_SEC = 0.45

_CLSID_TASKBAR_LIST_STR = "{56FDF344-FD6D-11d0-958A-006097C9A090}"
_IID_ITASKBAR_LIST3_STR = "{EA1AFB91-9E28-4B86-90E9-9E9F8A5EEFAF}"
_COINIT_APARTMENTTHREADED = 0x2
_CLSCTX_INPROC_SERVER = 0x1


def normalize_icon_state(state: str | None) -> str:
    s = (state or "").strip().lower()
    return s if s in STATE_STYLES else "idle"


def get_state_tooltip(state: str | None) -> str:
    return STATE_STYLES[normalize_icon_state(state)]["tooltip"]


def get_state_tbp_flag(state: str | None) -> int:
    return int(STATE_STYLES[normalize_icon_state(state)]["tbp_flag"])


def _crop_and_square(img: Image.Image) -> Image.Image:
    rgba = img.convert("RGBA")
    bbox = rgba.getbbox()
    if bbox is not None:
        rgba = rgba.crop(bbox)
    w, h = rgba.size
    if w == h:
        return rgba
    side = max(w, h)
    canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    canvas.paste(rgba, ((side - w) // 2, (side - h) // 2), rgba)
    return canvas


def load_base_icon_image() -> Image.Image:
    """Locate and tightly crop the base Liquid Prism squircle icon."""
    meipass = getattr(sys, "_MEIPASS", None)
    candidates: list[Path] = []
    if meipass:
        mp = Path(meipass) / "assets"
        candidates.extend([mp / "localvoice.png", mp / "localvoice.ico"])
    repo_assets = Path(__file__).resolve().parents[2] / "assets"
    candidates.extend([repo_assets / "localvoice.png", repo_assets / "localvoice.ico"])

    for cand in candidates:
        if cand.exists():
            try:
                with Image.open(cand) as opened:
                    return _crop_and_square(opened)
            except Exception:
                pass

    # Programmatic fallback so icon setup never fails even if assets are missing.
    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((8, 8, size - 8, size - 8), radius=56, fill=(14, 18, 34, 255))
    draw.ellipse((56, 56, size - 56, size - 56), outline=(56, 224, 104, 230), width=12)
    return _crop_and_square(img)


def render_status_icon(
    base_icon: Image.Image,
    state: str,
    size: int,
    *,
    variant: str = "taskbar",
) -> Image.Image:
    """Render a supersampled RGBA icon with a luminous status ring behind the base squircle."""
    norm_state = normalize_icon_state(state)
    style = STATE_STYLES[norm_state]
    target_size = max(16, int(size))

    canvas_size = 256
    canvas = Image.new("RGBA", (canvas_size, canvas_size), (0, 0, 0, 0))

    if variant == "tray":
        glow_layer = Image.new("RGBA", (canvas_size, canvas_size), (0, 0, 0, 0))
        ImageDraw.Draw(glow_layer).rounded_rectangle(
            (10, 10, 246, 246), radius=58, fill=style["outer_glow"]
        )
        glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=3.5))
        canvas = Image.alpha_composite(canvas, glow_layer)

        ring_layer = Image.new("RGBA", (canvas_size, canvas_size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(ring_layer)
        draw.rounded_rectangle((12, 12, 244, 244), radius=57, fill=style["ring_outer"])
        draw.rounded_rectangle((17, 17, 239, 239), radius=52, fill=style["ring_inner"])
        draw.rounded_rectangle((32, 32, 224, 224), radius=42, fill=(6, 10, 22, 225))
        canvas = Image.alpha_composite(canvas, ring_layer)

        icon_side = 184
        offset = 36
    else:
        glow_layer = Image.new("RGBA", (canvas_size, canvas_size), (0, 0, 0, 0))
        ImageDraw.Draw(glow_layer).rounded_rectangle(
            (18, 18, 238, 238), radius=56, fill=style["outer_glow"]
        )
        glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=6))
        canvas = Image.alpha_composite(canvas, glow_layer)

        ring_layer = Image.new("RGBA", (canvas_size, canvas_size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(ring_layer)
        draw.rounded_rectangle((18, 18, 238, 238), radius=54, fill=style["ring_outer"])
        draw.rounded_rectangle((22, 22, 234, 234), radius=50, fill=style["ring_inner"])
        draw.rounded_rectangle((26, 26, 230, 230), radius=47, fill=style["rim_highlight"])
        draw.rounded_rectangle((30, 30, 226, 226), radius=44, fill=(6, 10, 22, 225))
        canvas = Image.alpha_composite(canvas, ring_layer)

        icon_side = 190
        offset = 33

    prepared_base = _crop_and_square(base_icon).resize(
        (icon_side, icon_side), Image.Resampling.LANCZOS
    )
    canvas.paste(prepared_base, (offset, offset), prepared_base)

    if target_size != canvas_size:
        canvas = canvas.resize((target_size, target_size), Image.Resampling.LANCZOS)
    return canvas


def render_overlay_badge_icon(state: str, size: int = 32) -> Image.Image:
    """Render a crisp circular status badge for Windows taskbar SetOverlayIcon."""
    norm_state = normalize_icon_state(state)
    style = STATE_STYLES[norm_state]
    target_size = max(16, int(size))

    canvas_size = 128
    canvas = Image.new("RGBA", (canvas_size, canvas_size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)

    # Dark obsidian outer halo keeps the badge crisp on both dark & light taskbar icons.
    draw.ellipse((6, 6, 122, 122), fill=(10, 14, 24, 248))
    draw.ellipse((16, 16, 112, 112), fill=style["badge_outer"])
    draw.ellipse((24, 24, 104, 104), fill=style["badge_inner"])

    # Top-left glossy specular highlight for Liquid Prism consistency.
    specular = Image.new("RGBA", (canvas_size, canvas_size), (0, 0, 0, 0))
    ImageDraw.Draw(specular).ellipse((34, 28, 70, 56), fill=(255, 255, 255, 115))
    canvas = Image.alpha_composite(canvas, specular)

    # Crisp white inner REC core dot so recording is unmistakable at a glance.
    if style.get("badge_center_dot"):
        ImageDraw.Draw(canvas).ellipse((48, 48, 80, 80), fill=(255, 255, 255, 245))

    if target_size != canvas_size:
        canvas = canvas.resize((target_size, target_size), Image.Resampling.LANCZOS)
    return canvas


# ==================== Win32 HICON & ITaskbarList3 Helpers (64-bit safe) ====================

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
    """Apply ICON_BIG and ICON_SMALL via SendMessageTimeoutW (non-blocking if hung)."""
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


class _Win32TaskbarBridge:
    """Pure-ctypes COM ITaskbarList3 wrapper (must be initialized/used/closed on one thread)."""

    def __init__(self) -> None:
        self._ole32: Any = None
        self._ptr: Any = None
        self._com_initialized = False
        self._release: Any = None
        self._set_progress_value: Any = None
        self._set_progress_state: Any = None
        self._set_overlay_icon: Any = None

    def init(self) -> bool:
        if self._ptr is not None:
            return True
        if sys.platform != "win32":
            return False
        try:
            import ctypes
            from ctypes import wintypes

            class _GUID(ctypes.Structure):
                _fields_ = [
                    ("Data1", wintypes.DWORD),
                    ("Data2", wintypes.WORD),
                    ("Data3", wintypes.WORD),
                    ("Data4", ctypes.c_ubyte * 8),
                ]

            def _make_guid(guid_str: str) -> _GUID:
                return _GUID.from_buffer_copy(uuid.UUID(guid_str).bytes_le)

            ole32 = ctypes.WinDLL("ole32", use_last_error=True)
            ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
            ole32.CoInitializeEx.restype = ctypes.c_long
            ole32.CoCreateInstance.argtypes = [
                ctypes.POINTER(_GUID),
                ctypes.c_void_p,
                wintypes.DWORD,
                ctypes.POINTER(_GUID),
                ctypes.POINTER(ctypes.c_void_p),
            ]
            ole32.CoCreateInstance.restype = ctypes.c_long
            ole32.CoUninitialize.argtypes = []
            ole32.CoUninitialize.restype = None

            hr_com = ole32.CoInitializeEx(None, _COINIT_APARTMENTTHREADED)
            # S_OK (0) or S_FALSE (1) both require a matching CoUninitialize.
            # RPC_E_CHANGED_MODE (0x80010106) means already initialized on this thread.
            if hr_com in (0, 1):
                self._com_initialized = True
            self._ole32 = ole32

            clsid = _make_guid(_CLSID_TASKBAR_LIST_STR)
            iid = _make_guid(_IID_ITASKBAR_LIST3_STR)
            ptr = ctypes.c_void_p()
            hr = ole32.CoCreateInstance(
                ctypes.byref(clsid),
                None,
                _CLSCTX_INPROC_SERVER,
                ctypes.byref(iid),
                ctypes.byref(ptr),
            )
            if hr != 0 or not ptr.value:
                self.close()
                return False

            vtable = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
            release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtable[2])
            hr_init_fn = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)(vtable[3])
            set_progress_value = ctypes.WINFUNCTYPE(
                ctypes.c_long,
                ctypes.c_void_p,
                wintypes.HWND,
                ctypes.c_uint64,
                ctypes.c_uint64,
            )(vtable[9])
            set_progress_state = ctypes.WINFUNCTYPE(
                ctypes.c_long,
                ctypes.c_void_p,
                wintypes.HWND,
                ctypes.c_int,
            )(vtable[10])
            set_overlay_icon = ctypes.WINFUNCTYPE(
                ctypes.c_long,
                ctypes.c_void_p,
                wintypes.HWND,
                wintypes.HICON,
                wintypes.LPCWSTR,
            )(vtable[18])

            self._ptr = ptr
            self._release = release
            self._set_progress_value = set_progress_value
            self._set_progress_state = set_progress_state
            self._set_overlay_icon = set_overlay_icon

            hr2 = hr_init_fn(ptr)
            if hr2 != 0:
                self.close()
                return False
            return True
        except Exception:
            self.close()
            return False

    def apply(self, hwnd: int, tbp_flag: int, overlay_hicon: int, description: str) -> bool:
        if not hwnd:
            return False
        if self._ptr is None and not self.init():
            return False
        try:
            hr_state = self._set_progress_state(self._ptr, hwnd, int(tbp_flag))
            hr_val = 0
            if tbp_flag != TBPF_NOPROGRESS:
                hr_val = self._set_progress_value(self._ptr, hwnd, 100, 100)
            hr_ov = self._set_overlay_icon(
                self._ptr, hwnd, int(overlay_hicon or 0), str(description or "")
            )
            return hr_state == 0 and hr_val == 0 and hr_ov == 0
        except Exception:
            return False

    def clear(self, hwnd: int) -> None:
        if not hwnd or self._ptr is None:
            return
        try:
            self._set_progress_state(self._ptr, hwnd, TBPF_NOPROGRESS)
            self._set_overlay_icon(self._ptr, hwnd, 0, "")
        except Exception:
            pass

    def close(self) -> None:
        ptr = self._ptr
        release = self._release
        self._ptr = None
        self._release = None
        self._set_progress_value = None
        self._set_progress_state = None
        self._set_overlay_icon = None
        if ptr is not None and release is not None:
            try:
                release(ptr)
            except Exception:
                pass
        if self._com_initialized and self._ole32 is not None:
            try:
                self._ole32.CoUninitialize()
            except Exception:
                pass
        self._com_initialized = False
        self._ole32 = None


@dataclass
class StatusIconBundle:
    state: str
    taskbar_img: Image.Image
    tray_img: Image.Image
    overlay_img: Image.Image
    hicon_big: int
    hicon_small: int
    hicon_overlay: int
    tbp_flag: int
    tooltip: str


class StatusIconController:
    """Caches status icons & HICONs and updates taskbar (ITaskbarList3 + HICON) & tray."""

    def __init__(
        self,
        base_icon: Image.Image | None = None,
        *,
        create_hicons: bool | None = None,
        window_applier: Callable[[int, int, int], Any] | None = None,
        taskbar_applier: Callable[[int, int, int, str], Any] | None = None,
    ) -> None:
        self._base_icon = _crop_and_square(base_icon) if base_icon is not None else None
        self._use_hicons = (sys.platform == "win32") if create_hicons is None else bool(create_hicons)
        self._window_applier = window_applier or apply_window_hicons
        self._taskbar_applier = taskbar_applier
        self._big_size, self._small_size = get_native_icon_sizes()

        self._cache_lock = threading.Lock()
        self._bundles: dict[str, StatusIconBundle] = {}

        self._cond = threading.Condition()
        self._pending_state: str = "idle"
        self._desired_version: int = 0
        self._applied_tuple: tuple[str, int, bool] | None = None
        self._reapply_at: float | None = None
        self._last_hwnd_seen: int = 0
        self._hwnd: int = 0
        self._tray_icon: Any = None
        self._closed: bool = False
        self._worker: threading.Thread | None = None
        self._prewarm_thread: threading.Thread | None = None

    def _ensure_base_icon(self) -> Image.Image:
        if self._base_icon is None:
            self._base_icon = load_base_icon_image()
        return self._base_icon

    def get_bundle(self, state: str | None) -> StatusIconBundle:
        norm = normalize_icon_state(state)
        with self._cache_lock:
            existing = self._bundles.get(norm)
            if existing is not None:
                return existing
            base = self._ensure_base_icon()
            taskbar_img = render_status_icon(base, norm, self._big_size, variant="taskbar")
            tray_img = render_status_icon(base, norm, self._small_size, variant="tray")
            overlay_img = render_overlay_badge_icon(norm, size=max(24, self._small_size))
            hicon_big = create_hicon_from_image(taskbar_img) if self._use_hicons else 0
            hicon_small = create_hicon_from_image(tray_img) if self._use_hicons else 0
            hicon_overlay = create_hicon_from_image(overlay_img) if self._use_hicons else 0
            bundle = StatusIconBundle(
                state=norm,
                taskbar_img=taskbar_img,
                tray_img=tray_img,
                overlay_img=overlay_img,
                hicon_big=hicon_big,
                hicon_small=hicon_small,
                hicon_overlay=hicon_overlay,
                tbp_flag=get_state_tbp_flag(norm),
                tooltip=get_state_tooltip(norm),
            )
            self._bundles[norm] = bundle
            return bundle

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
        new_hwnd = int(hwnd or 0)
        with self._cond:
            if self._closed:
                return
            changed = new_hwnd != self._hwnd
            self._hwnd = new_hwnd
            if new_hwnd:
                self._last_hwnd_seen = new_hwnd
                if changed:
                    # One-shot re-apply after Explorer registers the taskbar button.
                    self._reapply_at = time.monotonic() + _TASKBAR_REAPPLY_DELAY_SEC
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

    def _worker_loop(self) -> None:
        bridge: _Win32TaskbarBridge | None = None
        if self._use_hicons and self._taskbar_applier is None:
            bridge = _Win32TaskbarBridge()
            bridge.init()

        try:
            while True:
                with self._cond:
                    while not self._closed:
                        state = self._pending_state
                        hwnd = self._hwnd
                        tray = self._tray_icon
                        key = (state, hwnd, tray is not None)
                        if key != self._applied_tuple and (hwnd or tray is not None):
                            break
                        if self._reapply_at is not None and hwnd:
                            remaining = self._reapply_at - time.monotonic()
                            if remaining <= 0:
                                self._reapply_at = None
                                break
                            self._cond.wait(timeout=remaining)
                            continue
                        self._cond.wait()
                    if self._closed:
                        if bridge is not None and self._last_hwnd_seen:
                            bridge.clear(self._last_hwnd_seen)
                        return
                    state = self._pending_state
                    hwnd = self._hwnd
                    tray = self._tray_icon
                    key = (state, hwnd, tray is not None)

                try:
                    bundle = self.get_bundle(state)
                except Exception:
                    with self._cond:
                        self._applied_tuple = key
                    continue

                if hwnd:
                    try:
                        self._window_applier(hwnd, bundle.hicon_big, bundle.hicon_small)
                    except Exception:
                        pass
                    try:
                        if self._taskbar_applier is not None:
                            self._taskbar_applier(
                                hwnd, bundle.tbp_flag, bundle.hicon_overlay, bundle.tooltip
                            )
                        elif bridge is not None:
                            bridge.apply(
                                hwnd, bundle.tbp_flag, bundle.hicon_overlay, bundle.tooltip
                            )
                    except Exception:
                        pass

                if tray is not None:
                    try:
                        if hasattr(tray, "apply_cached_icon"):
                            tray.apply_cached_icon(bundle.hicon_small, bundle.tooltip, bundle.tray_img)
                        else:
                            tray.icon = bundle.tray_img
                            tray.title = bundle.tooltip
                    except Exception:
                        pass

                with self._cond:
                    self._applied_tuple = key
        finally:
            if bridge is not None:
                bridge.close()

    def close(self) -> None:
        with self._cond:
            if self._closed:
                return
            self._closed = True
            self._hwnd = 0
            self._tray_icon = None
            self._reapply_at = None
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

        if self._use_hicons:
            for bundle in bundles:
                if bundle.hicon_big:
                    destroy_hicon(bundle.hicon_big)
                if bundle.hicon_small and bundle.hicon_small != bundle.hicon_big:
                    destroy_hicon(bundle.hicon_small)
                if bundle.hicon_overlay and bundle.hicon_overlay not in (
                    bundle.hicon_big,
                    bundle.hicon_small,
                ):
                    destroy_hicon(bundle.hicon_overlay)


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
