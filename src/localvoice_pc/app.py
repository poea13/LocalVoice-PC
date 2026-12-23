"""Desktop wrapper using pywebview (WebView2) + pystray tray icon + --headless mode."""

from __future__ import annotations

import argparse
import os
import sys
import threading
import time

import httpx
import uvicorn

from .config import DEFAULT_HOST, DEFAULT_PORT
from .server import VoiceController, create_app
from .status_icons import (
    StatusIconController,
    create_tray_icon,
    get_state_tooltip,
    set_process_app_user_model_id,
)


def _wait_until_ready(url: str, timeout_sec: float = 8.0) -> bool:
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        try:
            resp = httpx.get(f"{url}/api/health", timeout=0.4)
            if resp.status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(0.02)
    return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="LocalVoice PC desktop voice input")
    parser.add_argument("--headless", action="store_true", help="Run FastAPI server without GUI window or tray")
    parser.add_argument("--no-tray", action="store_true", help="Disable system tray icon")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"Loopback port (default {DEFAULT_PORT})")
    args = parser.parse_args(argv)

    host = DEFAULT_HOST
    port = int(args.port)
    url = f"http://{host}:{port}"

    controller = VoiceController()
    fastapi_app = create_app(controller=controller, enable_hotkeys=True)

    is_noconsole = sys.stdout is None or sys.stderr is None
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")

    log_cfg = None if is_noconsole else uvicorn.config.LOGGING_CONFIG

    if args.headless:
        if not is_noconsole:
            print(f"LocalVoice PC headless server listening on {url}")
        uvicorn.run(fastapi_app, host=host, port=port, log_level="info", log_config=log_cfg, access_log=False)
        return 0

    uv_config = uvicorn.Config(
        fastapi_app,
        host=host,
        port=port,
        log_level="warning",
        log_config=log_cfg,
        access_log=False,
    )
    uv_server = uvicorn.Server(uv_config)
    server_thread = threading.Thread(target=uv_server.run, daemon=True, name="localvoice-uvicorn")
    server_thread.start()
    _wait_until_ready(url)

    set_process_app_user_model_id("LocalVoice.PC.Desktop")
    import webview

    status_icons = StatusIconController()
    status_icons.prewarm_async()
    controller.add_state_listener(status_icons.set_state)

    window = webview.create_window(
        "LocalVoice PC",
        url=url,
        width=1120,
        height=760,
        min_size=(820, 600),
        background_color="#0b1120",
    )

    tray_icon = None
    shutting_down = threading.Event()

    def _quit_app(*_args) -> None:
        if shutting_down.is_set():
            return
        shutting_down.set()
        controller.hotkeys.stop()
        controller.recorder.cancel()
        uv_server.should_exit = True
        if tray_icon is not None:
            try:
                tray_icon.stop()
            except Exception:
                pass
        try:
            status_icons.close()
        except Exception:
            pass
        try:
            window.destroy()
        except Exception:
            pass

    def _show_window(*_args) -> None:
        try:
            window.show()
            window.restore()
        except Exception:
            pass

    def _toggle_record(*_args) -> None:
        if controller.recording_state == "recording":
            controller.stop_recording()
        else:
            controller.start_recording()

    def _on_gui_ready() -> None:
        # Wait until WinForms/WebView2 finishes Show() before sending any cross-thread WM_SETICON.
        try:
            window.events.shown.wait(timeout=5.0)
        except Exception:
            pass
        deadline = time.monotonic() + 3.0
        while not shutting_down.is_set() and time.monotonic() < deadline:
            native = getattr(window, "native", None)
            handle = getattr(native, "Handle", None) if native is not None else None
            if handle is not None:
                hwnd = 0
                try:
                    hwnd = int(handle.ToInt64())
                except Exception:
                    try:
                        hwnd = int(handle.ToInt32())
                    except Exception:
                        hwnd = 0
                if hwnd:
                    status_icons.attach_hwnd(hwnd)
                    return
            time.sleep(0.02)

    if not args.no_tray:
        try:
            import pystray

            menu = pystray.Menu(
                pystray.MenuItem("打开 LocalVoice PC", _show_window, default=True),
                pystray.MenuItem("开始 / 停止录音", _toggle_record),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("退出", _quit_app),
            )
            tray_icon = create_tray_icon("LocalVoicePC", get_state_tooltip("idle"), menu, status_icons)
            threading.Thread(target=tray_icon.run, daemon=True, name="localvoice-tray").start()
            status_icons.attach_tray(tray_icon)
        except Exception:
            tray_icon = None

    try:
        webview.start(func=_on_gui_ready, debug=False)
    finally:
        _quit_app()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
