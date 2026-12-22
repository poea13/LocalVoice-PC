"""Configuration, DPAPI-encrypted secret & history storage, and hardware profile detection."""

from __future__ import annotations

import ctypes
from dataclasses import asdict, dataclass, field
import json
import os
from pathlib import Path
import platform
import sys
import threading
import time
from typing import Any

from .security import (
    STRICT_LOCAL,
    dpapi_decrypt,
    dpapi_decrypt_text,
    dpapi_encrypt,
    dpapi_encrypt_text,
    mask_api_key,
    normalize_privacy_mode,
)

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 18765
VALID_HOTKEYS = ("right_alt", "f9", "ctrl+shift+space")
VALID_CAPTURE_MODES = ("hold", "toggle")
VALID_UI_MODES = ("simple", "pro")
VALID_POLISH_MODES = ("RAW", "CLEAN", "FORMAL", "TRANSLATE_EN", "CUSTOM")
VALID_MODELS = (
    "paraformer_streaming",
    "qwen3_17b_vulkan",
    "qwen3_17b_int8",
    "qwen3_17b",
    "sensevoice",
    "paraformer",
    "firered",
    "qwen3",
)
VALID_SOURCES = ("modelscope", "github")

# Curated 2026 Chinese trending terms + AI/LLM/hardware terms prone to homophone errors.
# Keep compact (~320 chars) so prefill & polish stay ultra-fast without hallucination bias.
DEFAULT_HOTWORDS = (
    "核显, 独显, 显存, 共享显存, Vulkan, DirectML, ROCm, CUDA, Ollama, llama.cpp, GGUF, ONNX, "
    "sherpa-onnx, INT8, FP32, BF16, Q8_0, Q4_K_M, RTF, 流式传输, 千问, Qwen3-ASR, Gemma 4, "
    "DeepSeek, Gemini, Claude, OpenAI, Kimi, GLM, 词元, Token, 智能体, Agent, 具身智能, "
    "世界模型, 多模态, 推理模型, 提示词, 思维链, 幻觉, 微调, LoRA, RAG, MCP, MoE, "
    "上下文窗口, 氛围编程, Vibe Coding, 人工智能治理, 智能向善, 算电协同, "
    "Python, FastAPI, WebSocket, PyInstaller, GitHub, ModelScope, 魔搭, API, SDK, EXE, DLL, JSON, "
    "手搓, 一人公司, 数字员工, 不烧心, 夯爆了, 大结果, 爱你老己, 中式DNA觉醒, 新大众文艺, 友好型, 短剧"
)

ANDROID_MODEL_CACHE_DIR = Path(
    os.environ.get(
        "LOCALVOICE_ANDROID_CACHE_DIR",
        str(Path.home() / ".gemini" / "antigravity" / "scratch" / "local-voice-ime" / ".model_cache" / "extracted"),
    )
)
LOCAL_LLAMA_CPP_DIR = Path(
    os.environ.get("LOCALVOICE_LLAMA_CPP_DIR", r"D:\软件\llama-cpp")
)
LOCAL_QWEN3_17B_DIR = Path(
    os.environ.get("LOCALVOICE_QWEN3_17B_DIR", r"D:\软件\llama-cpp\models\Qwen3-ASR-1.7B")
)
LOCAL_QWEN3_17B_PYTHON = Path(
    os.environ.get("LOCALVOICE_QWEN3_17B_PYTHON", r"D:\软件\llama-cpp\asr_env\Scripts\python.exe")
)


def _has_vulkan_dlls(directory: Path) -> bool:
    return (
        directory.exists()
        and (directory / "llama.dll").exists()
        and (directory / "ggml-vulkan.dll").exists()
        and (directory / "ggml-base.dll").exists()
        and (directory / "ggml.dll").exists()
    )


def find_vulkan_lib_dir() -> Path | None:
    """Locate Vulkan llama.cpp runtime DLLs: bundled frozen -> repo vendor -> external fallback."""
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "vulkan_runtime")
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent / "vulkan_runtime")
    try:
        candidates.append(Path(__file__).resolve().parents[2] / "vendor" / "vulkan_runtime")
    except Exception:
        pass
    candidates.append(LOCAL_LLAMA_CPP_DIR)
    for cand in candidates:
        if _has_vulkan_dlls(cand):
            return cand
    return None


def is_vulkan_available() -> bool:
    """Safe zero-crash check: system vulkan-1.dll loadable and runtime DLLs present."""
    if find_vulkan_lib_dir() is None:
        return False
    try:
        vk = ctypes.WinDLL("vulkan-1.dll")
        return hasattr(vk, "vkEnumerateInstanceVersion") or hasattr(vk, "vkCreateInstance")
    except Exception:
        return False


