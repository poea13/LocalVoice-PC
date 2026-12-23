# LocalVoice PC — STATUS

Updated: 2026-12-23

## Current Finalized State (Verified Live)
- Packaged app: `dist/LocalVoicePC/LocalVoicePC.exe` (`HEALTH_OK=True`, Desktop shortcut: `LocalVoice PC.lnk`, icon permanently pointed to `assets/localvoice.ico`)
- GitHub standalone repo: `https://github.com/poea13/LocalVoice-PC` (tags `v0.1.0` / `v0.1.1`; original `poea13/Localvoice` preserved as `monorepo` remote).
- Latest packaged archive: `dist/LocalVoicePC-v0.1.1-win64.zip` (`86.89 MiB`, `SHA-256: 2fcf21e5884a3cbd93ebd8aa2340b230866eb14885b5d1e507ff6136dc0f9234`, no models bundled).
- **Verified Live Streaming to Cursor**: `paraformer_streaming` + Win32 `SendInput` `KEYEVENTF_UNICODE` append-only delta typing directly at the blinking cursor (`hotkey.py:type_unicode_text`), bypassing clipboard & IME, releasing lingering `Alt` on first chunk, appending only tail delta on stop (zero duplication).
- **VAD Auto-Endpointing**: `auto_vad=True`, `vad_silence_ms=1800` (500–4000ms), `vad_threshold=0.008` (0.003–0.12), EMA smoothing + 0.65× hysteresis + 240ms speech onset + 20s idle timeout, atomic stop guard.
- **UI Modes (respectful naming)**:
  - **简易模式 (`simple`)**: Clean 2-card choice between **「精简流式」** (`paraformer_streaming` + live cursor typing + 1.8s auto-stop) and **「精确模式」** (`qwen3_17b_vulkan` + 1.8s auto-stop & paste).
  - **专业模式 (`pro`)**: Full 3-tab tinkerer workspace with all 8 models, Vulkan toggle, ASR threads, VAD endpoint settings, hotkey/capture mode, hotwords & plugin packs, LLM presets/custom prompt/Base URL, privacy firewall.
