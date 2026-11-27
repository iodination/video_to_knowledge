# -*- coding: utf-8 -*-
"""
蒸馏提取路由

API 接口：
- GET  /api/distillation/list               获取蒸馏片段列表
- POST /api/distillation/output_dir/set     设置存放目录
- POST /api/distillation/start              开始蒸馏
- POST /api/distillation/continue           继续蒸馏（暂停恢复）
- POST /api/distillation/stop               停止蒸馏
- GET  /api/distillation/progress           获取蒸馏进度
- GET  /api/distillation/result/<folder_id>  加载蒸馏结果
- POST /api/distillation/retry              重试蒸馏失败片段
- GET  /api/distillation/prompt             获取提示词模板（只读展示）
"""
import os
from flask import Blueprint, request, jsonify

import config
from services import distillation_service, state_service
from utils import file_utils
from utils.logger import log_info

distillation_bp = Blueprint("distillation", __name__)

# 蒸馏结果存放目录（运行时维护）
_output_dir = None
_output_dir_lock = None


def _get_output_dir():
    """获取存放目录，未设置时返回默认值"""
    global _output_dir
    if _output_dir:
        return _output_dir
    root = state_service.get_root()
    if root:
        return os.path.join(root, config.DISTILLED_DIR)
    return None


def _set_output_dir(path):
    global _output_dir
    _output_dir = path


@distillation_bp.route("/api/distillation/list")
def distillation_list():
    """获取蒸馏片段列表"""
    root = state_service.get_root()
    if not root:
        return jsonify({"success": False, "error": "请先选择根目录"}), 400
    result = distillation_service.get_distillation_list(root)
    return jsonify({
        "success": True,
        **result,
        "output_dir": _get_output_dir(),
    })


@distillation_bp.route("/api/distillation/output_dir/set", methods=["POST"])
def distillation_output_dir_set():
    """
    设置存放目录
    请求体：{output_dir: "/path/to/output"}
    """
    data = request.get_json() or {}
    output_dir = data.get("output_dir", "").strip()
    if not output_dir:
        return jsonify({"success": False, "error": "存放目录不能为空"}), 400

    output_dir = os.path.realpath(output_dir)
    # 路径安全：禁止系统目录
    system_dirs = [os.path.sep, "C:\\Windows", "C:\\Program Files", "/usr", "/bin"]
    for sd in system_dirs:
        if output_dir == os.path.realpath(sd):
            return jsonify({"success": False, "error": "不允许选择系统目录"}), 400

    # 如目录不存在，自动创建
    try:
        os.makedirs(output_dir, exist_ok=True)
    except Exception as e:
        return jsonify({"success": False, "error": f"创建目录失败: {e}"}), 400

    _set_output_dir(output_dir)
    log_info(f"蒸馏存放目录已设置: {output_dir}")
    return jsonify({"success": True, "output_dir": output_dir})


@distillation_bp.route("/api/distillation/start", methods=["POST"])
def distillation_start():
    """
    开始蒸馏
    请求体：{folder_ids: ["000003", "000004"]}
    """
    root = state_service.get_root()
    if not root:
        return jsonify({"success": False, "error": "请先选择根目录"}), 400

    data = request.get_json() or {}
    folder_ids = data.get("folder_ids", [])
    if not isinstance(folder_ids, list) or not folder_ids:
        return jsonify({"success": False, "error": "请至少选择一个待蒸馏片段"}), 400

    # 校验编号格式
    for fid in folder_ids:
        if not file_utils.is_valid_folder_id(fid):
            return jsonify({"success": False, "error": f"编号格式非法: {fid}"}), 400

    output_dir = _get_output_dir()
    if not output_dir:
        return jsonify({"success": False, "error": "请先设置存放目录"}), 400

    result = distillation_service.start_distillation(folder_ids, output_dir)
    return jsonify(result)


@distillation_bp.route("/api/distillation/continue", methods=["POST"])
def distillation_continue():
    """继续蒸馏（暂停恢复）"""
    result = distillation_service.continue_distillation()
    return jsonify(result)


@distillation_bp.route("/api/distillation/stop", methods=["POST"])
def distillation_stop():
    """停止蒸馏"""
    result = distillation_service.stop_distillation()
    return jsonify(result)


@distillation_bp.route("/api/distillation/progress")
def distillation_progress():
    """获取蒸馏进度"""
    progress = distillation_service.get_distillation_progress()
    total = progress["total"]
    processed = progress["processed"]
    percentage = int(processed / total * 100) if total > 0 else 0
    return jsonify({
        "success": True,
        "total": total,
        "processed": processed,
        "current": progress["current"],
        "percentage": percentage,
        "failed": progress["failed"],
        "status": progress["status"],
        "running": progress["running"],
        "paused": progress["paused"],
        "done": progress["done"],
        "error": progress.get("error", ""),
    })


@distillation_bp.route("/api/distillation/result/<folder_id>")
def distillation_result(folder_id):
    """加载蒸馏结果"""
    if not file_utils.is_valid_folder_id(folder_id):
        return jsonify({"success": False, "error": "编号格式非法"}), 400

    output_dir = _get_output_dir()
    if not output_dir:
        return jsonify({"success": False, "error": "请先设置存放目录"}), 400

    result = distillation_service.load_distilled_result(folder_id, output_dir)
    return jsonify({"success": True, **result})


@distillation_bp.route("/api/distillation/retry", methods=["POST"])
def distillation_retry():
    """
    重试蒸馏失败片段
    请求体：{folder_id: "000007"}
    """
    data = request.get_json() or {}
    folder_id = data.get("folder_id", "")
    if not file_utils.is_valid_folder_id(folder_id):
        return jsonify({"success": False, "error": "编号格式非法"}), 400

    output_dir = _get_output_dir()
    if not output_dir:
        return jsonify({"success": False, "error": "请先设置存放目录"}), 400

    result = distillation_service.retry_distillation(folder_id, output_dir)
    return jsonify(result)


@distillation_bp.route("/api/distillation/prompt")
def distillation_prompt():
    """获取提示词模板（只读展示）"""
    # 展示时 {text} 替换为占位提示
    display_prompt = config.PROMPT_TEMPLATE.replace("{text}", "（待分析文本将自动插入此处）")
    return jsonify({
        "success": True,
        "prompt": display_prompt,
        "raw_prompt": config.PROMPT_TEMPLATE,
    })
