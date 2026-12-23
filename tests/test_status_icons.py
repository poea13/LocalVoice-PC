"""Tests for full-size Liquid Prism icons filled with internal diffusing radial glow."""

from __future__ import annotations

import sys
import threading
import time

from PIL import Image
import pytest

from localvoice_pc.status_icons import (
    TBPF_NOPROGRESS,
    StatusIconController,
    _Win32TaskbarBridge,
    get_state_tbp_flag,
    get_state_tooltip,
    load_base_icon_image,
    normalize_icon_state,
    render_status_icon,
    set_process_app_user_model_id,
)


def _mean_pts_rgb(img: Image.Image, pts: list[tuple[int, int]]) -> tuple[float, float, float]:
    pixels = [img.getpixel(pt) for pt in pts]
    n = float(len(pixels))
    return (
        sum(p[0] for p in pixels) / n,
        sum(p[1] for p in pixels) / n,
        sum(p[2] for p in pixels) / n,
    )


def _lum(rgb: tuple[float, float, float]) -> float:
    return 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]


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

        assert get_state_tbp_flag(state) == TBPF_NOPROGRESS

    assert normalize_icon_state("unknown_state") == "idle"
    assert "待机" in get_state_tooltip("idle")
    assert "录音" in get_state_tooltip("recording")
    assert "识别" in get_state_tooltip("processing")


def test_full_size_internal_radial_glow_colors_and_gradient() -> None:
    base = load_base_icon_image()
    idle_img = render_status_icon(base, "idle", 64, variant="taskbar")
    rec_img = render_status_icon(base, "recording", 64, variant="taskbar")
    proc_img = render_status_icon(base, "processing", 64, variant="taskbar")

    # Zero shrinkage: opaque bounding box keeps full original icon size (>= 56 / 64 px).
    for img in (idle_img, rec_img, proc_img):
        bbox = img.getbbox()
        assert bbox is not None
        assert (bbox[2] - bbox[0]) >= 56
        assert (bbox[3] - bbox[1]) >= 56

    corner_pts = [(12, 12), (51, 12), (12, 51), (51, 51)]
    inner_pts = corner_pts + [(10, 32), (53, 32)]
    mid_pts = [(22, 32), (41, 32), (32, 22), (32, 41)]

    ir, ig, ib = _mean_pts_rgb(idle_img, inner_pts)
    rr, rg, rb = _mean_pts_rgb(rec_img, inner_pts)
    pr, pg, pb = _mean_pts_rgb(proc_img, inner_pts)

    assert ig > ir * 1.35 and ig > ib * 1.15, (
        f"idle interior should be emerald green, got RGB=({ir:.1f},{ig:.1f},{ib:.1f})"
    )
    assert rr > rb * 1.6 and rr > rg * 1.4, (
        f"recording interior should be vivid red, got RGB=({rr:.1f},{rg:.1f},{rb:.1f})"
    )
    assert pr > pg > pb, (
        f"processing interior should be warm amber, got RGB=({pr:.1f},{pg:.1f},{pb:.1f})"
    )
    assert max(rr, rg, rb) > max(ir, ig, ib), (
        f"recording glow peak ({max(rr, rg, rb):.1f}) should exceed idle ({max(ir, ig, ib):.1f})"
    )

    # True radial diffusion gradient: mid-orb glow is brighter than far corner glow.
    for img in (idle_img, rec_img, proc_img):
        mid_l = _lum(_mean_pts_rgb(img, mid_pts))
        corner_l = _lum(_mean_pts_rgb(img, corner_pts))
        assert mid_l > corner_l, f"Expected radial gradient mid ({mid_l:.1f}) > corner ({corner_l:.1f})"

    # Center orb remains opaque with crisp bright highlights.
    for img in (idle_img, rec_img, proc_img):
        assert img.getpixel((32, 32))[3] > 240
        peak = max(
            _lum(img.getpixel((x, y))[:3])
            for x in range(18, 46)
            for y in range(18, 46)
        )
        assert peak > 180, f"Expected crisp center highlight peak > 180, got {peak:.1f}"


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
            if applied_tb and "录音" in applied_tb[-1][2] and applied_tray and "录音" in applied_tray[-1][1]:
                break
            time.sleep(0.02)
        assert applied_win[-1][0] == 12345
        assert applied_tb[-1][0] == 12345
        assert applied_tb[-1][1] == TBPF_NOPROGRESS
        assert "录音" in applied_tb[-1][2]
        assert "录音" in applied_tray[-1][1]

        ctrl.set_state("idle")
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            if "待机" in applied_tb[-1][2]:
                break
            time.sleep(0.02)
        assert applied_tb[-1][1] == TBPF_NOPROGRESS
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
