# -*- coding: utf-8 -*-
"""
文本纠正路由

API 接口：
- GET  /api/correction/list            获取纠正片段列表
- GET  /api/correction/load/<folder_id>  加载片段文本
- POST /api/correction/save            保存纠正文本
- GET  /api/correction/audio/<folder_id>  获取音频文件（流式响应）
"""
import os
from flask import Blueprint, request, jsonify, send_file

import config
from services import correction_service, state_service
from utils import file_utils
from utils.logger import log_info

correction_bp = Blueprint("correction", __name__)


@correction_bp.route("/api/correction/list")
def correction_list():
    """获取纠正片段列表（state >= 2）"""
    root = state_service.get_root()
    if not root:
        return jsonify({"success": False, "error": "请先选择根目录"}), 400
    result = correction_service.get_correction_list(root)
    return jsonify({"success": True, **result})


@correction_bp.route("/api/correction/load/<folder_id>")
def correction_load(folder_id):
    """
    加载片段文本
    - state=2：返回 original.txt，标记为待纠正
    - state=3：返回 corrected.txt，标记为已纠正
    - state=4/5：返回 corrected.txt，标记为已蒸馏（只读）
    """
    root = state_service.get_root()
    if not root:
        return jsonify({"success": False, "error": "请先选择根目录"}), 400

    if not file_utils.is_valid_folder_id(folder_id):
        return jsonify({"success": False, "error": "编号格式非法"}), 400

    result = correction_service.load_text(root, folder_id)
    return jsonify(result)


@correction_bp.route("/api/correction/save", methods=["POST"])
def correction_save():
    """
    保存纠正文本
    请求体：{folder_id: "000003", content: "..."}
    - state=4/5 拒绝
    - 写入 corrected.txt
    - 若 state=2，更新为 3
    - 返回下一个待纠正片段编号
    """
    root = state_service.get_root()
    if not root:
        return jsonify({"success": False, "error": "请先选择根目录"}), 400

    data = request.get_json() or {}
    folder_id = data.get("folder_id", "")
    content = data.get("content", "")

    if not file_utils.is_valid_folder_id(folder_id):
        return jsonify({"success": False, "error": "编号格式非法"}), 400

    result = correction_service.save_corrected(root, folder_id, content)
    return jsonify(result)


@correction_bp.route("/api/correction/audio/<folder_id>")
def correction_audio(folder_id):
    """
    获取音频文件（流式响应，供 HTML5 音频播放器加载）
    """
    root = state_service.get_root()
    if not root:
        return jsonify({"success": False, "error": "请先选择根目录"}), 400

    if not file_utils.is_valid_folder_id(folder_id):
        return jsonify({"success": False, "error": "编号格式非法"}), 400

    # 路径安全校验
    audio_path = file_utils.safe_join(root, folder_id, "recording.wav")
    if not audio_path or not os.path.exists(audio_path):
        return jsonify({"success": False, "error": "音频文件不存在"}), 404

    return send_file(audio_path, mimetype="audio/wav")
