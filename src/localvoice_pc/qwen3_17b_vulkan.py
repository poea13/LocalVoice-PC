"""Hybrid Qwen3-ASR-1.7B engine powered by ONNX encoder + llama.cpp Vulkan GGUF decoder.

Reuses read-only `D:\\软件\\llama-cpp` DLLs (`llama.dll`, `ggml.dll`, `ggml-base.dll`,
`ggml-vulkan.dll`) without modifying or bundling them. Verified against llama.cpp
build b10375 (ba360efe1) on AMD Radeon 680M (Vulkan0, ~651ms for 5.6s audio, RTF 0.113).
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import ctypes
import os
from pathlib import Path
import threading
import time
from typing import Any

import numpy as np

from .config import LOCAL_LLAMA_CPP_DIR, find_vulkan_lib_dir

LLAMA_TOKEN = ctypes.c_int32
LLAMA_POS = ctypes.c_int32
LLAMA_SEQ_ID = ctypes.c_int32


class _LlamaModelParams(ctypes.Structure):
    _fields_ = [
        ("devices", ctypes.POINTER(ctypes.c_void_p)),
        ("tensor_buft_overrides", ctypes.POINTER(ctypes.c_void_p)),
        ("n_gpu_layers", ctypes.c_int32),
        ("split_mode", ctypes.c_int32),
        ("load_mode", ctypes.c_int32),
        ("main_gpu", ctypes.c_int32),
        ("tensor_split", ctypes.POINTER(ctypes.c_float)),
        ("progress_callback", ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_float, ctypes.c_void_p)),
        ("progress_callback_user_data", ctypes.c_void_p),
        ("kv_overrides", ctypes.POINTER(ctypes.c_void_p)),
        ("vocab_only", ctypes.c_bool),
        ("check_tensors", ctypes.c_bool),
        ("use_extra_bufts", ctypes.c_bool),
        ("no_host", ctypes.c_bool),
        ("no_alloc", ctypes.c_bool),
        ("load_mtp", ctypes.c_bool),
    ]


class _LlamaContextParams(ctypes.Structure):
    _fields_ = [
        ("n_ctx", ctypes.c_uint32),
        ("n_batch", ctypes.c_uint32),
        ("n_ubatch", ctypes.c_uint32),
        ("n_seq_max", ctypes.c_uint32),
        ("n_rs_seq", ctypes.c_uint32),
        ("n_outputs_max", ctypes.c_uint32),
        ("n_outputs_max_per_seq", ctypes.c_uint32),
        ("n_threads", ctypes.c_int32),
        ("n_threads_batch", ctypes.c_int32),
        ("ctx_type", ctypes.c_int32),
        ("rope_scaling_type", ctypes.c_int32),
        ("pooling_type", ctypes.c_int32),
        ("attention_type", ctypes.c_int32),
        ("flash_attn_type", ctypes.c_int32),
        ("rope_freq_base", ctypes.c_float),
        ("rope_freq_scale", ctypes.c_float),
        ("yarn_ext_factor", ctypes.c_float),
        ("yarn_attn_factor", ctypes.c_float),
        ("yarn_beta_fast", ctypes.c_float),
        ("yarn_beta_slow", ctypes.c_float),
        ("yarn_orig_ctx", ctypes.c_uint32),
        ("defrag_thold", ctypes.c_float),
        ("cb_eval", ctypes.c_void_p),
        ("cb_eval_user_data", ctypes.c_void_p),
        ("type_k", ctypes.c_int32),
        ("type_v", ctypes.c_int32),
        ("abort_callback", ctypes.c_void_p),
        ("abort_callback_data", ctypes.c_void_p),
        ("embeddings", ctypes.c_bool),
        ("offload_kqv", ctypes.c_bool),
        ("no_perf", ctypes.c_bool),
        ("op_offload", ctypes.c_bool),
        ("swa_full", ctypes.c_bool),
        ("kv_unified", ctypes.c_bool),
        ("samplers", ctypes.POINTER(ctypes.c_void_p)),
        ("n_samplers", ctypes.c_size_t),
        ("ctx_other", ctypes.c_void_p),
    ]


class _LlamaBatch(ctypes.Structure):
    _fields_ = [
        ("n_tokens", ctypes.c_int32),
        ("token", ctypes.POINTER(LLAMA_TOKEN)),
        ("embd", ctypes.POINTER(ctypes.c_float)),
        ("pos", ctypes.POINTER(LLAMA_POS)),
        ("n_seq_id", ctypes.POINTER(ctypes.c_int32)),
        ("seq_id", ctypes.POINTER(ctypes.POINTER(LLAMA_SEQ_ID))),
        ("logits", ctypes.POINTER(ctypes.c_int8)),
    ]


class _LlamaSamplerChainParams(ctypes.Structure):
    _fields_ = [("no_perf", ctypes.c_bool)]


class _FastWhisperMel:
    """Pure-NumPy 128-bin Slaney Mel spectrogram extractor matching Qwen3-ASR frontend."""

    def __init__(
        self,
        n_mels: int = 128,
        sr: int = 16000,
        n_fft: int = 400,
        hop_length: int = 160,
        f_min: float = 0.0,
        f_max: float = 8000.0,
    ) -> None:
        self.n_fft = n_fft
        self.hop_length = hop_length
        self.window = (0.5 - 0.5 * np.cos(2.0 * np.pi * np.arange(n_fft) / n_fft)).astype(np.float32)
        self.filters = self._build_filters(sr, n_fft, n_mels, f_min, f_max)

    @staticmethod
    def _hz_to_mel(freq: Any) -> Any:
        f_sp = 200.0 / 3.0
        min_log_hz = 1000.0
        logstep = np.log(6.4) / 27.0
        min_log_mel = min_log_hz / f_sp
        if isinstance(freq, np.ndarray):
            mels = freq / f_sp
            mask = freq >= min_log_hz
            mels[mask] = min_log_mel + np.log(freq[mask] / min_log_hz) / logstep
            return mels
        if freq >= min_log_hz:
            return min_log_mel + np.log(freq / min_log_hz) / logstep
        return freq / f_sp

    @staticmethod
    def _mel_to_hz(mels: np.ndarray) -> np.ndarray:
        f_sp = 200.0 / 3.0
        min_log_hz = 1000.0
        logstep = np.log(6.4) / 27.0
        min_log_mel = min_log_hz / f_sp
        freqs = f_sp * mels
        mask = mels >= min_log_mel
        freqs[mask] = min_log_hz * np.exp(logstep * (mels[mask] - min_log_mel))
        return freqs

    def _build_filters(self, sr: int, n_fft: int, n_mels: int, f_min: float, f_max: float) -> np.ndarray:
        n_freqs = n_fft // 2 + 1
        all_freqs = np.linspace(0.0, sr / 2.0, n_freqs)
        m_pts = np.linspace(self._hz_to_mel(f_min), self._hz_to_mel(f_max), n_mels + 2)
        f_pts = self._mel_to_hz(m_pts)
        f_diff = f_pts[1:] - f_pts[:-1]
        slopes = f_pts[np.newaxis, :] - all_freqs[:, np.newaxis]
        down = (-slopes[:, :-2]) / f_diff[:-1]
        up = slopes[:, 2:] / f_diff[1:]
        fb = np.maximum(0.0, np.minimum(down, up))
        enorm = 2.0 / (f_pts[2 : n_mels + 2] - f_pts[:n_mels])
        fb *= enorm[np.newaxis, :]
        return fb.astype(np.float32)

    def __call__(self, audio: np.ndarray, dtype: np.dtype = np.float32) -> np.ndarray:
        pad_len = self.n_fft // 2
        y = np.pad(np.asarray(audio, dtype=np.float32).reshape(-1), pad_len, mode="reflect")
        num_frames = 1 + (len(y) - self.n_fft) // self.hop_length
        frames = np.lib.stride_tricks.as_strided(
            y,
            shape=(self.n_fft, num_frames),
            strides=(y.itemsize, self.hop_length * y.itemsize),
        )
        stft = np.fft.rfft(frames * self.window[:, np.newaxis], axis=0)
        mag = np.abs(stft) ** 2
        mel = np.dot(self.filters.T, mag)
        log_spec = np.log10(np.maximum(mel, 1e-10))
        log_spec = np.maximum(log_spec, log_spec.max() - 8.0)
        log_spec = (log_spec + 4.0) / 4.0
        n_out = audio.shape[-1] // self.hop_length
        return log_spec[:, :n_out].astype(dtype)


def _feat_output_lengths(input_lengths: int) -> int:
    rem = input_lengths % 100
    feat = (rem - 1) // 2 + 1
    return int(((feat - 1) // 2 + 1 - 1) // 2 + 1 + (input_lengths // 100) * 13)


_LOG_CB_TYPE = ctypes.CFUNCTYPE(None, ctypes.c_int, ctypes.c_char_p, ctypes.c_void_p)
_LLAMA_LOCK = threading.Lock()
_LLAMA_API: dict[str, Any] | None = None
_LOG_CB_REF: Any = None
_DLL_DIR_HANDLE: Any = None


def _load_llama_api(lib_dir: Path | None = None) -> dict[str, Any]:
    global _LLAMA_API, _LOG_CB_REF, _DLL_DIR_HANDLE
    resolved_dir = Path(lib_dir) if lib_dir is not None else (find_vulkan_lib_dir() or LOCAL_LLAMA_CPP_DIR)
    with _LLAMA_LOCK:
        if _LLAMA_API is not None:
            return _LLAMA_API
        if not resolved_dir.exists() or not (resolved_dir / "llama.dll").exists():
            raise FileNotFoundError(
                f"Vulkan llama.cpp runtime DLLs not found at {resolved_dir}. "
                "Please switch to paraformer_streaming or sensevoice."
            )

        prev_cwd = os.getcwd()
        try:
            os.chdir(str(resolved_dir))
            os.environ["PATH"] = str(resolved_dir) + os.pathsep + os.environ.get("PATH", "")
            if hasattr(os, "add_dll_directory"):
                _DLL_DIR_HANDLE = os.add_dll_directory(str(resolved_dir))
            ggml_base = ctypes.CDLL(str(resolved_dir / "ggml-base.dll"))
            ggml = ctypes.CDLL(str(resolved_dir / "ggml.dll"))
            if hasattr(ggml, "ggml_backend_load_all"):
                ggml.ggml_backend_load_all()
            llama = ctypes.CDLL(str(resolved_dir / "llama.dll"))
        finally:
            os.chdir(prev_cwd)

        # Silence llama.cpp stdout/stderr spam in GUI mode
        llama.llama_log_set.argtypes = [_LOG_CB_TYPE, ctypes.c_void_p]
        llama.llama_log_set.restype = None
        _LOG_CB_REF = _LOG_CB_TYPE(lambda _lvl, _msg, _ud: None)
        llama.llama_log_set(_LOG_CB_REF, None)

        llama.llama_backend_init.argtypes = []
        llama.llama_backend_init.restype = None
        llama.llama_backend_init()

        llama.llama_model_default_params.argtypes = []
        llama.llama_model_default_params.restype = _LlamaModelParams
        llama.llama_model_load_from_file.argtypes = [ctypes.c_char_p, _LlamaModelParams]
        llama.llama_model_load_from_file.restype = ctypes.c_void_p
        llama.llama_model_free.argtypes = [ctypes.c_void_p]
        llama.llama_model_free.restype = None
        llama.llama_model_get_vocab.argtypes = [ctypes.c_void_p]
        llama.llama_model_get_vocab.restype = ctypes.c_void_p
        llama.llama_model_n_embd.argtypes = [ctypes.c_void_p]
        llama.llama_model_n_embd.restype = ctypes.c_int32

        llama.llama_context_default_params.argtypes = []
        llama.llama_context_default_params.restype = _LlamaContextParams
        llama.llama_init_from_model.argtypes = [ctypes.c_void_p, _LlamaContextParams]
        llama.llama_init_from_model.restype = ctypes.c_void_p
        llama.llama_free.argtypes = [ctypes.c_void_p]
        llama.llama_free.restype = None

        llama.llama_batch_init.argtypes = [ctypes.c_int32, ctypes.c_int32, ctypes.c_int32]
        llama.llama_batch_init.restype = _LlamaBatch
        llama.llama_batch_free.argtypes = [_LlamaBatch]
        llama.llama_batch_free.restype = None
        llama.llama_batch_get_one.argtypes = [ctypes.POINTER(LLAMA_TOKEN), ctypes.c_int32]
        llama.llama_batch_get_one.restype = _LlamaBatch
        llama.llama_decode.argtypes = [ctypes.c_void_p, _LlamaBatch]
        llama.llama_decode.restype = ctypes.c_int32

        llama.llama_get_memory.argtypes = [ctypes.c_void_p]
        llama.llama_get_memory.restype = ctypes.c_void_p
        llama.llama_memory_clear.argtypes = [ctypes.c_void_p, ctypes.c_bool]
        llama.llama_memory_clear.restype = None

        llama.llama_tokenize.argtypes = [
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.c_int32,
            ctypes.POINTER(LLAMA_TOKEN),
            ctypes.c_int32,
            ctypes.c_bool,
            ctypes.c_bool,
        ]
        llama.llama_tokenize.restype = ctypes.c_int32
        llama.llama_vocab_eos.argtypes = [ctypes.c_void_p]
        llama.llama_vocab_eos.restype = LLAMA_TOKEN
        llama.llama_token_to_piece.argtypes = [
            ctypes.c_void_p,
            LLAMA_TOKEN,
            ctypes.c_char_p,
            ctypes.c_int32,
            ctypes.c_int32,
            ctypes.c_bool,
        ]
        llama.llama_token_to_piece.restype = ctypes.c_int32

        llama.llama_sampler_chain_default_params.argtypes = []
        llama.llama_sampler_chain_default_params.restype = _LlamaSamplerChainParams
        llama.llama_sampler_chain_init.argtypes = [_LlamaSamplerChainParams]
        llama.llama_sampler_chain_init.restype = ctypes.c_void_p
        llama.llama_sampler_chain_add.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        llama.llama_sampler_chain_add.restype = None
        llama.llama_sampler_init_greedy.argtypes = []
        llama.llama_sampler_init_greedy.restype = ctypes.c_void_p
        llama.llama_sampler_sample.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int32]
        llama.llama_sampler_sample.restype = LLAMA_TOKEN
        llama.llama_sampler_free.argtypes = [ctypes.c_void_p]
        llama.llama_sampler_free.restype = None

        _LLAMA_API = {"llama": llama, "ggml": ggml, "ggml_base": ggml_base}
        return _LLAMA_API


class _TokenEmbeddingLookup:
    """Lazy row-only GGUF token embedding lookup (saves ~1.24 GB RAM & startup dequant stall)."""

    def __init__(self, gguf_path: str) -> None:
        import gguf

        self._reader = gguf.GGUFReader(gguf_path)
        tensor = next((t for t in self._reader.tensors if t.name == "token_embd.weight"), None)
        if tensor is None:
            raise ValueError(f"token_embd.weight not found in {gguf_path}")
        self._data = tensor.data
        self._ttype = tensor.tensor_type
        self._gguf = gguf
        self._is_q8 = tensor.tensor_type == gguf.GGMLQuantizationType.Q8_0
        self._is_f32_or_f16 = tensor.tensor_type in (
            gguf.GGMLQuantizationType.F32,
            gguf.GGMLQuantizationType.F16,
        )
        self._cache: dict[int, np.ndarray] = {}
        self._n_embd = int(tensor.shape[0])

    def __getitem__(self, token_ids: list[int]) -> np.ndarray:
        out = np.empty((len(token_ids), self._n_embd), dtype=np.float32)
        for i, tid in enumerate(token_ids):
            idx = int(tid)
            row = self._cache.get(idx)
            if row is None:
                raw_row = self._data[idx]
                if self._is_q8:
                    blocks = np.asarray(raw_row, dtype=np.uint8).reshape(-1, 34)
                    scales = blocks[:, :2].copy().view(np.float16).astype(np.float32)
                    quants = blocks[:, 2:].view(np.int8).astype(np.float32)
                    row = (scales * quants).reshape(-1)
                elif self._is_f32_or_f16:
                    row = np.asarray(raw_row, dtype=np.float32).copy()
                else:
                    row = np.asarray(self._gguf.quants.dequantize(raw_row, self._ttype), dtype=np.float32).reshape(-1)
                if len(self._cache) < 2048:
                    self._cache[idx] = row
            out[i] = row
        return out


class Qwen3Asr17BVulkanEngine:
    """Thread-safe hybrid Qwen3-ASR-1.7B engine (ONNX INT8 encoder + Vulkan GGUF decoder)."""

    def __init__(self, model_dir: Path, lib_dir: Path | None = None) -> None:
        self.model_dir = Path(model_dir)
        self.lib_dir = Path(lib_dir) if lib_dir is not None else (find_vulkan_lib_dir() or LOCAL_LLAMA_CPP_DIR)
        self._lock = threading.RLock()
        self._api: dict[str, Any] | None = None
        self._model: Any = None
        self._vocab: Any = None
        self._ctx: Any = None
        self._sampler: Any = None
        self._sess_fe: Any = None
        self._sess_be: Any = None
        self._mel: _FastWhisperMel | None = None
        self._input_dtype: Any = np.float32
        self._emb_table: np.ndarray | None = None
        self._n_embd: int = 0
        self._eos_token: int = 151645
        self._id_im_start: int = 0
        self._id_im_end: int = 0
        self._id_aud_start: int = 0
        self._id_aud_end: int = 0
        self._id_asr_text: int = 0
        self._loaded_gpu: bool | None = None
        self._pre_toks: list[int] = []
        self._pre_hotwords: str = ""
        self._suf_toks: list[int] = []

    @property
    def is_loaded(self) -> bool:
        with self._lock:
            return self._ctx is not None

    def _tokenize(self, text: str) -> list[int]:
        llama = self._api["llama"]
        raw = text.encode("utf-8")
        cap = max(16, len(raw) + 8)
        buf = (LLAMA_TOKEN * cap)()
        n = llama.llama_tokenize(self._vocab, raw, len(raw), buf, cap, False, True)
        if n < 0:
            cap = -n + 4
            buf = (LLAMA_TOKEN * cap)()
            n = llama.llama_tokenize(self._vocab, raw, len(raw), buf, cap, False, True)
        return [int(buf[i]) for i in range(max(0, n))]

    def _token_bytes(self, tok: int) -> bytes:
        llama = self._api["llama"]
        buf = ctypes.create_string_buffer(128)
        n = llama.llama_token_to_piece(self._vocab, tok, buf, 128, 0, True)
        if n > 0:
            return buf.raw[:n]
        if n < 0:
            size = -n
            buf = ctypes.create_string_buffer(size)
            n2 = llama.llama_token_to_piece(self._vocab, tok, buf, size, 0, True)
            if n2 > 0:
                return buf.raw[:n2]
        return b""

    def _encode_audio(self, audio: np.ndarray) -> np.ndarray:
        mel = self._mel(audio, dtype=self._input_dtype)
        t_orig = mel.shape[1]
        pad = (100 - (t_orig % 100)) % 100
        if pad > 0:
            mel = np.pad(mel, ((0, 0), (0, pad)), mode="constant")
        mel_in = mel[np.newaxis, ...]
        fe_outs = []
        for i in range(mel_in.shape[2] // 100):
            chunk = mel_in[:, :, i * 100 : (i + 1) * 100]
            fe_outs.append(self._sess_fe.run(None, {"chunk_mel": chunk})[0])
        hidden = np.concatenate(fe_outs, axis=1)
        t_out = _feat_output_lengths(t_orig)
        hidden = hidden[:, :t_out, :]
        seq_len = hidden.shape[1]
        mask = np.zeros((1, 1, seq_len, seq_len), dtype=self._input_dtype)
        emb = self._sess_be.run(None, {"hidden_states": hidden, "attention_mask": mask})[0]
        if emb.ndim == 3:
            emb = emb[0]
        return np.asarray(emb, dtype=np.float32)

    def ensure_loaded(self, *, use_gpu: bool = True, num_threads: int = 8) -> None:
        with self._lock:
            if self._ctx is not None and self._loaded_gpu == bool(use_gpu):
                return
            self.unload()

            import onnxruntime as ort

            gguf_path = self.model_dir / "qwen3_asr_llm.q8_0.gguf"
            fe_path = self.model_dir / "qwen3_asr_encoder_frontend.int8.onnx"
            be_path = self.model_dir / "qwen3_asr_encoder_backend.int8.onnx"
            for p in (gguf_path, fe_path, be_path):
                if not p.exists():
                    raise FileNotFoundError(f"Qwen3-ASR Vulkan file missing: {p}")

            opts = ort.SessionOptions()
            opts.log_severity_level = 3
            opts.intra_op_num_threads = max(1, min(8, int(num_threads)))
            opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
            opts.add_session_config_entry("session.inter_op.allow_spinning", "0")
            opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL

            def _load_onnx_encoders():
                fe = ort.InferenceSession(str(fe_path), sess_options=opts, providers=["CPUExecutionProvider"])
                be = ort.InferenceSession(str(be_path), sess_options=opts, providers=["CPUExecutionProvider"])
                return fe, be

            def _load_gguf_vulkan():
                api = _load_llama_api(self.lib_dir)
                emb = _TokenEmbeddingLookup(str(gguf_path))
                llama_lib = api["llama"]
                mp = llama_lib.llama_model_default_params()
                mp.n_gpu_layers = 99 if use_gpu else 0
                mdl = llama_lib.llama_model_load_from_file(str(gguf_path).encode("utf-8"), mp)
                return api, emb, mdl

            with ThreadPoolExecutor(max_workers=2) as pool:
                f_onnx = pool.submit(_load_onnx_encoders)
                f_vk = pool.submit(_load_gguf_vulkan)
                self._sess_fe, self._sess_be = f_onnx.result()
                self._api, self._emb_table, model = f_vk.result()

            fe_type = self._sess_fe.get_inputs()[0].type
            self._input_dtype = np.float16 if "float16" in fe_type else np.float32
            self._mel = _FastWhisperMel()

            llama = self._api["llama"]
            if not model:
                raise RuntimeError(f"Failed to load GGUF model: {gguf_path}")
            self._model = model
            self._vocab = llama.llama_model_get_vocab(model)
            self._n_embd = int(llama.llama_model_n_embd(model))
            self._eos_token = int(llama.llama_vocab_eos(self._vocab))

            cparams = llama.llama_context_default_params()
            cparams.n_ctx = 2048
            cparams.n_batch = 2048
            cparams.n_ubatch = 512
            cparams.n_seq_max = 1
            cparams.n_threads = max(1, min(8, int(num_threads)))
            cparams.n_threads_batch = max(1, min(8, int(num_threads)))
            cparams.pooling_type = -1
            cparams.attention_type = -1
            cparams.embeddings = False
            cparams.offload_kqv = bool(use_gpu)
            cparams.op_offload = bool(use_gpu)
            cparams.no_perf = True
            ctx = llama.llama_init_from_model(model, cparams)
            if not ctx:
                self.unload()
                raise RuntimeError("Failed to initialize llama.cpp context.")
            self._ctx = ctx

            sparams = llama.llama_sampler_chain_default_params()
            sparams.no_perf = True
            sampler = llama.llama_sampler_chain_init(sparams)
            llama.llama_sampler_chain_add(sampler, llama.llama_sampler_init_greedy())
            self._sampler = sampler

            self._id_im_start = self._tokenize("<|im_start|>")[0]
            self._id_im_end = self._tokenize("<|im_end|>")[0]
            self._id_aud_start = self._tokenize("<|audio_start|>")[0]
            self._id_aud_end = self._tokenize("<|audio_end|>")[0]
            self._id_asr_text = self._tokenize("<asr_text>")[0]
            self._pre_hotwords = "__UNSET__"
            self._update_prompt_prefix("")
            self._suf_toks = (
                [self._id_aud_end, self._id_im_end, self._id_im_start]
                + self._tokenize("assistant\n")
                + [self._id_asr_text]
            )
            self._loaded_gpu = bool(use_gpu)

            # Lightweight warmup so first real utterance avoids Vulkan shader compile stall
            try:
                self.transcribe(np.zeros(16000, dtype=np.float32), max_new_tokens=4)
            except Exception:
                pass

    def _update_prompt_prefix(self, hotwords: str) -> None:
        hw = (hotwords or "").strip()[:1500]
        if hw == self._pre_hotwords and self._pre_toks:
            return
        if hw:
            sys_text = (
                "You are a helpful speech transcription assistant. "
                "Prefer accurate spelling for these domain terms and hotwords when acoustically matched: "
                + hw
            )
        else:
            sys_text = "You are a helpful assistant."
        self._pre_toks = (
            [self._id_im_start]
            + self._tokenize(f"system\n{sys_text}")
            + [self._id_im_end, self._id_im_start]
            + self._tokenize("user\n")
            + [self._id_aud_start]
        )
        self._pre_hotwords = hw

    def transcribe(
        self,
        samples: np.ndarray,
        sample_rate: int = 16000,  # noqa: ARG002
        *,
        max_new_tokens: int = 384,
        hotwords: str = "",
    ) -> dict[str, Any]:
        with self._lock:
            if self._ctx is None:
                self.ensure_loaded(use_gpu=True)
            self._update_prompt_prefix(hotwords)
            llama = self._api["llama"]
            arr = np.asarray(samples, dtype=np.float32).reshape(-1)
            if arr.size == 0:
                return {"text": "", "asr_ms": 0.0, "audio_sec": 0.0, "rtf": 0.0}

            t0 = time.perf_counter()
            aud_emb = self._encode_audio(arr)
            n_p = len(self._pre_toks)
            n_a = aud_emb.shape[0]
            n_s = len(self._suf_toks)
            total = n_p + n_a + n_s
            if total > 1700:
                # Truncate very long audio embeddings safely to fit 2048 ctx (~125s audio)
                keep_a = max(1, 1700 - n_p - n_s)
                aud_emb = aud_emb[:keep_a]
                n_a = keep_a
                total = n_p + n_a + n_s

            full = np.empty((total, self._n_embd), dtype=np.float32)
            full[:n_p] = self._emb_table[self._pre_toks]
            full[n_p : n_p + n_a] = aud_emb
            full[n_p + n_a :] = self._emb_table[self._suf_toks]
            full = np.ascontiguousarray(full)

            pos_base = np.arange(0, total, dtype=np.int32)
            pos_arr = np.ascontiguousarray(
                np.concatenate([pos_base, pos_base, pos_base, np.zeros(total, dtype=np.int32)])
            )

            mem = llama.llama_get_memory(self._ctx)
            llama.llama_memory_clear(mem, True)

            # Prefill in chunks <= 2048 so long utterances never overflow n_batch
            chunk_cap = min(2048, max(total, 1))
            batch = llama.llama_batch_init(max(total * 4, chunk_cap), self._n_embd, 1)
            try:
                batch.n_tokens = total
                ctypes.memmove(batch.embd, full.ctypes.data, full.nbytes)
                ctypes.memmove(batch.pos, pos_arr.ctypes.data, pos_arr.nbytes)
                for i in range(total):
                    batch.n_seq_id[i] = 1
                    batch.seq_id[i][0] = 0
                    batch.logits[i] = 1 if i == total - 1 else 0
                rc = llama.llama_decode(self._ctx, batch)
            finally:
                llama.llama_batch_free(batch)

            if rc != 0:
                raise RuntimeError(f"llama_decode prefill failed with code {rc}")

            tok = int(llama.llama_sampler_sample(self._sampler, self._ctx, -1))
            out_bytes = bytearray()
            tok_buf = (LLAMA_TOKEN * 1)()
            for _ in range(max_new_tokens):
                if tok in (self._eos_token, self._id_im_end):
                    break
                out_bytes += self._token_bytes(tok)
                tok_buf[0] = tok
                one = llama.llama_batch_get_one(tok_buf, 1)
                if llama.llama_decode(self._ctx, one) != 0:
                    break
                tok = int(llama.llama_sampler_sample(self._sampler, self._ctx, -1))

            asr_ms = (time.perf_counter() - t0) * 1000.0
            audio_sec = max(0.001, float(arr.size) / 16000.0)
            text = out_bytes.decode("utf-8", errors="replace").strip()
            return {
                "text": text,
                "asr_ms": round(asr_ms, 1),
                "audio_sec": round(audio_sec, 3),
                "rtf": round((asr_ms / 1000.0) / audio_sec, 4),
            }

    def unload(self) -> None:
        with self._lock:
            api = self._api
            llama = api["llama"] if api else None
            if self._sampler and llama:
                llama.llama_sampler_free(self._sampler)
            self._sampler = None
            if self._ctx and llama:
                llama.llama_free(self._ctx)
            self._ctx = None
            if self._model and llama:
                llama.llama_model_free(self._model)
            self._model = None
            self._vocab = None
            self._sess_fe = None
            self._sess_be = None
            self._mel = None
            self._emb_table = None
            self._loaded_gpu = None
