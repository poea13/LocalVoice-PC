"""Tests for user-artwork state icons, >=30fps 360-deg transitions & lake-ripple breathing loops."""

from __future__ import annotations

import sys
import threading
import time

import numpy as np
from PIL import Image
import pytest

from localvoice_pc.status_icons import (
    BREATH_FRAME_COUNT,
    BREATH_FRAME_SEC,
    TRANSITION_FRAME_SEC,
    TRANSITION_STEPS,
    StatusIconController,
    get_state_tooltip,
    load_state_icon_image,
    normalize_icon_state,
    render_breath_frame,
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


def test_apple_transition_timing_monotonic_360_and_vibrant_hue_paths() -> None:
    assert len(TRANSITION_STEPS) == 9
    assert 0.09 <= TRANSITION_FRAME_SEC <= 0.12
    total_sec = len(TRANSITION_STEPS) * TRANSITION_FRAME_SEC
    assert 0.80 <= total_sec <= 1.20, f"Expected serene 0.80..1.20s dissolve, got {total_sec:.3f}s"

    # Taskbar uses pure optical color-wave transitions (angle_deg == 0.0, zero choppy rotation)
    for _prog, angle_deg, _scale in TRANSITION_STEPS:
        assert angle_deg == 0.0, f"Expected zero taskbar rotation, got {angle_deg:.2f}"

    idle = load_state_icon_image("idle")
    rec = load_state_icon_image("recording")
    proc = load_state_icon_image("processing")

    r64 = render_status_icon(None, "recording", 64)
    assert r64.mode == "RGBA" and r64.size == (64, 64)
    assert r64.getpixel((0, 0))[3] == 0

    aura_pts = [(10, 32), (53, 32), (32, 10), (32, 53)]
    for src, dst, path, dst_state in (
        (idle, rec, "blue_to_red", "recording"),
        (rec, proc, "red_to_amber", "processing"),
        (proc, idle, "amber_to_blue", "idle"),
    ):
        mid = render_transition_frame(
            src, dst, 0.5, 64, angle_deg=-180.0, hue_path=path, breathe_scale=1.032, dst_state=dst_state
        )
        assert mid.mode == "RGBA" and mid.size == (64, 64)
        assert mid.getpixel((0, 0))[3] == 0
        assert mid.getpixel((63, 63))[3] == 0
        mr, mg, mb = _mean_pts_rgb(mid, aura_pts)
        assert (max(mr, mg, mb) - min(mr, mg, mb)) > 25.0 or max(mr, mg, mb) > 110.0, (
            f"path={path} midpoint looks muddy: RGB=({mr:.1f},{mg:.1f},{mb:.1f})"
        )

    br_mid = render_transition_frame(
        idle, rec, 0.5, 64, angle_deg=-180.0, hue_path="blue_to_red", breathe_scale=1.032, dst_state="recording"
    )
    mr, mg, mb = _mean_pts_rgb(br_mid, aura_pts)
    assert (max(mr, mg, mb) - min(mr, mg, mb)) > 45.0, (
        f"blue_to_red midpoint should stay vibrant, got RGB=({mr:.1f},{mg:.1f},{mb:.1f})"
    )


def test_lake_ripple_breathing_loops_are_smooth_and_animated() -> None:
    assert BREATH_FRAME_COUNT == 24
    assert 0.09 <= BREATH_FRAME_SEC <= 0.12

    for state in ("recording", "processing"):
        src = load_state_icon_image(state)
        frames = [render_breath_frame(src, state, p, 64) for p in (0.0, 0.25, 0.5, 0.75)]
        for f in frames:
            assert f.mode == "RGBA" and f.size == (64, 64)
            assert f.getpixel((0, 0))[3] == 0
            assert f.getpixel((63, 63))[3] == 0
        # Confirm visible ripple/breathing difference across phases
        a0 = np.array(frames[0], dtype=np.float32)
        a2 = np.array(frames[2], dtype=np.float32)
        mean_diff = float(np.mean(np.abs(a0[:, :, :3] - a2[:, :, :3])))
        assert mean_diff > 2.5, f"{state} breathing frames look nearly static (diff={mean_diff:.2f})"


def test_controller_transition_breathing_preemption_and_idle_sleep() -> None:
    lock = threading.Lock()
    events: list[tuple[float, str]] = []

    def fake_win_apply(hwnd: int, hbig: int, hsmall: int) -> bool:
        with lock:
            events.append((time.monotonic(), "win"))
        return True

    class FakeTray:
        def apply_cached_icon(self, hicon: int, title: str, fallback_img=None) -> None:
            with lock:
                events.append((time.monotonic(), f"tray:{title}"))

    ctrl = StatusIconController(
        create_hicons=False,
        window_applier=fake_win_apply,
        enable_transitions=True,
        enable_breathing=True,
    )
    try:
        ctrl.attach_hwnd(99999)
        ctrl.attach_tray(FakeTray())

        # Wait for initial idle settle
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            with lock:
                if any("待机" in e[1] for e in events):
                    break
            time.sleep(0.02)

        # Prebuild fast path in memory so transition + breath trigger immediately
        ctrl._build_transition_pair("idle", "recording")
        ctrl._build_transition_pair("recording", "idle")
        ctrl._build_breath_loop("recording")

        with lock:
            events.clear()

        ctrl.set_state("recording")
        time.sleep(0.95)
        # Redundant set_state("recording") during active breathing must NOT interrupt the loop
        ctrl.set_state("recording")
        time.sleep(0.45)
        with lock:
            win_count_rec = sum(1 for _, tag in events if tag == "win")
            tray_count_rec = sum(1 for _, tag in events if tag.startswith("tray:"))
        # Expect Explorer-paced transition (9) + breathing frames (>=10 total over ~1.4s)
        assert win_count_rec >= 10, f"Expected Explorer-paced transition+breathing frames, got {win_count_rec}"
        assert tray_count_rec >= 8, f"Expected non-throttled tray updates (>=8), got {tray_count_rec}"

        # Switching back to idle must preempt promptly and settle to 0% idle sleep
        t_switch = time.monotonic()
        ctrl.set_state("idle")
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            with lock:
                if any("待机" in e[1] for e in events):
                    break
            time.sleep(0.02)
        with lock:
            assert any("待机" in e[1] for e in events)
        # Wait for idle settling transition (~0.83s) to finish, then confirm silence
        time.sleep(1.0)
        with lock:
            count_after_settle = len(events)
        time.sleep(0.25)
        with lock:
            count_later = len(events)
        assert count_later == count_after_settle, (
            f"Idle state kept emitting frames ({count_after_settle} -> {count_later}) after {(time.monotonic()-t_switch):.2f}s"
        )
    finally:
        ctrl.close()


def test_controller_preempts_when_breath_loop_not_prewarmed() -> None:
    lock = threading.Lock()
    titles: list[str] = []

    class FakeTray:
        def apply_cached_icon(self, hicon: int, title: str, fallback_img=None) -> None:
            with lock:
                titles.append(title)

    ctrl = StatusIconController(
        create_hicons=False,
        window_applier=lambda h, b, s: True,
        enable_transitions=True,
        enable_breathing=True,
    )
    try:
        ctrl.attach_tray(FakeTray())
        ctrl.set_state("recording")
        # Immediately cancel BEFORE breath loop finishes building: must preempt cleanly!
        time.sleep(0.08)
        t0 = time.monotonic()
        ctrl.set_state("idle")
        deadline = time.monotonic() + 1.2
        while time.monotonic() < deadline:
            with lock:
                if titles and "待机" in titles[-1]:
                    break
            time.sleep(0.02)
        elapsed = time.monotonic() - t0
        assert elapsed < 1.0, f"Preemption blocked for {elapsed:.2f}s"
        with lock:
            assert titles and "待机" in titles[-1]
    finally:
        ctrl.close()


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
        # Verify full transition pair & breathing loops build & clean up cleanly
        ctrl._build_transition_pair("idle", "recording")
        assert len(ctrl._get_cached_transition_frames("idle", "recording")) == len(TRANSITION_STEPS)
        ctrl._build_breath_loop("recording")
        ctrl._build_breath_loop("processing")
        assert len(ctrl._get_cached_breath_frames("recording")) == BREATH_FRAME_COUNT
        assert len(ctrl._get_cached_breath_frames("processing")) == BREATH_FRAME_COUNT
    finally:
        ctrl.close()
        ctrl.close()
        assert ctrl._tray_worker is None or not ctrl._tray_worker.is_alive()


def test_web_transparent_circular_orbs_have_clean_alpha() -> None:
    from pathlib import Path

    web_dir = Path(__file__).resolve().parents[1] / "src" / "localvoice_pc" / "web"
    for name in ("orb_idle.png", "orb_recording.png", "orb_processing.png"):
        fp = web_dir / name
        assert fp.exists(), f"Missing transparent orb asset: {fp}"
        with Image.open(fp) as im:
            rgba = im.convert("RGBA")
            assert rgba.size == (512, 512)
            assert rgba.getpixel((0, 0))[3] == 0
            assert rgba.getpixel((511, 0))[3] == 0
            assert rgba.getpixel((4, 256))[3] == 0
            assert rgba.getpixel((256, 46))[3] > 15, f"{name} missing luminous outer halo at (256, 46)"
            assert rgba.getpixel((256, 256))[3] == 255
