"""FastAPI TestClient tests for REST endpoints, static UI serving, and WebSocket /ws."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from localvoice_pc.config import ConfigStore
from localvoice_pc.server import VoiceController, create_app


@pytest.fixture()
def client(tmp_path: Path) -> tuple[TestClient, Path]:
    store = ConfigStore(data_dir=tmp_path)
    ctrl = VoiceController(config_store=store)
    app = create_app(ctrl, enable_hotkeys=False)
    with TestClient(app) as tc:
        yield tc, tmp_path


def test_get_state_and_ollama_status(client: tuple[TestClient, Path]) -> None:
    tc, _tmp = client
    resp = tc.get("/api/state")
    assert resp.status_code == 200
    data = resp.json()
    for key in (
        "config",
        "hardware",
        "models_status",
        "ollama_status",
        "recording_state",
        "history",
        "api_key_masks",
    ):
        assert key in data
    assert {"sensevoice", "paraformer", "firered", "qwen3"}.issubset(
        set(data["models_status"].keys())
    )

    ollama_resp = tc.get("/api/ollama/status")
    assert ollama_resp.status_code == 200
    odata = ollama_resp.json()
    for key in ("installed", "running", "endpoint", "models", "has_gemma4", "recommended_cmd"):
        assert key in odata


def test_post_privacy_validation(client: tuple[TestClient, Path]) -> None:
    tc, _tmp = client
    r_ok = tc.post("/api/privacy", json={"privacy_mode": "LAN_ONLY"})
    assert r_ok.status_code == 200
    assert r_ok.json()["privacy_mode"] == "LAN_ONLY"

    r_bad = tc.post("/api/privacy", json={"privacy_mode": "YOLO_OPEN"})
    assert r_bad.status_code == 400


@pytest.mark.skipif(sys.platform != "win32", reason="Windows DPAPI only")
def test_post_config_masks_api_key_and_never_persists_plaintext(client: tuple[TestClient, Path]) -> None:
    tc, tmp_path = client
    secret = "sk-test-api-key-visible-only-once-9988"
    resp = tc.post("/api/config", json={"llm_preset": "deepseek", "llm_api_key": secret})
    assert resp.status_code == 200
    body = resp.json()
    assert secret not in json.dumps(body)
    assert body["api_key_masks"]["deepseek"] == "sk-***9988"

    cfg_disk = (tmp_path / "config.json").read_text(encoding="utf-8")
    assert secret not in cfg_disk

    state_body = tc.get("/api/state").json()
    assert secret not in json.dumps(state_body)


def test_post_llm_test_mocked(client: tuple[TestClient, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    tc, _tmp = client
    import localvoice_pc.server as server_mod

    def fake_test(**kwargs):
        return {
            "ok": True,
            "http_code": 200,
            "latency_ms": 123.4,
            "tokens_per_sec": 42.5,
            "model_requested": kwargs["model"],
            "model_responded": kwargs["model"],
            "endpoint_scope": "LOOPBACK",
            "sample_input": "嗯那个你好",
            "sample_output": "你好。",
        }

    monkeypatch.setattr(server_mod, "test_llm_connection", fake_test)
    resp = tc.post("/api/llm/test", json={"llm_model": "gemma4:e2b", "llm_base_url": "http://127.0.0.1:11434/v1"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    assert data["latency_ms"] == 123.4
    assert data["tokens_per_sec"] == 42.5


def test_static_web_files_and_path_traversal_blocked(client: tuple[TestClient, Path]) -> None:
    tc, _tmp = client
    for path in ("/", "/styles.css", "/app.js"):
        r = tc.get(path)
        assert r.status_code == 200, f"Expected 200 for {path}, got {r.status_code}"
    assert tc.get("/../server.py").status_code == 404


def test_websocket_connects(client: tuple[TestClient, Path]) -> None:
    tc, _tmp = client
    with tc.websocket_connect("/ws") as ws:
        msg = ws.receive_json()
        assert msg["type"] == "state_changed"
        assert "recording_state" in msg


def test_post_config_toggle_does_not_trigger_ollama_warmup(
    client: tuple[TestClient, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tc, _tmp = client
    import localvoice_pc.server as server_mod

    # First enable local Ollama config
    r_init = tc.post(
        "/api/config",
        json={"llm_enabled": True, "llm_base_url": "http://127.0.0.1:11434/v1", "llm_model": "gemma4:e2b"},
    )
    assert r_init.status_code == 200

    called = []

    def _fail_ensure(*args, **kwargs):
        called.append(("ensure", args, kwargs))
        return False

    def _fail_warm(*args, **kwargs):
        called.append(("warm", args, kwargs))
        return False

    monkeypatch.setattr(server_mod, "ensure_ollama_running", _fail_ensure)
    monkeypatch.setattr(server_mod, "warm_ollama_model", _fail_warm)

    r_toggle = tc.post("/api/config", json={"vad_continuous": True, "auto_vad": True})
    assert r_toggle.status_code == 200
    assert called == []


def test_state_listener_notified_on_record_lifecycle(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import numpy as np

    store = ConfigStore(data_dir=tmp_path)
    ctrl = VoiceController(config_store=store)
    events: list[str] = []
    ctrl.add_state_listener(events.append)

    monkeypatch.setattr(ctrl.recorder, "start", lambda: None)
    monkeypatch.setattr(ctrl.recorder, "cancel", lambda: None)
    monkeypatch.setattr(ctrl.recorder, "stop", lambda: np.zeros(1600, dtype=np.float32))
    monkeypatch.setattr(ctrl, "_start_streaming_session", lambda cfg: None)
    monkeypatch.setattr(
        ctrl.asr,
        "transcribe",
        lambda *args, **kwargs: {"text": "", "asr_ms": 1.0},
    )

    # Cancel lifecycle: recording -> idle
    assert ctrl.start_recording()["ok"] is True
    assert ctrl.cancel_recording()["ok"] is True
    assert events[-2:] == ["recording", "idle"]

    # Stop lifecycle: recording -> processing -> idle
    events.clear()
    assert ctrl.start_recording()["ok"] is True
    assert ctrl.stop_recording(auto_paste_override=False)["ok"] is True
    assert events == ["recording", "processing", "idle"]
