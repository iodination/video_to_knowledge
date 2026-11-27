# -*- coding: utf-8 -*-
"""
文件系统工具
- 路径安全校验（编号正则 + realpath 防越界）
- 原子写入 state.txt
- 编号文件夹扫描
- _trash 回收目录管理
"""
import os
import re
import shutil
import time

import config


# 编号正则
_FOLDER_ID_RE = re.compile(config.FOLDER_ID_PATTERN)


def is_valid_folder_id(folder_id):
    """校验编号格式：6 位数字"""
    return bool(_FOLDER_ID_RE.match(str(folder_id)))


def is_path_within(child_path, parent_path):
    """
    校验 child_path 是否在 parent_path 内（防目录穿越）
    使用 realpath 解析后比较前缀
    """
    try:
        parent_real = os.path.realpath(parent_path)
        child_real = os.path.realpath(child_path)
        # 确保 child 是 parent 自身或其子路径
        return child_real == parent_real or child_real.startswith(parent_real + os.sep)
    except Exception:
        return False


def safe_join(root_path, *parts):
    """
    安全拼接路径，自动校验最终路径在 root_path 内
    返回 realpath 后的绝对路径；越界返回 None
    """
    if not root_path:
        return None
    target = os.path.realpath(os.path.join(root_path, *parts))
    if not is_path_within(target, root_path):
        return None
    return target


def get_numbered_folders(root_path):
    """
    扫描根目录下所有 6 位数字编号文件夹，返回排序后的列表
    仅返回目录名（不包含路径）
    """
    if not root_path or not os.path.isdir(root_path):
        return []
    result = []
    try:
        for name in os.listdir(root_path):
            if _FOLDER_ID_RE.match(name) and os.path.isdir(os.path.join(root_path, name)):
                result.append(name)
    except Exception:
        return []
    result.sort()
    return result


def get_next_folder_number(root_path):
    """
    获取下一个可用编号（最大编号 + 1，空目录返回 1）
    返回 6 位字符串，如 "000006"
    """
    folders = get_numbered_folders(root_path)
    if not folders:
        return "000001"
    max_num = int(folders[-1])
    return f"{max_num + 1:06d}"


def write_state_atomic(folder_path, state_content):
    """
    原子写入 state.txt：写临时文件 state.txt.tmp + os.replace 重命名
    state_content: 字符串（如 "0" / "8:distill"）
    """
    state_file = os.path.join(folder_path, "state.txt")
    tmp_file = os.path.join(folder_path, "state.txt.tmp")
    with open(tmp_file, "w", encoding="utf-8") as f:
        f.write(state_content)
    os.replace(tmp_file, state_file)


def read_state_file(folder_path):
    """
    读取 state.txt 原始内容（已 strip）
    文件不存在返回 None
    """
    state_file = os.path.join(folder_path, "state.txt")
    if not os.path.exists(state_file):
        return None
    try:
        with open(state_file, "r", encoding="utf-8") as f:
            return f.read().strip()
    except Exception:
        return None


def parse_state(content):
    """
    解析 state.txt 内容，返回状态编号
    失败状态返回 8
    非法返回 -1
    """
    if content is None or content == "":
        return -1
    if content.startswith("8:"):
        return 8
    try:
        state = int(content)
        if 0 <= state <= 7:
            return state
        return -1
    except ValueError:
        return -1


def read_failure_reason(folder_path):
    """
    读取 state=8 时的失败原因代码
    非失败状态返回 ""
    """
    content = read_state_file(folder_path)
    if content and content.startswith("8:"):
        return content[2:]
    return ""


def infer_state_by_files(folder_path):
    """
    降级推断：根据现有文件推断状态
    优先级：corrected.txt > original.txt > recording.wav > 不显示(-1)
    """
    if os.path.exists(os.path.join(folder_path, "corrected.txt")):
        return config.STATE_CORRECTED
    if os.path.exists(os.path.join(folder_path, "original.txt")):
        return config.STATE_TRANSCRIBED
    if os.path.exists(os.path.join(folder_path, "recording.wav")):
        return config.STATE_PENDING
    return config.STATE_ABNORMAL


def cleanup_tmp_state_files(root_path):
    """
    启动时清理每个编号文件夹下残留的 state.txt.tmp
    """
    for folder_id in get_numbered_folders(root_path):
        folder_path = os.path.join(root_path, folder_id)
        tmp_file = os.path.join(folder_path, "state.txt.tmp")
        if os.path.exists(tmp_file):
            try:
                os.remove(tmp_file)
            except Exception:
                pass


def get_audio_duration_ms(audio_path):
    """获取音频时长（毫秒），失败返回 0"""
    try:
        from pydub import AudioSegment
        audio = AudioSegment.from_file(audio_path)
        return len(audio)
    except Exception:
        return 0


def format_duration(ms):
    """毫秒转 HH:MM:SS"""
    if ms <= 0:
        return "00:00:00"
    total_sec = int(ms // 1000)
    h = total_sec // 3600
    m = (total_sec % 3600) // 60
    s = total_sec % 60
    return f"{h:02d}:{m:02d}:{s:02d}"


def move_to_trash(root_path, folder_ids, op_tag="delete"):
    """
    将指定的编号文件夹移入 _trash/ 回收目录（用于删除/合并的备份）
    op_tag: 操作标识，用于命名子目录（delete / merge）
    返回 {folder_id: trash_subpath} 映射
    """
    trash_root = os.path.join(root_path, config.TRASH_DIR)
    os.makedirs(trash_root, exist_ok=True)
    timestamp = time.strftime("%Y%m%d_%H%M%S")
    backup_dir = os.path.join(trash_root, f"{op_tag}_{timestamp}")
    os.makedirs(backup_dir, exist_ok=True)

    mapping = {}
    for fid in folder_ids:
        src = os.path.join(root_path, fid)
        dst = os.path.join(backup_dir, fid)
        if os.path.isdir(src):
            try:
                shutil.move(src, dst)
                mapping[fid] = dst
            except Exception:
                pass
    return mapping


def renumber_folders(root_path, start_from=1):
    """
    重排编号文件夹：从 start_from 开始连续编号
    将现有编号文件夹按升序重命名为连续编号
    返回 {old_id: new_id} 映射
    """
    folders = get_numbered_folders(root_path)
    mapping = {}
    # 先全部重命名为临时名，避免冲突
    temp_names = []
    for i, fid in enumerate(folders):
        tmp_name = f"_tmp_{i:06d}"
        src = os.path.join(root_path, fid)
        dst = os.path.join(root_path, tmp_name)
        try:
            os.rename(src, dst)
            temp_names.append((tmp_name, fid))
        except Exception:
            temp_names.append((fid, fid))

    # 再从 start_from 开始重命名
    for i, (tmp_name, old_id) in enumerate(temp_names):
        new_id = f"{start_from + i:06d}"
        src = os.path.join(root_path, tmp_name)
        dst = os.path.join(root_path, new_id)
        try:
            os.rename(src, dst)
            mapping[old_id] = new_id
        except Exception:
            mapping[old_id] = old_id
    return mapping


def ensure_dir(path):
    """确保目录存在，不存在则创建"""
    if path:
        os.makedirs(path, exist_ok=True)
    return path


def is_dir_writable(path):
    """检查目录是否可写"""
    if not path:
        return False
    try:
        os.makedirs(path, exist_ok=True)
        test_file = os.path.join(path, ".write_test")
        with open(test_file, "w") as f:
            f.write("1")
        os.remove(test_file)
        return True
    except Exception:
        return False
