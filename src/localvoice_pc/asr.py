"""Offline sherpa-onnx ASR engine supporting SenseVoice, Paraformer, FireRedASR2, and Qwen3-ASR."""

from __future__ import annotations

import atexit
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any

import numpy as np

from .audio import SAMPLE_RATE
from .config import LOCAL_QWEN3_17B_DIR, LOCAL_QWEN3_17B_PYTHON
from .models import find_model_dir

TRAILING_SILENCE_MS = 160
TRAILING_SILENCE_SAMPLES = int(SAMPLE_RATE * TRAILING_SILENCE_MS / 1000)  # 2560 samples

_TAG_PATTERN = re.compile(r"<\|[^|>]*\|>")
_ASR_HEADER_PATTERN = re.compile(r"^\s*language\s+[A-Za-z_-]+\s*<asr_text>\s*", re.IGNORECASE)
_WHITESPACE_PATTERN = re.compile(r"\s+")


def pad_trailing_silence(
    samples: np.ndarray,
    sample_rate: int = SAMPLE_RATE,
    silence_ms: int = TRAILING_SILENCE_MS,
) -> np.ndarray:
    """Append trailing silence (default 160ms / 2560 samples at 16kHz) before decoding."""
    arr = np.asarray(samples, dtype=np.float32).reshape(-1)
    pad_n = max(0, int(round(sample_rate * silence_ms / 1000.0)))
    if pad_n == 0:
        return arr.copy()
    return np.concatenate([arr, np.zeros(pad_n, dtype=np.float32)])


