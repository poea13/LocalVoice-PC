"""Three-tier privacy firewall, safe HTTP redirect checks, Windows DPAPI, and key masking."""

from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
import ipaddress
import socket
import sys
from typing import Iterable, Mapping
from urllib.parse import urljoin, urlsplit

import httpx

STRICT_LOCAL = "STRICT_LOCAL"
LAN_ONLY = "LAN_ONLY"
CUSTOM_API = "CUSTOM_API"
VALID_PRIVACY_MODES = (STRICT_LOCAL, LAN_ONLY, CUSTOM_API)

SCOPE_LOOPBACK = "LOOPBACK"
SCOPE_LAN = "LAN"
SCOPE_CGNAT = "CGNAT"
SCOPE_PUBLIC = "PUBLIC"
SCOPE_INVALID = "INVALID"

_CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")
_RFC1918_NETWORKS = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
)
_ULA_V6 = ipaddress.ip_network("fc00::/7")
_LINK_LOCAL_V4 = ipaddress.ip_network("169.254.0.0/16")
_LINK_LOCAL_V6 = ipaddress.ip_network("fe80::/10")
_DPAPI_PREFIX = "dpapi:"
_DPAPI_ENTROPY = b"LocalVoicePC-v1-DPAPI"


class PrivacyBlockedError(PermissionError):
    """Raised when an outbound request or redirect violates the privacy firewall."""

    def __init__(self, message: str, scope: str = SCOPE_INVALID, url: str = "") -> None:
        super().__init__(message)
        self.scope = scope
        self.url = url


def _classify_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> str:
    """Classify a concrete IP address into LOOPBACK / LAN / CGNAT / PUBLIC / INVALID."""
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped

    if ip.is_unspecified or ip.is_multicast:
        return SCOPE_INVALID
    if ip.is_loopback:
        return SCOPE_LOOPBACK
    if isinstance(ip, ipaddress.IPv6Address) and ip in _ULA_V6:
        return SCOPE_LAN
    if ip.is_reserved:
        return SCOPE_INVALID

    if isinstance(ip, ipaddress.IPv4Address):
        if ip in _CGNAT_NETWORK:
            return SCOPE_CGNAT
        if ip in _LINK_LOCAL_V4:
            return SCOPE_INVALID
        if any(ip in net for net in _RFC1918_NETWORKS):
            return SCOPE_LAN
        if ip.is_global:
            return SCOPE_PUBLIC
        return SCOPE_INVALID

    # IPv6
    if ip in _LINK_LOCAL_V6:
        return SCOPE_INVALID
    if ip in _ULA_V6:
        return SCOPE_LAN
    if ip.is_global:
        return SCOPE_PUBLIC
    return SCOPE_INVALID


