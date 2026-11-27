# 抖音音频蒸馏助手（video_to_knowledge）

> 纯本地、零抓取、全流程的音频内容处理工具：**录音 → 转写 → 人工纠正 → AI 蒸馏 → 结构化知识产物**。

把手机上播放的音频录下来，自动转成文字，让人工做一遍轻量校对，再由大模型提炼成可检索、可复用的知识条目。整个链路只发生在你自己的机器上——不下载视频、不解析平台接口、不绕过任何限制。

---

## 设计原则

| 原则 | 含义 |
|---|---|
| **零抓取** | 不做任何平台接口逆向、不下载音视频流；音频来自 `scrcpy` 录制本机播放的声音，等价于“用录音笔录扬声器” |
| **纯本地** | 转写模型（faster-whisper）与文件存储全部在本地；只有蒸馏这一步会把**文本**发给可配置的 LLM 端点 |
| **可断点** | 每个条目的处理进度是一个显式状态（0–8），任意时刻中断都能从上次状态继续 |
| **人工在环** | 转写结果必须经过人工纠正环节才能进入蒸馏，避免把 ASR 错误蒸馏成“知识” |
| **产物优先** | 蒸馏输出的是带编号的结构化文件，而不是一段不可复用的聊天记录 |

## 功能

- **录制**：基于 `scrcpy` + `ADB` 录制手机端播放的音频，按条目切分，写入 `recording.wav`
- **转写**：`faster-whisper` 本地模型（默认 CPU/GPU 自适应），输出 `original.txt`
- **纠正**：Web 界面逐条校对，保存为 `corrected.txt`，与原文并存以便对照
- **蒸馏**：调用 LLM 把纠正稿提炼成结构化知识，由 `scripts/distiller.py` 驱动，输出到 `distilled_results/`
- **状态机驱动**：编号重排、批量重试、失败隔离、冻结保护（详见下表）
- **健康检查**：`services/health_service.py` 统一探测 ADB、模型、磁盘与 LLM 端点可用性

## 处理状态

| 状态值 | 名称 | 磁盘特征 |
|---|---|---|
| `0` | 待录制 | 已有 `recording.wav`，未转录 |
| `1` | 录制中 | 仅内存，不写盘 |
| `2` | 已转录 | 有 `original.txt` |
| `3` | 已纠正 | 有 `corrected.txt` |
| `4` | 已蒸馏 | 蒸馏结果已生成 |
| `5` | 已冻结 | 手动冻结，跳过批处理 |
| `6` | 转录中 | faster-whisper 处理中 |
| `7` | 蒸馏中 | distiller 处理中 |
| `8` | 失败 | 重试耗尽，需手动重试 |
| `-1` | 异常 | 状态文件缺失或损坏 |

## 快速开始

### 1. 环境要求

- Python 3.10+
- [scrcpy](https://github.com/Genymobile/scrcpy) 与 `adb`（仅录制功能需要，需在 `PATH` 中或于 `config.py` 指定绝对路径）
- 可选：[Ollama](https://ollama.com/) 本地推理服务，或在 `.env` 中配置任意 OpenAI 兼容端点

### 2. 安装依赖

```bash
pip install -r requirements.txt
```

### 3. 配置密钥

```bash
copy .env.example .env     # Windows
cp .env.example .env       # macOS / Linux
```

编辑 `.env`，填入你的 `DEEPSEEK_API_KEY` 与 `DEEPSEEK_BASE_URL`。`.env` 已被 `.gitignore` 排除，不会被提交。

### 4. 启动

```bash
python app.py
```

浏览器访问 <http://127.0.0.1:5000>。

Windows 下也可直接用 `start_server.bat`（脚本内置 conda 环境激活，按需修改文件头部的 `CONDA_ROOT` / `CONDA_ENV`）。

## 目录结构

```
video_to_knowledge/
├── app.py                  # Flask 入口，注册蓝图与启动参数
├── config.py               # 全局配置：路径、模型、阈值、状态枚举
├── requirements.txt
├── start_server.bat        # Windows 一键启动（conda）
├── start_server.sh         # macOS / Linux 启动脚本
├── routes/                 # HTTP 路由层
│   ├── recording_routes.py
│   ├── correction_routes.py
│   ├── distillation_routes.py
│   └── system_routes.py
├── services/               # 业务服务层
│   ├── adb_service.py          # ADB 设备与文件搬运
│   ├── audio_service.py        # 音频切分、格式转换（pydub）
│   ├── recording_service.py    # scrcpy 录制生命周期
│   ├── transcription_service.py# faster-whisper 转写
│   ├── correction_service.py   # 纠正稿读写与差异
│   ├── distillation_service.py # 蒸馏编排
│   ├── state_service.py        # 状态机与状态文件
│   └── health_service.py       # 依赖健康探测
├── utils/                  # 缓存、文件工具、日志
├── scripts/
│   └── distiller.py        # 独立可执行的蒸馏脚本
├── static/  templates/     # 前端资源
├── 原型文档/                # 需求与设计文档（架构、时序、线程模型、接口规范）
├── 产品与汇报文档/          # 项目汇报与验收材料
└── 改进建议/                # P2 / P3 迭代计划
```

## 架构概览

```
浏览器 (Jinja2 + 原生 JS)
        │  HTTP / JSON
        ▼
   routes/  ── 只做参数校验与响应封装
        │
        ▼
   services/ ── 状态机 + 设备/音频/模型编排
        │
        ├──► scrcpy / adb   （录制与搬运）
        ├──► faster-whisper （本地转写）
        ├──► distiller.py   （LLM 蒸馏，子进程）
        └──► state.txt      （条目状态持久化）
```

设计文档见 `原型文档/项目完整架构与交互体系.txt`、`原型文档/录制分割数据流时序图.txt`、`原型文档/线程模型图.txt`。

## 隐私说明

- 音频、转写稿、蒸馏结果全部保存在你选择的本地根目录，本工具不上传任何音视频文件。
- 唯一的外发内容是**蒸馏阶段发送给 LLM 端点的文本**；若使用本地 Ollama，则全程不出本机。
- 仓库不含任何密钥；`.env` 通过 `.gitignore` 排除，示例见 `.env.example`。

## 免责声明

本项目仅用于个人对**自己有权收听的内容**做本地整理与学习记录，不提供也不鼓励任何形式的平台内容抓取、破解或再分发。请遵守你所使用平台的服务条款与当地法律。

## License

MIT
