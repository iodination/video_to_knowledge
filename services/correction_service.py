# -*- coding: utf-8 -*-
"""
文本纠正服务

职责：
- 读取/写入 corrected.txt
- 管理纠正状态（state 2 → 3）
- 提供片段列表（state >= 2）
- 返回下一个待纠正片段

加载规则：
- state=2：加载 original.txt，编辑器可编辑
- state=3：加载 corrected.txt，编辑器可编辑
- state=4/5：加载 corrected.txt，编辑器只读
- state=-1：异常
"""
import os

import config
from utils import file_utils
from utils.logger import log_info, log_success, log_error
from services import state_service


def get_correction_list(root_path):
    """
    获取所有可纠正片段列表（state >= 2）
    返回：{total, pending, items}
    """
    all_states = state_service.get_all_states()
    items = []
    pending = 0
    for fid in sorted(all_states.keys()):
        state = all_states[fid]
        if state >= config.STATE_TRANSCRIBED or state == config.STATE_ABNORMAL:
            items.append({
                "id": fid,
                "state": state,
                "state_text": state_service.get_state_text(state),
                "icon": state_service.get_state_icon(state),
                "failure_reason": state_service.get_failure_reason(fid),
            })
            if state == config.STATE_TRANSCRIBED:
                pending += 1

    return {
        "total": len(items),
        "pending": pending,
        "items": items,
    }


def load_text(root_path, folder_id):
    """
    加载片段文本
    返回：
    {
        content: 文本内容,
        state: 当前状态,
        mode: "editable" / "readonly",
        label: 标注文字（临时编辑/已纠正文本/已蒸馏只读）
    }
    """
    if not file_utils.is_valid_folder_id(folder_id):
        return {"success": False, "error": "编号格式非法"}

    state = state_service.get_state(folder_id)
    folder_path = os.path.join(root_path, folder_id)

    if state == config.STATE_ABNORMAL:
        return {"success": False, "error": "状态异常，无法加载", "state": state}

    # state=2：加载 original.txt
    if state == config.STATE_TRANSCRIBED:
        original_path = os.path.join(folder_path, "original.txt")
        try:
            with open(original_path, "r", encoding="utf-8") as f:
                content = f.read()
        except Exception as e:
            return {"success": False, "error": f"读取 original.txt 失败: {e}", "state": state}
        return {
            "success": True,
            "content": content,
            "state": state,
            "mode": "editable",
            "label": "临时编辑 (temp) —— 基于 original.txt 副本",
        }

    # state=3：加载 corrected.txt
    if state == config.STATE_CORRECTED:
        corrected_path = os.path.join(folder_path, "corrected.txt")
        try:
            with open(corrected_path, "r", encoding="utf-8") as f:
                content = f.read()
        except Exception as e:
            return {"success": False, "error": f"读取 corrected.txt 失败: {e}", "state": state}
        return {
            "success": True,
            "content": content,
            "state": state,
            "mode": "editable",
            "label": "已纠正文本",
        }

    # state=4/5：只读
    if state in (config.STATE_DISTILLED, config.STATE_FROZEN):
        corrected_path = os.path.join(folder_path, "corrected.txt")
        try:
            with open(corrected_path, "r", encoding="utf-8") as f:
                content = f.read()
        except Exception as e:
            return {"success": False, "error": f"读取 corrected.txt 失败: {e}", "state": state}
        return {
            "success": True,
            "content": content,
            "state": state,
            "mode": "readonly",
            "label": "🔒 已蒸馏 — 只读模式",
        }

    # state=6/7/8 等
    return {"success": False, "error": f"当前状态({state_service.get_state_text(state)})不支持加载", "state": state}


def save_corrected(root_path, folder_id, content):
    """
    保存纠正后的文本
    - 校验 state：4/5 拒绝
    - 写入 corrected.txt
    - 若 state=2，更新为 3
    - 返回下一个待纠正片段编号
    """
    if not file_utils.is_valid_folder_id(folder_id):
        return {"success": False, "error": "编号格式非法"}

    state = state_service.get_state(folder_id)
    if state in (config.STATE_DISTILLED, config.STATE_FROZEN):
        return {"success": False, "error": "该片段已蒸馏/冻结，不可修改"}
    if state == config.STATE_ABNORMAL:
        return {"success": False, "error": "状态异常"}

    folder_path = os.path.join(root_path, folder_id)
    corrected_path = os.path.join(folder_path, "corrected.txt")

    try:
        # 原子写入 corrected.txt
        tmp_path = corrected_path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            f.write(content)
        os.replace(tmp_path, corrected_path)
    except Exception as e:
        return {"success": False, "error": f"写入 corrected.txt 失败: {e}"}

    # 若 state=2，更新为 3
    if state == config.STATE_TRANSCRIBED:
        state_service.update_state(folder_id, config.STATE_CORRECTED)

    log_success(f"已生成/更新 corrected.txt (编号: {folder_id})")

    # 查找下一个待纠正片段
    next_id = get_next_pending(folder_id)
    all_states = state_service.get_all_states()
    all_done = not any(s == config.STATE_TRANSCRIBED for s in all_states.values())

    return {
        "success": True,
        "next_id": next_id,
        "all_done": all_done,
    }


def get_next_pending(folder_id):
    """
    获取下一个待纠正片段编号（按编号升序，查找第一个 state=2 的片段）
    无则返回 None
    """
    all_states = state_service.get_all_states()
    for fid in sorted(all_states.keys()):
        if fid > folder_id and all_states[fid] == config.STATE_TRANSCRIBED:
            return fid
    # 从头找
    for fid in sorted(all_states.keys()):
        if all_states[fid] == config.STATE_TRANSCRIBED:
            return fid
    return None
