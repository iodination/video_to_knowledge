# -*- coding: utf-8 -*-
"""
抖音音频蒸馏助手 - 全局配置文件
所有路径、模型、阈值、服务参数集中管理
"""
import os
from dotenv import load_dotenv

# ==============================================================================
# 基础路径配置
# ==============================================================================
# 根目录（由用户在前端选择，None 表示未设置）
ROOT_DIR = None

# 临时文件目录（相对根目录）
TEMP_DIR = "temp"

# 蒸馏结果默认存放目录（相对根目录）
DISTILLED_DIR = "distilled_results"

# 脚本目录（项目同级）
SCRIPTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scripts")

# 回收目录（编号重排/删除合并备份）
TRASH_DIR = "_trash"

# ==============================================================================
# 状态枚举（与 state.txt 格式规范保持一致）
# ==============================================================================
STATE_PENDING = 0          # 待录制：有 recording.wav，未转录
STATE_RECORDING = 1        # 录制中：仅内存，不写磁盘
STATE_TRANSCRIBED = 2      # 已转录：有 original.txt
STATE_CORRECTED = 3        # 已纠正：有 corrected.txt
STATE_DISTILLED = 4        # 已蒸馏：蒸馏结果已生成
STATE_FROZEN = 5           # 已冻结：手动冻结
STATE_TRANSCRIBING = 6     # 转录中：faster-whisper 处理中
STATE_DISTILLING = 7       # 蒸馏中：distiller.py 处理中
STATE_FAILED = 8           # 失败：重试耗尽，需手动重试
STATE_ABNORMAL = -1        # 异常：状态文件缺失或损坏

# ==============================================================================
# scrcpy 配置
# ==============================================================================
# SCRCPY_PATH 可填可执行文件名（依赖 PATH）或绝对路径，例如：
#   SCRCPY_PATH = "scrcpy"                       # 依赖系统 PATH
#   SCRCPY_PATH = r"D:\Tools\scrcpy\scrcpy.exe"  # 绝对路径（Windows）
#   SCRCPY_PATH = "/opt/scrcpy/scrcpy"           # 绝对路径（Linux/macOS）
SCRCPY_PATH = r"D:\Tools\scrcpy-win64-v4.1\scrcpy.exe"
SCRCPY_RECORD_FILE = "scrcpy_raw.mkv"   # scrcpy 原始输出文件名（MKV格式，强杀进程也不损坏）
AUDIO_FORMAT = "wav"

# ==============================================================================
# ADB 无线连接配置（红米K70等设备 USB 不稳定时改用无线）
# ==============================================================================
# 设备 IP（手机「无线调试」详情页显示的 IP，同一 WiFi 下通常稳定）
# 端口每次手机重启会变，留空则不自动重连，仅检测当前 adb devices
ADB_DEVICE_IP = "192.168.101.8"
ADB_DEVICE_PORT = "39919"               # 无线调试端口（手机重启后可能变化）
ADB_AUTO_RECONNECT = True               # 启动录制前自动尝试 adb connect
ADB_CONNECT_TIMEOUT = 5                 # 单次 adb connect 超时（秒）

# ==============================================================================
# ffmpeg 配置
# ==============================================================================
# FFMPEG_PATH 可填可执行文件名（依赖 PATH）或绝对路径，例如：
#   FFMPEG_PATH = "ffmpeg"                        # 依赖系统 PATH
#   FFMPEG_PATH = r"D:\Tools\ffmpeg\bin\ffmpeg.exe"  # 绝对路径（Windows）
FFMPEG_PATH = r"D:\Tools\ffmpeg-9.0-essentials_build\ffmpeg-9.0-essentials_build\bin\ffmpeg.exe"

# ==============================================================================
# Whisper 配置（faster-whisper）
# ==============================================================================
# 模型路径：可填 HuggingFace 模型名（如 "base"，需联网下载）
# 或填本地目录绝对路径（如 r"D:\Models\faster-whisper-base"，离线可用）
WHISPER_MODEL = r"D:\Models\faster-whisper-large-v3"
WHISPER_LANGUAGE = "zh"
WHISPER_DEVICE = "cuda"                  # auto / cpu / cuda（RTX 4060 + CUDA 12.x 已就绪）
WHISPER_COMPUTE_TYPE = "float16"         # GPU 用 float16 最快且省显存；CPU 用 int8
WHISPER_TIMEOUT = 300                   # 单片段转录超时（秒）
WHISPER_MAX_RETRIES = 1                 # 转录失败重试次数