def _try_parse_ip(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    cleaned = host.strip().strip("[]")
    if "%" in cleaned:
        cleaned = cleaned.split("%", 1)[0]
    try:
        return ipaddress.ip_address(cleaned)
    except ValueError:
        return None


def classify_endpoint(url: str) -> str:
    """Classify a URL's host scope without performing DNS resolution."""
    if not url or not isinstance(url, str):
        return SCOPE_INVALID
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return SCOPE_INVALID

    if parts.scheme.lower() not in ("http", "https"):
        return SCOPE_INVALID
    host = parts.hostname
    if not host:
        return SCOPE_INVALID

    host_lower = host.lower().rstrip(".")
    if host_lower == "localhost" or host_lower.endswith(".localhost"):
        return SCOPE_LOOPBACK

    ip = _try_parse_ip(host_lower)
    if ip is not None:
        return _classify_ip(ip)

    return SCOPE_PUBLIC


def _resolve_host_ips(host: str) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    ips: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError:
        return ips
    for info in infos:
        addr = info[4][0]
        ip = _try_parse_ip(addr)
        if ip is not None and ip not in ips:
            ips.append(ip)
    return ips


def normalize_privacy_mode(privacy_mode: str) -> str:
    mode = (privacy_mode or STRICT_LOCAL).strip().upper()
    if mode not in VALID_PRIVACY_MODES:
        raise ValueError(f"Unsupported privacy_mode: {privacy_mode!r}")
    return mode


def _scope_rank(scope: str) -> int:
    # Higher rank = broader network exposure
    return {
        SCOPE_LOOPBACK: 0,
        SCOPE_LAN: 1,
        SCOPE_CGNAT: 2,
        SCOPE_PUBLIC: 3,
        SCOPE_INVALID: 99,
    }.get(scope, 99)


def validate_endpoint(
    url: str,
    privacy_mode: str = STRICT_LOCAL,
    *,
    resolve_dns: bool = False,
) -> str:
    """Validate URL against the 3-tier privacy firewall.

    Returns the effective endpoint scope (`LOOPBACK`, `LAN`, or `PUBLIC`).
    Raises PrivacyBlockedError if blocked.
    """
    mode = normalize_privacy_mode(privacy_mode)
    if not url or not isinstance(url, str):
        raise PrivacyBlockedError("Endpoint URL is empty.", SCOPE_INVALID, str(url))

    try:
        parts = urlsplit(url.strip())
    except ValueError as exc:
        raise PrivacyBlockedError(f"Invalid URL: {exc}", SCOPE_INVALID, url) from exc

    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        raise PrivacyBlockedError(f"Unsupported scheme '{scheme}'. Only HTTP/HTTPS allowed.", SCOPE_INVALID, url)

    host = parts.hostname
    if not host:
        raise PrivacyBlockedError("Endpoint URL is missing hostname.", SCOPE_INVALID, url)

    scope = classify_endpoint(url)
    if scope == SCOPE_INVALID:
        raise PrivacyBlockedError(f"Endpoint host '{host}' is invalid or reserved.", scope, url)

    if resolve_dns and _try_parse_ip(host) is None and host.lower().rstrip(".") != "localhost":
        resolved = _resolve_host_ips(host)
        if resolved:
            scopes = [_classify_ip(ip) for ip in resolved]
            if SCOPE_INVALID in scopes:
                raise PrivacyBlockedError(f"Host '{host}' resolved to invalid/reserved address.", SCOPE_INVALID, url)
            if SCOPE_CGNAT in scopes:
                raise PrivacyBlockedError(f"Host '{host}' resolved to CGNAT (100.64.0.0/10), which is blocked.", SCOPE_CGNAT, url)
            # If a public-looking hostname resolves to loopback/LAN, treat conservatively
            if SCOPE_PUBLIC in scopes:
                scope = SCOPE_PUBLIC
            elif SCOPE_LAN in scopes:
                scope = SCOPE_LAN
            elif SCOPE_LOOPBACK in scopes:
                scope = SCOPE_LOOPBACK
            # Block DNS rebinding in CUSTOM_API if a non-local domain resolves internally
            if mode == CUSTOM_API and any(s in (SCOPE_LOOPBACK, SCOPE_LAN) for s in scopes):
                raise PrivacyBlockedError(
                    f"Blocked domain '{host}' resolving to private/loopback IP (DNS rebinding guard).",
                    SCOPE_INVALID,
                    url,
                )

    if scope == SCOPE_CGNAT:
        raise PrivacyBlockedError(
            "CGNAT addresses (100.64.0.0/10) are blocked in all privacy modes.",
            SCOPE_CGNAT,
            url,
        )

    if mode == STRICT_LOCAL:
        if scope != SCOPE_LOOPBACK:
            raise PrivacyBlockedError(
                f"STRICT_LOCAL blocks {scope} endpoint '{host}'. Only loopback (127.0.0.1 / localhost / ::1) is allowed.",
                scope,
                url,
            )
    elif mode == LAN_ONLY:
        if scope not in (SCOPE_LOOPBACK, SCOPE_LAN):
            raise PrivacyBlockedError(
                f"LAN_ONLY blocks {scope} endpoint '{host}'. Only loopback and RFC1918 LAN are allowed.",
                scope,
                url,
            )
    elif mode == CUSTOM_API:
        if scope == SCOPE_PUBLIC and scheme != "https":
            raise PrivacyBlockedError(
                f"CUSTOM_API requires HTTPS for external endpoint '{host}'.",
                scope,
                url,
            )

    return scope


def is_endpoint_allowed(
    url: str,
    privacy_mode: str = STRICT_LOCAL,
    *,
    resolve_dns: bool = False,
) -> tuple[bool, str, str]:
    """Non-raising helper returning `(allowed, scope, reason)`."""
    try:
        scope = validate_endpoint(url, privacy_mode, resolve_dns=resolve_dns)
        return True, scope, ""
    except PrivacyBlockedError as exc:
        return False, exc.scope, str(exc)


def validate_redirect(
    from_url: str,
    to_url: str,
    privacy_mode: str = STRICT_LOCAL,
    *,
    resolve_dns: bool = False,
) -> str:
    """Validate an HTTP redirect hop against downgrade and SSRF abuse."""
    resolved_to = urljoin(from_url, to_url)
    from_parts = urlsplit(from_url)
    to_parts = urlsplit(resolved_to)

    if from_parts.scheme.lower() == "https" and to_parts.scheme.lower() != "https":
        raise PrivacyBlockedError(
            f"Blocked HTTPS -> {to_parts.scheme.upper()} downgrade redirect.",
            classify_endpoint(resolved_to),
            resolved_to,
        )

    from_scope = classify_endpoint(from_url)
    to_scope = validate_endpoint(resolved_to, privacy_mode, resolve_dns=resolve_dns)

    if from_scope == SCOPE_PUBLIC and to_scope in (SCOPE_LOOPBACK, SCOPE_LAN, SCOPE_CGNAT):
        raise PrivacyBlockedError(
            f"Blocked redirect from public host to {to_scope} address.",
            to_scope,
            resolved_to,
        )

    return to_scope


def validate_download_url(
    url: str,
    *,
    allowed_hosts: Iterable[str] | None = None,
    resolve_dns: bool = False,
) -> str:
    """Strict validator for model downloads: HTTPS required, no private/loopback/CGNAT."""
    if not url or not isinstance(url, str):
        raise PrivacyBlockedError("Download URL is empty.", SCOPE_INVALID, str(url))
    parts = urlsplit(url.strip())
    if parts.scheme.lower() != "https":
        raise PrivacyBlockedError("Model downloads strictly require HTTPS.", SCOPE_INVALID, url)

    scope = classify_endpoint(url)
    if scope != SCOPE_PUBLIC:
        raise PrivacyBlockedError(f"Model download blocked for non-public host scope ({scope}).", scope, url)

    host = (parts.hostname or "").lower()
    if allowed_hosts is not None:
        allowed_lower = {h.lower() for h in allowed_hosts}
        if not any(host == a or host.endswith("." + a) for a in allowed_lower):
            raise PrivacyBlockedError(f"Download host '{host}' is not in the allowlist.", scope, url)

    if resolve_dns:
        resolved = _resolve_host_ips(host)
        for ip in resolved:
            ip_scope = _classify_ip(ip)
            if ip_scope != SCOPE_PUBLIC:
                raise PrivacyBlockedError(
                    f"Download host '{host}' resolved to non-public address ({ip_scope}).",
                    ip_scope,
                    url,
                )

    return scope


def safe_request(
    client: httpx.Client,
    method: str,
    url: str,
    privacy_mode: str = STRICT_LOCAL,
    *,
    max_redirects: int = 5,
    resolve_dns: bool = False,
    **kwargs,
) -> tuple[httpx.Response, str]:
    """Execute an HTTP request with manual redirect validation under the privacy firewall."""
    current_url = url
    scope = validate_endpoint(current_url, privacy_mode, resolve_dns=resolve_dns)
    headers = dict(kwargs.pop("headers", None) or {})
    origin_host = urlsplit(current_url).netloc

    for _ in range(max_redirects + 1):
        resp = client.request(method, current_url, headers=headers, follow_redirects=False, **kwargs)
        if resp.is_redirect:
            location = resp.headers.get("location")
            if not location:
                return resp, scope
            next_url = urljoin(current_url, location)
            scope = validate_redirect(current_url, next_url, privacy_mode, resolve_dns=resolve_dns)
            # Never leak Authorization headers across hosts on redirect
            if urlsplit(next_url).netloc != origin_host:
                for h_key in list(headers.keys()):
                    if h_key.lower() in ("authorization", "api-key", "x-api-key"):
                        headers.pop(h_key, None)
            if resp.status_code in (301, 302, 303) and method.upper() not in ("GET", "HEAD"):
                method = "GET"
                kwargs.pop("json", None)
                kwargs.pop("content", None)
                kwargs.pop("data", None)
            current_url = next_url
            continue
        return resp, scope

    raise PrivacyBlockedError(f"Exceeded max redirects ({max_redirects}).", scope, current_url)


def redact_headers(headers: Mapping[str, str] | None) -> dict[str, str]:
    """Redact sensitive auth headers before logging."""
    if not headers:
        return {}
    out: dict[str, str] = {}
    for k, v in headers.items():
        if k.lower() in ("authorization", "api-key", "x-api-key", "cookie"):
            out[k] = "***REDACTED***"
        else:
            out[k] = v
    return out


# ---------------------------------------------------------------------------
# Windows DPAPI (ctypes) for API keys & history at rest
# ---------------------------------------------------------------------------

class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_byte)),
    ]


