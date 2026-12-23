"""Tests for user-artwork state icons & silky 18-frame Apple-eased hue-journey transitions."""

from __future__ import annotations

import sys
import threading
import time

from PIL import Image
import pytest

from localvoice_pc.status_icons import (
    TRANSITION_FRAME_SEC,
    TRANSITION_STEPS,
    StatusIconController,
    get_state_tooltip,
    load_state_icon_image,
    normalize_icon_state,
    render_status_icon,
    render_transition_frame,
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


def test_production_state_artworks_transparent_and_color_coded() -> None:
    imgs = {st: load_state_icon_image(st) for st in ("idle", "recording", "processing")}
    for _st, img in imgs.items():
        assert img.mode == "RGBA"
        assert img.size == (512, 512)
        assert img.getpixel((0, 0))[3] == 0
        assert img.getpixel((511, 0))[3] == 0
        assert img.getpixel((0, 511))[3] == 0
        assert img.getpixel((511, 511))[3] == 0

    aura_pts = [(56, 256), (456, 256), (256, 56), (256, 456)]
    ir, _ig, ib = _mean_pts_rgb(imgs["idle"], aura_pts)
    rr, _rg, rb = _mean_pts_rgb(imgs["recording"], aura_pts)
    pr, pg, pb = _mean_pts_rgb(imgs["processing"], aura_pts)

    assert ib > ir, f"idle aura should be blue dominant, got RGB=({ir:.1f},{_ig:.1f},{ib:.1f})"
    assert rr > rb, f"recording aura should be red dominant, got RGB=({rr:.1f},{_rg:.1f},{rb:.1f})"
    assert pr > pg > pb, f"processing aura should be amber, got RGB=({pr:.1f},{pg:.1f},{pb:.1f})"

    assert normalize_icon_state("unknown") == "idle"
    assert "待机" in get_state_tooltip("idle")
    assert "录音" in get_state_tooltip("recording")
    assert "识别" in get_state_tooltip("processing")


def test_apple_transition_timing_and_vibrant_hue_paths() -> None:
    assert len(TRANSITION_STEPS) >= 16
    total_sec = len(TRANSITION_STEPS) * TRANSITION_FRAME_SEC
    assert 0.5 <= total_sec <= 0.9, f"Expected graceful 0.5..0.9s transition, got {total_sec:.3f}s"

    idle = load_state_icon_image("idle")
    rec = load_state_icon_image("recording")
    proc = load_state_icon_image("processing")

    r64 = render_status_icon(None, "recording", 64)
    assert r64.mode == "RGBA" and r64.size == (64, 64)
    assert r64.getpixel((0, 0))[3] == 0

    aura_pts = [(10, 32), (53, 32), (32, 10), (32, 53)]
    for src, dst, path in (
        (idle, rec, "blue_to_red"),
        (rec, proc, "red_to_amber"),
        (proc, idle, "amber_to_blue"),
    ):
        mid = render_transition_frame(src, dst, 0.5, 64, angle_deg=14.0, hue_path=path, breathe_scale=1.025)
        assert mid.mode == "RGBA" and mid.size == (64, 64)
        assert mid.getpixel((0, 0))[3] == 0
        assert mid.getpixel((63, 63))[3] == 0
        mr, mg, mb = _mean_pts_rgb(mid, aura_pts)
        # Ensure vibrant luminous midpoint (not muddy gray)
        assert (max(mr, mg, mb) - min(mr, mg, mb)) > 25.0 or max(mr, mg, mb) > 110.0, (
            f"path={path} midpoint looks muddy: RGB=({mr:.1f},{mg:.1f},{mb:.1f})"
        )

    # Specifically confirm rose-magenta / violet saturation on blue_to_red midpoint
    br_mid = render_transition_frame(idle, rec, 0.5, 64, angle_deg=14.0, hue_path="blue_to_red", breathe_scale=1.025)
    mr, mg, mb = _mean_pts_rgb(br_mid, aura_pts)
    assert (max(mr, mg, mb) - min(mr, mg, mb)) > 45.0, (
        f"blue_to_red midpoint should stay vibrant, got RGB=({mr:.1f},{mg:.1f},{mb:.1f})"
    )


def test_controller_nonblocking_coalescing_and_mock_apply() -> None:
    applied_win: list[tuple[int, int, int]] = []
    applied_tray: list[tuple[int, str]] = []
    done = threading.Event()

    def fake_win_apply(hwnd: int, hbig: int, hsmall: int) -> bool:
        applied_win.append((hwnd, hbig, hsmall))
        if applied_tray:
            done.set()
        return True

    class FakeTray:
        def apply_cached_icon(self, hicon: int, title: str, fallback_img=None) -> None:
            applied_tray.append((hicon, title))
            if applied_win:
                done.set()

    ctrl = StatusIconController(
        create_hicons=False,
        window_applier=fake_win_apply,
        enable_transitions=False,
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
        assert done.wait(timeout=2.0)

        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            if applied_tray and "录音" in applied_tray[-1][1]:
                break
            time.sleep(0.02)
        assert applied_win[-1][0] == 12345
        assert "录音" in applied_tray[-1][1]

        ctrl.set_state("idle")
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            if applied_tray and "待机" in applied_tray[-1][1]:
                break
            time.sleep(0.02)
        assert "待机" in applied_tray[-1][1]
    finally:
        ctrl.close()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows HICON API only")
def test_win32_hicon_creation_aumid_and_cleanup() -> None:
    assert set_process_app_user_model_id("LocalVoice.PC.Test") is True

    ctrl = StatusIconController(create_hicons=True, enable_transitions=True)
    try:
        for state in ("idle", "recording", "processing"):
            bundle = ctrl.get_bundle(state)
            assert bundle.hicon_big != 0
            assert bundle.hicon_small != 0
        # Verify full transition pair builds & cleans up cleanly
        ctrl._build_transition_pair("idle", "recording")
        assert len(ctrl._get_cached_transition_frames("idle", "recording")) == len(TRANSITION_STEPS)
    finally:
        ctrl.close()
        ctrl.close()
