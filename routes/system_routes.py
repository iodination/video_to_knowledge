# -*- coding: utf-8 -*-
"""
系统路由

API 接口：
- GET  /                       返回 index.html
- GET  /api/health             健康检查（中间件可用性）
- GET  /api/status             系统状态（根目录、缓存、脚本加载）
- POST /api/root/select        弹出文件夹选择对话框（独立线程）
- POST /api/root/set           手动设置根目录
- GET  /api/root/refresh       刷新状态缓存
- GET  /api/logs               获取日志列表
- POST /api/logs/clear         清空日志
- POST /api/ollama/pull        拉取 Ollama 模型
"""
import os
import threading
import subprocess

from flask import Blueprint, request, jsonify, current_app

import config
from services import state_service, health_service
from utils import file_utils
from utils.logger import get_logs, clear_logs, log_info, log_success, log_error

system_bp = Blueprint("system", __name__)

# 文件夹选择对话框的线程通信
_dialog_lock = threading.Lock()
_dialog_result = {"path": None, "processing": False}


def _require_root():
    """检查根目录是否已设置，未设置返回错误响应"""
    root = state_service.get_root()
    if not root:
        return None, jsonify({"success": False, "error": "请先选择根目录"}), 400
    return root, None, None


@system_bp.route("/api/health")
def health():
    """
    健康检查接口
    检查所有中间件可用性：scrcpy / ffmpeg / faster-whisper / Ollama / ADB设备
    """
    result = health_service.check_health()
    return jsonify({
        "success": True,
        "health": result,
    })


@system_bp.route("/api/status")
def status():
    """返回系统状态"""
    root = state_service.get_root()
    return jsonify({
        "success": True,
        "root_path": root,
        "states": state_service.get_all_states(),
        "distiller_loaded": _check_distiller_exists(),
    })


def _check_distiller_exists():
    """检查 distiller.py 是否存在"""
    distiller_path = os.path.join(config.SCRIPTS_DIR, "distiller.py")
    return os.path.exists(distiller_path)


@system_bp.route("/api/root/select", methods=["POST"])
def root_select():
    """
    弹出文件夹选择对话框（在独立线程中执行 tkinter，避免阻塞 Flask）
    前端发起请求后轮询 /api/root/select/result 获取结果
    """
    with _dialog_lock:
        if _dialog_result["processing"]:
            return jsonify({"success": False, "error": "已有选择对话框在运行"})
        _dialog_result["processing"] = True
        _dialog_result["path"] = None

    def _dialog():
        try:
            import tkinter as tk
            from tkinter import filedialog
            root = tk.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            path = filedialog.askdirectory(title="选择根目录")
            root.destroy()
            with _dialog_lock:
                _dialog_result["path"] = path
                _dialog_result["processing"] = False
        except Exception as e:
            log_error(f"文件夹选择对话框异常: {e}")
            with _dialog_lock:
                _dialog_result["path"] = None
                _dialog_result["processing"] = False

    thread = threading.Thread(target=_dialog, name="folder-dialog", daemon=True)
    thread.start()

    return jsonify({"success": True, "message": "文件夹选择对话框已启动"})


@system_bp.route("/api/root/select/result")
def root_select_result():
    """获取文件夹选择结果（轮询接口）"""
    with _dialog_lock:
        if _dialog_result["processing"]:
            return jsonify({"success": True, "status": "processing"})
        path = _dialog_result["path"]
        if path:
            return jsonify({"success": True, "status": "done", "root_path": path})
        return jsonify({"success": True, "status": "cancelled"})


@system_bp.route("/api/root/set", methods=["POST"])
def root_set():
    """
    手动设置根目录
    请求体：{root_path: "/path/to/root"}
    """
    data = request.get_json() or {}
    root_path = data.get("root_path", "").strip()

    if not root_path:
        return jsonify({"success": False, "error": "根目录路径不能为空"}), 400

    # 路径合法性校验
    root_path = os.path.realpath(root_path)
    if not os.path.isdir(root_path):
        return jsonify({"success": False, "error": "路径不存在或不是目录"}), 400

    # 防止选择系统敏感目录
    system_dirs = [os.path.sep, "C:\\Windows", "C:\\Program Files", "/usr", "/bin"]
    for sd in system_dirs:
        if root_path == os.path.realpath(sd) or root_path.rstrip(os.path.sep) == sd.rstrip(os.path.sep):
            return jsonify({"success": False, "error": "不允许选择系统目录"}), 400

    # 初始化缓存
    states = state_service.init_cache(root_path)
    log_success(f"根目录已设置: {root_path}")
    return jsonify({
        "success": True,
        "root_path": root_path,
        "states": states,
    })


@system_bp.route("/api/root/refresh")
def root_refresh():
    """刷新状态缓存"""
    root = state_service.get_root()
    if not root:
        return jsonify({"success": False, "error": "请先选择根目录"}), 400
    states = state_service.refresh_cache()
    log_info("状态缓存已刷新")
    return jsonify({"success": True, "states": states})


@system_bp.route("/api/logs")
def logs():
    """获取日志列表"""
    return jsonify({"success": True, "logs": get_logs()})


@system_bp.route("/api/logs/clear", methods=["POST"])
def logs_clear():
    """清空日志"""
    clear_logs()
    return jsonify({"success": True})


@system_bp.route("/api/ollama/pull", methods=["POST"])
def ollama_pull():
    """
    拉取 Ollama 模型（异步执行）
    请求体：{model: "qwen2:7b"}
    """
    data = request.get_json() or {}
    model = data.get("model", config.OLLAMA_MODEL)
    try:
        subprocess.Popen(
            ["ollama", "pull", model],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        log_info(f"正在下载模型 {model}")
        return jsonify({"success": True, "message": f"正在下载模型 {model}"})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)})