# 反幻觉配置（抑制水印重复幻觉与末尾乱码）
WHISPER_VAD_FILTER = True                    # 启用 VAD 过滤非语音段（静音/背景音）
WHISPER_CONDITION_ON_PREV = False            # 关闭前文条件，切断重复循环（关键）
WHISPER_NO_SPEECH_THRESH = 0.6               # 静音段阈值，高于此概率判定为非语音
WHISPER_COMPRESSION_RATIO_THRESH = 2.4       # 压缩比阈值，超过则判定为重复幻觉并丢弃

# ==============================================================================
# 蒸馏 LLM 配置（支持本地 Ollama 或外接 API）
# ==============================================================================
# LLM 提供方开关：
#   "ollama"  —— 本地 Ollama（默认，符合项目纯本地定位）
#   "openai"  —— OpenAI 兼容接口（含 DeepSeek、Moonshot 等兼容 OpenAI 协议的服务）
#   "qwen"    —— 阿里通义千问 DashScope
#   "zhipu"   —— 智谱 GLM
# 切换为外接 API 时，需同时在下方填写对应 API_KEY / API_URL / MODEL
LLM_PROVIDER = "deepseek"

# Ollama 配置（默认 provider）
OLLAMA_URL = "http://localhost:11434"
OLLAMA_MODEL = "qwen2:7b"
OLLAMA_TIMEOUT = 60                     # 单次推理超时（秒）
OLLAMA_MAX_RETRIES = 1                  # 失败重试次数
OLLAMA_RETRY_DELAY = 2                  # 重试间隔（秒）
OLLAMA_TEMPERATURE = 0.3                # 温度参数（偏低保证输出稳定）
OLLAMA_NUM_PREDICT = 2048               # 最大生成 token 数
OLLAMA_HEALTH_TIMEOUT = 5               # 健康检查超时（秒）

# 外接 API 通用配置（LLM_PROVIDER != "ollama" 时生效）
# OpenAI 兼容接口：可指向官方 / DeepSeek / Moonshot 等
load_dotenv(override=True)

DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL")

LLM_API_KEY = DEEPSEEK_API_KEY                        # API 密钥（外接 API 必填）
LLM_API_URL = DEEPSEEK_BASE_URL                       # 接口端点，如 https://api.openai.com/v1/chat/completions
LLM_API_MODEL = "deepseek-v4-flash"                      # 模型名，如 gpt-4o-mini / deepseek-chat / qwen-plus / glm-4
LLM_API_TIMEOUT = 60                    # 单次推理超时（秒）
LLM_API_MAX_RETRIES = 1                 # 失败重试次数
LLM_API_RETRY_DELAY = 2                 # 重试间隔（秒）
LLM_API_TEMPERATURE = 0.3               # 温度参数
LLM_API_MAX_TOKENS = 2048               # 最大生成 token 数

# ==============================================================================
# 音频分割配置（pydub）
# ==============================================================================
SILENCE_THRESH = -40                    # 静音阈值 (dBFS)
MIN_SILENCE_LEN = 3000                  # 最小静音时长（毫秒），大于3秒才切分
SEEK_STEP = 10                          # 检测步进（毫秒）
MIN_SEGMENT_LEN = 1000                  # 最小片段时长（毫秒），过短合并到前一段

# 转码后 WAV 规格
WAV_SAMPLE_RATE = 16000                 # 16kHz
WAV_CHANNELS = 1                        # 单声道
WAV_SAMPLE_FMT = "s16"                  # 16bit

# ==============================================================================
# 蒸馏失败暂停阈值
# ==============================================================================
DISTILL_CONSECUTIVE_FAIL_LIMIT = 3      # 连续失败次数上限，达到后暂停

# ==============================================================================
# 服务器配置
# ==============================================================================
HOST = "127.0.0.1"
PORT = 5000
DEBUG = False

# 日志保留条数（内存）
LOG_MAX_ENTRIES = 1000

# 路径安全：编号正则
FOLDER_ID_PATTERN = r'^\d{6}$'

# ==============================================================================
# 蒸馏提示词模板（固定，用户只读查看）
# ==============================================================================
PROMPT_TEMPLATE = """你是一个专业的内容分析师。请对以下文本进行深度信息提取。

请按以下维度进行分析：
1. 核心观点：该内容的核心结论或主要论点
2. 方法论/操作步骤：具体的执行方法或流程步骤
3. 金句语录：值得摘录的精彩表述
4. 行动号召：引导听众/观众做什么

输出格式要求：
- 第一行：用一句话（不超过30字）概括全文
- 后续内容：按维度逐一输出，每个维度前用"维度名称："作为标识
- 各维度内容之间用空行分隔

以下是待分析的文本：
{text}"""
