"""Global hotkey listener (pynput) and clipboard-preserving Windows SendInput Ctrl+V auto-paste."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
import struct
import sys
import threading
import time
from typing import Callable

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_LMENU = 0xA4
VK_RMENU = 0xA5
VK_V = 0x56

# ---------------------------------------------------------------------------
# Win32 SendInput structs (x64-safe union sizing!)
# ---------------------------------------------------------------------------

ULONG_PTR = ctypes.c_size_t


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", _MOUSEINPUT),
        ("ki", _KEYBDINPUT),
        ("hi", _HARDWAREINPUT),
    ]


class _INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("union", _INPUT_UNION),
    ]


def _get_clipboard_text() -> str | None:
    if sys.platform != "win32":
        return None
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.GetClipboardData.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]

    for _ in range(5):
        if user32.OpenClipboard(None):
            try:
                if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
                    return None
                handle = user32.GetClipboardData(CF_UNICODETEXT)
                if not handle:
                    return None
                ptr = kernel32.GlobalLock(handle)
                if not ptr:
                    return None
                try:
                    return ctypes.wstring_at(ptr)
                finally:
                    kernel32.GlobalUnlock(handle)
            finally:
                user32.CloseClipboard()
        time.sleep(0.015)
    return None


def _set_clipboard_text(text: str) -> bool:
    if sys.platform != "win32":
        return False
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    user32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p

    encoded = text.encode("utf-16-le") + b"\x00\x00"
    for _ in range(5):
        if user32.OpenClipboard(None):
            h_mem = None
            try:
                user32.EmptyClipboard()
                h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(encoded))
                if not h_mem:
                    return False
                ptr = kernel32.GlobalLock(h_mem)
                if not ptr:
                    kernel32.GlobalFree(h_mem)
                    return False
                ctypes.memmove(ptr, encoded, len(encoded))
                kernel32.GlobalUnlock(h_mem)
                if not user32.SetClipboardData(CF_UNICODETEXT, h_mem):
                    kernel32.GlobalFree(h_mem)
                    return False
                h_mem = None  # Clipboard owns handle now
                return True
            finally:
                user32.CloseClipboard()
        time.sleep(0.015)
    return False


def _configure_user32_win32() -> None:
    if sys.platform != "win32":
        return
    u = ctypes.windll.user32
    u.GetForegroundWindow.restype = wintypes.HWND
    u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    u.GetWindowThreadProcessId.restype = wintypes.DWORD
    u.IsWindow.argtypes = [wintypes.HWND]
    u.IsWindow.restype = wintypes.BOOL
    u.IsWindowVisible.argtypes = [wintypes.HWND]
    u.IsWindowVisible.restype = wintypes.BOOL
    u.IsIconic.argtypes = [wintypes.HWND]
    u.IsIconic.restype = wintypes.BOOL
    u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    u.ShowWindow.restype = wintypes.BOOL
    u.SetForegroundWindow.argtypes = [wintypes.HWND]
    u.SetForegroundWindow.restype = wintypes.BOOL


_configure_user32_win32()


def get_foreground_hwnd() -> int:
    if sys.platform != "win32":
        return 0
    try:
        return int(ctypes.windll.user32.GetForegroundWindow() or 0)
    except Exception:
        return 0


def get_hwnd_pid(hwnd: int) -> int:
    if sys.platform != "win32" or not hwnd:
        return 0
    try:
        pid = wintypes.DWORD(0)
        ctypes.windll.user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
        return int(pid.value)
    except Exception:
        return 0


def is_external_valid_hwnd(hwnd: int) -> bool:
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        user32 = ctypes.windll.user32
        if not user32.IsWindow(wintypes.HWND(hwnd)):
            return False
        if not user32.IsWindowVisible(wintypes.HWND(hwnd)):
            return False
        pid = get_hwnd_pid(hwnd)
        return pid != 0 and pid != os.getpid()
    except Exception:
        return False


def _send_ctrl_v() -> bool:
    if sys.platform != "win32":
        return False
    user32 = ctypes.windll.user32
    # Release any lingering Alt/Shift keys (e.g. from Right Alt global hotkey)
    # so Chromium/Electron apps never interpret paste as Ctrl+Alt+V or menu mode.
    release_vks = [VK_RMENU, VK_LMENU, VK_MENU]
    events = (_INPUT * (len(release_vks) + 4))()

    def _fill(idx: int, vk: int, flags: int = 0) -> None:
        events[idx].type = INPUT_KEYBOARD
        events[idx].union.ki = _KEYBDINPUT(wVk=vk, wScan=0, dwFlags=flags, time=0, dwExtraInfo=0)

    pos = 0
    for vk in release_vks:
        _fill(pos, vk, KEYEVENTF_KEYUP)
        pos += 1
    _fill(pos, VK_CONTROL, 0)
    _fill(pos + 1, VK_V, 0)
    _fill(pos + 2, VK_V, KEYEVENTF_KEYUP)
    _fill(pos + 3, VK_CONTROL, KEYEVENTF_KEYUP)

    user32.SendInput.argtypes = [wintypes.UINT, ctypes.c_void_p, ctypes.c_int]
    user32.SendInput.restype = wintypes.UINT
    sent = user32.SendInput(len(events), ctypes.byref(events), ctypes.sizeof(_INPUT))
    return sent == len(events)


def _focus_hwnd(hwnd: int) -> bool:
    if not hwnd or sys.platform != "win32":
        return False
    try:
        user32 = ctypes.windll.user32
        if not user32.IsWindow(wintypes.HWND(hwnd)):
            return False
        if user32.IsIconic(wintypes.HWND(hwnd)):
            user32.ShowWindow(wintypes.HWND(hwnd), 9)  # SW_RESTORE
        return bool(user32.SetForegroundWindow(wintypes.HWND(hwnd)))
    except Exception:
        return False


def type_unicode_text(
    text: str,
    *,
    target_hwnd: int = 0,
    release_alt: bool = False,
) -> bool:
    """Type `text` directly at the active cursor using Win32 SendInput KEYEVENTF_UNICODE.

    Bypasses the clipboard and IME composition so live streaming ASR words appear
    immediately inside Electron/Chromium/WeChat/Notepad/VS Code input boxes.
    """
    if not text or sys.platform != "win32":
        return False

    curr_hwnd = get_foreground_hwnd()
    curr_pid = get_hwnd_pid(curr_hwnd)
    if target_hwnd and (curr_pid == os.getpid() or curr_hwnd == 0) and is_external_valid_hwnd(target_hwnd):
        _focus_hwnd(target_hwnd)
        time.sleep(0.05)

    raw = text.encode("utf-16-le")
    code_units = struct.unpack(f"<{len(raw) // 2}H", raw)
    if not code_units:
        return False

    release_vks = (VK_RMENU, VK_LMENU, VK_MENU) if release_alt else ()
    total_events = len(release_vks) + len(code_units) * 2
    events = (_INPUT * total_events)()
    pos = 0
    for vk in release_vks:
        events[pos].type = INPUT_KEYBOARD
        events[pos].union.ki = _KEYBDINPUT(wVk=vk, wScan=0, dwFlags=KEYEVENTF_KEYUP, time=0, dwExtraInfo=0)
        pos += 1
    for cu in code_units:
        events[pos].type = INPUT_KEYBOARD
        events[pos].union.ki = _KEYBDINPUT(wVk=0, wScan=cu, dwFlags=KEYEVENTF_UNICODE, time=0, dwExtraInfo=0)
        pos += 1
        events[pos].type = INPUT_KEYBOARD
        events[pos].union.ki = _KEYBDINPUT(
            wVk=0, wScan=cu, dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, time=0, dwExtraInfo=0
        )
        pos += 1

    user32 = ctypes.windll.user32
    user32.SendInput.argtypes = [wintypes.UINT, ctypes.c_void_p, ctypes.c_int]
    user32.SendInput.restype = wintypes.UINT
    sent = user32.SendInput(total_events, ctypes.byref(events), ctypes.sizeof(_INPUT))
    return sent == total_events


def paste_text_preserving_clipboard(
    text: str,
    *,
    restore_delay_sec: float = 0.45,
    target_hwnd: int = 0,
) -> bool:
    """Copy `text` temporarily, optionally restore target window focus, send Ctrl+V, then restore clipboard."""
    if not text or sys.platform != "win32":
        return False
    previous = _get_clipboard_text()
    if not _set_clipboard_text(text):
        return False

    curr_hwnd = get_foreground_hwnd()
    curr_pid = get_hwnd_pid(curr_hwnd)
    # If the user clicked the Record/Stop button inside LocalVoice PC itself,
    # automatically return focus to the last external dialog/editor before pasting!
    if target_hwnd and (curr_pid == os.getpid() or curr_hwnd == 0) and is_external_valid_hwnd(target_hwnd):
        _focus_hwnd(target_hwnd)
        time.sleep(0.08)
    else:
        time.sleep(0.05)

    ok = _send_ctrl_v()
    if previous is not None:
        def _restore() -> None:
            # Wait >=450ms so Chromium/Electron apps finish reading clipboard before restoring.
            time.sleep(max(0.35, restore_delay_sec))
            try:
                if _get_clipboard_text() == text:
                    _set_clipboard_text(previous)
            except Exception:
                pass

        threading.Thread(target=_restore, daemon=True, name="clipboard-restore").start()
    return ok


class GlobalHotkeyManager:
    """Global keyboard hook supporting right_alt, f9, and ctrl+shift+space in hold/toggle modes."""

    def __init__(
        self,
        hotkey: str = "right_alt",
        capture_mode: str = "hold",
        *,
        on_start: Callable[[], None] | None = None,
        on_stop: Callable[[], None] | None = None,
        on_toggle: Callable[[], None] | None = None,
        on_cancel: Callable[[], None] | None = None,
    ) -> None:
        self._lock = threading.Lock()
        self.hotkey = (hotkey or "right_alt").lower()
        self.capture_mode = (capture_mode or "hold").lower()
        self.on_start = on_start
        self.on_stop = on_stop
        self.on_toggle = on_toggle
        self.on_cancel = on_cancel
        self._listener = None
        self._pressed: set[str] = set()
        self._hotkey_active = False
        self._last_toggle_at = 0.0

    def update(self, hotkey: str, capture_mode: str) -> None:
        with self._lock:
            self.hotkey = (hotkey or "right_alt").lower()
            self.capture_mode = (capture_mode or "hold").lower()
            self._hotkey_active = False
            self._pressed.clear()

    def start(self) -> bool:
        with self._lock:
            if self._listener is not None:
                return True
            try:
                from pynput import keyboard

                self._listener = keyboard.Listener(
                    on_press=self._handle_press,
                    on_release=self._handle_release,
                )
                self._listener.daemon = True
                self._listener.start()
                return True
            except Exception:
                self._listener = None
                return False

    def stop(self) -> None:
        with self._lock:
            listener = self._listener
            self._listener = None
            self._pressed.clear()
            self._hotkey_active = False
        if listener is not None:
            try:
                listener.stop()
            except Exception:
                pass

    @staticmethod
    def _normalize_key(key) -> str:
        from pynput import keyboard

        if key == keyboard.Key.alt_r or key == keyboard.Key.alt_gr:
            return "right_alt"
        if key == keyboard.Key.f9:
            return "f9"
        if key in (keyboard.Key.ctrl, keyboard.Key.ctrl_l, keyboard.Key.ctrl_r):
            return "ctrl"
        if key in (keyboard.Key.shift, keyboard.Key.shift_l, keyboard.Key.shift_r):
            return "shift"
        if key == keyboard.Key.space:
            return "space"
        if key == keyboard.Key.esc:
            return "esc"
        return ""

    def _is_combo_pressed(self, hotkey: str, pressed: set[str]) -> bool:
        if hotkey == "right_alt":
            return "right_alt" in pressed
        if hotkey == "f9":
            return "f9" in pressed
        if hotkey == "ctrl+shift+space":
            return "ctrl" in pressed and "shift" in pressed and "space" in pressed
        return False

    def _handle_press(self, key) -> None:
        token = self._normalize_key(key)
        if not token:
            return

        action = None
        with self._lock:
            if token == "esc" and self._hotkey_active:
                self._hotkey_active = False
                action = "cancel"
            else:
                self._pressed.add(token)
                matched = self._is_combo_pressed(self.hotkey, self._pressed)
                if matched and not self._hotkey_active:
                    self._hotkey_active = True
                    if self.capture_mode == "toggle":
                        now = time.monotonic()
                        if (now - self._last_toggle_at) >= 0.45:
                            self._last_toggle_at = now
                            action = "toggle"
                    else:
                        action = "start"

        self._dispatch(action)

    def _handle_release(self, key) -> None:
        token = self._normalize_key(key)
        if not token:
            return

        action = None
        with self._lock:
            self._pressed.discard(token)
            if self._hotkey_active and not self._is_combo_pressed(self.hotkey, self._pressed):
                self._hotkey_active = False
                if self.capture_mode == "hold":
                    action = "stop"

        self._dispatch(action)

    def _dispatch(self, action: str | None) -> None:
        if not action:
            return
        cb = {
            "start": self.on_start,
            "stop": self.on_stop,
            "toggle": self.on_toggle,
            "cancel": self.on_cancel,
        }.get(action)
        if cb is not None:
            threading.Thread(target=cb, daemon=True, name=f"hotkey-{action}").start()
