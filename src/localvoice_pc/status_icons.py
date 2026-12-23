"""Unified Liquid Prism circular radial-halo icons for Windows 11 taskbar & system tray.

Zero-lag architecture:
- Keeps the original tight-cropped Liquid Prism Orb large and untouched — NO hard
  borders, NO dark contact lips, NO rectangular taskbar progress box, NO corner dot.
- Renders a mathematically smooth circular radiating glow (_render_circular_halo)
  that softly diffuses outward from behind the icon to 0 alpha before canvas edges.
- Calls SetCurrentProcessExplicitAppUserModelID before window creation so Windows 11
  detaches the running taskbar button from any static .lnk icon cache.
- Switches window/taskbar HICON via WM_SETICON + SetWindowPos(SWP_FRAMECHANGED)
  (without stealing focus), and clears ITaskbarList3 progress/overlay cleanly.
- Reuses cached in-memory Win32 HICON handles (CreateIconFromResourceEx, zero disk
  writes) for both taskbar and pystray tray icons on a single coalescing worker thread.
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

import numpy as np
from PIL import Image, ImageDraw

VALID_STATES = ("idle", "recording", "processing")

# Win32 TBPFLAG constants for ITaskbarList3::SetProgressState
TBPF_NOPROGRESS = 0x0
TBPF_INDETERMINATE = 0x1
TBPF_NORMAL = 0x2  # Green on Windows 10/11 taskbar
TBPF_ERROR = 0x4   # Red on Windows 10/11 taskbar
TBPF_PAUSED = 0x8  # Amber/Yellow on Windows 10/11 taskbar

# Unified soft 360° circular radial glow behind the transparent-background circular orb
STATE_STYLES: dict[str, dict[str, Any]] = {
    "idle": {
        "halo_rgb": (46, 228, 108),
        "taskbar_alpha": 215,
        "tray_alpha": 230,
        "tbp_flag": TBPF_NOPROGRESS,
        "tooltip": "LocalVoice PC · 待机就绪",
    },
    "recording": {
        "halo_rgb": (255, 42, 54),
        "taskbar_alpha": 255,
        "tray_alpha": 255,
        "tbp_flag": TBPF_NOPROGRESS,
        "tooltip": "LocalVoice PC · 正在录音...",
    },
    "processing": {
        "halo_rgb": (255, 174, 24),
        "taskbar_alpha": 225,
        "tray_alpha": 235,
        "tbp_flag": TBPF_NOPROGRESS,
        "tooltip": "LocalVoice PC · 正在识别处理...",
    },
}

_WM_SETICON = 0x0080
_ICON_SMALL = 0
_ICON_BIG = 1
_SMTO_ABORTIFHUNG = 0x0002
_SWP_NOSIZE = 0x0001
_SWP_NOMOVE = 0x0002
_SWP_NOZORDER = 0x0004
_SWP_NOACTIVATE = 0x0010
_SWP_FRAMECHANGED = 0x0020
_SWP_REFRESH_ICON_FLAGS = (
    _SWP_NOSIZE | _SWP_NOMOVE | _SWP_NOZORDER | _SWP_NOACTIVATE | _SWP_FRAMECHANGED
)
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


def set_process_app_user_model_id(app_id: str = "LocalVoice.PC.Desktop") -> bool:
    """Assign explicit AppUserModelID so Windows 11 renders live WM_SETICON on the taskbar."""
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
    draw.ellipse((56, 56, size - 56, size - 56), outline=(52, 232, 108, 230), width=12)
    return _crop_and_square(img)


def _extract_circular_orb(base_icon: Image.Image, radius_ratio: float = 0.806) -> Image.Image:
    """Cut out the circular Liquid Prism glass orb cleanly so the outer dark square is transparent."""
    sq = _crop_and_square(base_icon)
    arr = np.array(sq, dtype=np.float32)
    h, w = arr.shape[:2]
    cx, cy = w * 0.5, h * 0.5
    yy, xx = np.meshgrid(
        np.arange(h, dtype=np.float32) + 0.5,
        np.arange(w, dtype=np.float32) + 0.5,
        indexing="ij",
    )
    r = np.hypot(xx - cx, yy - cy)
    orb_r = (min(w, h) * 0.5) * float(radius_ratio)
    feather = max(1.5, min(w, h) * 0.005)
    mask = np.clip((orb_r + feather - r) / (2.0 * feather), 0.0, 1.0)
    arr[:, :, 3] = np.clip(arr[:, :, 3] * mask, 0.0, 255.0)
    orb = Image.fromarray(np.rint(arr).astype(np.uint8), mode="RGBA")
    return _crop_and_square(orb)


def _render_circular_halo(
    canvas_size: int,
    rgb: tuple[int, int, int],
    peak_alpha: int,
    inner_r: float,
    outer_r: float,
) -> Image.Image:
    """Render a perfectly circular soft radial glow fading smoothly to 0 alpha at outer_r."""
    coords = np.arange(canvas_size, dtype=np.float32) + 0.5
    center = canvas_size * 0.5
    yy, xx = np.meshgrid(coords, coords, indexing="ij")
    r = np.hypot(xx - center, yy - center)

    span = max(1e-3, float(outer_r - inner_r))
    t = np.clip((r - inner_r) / span, 0.0, 1.0)
    weight = np.where(
        r <= inner_r,
        1.0,
        ((1.0 - t) ** 1.1) * (0.5 + 0.5 * np.cos(np.pi * t)),
    )
    weight = np.where(r >= outer_r, 0.0, weight)

    arr = np.empty((canvas_size, canvas_size, 4), dtype=np.uint8)
    arr[:, :, 0] = int(rgb[0])
    arr[:, :, 1] = int(rgb[1])
    arr[:, :, 2] = int(rgb[2])
    arr[:, :, 3] = np.rint(np.clip(weight * float(peak_alpha), 0.0, 255.0)).astype(np.uint8)
    return Image.fromarray(arr, mode="RGBA")


def render_status_icon(
    base_icon: Image.Image,
    state: str,
    size: int,
    *,
    variant: str = "taskbar",
    orb_preextracted: bool = False,
) -> Image.Image:
    """Render the transparent-background circular orb at full size with a 360° radiating halo."""
    norm_state = normalize_icon_state(state)
    style = STATE_STYLES[norm_state]
    target_size = max(16, int(size))

    canvas_size = 256
    if variant == "tray":
        canvas = _render_circular_halo(
            canvas_size,
            style["halo_rgb"],
            style["tray_alpha"],
            inner_r=92.0,
            outer_r=127.5,
        )
        icon_side = 196
        offset = 30
    else:
        canvas = _render_circular_halo(
            canvas_size,
            style["halo_rgb"],
            style["taskbar_alpha"],
            inner_r=96.0,
            outer_r=127.5,
        )
        icon_side = 204
        offset = 26

    orb_img = base_icon if orb_preextracted else _extract_circular_orb(base_icon)
    prepared_orb = orb_img.resize((icon_side, icon_side), Image.Resampling.LANCZOS)
    canvas.paste(prepared_orb, (offset, offset), prepared_orb)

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
        user32.SetWindowPos.argtypes = [
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        user32.SetWindowPos.restype = wintypes.BOOL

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
    """Apply ICON_BIG/ICON_SMALL and trigger non-activating frame refresh for DWM/Explorer."""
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
        if ok:
            _USER32.SetWindowPos(
                _WINTYPES.HWND(hwnd),
                None,
                0,
                0,
                0,
                0,
                _SWP_REFRESH_ICON_FLAGS,
            )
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

    def apply(self, hwnd: int, tbp_flag: int, description: str = "") -> bool:
        """Apply taskbar progress backlight color and ensure no corner overlay dot is shown."""
        if not hwnd:
            return False
        if self._ptr is None and not self.init():
            return False
        try:
            hr_state = self._set_progress_state(self._ptr, hwnd, int(tbp_flag))
            hr_val = 0
            if tbp_flag != TBPF_NOPROGRESS:
                hr_val = self._set_progress_value(self._ptr, hwnd, 100, 100)
            hr_ov = self._set_overlay_icon(self._ptr, hwnd, 0, "")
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
    hicon_big: int
    hicon_small: int
    tbp_flag: int
    tooltip: str


class StatusIconController:
    """Caches halo status icons & HICONs and updates taskbar (HICON + ITaskbarList3) & tray."""

    def __init__(
        self,
        base_icon: Image.Image | None = None,
        *,
        create_hicons: bool | None = None,
        window_applier: Callable[[int, int, int], Any] | None = None,
        taskbar_applier: Callable[[int, int, str], Any] | None = None,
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
            self._base_icon = _extract_circular_orb(load_base_icon_image())
            self._orb_extracted = True
        elif not getattr(self, "_orb_extracted", False):
            self._base_icon = _extract_circular_orb(self._base_icon)
            self._orb_extracted = True
        return self._base_icon

    def get_bundle(self, state: str | None) -> StatusIconBundle:
        norm = normalize_icon_state(state)
        with self._cache_lock:
            existing = self._bundles.get(norm)
            if existing is not None:
                return existing
            orb = self._ensure_base_icon()
            taskbar_img = render_status_icon(
                orb, norm, self._big_size, variant="taskbar", orb_preextracted=True
            )
            tray_img = render_status_icon(
                orb, norm, self._small_size, variant="tray", orb_preextracted=True
            )
            hicon_big = create_hicon_from_image(taskbar_img) if self._use_hicons else 0
            hicon_small = create_hicon_from_image(tray_img) if self._use_hicons else 0
            bundle = StatusIconBundle(
                state=norm,
                taskbar_img=taskbar_img,
                tray_img=tray_img,
                hicon_big=hicon_big,
                hicon_small=hicon_small,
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
                            self._taskbar_applier(hwnd, bundle.tbp_flag, bundle.tooltip)
                        elif bridge is not None:
                            bridge.apply(hwnd, bundle.tbp_flag, bundle.tooltip)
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
