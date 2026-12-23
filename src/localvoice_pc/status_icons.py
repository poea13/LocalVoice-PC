"""Unified Liquid Prism status-ring icons for Windows taskbar & system tray.

Zero-lag design:
- Pre-renders all 3 states (idle / recording / processing) once in memory.
- Converts RGBA images directly into Win32 HICON handles from in-memory PNG bytes
  via CreateIconFromResourceEx (zero temp .ico files on disk).
- Switches taskbar & tray icons from a single coalescing worker thread so
  set_state() returns in <0.05ms and never blocks audio, hotkeys, or FastAPI.
"""

from __future__ import annotations

from dataclasses import dataclass
import io
from pathlib import Path
import sys
import threading
from typing import Any, Callable

from PIL import Image, ImageDraw, ImageFilter

VALID_STATES = ("idle", "recording", "processing")

# Harmonized with assets/localvoice.png (obsidian squircle + glass orb) & Apple HIG styles.css
STATE_STYLES: dict[str, dict[str, Any]] = {
    "idle": {
        "outer_glow": (10, 132, 255, 185),
        "ring_outer": (10, 132, 255, 255),
        "ring_inner": (86, 208, 255, 255),
        "rim_highlight": (168, 234, 255, 235),
        "tooltip": "LocalVoice PC · 待机就绪",
    },
    "recording": {
        "outer_glow": (255, 45, 59, 225),
        "ring_outer": (232, 24, 42, 255),
        "ring_inner": (255, 59, 48, 255),
        "rim_highlight": (255, 138, 128, 245),
        "tooltip": "LocalVoice PC · 正在录音...",
    },
    "processing": {
        "outer_glow": (255, 159, 10, 195),
        "ring_outer": (245, 130, 0, 255),
        "ring_inner": (255, 179, 26, 255),
        "rim_highlight": (255, 226, 130, 235),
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


def normalize_icon_state(state: str | None) -> str:
    s = (state or "").strip().lower()
    return s if s in STATE_STYLES else "idle"


def get_state_tooltip(state: str | None) -> str:
    return STATE_STYLES[normalize_icon_state(state)]["tooltip"]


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
    draw.ellipse((56, 56, size - 56, size - 56), outline=(86, 208, 255, 230), width=12)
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


# ==================== Win32 HICON Helpers (64-bit safe) ====================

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


@dataclass
class StatusIconBundle:
    state: str
    taskbar_img: Image.Image
    tray_img: Image.Image
    hicon_big: int
    hicon_small: int
    tooltip: str


class StatusIconController:
    """Caches status icons & HICONs and updates taskbar/tray from a coalescing thread."""

    def __init__(
        self,
        base_icon: Image.Image | None = None,
        *,
        create_hicons: bool | None = None,
        window_applier: Callable[[int, int, int], Any] | None = None,
    ) -> None:
        self._base_icon = _crop_and_square(base_icon) if base_icon is not None else None
        self._use_hicons = (sys.platform == "win32") if create_hicons is None else bool(create_hicons)
        self._window_applier = window_applier or apply_window_hicons
        self._big_size, self._small_size = get_native_icon_sizes()

        self._cache_lock = threading.Lock()
        self._bundles: dict[str, StatusIconBundle] = {}

        self._cond = threading.Condition()
        self._pending_state: str = "idle"
        self._desired_version: int = 0
        self._applied_tuple: tuple[str, int, bool] | None = None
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