- **3. Bundled Lean Vulkan Runtime**: `vendor/vulkan_runtime/` (6 DLLs, `54.97 MB`, detached from `D:\软件\llama-cpp`).
- `pytest -q`: **76 passed, 0 failed**; `node --check app.js`: exit 0.
- Clean 4-tab Pro layout: **语音 (`console`) · 本地模型 (`models`) · API 接口 (`api`) · 设置 (`settings`)** (Simple mode still hides advanced tabs).
- RTX 5090 / high-VRAM tier cards in **本地模型** (`FireRedASR2-LLM 8B`, `Whisper Large v3 Turbo`) with direct ModelScope / GitHub download links.
- Forced standard `0-9` digits (`force_arabic_digits=True` default) & anti-drift LLM prompts: dual layer via deterministic `asr.normalize_arabic_digits()` + `llm.py` pure-ZH (`_POLISH_SYSTEM_PROMPTS_ZH`) / pure-EN prompts (`0-9` only, no `"Arabic numerals"` ambiguity, `normalize_output_digits()` converts `٠-٩`/`۰-۹`→`0-9`, `has_unexpected_arabic_script()` falls back safely to raw ASR text). Verified live on `gemma4:e2b` (`CLEAN`/`FORMAL` ZH & EN, `TRANSLATE_EN`).
- Startup & toggle optimizations + dynamic status-ring icons:
  - `_TokenEmbeddingLookup` lazy row-only Q8_0 dequantization (saves `~1.24 GB` RAM), parallel ONNX + Vulkan load, `n_ctx=2048`.
  - Pure-memory `GET /api/health` for instant GUI window popup; `upx=False` in `LocalVoicePC.spec` cuts cold-launch decompression & Defender scan overhead.
  - Audio cue PCM/WAV in-memory caching + Windows `winsound.PlaySound(..., SND_MEMORY | SND_ASYNC)` (<1ms, zero PortAudio lock contention) + background `warmup_audio()`.
  - Staggered sequential ASR → Ollama warmup (avoids 7GB Vulkan startup stampede on 4GB 680M); `llm_changed` guard in `POST /api/config` avoids spurious Ollama warmups on unrelated toggles.
  - `GET /api/state` moved to `asyncio.to_thread` with short-TTL caches (`models_status` 3s, `ollama_status` 5s); frontend `CONSOLE_FAST_KEYS` optimistic partial re-render.
  - **Flagship 3-State Artworks + Rotational Orb Transitions (Deadlock-Free)** (`src/localvoice_pc/status_icons.py`, `src/localvoice_pc/web/app.js`, `assets/localvoice_*.png`):
    - Replaced synthetic tinting with user-provided 2000×2000 artworks masked to clean 512×512 transparent Apple squircles (zero black JPEG fringe on light taskbars), bundled in `LocalVoicePC.spec`:
      - `idle`: `localvoice_idle.png` (Electric Blue aura, tooltip `LocalVoice PC · 待机就绪`)
      - `recording`: `localvoice_recording.png` (Crimson Red aura, tooltip `LocalVoice PC · 正在录音...`)
      - `processing`: `localvoice_processing.png` (Golden Amber orb & aura, tooltip `LocalVoice PC · 正在识别处理...`)
    - **Honest Win11 Taskbar Reality & Optimal Split Design**: 120Hz GDI `BitBlt` measurement on Windows 11 Build 26300 proved `explorer.exe`'s XAML taskbar hard-throttles `WM_SETICON` repaints to **~100–108ms (~9.5 FPS)** regardless of sender rate (pushing 60 FPS caused 308ms queue stalls and choppy ~45° jumps during rotation).
      - **Taskbar & System Tray (`src/localvoice_pc/status_icons.py`)**: aligned to Explorer's sweet spot (**9-frame × 105ms ≈ 0.95s pure optical color-wave transitions**, **24-frame × 105ms ≈ 2.52s serene aura breathing & wide velvety water-drop shimmer**, `angle_deg = 0.0` rock-steady sharp glass sphere with zero choppy rotation, no `winmm.timeBeginPeriod(1)` overhead, coalescing `_tray_worker`, `idle` 0% CPU sleep).
      - **Main Web UI (`src/localvoice_pc/web/orb_*.png`, `app.js`, `index.html`, `server.py`)**: extracted **halo-inclusive transparent circular glass spheres** (`512×512` RGBA, un-premultiplied luminance-keyed extraction preserving the exact lush blue/red/amber outer glow from `localvoice.ico` while fading cleanly to `alpha=0` with zero dark square plate on dark or light cards), rendered at `orbSize = minDim * 0.88` over a rich breathing radial aura at **true browser GPU 60 FPS** (`Cache-Control: no-store` + `?v=6` cache-busting). Removed all hard red wireframe `ctx.stroke()` rings — ripples are strictly soft volumetric `screen`-blended radial-gradient light-waves (`drawSoftHaloWave`), paired with an interruption-proof **3-weight continuous morph transition** (`0.92s`, forward clockwise 360° `angleRad` never snapping back, `1.0 → 1.065 → 1.0` spring swell, hue-journey wash & expanding light wave). Header `logo.png` stays crisp 128×128 Apple squircle.
    - Live packaged `LocalVoicePC.exe` verification (3× cold-launch + `WM_GETICON` + real-screen `BitBlt` + web asset check):
      - All 4 Web assets `200 OK` (`image/png`): `orb_idle.png` (`386,569 B`), `orb_recording.png` (`401,557 B`), `orb_processing.png` (`377,724 B`), `logo.png` (`32,061 B`).
      - `BITBLT_REAL_SCREEN`: `100.5–116.7ms` steady ticks (`gaps=[201.3, 116.6, 199.8, 100.5, 266.6, 150.5, 116.7, 100.7, 216.5, 102.3, 114.9]`, `200ms` steps near breathing peak).
      - `RUN 1`: `VIS=True`, `HEALTH=2807ms`, `START=72ms`, `CANCEL=82ms`, `CANCEL_TR=10/10`, `same_as_idle=True`, `SILENCE=0/0`, `PORT_18765_FREE=True`.
      - `RUN 2`: `VIS=True`, `HEALTH=1097ms`, `START=47ms`, `CANCEL=289ms`, `TRANS=9/9 (8.6fps)`, `BREATH=13/13 (9.3fps)`, `CANCEL_TR=10/10`, `same_as_idle=True`, `SILENCE=0/0`, `PORT_18765_FREE=True`.
      - `RUN 3`: `VIS=True`, `HEALTH=1112ms`, `START=51ms`, `CANCEL=266ms`, `TRANS=9/9 (8.6fps)`, `BREATH=12/12 (8.6fps)`, `CANCEL_TR=10/10`, `same_as_idle=True`, `SILENCE=0/0`, `PORT_18765_FREE=True`.
  - Icon matched to Android `local-voice-ime` `432x432` **Liquid Prism Orb** (tight-framed inside Apple continuous squircle, multi-size `.ico`, desktop shortcut points to external `assets/localvoice.ico`, tray + header `logo.png`).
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

## Next Version Plan
1. ~~**托盘 / 任务栏 / 主界面三态图标统一与体验打磨**~~ ✅ 已完成（主界面提取纯透明悬浮圆形玻璃球真 GPU 60 FPS 360° 旋转与水滴涟漪；任务栏实测对齐 Win11 Explorer ~105ms 上限改为无跳帧纯光晕呼吸与平滑色相渐变，`idle` 0% CPU 静默；3 次冷启动 `VIS=True`，`same_as_idle=True`，`SILENCE=0/0`）。
2. **软件内统一语音意图路由（`IntentRouter`）**：短词快判 + 本地 `gemma4:e2b`（关思考模式输出白名单 JSON）：
   - 软件内控制：切润色模式/开关、切已下载模型、开关连续通话/调停顿时长、切简易/专业模式（Toast 反馈）。
   - 外部编辑指令：换行、撤回刚才那句、删除上一段、选中文本改写/删除；`发送` / `清空` 放独立开关默认关闭。
3. **可选**：在 `poea13/LocalVoice-PC` 发布 `v0.1.1` Release 页面、同步更新 `README.md`。

## Future Plan (Next Week when Quota Resets)
- Optional Rust shell rewrite (reusing `web/` + `vendor/vulkan_runtime/` + `sherpa-onnx-c-api.dll` + `onnxruntime.dll` via `libloading`; machine has `rustc 1.100.1` `stable-x86_64-pc-windows-gnu` self-contained).