_CN_DIGIT_MAP = {
    "零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}
_CN_UNIT_MAP = {"十": 10, "百": 100, "千": 1000}
_CN_NUM_CHAR = r"零〇一二两三四五六七八九十百千"


def _cn_to_int(s: str) -> int | None:
    if not s:
        return None
    if all(ch in _CN_DIGIT_MAP for ch in s):
        return int("".join(str(_CN_DIGIT_MAP[ch]) for ch in s))
    total = 0
    num = 0
    for ch in s:
        if ch in _CN_DIGIT_MAP:
            num = _CN_DIGIT_MAP[ch]
        elif ch in _CN_UNIT_MAP:
            unit = _CN_UNIT_MAP[ch]
            if num == 0:
                num = 1
            total += num * unit
            num = 0
        else:
            return None
    return total + num


def normalize_arabic_digits(text: str) -> str:
    """Convert spoken Chinese numbers (5090, 1.7B, 59%, 12月23日, 5小时) to Arabic digits safely."""
    if not text:
        return ""
    out = text

    # 1. Percentages: 百分之五十九 -> 59%, 百分之三点五 -> 3.5%
    def _pct(m: re.Match[str]) -> str:
        whole = _cn_to_int(m.group(1))
        if whole is None:
            return m.group(0)
        frac = m.group(2)
        if frac:
            frac_s = "".join(str(_CN_DIGIT_MAP[c]) for c in frac)
            return f"{whole}.{frac_s}%"
        return f"{whole}%"

    out = re.sub(rf"百分之([{_CN_NUM_CHAR}]+)(?:点([零〇一二三四五六七八九]+))?", _pct, out)

    # 2. Decimals: 一点七B -> 1.7B, 零点六 -> 0.6 (never touches 一点也不 / 有点)
    def _dec(m: re.Match[str]) -> str:
        whole = _cn_to_int(m.group(1))
        if whole is None:
            return m.group(0)
        frac_s = "".join(str(_CN_DIGIT_MAP[c]) for c in m.group(2))
        return f"{whole}.{frac_s}"

    out = re.sub(rf"([{_CN_NUM_CHAR}]+)点([零〇一二三四五六七八九]+)", _dec, out)

    # 3. Consecutive spoken digit strings (e.g. 五零九零 -> 5090, 二零二六 -> 2026)
    out = re.sub(
        r"[零〇一二三四五六七八九]{3,}",
        lambda m: "".join(str(_CN_DIGIT_MAP[c]) for c in m.group(0)),
        out,
    )
    out = re.sub(
        r"[零〇一二三四五六七八九]{2}",
        lambda m: (
            "".join(str(_CN_DIGIT_MAP[c]) for c in m.group(0))
            if ("零" in m.group(0) or "〇" in m.group(0))
            else m.group(0)
        ),
        out,
    )

    # 4. Dates / times / tech units (avoid idioms like 一直/一样/一下/一次/一起/一般/一定/一种)
    def _unit(m: re.Match[str]) -> str:
        val = _cn_to_int(m.group(1))
        if val is None:
            return m.group(0)
        return f"{val}{m.group(2)}"

    out = re.sub(
        rf"([{_CN_NUM_CHAR}]+)(\s*(?:B|b|GB|MB|KB|TB|Hz|GHz|ms|FPS|W|年|月|日|号|小时|分钟|秒钟?|毫秒|倍|%|％))",
        _unit,
        out,
    )
    # Compound numbers (e.g. 二十, 三十二, 一百五十) standing alone before Chinese nouns
    out = re.sub(
        r"(?<![一二两三四五六七八九十百千零〇])([二三四五六七八九]?十[一二三四五六七八九]?|[一二两三四五六七八九][百千][零〇一二两三四五六七八九十百]*)",
        lambda m: str(_cn_to_int(m.group(1))) if _cn_to_int(m.group(1)) is not None else m.group(0),
        out,
    )
    return out


def clean_asr_text(text: str) -> str:
    """Remove `<|...|>` control/emotion/language tags, leaked `<asr_text>` headers, and collapse spaces."""
    if not text:
        return ""
    cleaned = _ASR_HEADER_PATTERN.sub("", text)
    cleaned = _TAG_PATTERN.sub(" ", cleaned)
    cleaned = cleaned.replace("<asr_text>", " ")
    cleaned = _WHITESPACE_PATTERN.sub(" ", cleaned).strip()
    return cleaned


def _pick_first(folder: Path, patterns: tuple[str, ...]) -> str:
    for pat in patterns:
        matches = sorted(folder.rglob(pat))
        if matches:
            return str(matches[0])
    return ""


def _create_recognizer(model_type: str, model_dir: Path, num_threads: int = 4) -> Any:
    import sherpa_onnx

    threads = max(1, min(16, int(num_threads)))
    mt = model_type.lower()

    if mt == "paraformer_streaming":
        encoder_path = _pick_first(model_dir, ("encoder.int8.onnx", "encoder*.onnx"))
        decoder_path = _pick_first(model_dir, ("decoder.int8.onnx", "decoder*.onnx"))
        tokens_path = _pick_first(model_dir, ("tokens.txt",))
        if not (encoder_path and decoder_path and tokens_path):
            raise FileNotFoundError(f"Streaming Paraformer files missing in {model_dir}")
        return sherpa_onnx.OnlineRecognizer.from_paraformer(
            tokens=tokens_path,
            encoder=encoder_path,
            decoder=decoder_path,
            num_threads=threads,
            sample_rate=SAMPLE_RATE,
            enable_endpoint_detection=False,
            provider="cpu",
            debug=False,
        )

    if mt == "sensevoice":
        model_path = _pick_first(model_dir, ("model.int8.onnx", "model.onnx", "*.onnx"))
        tokens_path = _pick_first(model_dir, ("tokens.txt",))
        if not model_path or not tokens_path:
            raise FileNotFoundError(f"SenseVoice files missing in {model_dir}")
        return sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=model_path,
            tokens=tokens_path,
            num_threads=threads,
            use_itn=True,
            provider="cpu",
            debug=False,
        )

    if mt == "paraformer":
        model_path = _pick_first(model_dir, ("model.int8.onnx", "model.onnx", "*.onnx"))
        tokens_path = _pick_first(model_dir, ("tokens.txt",))
        if not model_path or not tokens_path:
            raise FileNotFoundError(f"Paraformer files missing in {model_dir}")
        return sherpa_onnx.OfflineRecognizer.from_paraformer(
            paraformer=model_path,
            tokens=tokens_path,
            num_threads=threads,
            provider="cpu",
            debug=False,
        )

    if mt == "firered":
        model_path = _pick_first(model_dir, ("model.int8.onnx", "model.onnx", "*.onnx"))
        tokens_path = _pick_first(model_dir, ("tokens.txt",))
        if not model_path or not tokens_path:
            raise FileNotFoundError(f"FireRedASR2 files missing in {model_dir}")
        if hasattr(sherpa_onnx.OfflineRecognizer, "from_fire_red_asr_ctc"):
            return sherpa_onnx.OfflineRecognizer.from_fire_red_asr_ctc(
                model=model_path,
                tokens=tokens_path,
                num_threads=threads,
                provider="cpu",
                debug=False,
            )
        raise RuntimeError("Installed sherpa-onnx version lacks from_fire_red_asr_ctc support.")

    if mt in ("qwen3", "qwen3_17b_int8"):
        if not hasattr(sherpa_onnx.OfflineRecognizer, "from_qwen3_asr"):
            raise RuntimeError("Installed sherpa-onnx version lacks from_qwen3_asr support.")
        conv_frontend = _pick_first(model_dir, ("conv_frontend*.onnx",))
        encoder = _pick_first(model_dir, ("encoder*.int8.onnx", "encoder*.onnx"))
        decoder = _pick_first(model_dir, ("decoder*.int8.onnx", "decoder*.onnx"))
        # sherpa-onnx Qwen3-ASR archives store vocab.json/merges.txt inside `tokenizer/` subdir.
        vocab_hit = _pick_first(model_dir, ("vocab.json", "tokenizer.json"))
        tokenizer = str(Path(vocab_hit).parent) if vocab_hit else str(model_dir)
        if not (conv_frontend and encoder and decoder):
            raise FileNotFoundError(f"Qwen3-ASR ONNX files missing in {model_dir}")
        if not (Path(tokenizer) / "vocab.json").exists() and not (Path(tokenizer) / "tokenizer.json").exists():
            raise FileNotFoundError(f"Qwen3-ASR tokenizer files missing in {tokenizer}")
        kwargs: dict[str, Any] = {
            "conv_frontend": conv_frontend,
            "encoder": encoder,
            "decoder": decoder,
            "tokenizer": tokenizer,
            "num_threads": threads,
            "provider": "cpu",
            "debug": False,
        }
        if mt == "qwen3_17b_int8":
            kwargs["max_total_len"] = 768
            kwargs["max_new_tokens"] = 256
        return sherpa_onnx.OfflineRecognizer.from_qwen3_asr(**kwargs)

    raise ValueError(f"Unsupported ASR model_type: {model_type!r}")


