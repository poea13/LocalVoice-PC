/* LocalVoice PC — Vanilla ES6 Frontend (Zero Build, Offline Ready) */
(() => {
  'use strict';

  // ==================== CONSTANTS & PRESETS ====================
  const TWO_PI = Math.PI * 2;
  const WAVE_BAR_COUNT = 24;
  const DEFAULT_UI_PREF_KEY = 'lvpc_ui_prefs_v1'; // ONLY stores theme & lang, NEVER API keys.

  const LLM_PRESETS = [
    {
      id: 'gemma4_e2b',
      labelZh: 'Gemma 4 E2B (本机极速)',
      labelEn: 'Gemma 4 E2B (Local Fast)',
      baseUrl: 'http://127.0.0.1:11434/v1',
      model: 'gemma4:e2b',
      local: true,
      badge: 'E2B',
    },
    {
      id: 'gemma4_e4b',
      labelZh: 'Gemma 4 E4B (本机高质)',
      labelEn: 'Gemma 4 E4B (Local HQ)',
      baseUrl: 'http://127.0.0.1:11434/v1',
      model: 'gemma4:e4b',
      local: true,
      badge: 'E4B',
    },
    {
      id: 'llama_cpp_gemma4',
      labelZh: 'llama.cpp Gemma 4',
      labelEn: 'llama.cpp Gemma 4',
      baseUrl: 'http://127.0.0.1:8080/v1',
      model: 'gemma-4-e2b-it',
      local: true,
      badge: 'GGUF',
    },
    {
      id: 'deepseek',
      labelZh: 'DeepSeek',
      labelEn: 'DeepSeek',
      baseUrl: 'https://api.deepseek.com/v1',
      model: 'deepseek-chat',
      local: false,
    },
    {
      id: 'qwen',
      labelZh: 'Qwen 通义千问',
      labelEn: 'Qwen (DashScope)',
      baseUrl: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
      model: 'qwen-plus',
      local: false,
    },
    {
      id: 'gemini',
      labelZh: 'Gemini',
      labelEn: 'Gemini',
      baseUrl: 'https://generativelanguage.googleapis.com/v1beta/openai',
      model: 'gemini-2.5-flash',
      local: false,
    },
    {
      id: 'glm',
      labelZh: 'GLM 智谱',
      labelEn: 'Zhipu GLM',
      baseUrl: 'https://open.bigmodel.cn/api/paas/v4',
      model: 'glm-4-flash',
      local: false,
    },
    {
      id: 'siliconflow',
      labelZh: 'SiliconFlow 硅基流动',
      labelEn: 'SiliconFlow',
      baseUrl: 'https://api.siliconflow.cn/v1',
      model: 'Qwen/Qwen2.5-7B-Instruct',
      local: false,
    },
    {
      id: 'modelscope',
      labelZh: 'ModelScope 魔搭',
      labelEn: 'ModelScope',
      baseUrl: 'https://api-inference.modelscope.cn/v1',
      model: 'Qwen/Qwen2.5-7B-Instruct',
      local: false,
    },
    {
      id: 'kimi',
      labelZh: 'Kimi 月之暗面',
      labelEn: 'Kimi (Moonshot)',
      baseUrl: 'https://api.moonshot.cn/v1',
      model: 'moonshot-v1-8k',
      local: false,
    },
  ];

  const ASR_MODELS_META = [
    {
      id: 'paraformer_streaming',
      name: 'Paraformer 精简流式 (INT8)',
      descZh: '原生边说边出字（~100ms 延迟），纯 CPU 通用无需显卡，简易模式默认流式档',
      descEn: 'Native real-time streaming zh-en ASR (~100ms latency), runs on any CPU without GPU',
      sizeHint: '~226 MB',
      langs: 'ZH / EN',
      shaHint: '81a70226…90e9a',
    },
    {
      id: 'qwen3_17b_vulkan',
      name: 'Qwen3-ASR 1.7B (Vulkan 核显极速)',
      descZh: '调用 Radeon 680M 等核显/独显 Vulkan 加速，5.6s 语音仅 ~651ms（比 FP32 快 11.8 倍，精度对齐原版零复读）',
      descEn: 'GPU-accelerated Qwen3-ASR 1.7B Q8_0 via Vulkan (~651ms for 5.6s audio on Radeon 680M, ~11.8x faster)',
      sizeHint: '~2.4 GB',
      langs: 'ZH / EN / YUE / JA / KO',
      shaHint: 'gguf-vulkan',
    },
    {
      id: 'qwen3_17b_int8',
      name: 'Qwen3-ASR 1.7B (Q8 零复读)',
      descZh: 'MatMulNBits 分块量化，精度对齐原版且修复复读/漏头，5.6s 语音 ~3.0s（比 FP32 快 2.6 倍）',
      descEn: 'MatMulNBits 8-bit decoder matching FP32 accuracy with 0 repetition (~3.0s for 5.6s audio)',
      sizeHint: '~2.3 GB',
      langs: 'ZH / EN / YUE / JA / KO',
      shaHint: 'onnx-int8',
    },
    {
      id: 'qwen3_17b',
      name: 'Qwen3-ASR 1.7B (本机原版 FP32)',
      descZh: '复用 D:\\软件\\llama-cpp 1.7B 原版权重，准确率最高但纯 CPU 较慢（5.6s 语音 ~7.7s）',
      descEn: 'Local D:\\软件\\llama-cpp 1.7B FP32 safetensors (highest accuracy, ~7.7s on CPU)',
      sizeHint: '~3.9 GB',
      langs: 'ZH / EN / YUE / JA / KO',
      shaHint: 'local-safetensors',
    },
    {
      id: 'sensevoice',
      name: 'SenseVoice Small (INT8)',
      descZh: '多语种（中/英/日/韩/粤）极速识别，自带标点与情感清理',
      descEn: 'Ultra-fast multilingual (ZH/EN/JA/KO/YUE) with punctuation',
      sizeHint: '~230 MB',
      langs: 'ZH / EN / JA / KO / YUE',
      shaHint: 'c71f0ce0…2cd51',
    },
    {
      id: 'paraformer',
      name: 'Paraformer ZH (INT8 极速)',
      descZh: '纯中文极速高精度（5.6s 语音仅 ~96ms！搭配 Gemma 4 润色整体 <1s 出字）',
      descEn: 'Ultra-fast Mandarin ASR (~96ms for 5.6s audio; <1s total with Gemma 4)',
      sizeHint: '~225 MB',
      langs: 'ZH / EN',
      shaHint: '90bc0303…84c',
    },
    {
      id: 'firered',
      name: 'FireRed ASR2 CTC (INT8)',
      descZh: '中英混合与专有名词识别表现突出，支持方言口音',
      descEn: 'Strong mixed Chinese-English & proper noun accuracy',
      sizeHint: '~340 MB',
      langs: 'ZH / EN',
      shaHint: '1da8b737…3274',
    },
    {
      id: 'qwen3',
      name: 'Qwen3-ASR 0.6B (INT8)',
      descZh: '大模型架构离线语音识别，长句语义流畅度高',
      descEn: 'LLM-backed 0.6B offline ASR with strong sentence fluency',
      sizeHint: '~620 MB',
      langs: 'ZH / EN / Multi',
      shaHint: '393f8a14…ee96',
    },
    {
      id: 'firered2_llm_8b',
      name: 'FireRedASR2-LLM 8B (RTX 5090 旗舰)',
      descZh: '2026 中文/方言/中英混合工业级天花板，需 16–20 GB 显存（RTX 5090 32GB + PyTorch/vLLM 外部服务对接）',
      descEn: '2026 Mandarin/dialect/code-switching SOTA (~16–20 GB VRAM, RTX 5090 via PyTorch/vLLM)',
      sizeHint: '~16.8 GB',
      langs: 'ZH / EN / Dialect',
      shaHint: 'cuda-vllm',
      externalTier: true,
    },
    {
      id: 'whisper_large_v3_turbo',
      name: 'Whisper Large v3 Turbo (CUDA)',
      descZh: 'OpenAI 99 语种通用基线，需 6–10 GB 显存（RTX 5090 / 4090 via faster-whisper CUDA 服务）',
      descEn: 'OpenAI 99-language baseline (~6–10 GB VRAM, CUDA via faster-whisper)',
      sizeHint: '~1.6 GB',
      langs: '99 Languages',
      shaHint: 'cuda-ct2',
      externalTier: true,
    },
  ];

  const HOTKEY_LABELS = {
    right_alt: 'Right Alt',
    f9: 'F9',
    'ctrl+shift+space': 'Ctrl + Shift + Space',
  };

  // ==================== I18N DICTIONARY ====================
  const I18N = {
    'zh-CN': {
      'brand.tag': 'Liquid Prism',
      'brand.sub': '本地离线语音识别 · Gemma 4 智能润色',
      'header.theme': '切换明暗主题',
      'ws.connecting': '连接中',
      'ws.live': '已连接',
      'ws.offline': '重连中',
      'tabs.console': '语音',
      'tabs.models': '本地模型',
      'tabs.api': 'API 接口',
      'tabs.settings': '设置',
      'api.title': '云端 / 外部 API 接口目录',
      'api.sub': '仅管理外部 OpenAI 兼容 API（本地 Gemma 4 润色模型请前往「本地模型」页管理）',
      'mode.simple': '简易模式',
      'mode.pro': '专业模式',
      'simple.streamTitle': '精简流式',
      'simple.streamDesc': '边说边直接打入当前光标对话框，停顿 1.8s 自动结束，无需显卡。',
      'simple.accTitle': '精确模式',
      'simple.accDesc': 'Vulkan 加速高精度识别，停顿 1.8s 自动粘贴，适合专业术语与长句。',
      'settings.autoVad': '自动静音断句（停顿自动结束）',
      'settings.autoVadDesc': '默认关闭以避免说话停顿误截断；开启后停顿指定时长自动停止并粘贴',
      'settings.vadContinuous': '连续分句听写',
      'settings.vadContinuousDesc': '每说完一句自动上屏后继续聆听下一句（再按快捷键退出）',
      'settings.vadSilence': '停顿判定时长 (ms)',
      'settings.vadSilenceDesc': '范围 500–4000，默认 1800ms',
      'settings.vadThreshold': '静音检测灵敏度阈值',
      'settings.vadThresholdDesc': '范围 0.003–0.12，默认 0.008（环境吵可调高，麦小声可调低）',
      'privacy.strict.short': '纯本机',
      'privacy.lan.short': '局域网',
      'privacy.custom.short': 'API',
      'privacy.strict.desc': '仅放行回环地址（127.0.0.1 / localhost / ::1），可安全调用本地 Gemma 4 / Ollama，彻底阻断局域网、CGNAT 与公网。',
      'privacy.lan.desc': '放行回环地址及 RFC1918 内网（10.x / 172.16-31.x / 192.168.x），阻断公网及 100.64.0.0/10 CGNAT。',
      'privacy.custom.desc': '允许回环/内网及公网外部 API，公网强制 HTTPS 并阻断 HTTPS→HTTP 降级重定向。',
      'orb.idle': '就绪 · 轻按快捷键或点击开始',
      'orb.listening': '正在聆听…',
      'orb.processing': '正在识别与润色…',
      'orb.canceling': '正在取消…',
      'console.startRecord': '开始录音',
      'console.stopRecord': '停止识别',
      'console.holdRecord': '按住说话',
      'console.releaseStop': '松开识别',
      'console.cancel': '取消',
      'console.autoPaste': '自动粘贴',
      'console.autoVad': '停顿自动结束',
      'console.continuous': '连续通话',
      'console.polishMode': '润色模式',
      'polish.RAW': '原文直出',
      'polish.CLEAN': '口语精简',
      'polish.FORMAL': '书面正式',
      'polish.TRANSLATE_EN': '译为英文',
      'polish.CUSTOM': '自定义指令',
      'sandbox.title': '识别与润色沙盒',
      'sandbox.sub': '实时对比原始 ASR 转写与 LLM 润色结果',
      'sandbox.asrMs': 'ASR 耗时',
      'sandbox.polishMs': '润色耗时',
      'sandbox.scope': '出口范围',
      'sandbox.final': '最终润色文本',
      'sandbox.raw': '原始 ASR 转写',
      'sandbox.emptyFinal': '识别完成后的润色文本将显示在这里…',
      'sandbox.emptyRaw': '原始离线 ASR 转写将显示在这里…',
      'sandbox.tip1': '纯本机模式下仍可使用 127.0.0.1 的 Ollama / Gemma 4 润色，音频与文本永不离开本机。',
      'sandbox.tip2': '可在任意输入框按下全局热键进行语音输入，停止后自动粘贴并恢复原剪贴板。',
      'common.copy': '复制结果',
      'common.copyRaw': '复制原文',
      'common.copyShort': '复制',
      'common.copied': '已复制到剪贴板',
      'common.copyFail': '复制失败，请手动选中',
      'common.refresh': '刷新',
      'common.save': '保存配置',
      'common.saved': '配置已保存',
      'gemma.title': 'Gemma 4 本地智能润色',
      'gemma.recommended': '推荐',
      'gemma.sub': '支持 Ollama / llama.cpp 本机私有推理及多家 OpenAI 兼容服务商',
      'gemma.checking': '检测 Ollama 中...',
      'gemma.ready': 'Ollama + Gemma 4 就绪',
      'gemma.runningNoGemma': 'Ollama 运行中 · 未拉取 Gemma 4',
      'gemma.installedStopped': '已安装 Ollama · 服务未启动',
      'gemma.notInstalled': '未检测到 Ollama',
      'gemma.enable': '启用润色',
      'gemma.setupTitle': '桌面组件与 Gemma 4 下载管理',
      'gemma.notReady': '未检测到就绪模型',
      'gemma.readyBadge': '已就绪',
      'comp.ollamaTitle': 'Ollama 推理引擎',
      'comp.e2bTitle': 'Gemma 4 E2B（推荐极速 · 4.6 GB）',
      'comp.e4bTitle': 'Gemma 4 E4B（高质推荐 · 32 GB 内存适用）',
      'comp.install': '一键安装',
      'comp.start': '启动服务',
      'gemma.presets': '服务商与模型预设',
      'gemma.baseUrl': 'Base URL 接口地址',
      'gemma.model': '模型名称',
      'gemma.apiKey': 'API Key（本地 Ollama 可留空，仅 DPAPI 加密存储）',
      'gemma.apiKeyPlaceholder': '输入新密钥以更新（留空则保留现有密钥）',
      'gemma.keyStored': '已加密保存：',
      'gemma.keyNone': '未配置密钥',
      'gemma.clearKey': '清除密钥',
      'gemma.keyCleared': '已清除已保存密钥',
      'gemma.customPrompt': '自定义润色指令（CUSTOM 模式生效）',
      'gemma.customPromptPlaceholder': '例如：保持技术术语不变，整理成简洁要点列表…',
      'gemma.testBtn': '连接与 tok/s 测速',
      'gemma.testing': '测速中…',
      'bench.latency': '耗时',
      'bench.speed': '推理速度',
      'bench.input': '测试输入',
      'bench.output': '模型输出',
      'asr.title': '离线语音识别模型（sherpa-onnx）',
      'asr.sub': '全本地推理，下载支持国内魔搭与海外 GitHub 双源切换及 SHA-256 完整性校验',
      'asr.active': '当前使用',
      'asr.ready': '已就绪',
      'asr.cached': '复用本机缓存',
      'asr.missing': '未下载',
      'asr.downloading': '下载中',
      'asr.shaVerified': 'SHA-256 已校验',
      'asr.shaExpected': 'SHA-256 校验',
      'asr.mirrorMS': '国内魔搭源',
      'asr.mirrorGH': '海外 GitHub',
      'asr.download': '下载模型',
      'asr.redownload': '重新下载',
      'asr.setActive': '设为默认',
      'asr.delete': '删除',
      'asr.deleteConfirm': '再点确认删除',
      'settings.title': '交互与快捷键设置',
      'settings.sub': '调整全局语音热键、触发方式与柔光和弦提示音',
      'settings.hotkey': '全局热键',
      'settings.hotkeyDesc': '在任意窗口触发语音识别输入',
      'settings.captureMode': '触发模式',
      'settings.captureModeDesc': '按住说话松开识别，或轻按切换开始/停止',
      'settings.hold': '按住说话',
      'settings.toggle': '点击切换',
      'settings.soundCues': '天鹅绒和弦提示音',
      'settings.soundCuesDesc': '开始 / 停止 / 取消时播放温暖低频和弦',
      'settings.autoPaste': '自动粘贴至当前窗口',
      'settings.autoPasteDesc': '通过 SendInput 粘贴并自动恢复原剪贴板内容',
      'settings.vulkan': 'Vulkan 核显/显卡加速',
      'settings.vulkanDesc': '启用 AMD 680M 等核显/独显加速语音识别与 Gemma 4 润色',
      'settings.arabicDigits': '强制阿拉伯数字',
      'settings.arabicDigitsDesc': '自动将五零九零、一点七B、百分之五十九等转为 5090、1.7B、59%',
      'settings.hotwords': '常用热词与 2026 词库',
      'settings.hotwordsReset': '恢复默认',
      'settings.hotwordsDesc': '同时注入 Qwen3-ASR 识别上下文与 Gemma 4 润色纠错（逗号分隔，实时生效）',
      'packs.title': '词库包 / 插件管理',
      'packs.template': '下载模板',
      'packs.upload': '上传词库包 (.json / .txt)',
      'packs.desc': '类似软路由插件上传，支持导入纯数据 .json / .txt 词库包，免重启实时生效。',
      'packs.builtin': '内置',
      'packs.wordsUnit': '词',
      'packs.export': '导出',
      'packs.delete': '删除',
      'packs.imported': '词库包已导入并生效',
      'packs.deleted': '词库包已删除',
      'privacyCard.title': '三档隐私防火墙 & 加密存储',
      'privacyCard.sub': '所有出站请求与本地密钥均受强策略保护',
      'privacyCard.dpapi': 'API Key 与本地转写历史均通过 Windows DPAPI 加密落盘，前端永不保存明文密钥。',
      'history.title': '加密本地历史记录',
      'history.clear': '清空历史',
      'history.clearConfirm': '确认清空？',
      'history.empty': '暂无本地转写记录',
      'toast.privacyUpdated': '隐私防火墙已切换为：',
      'toast.downloadStarted': '已开始下载模型：',
      'toast.deleted': '已删除模型：',
      'toast.historyCleared': '本地历史已清空',
      'toast.errorPrefix': '操作失败：',
      'advisor.defaultHead': '本机硬件分析：AMD Ryzen 7 7735H · 27.7 GB RAM · Radeon 680M (4 GB)',
      'advisor.defaultDesc': '日常极速润色推荐 gemma4:e2b；大内存追求更高质量推荐 gemma4:e4b。',
    },
    en: {
      'brand.tag': 'Liquid Prism',
      'brand.sub': 'Offline Speech Recognition · Gemma 4 Polish',
      'header.theme': 'Toggle Light/Dark theme',
      'ws.connecting': 'Connecting',
      'ws.live': 'Live',
      'ws.offline': 'Reconnecting',
      'tabs.console': 'Voice',
      'tabs.models': 'Models',
      'tabs.api': 'API',
      'tabs.settings': 'Settings',
      'api.title': 'Cloud / External API Providers',
      'api.sub': 'Manage external OpenAI-compatible APIs only (local Gemma 4 models live under Models).',
      'privacy.strict.short': 'Local',
      'privacy.lan.short': 'LAN',
      'privacy.custom.short': 'API',
      'privacy.strict.desc': 'Loopback only (127.0.0.1 / localhost / ::1). Local Gemma 4 / Ollama stays allowed; LAN, CGNAT & public are blocked.',
      'privacy.lan.desc': 'Allows loopback and RFC1918 LAN (10.x / 172.16-31.x / 192.168.x); blocks public internet and 100.64.0.0/10 CGNAT.',
      'privacy.custom.desc': 'Allows loopback, LAN, and external HTTPS APIs. Downgrade redirects (HTTPS→HTTP) are blocked.',
      'orb.idle': 'Ready · Tap hotkey or click to start',
      'orb.listening': 'Listening…',
      'orb.processing': 'Transcribing & polishing…',
      'orb.canceling': 'Canceling…',
      'console.startRecord': 'Start Recording',
      'console.stopRecord': 'Stop & Decode',
      'console.holdRecord': 'Hold to Talk',
      'console.releaseStop': 'Release to Stop',
      'console.cancel': 'Cancel',
      'console.autoPaste': 'Auto-paste',
      'console.autoVad': 'Auto-stop on Pause',
      'console.continuous': 'Continuous Call',
      'console.polishMode': 'Polish Mode',
      'polish.RAW': 'Raw',
      'polish.CLEAN': 'Clean',
      'polish.FORMAL': 'Formal',
      'polish.TRANSLATE_EN': 'Translate EN',
      'polish.CUSTOM': 'Custom',
      'sandbox.title': 'Result Sandbox',
      'sandbox.sub': 'Compare Raw ASR transcript vs polished output in real time',
      'sandbox.asrMs': 'ASR Latency',
      'sandbox.polishMs': 'Polish Latency',
      'sandbox.scope': 'Endpoint Scope',
      'sandbox.final': 'Final Polished Text',
      'sandbox.raw': 'Raw ASR Text',
      'sandbox.emptyFinal': 'Polished transcript will appear here…',
      'sandbox.emptyRaw': 'Raw offline ASR transcript will appear here…',
      'sandbox.tip1': 'In Strict Local mode, Ollama / Gemma 4 on 127.0.0.1 still works while zero data leaves your PC.',
      'sandbox.tip2': 'Press the global hotkey in any app; text is pasted safely and your previous clipboard is restored.',
      'common.copy': 'Copy Final',
      'common.copyRaw': 'Copy Raw',
      'common.copyShort': 'Copy',
      'common.copied': 'Copied to clipboard',
      'common.copyFail': 'Copy failed, please copy manually',
      'common.refresh': 'Refresh',
      'common.save': 'Save Config',
      'common.saved': 'Saved',
      'gemma.title': 'Gemma 4 Local Polish',
      'gemma.recommended': 'Recommended',
      'gemma.sub': 'Run locally via Ollama / llama.cpp or connect any OpenAI-compatible API',
      'gemma.checking': 'Checking Ollama...',
      'gemma.ready': 'Ollama + Gemma 4 Ready',
      'gemma.runningNoGemma': 'Ollama Running · Pull Gemma 4',
      'gemma.installedStopped': 'Ollama Installed · Not Running',
      'gemma.notInstalled': 'Ollama Not Detected',
      'gemma.enable': 'Enable Polish',
      'gemma.setupTitle': 'Desktop Components & Gemma 4 Downloads',
      'gemma.notReady': 'Setup Needed',
      'gemma.readyBadge': 'Ready',
      'comp.ollamaTitle': 'Ollama Runtime',
      'comp.e2bTitle': 'Gemma 4 E2B (Fast · 4.6 GB)',
      'comp.e4bTitle': 'Gemma 4 E4B (Quality · 32 GB RAM)',
      'comp.install': 'Install',
      'comp.start': 'Start',
      'gemma.presets': 'Provider & Model Presets',
      'gemma.baseUrl': 'Base URL',
      'gemma.model': 'Model Name',
      'gemma.apiKey': 'API Key (optional for Ollama, DPAPI encrypted at rest)',
      'gemma.apiKeyPlaceholder': 'Enter new key to update (blank keeps current)',
      'gemma.keyStored': 'Encrypted key: ',
      'gemma.keyNone': 'No key stored',
      'gemma.clearKey': 'Clear Key',
      'gemma.keyCleared': 'Stored key cleared',
      'gemma.customPrompt': 'Custom Polish Prompt (CUSTOM mode)',
      'gemma.customPromptPlaceholder': 'e.g. Keep technical terms intact and format as concise bullet points…',
      'gemma.testBtn': 'Test Connection & tok/s',
      'gemma.testing': 'Benchmarking…',
      'bench.latency': 'Latency',
      'bench.speed': 'Throughput',
      'bench.input': 'Sample Input',
      'bench.output': 'Sample Output',
      'asr.title': 'Offline ASR Models (sherpa-onnx)',
      'asr.sub': 'Fully local inference with dual ModelScope / GitHub mirrors & SHA-256 verification',
      'asr.active': 'Active',
      'asr.ready': 'Ready',
      'asr.cached': 'Local Cache',
      'asr.missing': 'Not Downloaded',
      'asr.downloading': 'Downloading',
      'asr.shaVerified': 'SHA-256 Verified',
      'asr.shaExpected': 'SHA-256 Check',
      'asr.mirrorMS': '国内魔搭源',
      'asr.mirrorGH': '海外 GitHub',
      'asr.download': 'Download',
      'asr.redownload': 'Re-download',
      'asr.setActive': 'Set Active',
      'asr.delete': 'Delete',
      'asr.deleteConfirm': 'Confirm Delete',
      'settings.title': 'Input & Hotkey Settings',
      'settings.sub': 'Configure global shortcut, capture mode, and velvet pad audio cues',
      'settings.hotkey': 'Global Hotkey',
      'settings.hotkeyDesc': 'Trigger voice input inside any window',
      'settings.captureMode': 'Capture Mode',
      'settings.captureModeDesc': 'Hold key to speak, or tap once to toggle start/stop',
      'settings.hold': 'Hold to Talk',
      'settings.toggle': 'Click Toggle',
      'settings.soundCues': 'Velvet Pad Sound Cues',
      'settings.soundCuesDesc': 'Warm low-mid chords on start / stop / cancel',
      'settings.autoPaste': 'Auto-paste into Active Window',
      'settings.autoPasteDesc': 'Pastes via SendInput and restores prior clipboard',
      'settings.vulkan': 'Vulkan GPU / iGPU Acceleration',
      'settings.vulkanDesc': 'Accelerate Qwen3-ASR 1.7B & Gemma 4 on Radeon 680M / discrete GPUs',
      'settings.arabicDigits': 'Force Arabic Numerals',
      'settings.arabicDigitsDesc': 'Convert spoken Chinese numbers (e.g. 五零九零, 百分之五十九) to 5090, 59%',
      'mode.simple': 'Simple',
      'mode.pro': 'Pro',
      'simple.streamTitle': 'Fast Streaming',
      'simple.streamDesc': 'Types live directly at your cursor and auto-stops after a 1.8s pause.',
      'simple.accTitle': 'Accurate',
      'simple.accDesc': 'High-accuracy Vulkan model with 1.8s auto-stop & paste for long/technical speech.',
      'settings.autoVad': 'Auto Silence Endpoint (VAD)',
      'settings.autoVadDesc': 'Off by default to prevent mid-sentence cutoffs. Enable to stop & paste after a pause',
      'settings.vadContinuous': 'Continuous Dictation',
      'settings.vadContinuousDesc': 'Keep listening for the next sentence after each auto-paste',
      'settings.vadSilence': 'Pause Duration (ms)',
      'settings.vadSilenceDesc': 'Range 500–4000, default 1800ms',
      'settings.vadThreshold': 'Silence RMS Threshold',
      'settings.vadThresholdDesc': 'Range 0.003–0.12, default 0.008 (raise in noisy rooms, lower for quiet mics)',
      'settings.hotwords': '2026 Hotwords & Domain Vocabulary',
      'settings.hotwordsReset': 'Reset Defaults',
      'settings.hotwordsDesc': 'Injected into both Qwen3-ASR context and Gemma 4 homophone correction (comma-separated)',
      'packs.title': 'Hotword Packs / Plugins',
      'packs.template': 'Template',
      'packs.upload': 'Upload Pack (.json / .txt)',
      'packs.desc': 'Router-style pure-data .json / .txt vocabulary packs. Hot-reloads with zero restart.',
      'packs.builtin': 'Built-in',
      'packs.wordsUnit': 'words',
      'packs.export': 'Export',
      'packs.delete': 'Delete',
      'packs.imported': 'Hotword pack imported & active',
      'packs.deleted': 'Hotword pack deleted',
      'privacyCard.title': '3-Tier Privacy Firewall & DPAPI',
      'privacyCard.sub': 'Strict egress policy and encrypted local storage',
      'privacyCard.dpapi': 'API keys and local history are encrypted with Windows DPAPI. Plaintext keys are never kept in the UI.',
      'history.title': 'Encrypted Local History',
      'history.clear': 'Clear History',
      'history.clearConfirm': 'Confirm Clear?',
      'history.empty': 'No transcription history yet',
      'toast.privacyUpdated': 'Privacy mode switched to: ',
      'toast.downloadStarted': 'Download started: ',
      'toast.deleted': 'Deleted model: ',
      'toast.historyCleared': 'Local history cleared',
      'toast.errorPrefix': 'Error: ',
      'advisor.defaultHead': 'Detected PC: AMD Ryzen 7 7735H · 27.7 GB RAM · Radeon 680M (4 GB)',
      'advisor.defaultDesc': 'Recommended: gemma4:e2b for ultra-fast local polish, or gemma4:e4b for higher quality with 32GB RAM.',
    },
  };

  // ==================== APP STATE ====================
  const state = {
    lang: 'zh-CN',
    theme: 'dark',
    activeTab: 'console',
    recordingState: 'idle', // idle | listening | processing | canceling
    config: {
      privacy_mode: 'STRICT_LOCAL',
      hotkey: 'right_alt',
      capture_mode: 'hold',
      sound_cues: true,
      auto_paste: true,
      use_vulkan: true,
      force_arabic_digits: true,
      ui_mode: 'simple',
      auto_vad: false,
      vad_silence_ms: 1800,
      vad_threshold: 0.008,
      vad_continuous: false,
      hotwords: '',
      polish_mode: 'CLEAN',
      asr_model: 'sensevoice',
      llm_enabled: true,
      llm_preset: 'gemma4_e2b',
      llm_base_url: 'http://127.0.0.1:11434/v1',
      llm_model: 'gemma4:e2b',
      llm_custom_prompt: '',
    },
    hardware: null,
    modelsStatus: {},
    ollamaStatus: null,
    history: [],
    apiKeyMasks: {},
    selectedMirrors: {
      sensevoice: 'modelscope',
      paraformer: 'modelscope',
      firered: 'modelscope',
      qwen3: 'modelscope',
    },
    modelProgress: {}, // { model_type: { percent, message } }
    deleteConfirmModel: null,
    clearHistoryArmed: false,
    lastTranscript: { raw: '', final: '', asrMs: null, polishMs: null, scope: 'LOCAL', warning: '' },
    audio: { level: 0, low: 0, mid: 0, high: 0 },
    ws: null,
    wsRetryTimer: null,
    wsRetryDelay: 800,
    llmFormDirty: false,
    isPointerHolding: false,
  };

  // ==================== HELPERS ====================
  const $ = (id) => document.getElementById(id);

  function t(key) {
    return (I18N[state.lang] && I18N[state.lang][key]) || I18N['zh-CN'][key] || key;
  }

  function loadUiPrefs() {
    try {
      const raw = localStorage.getItem(DEFAULT_UI_PREF_KEY);
      if (!raw) return;
      const parsed = JSON.parse(raw);
      if (parsed.theme === 'dark' || parsed.theme === 'light') state.theme = parsed.theme;
      if (parsed.lang === 'zh-CN' || parsed.lang === 'en') state.lang = parsed.lang;
    } catch (_) {
      // Ignore storage errors in private/restricted webviews
    }
  }

  function saveUiPrefs() {
    try {
      localStorage.setItem(DEFAULT_UI_PREF_KEY, JSON.stringify({ theme: state.theme, lang: state.lang }));
    } catch (_) {
      // Ignore
    }
  }

  function escapeHtml(str) {
    return String(str ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function showToast(msg, kind = 'ok', durationMs = 2800) {
    const container = $('toastContainer');
    if (!container) return;
    const el = document.createElement('div');
    el.className = `toast ${kind}`;
    el.textContent = msg;
    container.appendChild(el);
    setTimeout(() => {
      el.style.opacity = '0';
      el.style.transform = 'translateY(8px)';
      el.style.transition = 'all 180ms ease';
      setTimeout(() => el.remove(), 200);
    }, durationMs);
  }

  async function copyText(text) {
    if (!text) return false;
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
        showToast(t('common.copied'), 'ok', 1800);
        return true;
      }
    } catch (_) {
      // Fallback below
    }
    try {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand('copy');
      ta.remove();
      showToast(ok ? t('common.copied') : t('common.copyFail'), ok ? 'ok' : 'warn', 1800);
      return ok;
    } catch (_) {
      showToast(t('common.copyFail'), 'err', 2200);
      return false;
    }
  }

  async function apiFetch(path, options = {}) {
    const init = {
      headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
      ...options,
    };
    const res = await fetch(path, init);
    let data = null;
    const text = await res.text();
    if (text) {
      try {
        data = JSON.parse(text);
      } catch (_) {
        data = { raw: text };
      }
    }
    if (!res.ok) {
      const detail = (data && (data.detail || data.error || data.message)) || `HTTP ${res.status}`;
      const err = new Error(typeof detail === 'string' ? detail : JSON.stringify(detail));
      err.status = res.status;
      err.data = data;
      throw err;
    }
    return data;
  }

  function pick(obj, keys, fallback) {
    if (!obj || typeof obj !== 'object') return fallback;
    for (const k of keys) {
      if (obj[k] !== undefined && obj[k] !== null && obj[k] !== '') return obj[k];
    }
    return fallback;
  }

  function normalizeConfig(raw) {
    if (!raw || typeof raw !== 'object') return;
    const c = state.config;
    c.privacy_mode = String(pick(raw, ['privacy_mode', 'privacyMode'], c.privacy_mode)).toUpperCase();
    c.hotkey = String(pick(raw, ['hotkey', 'global_hotkey'], c.hotkey)).toLowerCase();
    c.capture_mode = String(pick(raw, ['capture_mode', 'captureMode', 'trigger_mode'], c.capture_mode)).toLowerCase();
    if (raw.sound_cues !== undefined) c.sound_cues = Boolean(raw.sound_cues);
    else if (raw.play_cues !== undefined) c.sound_cues = Boolean(raw.play_cues);
    else if (raw.audio_cues !== undefined) c.sound_cues = Boolean(raw.audio_cues);

    if (raw.auto_paste !== undefined) c.auto_paste = Boolean(raw.auto_paste);
    else if (raw.autoPaste !== undefined) c.auto_paste = Boolean(raw.autoPaste);
    if (raw.use_vulkan !== undefined) c.use_vulkan = Boolean(raw.use_vulkan);
    if (raw.force_arabic_digits !== undefined) c.force_arabic_digits = Boolean(raw.force_arabic_digits);
    if (raw.ui_mode === 'simple' || raw.ui_mode === 'pro') c.ui_mode = raw.ui_mode;
    if (raw.auto_vad !== undefined) c.auto_vad = Boolean(raw.auto_vad);
    if (raw.vad_continuous !== undefined) c.vad_continuous = Boolean(raw.vad_continuous);
    if (raw.vad_silence_ms !== undefined) c.vad_silence_ms = Number(raw.vad_silence_ms) || 750;
    if (raw.vad_threshold !== undefined) c.vad_threshold = Number(raw.vad_threshold) || 0.015;
    if (raw.hotwords !== undefined) c.hotwords = String(raw.hotwords || '');

    c.polish_mode = String(pick(raw, ['polish_mode', 'polishMode', 'llm_polish_mode'], c.polish_mode)).toUpperCase();
    c.asr_model = String(pick(raw, ['asr_model', 'active_model', 'active_asr_model', 'model_type'], c.asr_model)).toLowerCase();

    if (raw.llm_enabled !== undefined) c.llm_enabled = Boolean(raw.llm_enabled);
    else if (raw.enable_polish !== undefined) c.llm_enabled = Boolean(raw.enable_polish);
    else if (raw.polish_enabled !== undefined) c.llm_enabled = Boolean(raw.polish_enabled);

    c.llm_preset = String(pick(raw, ['llm_preset', 'llm_provider', 'provider'], c.llm_preset));
    c.llm_base_url = String(pick(raw, ['llm_base_url', 'base_url'], c.llm_base_url));
    c.llm_model = String(pick(raw, ['llm_model', 'model'], c.llm_model));
    c.llm_custom_prompt = String(pick(raw, ['llm_custom_prompt', 'custom_prompt'], c.llm_custom_prompt));
  }

  function normalizeRecordingState(rawState) {
    const s = String(rawState || 'idle').toLowerCase();
    if (s.includes('listen') || s.includes('record')) return 'listening';
    if (s.includes('cancel')) return 'canceling';
    if (s.includes('process') || s.includes('decod') || s.includes('polish') || s.includes('transcrib')) return 'processing';
    return 'idle';
  }

  function scopeBadgeClass(scope) {
    const u = String(scope || '').toUpperCase();
    if (u.includes('LOCAL') || u.includes('LOOPBACK')) return 'badge-emerald';
    if (u.includes('LAN') || u.includes('PRIVATE')) return 'badge-cyan';
    if (u.includes('EXT') || u.includes('PUB') || u.includes('CUSTOM') || u.includes('API')) return 'badge-amber';
    return 'badge-muted';
  }

  function formatTime(ts) {
    if (!ts) return '—';
    const d = typeof ts === 'number' ? new Date(ts < 1e12 ? ts * 1000 : ts) : new Date(ts);
    if (Number.isNaN(d.getTime())) return String(ts);
    return d.toLocaleTimeString(state.lang, { hour12: false, hour: '2-digit', minute: '2-digit', second: '2-digit' });
  }

  function getApiKeyMaskText() {
    const m = state.apiKeyMasks;
    if (!m) return '';
    if (typeof m === 'string') return m;
    if (typeof m === 'object') {
      const presetKey = state.config.llm_preset;
      return (presetKey && m[presetKey]) || m.llm || m.llm_api_key || m.api_key || '';
    }
    return '';
  }

  // ==================== THEME & I18N ====================
  function applyTheme() {
    document.documentElement.setAttribute('data-theme', state.theme);
  }

  function applyI18n() {
    document.documentElement.lang = state.lang;
    $('langLabel').textContent = state.lang === 'zh-CN' ? 'EN' : '中文';

    document.querySelectorAll('[data-i18n]').forEach((el) => {
      el.textContent = t(el.getAttribute('data-i18n'));
    });
    document.querySelectorAll('[data-i18n-placeholder]').forEach((el) => {
      el.setAttribute('placeholder', t(el.getAttribute('data-i18n-placeholder')));
    });
    document.querySelectorAll('[data-i18n-title]').forEach((el) => {
      el.setAttribute('title', t(el.getAttribute('data-i18n-title')));
    });

    $('finalTextOutput').setAttribute('data-placeholder', t('sandbox.emptyFinal'));
    $('rawTextOutput').setAttribute('data-placeholder', t('sandbox.emptyRaw'));

    renderAll();
  }

  // ==================== LIQUID PRISM ORB (60FPS CANVAS) ====================
  const orb = {
    canvas: null,
    ctx: null,
    width: 268,
    height: 268,
    phase: 0,
    glowDeg: 0,
    smoothLevel: 0,
    smoothLow: 0,
    smoothMid: 0,
    smoothHigh: 0,
    listeningBlend: 0,
    recBlend: 0,
    procBlend: 0,
    lastVisualState: 'idle',
    transitionSpin: 0,
    ripples: [],
    rippleTimer: 0,
    images: { idle: null, recording: null, processing: null },
    imgReady: { idle: false, recording: false, processing: false },
    transFrom: 'idle',
    transTo: 'idle',
    transElapsed: 1.0,
    transDur: 0.92,
    weights: { idle: 1, recording: 0, processing: 0 },
    fromWeights: { idle: 1, recording: 0, processing: 0 },
    targetWeights: { idle: 1, recording: 0, processing: 0 },
    angleRad: 0,
    rotStart: 0,
    rotTarget: 0,
    lastTime: 0,
    rafId: 0,
    reducedMotion: false,
  };

  function drawSoftHaloWave(ctx, cx, cy, centerR, bandHalfWidth, rgb, peakAlpha) {
    if (peakAlpha <= 0.005 || bandHalfWidth <= 0.5) return;
    const innerR = Math.max(0, centerR - bandHalfWidth);
    const outerR = centerR + bandHalfWidth;
    if (outerR <= innerR + 0.5) return;
    const g = ctx.createRadialGradient(cx, cy, innerR, cx, cy, outerR);
    const r = rgb[0], gr = rgb[1], b = rgb[2];
    const a = Math.max(0, Math.min(1, peakAlpha));
    g.addColorStop(0.0, `rgba(${r},${gr},${b},0)`);
    g.addColorStop(0.22, `rgba(${r},${gr},${b},${(a * 0.55).toFixed(3)})`);
    g.addColorStop(0.5, `rgba(${r},${gr},${b},${a.toFixed(3)})`);
    g.addColorStop(0.78, `rgba(${r},${gr},${b},${(a * 0.55).toFixed(3)})`);
    g.addColorStop(1.0, `rgba(${r},${gr},${b},0)`);
    ctx.save();
    ctx.globalCompositeOperation = 'screen';
    ctx.fillStyle = g;
    ctx.beginPath();
    ctx.arc(cx, cy, outerR, 0, TWO_PI);
    ctx.fill();
    ctx.restore();
  }

  function visualArtworkKey(st) {
    if (st === 'listening' || st === 'canceling') return 'recording';
    if (st === 'processing') return 'processing';
    return 'idle';
  }

  function appleEaseInOut(u) {
    const x = Math.max(0, Math.min(1, u));
    const easeSine = 0.5 - 0.5 * Math.cos(Math.PI * x);
    const easeCubic = x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2;
    return 0.5 * easeSine + 0.5 * easeCubic;
  }

  function setupOrbCanvas() {
    orb.canvas = $('prismOrbCanvas');
    if (!orb.canvas) return;
    orb.ctx = orb.canvas.getContext('2d');
    orb.reducedMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    for (const key of ['idle', 'recording', 'processing']) {
      const img = new Image();
      img.onload = () => {
        orb.imgReady[key] = true;
      };
      img.src = `orb_${key}.png?v=6`;
      orb.images[key] = img;
    }
    resizeOrbCanvas();
    window.addEventListener('resize', resizeOrbCanvas);
    orb.lastTime = performance.now();
    orb.rafId = requestAnimationFrame(tickOrb);
  }

  function resizeOrbCanvas() {
    if (!orb.canvas) return;
    const rect = orb.canvas.getBoundingClientRect();
    const size = Math.max(180, Math.round(rect.width || 268));
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    orb.width = size;
    orb.height = size;
    orb.canvas.width = Math.round(size * dpr);
    orb.canvas.height = Math.round(size * dpr);
    orb.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  function smoothEnv(curr, target) {
    const a = target > curr ? 0.45 : 0.14;
    return curr + (target - curr) * a;
  }

  function lerpRgba(c1, c2, t) {
    const k = Math.max(0, Math.min(1, t));
    const r = Math.round(c1[0] + (c2[0] - c1[0]) * k);
    const g = Math.round(c1[1] + (c2[1] - c1[1]) * k);
    const b = Math.round(c1[2] + (c2[2] - c1[2]) * k);
    const a = c1[3] + (c2[3] - c1[3]) * k;
    return `rgba(${r},${g},${b},${a.toFixed(3)})`;
  }

  function drawFourPointSparkle(ctx, cx, cy, size, rotRad, alpha) {
    ctx.save();
    ctx.translate(cx, cy);
    ctx.rotate(rotRad);
    ctx.beginPath();
    const inner = size * 0.24;
    ctx.moveTo(0, -size);
    ctx.quadraticCurveTo(inner * 0.55, -inner * 0.55, size, 0);
    ctx.quadraticCurveTo(inner * 0.55, inner * 0.55, 0, size);
    ctx.quadraticCurveTo(-inner * 0.55, inner * 0.55, -size, 0);
    ctx.quadraticCurveTo(-inner * 0.55, -inner * 0.55, 0, -size);
    ctx.closePath();
    ctx.fillStyle = `rgba(255,255,255,${alpha.toFixed(3)})`;
    ctx.fill();
    ctx.restore();
  }

  function drawOrbFrame(now) {
    const ctx = orb.ctx;
    if (!ctx) return;
    const dt = orb.reducedMotion ? 0.016 : Math.min(0.064, Math.max(0.001, (now - orb.lastTime) / 1000));
    orb.lastTime = now;

    const st = state.recordingState;
    const isLight = state.theme === 'light';

    const targetLvl = st === 'listening' ? state.audio.level : 0;
    const targetLow = st === 'listening' ? state.audio.low : 0;
    const targetMid = st === 'listening' ? state.audio.mid : 0;
    const targetHigh = st === 'listening' ? state.audio.high : 0;

    orb.smoothLevel = smoothEnv(orb.smoothLevel, targetLvl);
    orb.smoothLow = smoothEnv(orb.smoothLow, targetLow);
    orb.smoothMid = smoothEnv(orb.smoothMid, targetMid);
    orb.smoothHigh = smoothEnv(orb.smoothHigh, targetHigh);

    const targetBlend = st === 'listening' ? 1 : 0;
    orb.listeningBlend += (targetBlend - orb.listeningBlend) * Math.min(1, dt * 6.5);

    if (st !== orb.lastVisualState) {
      const prevKey = visualArtworkKey(orb.lastVisualState);
      const nextKey = visualArtworkKey(st);
      orb.lastVisualState = st;
      if (prevKey !== nextKey) {
        // Snapshot current mid-morph weights for zero-flash interruption-proof blending
        orb.fromWeights = { ...orb.weights };
        orb.targetWeights = {
          idle: nextKey === 'idle' ? 1 : 0,
          recording: nextKey === 'recording' ? 1 : 0,
          processing: nextKey === 'processing' ? 1 : 0,
        };
        orb.transFrom = prevKey;
        orb.transTo = nextKey;
        orb.transElapsed = orb.reducedMotion ? orb.transDur : 0;

        // Continuous forward clockwise full turn (never snaps back to 0 deg)
        orb.rotStart = orb.angleRad;
        let nextMultiple = Math.ceil((orb.angleRad + 0.15) / TWO_PI) * TWO_PI;
        if (nextMultiple - orb.angleRad < Math.PI * 1.15) {
          nextMultiple += TWO_PI;
        }
        orb.rotTarget = orb.reducedMotion ? nextMultiple : nextMultiple;
      }
      if (!orb.reducedMotion) {
        orb.transitionSpin = 2.0;
        orb.rippleTimer = 0;
        const rippleColor = st === 'listening'
          ? [255, 56, 86]
          : st === 'processing'
            ? [251, 191, 36]
            : [56, 189, 248];
        orb.ripples.push({ p: 0, color: rippleColor });
        if (orb.ripples.length > 6) orb.ripples.shift();
      }
    }
    if (orb.transElapsed < orb.transDur) {
      orb.transElapsed = Math.min(orb.transDur, orb.transElapsed + dt);
    }
    const transU = orb.transDur > 0 ? Math.min(1, orb.transElapsed / orb.transDur) : 1;
    const isTransitioning = transU < 1 && orb.transFrom !== orb.transTo;
    const transEase = appleEaseInOut(transU);

    // Update continuous 3-weight morph
    orb.weights.idle = orb.fromWeights.idle + (orb.targetWeights.idle - orb.fromWeights.idle) * transEase;
    orb.weights.recording = orb.fromWeights.recording + (orb.targetWeights.recording - orb.fromWeights.recording) * transEase;
    orb.weights.processing = orb.fromWeights.processing + (orb.targetWeights.processing - orb.fromWeights.processing) * transEase;

    // Update continuous forward clockwise angle
    if (isTransitioning && !orb.reducedMotion) {
      orb.angleRad = orb.rotStart + (orb.rotTarget - orb.rotStart) * transEase;
    } else if (!orb.reducedMotion && st === 'processing') {
      orb.angleRad += (TWO_PI / 1.8) * dt;
    } else {
      orb.angleRad = 0;
    }
    if (!orb.reducedMotion && (st === 'listening' || st === 'processing')) {
      orb.rippleTimer += dt;
      if (orb.rippleTimer >= 0.95) {
        orb.rippleTimer -= 0.95;
        const rippleColor = st === 'listening' ? [255, 56, 86] : [251, 191, 36];
        orb.ripples.push({ p: 0, color: rippleColor });
        if (orb.ripples.length > 6) orb.ripples.shift();
      }
    } else {
      orb.rippleTimer = 0;
    }
    if (!orb.reducedMotion && orb.ripples.length > 0) {
      for (let i = orb.ripples.length - 1; i >= 0; i--) {
        orb.ripples[i].p += dt * 0.72;
        if (orb.ripples[i].p >= 1) orb.ripples.splice(i, 1);
      }
    }
    const targetRec = st === 'listening' ? 1 : 0;
    const targetProc = st === 'processing' ? 1 : 0;
    const blendRate = Math.min(1, dt * 2.8);
    orb.recBlend += (targetRec - orb.recBlend) * blendRate;
    orb.procBlend += (targetProc - orb.procBlend) * blendRate;

    if (!orb.reducedMotion) {
      orb.transitionSpin *= Math.exp(-dt * 2.4);
      const radSpeed = (st === 'listening' ? 2.0 + orb.smoothLevel * 2.2 : st === 'processing' ? 3.2 : st === 'canceling' ? 1.5 : 1.1) + orb.transitionSpin;
      orb.phase = (orb.phase + radSpeed * dt) % (TWO_PI * 100);
      const degSpeed = (st === 'listening' ? 86 + orb.smoothLevel * 105 : st === 'processing' ? 180 : st === 'canceling' ? 62 : 40) + orb.transitionSpin * 34;
      orb.glowDeg = (orb.glowDeg + degSpeed * dt) % 360;
    }

    const w = orb.width;
    const h = orb.height;
    const cx = w / 2;
    const cy = h / 2;
    const minDim = Math.min(w, h);
    ctx.clearRect(0, 0, w, h);

    const baseR = minDim * 0.305;
    const idleBreath = 0.022 * Math.sin(orb.phase * 0.9);
    const voiceExpand = orb.listeningBlend * (0.04 + orb.smoothLevel * 0.115);
    const stateAdj = st === 'canceling' ? -0.03 : st === 'processing' ? 0.02 : 0;
    const r = baseR * (1 + idleBreath + voiceExpand + stateAdj);

    // 1. Rich breathing ambient aura behind the halo-inclusive transparent glass sphere
    const glowR = minDim * (0.49 + orb.listeningBlend * (0.02 + orb.smoothLevel * 0.04) + orb.procBlend * 0.02);
    const glow = ctx.createRadialGradient(cx, cy, minDim * 0.16, cx, cy, glowR);
    if (st === 'canceling') {
      glow.addColorStop(0, 'rgba(251,113,133,0.38)');
      glow.addColorStop(0.58, 'rgba(245,158,11,0.14)');
    } else {
      const idleInner = isLight ? [10, 132, 255, 0.24] : [36, 172, 255, 0.42];
      const idleMid = isLight ? [59, 130, 246, 0.09] : [56, 130, 255, 0.16];
      const magInner = isLight ? [236, 59, 154, 0.28] : [236, 59, 154, 0.44];
      const magMid = isLight ? [168, 85, 247, 0.10] : [168, 85, 247, 0.18];
      const recInner = isLight ? [239, 68, 68, 0.28] : [255, 36, 56, 0.48];
      const recMid = isLight ? [225, 29, 72, 0.11] : [190, 18, 60, 0.20];
      const procInner = isLight ? [245, 158, 11, 0.28] : [252, 200, 56, 0.44];
      const procMid = isLight ? [217, 119, 6, 0.11] : [217, 119, 6, 0.18];

      const rb = Math.max(0, Math.min(1, orb.recBlend));
      const pb = Math.max(0, Math.min(1, orb.procBlend));
      const baseInner = rb < 0.5
        ? [
            idleInner[0] + (magInner[0] - idleInner[0]) * (rb * 2),
            idleInner[1] + (magInner[1] - idleInner[1]) * (rb * 2),
            idleInner[2] + (magInner[2] - idleInner[2]) * (rb * 2),
            idleInner[3] + (magInner[3] - idleInner[3]) * (rb * 2),
          ]
        : [
            magInner[0] + (recInner[0] - magInner[0]) * ((rb - 0.5) * 2),
            magInner[1] + (recInner[1] - magInner[1]) * ((rb - 0.5) * 2),
            magInner[2] + (recInner[2] - magInner[2]) * ((rb - 0.5) * 2),
            magInner[3] + (recInner[3] - magInner[3]) * ((rb - 0.5) * 2),
          ];
      const baseMid = rb < 0.5
        ? [
            idleMid[0] + (magMid[0] - idleMid[0]) * (rb * 2),
            idleMid[1] + (magMid[1] - idleMid[1]) * (rb * 2),
            idleMid[2] + (magMid[2] - idleMid[2]) * (rb * 2),
            idleMid[3] + (magMid[3] - idleMid[3]) * (rb * 2),
          ]
        : [
            magMid[0] + (recMid[0] - magMid[0]) * ((rb - 0.5) * 2),
            magMid[1] + (recMid[1] - magMid[1]) * ((rb - 0.5) * 2),
            magMid[2] + (recMid[2] - magMid[2]) * ((rb - 0.5) * 2),
            magMid[3] + (recMid[3] - magMid[3]) * ((rb - 0.5) * 2),
          ];
      glow.addColorStop(0, lerpRgba(baseInner, procInner, pb));
      glow.addColorStop(0.58, lerpRgba(baseMid, procMid, pb));
    }
    glow.addColorStop(1, 'rgba(0,0,0,0)');
    ctx.fillStyle = glow;
    ctx.beginPath();
    ctx.arc(cx, cy, glowR, 0, TWO_PI);
    ctx.fill();

    // 1b. Expanding water-drop lake ripples (state transitions + active breathing pulse)
    // 1b. Soft diffused volumetric water-drop light-waves (zero hard wireframe lines!)
    if (!orb.reducedMotion && orb.ripples.length > 0) {
      for (let i = 0; i < orb.ripples.length; i++) {
        const rp = orb.ripples[i];
        const p = Math.max(0, Math.min(1, rp.p));
        const eased = 1 - Math.pow(1 - p, 2.2);
        const centerR = minDim * (0.20 + eased * 0.24);
        const halfW = minDim * (0.065 + eased * 0.045);
        const alpha = 0.26 * Math.sin(Math.PI * p) * (1 - p * 0.25) * (isLight ? 0.55 : 1.0);
        drawSoftHaloWave(ctx, cx, cy, centerR, halfW, rp.color, alpha);
      }
    }

    // 2. Halo-inclusive transparent circular glass sphere (true GPU 60 FPS continuous 3-weight morph!)
    const orbSize = minDim * 0.88;
    const halfOrb = orbSize / 2;

    const fromKey = orb.transFrom;
    const toKey = orb.transTo;

    const drawSphere = (img, alpha, scale, rotRad) => {
      if (!img || alpha <= 0.003) return;
      ctx.save();
      ctx.globalAlpha = Math.max(0, Math.min(1, alpha));
      ctx.translate(cx, cy);
      if (Math.abs(rotRad) > 0.0005) ctx.rotate(rotRad);
      if (Math.abs(scale - 1) > 0.0005) ctx.scale(scale, scale);
      ctx.drawImage(img, -halfOrb, -halfOrb, orbSize, orbSize);
      ctx.restore();
    };

    const anyReady = orb.imgReady.idle || orb.imgReady.recording || orb.imgReady.processing;
    if (anyReady) {
      const transSwell = isTransitioning ? 0.065 * Math.sin(Math.PI * transEase) : 0;
      const stateBreath = orb.reducedMotion
        ? 0
        : st === 'listening'
          ? 0.022 * Math.sin(orb.phase * 2.0) + orb.smoothLevel * 0.055
          : st === 'processing'
            ? 0.018 * Math.sin(orb.phase * 2.2)
            : 0.010 * Math.sin(orb.phase * 0.9);
      const orbScale = 1.0 + transSwell + stateBreath;
      const orbRot = orb.angleRad;

      // Draw all active weights in phase at the exact same angle & scale (zero ghosting / zero flash!)
      for (const key of ['idle', 'recording', 'processing']) {
        const w = orb.weights[key];
        if (w > 0.003 && orb.imgReady[key]) {
          drawSphere(orb.images[key], w, orbScale, orbRot);
        }
      }

      // Transition cinematic hue-journey wash + expanding volumetric light-wave
      if (isTransitioning && !orb.reducedMotion) {
        const env = Math.sin(Math.PI * transEase);
        let cVec = [180, 120, 255];
        if ((fromKey === 'idle' && toKey === 'recording') || (fromKey === 'recording' && toKey === 'idle')) {
          const p = fromKey === 'idle' ? transEase : 1 - transEase;
          const m = Math.max(0, Math.min(1, (p - 0.24) / 0.44));
          const ms = m * m * (3 - 2 * m);
          cVec = [
            Math.round(107 + (236 - 107) * ms),
            Math.round(91 + (59 - 91) * ms),
            Math.round(255 + (154 - 255) * ms),
          ];
        } else if ((fromKey === 'recording' && toKey === 'processing') || (fromKey === 'processing' && toKey === 'recording')) {
          cVec = [255, 107, 43];
        } else {
          cVec = [220, 230, 248];
        }

        // Soft volumetric hue-journey glow wash across the sphere
        const washR = orbSize * 0.50;
        const wash = ctx.createRadialGradient(cx, cy, 0, cx, cy, washR);
        const washA = 0.36 * env * (isLight ? 0.55 : 1.0);
        wash.addColorStop(0.0, `rgba(${cVec[0]},${cVec[1]},${cVec[2]},${washA.toFixed(3)})`);
        wash.addColorStop(0.65, `rgba(${cVec[0]},${cVec[1]},${cVec[2]},${(washA * 0.55).toFixed(3)})`);
        wash.addColorStop(1.0, `rgba(${cVec[0]},${cVec[1]},${cVec[2]},0)`);
        ctx.save();
        ctx.globalCompositeOperation = 'screen';
        ctx.fillStyle = wash;
        ctx.beginPath();
        ctx.arc(cx, cy, washR, 0, TWO_PI);
        ctx.fill();
        ctx.restore();

        // Diffused expanding water-drop light-wave (zero hard stroke line!)
        drawSoftHaloWave(
          ctx,
          cx,
          cy,
          orbSize * (0.10 + 0.42 * transEase),
          orbSize * 0.10,
          cVec,
          0.48 * env * (isLight ? 0.58 : 1.0)
        );
      }
    }

    // Update live waveform bars synchronized with smoothed spectrum
    updateWaveformBars();
  }

  function tickOrb(now) {
    drawOrbFrame(now);
    orb.rafId = requestAnimationFrame(tickOrb);
  }

  function buildWaveformBars() {
    const container = $('waveformBars');
    if (!container) return;
    container.innerHTML = '';
    for (let i = 0; i < WAVE_BAR_COUNT; i++) {
      const bar = document.createElement('div');
      bar.className = 'wave-bar';
      container.appendChild(bar);
    }
  }

  function updateWaveformBars() {
    const container = $('waveformBars');
    if (!container || !container.children.length) return;
    const isListening = state.recordingState === 'listening';
    const bars = container.children;
    const mid = (bars.length - 1) / 2;

    for (let i = 0; i < bars.length; i++) {
      const dist = Math.abs(i - mid) / mid;
      const bandVal = dist < 0.34 ? orb.smoothLow : dist < 0.68 ? orb.smoothMid : orb.smoothHigh;
      const wave = 0.5 + 0.5 * Math.sin(orb.phase * 2.2 + i * 0.55);
      const px = isListening
        ? Math.max(5, Math.min(34, 6 + (bandVal * 0.75 + orb.smoothLevel * 0.45) * (0.65 + wave * 0.55) * 28))
        : Math.max(4, Math.min(12, 5 + wave * 4));
      bars[i].style.height = `${px.toFixed(1)}px`;
      bars[i].style.opacity = isListening ? '0.96' : '0.45';
    }
  }

  // ==================== RENDERERS ====================
  function renderHeader() {
    const mode = state.config.privacy_mode;
    document.querySelectorAll('.fw-btn').forEach((btn) => {
      const active = btn.dataset.privacy === mode;
      btn.classList.toggle('active', active);
      btn.setAttribute('aria-checked', String(active));
    });
    document.querySelectorAll('.privacy-tier-item').forEach((el) => {
      el.classList.toggle('active-tier', el.dataset.tier === mode);
    });
  }

  function renderConsole() {
    const c = state.config;
    const asrSel = $('consoleAsrSelect');
    if (asrSel && document.activeElement !== asrSel) {
      const installedAsr = ASR_MODELS_META.filter((m) => {
        if (m.externalTier) return false;
        const info = getModelEntry(m.id);
        return Boolean(info.installed);
      });
      if (!installedAsr.some((m) => m.id === c.asr_model)) {
        const curMeta = ASR_MODELS_META.find((m) => m.id === c.asr_model);
        installedAsr.unshift(curMeta || { id: c.asr_model, name: c.asr_model });
      }
      const nextSig = installedAsr.map((m) => m.id).join('|');
      if (asrSel.dataset.sig !== nextSig) {
        asrSel.innerHTML = '';
        installedAsr.forEach((m) => {
          const opt = document.createElement('option');
          opt.value = m.id;
          const info = getModelEntry(m.id);
          const lbl = (state.lang === 'zh-CN' ? info.display_name_zh : info.display_name) || m.name || m.id;
          opt.textContent = lbl.split(' (')[0];
          asrSel.appendChild(opt);
        });
        asrSel.dataset.sig = nextSig;
      }
      asrSel.value = c.asr_model;
    }

    const llmSel = $('consoleLlmSelect');
    if (llmSel && document.activeElement !== llmSel) {
      const ollamaModels = Array.isArray(state.ollamaStatus && state.ollamaStatus.models)
        ? state.ollamaStatus.models
        : [];
      const opts = [{ value: '__RAW__', label: state.lang === 'zh-CN' ? '无润色 (RAW)' : 'No Polish (RAW)' }];
      ollamaModels.forEach((name) => {
        opts.push({ value: `ollama:${name}`, label: String(name) });
      });
      const isOllamaUrl = String(c.llm_base_url || '').includes(':11434');
      const curValue = !c.llm_enabled
        ? '__RAW__'
        : (isOllamaUrl ? `ollama:${c.llm_model}` : `custom:${c.llm_model}`);
      if (curValue.startsWith('ollama:') && !opts.some((o) => o.value === curValue)) {
        opts.push({ value: curValue, label: c.llm_model });
      } else if (curValue.startsWith('custom:')) {
        opts.push({ value: curValue, label: `${c.llm_model} (API)` });
      }
      const llmSig = `${state.lang}|` + opts.map((o) => o.value).join('|');
      if (llmSel.dataset.sig !== llmSig) {
        llmSel.innerHTML = '';
        opts.forEach((o) => {
          const opt = document.createElement('option');
          opt.value = o.value;
          opt.textContent = o.label;
          llmSel.appendChild(opt);
        });
        llmSel.dataset.sig = llmSig;
      }
      llmSel.value = curValue;
    }
    $('consoleHotkeyText').textContent = HOTKEY_LABELS[c.hotkey] || c.hotkey;
    $('consoleAutoPasteSwitch').checked = Boolean(c.auto_paste);
    if ($('consoleAutoVadSwitch')) $('consoleAutoVadSwitch').checked = Boolean(c.auto_vad);
    if ($('consoleContinuousSwitch')) $('consoleContinuousSwitch').checked = Boolean(c.vad_continuous);

    // Polish mode chips
    document.querySelectorAll('#polishModeChips .chip').forEach((btn) => {
      btn.classList.toggle('active', btn.dataset.polish === c.polish_mode);
    });

    // Orb caption & button label
    const st = state.recordingState;
    $('orbStateCaption').textContent = t(`orb.${st}`);
    const recBtn = $('recordActionBtn');
    const recLabel = $('recordBtnLabel');
    const cancelBtn = $('cancelRecordBtn');

    recBtn.classList.toggle('recording', st === 'listening');
    recBtn.disabled = st === 'processing' || st === 'canceling';
    cancelBtn.disabled = st !== 'listening' && st !== 'processing';

    if (st === 'listening') {
      recLabel.textContent = c.capture_mode === 'hold' ? t('console.releaseStop') : t('console.stopRecord');
    } else if (st === 'processing') {
      recLabel.textContent = t('orb.processing');
    } else {
      recLabel.textContent = c.capture_mode === 'hold' ? t('console.holdRecord') : t('console.startRecord');
    }

    // Sandbox result
    const lt = state.lastTranscript;
    $('finalTextOutput').textContent = lt.final || '';
    $('rawTextOutput').textContent = lt.raw || '';
    $('finalCharCount').textContent = String((lt.final || '').length);
    $('metricAsrMs').textContent = lt.asrMs != null ? `${Math.round(lt.asrMs)} ms` : '— ms';
    $('metricPolishMs').textContent = lt.polishMs != null ? `${Math.round(lt.polishMs)} ms` : '— ms';
    const scopeEl = $('metricScopeBadge');
    scopeEl.textContent = lt.scope || 'LOCAL';
    scopeEl.className = `badge ${scopeBadgeClass(lt.scope)}`;

    const warnEl = $('sandboxWarning');
    if (lt.warning) {
      warnEl.textContent = lt.warning;
      warnEl.classList.remove('hidden');
    } else {
      warnEl.classList.add('hidden');
    }
  }

  function renderHardwareAndOllama() {
    const hw = state.hardware;
    if (hw && typeof hw === 'object') {
      const cpu = pick(hw, ['cpu', 'cpu_name', 'processor'], 'AMD Ryzen 7 7735H');
      const ramVal = pick(hw, ['ram_gb', 'total_ram_gb', 'memory_gb'], null);
      const ramText = ramVal ? `${Number(ramVal).toFixed(1)} GB RAM` : '27.7 GB RAM';
      const gpu = pick(hw, ['gpu', 'gpu_name', 'graphics'], 'Radeon 680M (4 GB)');
      const vram = hw.gpu_vram_gb ? ` (${Number(hw.gpu_vram_gb).toFixed(1)} GB)` : '';
      $('hardwareSummaryText').textContent = `${cpu} · ${ramText} · ${gpu}${gpu.includes('GB') ? '' : vram}`;

      const rec = pick(hw, ['recommended_model', 'recommended'], 'gemma4:e2b');
      const reason = state.lang === 'zh-CN'
        ? pick(hw, ['recommendation_zh', 'advice', 'recommendation_reason', 'note'], '')
        : pick(hw, ['recommendation_en', 'advice', 'recommendation_reason', 'note'], '');
      $('hardwareAdviceText').textContent = reason || (
        state.lang === 'zh-CN'
          ? `默认推荐 ${rec}（7735H + 4GB 680M 极速本机运行）；32GB 内存可切换 gemma4:e4b 获得更高质量。`
          : `Recommended: ${rec} (fast on 7735H + 4GB 680M); switch to gemma4:e4b for higher quality with 32GB RAM.`
      );
    } else {
      $('hardwareSummaryText').textContent = t('advisor.defaultHead');
      $('hardwareAdviceText').textContent = t('advisor.defaultDesc');
    }

    const os = state.ollamaStatus;
    const dot = $('ollamaStatusDot');
    const txt = $('ollamaStatusText');
    const badge = $('ollamaSetupBadge');
    const chipsWrap = $('ollamaModelsChips');
    chipsWrap.innerHTML = '';

    if (!os) {
      dot.className = 'status-dot';
      txt.textContent = t('gemma.checking');
      badge.className = 'badge badge-amber';
      badge.textContent = t('gemma.notReady');
      return;
    }

    const installed = Boolean(os.installed);
    const running = Boolean(os.running);
    const hasGemma4 = Boolean(os.has_gemma4);
    const models = Array.isArray(os.models) ? os.models : [];

    if (running && hasGemma4) {
      dot.className = 'status-dot online';
      txt.textContent = t('gemma.ready');
      badge.className = 'badge badge-emerald';
      badge.textContent = t('gemma.readyBadge');
    } else if (running) {
      dot.className = 'status-dot warn';
      txt.textContent = t('gemma.runningNoGemma');
      badge.className = 'badge badge-amber';
      badge.textContent = os.recommended_cmd || 'ollama pull gemma4:e2b';
    } else if (installed) {
      dot.className = 'status-dot warn';
      txt.textContent = t('gemma.installedStopped');
      badge.className = 'badge badge-amber';
      badge.textContent = t('gemma.notReady');
    } else {
      dot.className = 'status-dot offline';
      txt.textContent = t('gemma.notInstalled');
      badge.className = 'badge badge-coral';
      badge.textContent = t('gemma.notReady');
    }

    models.slice(0, 6).forEach((m) => {
      const name = typeof m === 'string' ? m : (m.name || m.model || '');
      if (!name) return;
      const chip = document.createElement('span');
      chip.className = name.toLowerCase().includes('gemma') ? 'badge badge-emerald mono' : 'badge badge-muted mono';
      chip.textContent = name;
      chipsWrap.appendChild(chip);
    });

    // Update interactive component download rows
    const normNames = models.map((m) => (typeof m === 'string' ? m : (m.name || m.model || '')).toLowerCase());
    const hasE2b = normNames.some((n) => n === 'gemma4:e2b' || n.startsWith('gemma4:e2b'));
    const hasE4b = normNames.some((n) => n === 'gemma4:e4b' || n.startsWith('gemma4:e4b'));
    const isZh = state.lang === 'zh-CN';

    const localizeProgressMsg = (rawMsg) => {
      const m = String(rawMsg || '').trim();
      if (!m || state.lang !== 'zh-CN') return m;
      const lower = m.toLowerCase();
      if (lower.startsWith('ensuring ollama is running')) return '正在确保 Ollama 服务已启动…';
      if (lower.includes('pulling manifest')) return '正在获取模型清单…';
      if (lower.includes('verifying sha256')) return '正在校验 SHA-256 完整性…';
      if (lower.includes('writing manifest')) return '正在写入模型清单…';
      if (lower.includes('installing ollama via winget')) return '正在通过 winget 安装 Ollama（可能需要数分钟）…';
      if (lower.includes('starting ollama service')) return '正在启动 Ollama 服务…';
      if (lower.includes('already installed')) return 'Ollama 已安装';
      if (lower.includes('installed and ready')) return 'Ollama 已安装并就绪';
      if (lower.includes('ready.')) return '已完成并就绪';
      if (lower.includes('pull failed:')) return m.replace(/Pull failed:/i, '下载失败：');
      if (lower.includes('install failed:')) return m.replace(/Install failed:/i, '安装失败：');
      if (lower.includes('download failed:')) return m.replace(/Download failed:/i, '下载失败：');
      const pctMatch = m.match(/(\d{1,3}%)/);
      if (lower.startsWith('pulling ')) return pctMatch ? `正在下载模型文件 (${pctMatch[1]})…` : '正在下载模型文件…';
      if (lower.startsWith('downloading ')) return pctMatch ? `正在下载 (${pctMatch[1]})…` : '正在下载…';
      return m;
    };

    const updateCompProg = (key, wrapId, fillId, msgId, pctId) => {
      const prog = state.modelProgress[key];
      const wrap = $(wrapId);
      if (!wrap) return;
      if (!prog) {
        wrap.classList.add('hidden');
        return;
      }
      wrap.classList.remove('hidden');
      const pct = Math.max(0, Math.min(100, Number(prog.percent) || 0));
      const fill = $(fillId);
      const msg = $(msgId);
      const pctEl = $(pctId);
      if (fill) fill.style.width = `${pct}%`;
      if (msg) msg.textContent = localizeProgressMsg(prog.message);
      if (pctEl) pctEl.textContent = prog.percent < 0 ? (isZh ? '失败' : 'ERR') : `${pct}%`;
    };

    const olBadge = $('compBadgeOllama');
    const instBtn = $('installOllamaBtn');
    const startBtn = $('startOllamaBtn');
    if (olBadge && instBtn && startBtn) {
      if (running) {
        olBadge.className = 'badge badge-emerald';
        olBadge.textContent = isZh ? '运行中' : 'Running';
        instBtn.classList.add('hidden');
        startBtn.classList.add('hidden');
      } else if (installed) {
        olBadge.className = 'badge badge-amber';
        olBadge.textContent = isZh ? '已安装 · 未启动' : 'Installed · Stopped';
        instBtn.classList.add('hidden');
        startBtn.classList.remove('hidden');
      } else {
        olBadge.className = 'badge badge-muted';
        olBadge.textContent = isZh ? '未安装' : 'Not installed';
        instBtn.classList.remove('hidden');
        startBtn.classList.add('hidden');
      }
      const olProg = state.modelProgress.ollama;
      instBtn.disabled = Boolean(olProg && olProg.active && olProg.percent >= 0);
    }
    updateCompProg('ollama', 'compProgOllama', 'compFillOllama', 'compMsgOllama', 'compPctOllama');

    const syncModelRow = (key, exists, badgeId, btnId, useBtnId, delBtnId, progIds) => {
      const b = $(badgeId);
      const btn = $(btnId);
      const useBtn = $(useBtnId);
      const delBtn = $(delBtnId);
      const prog = state.modelProgress[key];
      const busy = Boolean(prog && prog.active && prog.percent >= 0);
      const isOllamaUrl = String(state.config.llm_base_url || '').includes(':11434');
      const isActiveLlm = Boolean(state.config.llm_enabled) && isOllamaUrl && String(state.config.llm_model || '').toLowerCase() === key.toLowerCase();
      if (b) {
        if (busy) {
          b.className = 'badge badge-indigo';
          b.textContent = isZh ? '下载中' : 'Pulling';
        } else if (isActiveLlm && exists) {
          b.className = 'badge badge-emerald';
          b.textContent = isZh ? '当前使用' : 'Active';
        } else if (exists) {
          b.className = 'badge badge-cyan';
          b.textContent = isZh ? '已下载' : 'Installed';
        } else {
          b.className = 'badge badge-muted';
          b.textContent = isZh ? '未下载' : 'Not pulled';
        }
      }
      if (useBtn) {
        useBtn.disabled = !exists || isActiveLlm;
        useBtn.textContent = isActiveLlm ? (isZh ? '当前使用' : 'Active') : (isZh ? '设为默认' : 'Set Active');
        useBtn.classList.toggle('btn-primary', isActiveLlm);
        useBtn.classList.toggle('btn-secondary', !isActiveLlm);
      }
      if (delBtn) {
        delBtn.disabled = !exists || busy;
        const armed = state.deleteConfirmModel === key;
        delBtn.textContent = armed ? t('asr.deleteConfirm') : t('asr.delete');
      }
      if (btn) {
        btn.disabled = busy;
        btn.textContent = busy
          ? (isZh ? '下载中…' : 'Pulling…')
          : exists
            ? (isZh ? '检查更新' : 'Update')
            : (isZh ? '下载模型' : 'Download');
      }
      updateCompProg(key, ...progIds);
    };

    syncModelRow('gemma4:e2b', hasE2b, 'compBadgeE2b', 'pullE2bBtn', 'useE2bBtn', 'delE2bBtn', ['compProgE2b', 'compFillE2b', 'compMsgE2b', 'compPctE2b']);
    syncModelRow('gemma4:e4b', hasE4b, 'compBadgeE4b', 'pullE4bBtn', 'useE4bBtn', 'delE4bBtn', ['compProgE4b', 'compFillE4b', 'compMsgE4b', 'compPctE4b']);
  }

  function renderLlmPresets() {
    const container = $('llmPresetChips');
    if (!container) return;
    container.innerHTML = '';
    const currUrl = ($('llmBaseUrl').value || state.config.llm_base_url || '').trim().replace(/\/+$/, '');
    const currModel = ($('llmModel').value || state.config.llm_model || '').trim();

    // API tab lists strictly cloud/external API providers; local models live under the Models tab.
    LLM_PRESETS.filter((p) => !p.local).forEach((p) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      const isActive = currUrl === p.baseUrl.replace(/\/+$/, '') && currModel === p.model;
      btn.className = `preset-chip${p.local ? ' local-highlight' : ''}${isActive ? ' active' : ''}`;
      btn.textContent = state.lang === 'zh-CN' ? p.labelZh : p.labelEn;
      btn.addEventListener('click', () => {
        $('llmBaseUrl').value = p.baseUrl;
        $('llmModel').value = p.model;
        state.config.llm_preset = p.id;
        state.llmFormDirty = true;
        renderLlmForm(false);
      });
      container.appendChild(btn);
    });
  }

  function renderLlmForm(forceSync = false) {
    $('llmEnabledSwitch').checked = Boolean(state.config.llm_enabled);
    if (forceSync || !state.llmFormDirty) {
      $('llmBaseUrl').value = state.config.llm_base_url || '';
      $('llmModel').value = state.config.llm_model || '';
      $('llmCustomPrompt').value = state.config.llm_custom_prompt || '';
    }
    const mask = getApiKeyMaskText();
    const maskEl = $('llmKeyMaskHint');
    if (mask) {
      maskEl.textContent = `${t('gemma.keyStored')}${mask}`;
      maskEl.style.color = 'var(--emerald)';
    } else {
      maskEl.textContent = t('gemma.keyNone');
      maskEl.style.color = 'var(--text-muted)';
    }
    renderLlmPresets();
  }

  function getModelEntry(modelId) {
    const ms = state.modelsStatus;
    if (!ms) return {};
    if (Array.isArray(ms)) {
      return ms.find((x) => (x.model_type || x.id || x.name) === modelId) || {};
    }
    return ms[modelId] || {};
  }

  function renderAsrModels() {
    const grid = $('asrModelsGrid');
    if (!grid) return;
    grid.innerHTML = '';

    const activeMeta = ASR_MODELS_META.find((m) => m.id === state.config.asr_model);
    $('activeAsrHeaderBadge').textContent = `${t('asr.active')}: ${activeMeta ? activeMeta.name : state.config.asr_model}`;

    ASR_MODELS_META.forEach((meta) => {
      const info = getModelEntry(meta.id);
      const isInstalled = Boolean(info.installed || info.downloaded || info.ready || info.exists || info.status === 'ready' || info.status === 'installed');
      if ((meta.id === 'qwen3_17b_vulkan' || meta.id === 'qwen3_17b_int8' || meta.id === 'qwen3_17b') && !isInstalled) return;
      const isReadonlyCache = Boolean(info.external_readonly);
      const isExternalTier = Boolean(meta.externalTier);
      const isCached = !isExternalTier && (isReadonlyCache || Boolean(info.reused_cache || info.from_cache || info.cached || String(info.path || '').includes('local-voice-ime')));
      const isActive = state.config.asr_model === meta.id;
      const prog = state.modelProgress[meta.id];
      const isDownloading = Boolean(prog && prog.percent < 100 && prog.active !== false) || info.status === 'downloading';
      const verified = Boolean(info.sha256_verified || info.verified || isCached);
      const displayName = (state.lang === 'zh-CN' ? info.display_name_zh : info.display_name) || info.display_name || meta.name;
      const displayDesc = (state.lang === 'zh-CN' ? info.description_zh : info.description_en) || (state.lang === 'zh-CN' ? meta.descZh : meta.descEn);
      const sizeNum = info.actual_size_mb > 0 ? info.actual_size_mb : info.size_mb;
      const sizeText = sizeNum ? `${Math.round(sizeNum)} MB` : meta.sizeHint;
      const shaShort = info.expected_sha256 ? `${String(info.expected_sha256).slice(0, 8)}…${String(info.expected_sha256).slice(-5)}` : meta.shaHint;
      const selectedMirror = state.selectedMirrors[meta.id] || 'modelscope';
      const confirmDel = state.deleteConfirmModel === meta.id;

      const card = document.createElement('div');
      card.className = `asr-card${isActive ? ' is-active' : ''}`;

      const statusBadge = isExternalTier
        ? `<span class="badge badge-amber">${escapeHtml(info.vram_required_gb ? `≥${info.vram_required_gb}GB VRAM` : 'CUDA')}</span>`
        : isActive
        ? `<span class="badge badge-emerald">${escapeHtml(t('asr.active'))}</span>`
        : isDownloading
          ? `<span class="badge badge-amber">${escapeHtml(t('asr.downloading'))}</span>`
          : isCached
            ? `<span class="badge badge-cyan">${escapeHtml(t('asr.cached'))}</span>`
            : isInstalled
              ? `<span class="badge badge-indigo">${escapeHtml(t('asr.ready'))}</span>`
              : `<span class="badge badge-muted">${escapeHtml(t('asr.missing'))}</span>`;

      const shaBadge = verified
        ? `<span class="badge badge-emerald" title="${escapeHtml(shaShort)}">✓ ${escapeHtml(t('asr.shaVerified'))}</span>`
        : `<span class="badge badge-muted" title="${escapeHtml(shaShort)}">${escapeHtml(t('asr.shaExpected'))}</span>`;

      const progressHtml = (isDownloading || (prog && prog.percent > 0 && prog.percent < 100))
        ? `
          <div class="progress-wrap">
            <div class="progress-track">
              <div class="progress-fill" style="width:${Math.max(0, Math.min(100, Number(prog ? prog.percent : 0))).toFixed(1)}%"></div>
            </div>
            <div class="progress-meta">
              <span>${escapeHtml((prog && prog.message) || t('asr.downloading'))}</span>
              <span class="mono">${Math.round(Number(prog ? prog.percent : 0))}%</span>
            </div>
          </div>`
        : '';

      const externalLinksHtml = isExternalTier && info.sources
        ? `<div class="asr-actions">
            ${info.sources.modelscope ? `<a class="btn btn-primary btn-sm" href="${escapeHtml(info.sources.modelscope)}" target="_blank" rel="noopener noreferrer">${escapeHtml(state.lang === 'zh-CN' ? '打开魔搭下载页' : 'ModelScope Download')}</a>` : ''}
            ${info.sources.github ? `<a class="btn btn-secondary btn-sm" href="${escapeHtml(info.sources.github)}" target="_blank" rel="noopener noreferrer">${escapeHtml(state.lang === 'zh-CN' ? '打开 GitHub 仓库' : 'GitHub Repo')}</a>` : ''}
          </div>`
        : `<div class="asr-actions">
          <button type="button" class="btn btn-primary btn-sm" data-action="download" data-model="${meta.id}" ${isDownloading ? 'disabled' : ''}>
            ${escapeHtml(isInstalled ? t('asr.redownload') : t('asr.download'))}
          </button>
          <button type="button" class="btn btn-secondary btn-sm" data-action="activate" data-model="${meta.id}" ${isActive || !isInstalled ? 'disabled' : ''}>
            ${escapeHtml(t('asr.setActive'))}
          </button>
          <button type="button" class="btn btn-danger-ghost btn-sm" data-action="delete" data-model="${meta.id}" ${!isInstalled || isDownloading ? 'disabled' : ''} ${isReadonlyCache && isInstalled ? `title="${escapeHtml(state.lang === 'zh-CN' ? `外部目录：${info.path || ''}（点击两次确认删除）` : `External folder: ${info.path || ''} (click twice to confirm delete)`)}"` : ''}>
            ${escapeHtml(confirmDel ? t('asr.deleteConfirm') : t('asr.delete'))}
          </button>
        </div>`;

      // ALWAYS render BOTH ModelScope and GitHub buttons side-by-side
      card.innerHTML = `
        <div class="asr-card-top">
          <div>
            <h3 class="asr-name">${escapeHtml(displayName)}</h3>
            <p class="asr-desc">${escapeHtml(displayDesc)}</p>
          </div>
          ${statusBadge}
        </div>
        <div class="asr-meta-row">
          <span class="badge badge-muted mono">${escapeHtml(sizeText)}</span>
          <span class="badge badge-muted">${escapeHtml(meta.langs)}</span>
          ${shaBadge}
        </div>
        ${isExternalTier ? '' : `<div class="mirror-row" role="group" aria-label="Download mirror">
          <button type="button" class="mirror-btn${selectedMirror === 'modelscope' ? ' selected' : ''}" data-action="mirror" data-model="${meta.id}" data-source="modelscope">${escapeHtml(t('asr.mirrorMS'))}</button>
          <button type="button" class="mirror-btn${selectedMirror === 'github' ? ' selected' : ''}" data-action="mirror" data-model="${meta.id}" data-source="github">${escapeHtml(t('asr.mirrorGH'))}</button>
        </div>`}
        ${progressHtml}
        ${externalLinksHtml}
      `;

      grid.appendChild(card);
    });
  }

  function renderSettings() {
    const c = state.config;
    $('settingHotkey').value = HOTKEY_LABELS[c.hotkey] ? c.hotkey : 'right_alt';
    document.querySelectorAll('#settingCaptureMode .seg-btn').forEach((btn) => {
      btn.classList.toggle('active', btn.dataset.mode === c.capture_mode);
    });
    $('settingSoundCues').checked = Boolean(c.sound_cues);
    $('settingAutoPaste').checked = Boolean(c.auto_paste);
    if ($('settingVulkan')) $('settingVulkan').checked = Boolean(c.use_vulkan);
    if ($('settingArabicDigits')) $('settingArabicDigits').checked = Boolean(c.force_arabic_digits !== false);
    if ($('settingAutoVad')) $('settingAutoVad').checked = Boolean(c.auto_vad);
    if ($('settingVadContinuous')) $('settingVadContinuous').checked = Boolean(c.vad_continuous);
    if ($('settingVadSilenceMs') && document.activeElement !== $('settingVadSilenceMs')) {
      $('settingVadSilenceMs').value = String(c.vad_silence_ms || 1800);
    }
    if ($('settingVadThreshold') && document.activeElement !== $('settingVadThreshold')) {
      $('settingVadThreshold').value = String(c.vad_threshold || 0.008);
    }
    if ($('settingHotwords') && document.activeElement !== $('settingHotwords')) {
      $('settingHotwords').value = c.hotwords || '';
    }
  }

  function renderHistory() {
    const list = $('historyList');
    const items = Array.isArray(state.history) ? state.history : [];
    $('historyCountBadge').textContent = String(items.length);
    $('clearHistoryLabel').textContent = state.clearHistoryArmed ? t('history.clearConfirm') : t('history.clear');

    if (!items.length) {
      list.innerHTML = `<div class="empty-state">${escapeHtml(t('history.empty'))}</div>`;
      return;
    }

    list.innerHTML = '';
    items.forEach((item) => {
      const finalTxt = pick(item, ['final_text', 'text', 'polished_text'], '');
      const rawTxt = pick(item, ['raw_text', 'asr_text'], '');
      const mode = pick(item, ['polish_mode', 'mode'], '');
      const scope = pick(item, ['endpoint_scope', 'scope'], 'LOCAL');
      const ts = pick(item, ['timestamp', 'created_at', 'time'], null);
      const asrMs = pick(item, ['asr_ms'], null);
      const polishMs = pick(item, ['polish_ms'], null);

      const el = document.createElement('div');
      el.className = 'history-item';
      el.innerHTML = `
        <div class="history-item-top">
          <div class="history-meta">
            <span class="mono">${escapeHtml(formatTime(ts))}</span>
            ${mode ? `<span class="badge badge-indigo">${escapeHtml(mode)}</span>` : ''}
            <span class="badge ${scopeBadgeClass(scope)}">${escapeHtml(scope)}</span>
            ${asrMs != null ? `<span class="mono">ASR ${Math.round(asrMs)}ms</span>` : ''}
            ${polishMs != null ? `<span class="mono">LLM ${Math.round(polishMs)}ms</span>` : ''}
          </div>
          <button type="button" class="btn btn-ghost btn-xs copy-history-btn">${escapeHtml(t('common.copyShort'))}</button>
        </div>
        <div class="history-final">${escapeHtml(finalTxt || rawTxt)}</div>
        ${rawTxt && rawTxt !== finalTxt ? `<div class="history-raw">${escapeHtml(rawTxt)}</div>` : ''}
      `;
      el.querySelector('.copy-history-btn').addEventListener('click', () => copyText(finalTxt || rawTxt));
      list.appendChild(el);
    });
  }

  function renderUiMode() {
    const mode = state.config.ui_mode === 'pro' ? 'pro' : 'simple';
    document.body.classList.toggle('ui-simple', mode === 'simple');
    document.querySelectorAll('#uiModeSwitch .seg-btn').forEach((btn) => {
      btn.classList.toggle('active', btn.dataset.uiMode === mode);
    });
    const picker = $('simpleModePicker');
    if (picker) picker.classList.toggle('hidden', mode !== 'simple');
    if (mode === 'simple' && state.activeTab !== 'console') {
      switchTab('console');
    }
    const streamCard = $('simpleCardStreaming');
    const accCard = $('simpleCardAccurate');
    const isStream = state.config.asr_model === 'paraformer_streaming';
    if (streamCard) streamCard.classList.toggle('active', isStream);
    if (accCard) accCard.classList.toggle('active', !isStream);

    const streamSt = state.modelsStatus && state.modelsStatus.paraformer_streaming;
    const streamBadge = $('simpleStreamStatus');
    if (streamBadge) {
      if (streamSt && streamSt.installed) {
        streamBadge.textContent = state.lang === 'zh-CN' ? '已就绪' : 'Ready';
        streamBadge.className = 'badge badge-emerald';
      } else {
        streamBadge.textContent = state.lang === 'zh-CN' ? '点击下载 226MB' : 'Download 226MB';
        streamBadge.className = 'badge badge-cyan';
      }
    }
    const sp = state.modelProgress && state.modelProgress.paraformer_streaming;
    const spWrap = $('simpleStreamProgress');
    if (spWrap) {
      if (sp && sp.active) {
        spWrap.classList.remove('hidden');
        if ($('simpleStreamFill')) $('simpleStreamFill').style.width = `${Math.max(0, Math.min(100, sp.percent))}%`;
        if ($('simpleStreamPct')) $('simpleStreamPct').textContent = `${sp.percent}%`;
      } else {
        spWrap.classList.add('hidden');
      }
    }
    const accBadge = $('simpleAccStatus');
    if (accBadge) {
      const vkOk = Boolean(state.hardware && state.hardware.vulkan_available);
      accBadge.textContent = vkOk
        ? (state.lang === 'zh-CN' ? 'Vulkan 加速' : 'Vulkan Ready')
        : (state.lang === 'zh-CN' ? '需 Vulkan 显卡' : 'Vulkan Needed');
      accBadge.className = vkOk ? 'badge badge-emerald' : 'badge badge-amber';
    }
  }

  function renderAll(forceLlmForm = false) {
    renderHeader();
    renderUiMode();
    renderConsole();
    renderHardwareAndOllama();
    renderLlmForm(forceLlmForm);
    renderAsrModels();
    renderSettings();
    renderHistory();
  }

  // ==================== API CALLS ====================
  async function loadState(forceLlmForm = false) {
    try {
      const data = await apiFetch('/api/state');
      if (data.config) normalizeConfig(data.config);
      if (data.hardware) state.hardware = data.hardware;
    if (typeof data.default_hotwords === 'string') state.defaultHotwords = data.default_hotwords;
      if (data.models_status) state.modelsStatus = data.models_status;
      if (data.ollama_status) state.ollamaStatus = data.ollama_status;
      if (data.recording_state) state.recordingState = normalizeRecordingState(data.recording_state);
      if (Array.isArray(data.history)) state.history = data.history;
      if (data.api_key_masks) state.apiKeyMasks = data.api_key_masks;
      renderAll(forceLlmForm);
    } catch (err) {
      showToast(`${t('toast.errorPrefix')}${err.message}`, 'err');
    }
  }

  const CONSOLE_FAST_KEYS = new Set([
    'auto_paste',
    'auto_vad',
    'vad_continuous',
    'sound_cues',
    'force_arabic_digits',
    'vad_silence_ms',
    'vad_threshold',
    'llm_polish_mode',
  ]);

  async function patchConfig(partial, quiet = false) {
    const keys = Object.keys(partial || {});
    const isFastConsolePatch = keys.length > 0 && keys.every((k) => CONSOLE_FAST_KEYS.has(k));
    if (isFastConsolePatch) {
      normalizeConfig(partial);
      renderConsole();
      renderSettings();
    }
    try {
      const res = await apiFetch('/api/config', {
        method: 'POST',
        body: JSON.stringify(partial),
      });
      if (res && res.config) normalizeConfig(res.config);
      else normalizeConfig(partial);
      if (res && res.api_key_masks) state.apiKeyMasks = res.api_key_masks;
      if (isFastConsolePatch) {
        renderConsole();
        renderSettings();
      } else {
        renderAll(false);
      }
      if (!quiet) showToast(t('common.saved'), 'ok', 1600);
      return res;
    } catch (err) {
      if (isFastConsolePatch) loadState(false);
      showToast(`${t('toast.errorPrefix')}${err.message}`, 'err');
      throw err;
    }
  }

  async function switchPrivacyMode(mode) {
    try {
      const res = await apiFetch('/api/privacy', {
        method: 'POST',
        body: JSON.stringify({ privacy_mode: mode }),
      });
      state.config.privacy_mode = (res && res.privacy_mode) || mode;
      renderHeader();
      showToast(`${t('toast.privacyUpdated')}${mode}`, 'ok', 2000);
    } catch (err) {
      showToast(`${t('toast.errorPrefix')}${err.message}`, 'err');
    }
  }

  async function refreshOllamaStatus() {
    const btn = $('refreshOllamaBtn');
    btn.disabled = true;
    try {
      const data = await apiFetch('/api/ollama/status');
      state.ollamaStatus = data;
      renderHardwareAndOllama();
      loadHotwordPacks();
    } catch (err) {
      showToast(`${t('toast.errorPrefix')}${err.message}`, 'warn');
    } finally {
      btn.disabled = false;
    }
  }

  async function startRecording() {
    if (state.recordingState === 'listening' || state.recordingState === 'processing') return;
    state.recordingState = 'listening';
    renderConsole();
    try {
      await apiFetch('/api/record/start', { method: 'POST', body: '{}' });
    } catch (err) {
      state.recordingState = 'idle';
      renderConsole();
      showToast(`${t('toast.errorPrefix')}${err.message}`, 'err');
    }
  }

  async function stopRecording() {
    if (state.recordingState !== 'listening') return;
    state.recordingState = 'processing';
    state.audio = { level: 0, low: 0, mid: 0, high: 0 };
    renderConsole();
    try {
      const res = await apiFetch('/api/record/stop', {
        method: 'POST',
        body: JSON.stringify({ auto_paste: Boolean(state.config.auto_paste) }),
      });
      if (res && (res.final_text !== undefined || res.raw_text !== undefined)) {
        handleTranscriptPayload(res);
      }
    } catch (err) {
      state.recordingState = 'idle';
      renderConsole();
      showToast(`${t('toast.errorPrefix')}${err.message}`, 'err');
    }
  }

  async function cancelRecording() {
    state.recordingState = 'canceling';
    state.audio = { level: 0, low: 0, mid: 0, high: 0 };
    renderConsole();
    try {
      await apiFetch('/api/record/cancel', { method: 'POST', body: '{}' });
    } catch (err) {
      showToast(`${t('toast.errorPrefix')}${err.message}`, 'warn');
    } finally {
      setTimeout(() => {
        if (state.recordingState === 'canceling') {
          state.recordingState = 'idle';
          renderConsole();
        }
      }, 220);
    }
  }

  async function saveLlmConfig() {
    const payload = {
      llm_enabled: Boolean($('llmEnabledSwitch').checked),
      llm_base_url: $('llmBaseUrl').value.trim(),
      llm_model: $('llmModel').value.trim(),
      llm_custom_prompt: $('llmCustomPrompt').value,
      llm_preset: state.config.llm_preset,
    };
    const keyInput = $('llmApiKey').value.trim();
    if (keyInput) {
      payload.llm_api_key = keyInput;
    }
    try {
      await patchConfig(payload, true);
      $('llmApiKey').value = ''; // Never keep key text in DOM after submit
      state.llmFormDirty = false;
      const hint = $('llmSaveHint');
      hint.textContent = `✓ ${t('common.saved')}`;
      setTimeout(() => { hint.textContent = ''; }, 2400);
      showToast(t('common.saved'), 'ok', 1800);
    } catch (_) {
      // Toast already shown
    }
  }

  async function runLlmBenchmark() {
    const btn = $('testLlmBtn');
    const lbl = $('testLlmBtnLabel');
    btn.disabled = true;
    lbl.textContent = t('gemma.testing');

    try {
      const payload = {
        llm_base_url: $('llmBaseUrl').value.trim(),
        llm_model: $('llmModel').value.trim(),
        llm_preset: state.config.llm_preset,
        privacy_mode: state.config.privacy_mode,
      };
      const keyVal = $('llmApiKey').value.trim();
      if (keyVal) payload.llm_api_key = keyVal;

      const res = await apiFetch('/api/llm/test', {
        method: 'POST',
        body: JSON.stringify(payload),
      });
      renderBenchmarkResult(res);
    } catch (err) {
      renderBenchmarkResult({
        ok: false,
        http_code: err.status || 0,
        latency_ms: null,
        tokens_per_sec: null,
        model_requested: $('llmModel').value.trim(),
        model_responded: '',
        endpoint_scope: 'BLOCKED',
        error: err.message,
      });
    } finally {
      btn.disabled = false;
      lbl.textContent = t('gemma.testBtn');
    }
  }

  function renderBenchmarkResult(res) {
    const card = $('llmBenchmarkCard');
    card.classList.remove('hidden');
    const ok = Boolean(res && res.ok);
    const badge = $('benchStatusBadge');
    badge.className = `badge ${ok ? 'badge-emerald' : 'badge-coral'}`;
    badge.textContent = ok ? 'OK' : 'FAILED';

    $('benchHttpCode').textContent = res.http_code ? `HTTP ${res.http_code}` : '—';
    const scopeEl = $('benchScopeBadge');
    const scope = res.endpoint_scope || '—';
    scopeEl.textContent = scope;
    scopeEl.className = `badge ${scopeBadgeClass(scope)}`;

    const reqM = res.model_requested || '—';
    const respM = res.model_responded || '—';
    $('benchModelsText').textContent = reqM === respM ? reqM : `${reqM} → ${respM}`;

    $('benchLatency').textContent = res.latency_ms != null ? `${Math.round(res.latency_ms)} ms` : '— ms';
    $('benchTokPerSec').textContent = res.tokens_per_sec != null ? `${Number(res.tokens_per_sec).toFixed(1)} tok/s` : '— tok/s';

    const errEl = $('benchErrorText');
    const samples = $('benchSamplesBlock');
    if (res.error) {
      errEl.textContent = res.error;
      errEl.classList.remove('hidden');
    } else {
      errEl.classList.add('hidden');
    }

    if (res.sample_input || res.sample_output) {
      samples.classList.remove('hidden');
      $('benchSampleInput').textContent = res.sample_input || '—';
      $('benchSampleOutput').textContent = res.sample_output || '—';
    } else {
      samples.classList.add('hidden');
    }
  }

  async function handleModelAction(action, modelId, source) {
    if (action === 'mirror') {
      state.selectedMirrors[modelId] = source;
      renderAsrModels();
      return;
    }
    if (action === 'download') {
      const mirror = state.selectedMirrors[modelId] || 'modelscope';
      state.modelProgress[modelId] = { percent: 1, message: mirror === 'modelscope' ? 'ModelScope' : 'GitHub', active: true };
      renderAsrModels();
      try {
        await apiFetch('/api/models/download', {
          method: 'POST',
          body: JSON.stringify({ model_type: modelId, source: mirror }),
        });
        showToast(`${t('toast.downloadStarted')}${modelId} (${mirror})`, 'ok', 2200);
      } catch (err) {
        delete state.modelProgress[modelId];
        renderAsrModels();
        showToast(`${t('toast.errorPrefix')}${err.message}`, 'err');
      }
      return;
    }
    if (action === 'activate') {
      await patchConfig({ active_model: modelId });
      return;
    }
    if (action === 'delete') {
      const info = getModelEntry(modelId);
      const isExternal = Boolean(info && info.external_readonly);
      if (state.deleteConfirmModel !== modelId) {
        state.deleteConfirmModel = modelId;
        renderAsrModels();
        if (isExternal) {
          const pathHint = info.path ? `（${info.path}）` : '';
          const msg = state.lang === 'zh-CN'
            ? `该模型位于外部目录${pathHint}，再点一次确认删除`
            : `External folder${pathHint}: click Delete again to confirm`;
          showToast(msg, 'warn', 3200);
        }
        setTimeout(() => {
          if (state.deleteConfirmModel === modelId) {
            state.deleteConfirmModel = null;
            renderAsrModels();
          }
        }, 3500);
        return;
      }
      state.deleteConfirmModel = null;
      try {
        const res = await apiFetch('/api/models/delete', {
          method: 'POST',
          body: JSON.stringify({ model_type: modelId, confirm_external: isExternal }),
        });
        if (res && res.config) normalizeConfig(res.config);
        showToast(`${t('toast.deleted')}${modelId}`, 'ok', 2000);
        await loadState(false);
      } catch (err) {
        showToast(`${t('toast.errorPrefix')}${err.message}`, 'err');
      }
    }
  }

  async function handleClearHistory() {
    if (!state.clearHistoryArmed) {
      state.clearHistoryArmed = true;
      renderHistory();
      setTimeout(() => {
        if (state.clearHistoryArmed) {
          state.clearHistoryArmed = false;
          renderHistory();
        }
      }, 3000);
      return;
    }
    state.clearHistoryArmed = false;
    try {
      await apiFetch('/api/history/clear', { method: 'POST', body: '{}' });
      state.history = [];
      renderHistory();
      showToast(t('toast.historyCleared'), 'ok', 1800);
    } catch (err) {
      showToast(`${t('toast.errorPrefix')}${err.message}`, 'err');
    }
  }

  // ==================== WEBSOCKET ====================
  function setWsIndicator(status) {
    const dot = $('wsStatusDot');
    const txt = $('wsStatusText');
    if (status === 'live') {
      dot.className = 'status-dot online';
      txt.textContent = t('ws.live');
    } else if (status === 'offline') {
      dot.className = 'status-dot offline';
      txt.textContent = t('ws.offline');
    } else {
      dot.className = 'status-dot warn';
      txt.textContent = t('ws.connecting');
    }
  }

  function handleTranscriptPayload(payload) {
    const raw = payload.raw_text || '';
    const final = payload.final_text !== undefined ? payload.final_text : raw;
    state.lastTranscript = {
      raw,
      final,
      asrMs: payload.asr_ms != null ? payload.asr_ms : null,
      polishMs: payload.polish_ms != null ? payload.polish_ms : null,
      scope: payload.endpoint_scope || 'LOCAL',
      warning: payload.warning || '',
    };
    state.recordingState = 'idle';
    if (final || raw) {
      const now = Date.now();
      const top = state.history[0];
      const topTs = top && top.timestamp ? (top.timestamp < 1e12 ? top.timestamp * 1000 : top.timestamp) : 0;
      const isDup = top && top.raw_text === raw && top.final_text === final && Math.abs(now - topTs) < 2000;
      if (!isDup) {
        state.history.unshift({
          timestamp: now,
          raw_text: raw,
          final_text: final,
          asr_ms: payload.asr_ms,
          polish_ms: payload.polish_ms,
          endpoint_scope: payload.endpoint_scope || 'LOCAL',
          polish_mode: payload.polish_mode || state.config.llm_polish_mode || state.config.polish_mode,
        });
        if (state.history.length > 100) state.history.pop();
      }
    }
    renderConsole();
    renderHistory();
  }

  function connectWebSocket() {
    if (state.ws && (state.ws.readyState === WebSocket.OPEN || state.ws.readyState === WebSocket.CONNECTING)) {
      return;
    }
    setWsIndicator('connecting');
    const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = `${proto}//${location.host}/ws`;
    let ws;
    try {
      ws = new WebSocket(wsUrl);
    } catch (_) {
      scheduleWsReconnect();
      return;
    }
    state.ws = ws;

    ws.onopen = () => {
      state.wsRetryDelay = 800;
      setWsIndicator('live');
    };

    ws.onmessage = (ev) => {
      let msg;
      try {
        msg = JSON.parse(ev.data);
      } catch (_) {
        return;
      }
      const type = msg.type;
      const p = msg.data && typeof msg.data === 'object' ? { ...msg, ...msg.data } : msg;

      if (type === 'audio_level') {
        state.audio.level = Math.max(0, Math.min(1, Number(p.level) || 0));
        state.audio.low = Math.max(0, Math.min(1, Number(p.low) || state.audio.level * 0.9));
        state.audio.mid = Math.max(0, Math.min(1, Number(p.mid) || state.audio.level));
        state.audio.high = Math.max(0, Math.min(1, Number(p.high) || state.audio.level * 0.8));
        if (p.state) {
          const nextSt = normalizeRecordingState(p.state);
          if (nextSt !== state.recordingState) {
            state.recordingState = nextSt;
            renderConsole();
          }
        }
      } else if (type === 'partial_transcript') {
        const bar = $('livePartialBar');
        const txtEl = $('livePartialText');
        const partial = String(p.text || '').trim();
        if (bar && txtEl) {
          if (partial && state.recordingState === 'listening') {
            txtEl.textContent = partial;
            bar.classList.remove('hidden');
          } else if (!partial) {
            txtEl.textContent = '';
            bar.classList.add('hidden');
          }
        }
      } else if (type === 'transcript') {
        const bar = $('livePartialBar');
        if (bar) bar.classList.add('hidden');
        handleTranscriptPayload(p);
      } else if (type === 'model_progress') {
        const mType = p.model_type;
        if (mType) {
          const pct = Number(p.percent) || 0;
          state.modelProgress[mType] = {
            percent: pct,
            message: p.message || '',
            active: pct >= 0 && pct < 100,
          };
          if (mType === 'ollama' || mType.startsWith('gemma4')) {
            renderHardwareAndOllama();
          } else {
            renderAsrModels();
            renderUiMode();
          }
          if (pct >= 100) {
            setTimeout(() => loadState(false), 600);
          }
        }
      } else if (type === 'state_changed') {
        let handled = false;
        if (p.config) { normalizeConfig(p.config); handled = true; }
        if (p.models_status) { state.modelsStatus = p.models_status; handled = true; }
        if (p.ollama_status) { state.ollamaStatus = p.ollama_status; handled = true; }
        if (Array.isArray(p.history)) { state.history = p.history; handled = true; }
        if (p.api_key_masks) { state.apiKeyMasks = p.api_key_masks; handled = true; }
        if (p.recording_state) {
          state.recordingState = normalizeRecordingState(p.recording_state);
          handled = true;
        } else if (p.state) {
          state.recordingState = normalizeRecordingState(p.state);
          handled = true;
        }
        if (handled) renderAll(false);
        else loadState(false);
      }
    };

    ws.onclose = () => {
      setWsIndicator('offline');
      scheduleWsReconnect();
    };

    ws.onerror = () => {
      try { ws.close(); } catch (_) { /* ignore */ }
    };
  }

  function scheduleWsReconnect() {
    if (state.wsRetryTimer) clearTimeout(state.wsRetryTimer);
    state.wsRetryTimer = setTimeout(() => {
      state.wsRetryTimer = null;
      connectWebSocket();
    }, state.wsRetryDelay);
    state.wsRetryDelay = Math.min(8000, Math.round(state.wsRetryDelay * 1.5));
  }

  // ==================== EVENT BINDING ====================
  function switchTab(tabName) {
    state.activeTab = tabName;
    document.querySelectorAll('.tab-btn').forEach((btn) => {
      const active = btn.dataset.tab === tabName;
      btn.classList.toggle('active', active);
      btn.setAttribute('aria-selected', String(active));
    });
    document.querySelectorAll('.tab-panel').forEach((panel) => {
      panel.classList.toggle('active', panel.id === `panel-${tabName}`);
    });
    if (tabName === 'console') {
      requestAnimationFrame(resizeOrbCanvas);
      renderConsole();
    } else if (tabName === 'models') {
      renderAsrModels();
      renderHardwareAndOllama();
    }
  }

  function bindHoldOrToggleControl(el) {
    if (!el) return;
    el.addEventListener('pointerdown', (e) => {
      if (e.button !== 0 && e.pointerType === 'mouse') return;
      if (state.config.capture_mode === 'hold') {
        e.preventDefault();
        state.isPointerHolding = true;
        try { el.setPointerCapture(e.pointerId); } catch (_) { /* ignore */ }
        startRecording();
      }
    });
    const finishHold = (e) => {
      if (state.config.capture_mode === 'hold' && state.isPointerHolding) {
        state.isPointerHolding = false;
        try { el.releasePointerCapture(e.pointerId); } catch (_) { /* ignore */ }
        stopRecording();
      }
    };
    el.addEventListener('pointerup', finishHold);
    el.addEventListener('pointercancel', finishHold);
    el.addEventListener('click', (e) => {
      if (state.config.capture_mode !== 'toggle') {
        e.preventDefault();
        return;
      }
      if (state.recordingState === 'listening') stopRecording();
      else if (state.recordingState === 'idle') startRecording();
    });
    el.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        if (state.recordingState === 'listening') stopRecording();
        else if (state.recordingState === 'idle') startRecording();
      }
    });
  }

  async function loadHotwordPacks() {
    try {
      const res = await apiFetch('/api/hotwords/packs');
      if (Array.isArray(res.packs)) renderHotwordPacks(res.packs);
    } catch (_) { /* ignore */ }
  }

  function renderHotwordPacks(packs) {
    const list = $('hotwordPackList');
    if (!list) return;
    list.innerHTML = '';
    packs.forEach((p) => {
      const row = document.createElement('div');
      row.className = 'pack-row';
      const badge = p.builtin ? `<span class="badge badge-cyan">${escapeHtml(t('packs.builtin'))}</span>` : '';
      const sample = Array.isArray(p.sample_words) ? p.sample_words.join(' · ') : '';
      const delBtn = p.builtin ? '' : `<button type="button" class="btn btn-ghost btn-sm" data-pack-del="${escapeHtml(p.id)}">${escapeHtml(t('packs.delete'))}</button>`;
      row.innerHTML = `
        <div class="pack-meta">
          <div class="pack-name">${escapeHtml(p.name)} ${badge} <span class="badge badge-muted">v${escapeHtml(p.version)} · ${p.word_count} ${escapeHtml(t('packs.wordsUnit'))}</span></div>
          <div class="pack-sample">${escapeHtml(sample)}</div>
        </div>
        <div class="pack-actions">
          <a class="btn btn-ghost btn-sm" href="/api/hotwords/packs/${encodeURIComponent(p.id)}/export" download="${escapeHtml(p.id)}.json">${escapeHtml(t('packs.export'))}</a>
          ${delBtn}
          <label class="switch-wrap">
            <input type="checkbox" class="apple-switch" data-pack-toggle="${escapeHtml(p.id)}" ${p.enabled ? 'checked' : ''} />
            <span class="switch-track"><span class="switch-thumb"></span></span>
          </label>
        </div>`;
      list.appendChild(row);
    });
    list.querySelectorAll('[data-pack-toggle]').forEach((inp) => {
      inp.addEventListener('change', async (e) => {
        try {
          const res = await apiFetch('/api/hotwords/packs/toggle', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ id: inp.dataset.packToggle, enabled: e.target.checked }),
          });
          if (Array.isArray(res.packs)) renderHotwordPacks(res.packs);
        } catch (err) {
          showToast(String(err.message || err), 'err');
        }
      });
    });
    list.querySelectorAll('[data-pack-del]').forEach((btn) => {
      btn.addEventListener('click', async () => {
        try {
          const res = await apiFetch('/api/hotwords/packs/delete', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ id: btn.dataset.packDel }),
          });
          if (Array.isArray(res.packs)) renderHotwordPacks(res.packs);
          showToast(t('packs.deleted'), 'ok');
        } catch (err) {
          showToast(String(err.message || err), 'err');
        }
      });
    });
  }

  function bindEvents() {
    // Tabs
    document.querySelectorAll('.tab-btn').forEach((btn) => {
      btn.addEventListener('click', () => switchTab(btn.dataset.tab));
    });

    // Privacy firewall pill
    document.querySelectorAll('.fw-btn').forEach((btn) => {
      btn.addEventListener('click', () => switchPrivacyMode(btn.dataset.privacy));
    });

    // Theme & Language toggles
    $('themeToggleBtn').addEventListener('click', () => {
      state.theme = state.theme === 'dark' ? 'light' : 'dark';
      applyTheme();
      saveUiPrefs();
    });
    $('langToggleBtn').addEventListener('click', () => {
      state.lang = state.lang === 'zh-CN' ? 'en' : 'zh-CN';
      saveUiPrefs();
      applyI18n();
      renderHardwareAndOllama();
      loadHotwordPacks();
      setWsIndicator(state.ws && state.ws.readyState === WebSocket.OPEN ? 'live' : 'offline');
    });

    // Console Orb & Record Button
    bindHoldOrToggleControl($('prismOrbCanvas'));
    bindHoldOrToggleControl($('recordActionBtn'));
    $('cancelRecordBtn').addEventListener('click', cancelRecording);

    $('consoleAutoPasteSwitch').addEventListener('change', (e) => {
      patchConfig({ auto_paste: e.target.checked }, true);
    });
    if ($('consoleAsrSelect')) {
      $('consoleAsrSelect').addEventListener('change', (e) => {
        const mt = e.target.value;
        if (!mt) return;
        patchConfig({ active_model: mt }, false);
        showToast(state.lang === 'zh-CN' ? `已切换识别模型：${mt}` : `ASR model: ${mt}`, 'ok');
      });
    }
    if ($('consoleLlmSelect')) {
      $('consoleLlmSelect').addEventListener('change', (e) => {
        const val = String(e.target.value || '__RAW__');
        if (val === '__RAW__') {
          patchConfig({ llm_enabled: false }, false);
          showToast(state.lang === 'zh-CN' ? '已关闭润色 (原文直出)' : 'LLM polish disabled', 'ok');
        } else if (val.startsWith('ollama:')) {
          const model = val.slice('ollama:'.length);
          const preset = model.includes('e4b') ? 'gemma4_e4b' : 'gemma4_e2b';
          patchConfig({
            llm_enabled: true,
            llm_preset: preset,
            llm_base_url: 'http://127.0.0.1:11434/v1',
            llm_model: model,
          }, false);
          showToast(state.lang === 'zh-CN' ? `已切换润色模型：${model}` : `LLM model: ${model}`, 'ok');
        } else if (val.startsWith('custom:')) {
          patchConfig({ llm_enabled: true }, false);
        }
      });
    }

    // Polish mode chips
    document.querySelectorAll('#polishModeChips .chip').forEach((btn) => {
      btn.addEventListener('click', () => {
        patchConfig({ llm_polish_mode: btn.dataset.polish }, true);
      });
    });

    // Copy buttons
    $('copyFinalBtn').addEventListener('click', () => copyText(state.lastTranscript.final));
    $('copyRawBtn').addEventListener('click', () => copyText(state.lastTranscript.raw));

    // Gemma 4 & Ollama
    $('refreshOllamaBtn').addEventListener('click', refreshOllamaStatus);
    $('llmEnabledSwitch').addEventListener('change', (e) => {
      patchConfig({ llm_enabled: e.target.checked }, true);
    });
    ['llmBaseUrl', 'llmModel', 'llmCustomPrompt'].forEach((id) => {
      $(id).addEventListener('input', () => {
        state.llmFormDirty = true;
        if (id !== 'llmCustomPrompt') renderLlmPresets();
      });
    });
    $('clearApiKeyBtn').addEventListener('click', async () => {
      $('llmApiKey').value = '';
      try {
        await patchConfig({ llm_api_key: '' }, true);
        showToast(t('gemma.keyCleared'), 'ok', 1800);
      } catch (_) {
        // Handled
      }
    });
    $('saveLlmConfigBtn').addEventListener('click', saveLlmConfig);
    $('testLlmBtn').addEventListener('click', runLlmBenchmark);

    // Setup command copy buttons
    document.querySelectorAll('.copy-cmd-btn').forEach((btn) => {
      btn.addEventListener('click', () => copyText(btn.dataset.cmd));
    });

    // One-click desktop component install / start / Gemma 4 pull buttons
    const installOllamaBtn = $('installOllamaBtn');
    if (installOllamaBtn) {
      installOllamaBtn.addEventListener('click', async () => {
        try {
          state.modelProgress.ollama = { percent: 3, message: state.lang === 'zh-CN' ? '正在启动安装...' : 'Starting install...', active: true };
          renderHardwareAndOllama();
      loadHotwordPacks();
          await apiFetch('/api/ollama/install', { method: 'POST' });
          showToast(state.lang === 'zh-CN' ? '已在后台安装 Ollama' : 'Installing Ollama in background', 'ok', 2200);
        } catch (err) {
          showToast(String(err.message || err), 'error', 3500);
        }
      });
    }
    const startOllamaBtn = $('startOllamaBtn');
    if (startOllamaBtn) {
      startOllamaBtn.addEventListener('click', async () => {
        startOllamaBtn.disabled = true;
        try {
          const res = await apiFetch('/api/ollama/start', { method: 'POST' });
          if (res.ollama_status) state.ollamaStatus = res.ollama_status;
          renderHardwareAndOllama();
      loadHotwordPacks();
          showToast(res.ok ? (state.lang === 'zh-CN' ? 'Ollama 已启动' : 'Ollama started') : (state.lang === 'zh-CN' ? 'Ollama 启动失败' : 'Failed to start Ollama'), res.ok ? 'ok' : 'error', 2400);
        } catch (err) {
          showToast(String(err.message || err), 'error', 3500);
        } finally {
          startOllamaBtn.disabled = false;
        }
      });
    }
    document.querySelectorAll('.use-local-llm-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        const model = btn.dataset.model;
        const preset = btn.dataset.preset || 'gemma4_e2b';
        if (!model) return;
        patchConfig({
          llm_enabled: true,
          llm_preset: preset,
          llm_base_url: 'http://127.0.0.1:11434/v1',
          llm_model: model,
        }, false);
        showToast(state.lang === 'zh-CN' ? `已启用本地润色模型：${model}` : `Active local LLM: ${model}`, 'ok');
      });
    });
    document.querySelectorAll('.ollama-del-btn').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const model = btn.dataset.model;
        if (!model) return;
        if (state.deleteConfirmModel !== model) {
          state.deleteConfirmModel = model;
          renderHardwareAndOllama();
          setTimeout(() => {
            if (state.deleteConfirmModel === model) {
              state.deleteConfirmModel = null;
              renderHardwareAndOllama();
            }
          }, 4000);
          return;
        }
        state.deleteConfirmModel = null;
        try {
          const res = await apiFetch('/api/ollama/delete', {
            method: 'POST',
            body: JSON.stringify({ model }),
          });
          if (res && res.ollama_status) state.ollamaStatus = res.ollama_status;
          if (res && res.config) normalizeConfig(res.config);
          renderAll(false);
          showToast(`${t('toast.deleted')}${model}`, 'ok', 2200);
        } catch (err) {
          showToast(`${t('toast.errorPrefix')}${err.message || err}`, 'err', 3500);
        }
      });
    });
    document.querySelectorAll('.ollama-pull-btn').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const model = btn.dataset.model;
        if (!model) return;
        try {
          state.modelProgress[model] = { percent: 2, message: state.lang === 'zh-CN' ? `正在准备下载 ${model}...` : `Preparing ${model}...`, active: true };
          renderHardwareAndOllama();
      loadHotwordPacks();
          await apiFetch('/api/ollama/pull', {
            method: 'POST',
            body: JSON.stringify({ model }),
          });
          showToast(state.lang === 'zh-CN' ? `开始下载 ${model}` : `Pulling ${model}`, 'ok', 2200);
        } catch (err) {
          showToast(String(err.message || err), 'error', 3500);
        }
      });
    });

    // ASR model card delegation
    $('asrModelsGrid').addEventListener('click', (e) => {
      const btn = e.target.closest('button[data-action]');
      if (!btn || btn.disabled) return;
      handleModelAction(btn.dataset.action, btn.dataset.model, btn.dataset.source);
    });

    // Settings
    $('settingHotkey').addEventListener('change', (e) => {
      patchConfig({ hotkey: e.target.value }, false);
    });
    document.querySelectorAll('#settingCaptureMode .seg-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        patchConfig({ capture_mode: btn.dataset.mode }, false);
      });
    });
    $('settingSoundCues').addEventListener('change', (e) => {
      patchConfig({ sound_cues: e.target.checked }, false);
    });
    $('settingAutoPaste').addEventListener('change', (e) => {
      patchConfig({ auto_paste: e.target.checked }, false);
    });
    if ($('settingVulkan')) {
      $('settingVulkan').addEventListener('change', (e) => {
        patchConfig({ use_vulkan: e.target.checked }, false);
      });
    }
    if ($('settingArabicDigits')) {
      $('settingArabicDigits').addEventListener('change', (e) => {
        patchConfig({ force_arabic_digits: e.target.checked }, false);
      });
    }
    if ($('consoleAutoVadSwitch')) {
      $('consoleAutoVadSwitch').addEventListener('change', (e) => {
        patchConfig({ auto_vad: e.target.checked }, false);
      });
    }
    if ($('consoleContinuousSwitch')) {
      $('consoleContinuousSwitch').addEventListener('change', (e) => {
        const on = e.target.checked;
        patchConfig(on ? { vad_continuous: true, auto_vad: true } : { vad_continuous: false }, false);
      });
    }
    if ($('settingAutoVad')) {
      $('settingAutoVad').addEventListener('change', (e) => {
        patchConfig({ auto_vad: e.target.checked }, false);
      });
    }
    if ($('settingVadContinuous')) {
      $('settingVadContinuous').addEventListener('change', (e) => {
        patchConfig({ vad_continuous: e.target.checked }, false);
      });
    }
    if ($('settingVadSilenceMs')) {
      $('settingVadSilenceMs').addEventListener('change', (e) => {
        const v = Math.max(500, Math.min(4000, Number(e.target.value) || 1800));
        e.target.value = String(v);
        patchConfig({ vad_silence_ms: v }, false);
      });
    }
    if ($('settingVadThreshold')) {
      $('settingVadThreshold').addEventListener('change', (e) => {
        const v = Math.max(0.003, Math.min(0.12, Number(e.target.value) || 0.008));
        e.target.value = String(v);
        patchConfig({ vad_threshold: v }, false);
      });
    }
    document.querySelectorAll('#uiModeSwitch .seg-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        const nextMode = btn.dataset.uiMode === 'pro' ? 'pro' : 'simple';
        state.config.ui_mode = nextMode;
        renderUiMode();
        patchConfig({ ui_mode: nextMode }, true);
      });
    });
    if ($('simpleCardStreaming')) {
      $('simpleCardStreaming').addEventListener('click', async () => {
        const st = state.modelsStatus && state.modelsStatus.paraformer_streaming;
        if (!st || !st.installed) {
          try {
            state.modelProgress.paraformer_streaming = { percent: 1, message: 'Starting...', active: true };
            renderUiMode();
            await apiFetch('/api/models/download', {
              method: 'POST',
              body: JSON.stringify({ model_type: 'paraformer_streaming', source: 'modelscope' }),
            });
            showToast(state.lang === 'zh-CN' ? '正在下载精简流式模型（226 MB）' : 'Downloading streaming model (226 MB)', 'ok');
          } catch (err) {
            showToast(String(err.message || err), 'err');
          }
          return;
        }
        await patchConfig({ active_model: 'paraformer_streaming', auto_vad: true, vad_silence_ms: 1800, vad_threshold: 0.008, auto_paste: true, capture_mode: 'toggle', llm_enabled: false }, false);
        showToast(state.lang === 'zh-CN' ? '已启用精简流式：边说边打入光标处，停顿 1.8s 自动结束' : 'Streaming enabled: live cursor typing + 1.8s auto-stop', 'ok');
      });
    }
    if ($('simpleCardAccurate')) {
      $('simpleCardAccurate').addEventListener('click', async () => {
        const vkOk = Boolean(state.hardware && state.hardware.vulkan_available);
        const targetModel = vkOk && state.modelsStatus && state.modelsStatus.qwen3_17b_vulkan && state.modelsStatus.qwen3_17b_vulkan.installed
          ? 'qwen3_17b_vulkan'
          : (state.modelsStatus && state.modelsStatus.sensevoice && state.modelsStatus.sensevoice.installed ? 'sensevoice' : 'paraformer');
        await patchConfig({ active_model: targetModel, use_vulkan: vkOk, auto_vad: true, vad_silence_ms: 1800, vad_threshold: 0.008, auto_paste: true, capture_mode: 'toggle' }, false);
        showToast(state.lang === 'zh-CN' ? `已切换为精确模式 (${targetModel})` : `Switched to Accurate mode (${targetModel})`, 'ok');
      });
    }
    if ($('settingHotwords')) {
      let hwTimer = null;
      $('settingHotwords').addEventListener('input', (e) => {
        clearTimeout(hwTimer);
        hwTimer = setTimeout(() => {
          patchConfig({ hotwords: e.target.value }, true);
        }, 450);
      });
    }
    if ($('resetHotwordsBtn')) {
      $('resetHotwordsBtn').addEventListener('click', () => {
        const def = state.defaultHotwords || '';
        if ($('settingHotwords')) $('settingHotwords').value = def;
        patchConfig({ hotwords: def }, false);
      });
    }
    if ($('uploadPackBtn') && $('packFileInput')) {
      $('uploadPackBtn').addEventListener('click', () => $('packFileInput').click());
      $('packFileInput').addEventListener('change', async (e) => {
        const file = e.target.files && e.target.files[0];
        e.target.value = '';
        if (!file) return;
        try {
          const content = await file.text();
          const res = await apiFetch('/api/hotwords/packs/import', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ filename: file.name, content }),
          });
          if (Array.isArray(res.packs)) renderHotwordPacks(res.packs);
          showToast(`${t('packs.imported')}: ${res.pack ? res.pack.name : file.name}`, 'ok');
        } catch (err) {
          showToast(String(err.message || err), 'err');
        }
      });
    }
    if ($('downloadPackTplBtn')) {
      $('downloadPackTplBtn').addEventListener('click', () => {
        const tpl = {
          id: 'my-domain-pack',
          name: state.lang === 'zh-CN' ? '我的专业词库' : 'My Domain Pack',
          version: '1.0.0',
          description: state.lang === 'zh-CN' ? '自定义高频词与专有名词' : 'Custom domain terms and proper nouns',
          author: 'user',
          words: ['示例术语', '专有名词', 'OpenWrt', 'ImmortalWrt', 'R4S'],
        };
        const blob = new Blob([JSON.stringify(tpl, null, 2)], { type: 'application/json;charset=utf-8' });
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = 'hotword-pack-template.json';
        a.click();
        URL.revokeObjectURL(a.href);
      });
    }
    loadHotwordPacks();
    $('clearHistoryBtn').addEventListener('click', handleClearHistory);
  }

  // ==================== INIT ====================
  function init() {
    loadUiPrefs();
    applyTheme();
    buildWaveformBars();
    bindEvents();
    applyI18n();
    setupOrbCanvas();
    loadState(true);
    connectWebSocket();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
