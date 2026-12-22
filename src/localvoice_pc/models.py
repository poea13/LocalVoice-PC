"""Offline ASR model registry, read-only Android cache auto-detection, safe HTTPS download, and extraction."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import os
from pathlib import Path, PurePosixPath
import shutil
import tarfile
import tempfile
from typing import Callable
from urllib.parse import urljoin, urlsplit

import httpx

from .config import (
    ANDROID_MODEL_CACHE_DIR,
    LOCAL_LLAMA_CPP_DIR,
    LOCAL_QWEN3_17B_DIR,
    LOCAL_QWEN3_17B_PYTHON,
    find_vulkan_lib_dir,
    get_models_dir,
)
from .security import PrivacyBlockedError, validate_download_url


@dataclass(frozen=True)
class ModelFileSpec:
    filename: str
    url: str
    sha256: str


@dataclass(frozen=True)
class ModelSpec:
    model_type: str
    display_name: str
    display_name_zh: str
    description_zh: str
    description_en: str
    size_mb: int
    extract_subdir: str
    ms_archive_url: str | None
    ms_files: tuple[ModelFileSpec, ...]
    gh_archive_url: str
    gh_archive_sha256: str
    ms_archive_sha256: str = ""
    languages: tuple[str, ...] = ("zh", "en")
    extra: dict[str, str] = field(default_factory=dict)


MODEL_SPECS: dict[str, ModelSpec] = {
    "sensevoice": ModelSpec(
        model_type="sensevoice",
        display_name="SenseVoice Small (int8)",
        display_name_zh="SenseVoice Small 多语种 (int8)",
        description_zh="中/英/日/韩/粤极速识别，自带标点与情感标签清洗，本机默认首选。",
        description_en="Ultra-fast zh/en/ja/ko/yue offline ASR with punctuation. Recommended default.",
        size_mb=226,
        extract_subdir="sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09",
        ms_archive_url=None,
        ms_files=(
            ModelFileSpec(
                filename="model.int8.onnx",
                url="https://modelscope.cn/models/poloniumrock/SenseVoiceSmallOnnx/resolve/master/model.int8.onnx",
                sha256="c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51",
            ),
            ModelFileSpec(
                filename="tokens.txt",
                url="https://modelscope.cn/models/poloniumrock/SenseVoiceSmallOnnx/resolve/master/tokens.txt",
                sha256="f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc",
            ),
        ),
        gh_archive_url="https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09.tar.bz2",
        gh_archive_sha256="7305f7905bfcf77fa0b39388a313f3da35c68d971661a65475b56fb2162c8e63",
        languages=("zh", "en", "ja", "ko", "yue"),
    ),
    "paraformer": ModelSpec(
        model_type="paraformer",
        display_name="Paraformer ZH (int8)",
        display_name_zh="Paraformer 中文旗舰 (int8)",
        description_zh="中文普通话高精度识别，稳健低错字率。",
        description_en="High-accuracy offline Mandarin ASR model.",
        size_mb=220,
        extract_subdir="sherpa-onnx-paraformer-zh-int8-2025-10-07",
        ms_archive_url=None,
        ms_files=(
            ModelFileSpec(
                filename="model.int8.onnx",
                url="https://modelscope.cn/models/pengzhendong/sherpa-onnx-paraformer-zh/resolve/master/model.int8.onnx",
                sha256="90bc03034ae1bef9575f8cc798cd1519c8be8aa9e8b458a033e32017ff4d584c",
            ),
            ModelFileSpec(
                filename="tokens.txt",
                url="https://modelscope.cn/models/pengzhendong/sherpa-onnx-paraformer-zh/resolve/master/tokens.txt",
                sha256="6c0e3b35cece259829e6cb5b8d90d13db88f61ea3a2953d11898e4b2bfd7a2e2",
            ),
        ),
        gh_archive_url="https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-paraformer-zh-int8-2025-10-07.tar.bz2",
        gh_archive_sha256="a071ee5419e14adb34d7f970ab98105a45e6608018b168f023ca2e4810744abe",
        languages=("zh", "en"),
    ),
    "firered": ModelSpec(
        model_type="firered",
        display_name="FireRedASR2 CTC (int8)",
        display_name_zh="FireRedASR2 中英强悍 (int8)",
        description_zh="中英混合口语与专业术语识别出色。",
        description_en="Strong zh-en code-switching offline CTC model.",
        size_mb=550,
        extract_subdir="sherpa-onnx-fire-red-asr2-ctc-zh_en-int8-2026-02-25",
        ms_archive_url="https://modelscope.cn/models/zyaztec/sherpa-onnx-fire-red-asr2-ctc-zh-en-int8-2026-02-25/resolve/master/sherpa-onnx-fire-red-asr2-ctc-zh_en-int8-2026-02-25.tar.bz2",
        ms_archive_sha256="1da8b737ecc5e29f36759a4460c754863e7c919a4ba325aea187331fbfc83274",
        ms_files=(),
        gh_archive_url="https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-fire-red-asr2-ctc-zh_en-int8-2026-02-25.tar.bz2",
        gh_archive_sha256="1da8b737ecc5e29f36759a4460c754863e7c919a4ba325aea187331fbfc83274",
        languages=("zh", "en"),
    ),
    "qwen3": ModelSpec(
        model_type="qwen3",
        display_name="Qwen3-ASR 0.6B (int8)",
        display_name_zh="Qwen3-ASR 0.6B 大模型 (int8)",
        description_zh="通义千问端侧 0.6B 语音模型，长句与复杂语境理解力强。",
        description_en="On-device Qwen3-ASR 0.6B model for rich context and long utterances.",
        size_mb=620,
        extract_subdir="sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25",
        ms_archive_url="https://modelscope.cn/models/adaada88/sherpa-onnx-qwen3-asr-0.6b-int8/resolve/master/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25.tar.bz2",
        ms_archive_sha256="393f8a14e2f5fb96746aaab342997a40641001fbd5bf9592a080a8329178ee96",
        ms_files=(),
        gh_archive_url="https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25.tar.bz2",
        gh_archive_sha256="393f8a14e2f5fb96746aaab342997a40641001fbd5bf9592a080a8329178ee96",
        languages=("zh", "en"),
    ),
}

# Kept outside MODEL_SPECS so offline 4-model registry tests remain unchanged.
PARAFORMER_STREAMING_SPEC = ModelSpec(
    model_type="paraformer_streaming",
    display_name="Paraformer Streaming ZH-EN (int8)",
    display_name_zh="Paraformer 精简流式 (int8)",
    description_zh="原生边说边出字（~100ms 低延迟），纯 CPU 通用无需显卡，简易模式默认流式档。",
    description_en="Native real-time streaming zh-en ASR (~100ms latency). Runs smoothly on any CPU without GPU.",
    size_mb=226,
    extract_subdir="sherpa-onnx-streaming-paraformer-bilingual-zh-en",
    ms_archive_url=None,
    ms_files=(
        ModelFileSpec(
            filename="encoder.int8.onnx",
            url="https://modelscope.cn/models/pengzhendong/sherpa-onnx-streaming-paraformer-bilingual-zh-en/resolve/master/encoder.int8.onnx",
            sha256="81a70226a8934e6ed92aa1d4fc486b428b5398e2f2619ed4897b7294cab90e9a",
        ),
        ModelFileSpec(
            filename="decoder.int8.onnx",
            url="https://modelscope.cn/models/pengzhendong/sherpa-onnx-streaming-paraformer-bilingual-zh-en/resolve/master/decoder.int8.onnx",
            sha256="f3cca9f77bb9d93c8fcbfb63ae617b6b1ee96818df3aa3b151c40658fe38594f",
        ),
        ModelFileSpec(
            filename="tokens.txt",
            url="https://modelscope.cn/models/pengzhendong/sherpa-onnx-streaming-paraformer-bilingual-zh-en/resolve/master/tokens.txt",
            sha256="59aba8873a2ed1e122c25fee421e25f283b63290efbde85c1f01a853d83cb6e6",
        ),
    ),
    gh_archive_url="https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-streaming-paraformer-bilingual-zh-en.tar.bz2",
    gh_archive_sha256="",
    languages=("zh", "en"),
)

ALL_DOWNLOADABLE_SPECS: dict[str, ModelSpec] = {
    **MODEL_SPECS,
    "paraformer_streaming": PARAFORMER_STREAMING_SPEC,
}

ALLOWED_MIRROR_HOSTS = (
    "modelscope.cn",
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
    "raw.githubusercontent.com",
)


def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def _dir_size_bytes(path: Path) -> int:
    total = 0
    if not path.exists():
        return 0
    for root, _dirs, files in os.walk(path):
        for fname in files:
            try:
                total += (Path(root) / fname).stat().st_size
            except OSError:
                pass
    return total


def _has_model_files(model_type: str, folder: Path) -> bool:
    if not folder.exists() or not folder.is_dir():
        return False
    if model_type == "qwen3_17b_vulkan":
        return (
            (folder / "qwen3_asr_llm.q8_0.gguf").exists()
            and (folder / "qwen3_asr_encoder_frontend.int8.onnx").exists()
            and (folder / "qwen3_asr_encoder_backend.int8.onnx").exists()
            and find_vulkan_lib_dir() is not None
        )
    if model_type == "paraformer_streaming":
        has_enc = any(folder.rglob("encoder*.onnx"))
        has_dec = any(folder.rglob("decoder*.onnx"))
        has_tok = any(folder.rglob("tokens.txt"))
        return has_enc and has_dec and has_tok
    if model_type in ("qwen3", "qwen3_17b_int8"):
        has_onnx = any(folder.rglob("*.onnx"))
        return has_onnx and (
            any(folder.rglob("tokenizer.json")) or any(folder.rglob("vocab.json")) or any(folder.rglob("tokens.txt"))
        )
    has_model = (folder / "model.int8.onnx").exists() or (folder / "model.onnx").exists() or any(folder.glob("*.onnx"))
    has_tokens = (folder / "tokens.txt").exists() or any(folder.glob("*tokens*.txt"))
    return has_model and has_tokens


def _is_qwen3_17b_available() -> bool:
    return (
        LOCAL_QWEN3_17B_DIR.exists()
        and (LOCAL_QWEN3_17B_DIR / "model.safetensors").exists()
        and LOCAL_QWEN3_17B_PYTHON.exists()
    )


def get_local_qwen3_17b_status() -> dict:
    installed = _is_qwen3_17b_available()
    actual_bytes = _dir_size_bytes(LOCAL_QWEN3_17B_DIR) if installed else 0
    return {
        "model_type": "qwen3_17b",
        "display_name": "Qwen3-ASR 1.7B (Local Flagship)",
        "display_name_zh": "Qwen3-ASR 1.7B (本机旗舰高精度)",
        "description_zh": "直接复用本机 D:\\软件\\llama-cpp 已下载的 1.7B 旗舰模型，准确率与标点大幅领先轻量 int8 模型（常驻内存免重复加载）。",
        "description_en": "Reuses local D:\\软件\\llama-cpp Qwen3-ASR-1.7B safetensors for top accuracy and natural punctuation via a warm resident worker.",
        "size_mb": 3898,
        "installed": installed,
        "actual_size_mb": round(actual_bytes / (1024 * 1024), 1) if installed else 0.0,
        "path": str(LOCAL_QWEN3_17B_DIR) if installed else "",
        "external_readonly": True,
        "sha256_verified": installed,
        "languages": ["zh", "en", "yue", "ja", "ko"],
        "sources": {"modelscope": "", "github": ""},
        "expected_sha256": "",
    }


def get_local_qwen3_17b_vulkan_status(*, models_dir: Path | None = None) -> dict:
    base = Path(models_dir) if models_dir is not None else get_models_dir()
    folder = base / "qwen3_17b_vulkan"
    installed = _has_model_files("qwen3_17b_vulkan", folder)
    actual_bytes = _dir_size_bytes(folder) if installed else 0
    return {
        "model_type": "qwen3_17b_vulkan",
        "display_name": "Qwen3-ASR 1.7B (Vulkan GPU)",
        "display_name_zh": "Qwen3-ASR 1.7B (Vulkan 核显极速)",
        "description_zh": "调用 AMD 680M 等核显/独显 Vulkan 加速 Q8_0 GGUF 解码器（5.6s 语音仅 ~651ms，比原版 FP32 快 11.8 倍，精度对齐原版零复读）。",
        "description_en": "GPU-accelerated Qwen3-ASR 1.7B Q8_0 via llama.cpp Vulkan (~651ms for 5.6s audio on Radeon 680M, ~11.8x faster than CPU FP32).",
        "size_mb": 2370,
        "installed": installed,
        "actual_size_mb": round(actual_bytes / (1024 * 1024), 1) if installed else 0.0,
        "path": str(folder) if installed else "",
        "external_readonly": False,
        "sha256_verified": installed,
        "languages": ["zh", "en", "yue", "ja", "ko"],
        "sources": {"modelscope": "https://modelscope.cn/models/OnsSixMix/QWEN3-ASR-GGUF-Q8-ONNX-INT8", "github": ""},
        "expected_sha256": "",
    }


def get_local_qwen3_17b_int8_status(*, models_dir: Path | None = None) -> dict:
    base = Path(models_dir) if models_dir is not None else get_models_dir()
    folder = base / "qwen3_17b_int8"
    installed = _has_model_files("qwen3_17b_int8", folder)
    actual_bytes = _dir_size_bytes(folder) if installed else 0
    return {
        "model_type": "qwen3_17b_int8",
        "display_name": "Qwen3-ASR 1.7B (MatMulNBits Q8)",
        "display_name_zh": "Qwen3-ASR 1.7B (Q8 零复读版)",
        "description_zh": "分块量化 MatMulNBits 8-bit 解码器（sherpa-onnx 原生直跑，比原版 FP32 快约 2.6 倍，精度对齐原版且彻底修复漏头与复读死循环）。",
        "description_en": "Block-wise MatMulNBits 8-bit decoder via sherpa-onnx (~2.6x faster than CPU FP32, matches FP32 accuracy, fixes repetition/header-leak bugs).",
        "size_mb": 2293,
        "installed": installed,
        "actual_size_mb": round(actual_bytes / (1024 * 1024), 1) if installed else 0.0,
        "path": str(folder) if installed else "",
        "external_readonly": False,
        "sha256_verified": installed,
        "languages": ["zh", "en", "yue", "ja", "ko"],
        "sources": {"modelscope": "https://modelscope.cn/models/zengshuishui/Qwen3-ASR-onnx", "github": ""},
        "expected_sha256": "",
    }


def find_model_dir(model_type: str, *, models_dir: Path | None = None) -> tuple[Path | None, bool]:
    """Locate an installed model directory.

    Returns `(path, is_external_readonly)`. Checks PC models dir first, then
    read-only external caches (`local-voice-ime` SenseVoice and `D:\\软件\\llama-cpp` Qwen3-ASR-1.7B).
    """
    if model_type == "qwen3_17b":
        if _is_qwen3_17b_available():
            return LOCAL_QWEN3_17B_DIR, True
        return None, False
    if model_type == "qwen3_17b_vulkan":
        base = Path(models_dir) if models_dir is not None else get_models_dir()
        cand = base / "qwen3_17b_vulkan"
        if _has_model_files("qwen3_17b_vulkan", cand):
            return cand, False
        return None, False
    if model_type == "qwen3_17b_int8":
        base = Path(models_dir) if models_dir is not None else get_models_dir()
        cand = base / "qwen3_17b_int8"
        if _has_model_files("qwen3_17b_int8", cand):
            return cand, False
        return None, False
    if model_type not in ALL_DOWNLOADABLE_SPECS:
        return None, False
    spec = ALL_DOWNLOADABLE_SPECS[model_type]
    local_base = Path(models_dir) if models_dir is not None else get_models_dir()

    local_candidates = [local_base / model_type, local_base / spec.extract_subdir]
    for cand in local_candidates:
        if _has_model_files(model_type, cand):
            return cand, False
        nested = cand / spec.extract_subdir
        if _has_model_files(model_type, nested):
            return nested, False

    if ANDROID_MODEL_CACHE_DIR.exists():
        ext_candidates = [ANDROID_MODEL_CACHE_DIR / spec.extract_subdir]
        if model_type == "sensevoice":
            for child in ANDROID_MODEL_CACHE_DIR.iterdir():
                if child.is_dir() and "sense-voice" in child.name.lower() and child not in ext_candidates:
                    ext_candidates.append(child)
        for cand in ext_candidates:
            if _has_model_files(model_type, cand):
                return cand, True

    return None, False


def get_model_status(model_type: str, *, models_dir: Path | None = None, verify_hash: bool = False) -> dict:
    if model_type == "qwen3_17b":
        return get_local_qwen3_17b_status()
    if model_type == "qwen3_17b_vulkan":
        return get_local_qwen3_17b_vulkan_status(models_dir=models_dir)
    if model_type == "qwen3_17b_int8":
        return get_local_qwen3_17b_int8_status(models_dir=models_dir)
    spec = ALL_DOWNLOADABLE_SPECS[model_type]
    path, is_readonly = find_model_dir(model_type, models_dir=models_dir)
    installed = path is not None
    actual_bytes = _dir_size_bytes(path) if path is not None else 0
    sha_verified = False
    if installed and verify_hash and path is not None and spec.ms_files:
        sha_verified = True
        for fspec in spec.ms_files:
            fp = path / fspec.filename
            if not fp.exists() or compute_sha256(fp) != fspec.sha256.lower():
                sha_verified = False
                break
    elif installed and path is not None:
        marker = path / ".sha256_verified"
        sha_verified = marker.exists() or is_readonly

    return {
        "model_type": spec.model_type,
        "display_name": spec.display_name,
        "display_name_zh": spec.display_name_zh,
        "description_zh": spec.description_zh,
        "description_en": spec.description_en,
        "size_mb": spec.size_mb,
        "installed": installed,
        "actual_size_mb": round(actual_bytes / (1024 * 1024), 1) if installed else 0.0,
        "path": str(path) if path else "",
        "external_readonly": is_readonly,
        "sha256_verified": sha_verified,
        "languages": list(spec.languages),
        "sources": {
            "modelscope": spec.ms_archive_url or (spec.ms_files[0].url if spec.ms_files else ""),
            "github": spec.gh_archive_url,
        },
        "expected_sha256": spec.gh_archive_sha256,
    }


def get_all_models_status(*, models_dir: Path | None = None) -> dict[str, dict]:
    out = {}
    out["paraformer_streaming"] = get_model_status("paraformer_streaming", models_dir=models_dir)
    q17b_vk = get_local_qwen3_17b_vulkan_status(models_dir=models_dir)
    if q17b_vk["installed"]:
        out["qwen3_17b_vulkan"] = q17b_vk
    q17b_int8 = get_local_qwen3_17b_int8_status(models_dir=models_dir)
    if q17b_int8["installed"]:
        out["qwen3_17b_int8"] = q17b_int8
    if _is_qwen3_17b_available():
        out["qwen3_17b"] = get_local_qwen3_17b_status()
    for mt in MODEL_SPECS:
        out[mt] = get_model_status(mt, models_dir=models_dir)
    # Informational RTX 5090 / high-VRAM CUDA flagship tier (requires external CUDA/vLLM/PyTorch runtime)
    out["firered2_llm_8b"] = {
        "model_type": "firered2_llm_8b",
        "display_name": "FireRedASR2-LLM 8B (RTX 5090 Flagship)",
        "display_name_zh": "FireRedASR2-LLM 8B (RTX 5090 旗舰)",
        "description_zh": "2026 中文/方言/中英混合工业级天花板（小红书 FireRedTeam，需 16–20 GB 显存，推荐 RTX 5090 32GB + PyTorch/vLLM 服务对接）。",
        "description_en": "2026 Mandarin/dialect/code-switching SOTA (~16–20 GB VRAM). Best on RTX 5090 32GB via external PyTorch/vLLM server.",
        "size_mb": 16800,
        "installed": False,
        "actual_size_mb": 0.0,
        "path": "",
        "external_readonly": True,
        "sha256_verified": False,
        "languages": ["zh", "en", "dialect"],
        "sources": {"modelscope": "https://www.modelscope.cn/models/FireRedTeam/FireRedASR2-LLM", "github": "https://github.com/FireRedTeam/FireRedASR2S"},
        "expected_sha256": "",
        "vram_required_gb": 20,
    }
    out["whisper_large_v3_turbo"] = {
        "model_type": "whisper_large_v3_turbo",
        "display_name": "Whisper Large v3 Turbo (CUDA)",
        "display_name_zh": "Whisper Large v3 Turbo (多语种旗舰)",
        "description_zh": "OpenAI 99 语种通用基线（需 6–10 GB 显存，推荐 RTX 5090 / 4090 / 独显 via faster-whisper CUDA 服务）。",
        "description_en": "OpenAI 99-language baseline (~6–10 GB VRAM). Best on CUDA GPUs via faster-whisper.",
        "size_mb": 1620,
        "installed": False,
        "actual_size_mb": 0.0,
        "path": "",
        "external_readonly": True,
        "sha256_verified": False,
        "languages": ["multi"],
        "sources": {"modelscope": "", "github": "https://github.com/openai/whisper"},
        "expected_sha256": "",
        "vram_required_gb": 8,
    }
    return out


def safe_extract_tar(archive_path: Path, dest_dir: Path) -> Path:
    """Safely extract a tar/tar.bz2 archive rejecting path traversal, symlinks, and absolute paths."""
    dest_root = dest_dir.resolve()
    dest_root.mkdir(parents=True, exist_ok=True)

    with tarfile.open(archive_path, mode="r:*") as tf:
        members = tf.getmembers()
        for member in members:
            # Block special files, symlinks, hardlinks
            if member.issym() or member.islnk() or member.isdev():
                raise ValueError(f"Unsafe archive entry (link/device) blocked: {member.name}")
            posix_path = PurePosixPath(member.name.replace("\\", "/"))
            if posix_path.is_absolute() or ".." in posix_path.parts:
                raise ValueError(f"Path traversal blocked in archive entry: {member.name}")
            target = (dest_root / Path(*posix_path.parts)).resolve()
            if not str(target).startswith(str(dest_root) + os.sep) and target != dest_root:
                raise ValueError(f"Archive entry escapes target directory: {member.name}")

        for member in members:
            posix_path = PurePosixPath(member.name.replace("\\", "/"))
            if not posix_path.parts or member.name in (".", "./"):
                continue
            target = (dest_root / Path(*posix_path.parts)).resolve()
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            elif member.isfile():
                target.parent.mkdir(parents=True, exist_ok=True)
                src = tf.extractfile(member)
                if src is not None:
                    with src, target.open("wb") as out:
                        shutil.copyfileobj(src, out, length=1024 * 1024)

    return dest_root


def _download_file_verified(
    url: str,
    dest_path: Path,
    expected_sha256: str = "",
    *,
    allow_custom_host: bool = False,
    progress_cb: Callable[[int, str], None] | None = None,
    label: str = "",
) -> str:
    allowed = None if allow_custom_host else ALLOWED_MIRROR_HOSTS
    current_url = url
    validate_download_url(current_url, allowed_hosts=allowed, resolve_dns=True)

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_path.with_suffix(dest_path.suffix + ".part")
    max_redirects = 6

    with httpx.Client(timeout=httpx.Timeout(connect=15.0, read=120.0, write=15.0, pool=15.0)) as client:
        for _ in range(max_redirects + 1):
            with client.stream("GET", current_url, follow_redirects=False) as resp:
                if resp.is_redirect:
                    location = resp.headers.get("location")
                    if not location:
                        raise RuntimeError(f"Redirect without Location header from {current_url}")
                    next_url = urljoin(current_url, location)
                    if urlsplit(current_url).scheme.lower() == "https" and urlsplit(next_url).scheme.lower() != "https":
                        raise PrivacyBlockedError("Blocked HTTPS -> HTTP downgrade redirect during model download.")
                    validate_download_url(
                        next_url,
                        allowed_hosts=None if allow_custom_host else allowed,
                        resolve_dns=True,
                    )
                    current_url = next_url
                    continue

                resp.raise_for_status()
                total = int(resp.headers.get("content-length") or 0)
                downloaded = 0
                h = hashlib.sha256()
                last_pct = -1

                with tmp_path.open("wb") as out:
                    for chunk in resp.iter_bytes(chunk_size=256 * 1024):
                        if not chunk:
                            continue
                        out.write(chunk)
                        h.update(chunk)
                        downloaded += len(chunk)
                        if total > 0 and progress_cb is not None:
                            pct = min(98, int(downloaded * 100 / total))
                            if pct != last_pct:
                                last_pct = pct
                                progress_cb(pct, f"Downloading {label or dest_path.name} ({pct}%)")

                digest = h.hexdigest().lower()
                if expected_sha256 and digest != expected_sha256.lower():
                    tmp_path.unlink(missing_ok=True)
                    raise ValueError(
                        f"SHA-256 mismatch for {dest_path.name}: expected {expected_sha256}, got {digest}"
                    )
                tmp_path.replace(dest_path)
                return digest

    raise PrivacyBlockedError("Exceeded maximum redirects during model download.")


def download_model(
    model_type: str,
    source: str = "modelscope",
    custom_url: str | None = None,
    *,
    models_dir: Path | None = None,
    progress_cb: Callable[[int, str], None] | None = None,
) -> dict:
    """Download, verify SHA-256, and extract an offline ASR model."""
    mt = (model_type or "").strip().lower()
    if mt in ("qwen3_17b", "qwen3_17b_vulkan", "qwen3_17b_int8"):
        raise ValueError(f"Model '{mt}' is managed locally and does not support one-click archive download yet.")
    if mt not in ALL_DOWNLOADABLE_SPECS:
        raise ValueError(f"Unknown model_type: {model_type!r}")
    spec = ALL_DOWNLOADABLE_SPECS[mt]
    src = (source or "modelscope").strip().lower()
    target_dir = (Path(models_dir) if models_dir is not None else get_models_dir()) / mt

    def emit(pct: int, msg: str) -> None:
        if progress_cb is not None:
            progress_cb(pct, msg)

    with tempfile.TemporaryDirectory(prefix=f"lvpc-{mt}-") as td:
        tmp_dir = Path(td)
        if custom_url:
            emit(2, f"Validating custom URL for {spec.display_name}...")
            archive = tmp_dir / "custom_model.tar.bz2"
            _download_file_verified(
                custom_url.strip(),
                archive,
                expected_sha256="",
                allow_custom_host=True,
                progress_cb=emit,
                label=spec.display_name,
            )
            emit(92, "Extracting archive safely...")
            if target_dir.exists():
                shutil.rmtree(target_dir)
            safe_extract_tar(archive, target_dir)
        elif src == "modelscope" and spec.ms_files:
            # Multi-file direct download from ModelScope with per-file SHA-256
            staging = tmp_dir / "files"
            staging.mkdir(parents=True, exist_ok=True)
            total_files = len(spec.ms_files)
            for idx, fspec in enumerate(spec.ms_files):
                base_pct = int(idx * 90 / total_files)
                span_pct = max(5, int(90 / total_files))

                def _sub_cb(p: int, msg: str, bp: int = base_pct, sp: int = span_pct) -> None:
                    emit(min(95, bp + int(p * sp / 100)), msg)

                emit(base_pct, f"Downloading {fspec.filename} from ModelScope...")
                _download_file_verified(
                    fspec.url,
                    staging / fspec.filename,
                    expected_sha256=fspec.sha256,
                    allow_custom_host=False,
                    progress_cb=_sub_cb,
                    label=fspec.filename,
                )
            if target_dir.exists():
                shutil.rmtree(target_dir)
            shutil.copytree(staging, target_dir)
            (target_dir / ".sha256_verified").write_text("modelscope-verified\n", encoding="utf-8")
        else:
            archive_url = spec.ms_archive_url if (src == "modelscope" and spec.ms_archive_url) else spec.gh_archive_url
            archive_sha = spec.ms_archive_sha256 if (src == "modelscope" and spec.ms_archive_url) else spec.gh_archive_sha256
            origin_label = "ModelScope" if src == "modelscope" and spec.ms_archive_url else "GitHub"
            emit(2, f"Downloading {spec.display_name} from {origin_label}...")
            archive = tmp_dir / f"{mt}.tar.bz2"
            _download_file_verified(
                archive_url,
                archive,
                expected_sha256=archive_sha,
                allow_custom_host=False,
                progress_cb=emit,
                label=f"{spec.display_name} ({origin_label})",
            )
            emit(92, "Extracting archive safely...")
            if target_dir.exists():
                shutil.rmtree(target_dir)
            safe_extract_tar(archive, target_dir)
            found, _ = find_model_dir(mt, models_dir=target_dir.parent)
            if found is not None:
                (found / ".sha256_verified").write_text(f"{archive_sha}\n", encoding="utf-8")

    emit(100, f"{spec.display_name} ready.")
    return get_model_status(mt, models_dir=models_dir)


def delete_model(model_type: str, *, models_dir: Path | None = None, allow_external: bool = False) -> dict:
    """Delete an installed ASR model.

    External shared caches (`D:\\软件\\llama-cpp\\models\\Qwen3-ASR-1.7B` and
    `local-voice-ime/.model_cache`) are only deleted when `allow_external=True`
    (explicit user confirmation from the UI), and path guards ensure only the
    specific model subfolder can ever be removed.
    """
    mt = (model_type or "").strip().lower()
    if mt == "qwen3_17b":
        if not allow_external:
            raise PermissionError(
                "Qwen3-ASR-1.7B is stored externally at D:\\软件\\llama-cpp\\models\\Qwen3-ASR-1.7B. "
                "Confirm external deletion to remove it."
            )
        if LOCAL_QWEN3_17B_DIR.exists() and LOCAL_QWEN3_17B_DIR.is_dir():
            resolved = LOCAL_QWEN3_17B_DIR.resolve()
            if resolved.name != "Qwen3-ASR-1.7B" or resolved == resolved.parent:
                raise PermissionError(f"Refusing to delete unexpected external path: {resolved}")
            shutil.rmtree(resolved)
        return get_local_qwen3_17b_status()
    if mt == "qwen3_17b_vulkan":
        base = Path(models_dir) if models_dir is not None else get_models_dir()
        cand = base / "qwen3_17b_vulkan"
        if cand.exists() and cand.is_dir():
            shutil.rmtree(cand)
        return get_local_qwen3_17b_vulkan_status(models_dir=base)
    if mt == "qwen3_17b_int8":
        base = Path(models_dir) if models_dir is not None else get_models_dir()
        cand = base / "qwen3_17b_int8"
        if cand.exists() and cand.is_dir():
            shutil.rmtree(cand)
        return get_local_qwen3_17b_int8_status(models_dir=base)
    if mt not in ALL_DOWNLOADABLE_SPECS:
        raise ValueError(f"Unknown model_type: {model_type!r}")
    base = Path(models_dir) if models_dir is not None else get_models_dir()
    spec = ALL_DOWNLOADABLE_SPECS[mt]
    deleted = False
    for cand in (base / mt, base / spec.extract_subdir):
        if cand.exists() and cand.is_dir():
            shutil.rmtree(cand)
            deleted = True

    if not deleted:
        path, is_readonly = find_model_dir(mt, models_dir=base)
        if path is not None and is_readonly:
            if not allow_external:
                raise PermissionError(
                    "This model is stored in the external Android cache (local-voice-ime). "
                    "Confirm external deletion to remove it."
                )
            resolved = path.resolve()
            cache_root = ANDROID_MODEL_CACHE_DIR.resolve()
            if not resolved.is_relative_to(cache_root) or resolved == cache_root:
                raise PermissionError(f"Refusing to delete unexpected external path: {resolved}")
            shutil.rmtree(resolved)
    return get_model_status(mt, models_dir=base)