_CRYPTPROTECT_UI_FORBIDDEN = 0x1


def _bytes_to_blob(data: bytes) -> tuple[_DATA_BLOB, ctypes.Array]:
    if not data:
        buf = ctypes.create_string_buffer(b"", 1)
        blob = _DATA_BLOB(0, ctypes.cast(buf, ctypes.POINTER(ctypes.c_byte)))
        return blob, buf
    buf = ctypes.create_string_buffer(data, len(data))
    blob = _DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_byte)))
    return blob, buf


def _ensure_windows_dpapi() -> tuple[ctypes.WinDLL, ctypes.WinDLL]:
    if sys.platform != "win32":
        raise RuntimeError("Windows DPAPI is only available on win32.")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    return crypt32, kernel32


def dpapi_encrypt(plaintext: bytes, *, entropy: bytes = _DPAPI_ENTROPY) -> bytes:
    """Encrypt bytes using Windows DPAPI scoped to the current user."""
    crypt32, kernel32 = _ensure_windows_dpapi()
    in_blob, _in_buf = _bytes_to_blob(plaintext)
    ent_blob, _ent_buf = _bytes_to_blob(entropy) if entropy else (None, None)
    out_blob = _DATA_BLOB()

    ent_ptr = ctypes.byref(ent_blob) if ent_blob is not None else None
    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "LocalVoicePC",
        ent_ptr,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error() or None)
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def dpapi_decrypt(ciphertext: bytes, *, entropy: bytes = _DPAPI_ENTROPY) -> bytes:
    """Decrypt bytes previously encrypted with `dpapi_encrypt`."""
    crypt32, kernel32 = _ensure_windows_dpapi()
    in_blob, _in_buf = _bytes_to_blob(ciphertext)
    ent_blob, _ent_buf = _bytes_to_blob(entropy) if entropy else (None, None)
    out_blob = _DATA_BLOB()

    ent_ptr = ctypes.byref(ent_blob) if ent_blob is not None else None
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        ent_ptr,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error() or None)
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def dpapi_encrypt_text(text: str) -> str:
    """Encrypt a UTF-8 string and encode as `dpapi:<base64>`."""
    if not text:
        return ""
    raw = dpapi_encrypt(text.encode("utf-8"))
    return _DPAPI_PREFIX + base64.b64encode(raw).decode("ascii")


def dpapi_decrypt_text(token: str) -> str:
    """Decrypt a `dpapi:<base64>` string back to UTF-8."""
    if not token:
        return ""
    if not token.startswith(_DPAPI_PREFIX):
        raise ValueError("Encrypted secret must use 'dpapi:' prefix (refusing plaintext).")
    b64 = token[len(_DPAPI_PREFIX) :]
    raw = base64.b64decode(b64.encode("ascii"))
    return dpapi_decrypt(raw).decode("utf-8")


def mask_api_key(key: str) -> str:
    """Return a safe masked hint for UI display (e.g. `sk-***1234`)."""
    cleaned = (key or "").strip()
    if not cleaned:
        return ""
    n = len(cleaned)
    if n <= 4:
        return "*" * n
    if n <= 8:
        return "***" + cleaned[-2:]
    if "-" in cleaned[:5]:
        prefix = cleaned.split("-", 1)[0] + "-"
        if len(prefix) <= 5:
            return f"{prefix}***{cleaned[-4:]}"
    return f"{cleaned[:2]}***{cleaned[-4:]}"