def _resolve_qwen3_worker_script() -> Path:
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        cand = Path(meipass) / "localvoice_pc" / "qwen3_17b_worker.py"
        if cand.exists():
            return cand
    return Path(__file__).resolve().parent / "qwen3_17b_worker.py"


class Qwen3Asr17BWorker:
    """Resident subprocess worker running Qwen3-ASR-1.7B inside llama-cpp/asr_env."""

    PREFIX = "LVPC_JSON:"

    def __init__(
        self,
        model_dir: Path = LOCAL_QWEN3_17B_DIR,
        python_exe: Path = LOCAL_QWEN3_17B_PYTHON,
    ) -> None:
        self.model_dir = Path(model_dir)
        self.python_exe = Path(python_exe)
        self._lock = threading.RLock()
        self._proc: subprocess.Popen[str] | None = None
        atexit.register(self.stop)

    def _read_response(self, timeout_sec: float = 120.0) -> dict[str, Any]:
        proc = self._proc
        if proc is None or proc.stdout is None:
            raise RuntimeError("Qwen3-ASR-1.7B worker is not running.")
        result_box: list[dict[str, Any]] = []
        err_box: list[str] = []

        def _reader() -> None:
            try:
                assert proc.stdout is not None
                for raw in proc.stdout:
                    line = raw.strip()
                    if line.startswith(self.PREFIX):
                        payload = json.loads(line[len(self.PREFIX) :])
                        result_box.append(payload)
                        return
                err_box.append("Worker exited before responding.")
            except Exception as exc:
                err_box.append(f"{type(exc).__name__}: {exc}")

        t = threading.Thread(target=_reader, daemon=True)
        t.start()
        t.join(timeout=timeout_sec)
        if t.is_alive():
            self.stop()
            raise TimeoutError(f"Qwen3-ASR-1.7B worker timed out after {timeout_sec:.0f}s.")
        if result_box:
            return result_box[0]
        raise RuntimeError(err_box[0] if err_box else "Unknown worker read error.")

    def ensure_started(self) -> None:
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return
            if not self.python_exe.exists() or not (self.model_dir / "model.safetensors").exists():
                raise FileNotFoundError(
                    f"Local Qwen3-ASR-1.7B not found at {self.model_dir} (env: {self.python_exe})"
                )
            script = _resolve_qwen3_worker_script()
            env = dict(os.environ)
            env.pop("PYTHONPATH", None)
            env["PYTHONUTF8"] = "1"
            si = None
            creationflags = 0
            if sys.platform == "win32":
                creationflags = subprocess.CREATE_NO_WINDOW
                si = subprocess.STARTUPINFO()
                si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                si.wShowWindow = subprocess.SW_HIDE
            self._proc = subprocess.Popen(
                [str(self.python_exe), str(script), str(self.model_dir)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                cwd=str(Path.home()),
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                bufsize=1,
                creationflags=creationflags,
                startupinfo=si,
            )
            ready = self._read_response(timeout_sec=120.0)
            if not ready.get("ok"):
                err = str(ready.get("error") or "Worker failed to load Qwen3-ASR-1.7B.")
                self.stop()
                raise RuntimeError(err)

    def create_online_session(
        self,
        *,
        model_type: str | None = None,
        num_threads: int | None = None,
        sample_rate: int = SAMPLE_RATE,
    ) -> StreamingAsrSession | None:
        mt = (model_type or self._model_type).strip().lower()
        if mt != "paraformer_streaming":
            return None
        with self._lock:
            self.ensure_loaded(model_type=mt, num_threads=num_threads)
            return StreamingAsrSession(self._recognizer, sample_rate=sample_rate)

    def transcribe(
        self,
        samples: np.ndarray,
        sample_rate: int = SAMPLE_RATE,
        language: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            self.ensure_started()
            assert self._proc is not None and self._proc.stdin is not None
            arr = np.asarray(samples, dtype=np.float32).reshape(-1)
            fd, npy_path = tempfile.mkstemp(prefix="lvpc_q17b_", suffix=".npy")
            os.close(fd)
            try:
                np.save(npy_path, arr)
                req = {
                    "cmd": "transcribe",
                    "npy_path": npy_path,
                    "sample_rate": int(sample_rate),
                    "language": language,
                }
                self._proc.stdin.write(json.dumps(req, ensure_ascii=False) + "\n")
                self._proc.stdin.flush()
                resp = self._read_response(timeout_sec=180.0)
            finally:
                try:
                    if os.path.exists(npy_path):
                        os.remove(npy_path)
                except OSError:
                    pass
            if not resp.get("ok"):
                raise RuntimeError(str(resp.get("error") or "Qwen3-ASR-1.7B transcription failed."))
            raw_text = str(resp.get("text") or "")
            return {
                "text": clean_asr_text(raw_text),
                "raw_text": raw_text,
                "asr_ms": float(resp.get("asr_ms") or 0.0),
                "audio_sec": float(resp.get("audio_sec") or 0.0),
                "rtf": float(resp.get("rtf") or 0.0),
                "model_type": "qwen3_17b",
            }

    def stop(self) -> None:
        with self._lock:
            proc = self._proc
            self._proc = None
        if proc is None:
            return
        try:
            if proc.poll() is None and proc.stdin is not None:
                proc.stdin.write('{"cmd":"quit"}\n')
                proc.stdin.flush()
                proc.wait(timeout=2.0)
        except Exception:
            pass
        try:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=2.0)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass


class StreamingAsrSession:
    """Real-time incremental decoder wrapper for sherpa-onnx OnlineRecognizer."""

    def __init__(self, recognizer: Any, sample_rate: int = SAMPLE_RATE) -> None:
        self._recognizer = recognizer
        self._stream = recognizer.create_stream()
        self._sample_rate = int(sample_rate)
        self._lock = threading.Lock()
        self._t0 = time.perf_counter()
        self._samples_fed = 0
        self._last_text = ""

    def feed(self, chunk: np.ndarray) -> str:
        arr = np.asarray(chunk, dtype=np.float32).reshape(-1)
        if arr.size == 0:
            return self._last_text
        with self._lock:
            self._stream.accept_waveform(self._sample_rate, arr)
            self._samples_fed += int(arr.size)
            while self._recognizer.is_ready(self._stream):
                self._recognizer.decode_stream(self._stream)
            res = self._recognizer.get_result(self._stream)
            raw = res if isinstance(res, str) else str(getattr(res, "text", "") or "")
            self._last_text = clean_asr_text(raw)
            return self._last_text

    def finish(self) -> dict[str, Any]:
        t0 = time.perf_counter()
        with self._lock:
            tail = np.zeros(int(self._sample_rate * 0.16), dtype=np.float32)
            self._stream.accept_waveform(self._sample_rate, tail)
            self._stream.input_finished()
            while self._recognizer.is_ready(self._stream):
                self._recognizer.decode_stream(self._stream)
            res = self._recognizer.get_result(self._stream)
            raw = res if isinstance(res, str) else str(getattr(res, "text", "") or "")
            cleaned = clean_asr_text(raw)
            final_ms = (time.perf_counter() - t0) * 1000.0
            audio_sec = max(0.001, float(self._samples_fed) / float(self._sample_rate))
            return {
                "text": cleaned,
                "raw_text": raw,
                "asr_ms": round(final_ms, 1),
                "audio_sec": round(audio_sec, 3),
                "rtf": round((final_ms / 1000.0) / audio_sec, 4),
                "model_type": "paraformer_streaming",
            }


class OfflineAsrEngine:
    """Thread-safe lazy offline recognizer (sherpa-onnx + resident Qwen3-ASR-1.7B)."""

    def __init__(self, model_type: str = "sensevoice", num_threads: int | None = None, use_vulkan: bool = True) -> None:
        self._lock = threading.RLock()
        self._model_type = model_type
        self._num_threads = int(num_threads or min(8, max(4, (os.cpu_count() or 8) // 2)))
        self._use_vulkan = bool(use_vulkan)
        self._recognizer: Any = None
        self._qwen17b_worker = Qwen3Asr17BWorker()
        self._qwen17b_vulkan: Any = None
        self._loaded_model_type: str | None = None
        self._loaded_model_dir: str | None = None

    @property
    def loaded_model(self) -> str | None:
        with self._lock:
            return self._loaded_model_type

    def ensure_loaded(
        self,
        model_type: str | None = None,
        num_threads: int | None = None,
        use_vulkan: bool | None = None,
    ) -> str:
        with self._lock:
            mt = (model_type or self._model_type).strip().lower()
            vk = self._use_vulkan if use_vulkan is None else bool(use_vulkan)
            threads = int(num_threads or self._num_threads)

            if mt == "qwen3_17b_vulkan":
                model_dir, _readonly = find_model_dir(mt)
                if model_dir is None:
                    raise FileNotFoundError(
                        "Qwen3-ASR 1.7B Vulkan model not found in models/qwen3_17b_vulkan or D:\\软件\\llama-cpp."
                    )
                if self._loaded_model_type != "qwen3_17b_vulkan":
                    self._recognizer = None
                    self._qwen17b_worker.stop()
                if self._qwen17b_vulkan is None:
                    from .qwen3_17b_vulkan import Qwen3Asr17BVulkanEngine

                    self._qwen17b_vulkan = Qwen3Asr17BVulkanEngine(model_dir=model_dir)
                self._qwen17b_vulkan.ensure_loaded(use_gpu=vk, num_threads=threads)
                self._model_type = mt
                self._num_threads = threads
                self._use_vulkan = vk
                self._loaded_model_type = mt
                self._loaded_model_dir = str(model_dir)
                return self._loaded_model_dir

            if mt == "qwen3_17b":
                if self._loaded_model_type != "qwen3_17b":
                    self._recognizer = None
                    if self._qwen17b_vulkan is not None:
                        self._qwen17b_vulkan.unload()
                self._qwen17b_worker.ensure_started()
                self._model_type = "qwen3_17b"
                self._loaded_model_type = "qwen3_17b"
                self._loaded_model_dir = str(self._qwen17b_worker.model_dir)
                return self._loaded_model_dir

            if (
                self._recognizer is not None
                and self._loaded_model_type == mt
                and self._num_threads == threads
            ):
                return self._loaded_model_dir or ""

            if self._loaded_model_type == "qwen3_17b":
                self._qwen17b_worker.stop()
            if self._loaded_model_type == "qwen3_17b_vulkan" and self._qwen17b_vulkan is not None:
                self._qwen17b_vulkan.unload()

            model_dir, _readonly = find_model_dir(mt)
            if model_dir is None:
                raise FileNotFoundError(
                    f"ASR model '{mt}' is not installed. Please download it from ModelScope or GitHub."
                )

            recognizer = _create_recognizer(mt, model_dir, num_threads=threads)
            self._recognizer = recognizer
            self._model_type = mt
            self._num_threads = threads
            self._loaded_model_type = mt
            self._loaded_model_dir = str(model_dir)
            return self._loaded_model_dir

    def unload(self) -> None:
        with self._lock:
            self._recognizer = None
            self._qwen17b_worker.stop()
            if self._qwen17b_vulkan is not None:
                self._qwen17b_vulkan.unload()
            self._loaded_model_type = None
            self._loaded_model_dir = None

    def create_online_session(
        self,
        *,
        model_type: str | None = None,
        num_threads: int | None = None,
        sample_rate: int = SAMPLE_RATE,
    ) -> StreamingAsrSession | None:
        mt = (model_type or self._model_type).strip().lower()
        if mt != "paraformer_streaming":
            return None
        with self._lock:
            self.ensure_loaded(model_type=mt, num_threads=num_threads)
            return StreamingAsrSession(self._recognizer, sample_rate=sample_rate)

    def transcribe(
        self,
        samples: np.ndarray,
        sample_rate: int = SAMPLE_RATE,
        *,
        model_type: str | None = None,
        num_threads: int | None = None,
        use_vulkan: bool | None = None,
        hotwords: str = "",
    ) -> dict[str, Any]:
        """Transcribe float32 mono PCM audio with 160ms trailing silence padding and tag cleanup."""
        with self._lock:
            mt = (model_type or self._model_type).strip().lower()
            padded = pad_trailing_silence(samples, sample_rate=sample_rate, silence_ms=TRAILING_SILENCE_MS)
            if padded.size <= TRAILING_SILENCE_SAMPLES:
                return {"text": "", "raw_text": "", "asr_ms": 0.0, "model_type": mt}
            if mt == "qwen3_17b_vulkan":
                self.ensure_loaded(model_type=mt, num_threads=num_threads, use_vulkan=use_vulkan)
                res = self._qwen17b_vulkan.transcribe(padded, sample_rate=sample_rate, hotwords=hotwords)
                raw_text = str(res.get("text") or "")
                return {
                    "text": clean_asr_text(raw_text),
                    "raw_text": raw_text,
                    "asr_ms": float(res.get("asr_ms") or 0.0),
                    "audio_sec": float(res.get("audio_sec") or 0.0),
                    "rtf": float(res.get("rtf") or 0.0),
                    "model_type": mt,
                }
            if mt == "qwen3_17b":
                self._loaded_model_type = "qwen3_17b"
                return self._qwen17b_worker.transcribe(padded, sample_rate=sample_rate)

            self.ensure_loaded(model_type=mt, num_threads=num_threads)

            t0 = time.perf_counter()
            if mt == "paraformer_streaming":
                sess = StreamingAsrSession(self._recognizer, sample_rate=sample_rate)
                sess.feed(padded)
                return sess.finish()
            stream = self._recognizer.create_stream()
            stream.accept_waveform(sample_rate, padded)
            self._recognizer.decode_stream(stream)
            raw_text = str(getattr(stream.result, "text", "") or "")
            asr_ms = (time.perf_counter() - t0) * 1000.0
            cleaned = clean_asr_text(raw_text)
            audio_sec = max(0.001, float(padded.size) / float(sample_rate))
            rtf = (asr_ms / 1000.0) / audio_sec

            return {
                "text": cleaned,
                "raw_text": raw_text,
                "asr_ms": round(asr_ms, 1),
                "audio_sec": round(audio_sec, 3),
                "rtf": round(rtf, 4),
                "model_type": self._loaded_model_type or "",
            }
