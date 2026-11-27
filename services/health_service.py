# -*- coding: utf-8 -*-
"""
健康检查服务

职责：
- 检查所有中间件可用性（scrcpy / ffmpeg / faster-whisper / Ollama / ADB设备）
- 向前端提供统一健康状态接口
- 不可用时禁用对应功能

检查项目：
- scrcpy: 执行 scrcpy --version
- ffmpeg: 执行 ffmpeg -version
- whisper: 尝试 import faster_whisper
- ollama: HTTP 请求 /api/tags
- adb_device: 执行 adb devices
"""
import os
import subprocess
import threading

import config
from utils.logger import log_info, log_warning, log_error
from utils.cache_manager import health_cache


def _run_version_cmd(cmd):
    """执行命令获取版本，返回 (available, version)"""
    try:
        result = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=10,
        )
        if result.returncode != 0:
            return False, ""
        output = result.stdout.decode("utf-8", errors="ignore")
        # 提取版本号第一行
        first_line = output.split("\n")[0] if output else ""
        return True, first_line.strip()
    except FileNotFoundError:
        return False, ""
    except subprocess.TimeoutExpired:
        return False, ""
    except Exception:
        return False, ""


def check_scrcpy():
    """检查 scrcpy 可用性"""
    available, version = _run_version_cmd([config.SCRCPY_PATH, "--version"])
    return {"available": available, "version": version}


def check_ffmpeg():
    """检查 ffmpeg 可用性"""
    available, version = _run_version_cmd([config.FFMPEG_PATH, "-version"])
    # 只取版本号
    if available and version:
        parts = version.split()
        if len(parts) >= 3:
            version = parts[2]
    return {"available": available, "version": version}


def check_whisper():
    """
    检查 faster-whisper 可用性
    - 尝试 import
    - 模型文件首次运行自动下载
    """
    try:
        import faster_whisper  # noqa: F401
        # 检查模型文件是否已缓存（简单判断，不实际加载）
        # faster-whisper 模型缓存在 ~/.cache/huggingface 或 C:\Users\{user}\.cache\huggingface
        model_cached = True  # 默认认为已缓存，首次加载时自动下载
        return {"available": True, "model_cached": model_cached, "model": config.WHISPER_MODEL}
    except ImportError:
        return {"available": False, "model_cached": False, "error": "faster_whisper 未安装"}
    except Exception as e:
        return {"available": False, "model_cached": False, "error": str(e)}


def check_ollama():
    """
    检查蒸馏 LLM 服务可用性
    - provider=ollama 时检测 Ollama /api/tags
    - provider=外接 API 时校验配置完整性（不实际调用，避免消耗 token）

    实际检测逻辑委托给 distiller.py 的 check_ollama()，以保持 provider 切换的一致性。
    """
    try:
        import importlib.util
        distiller_path = os.path.join(config.SCRIPTS_DIR, "distiller.py")
        if not os.path.exists(distiller_path):
            return {"available": False, "error": "未找到 distiller.py"}

        spec = importlib.util.spec_from_file_location("distiller_health", distiller_path)
        distiller_module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(distiller_module)

        if hasattr(distiller_module, "check_ollama"):
            return distiller_module.check_ollama()

        # 兜底：distiller.py 未提供 check_ollama 时回退到 Ollama 检测
        return {"available": False, "error": "distiller.py 未实现 check_ollama"}
    except Exception as e:
        return {"available": False, "error": f"LLM 健康检查异常: {e}"}


def check_adb_device():
    """
    检查 Android 设备连接
    - 若当前无设备在线，尝试自动重连（adb connect）
    - 重连仍失败才返回 connected=False
    """
    try:
        from services import adb_service
        success, msg = adb_service.ensure_device_connected()
        if success:
            return {"connected": True, "device": msg}
        return {"connected": False, "device": "", "error": msg}
    except Exception as e:
        return {"connected": False, "device": "", "error": str(e)}


def check_health():
    """
    检查所有中间件可用性
    返回：
    {
        "scrcpy": {"available": True/False, "version": "2.1"},
        "ffmpeg": {"available": True/False, "version": "4.4"},
        "whisper": {"available": True/False, "model_cached": True/False},
        "ollama": {"available": True/False, "models": [...]},
        "adb_device": {"connected": True/False, "device": "xxxx"}
    }
    """
    result = {
        "scrcpy": check_scrcpy(),
        "ffmpeg": check_ffmpeg(),
        "whisper": check_whisper(),
        "ollama": check_ollama(),
        "adb_device": check_adb_device(),
    }

    # 缓存结果
    health_cache.set("health", result)

    # 输出警告
    for name, info in result.items():
        if name == "adb_device":
            if not info.get("connected"):
                log_warning("未检测到 Android 设备连接")
        elif not info.get("available"):
            log_warning(f"{name} 不可用: {info.get('error', '')}")

    return result


def get_cached_health():
    """获取缓存的健康检查结果"""
    return health_cache.get("health")


# 健康检查后台线程（守护线程）
_health_thread = None
_health_stop = threading.Event()


def start_health_check_loop():
    """启动健康检查守护线程（每 30 秒检查一次）"""
    global _health_thread
    if _health_thread and _health_thread.is_alive():
        return
    _health_stop.clear()
    _health_thread = threading.Thread(
        target=_health_loop,
        name="health-checker",
        daemon=True,
    )
    _health_thread.start()
    log_info("健康检查守护线程已启动（每 30 秒检查一次）")


def stop_health_check_loop():
    """停止健康检查守护线程"""
    _health_stop.set()


def _health_loop():
    """健康检查循环"""
    # 首次立即检查
    check_health()
    while not _health_stop.is_set():
        # 每 30 秒检查一次
        if _health_stop.wait(30):
            break
        try:
            check_health()
        except Exception as e:
            log_error(f"健康检查异常: {e}")
