"""Resident subprocess worker for local Qwen3-ASR-1.7B (runs inside llama-cpp/asr_env).

Protocol (line-delimited JSON on stdin/stdout, responses prefixed with `LVPC_JSON:`):
  - {"cmd": "ping"} -> {"ok": true, "ready": true}
  - {"cmd": "transcribe", "npy_path": "...", "sample_rate": 16000, "language": null}
      -> {"ok": true, "text": "...", "asr_ms": 1234.5, "audio_sec": 5.59, "rtf": 1.25}
  - {"cmd": "quit"} -> {"ok": true}
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import time

# Prevent parent PYTHONPATH contamination (matches D:\软件\llama-cpp\转字幕.py).
os.environ.pop("PYTHONPATH", None)

PREFIX = "LVPC_JSON:"


def _emit(payload: dict) -> None:
    sys.stdout.write(PREFIX + json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> int:
    model_dir = sys.argv[1] if len(sys.argv) > 1 else r"D:\软件\llama-cpp\models\Qwen3-ASR-1.7B"
    if not Path(model_dir).exists():
        _emit({"ok": False, "error": f"Model directory not found: {model_dir}"})
        return 1

    try:
        import numpy as np
        import torch
        from transformers import AutoModelForMultimodalLM, AutoProcessor

        t0 = time.perf_counter()
        processor = AutoProcessor.from_pretrained(model_dir)
        model = AutoModelForMultimodalLM.from_pretrained(model_dir, dtype=torch.float32)
        model.eval()
        load_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        _emit({"ok": True, "ready": True, "load_ms": load_ms, "model_dir": model_dir})
    except Exception as exc:
        _emit({"ok": False, "ready": False, "error": f"Load failed: {type(exc).__name__}: {exc}"})
        return 1

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception as exc:
            _emit({"ok": False, "error": f"Bad JSON request: {exc}"})
            continue

        cmd = str(req.get("cmd") or "").lower()
        if cmd == "quit":
            _emit({"ok": True, "bye": True})
            return 0
        if cmd == "ping":
            _emit({"ok": True, "ready": True})
            continue
        if cmd == "transcribe":
            npy_path = req.get("npy_path") or ""
            sample_rate = int(req.get("sample_rate") or 16000)
            language = req.get("language") or None
            try:
                audio = np.load(npy_path).astype(np.float32, copy=False).reshape(-1)
                if audio.size == 0:
                    _emit({"ok": True, "text": "", "asr_ms": 0.0, "audio_sec": 0.0, "rtf": 0.0})
                    continue
                t1 = time.perf_counter()
                inputs = processor.apply_transcription_request(
                    audio=audio,
                    language=language,
                ).to(model.device, model.dtype)
                with torch.inference_mode():
                    output_ids = model.generate(**inputs, max_new_tokens=384)
                gen = output_ids[:, inputs["input_ids"].shape[1] :]
                text = processor.decode(gen, return_format="transcription_only")[0].strip()
                asr_ms = round((time.perf_counter() - t1) * 1000.0, 1)
                audio_sec = max(0.001, float(audio.size) / float(sample_rate))
                _emit(
                    {
                        "ok": True,
                        "text": text,
                        "asr_ms": asr_ms,
                        "audio_sec": round(audio_sec, 3),
                        "rtf": round((asr_ms / 1000.0) / audio_sec, 4),
                    }
                )
            except Exception as exc:
                _emit({"ok": False, "error": f"Transcribe failed: {type(exc).__name__}: {exc}"})
            finally:
                try:
                    if npy_path and os.path.exists(npy_path):
                        os.remove(npy_path)
                except OSError:
                    pass
            continue

        _emit({"ok": False, "error": f"Unknown command: {cmd!r}"})

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
