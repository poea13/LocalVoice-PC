"""Tests for unified Liquid Prism glowing-halo taskbar & tray icons."""

from __future__ import annotations

import sys
import threading
import time

from PIL import Image
import pytest

from localvoice_pc.status_icons import (
    TBPF_ERROR,
    TBPF_NORMAL,
    TBPF_PAUSED,
    StatusIconController,
    _Win32TaskbarBridge,
    get_state_tbp_flag,
    get_state_tooltip,
    load_base_icon_image,
    normalize_icon_state,
    render_status_icon,
    set_process_app_user_model_id,
)


def _mean_halo_rgb(img: Image.Image) -> tuple[float, float, float]:
    """Sample opaque/bright pixels along the glowing halo band around the squircle."""
    w, h = img.size
    samples: list[tuple[int, int, int]] = []
    ring_x = max(1, int(w * 0.14))
    for x in (ring_x, w - 1 - ring_x):
        for y in range(int(h * 0.28), int(h * 0.72)):
            r, g, b, a = img.getpixel((x, y))
            if a >= 140:
                samples.append((r, g, b))
    assert samples, f"No halo pixels found at x={ring_x} for size={img.size}"
    n = float(len(samples))
    return (
        sum(p[0] for p in samples) / n,
        sum(p[1] for p in samples) / n,
        sum(p[2] for p in samples) / n,
    )


def _mean_center_rgb(img: Image.Image) -> tuple[float, float, float, float]:
    w, h = img.size
    samples: list[tuple[int, int, int, int]] = []
    for x in range(int(w * 0.35), int(w * 0.65)):
        for y in range(int(h * 0.35), int(h * 0.65)):
            samples.append(img.getpixel((x, y)))
    n = float(len(samples))
    return (
        sum(p[0] for p in samples) / n,
        sum(p[1] for p in samples) / n,
        sum(p[2] for p in samples) / n,
        sum(p[3] for p in samples) / n,
    )


def test_render_status_icon_modes_and_dimensions() -> None:
    base = load_base_icon_image()
    for state in ("idle", "recording", "processing", "unknown_state"):
        tb = render_status_icon(base, state, 64, variant="taskbar")
        assert tb.mode == "RGBA"
        assert tb.size == (64, 64)

        tr32 = render_status_icon(base, state, 32, variant="tray")
        assert tr32.mode == "RGBA"
        assert tr32.size == (32, 32)

        tr16 = render_status_icon(base, state, 16, variant="tray")
        assert tr16.mode == "RGBA"
        assert tr16.size == (16, 16)

    assert normalize_icon_state("unknown_state") == "idle"
    assert get_state_tbp_flag("idle") == TBPF_NORMAL
    assert get_state_tbp_flag("recording") == TBPF_ERROR
    assert get_state_tbp_flag("processing") == TBPF_PAUSED
    assert get_state_tbp_flag("unknown_state") == TBPF_NORMAL
    assert "待机" in get_state_tooltip("idle")
    assert "录音" in get_state_tooltip("recording")
    assert "识别" in get_state_tooltip("processing")