def _default_active_model() -> str:
    if (LOCAL_QWEN3_17B_DIR / "model.safetensors").exists() and LOCAL_QWEN3_17B_PYTHON.exists():
        return "qwen3_17b"
    return "sensevoice"


def get_data_dir() -> Path:
    """Return the per-user LocalVoice PC data directory (overrideable for tests)."""
    override = os.environ.get("LOCALVOICE_PC_DATA_DIR")
    if override:
        base = Path(override)
    else:
        local_app = os.environ.get("LOCALAPPDATA")
        base = Path(local_app) / "LocalVoicePC" if local_app else Path.home() / ".localvoice_pc"
    base.mkdir(parents=True, exist_ok=True)
    return base


def get_models_dir() -> Path:
    models_dir = get_data_dir() / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    return models_dir


@dataclass
class AppConfig:
    privacy_mode: str = STRICT_LOCAL
    active_model: str = field(default_factory=_default_active_model)
    download_source: str = "modelscope"
    hotkey: str = "right_alt"
    capture_mode: str = "toggle"
    sound_cues: bool = True
    auto_paste: bool = True
    language: str = "zh-CN"
    theme: str = "dark"
    llm_enabled: bool = False
    llm_preset: str = "gemma4_e2b"
    llm_base_url: str = "http://127.0.0.1:11434/v1"
    llm_model: str = "gemma4:e2b"
    llm_polish_mode: str = "CLEAN"
    llm_custom_prompt: str = ""
    llm_timeout_sec: float = 30.0
    max_history: int = 100
    asr_threads: int = field(default_factory=lambda: min(8, max(4, (os.cpu_count() or 8) // 2)))
    use_vulkan: bool = True
    force_arabic_digits: bool = True
    ui_mode: str = "simple"
    auto_vad: bool = False
    vad_silence_ms: int = 1800
    vad_threshold: float = 0.008
    vad_continuous: bool = False
    hotwords: str = DEFAULT_HOTWORDS

    def to_public_dict(self) -> dict[str, Any]:
        return asdict(self)


_CONFIG_FIELDS = {f for f in AppConfig.__dataclass_fields__.keys()}


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def _detect_cpu_name() -> str:
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
        ) as key:
            name, _ = winreg.QueryValueEx(key, "ProcessorNameString")
            if name:
                return str(name).strip()
    except Exception:
        pass
    return platform.processor() or "Unknown CPU"


def _detect_ram_gb() -> float:
    try:
        stat = _MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
            return round(stat.ullTotalPhys / (1024**3), 1)
    except Exception:
        pass
    return 16.0


def _detect_gpu_info() -> tuple[str, float | None]:
    try:
        import winreg

        cls_path = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, cls_path) as base_key:
            for idx in range(8):
                try:
                    with winreg.OpenKey(base_key, f"{idx:04d}") as sub:
                        desc, _ = winreg.QueryValueEx(sub, "DriverDesc")
                        if not desc:
                            continue
                        vram_gb = None
                        for val_name in ("HardwareInformation.qwMemorySize", "HardwareInformation.MemorySize"):
                            try:
                                raw, _ = winreg.QueryValueEx(sub, val_name)
                                if isinstance(raw, int) and raw > 0:
                                    vram_gb = round(raw / (1024**3), 1)
                                    break
                                if isinstance(raw, (bytes, bytearray)) and len(raw) >= 4:
                                    num = int.from_bytes(raw[:8] if len(raw) >= 8 else raw[:4], "little")
                                    if num > 0:
                                        vram_gb = round(num / (1024**3), 1)
                                        break
                            except OSError:
                                continue
                        return str(desc).strip(), vram_gb
                except OSError:
                    continue
    except Exception:
        pass
    return "Integrated / Unknown GPU", None


def get_hardware_profile() -> dict[str, Any]:
    """Return host hardware profile and local Gemma 4 recommendation."""
    cpu = _detect_cpu_name()
    ram_gb = _detect_ram_gb()
    gpu, vram_gb = _detect_gpu_info()
    logical_cores = os.cpu_count() or 4

    # Favor gemma4:e2b on <=4GB iGPU / laptops for snappiest dictation latency,
    # highlight gemma4:e4b when >=24GB system RAM is available.
    recommended_preset = "gemma4_e2b"
    recommended_model = "gemma4:e2b"
    high_quality_model = "gemma4:e4b" if ram_gb >= 24.0 else "gemma4:e2b"
    if ram_gb >= 24.0:
        reason_zh = (
            f"检测到 {ram_gb:.1f} GB 内存，推荐日常极速使用 gemma4:e2b；"
            "追求更高润色质量可切换 gemma4:e4b（CPU/核显混合内存可流畅运行）。"
        )
        reason_en = (
            f"Detected {ram_gb:.1f} GB RAM. gemma4:e2b is recommended for snappy daily polishing; "
            "gemma4:e4b is also supported for higher quality."
        )
    else:
        reason_zh = f"检测到 {ram_gb:.1f} GB 内存，推荐使用轻量极速的 gemma4:e2b。"
        reason_en = f"Detected {ram_gb:.1f} GB RAM. gemma4:e2b is recommended for best speed and memory headroom."

    vk_dir = find_vulkan_lib_dir()
    vk_ok = is_vulkan_available()
    return {
        "cpu": cpu,
        "logical_cores": logical_cores,
        "ram_gb": ram_gb,
        "gpu": gpu,
        "gpu_vram_gb": vram_gb,
        "has_cuda": False,
        "vulkan_available": vk_ok,
        "vulkan_runtime_dir": str(vk_dir) if vk_dir else "",
        "recommended_asr_model": "qwen3_17b_vulkan" if vk_ok else "paraformer_streaming",
        "recommended_preset": recommended_preset,
        "recommended_model": recommended_model,
        "high_quality_model": high_quality_model,
        "recommendation_zh": reason_zh,
        "recommendation_en": reason_en,
    }


class ConfigStore:
    """Thread-safe JSON config + DPAPI-encrypted API keys & history store."""

    def __init__(self, data_dir: Path | None = None) -> None:
        self.data_dir = Path(data_dir) if data_dir is not None else get_data_dir()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.config_path = self.data_dir / "config.json"
        self.history_path = self.data_dir / "history.bin"
        self._lock = threading.RLock()
        self._config = AppConfig()
        self._encrypted_keys: dict[str, str] = {}
        self.load()

    def load(self) -> AppConfig:
        with self._lock:
            if self.config_path.exists():
                try:
                    raw = json.loads(self.config_path.read_text(encoding="utf-8"))
                except Exception:
                    raw = {}
                if isinstance(raw, dict):
                    cfg_data = raw.get("config", raw)
                    if isinstance(cfg_data, dict):
                        for key, val in cfg_data.items():
                            if key in _CONFIG_FIELDS:
                                setattr(self._config, key, val)
                    enc_keys = raw.get("llm_api_keys_enc", {})
                    if isinstance(enc_keys, dict):
                        self._encrypted_keys = {
                            str(k): str(v) for k, v in enc_keys.items() if isinstance(v, str) and v.startswith("dpapi:")
                        }
            # Ensure valid privacy mode
            try:
                self._config.privacy_mode = normalize_privacy_mode(self._config.privacy_mode)
            except ValueError:
                self._config.privacy_mode = STRICT_LOCAL
            return self._config

    def save(self) -> None:
        with self._lock:
            payload = {
                "version": 1,
                "config": self._config.to_public_dict(),
                "llm_api_keys_enc": dict(self._encrypted_keys),
            }
            tmp_path = self.config_path.with_suffix(".tmp")
            tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp_path.replace(self.config_path)

    def get_config(self) -> AppConfig:
        with self._lock:
            return AppConfig(**self._config.to_public_dict())

    def update_config(self, patch: dict[str, Any]) -> AppConfig:
        """Apply a validated partial update. Handles optional `llm_api_key` via DPAPI."""
        with self._lock:
            api_key_present = "llm_api_key" in patch
            raw_api_key = patch.get("llm_api_key")

            for key, val in patch.items():
                if key == "llm_api_key" or key not in _CONFIG_FIELDS:
                    continue
                if key == "privacy_mode":
                    val = normalize_privacy_mode(str(val))
                elif key == "hotkey":
                    v = str(val).strip().lower()
                    if v not in VALID_HOTKEYS:
                        raise ValueError(f"Unsupported hotkey: {v!r}")
                    val = v
                elif key == "capture_mode":
                    v = str(val).strip().lower()
                    if v not in VALID_CAPTURE_MODES:
                        raise ValueError(f"Unsupported capture_mode: {v!r}")
                    val = v
                elif key == "llm_polish_mode":
                    v = str(val).strip().upper()
                    if v not in VALID_POLISH_MODES:
                        raise ValueError(f"Unsupported llm_polish_mode: {v!r}")
                    val = v
                elif key == "active_model":
                    v = str(val).strip().lower()
                    if v not in VALID_MODELS:
                        raise ValueError(f"Unsupported active_model: {v!r}")
                    val = v
                elif key == "download_source":
                    v = str(val).strip().lower()
                    if v not in VALID_SOURCES:
                        raise ValueError(f"Unsupported download_source: {v!r}")
                    val = v
                elif key == "llm_timeout_sec":
                    val = max(3.0, min(120.0, float(val)))
                elif key == "max_history":
                    val = max(10, min(500, int(val)))
                elif key == "asr_threads":
                    val = max(1, min(16, int(val)))
                elif key == "ui_mode":
                    v = str(val).strip().lower()
                    if v not in VALID_UI_MODES:
                        raise ValueError(f"Unsupported ui_mode: {v!r}")
                    val = v
                elif key == "vad_silence_ms":
                    val = max(500, min(4000, int(val)))
                elif key == "vad_threshold":
                    val = max(0.003, min(0.12, float(val)))
                elif key in ("sound_cues", "auto_paste", "llm_enabled", "use_vulkan", "force_arabic_digits", "auto_vad", "vad_continuous"):
                    val = bool(val)
                elif key == "hotwords":
                    val = str(val).strip()[:1500]
                else:
                    val = str(val)
                setattr(self._config, key, val)

            if api_key_present and raw_api_key is not None:
                key_str = str(raw_api_key).strip()
                preset_id = str(self._config.llm_preset or "default")
                if key_str == "":
                    self._encrypted_keys.pop(preset_id, None)
                    self._encrypted_keys.pop("default", None)
                elif "***" not in key_str:
                    enc = dpapi_encrypt_text(key_str)
                    self._encrypted_keys[preset_id] = enc
                    self._encrypted_keys["default"] = enc

            self.save()
            return AppConfig(**self._config.to_public_dict())

    def set_api_key(self, preset_id: str, raw_key: str) -> str:
        """Encrypt and persist an API key for `preset_id`. Returns masked hint."""
        with self._lock:
            cleaned = (raw_key or "").strip()
            pid = (preset_id or "default").strip()
            if not cleaned:
                self._encrypted_keys.pop(pid, None)
                self.save()
                return ""
            self._encrypted_keys[pid] = dpapi_encrypt_text(cleaned)
            self._encrypted_keys["default"] = self._encrypted_keys[pid]
            self.save()
            return mask_api_key(cleaned)

    def get_api_key(self, preset_id: str | None = None) -> str:
        """Decrypt and return the API key for `preset_id` (memory-only)."""
        with self._lock:
            pid = (preset_id or self._config.llm_preset or "default").strip()
            token = self._encrypted_keys.get(pid) or self._encrypted_keys.get("default") or ""
            if not token:
                return ""
            try:
                return dpapi_decrypt_text(token)
            except Exception:
                return ""

    def get_api_key_masks(self) -> dict[str, str]:
        """Return safe masked hints (never plaintext) for every stored key slot."""
        with self._lock:
            masks: dict[str, str] = {}
            for pid, token in self._encrypted_keys.items():
                try:
                    raw = dpapi_decrypt_text(token)
                    masks[pid] = mask_api_key(raw)
                except Exception:
                    masks[pid] = "***"
            current = self._config.llm_preset or "default"
            masks["active"] = masks.get(current) or masks.get("default") or ""
            return masks

    def load_history(self) -> list[dict[str, Any]]:
        with self._lock:
            if not self.history_path.exists():
                return []
            try:
                blob = self.history_path.read_bytes()
                if not blob:
                    return []
                raw = dpapi_decrypt(blob).decode("utf-8")
                data = json.loads(raw)
                return data if isinstance(data, list) else []
            except Exception:
                return []

    def append_history(self, item: dict[str, Any]) -> list[dict[str, Any]]:
        with self._lock:
            items = self.load_history()
            entry = dict(item)
            entry.setdefault("id", f"{int(time.time() * 1000)}")
            entry.setdefault("timestamp", time.strftime("%Y-%m-%d %H:%M:%S"))
            items.insert(0, entry)
            limit = max(10, int(self._config.max_history or 100))
            items = items[:limit]
            self._write_history(items)
            return items

    def clear_history(self) -> None:
        with self._lock:
            self._write_history([])

    def _write_history(self, items: list[dict[str, Any]]) -> None:
        payload = json.dumps(items, ensure_ascii=False).encode("utf-8")
        encrypted = dpapi_encrypt(payload)
        tmp = self.history_path.with_suffix(".tmp")
        tmp.write_bytes(encrypted)
        tmp.replace(self.history_path)
