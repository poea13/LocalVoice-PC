# LocalVoice PC

**完全离线可运行、隐私优先的 Windows 桌面语音输入法（本地 Sherpa-ONNX 语音识别 + 本地 Gemma 4 润色）。**  
*Privacy-first Windows desktop voice dictation powered by offline Sherpa-ONNX ASR and local Gemma 4 polishing.*

> 📱 **Android 版**在独立仓库：[poea13/Localvoice](https://github.com/poea13/Localvoice)（离线 SenseVoice 等四引擎的系统级语音输入法）。
> Looking for the Android version? See [poea13/Localvoice](https://github.com/poea13/Localvoice).

---

## 硬件画像 / Target Hardware Profile

| Component | Spec | Local Gemma 4 Recommendation |
| --- | --- | --- |
| CPU | AMD Ryzen 7 7735H (8C / 16T) | AVX2 fast offline CPU inference for ASR |
| RAM | 32 GB (27.7 GB usable) | Supports both `gemma4:e2b` and `gemma4:e4b` |
| GPU | AMD Radeon 680M (4 GB shared VRAM) | `gemma4:e2b` default for low latency; `gemma4:e4b` for higher quality |
| CUDA / MSVC | Not required | Runs with prebuilt Python wheels (`sherpa-onnx`, `pywebview`) |

---

## 快速启动 / Quick Start

### 1. 一键启动 / Launch with PowerShell script

```powershell
# Desktop window (pywebview / WebView2) + system tray
.\scripts\start.ps1

# Headless API + web UI only (no tray / no native window)
.\scripts\start.ps1 -Headless -NoTray -Port 18765
```

打开浏览器访问 `http://127.0.0.1:18765`（服务严格绑定回环地址 `127.0.0.1`）。  
*Open `http://127.0.0.1:18765` in a browser (server strictly binds to loopback `127.0.0.1`).*

### 2. 手动使用 `uv` 创建环境 / Manual setup with `uv`

```powershell
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe `
  sherpa-onnx fastapi "uvicorn[standard]" httpx numpy sounddevice pynput pystray pillow pywebview pytest
```

### 3. 运行测试与校验 / Tests & Checks

```powershell
$env:PYTHONPATH = "$PWD\src"
.\.venv\Scripts\python.exe -m pytest -q
node --check src\localvoice_pc\web\app.js
```

---

## Gemma 4 本地润色配置 / Local Gemma 4 Setup (Ollama)

在 Windows PowerShell 中安装 Ollama 并拉取模型：

```powershell
winget install --id Ollama.Ollama -e --accept-package-agreements --accept-source-agreements

# 极速推荐（Ryzen 7 7735H + 4GB Radeon 680M 默认首选）
ollama pull gemma4:e2b

# 高质量可选（32GB RAM 可流畅运行）
ollama pull gemma4:e4b
```

LocalVoice PC 内置以下本地预设（无需 API Key，且在 `STRICT_LOCAL` 模式下直连回环地址可用）：
- `gemma4_e2b` → `http://127.0.0.1:11434/v1` (`gemma4:e2b`)
- `gemma4_e4b` → `http://127.0.0.1:11434/v1` (`gemma4:e4b`)
- `llama_cpp_gemma4` → `http://127.0.0.1:8080/v1` (`gemma-4-e2b-it`)

同时内置 DeepSeek、Qwen (DashScope)、Gemini、Zhipu GLM、SiliconFlow、ModelScope、Kimi 云端预设；所有润色请求均对 `<transcript>` 进行 XML 转义防提示词注入，针对 Ollama 0.40+ 使用 `reasoning_effort: "none"` 关闭思考模式（避免空输出并大幅降低延迟，带 400/422 自动回退），并自动剥离 `<thought>...</thought>` 与 `<think>...</think>` 思考标签。

> 实机基准（Ryzen 7 7735H + 27.7GB RAM + Radeon 680M，Ollama 0.40.25 + `gemma4:e2b`，`STRICT_LOCAL`）：`latency_ms = 424.3 ms`、`tokens_per_sec = 37.7 tok/s`。

---

## 离线 ASR 模型与双镜像源 / Offline ASR Models & Dual Mirrors

支持 4 款 Sherpa-ONNX 量化模型（与 Android 端保持一致的 HTTPS 链接与 64 位 SHA-256 校验），UI 始终并排提供 **国内魔搭源 (ModelScope)** 与 **海外 GitHub** 双下载源：

| Model ID | Name | Approx. Size | Mirrors |
| --- | --- | --- | --- |
| `sensevoice` | SenseVoice Small (zh/en/ja/ko/yue, int8) | ~226 MB | ModelScope (`poloniumrock/SenseVoiceSmallOnnx`) / GitHub (`k2-fsa/sherpa-onnx`) |
| `paraformer` | Paraformer ZH (int8) | ~220 MB | ModelScope (`pengzhendong/sherpa-onnx-paraformer-zh`) / GitHub (`k2-fsa/sherpa-onnx`) |
| `firered` | FireRedASR2 CTC zh-en (int8) | ~550 MB | ModelScope (`zyaztec/sherpa-onnx-fire-red-asr2-ctc-zh-en-int8-2026-02-25`) / GitHub (`k2-fsa/sherpa-onnx`) |
| `qwen3` | Qwen3-ASR 0.6B (int8) | ~620 MB | ModelScope (`adaada88/sherpa-onnx-qwen3-asr-0.6b-int8`) / GitHub (`k2-fsa/sherpa-onnx`) |

- **只读复用 Android 缓存**：若本机存在 `local-voice-ime\.model_cache\extracted` 中的 SenseVoice 模型，PC 端会自动识别并以只读方式复用（防止误删）。
- **推理增强**：解码前自动追加 `160ms`（2560 samples @ 16kHz）尾部静音，自动清洗 `<|...|>` 标签；录音时跳过前 `165ms` 以避免启动提示音混入识别音频。

---

## 隐私防火墙与 DPAPI 加密 / Privacy Firewall & DPAPI

### 三档出站防火墙 / Three-Tier Outbound Firewall

| Mode | Allowed Endpoints | Blocked |
| --- | --- | --- |
| `STRICT_LOCAL` (默认) | 仅回环地址 (`127.0.0.1`, `localhost`, `::1`)，可正常使用本机 Gemma 4 | 局域网 LAN、CGNAT (`100.64.0.0/10`)、公网 |
| `LAN_ONLY` | 回环地址 + RFC1918 局域网 (`10/8`, `172.16/12`, `192.168/16`) | CGNAT、公网 |
| `CUSTOM_API` | 回环/局域网 (HTTP/HTTPS) + 外部公网 (**强制 HTTPS**) | 外部明文 HTTP、CGNAT、HTTPS→HTTP 降级重定向与 SSRF |

跨域重定向时自动剥离 `Authorization` / `API-Key` / `X-API-Key` 请求头；模型下载仅允许 HTTPS 且严格校验 SHA-256 与压缩包路径穿越。

### 静态密钥与历史加密 / Encryption at Rest (Windows DPAPI)

- 所有 LLM API Key 使用 Windows **DPAPI** (`CryptProtectData` / `CryptUnprotectData`) 绑定当前 Windows 用户加密保存在 `%LOCALAPPDATA%\LocalVoicePC\config.json`（以 `dpapi:` 前缀存储），**绝不落盘明文**。
- 前端与 REST API 仅返回掩码提示（如 `sk-***1234`），不在 JS 或 `localStorage` 中存储明文密钥。
- 转写历史使用 DPAPI 加密存储于 `history.bin`，音频 PCM 仅驻留内存并在停止或取消后清零。

---

## 默认热键与提示音 / Hotkeys & Velvet Pad Cues

- 全局热键：默认 `Right Alt`（可选 `F9` / `Ctrl+Shift+Space`），支持 **按住说话 (hold)** 与 **点按切换 (toggle)**。
- 自动粘贴：通过 x64 安全的 Windows `SendInput` 发送 `Ctrl+V` 并保留原有剪贴板内容。
- 和弦提示音（纯 NumPy 合成，950Hz 低通柔化）：开始 `Dmaj9/A` (340ms)、结束 `D5/A` (300ms)、取消 `G/A` (240ms)。