def test_halo_color_dominance_no_edge_clip_and_center_consistency() -> None:
    base = load_base_icon_image()
    idle_img = render_status_icon(base, "idle", 64, variant="taskbar")
    rec_img = render_status_icon(base, "recording", 64, variant="taskbar")
    proc_img = render_status_icon(base, "processing", 64, variant="taskbar")

    ir, ig, ib = _mean_halo_rgb(idle_img)
    rr, rg, rb = _mean_halo_rgb(rec_img)
    pr, pg, pb = _mean_halo_rgb(proc_img)

    assert ig > ir * 1.35 and ig > ib * 1.15, (
        f"idle halo should be emerald green dominant, got RGB=({ir:.1f},{ig:.1f},{ib:.1f})"
    )
    assert rr > rb * 1.6 and rr > rg * 1.4, (
        f"recording halo should be vivid red dominant, got RGB=({rr:.1f},{rg:.1f},{rb:.1f})"
    )
    assert pr > pg > pb, f"processing halo should be warm amber, got RGB=({pr:.1f},{pg:.1f},{pb:.1f})"

    # Smooth falloff to near-zero alpha at canvas edges (zero halo clipping).
    for img in (idle_img, rec_img, proc_img):
        edge_a = img.getpixel((0, 32))[3]
        assert edge_a < 18, f"Expected near-zero edge alpha, got {edge_a}"

    # Center orb remains opaque & visually consistent across all 3 states.
    ci = _mean_center_rgb(idle_img)
    cr = _mean_center_rgb(rec_img)
    cp = _mean_center_rgb(proc_img)
    assert ci[3] > 240 and cr[3] > 240 and cp[3] > 240
    for ch in range(3):
        assert abs(ci[ch] - cr[ch]) < 8.0
        assert abs(ci[ch] - cp[ch]) < 8.0


def test_controller_nonblocking_coalescing_and_mock_apply() -> None:
    applied_win: list[tuple[int, int, int]] = []
    applied_tb: list[tuple[int, int, str]] = []
    applied_tray: list[tuple[int, str]] = []
    done = threading.Event()

    def _check_done() -> None:
        if applied_win and applied_tb and applied_tray:
            done.set()

    def fake_win_apply(hwnd: int, hbig: int, hsmall: int) -> bool:
        applied_win.append((hwnd, hbig, hsmall))
        _check_done()
        return True

    def fake_taskbar_apply(hwnd: int, tbp_flag: int, desc: str) -> bool:
        applied_tb.append((hwnd, tbp_flag, desc))
        _check_done()
        return True

    class FakeTray:
        def apply_cached_icon(self, hicon: int, title: str, fallback_img=None) -> None:
            applied_tray.append((hicon, title))
            _check_done()

    ctrl = StatusIconController(
        create_hicons=False,
        window_applier=fake_win_apply,
        taskbar_applier=fake_taskbar_apply,
    )
    try:
        t0 = time.perf_counter()
        for i in range(50):
            ctrl.set_state("recording" if i % 2 == 0 else "idle")
        ctrl.set_state("recording")
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        assert elapsed_ms < 50.0, f"set_state loop blocked for {elapsed_ms:.2f}ms"

        ctrl.attach_hwnd(12345)
        ctrl.attach_tray(FakeTray())
        assert done.wait(timeout=2.0), "Worker thread did not apply status icon update"

        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            if applied_tb and applied_tb[-1][1] == TBPF_ERROR and applied_tray and "录音" in applied_tray[-1][1]:
                break
            time.sleep(0.02)
        assert applied_win[-1][0] == 12345
        assert applied_tb[-1][0] == 12345
        assert applied_tb[-1][1] == TBPF_ERROR
        assert "录音" in applied_tb[-1][2]
        assert "录音" in applied_tray[-1][1]

        # Switch back to idle -> TBPF_NORMAL (green)
        ctrl.set_state("idle")
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            if applied_tb[-1][1] == TBPF_NORMAL:
                break
            time.sleep(0.02)
        assert applied_tb[-1][1] == TBPF_NORMAL
        assert "待机" in applied_tb[-1][2]
    finally:
        ctrl.close()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows HICON/COM API only")
def test_win32_hicon_creation_aumid_and_cleanup() -> None:
    assert set_process_app_user_model_id("LocalVoice.PC.Test") is True

    ctrl = StatusIconController(create_hicons=True)
    try:
        for state in ("idle", "recording", "processing"):
            bundle = ctrl.get_bundle(state)
            assert bundle.hicon_big != 0
            assert bundle.hicon_small != 0
    finally:
        ctrl.close()
        ctrl.close()  # idempotent double-close safety

    bridge = _Win32TaskbarBridge()
    try:
        assert bridge.init() is True
    finally:
        bridge.close()
        bridge.close()
