# -*- coding: utf-8 -*-
"""
录制分割路由

API 接口：
- GET  /api/recording/status              获取录制状态
- POST /api/recording/start               开始录制
- POST /api/recording/stop                停止录制（自动触发转录）
- GET  /api/recording/clips               获取片段列表
- POST /api/recording/clips/delete        删除片段
- POST /api/recording/clips/merge         合并片段
- GET  /api/recording/transcription/progress  获取转录进度
- POST /api/recording/transcription/retry     重试转录失败片段
- GET  /api/recording/next-number         获取下一个起始编号
"""
import os
from flask import Blueprint, request, jsonify

import config
from services import recording_service, transcription_service, state_service
from utils import file_utils
from utils.logger import log_info, log_error

recording_bp = Blueprint("recording", __name__)


def _require_root():
    root = state_service.get_root()
    if not root:
        return None, jsonify({"success": False, "error": "请先选择根目录"}), 400
    return root, None, None


@recording_bp.route("/api/recording/status")
def recording_status():
    """获取录制状态"""
    root = state_service.get_root()
    status = recording_service.get_recording_status()
    next_number = file_utils.get_next_folder_number(root) if root else "000001"
    return jsonify({
        "success": True,
        "is_recording": status["is_recording"],
        "duration": status["duration"],
        "current_id": status["current_id"],
        "is_post_processing": status["is_post_processing"],
        "next_number": next_number,
    })


@recording_bp.route("/api/recording/start", methods=["POST"])
def recording_start():
    """开始录制"""
    root = state_service.get_root()
    if not root:
        return jsonify({"success": False, "error": "请先选择根目录"}), 400

    # 健康检查：scrcpy 和 ffmpeg 必须可用
    from services import health_service
    health = health_service.check_health()
    if not health["scrcpy"]["available"]:
        return jsonify({"success": False, "error": "scrcpy 未安装或不在 PATH"}), 400
    if not health["ffmpeg"]["available"]:
        return jsonify({"success": False, "error": "ffmpeg 未安装或不在 PATH"}), 400

    # ADB 设备检测：先尝试自动重连，仍失败再返回错误
    from services import adb_service
    device_ok, device_msg = adb_service.ensure_device_connected()
    if not device_ok:
        return jsonify({"success": False, "error": f"Android 设备未连接: {device_msg}"}), 400

    success = recording_service.start_recording(root)
    if success:
        return jsonify({"success": True, "message": "录制已开始"})
    return jsonify({"success": False, "error": "录制启动失败"}), 500


@recording_bp.route("/api/recording/stop", methods=["POST"])
def recording_stop():
    """停止录制（自动触发转录）"""
    success = recording_service.stop_recording()
    if success:
        return jsonify({
            "success": True,
            "message": "录制已停止，正在后处理",
            "transcription_started": True,
        })
    return jsonify({"success": False, "error": "停止录制失败"}), 500


@recording_bp.route("/api/recording/clips")
def recording_clips():
    """获取片段列表"""
    root = state_service.get_root()
    if not root:
        return jsonify({"success": False, "error": "请先选择根目录"}), 400
    clips = recording_service.get_clips_list(root)
    return jsonify({"success": True, "clips": clips})


@recording_bp.route("/api/recording/clips/delete", methods=["POST"])
def recording_clips_delete():
    """
    删除片段
    请求体：{folder_id: "000007"}
    """
    root = state_service.get_root()
    if not root:
        return jsonify({"success": False, "error": "请先选择根目录"}), 400

    data = request.get_json() or {}
    folder_id = data.get("folder_id", "")
    if not file_utils.is_valid_folder_id(folder_id):
        return jsonify({"success": False, "error": "编号格式非法"}), 400

    result = recording_service.delete_clip(root, folder_id)
    return jsonify(result)


@recording_bp.route("/api/recording/clips/merge", methods=["POST"])
def recording_clips_merge():
    """
    合并片段
    请求体：{folder_ids: ["000007", "000008", "000009"]}
    """
    root = state_service.get_root()
    if not root:
        return jsonify({"success": False, "error": "请先选择根目录"}), 400

    data = request.get_json() or {}
    folder_ids = data.get("folder_ids", [])
    if not isinstance(folder_ids, list) or len(folder_ids) < 2:
        return jsonify({"success": False, "error": "至少选择两个片段才能合并"}), 400

    result = recording_service.merge_clips(root, folder_ids)
    return jsonify(result)


@recording_bp.route("/api/recording/transcription/progress")
def recording_transcription_progress():
    """获取转录进度"""
    progress = transcription_service.get_transcription_progress()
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
        "running": progress["running"],
        "done": progress["done"],
    })


@recording_bp.route("/api/recording/transcription/retry", methods=["POST"])
def recording_transcription_retry():
    """
    重试转录失败片段
    请求体：{folder_id: "000007"}
    """
    root = state_service.get_root()
    if not root:
        return jsonify({"success": False, "error": "请先选择根目录"}), 400

    data = request.get_json() or {}
    folder_id = data.get("folder_id", "")
    if not file_utils.is_valid_folder_id(folder_id):
        return jsonify({"success": False, "error": "编号格式非法"}), 400

    result = transcription_service.retry_transcription(folder_id)
    return jsonify(result)


@recording_bp.route("/api/recording/next-number")
def recording_next_number():
    """获取下一个起始编号"""
    root = state_service.get_root()
    if not root:
        return jsonify({"success": False, "error": "请先选择根目录"}), 400
    next_num = file_utils.get_next_folder_number(root)
    return jsonify({"success": True, "next_number": next_num})
