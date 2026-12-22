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


def _make_tray_icon_image():
    from pathlib import Path
    from PIL import Image, ImageDraw

    meipass = getattr(sys, "_MEIPASS", None)
    candidates = []
    if meipass:
        candidates.append(Path(meipass) / "assets" / "localvoice.png")
        candidates.append(Path(meipass) / "assets" / "localvoice.ico")
    repo_assets = Path(__file__).resolve().parents[2] / "assets"
    candidates.extend([repo_assets / "localvoice.png", repo_assets / "localvoice.ico"])
    for cand in candidates:
        if cand.exists():
            try:
                return Image.open(cand).convert("RGBA").resize((64, 64), Image.Resampling.LANCZOS)
            except Exception:
                pass

    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((4, 4, size - 4, size - 4), radius=14, fill=(10, 132, 255, 255))
    return img


def _wait_until_ready(url: str, timeout_sec: float = 8.0) -> bool:
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        try:
            resp = httpx.get(f"{url}/api/health", timeout=0.4)
            if resp.status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(0.08)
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

    import webview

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

    if not args.no_tray:
        try:
            import pystray

            menu = pystray.Menu(
                pystray.MenuItem("打开 LocalVoice PC", _show_window, default=True),
                pystray.MenuItem("开始 / 停止录音", _toggle_record),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("退出", _quit_app),
            )
            tray_icon = pystray.Icon("LocalVoicePC", _make_tray_icon_image(), "LocalVoice PC", menu)
            threading.Thread(target=tray_icon.run, daemon=True, name="localvoice-tray").start()
        except Exception:
            tray_icon = None

    try:
        webview.start(debug=False)
    finally:
        _quit_app()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
