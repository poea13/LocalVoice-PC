"""Tests for modular JSON/TXT hotword pack plugin store."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from localvoice_pc.hotword_packs import BUILTIN_PACK_ID, HotwordPackStore, parse_pack_upload


def test_builtin_pack_seeded_and_protected(tmp_path: Path) -> None:
    store = HotwordPackStore(data_dir=tmp_path)
    packs = store.list_packs()
    assert len(packs) == 1
    assert packs[0]["id"] == BUILTIN_PACK_ID
    assert packs[0]["builtin"] is True
    assert packs[0]["enabled"] is True
    assert packs[0]["word_count"] >= 30

    with pytest.raises(PermissionError):
        store.delete_pack(BUILTIN_PACK_ID)


def test_import_json_and_txt_packs_and_sanitize(tmp_path: Path) -> None:
    store = HotwordPackStore(data_dir=tmp_path)

    # JSON pack with XML injection characters stripped cleanly
    payload = {
        "id": "medical-zh",
        "name": "医疗术语包",
        "version": "1.2.0",
        "description": "诊所常见术语",
        "words": ["核磁共振", "CT扫描", "<script>alert</script>", "CT扫描"],
    }
    meta = store.import_pack("medical.json", json.dumps(payload, ensure_ascii=False))
    assert meta["id"] == "medical-zh"
    assert meta["word_count"] == 3  # deduped CT扫描
    assert meta["enabled"] is True

    # TXT pack with comments and commas
    txt = "# 自定义游戏词\n艾尔登法环, 塞尔达\n空洞骑士\n"
    tmeta = store.import_pack("games.txt", txt)
    assert tmeta["id"] == "games"
    assert tmeta["word_count"] == 3

    merged = store.get_merged_hotwords("专属热词")
    assert merged.startswith("专属热词")
    assert "核磁共振" in merged
    assert "艾尔登法环" in merged
    assert "<" not in merged and ">" not in merged

    # Toggle off medical pack
    store.toggle_pack("medical-zh", False)
    assert "核磁共振" not in store.get_merged_hotwords("")

    # Export works
    exported = store.export_pack("medical-zh")
    assert exported["id"] == "medical-zh"

    # Delete custom pack works
    store.delete_pack("medical-zh")
    assert all(p["id"] != "medical-zh" for p in store.list_packs())


def test_rejects_bad_extension_and_oversized() -> None:
    with pytest.raises(ValueError):
        parse_pack_upload("evil.exe", "bad")
    with pytest.raises(ValueError):
        parse_pack_upload("big.txt", "a," * 150_000)
