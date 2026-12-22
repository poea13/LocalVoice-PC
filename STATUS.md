# LocalVoice PC — STATUS

Updated: 2026-12-23

## Current Finalized State (Verified Live)
- Packaged app: `dist/LocalVoicePC/LocalVoicePC.exe` (`PID 7372`, Desktop shortcut: `LocalVoice PC.lnk`)
- **Verified Live Streaming to Cursor**: `paraformer_streaming` + Win32 `SendInput` `KEYEVENTF_UNICODE` append-only delta typing directly at the blinking cursor (`hotkey.py:type_unicode_text`), bypassing clipboard & IME, releasing lingering `Alt` on first chunk, appending only tail delta on stop (zero duplication).
- **VAD Auto-Endpointing**: `auto_vad=True`, `vad_silence_ms=1800` (500–4000ms), `vad_threshold=0.008` (0.003–0.12), EMA smoothing + 0.65× hysteresis + 240ms speech onset + 20s idle timeout, atomic stop guard.
- **UI Modes (respectful naming)**:
  - **简易模式 (`simple`)**: Clean 2-card choice between **「精简流式」** (`paraformer_streaming` + live cursor typing + 1.8s auto-stop) and **「精确模式」** (`qwen3_17b_vulkan` + 1.8s auto-stop & paste).
  - **专业模式 (`pro`)**: Full 3-tab tinkerer workspace with all 8 models, Vulkan toggle, ASR threads, VAD endpoint settings, hotkey/capture mode, hotwords & plugin packs, LLM presets/custom prompt/Base URL, privacy firewall.
- **3. Bundled Lean Vulkan Runtime**: `vendor/vulkan_runtime/` (6 DLLs, `54.97 MB`, detached from `D:\软件\llama-cpp`).
- `pytest -q`: **63 passed, 0 failed**; `node --check app.js`: exit 0.
- Clean 4-tab Pro layout: **语音 (`console`) · 本地模型 (`models`) · API 接口 (`api`) · 设置 (`settings`)** (Simple mode still hides advanced tabs).
- RTX 5090 / high-VRAM tier cards in **本地模型** (`FireRedASR2-LLM 8B`, `Whisper Large v3 Turbo`) with direct ModelScope / GitHub download links.
- Forced Arabic numerals (`force_arabic_digits=True` default): dual layer via deterministic `asr.normalize_arabic_digits()` + `llm.py` `CLEAN`/`FORMAL` prompt rules (`五零九零→5090`, `一点七B→1.7B`, `百分之五十九→59%`, `十二月二十三日→12月23日`), preserving everyday idioms (`一点也不`, `一直`, `一起`, `一下`).
- Startup optimizations & icon:
  - `_TokenEmbeddingLookup` lazy row-only Q8_0 dequantization (saves `~1.24 GB` RAM), parallel ONNX + Vulkan load, `n_ctx=2048`.
  - Pure-memory `GET /api/health` for instant GUI window popup.
  - Icon matched to Android `local-voice-ime` `432x432` **Liquid Prism Orb** (tight-framed inside Apple continuous squircle, multi-size `.ico`, desktop shortcut points to external `dist/LocalVoicePC/localvoice.ico`, tray + header `logo.png`).
- Security audit & hardening (Claude / OpenAI / Google standards):
  - All 22 live API routes verified (`POST /api/llm/test` `762.1ms / 21.0 tok/s`, Ollama Vulkan `377.3 MB`).
  - Enabled `resolve_dns=True` for `CUSTOM_API` LLM calls and model downloads (DNS rebinding SSRF guard).
  - Case-insensitive XML tag escaping (`</TrAnScRiPt>`, `</HotWords>`) + `custom_prompt <= 1500` clamp.
  - HTTP middleware: `Origin` CSRF check (`403`), `application/json` enforcement (`415`), `512 KB` body limit (`413`), `nosniff` / `DENY` / `no-referrer` headers.
  - `custom_url` downloads restricted to `CUSTOM_API` mode (`400`).
  - Regression tests: `tests/test_security_audit.py`.
- Local managed models kept (others deleted, freed `4.24 GB` / `4,339.6 MB`): **`qwen3_17b_vulkan` (`2.31 GB`)** + Ollama **`gemma4:e2b` (`4.6 GB`)**.
- External model deletion unlocked with two-click confirmation (`confirm_external: true`, path-boundary guards, auto-fallback of `active_model`).
- Top-left Orb dual-dropdown quick model switchers synced bidirectionally with `本地模型`, plus `POST /api/ollama/delete` for Ollama models.
- Hotwords fix: kept strictly for `gemma4:e2b` polishing (no longer injected into `Qwen3-ASR 1.7B` system prompt) to eliminate verbatim 414-char hotword hallucinations.
- Continuous call mode hardened: `idle_timeout_ms=0` in continuous mode, mic reopen 3× retry, `Right Alt` `0.45s` debounce, `continuous_active` / `last_continuous_event` diagnostics in `/api/state`.

## Future Plan (Next Week when Quota Resets)
- Optional Rust shell rewrite (reusing `web/` + `vendor/vulkan_runtime/` + `sherpa-onnx-c-api.dll` + `onnxruntime.dll` via `libloading`; machine has `rustc 1.100.1` `stable-x86_64-pc-windows-gnu` self-contained).
