"""Tests for offline ASR model registry, read-only SenseVoice auto-detection, SHA-256 constants, and tag cleaning."""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from localvoice_pc.asr import clean_asr_text
from localvoice_pc.models import MODEL_SPECS, find_model_dir, get_all_models_status

_HEX64 = re.compile(r"^[0-9a-f]{64}$")


def test_all_four_models_have_https_urls_and_valid_sha256() -> None:
    expected_models = {"sensevoice", "paraformer", "firered", "qwen3"}
    assert set(MODEL_SPECS.keys()) == expected_models

    for name, spec in MODEL_SPECS.items():
        # GitHub mirror
        gh = urlsplit(spec.gh_archive_url)
        assert gh.scheme == "https", f"{name} GH URL must be HTTPS"
        assert "github.com" in (gh.hostname or "")
        assert _HEX64.match(spec.gh_archive_sha256), f"{name} GH sha256 invalid"

        # ModelScope mirror
        if spec.ms_archive_url:
            ms = urlsplit(spec.ms_archive_url)
            assert ms.scheme == "https", f"{name} MS URL must be HTTPS"
            assert "modelscope.cn" in (ms.hostname or "")
            assert _HEX64.match(spec.ms_archive_sha256), f"{name} MS sha256 invalid"
        else:
            assert len(spec.ms_files) >= 2, f"{name} MS files missing"
            for fspec in spec.ms_files:
                ms = urlsplit(fspec.url)
                assert ms.scheme == "https", f"{name}/{fspec.filename} MS URL must be HTTPS"
                assert "modelscope.cn" in (ms.hostname or "")
                assert _HEX64.match(fspec.sha256), f"{name}/{fspec.filename} sha256 invalid"


def test_auto_detect_readonly_sensevoice_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from localvoice_pc import models as m

    fake_cache = tmp_path / "android_cache"
    fake_sv = fake_cache / "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09"
    fake_sv.mkdir(parents=True)
    (fake_sv / "model.int8.onnx").write_bytes(b"fake-onnx")
    (fake_sv / "tokens.txt").write_text("a 0\n", encoding="utf-8")
    monkeypatch.setattr(m, "ANDROID_MODEL_CACHE_DIR", fake_cache)

    local_models = tmp_path / "local_models"
    local_models.mkdir()
    path, is_readonly = find_model_dir("sensevoice", models_dir=local_models)
    assert path is not None
    assert is_readonly is True
    assert (path / "model.int8.onnx").exists()
    assert (path / "tokens.txt").exists()

    statuses = get_all_models_status(models_dir=local_models)
    assert statuses["sensevoice"]["installed"] is True
    assert statuses["sensevoice"]["external_readonly"] is True


def test_clean_asr_text_removes_tags_and_collapses_spaces() -> None:
    raw = "<|zh|><|NEUTRAL|><|Speech|><|withitn|>  你好   世界  <|en|> test  "
    assert clean_asr_text(raw) == "你好 世界 test"
    assert clean_asr_text("") == ""
    assert clean_asr_text("<|nospeech|>") == ""


def test_delete_external_requires_explicit_confirmation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from localvoice_pc import models as m

    fake_ext_root = tmp_path / "llama-cpp" / "models"
    fake_qwen = fake_ext_root / "Qwen3-ASR-1.7B"
    fake_qwen.mkdir(parents=True)
    (fake_qwen / "model.safetensors").write_bytes(b"fake")
    monkeypatch.setattr(m, "LOCAL_QWEN3_17B_DIR", fake_qwen)

    with pytest.raises(PermissionError):
        m.delete_model("qwen3_17b", allow_external=False)
    assert fake_qwen.exists()

    m.delete_model("qwen3_17b", allow_external=True)
    assert not fake_qwen.exists()
    assert fake_ext_root.exists()


def test_delete_external_rejects_unexpected_folder_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from localvoice_pc import models as m

    wrong_dir = tmp_path / "important_parent"
    wrong_dir.mkdir(parents=True)
    (wrong_dir / "model.safetensors").write_bytes(b"fake")
    monkeypatch.setattr(m, "LOCAL_QWEN3_17B_DIR", wrong_dir)

    with pytest.raises(PermissionError):
        m.delete_model("qwen3_17b", allow_external=True)
    assert wrong_dir.exists()
