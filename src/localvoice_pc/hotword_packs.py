"""Modular JSON/TXT hotword pack plugin store (pure data, zero code execution).

Designed like router config / plugin packages: users can import `.json` or `.txt`
vocabulary packs, toggle them on/off live without restart, export packs to share,
and remove custom packs while protecting the built-in 2026 Chinese + AI default pack.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import threading
import time
from typing import Any

from .config import DEFAULT_HOTWORDS, get_data_dir

MAX_PACK_BYTES = 256 * 1024
MAX_WORDS_PER_PACK = 500
MAX_WORD_CHARS = 40
BUILTIN_PACK_ID = "2026-zh-ai"

_SAFE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,40}$")
_CTRL_OR_TAG_RE = re.compile(r"[<>\r\n\t\x00-\x1f\x7f]")
_SPLIT_RE = re.compile(r"[,，;；\r\n]+")


def sanitize_word(word: str) -> str:
    cleaned = _CTRL_OR_TAG_RE.sub("", str(word or "")).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned or len(cleaned) > MAX_WORD_CHARS:
        return ""
    return cleaned


def _dedupe_words(words: list[str], *, limit: int = MAX_WORDS_PER_PACK) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for raw in words:
        w = sanitize_word(raw)
        if not w:
            continue
        key = w.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(w)
        if len(out) >= limit:
            break
    return out


def slugify_pack_id(name: str) -> str:
    base = re.sub(r"[^a-z0-9_-]+", "-", str(name or "").strip().lower()).strip("-_")
    if _SAFE_ID_RE.match(base):
        return base[:41]
    return f"pack-{int(time.time())}"


def parse_pack_upload(filename: str, content: str) -> dict[str, Any]:
    """Validate and parse an uploaded `.json` or `.txt` hotword pack into normalized dict."""
    fname = Path(str(filename or "")).name.strip()
    if not fname:
        raise ValueError("Missing pack filename.")
    ext = Path(fname).suffix.lower()
    if ext not in (".json", ".txt"):
        raise ValueError("Only .json and .txt hotword pack files are supported.")
    raw_bytes = (content or "").encode("utf-8")
    if len(raw_bytes) == 0:
        raise ValueError("Uploaded pack file is empty.")
    if len(raw_bytes) > MAX_PACK_BYTES:
        raise ValueError(f"Pack file exceeds {MAX_PACK_BYTES // 1024} KB limit.")

    stem = Path(fname).stem
    if ext == ".txt":
        lines = []
        for line in (content or "").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            lines.extend(_SPLIT_RE.split(stripped))
        words = _dedupe_words(lines)
        if not words:
            raise ValueError("No valid words found in .txt pack.")
        return {
            "id": slugify_pack_id(stem),
            "name": _CTRL_OR_TAG_RE.sub("", stem).strip()[:60] or "Custom Pack",
            "version": "1.0.0",
            "description": "Imported from .txt word list",
            "author": "user",
            "words": words,
        }

    # .json pack
    try:
        data = json.loads(content)
    except ValueError as exc:
        raise ValueError(f"Invalid JSON pack: {exc}") from exc

    if isinstance(data, list):
        raw_words = [str(x) for x in data if isinstance(x, (str, int, float))]
        meta: dict[str, Any] = {}
    elif isinstance(data, dict):
        meta = data
        rw = data.get("words")
        if isinstance(rw, str):
            raw_words = _SPLIT_RE.split(rw)
        elif isinstance(rw, list):
            raw_words = [str(x) for x in rw if isinstance(x, (str, int, float))]
        else:
            raise ValueError("JSON pack must contain a 'words' list (or be a JSON array of strings).")
    else:
        raise ValueError("JSON pack root must be an object or array.")

    words = _dedupe_words(raw_words)
    if not words:
        raise ValueError("No valid words found in JSON pack.")

    raw_id = str(meta.get("id") or stem).strip().lower()
    pack_id = raw_id if _SAFE_ID_RE.match(raw_id) else slugify_pack_id(raw_id or stem)
    if pack_id == BUILTIN_PACK_ID:
        pack_id = f"{BUILTIN_PACK_ID}-custom"

    name = _CTRL_OR_TAG_RE.sub("", str(meta.get("name") or stem)).strip()[:60] or pack_id
    version = _CTRL_OR_TAG_RE.sub("", str(meta.get("version") or "1.0.0")).strip()[:20] or "1.0.0"
    desc = _CTRL_OR_TAG_RE.sub("", str(meta.get("description") or "")).strip()[:160]
    author = _CTRL_OR_TAG_RE.sub("", str(meta.get("author") or "user")).strip()[:40] or "user"

    return {
        "id": pack_id,
        "name": name,
        "version": version,
        "description": desc,
        "author": author,
        "words": words,
    }


def _builtin_pack_payload() -> dict[str, Any]:
    return {
        "id": BUILTIN_PACK_ID,
        "name": "2026 中文与 AI 热词包",
        "version": "1.0.0",
        "description": "涵盖 2026 年度流行语、AI 大模型及显卡/本地部署高频易混词",
        "author": "LocalVoice PC",
        "words": _dedupe_words(_SPLIT_RE.split(DEFAULT_HOTWORDS)),
    }


class HotwordPackStore:
    """Thread-safe local hotword pack store under `<data_dir>/hotword_packs/`."""

    def __init__(self, data_dir: Path | None = None) -> None:
        self.data_dir = Path(data_dir) if data_dir is not None else get_data_dir()
        self.packs_dir = self.data_dir / "hotword_packs"
        self.state_path = self.packs_dir / "_state.json"
        self._lock = threading.RLock()
        self._ensure_initialized()

    def _ensure_initialized(self) -> None:
        with self._lock:
            self.packs_dir.mkdir(parents=True, exist_ok=True)
            builtin_path = self.packs_dir / f"{BUILTIN_PACK_ID}.json"
            if not builtin_path.exists():
                builtin_path.write_text(
                    json.dumps(_builtin_pack_payload(), ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
            if not self.state_path.exists():
                self._save_state({BUILTIN_PACK_ID: True})

    def _load_state(self) -> dict[str, bool]:
        try:
            raw = json.loads(self.state_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return {str(k): bool(v) for k, v in raw.items()}
        except Exception:
            pass
        return {BUILTIN_PACK_ID: True}

    def _save_state(self, state: dict[str, bool]) -> None:
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.state_path)

    def _pack_path(self, pack_id: str) -> Path:
        pid = str(pack_id or "").strip().lower()
        if not _SAFE_ID_RE.match(pid):
            raise ValueError(f"Invalid pack id: {pack_id!r}")
        p = (self.packs_dir / f"{pid}.json").resolve()
        if p.parent != self.packs_dir.resolve():
            raise ValueError("Path traversal blocked.")
        return p

    def _read_pack(self, path: Path) -> dict[str, Any] | None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("words"), list):
                return data
        except Exception:
            pass
        return None

    def list_packs(self) -> list[dict[str, Any]]:
        with self._lock:
            self._ensure_initialized()
            state = self._load_state()
            items: list[dict[str, Any]] = []
            for fp in sorted(self.packs_dir.glob("*.json")):
                if fp.name.startswith("_"):
                    continue
                data = self._read_pack(fp)
                if not data:
                    continue
                pid = str(data.get("id") or fp.stem).strip().lower()
                words = [str(w) for w in data.get("words", []) if sanitize_word(str(w))]
                items.append(
                    {
                        "id": pid,
                        "name": str(data.get("name") or pid),
                        "version": str(data.get("version") or "1.0.0"),
                        "description": str(data.get("description") or ""),
                        "author": str(data.get("author") or "user"),
                        "word_count": len(words),
                        "enabled": bool(state.get(pid, True)),
                        "builtin": pid == BUILTIN_PACK_ID,
                        "sample_words": words[:8],
                    }
                )
            # Keep built-in first
            items.sort(key=lambda x: (0 if x["builtin"] else 1, x["name"].lower()))
            return items

    def import_pack(self, filename: str, content: str) -> dict[str, Any]:
        with self._lock:
            self._ensure_initialized()
            pack = parse_pack_upload(filename, content)
            pid = pack["id"]
            target = self._pack_path(pid)
            tmp = target.with_suffix(".tmp")
            tmp.write_text(json.dumps(pack, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(target)
            state = self._load_state()
            state[pid] = True
            self._save_state(state)
            return {
                "id": pid,
                "name": pack["name"],
                "version": pack["version"],
                "description": pack["description"],
                "author": pack["author"],
                "word_count": len(pack["words"]),
                "enabled": True,
                "builtin": False,
                "sample_words": pack["words"][:8],
            }

    def toggle_pack(self, pack_id: str, enabled: bool) -> dict[str, Any]:
        with self._lock:
            target = self._pack_path(pack_id)
            if not target.exists():
                raise FileNotFoundError(f"Hotword pack not found: {pack_id!r}")
            state = self._load_state()
            pid = target.stem.lower()
            state[pid] = bool(enabled)
            self._save_state(state)
            return {"ok": True, "id": pid, "enabled": bool(enabled)}

    def delete_pack(self, pack_id: str) -> dict[str, Any]:
        with self._lock:
            target = self._pack_path(pack_id)
            pid = target.stem.lower()
            if pid == BUILTIN_PACK_ID:
                raise PermissionError("Built-in 2026 hotword pack cannot be deleted (you can disable it instead).")
            if not target.exists():
                raise FileNotFoundError(f"Hotword pack not found: {pack_id!r}")
            target.unlink(missing_ok=True)
            state = self._load_state()
            state.pop(pid, None)
            self._save_state(state)
            return {"ok": True, "id": pid, "deleted": True}

    def export_pack(self, pack_id: str) -> dict[str, Any]:
        with self._lock:
            target = self._pack_path(pack_id)
            if not target.exists():
                raise FileNotFoundError(f"Hotword pack not found: {pack_id!r}")
            data = self._read_pack(target)
            if data is None:
                raise ValueError(f"Corrupted hotword pack: {pack_id!r}")
            return data

    def get_merged_hotwords(self, manual_hotwords: str = "", *, max_chars: int = 1200) -> str:
        """Merge enabled pack words + manual hotwords, deduplicated and capped for speed."""
        with self._lock:
            self._ensure_initialized()
            state = self._load_state()
            words: list[str] = []
            # Manual user entries take highest priority
            if (manual_hotwords or "").strip():
                words.extend(_SPLIT_RE.split(manual_hotwords))
            for fp in sorted(self.packs_dir.glob("*.json")):
                if fp.name.startswith("_"):
                    continue
                data = self._read_pack(fp)
                if not data:
                    continue
                pid = str(data.get("id") or fp.stem).strip().lower()
                if not state.get(pid, True):
                    continue
                words.extend(str(w) for w in data.get("words", []))

        deduped = _dedupe_words(words, limit=500)
        parts: list[str] = []
        used = 0
        for w in deduped:
            add = len(w) + (2 if parts else 0)
            if used + add > max_chars:
                break
            parts.append(w)
            used += add
        return ", ".join(parts)
