"""Tests for the 3-tier privacy firewall, redirect checks, DPAPI roundtrip, and key masking."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx
import pytest

from localvoice_pc.config import ConfigStore
from localvoice_pc.security import (
    CUSTOM_API,
    LAN_ONLY,
    STRICT_LOCAL,
    PrivacyBlockedError,
    dpapi_decrypt,
    dpapi_decrypt_text,
    dpapi_encrypt,
    dpapi_encrypt_text,
    mask_api_key,
    safe_request,
    validate_endpoint,
    validate_redirect,
)


class TestPrivacyFirewall:
    @pytest.mark.parametrize(
        "url",
        [
            "http://127.0.0.1:11434/v1/chat/completions",
            "http://localhost:8080/v1/chat/completions",
            "http://[::1]:11434/v1/chat/completions",
            "https://127.0.0.1:8443/v1",
        ],
    )
    def test_strict_local_allows_loopback(self, url: str) -> None:
        assert validate_endpoint(url, STRICT_LOCAL) == "LOOPBACK"

    @pytest.mark.parametrize(
        "url",
        [
            "http://192.168.1.10:11434/v1",
            "http://10.0.0.5:8080/v1",
            "http://172.16.0.9:8080/v1",
            "http://100.64.0.1:8080/v1",
            "http://100.127.255.254:8080/v1",
            "https://api.deepseek.com/v1/chat/completions",
            "http://example.com/v1",
        ],
    )
    def test_strict_local_blocks_lan_cgnat_public(self, url: str) -> None:
        with pytest.raises(PrivacyBlockedError):
            validate_endpoint(url, STRICT_LOCAL)

    @pytest.mark.parametrize(
        "url,expected",
        [
            ("http://127.0.0.1:11434/v1", "LOOPBACK"),
            ("http://192.168.2.10:11434/v1", "LAN"),
            ("http://10.1.2.3:8080/v1", "LAN"),
            ("http://172.20.1.5:8080/v1", "LAN"),
        ],
    )
    def test_lan_only_allows_loopback_and_rfc1918(self, url: str, expected: str) -> None:
        assert validate_endpoint(url, LAN_ONLY) == expected

    @pytest.mark.parametrize(
        "url",
        [
            "http://100.64.0.1:11434/v1",
            "https://100.100.100.200/v1",
            "https://api.deepseek.com/v1",
            "http://example.com/v1",
        ],
    )
    def test_lan_only_blocks_public_and_cgnat(self, url: str) -> None:
        with pytest.raises(PrivacyBlockedError):
            validate_endpoint(url, LAN_ONLY)

    def test_custom_api_forces_https_for_external(self) -> None:
        assert validate_endpoint("https://api.deepseek.com/v1", CUSTOM_API) == "PUBLIC"
        assert validate_endpoint("http://127.0.0.1:11434/v1", CUSTOM_API) == "LOOPBACK"
        assert validate_endpoint("http://192.168.1.50:8080/v1", CUSTOM_API) == "LAN"

        with pytest.raises(PrivacyBlockedError):
            validate_endpoint("http://api.deepseek.com/v1", CUSTOM_API)
        with pytest.raises(PrivacyBlockedError):
            validate_endpoint("https://100.64.10.1/v1", CUSTOM_API)

    def test_redirect_blocks_https_downgrade_and_ssrf(self) -> None:
        with pytest.raises(PrivacyBlockedError):
            validate_redirect("https://api.example.com/v1", "http://api.example.com/v1", CUSTOM_API)
        with pytest.raises(PrivacyBlockedError):
            validate_redirect("https://api.example.com/v1", "https://127.0.0.1:11434/v1", CUSTOM_API)
        with pytest.raises(PrivacyBlockedError):
            validate_redirect("https://api.example.com/v1", "https://192.168.1.2/admin", CUSTOM_API)
        with pytest.raises(PrivacyBlockedError):
            validate_redirect("https://api.example.com/v1", "https://100.64.0.1/v1", CUSTOM_API)

    def test_safe_request_strips_auth_on_cross_host_redirect(self) -> None:
        seen_headers: list[dict[str, str]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen_headers.append(dict(request.headers))
            if request.url.host == "a.example.com":
                return httpx.Response(302, headers={"Location": "https://b.example.com/final"})
            return httpx.Response(200, json={"ok": True})

        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            resp, scope = safe_request(
                client,
                "GET",
                "https://a.example.com/start",
                CUSTOM_API,
                headers={"Authorization": "Bearer secret-token"},
            )
        assert resp.status_code == 200
        assert scope == "PUBLIC"
        assert "authorization" in seen_headers[0]
        assert "authorization" not in seen_headers[1]


class TestDpapiAndMasking:
    @pytest.mark.skipif(sys.platform != "win32", reason="Windows DPAPI only")
    def test_dpapi_bytes_and_text_roundtrip(self) -> None:
        secret = "sk-test-secret-key-9876543210-中文"
        enc = dpapi_encrypt(secret.encode("utf-8"))
        assert enc != secret.encode("utf-8")
        assert dpapi_decrypt(enc).decode("utf-8") == secret

        token = dpapi_encrypt_text(secret)
        assert token.startswith("dpapi:")
        assert secret not in token
        assert dpapi_decrypt_text(token) == secret

    def test_dpapi_decrypt_text_refuses_plaintext(self) -> None:
        with pytest.raises(ValueError):
            dpapi_decrypt_text("sk-plaintext-not-encrypted")

    def test_mask_api_key(self) -> None:
        assert mask_api_key("") == ""
        assert mask_api_key("abcd") == "****"
        assert mask_api_key("sk-1234567890abcdef") == "sk-***cdef"
        assert "1234567890" not in mask_api_key("sk-1234567890abcdef")

    @pytest.mark.skipif(sys.platform != "win32", reason="Windows DPAPI only")
    def test_config_store_never_writes_plaintext_key_or_history(self, tmp_path: Path) -> None:
        secret = "sk-super-secret-value-4321"
        history_text = "绝密语音转写测试内容"
        store = ConfigStore(data_dir=tmp_path)
        store.update_config({"llm_preset": "deepseek", "llm_api_key": secret})
        store.append_history({"raw_text": history_text, "final_text": history_text})

        cfg_raw = (tmp_path / "config.json").read_text(encoding="utf-8")
        assert secret not in cfg_raw
        parsed = json.loads(cfg_raw)
        assert parsed["llm_api_keys_enc"]["deepseek"].startswith("dpapi:")

        hist_bytes = (tmp_path / "history.bin").read_bytes()
        assert history_text.encode("utf-8") not in hist_bytes

        reloaded = ConfigStore(data_dir=tmp_path)
        assert reloaded.get_api_key("deepseek") == secret
        assert reloaded.get_api_key_masks()["deepseek"] == "sk-***4321"
        assert reloaded.load_history()[0]["final_text"] == history_text
