# -*- coding: utf-8 -*-
"""
状态管理服务（核心模块）

职责：
- 管理所有编号文件夹的状态（state.txt）
- 维护内存缓存 state_cache（Dict[str, int]）和 failure_reason_cache
- 提供状态查询/更新接口
- 严格线程安全：所有读写操作在 threading.RLock 保护下执行

关键约束（来自项目硬约束）：
1. state=1（录制中）仅存在于内存缓存，不写入磁盘
2. state.txt 写入采用"写临时文件 + os.replace"原子写法
3. update_state 遵循"先写磁盘 → 再更新缓存"顺序，全过程在锁内
4. 启动时崩溃恢复：state=6 回退为 0，state=7 回退为 3
5. get_all_states 返回字典副本，不返回原始引用
"""
import os
import threading

import config
from utils import file_utils
from utils.logger import log_info, log_warning, log_error


# 模块级共享状态
_lock = threading.RLock()
state_cache = {}              # Dict[str, int]  编号 -> 状态编号
failure_reason_cache = {}     # Dict[str, str]  编号 -> 失败原因代码
_root_dir = None              # 当前根目录


# 状态显示文字
_STATE_TEXT = {
    config.STATE_PENDING: "待录制",
    config.STATE_RECORDING: "录制中",
    config.STATE_TRANSCRIBED: "已转录",
    config.STATE_CORRECTED: "已纠正",
    config.STATE_DISTILLED: "已蒸馏",
    config.STATE_FROZEN: "已冻结",
    config.STATE_TRANSCRIBING: "转录中",
    config.STATE_DISTILLING: "蒸馏中",
    config.STATE_FAILED: "失败",
    config.STATE_ABNORMAL: "异常",
}

# 状态图标
_STATE_ICON = {
    config.STATE_PENDING: "⏸",
    config.STATE_RECORDING: "●",
    config.STATE_TRANSCRIBED: "📄",
    config.STATE_CORRECTED: "✅",
    config.STATE_DISTILLED: "🔒",
    config.STATE_FROZEN: "🔒",
    config.STATE_TRANSCRIBING: "⏳",
    config.STATE_DISTILLING: "⏳",
    config.STATE_FAILED: "❌",
    config.STATE_ABNORMAL: "❌",
}


def set_root(root_path):
    """设置根目录（仅记录，不触发扫描；扫描由 init_cache 完成）"""
    global _root_dir
    with _lock:
        _root_dir = root_path


def get_root():
    with _lock:
        return _root_dir


def get_state_text(state):
    return _STATE_TEXT.get(state, "未知")


def get_state_icon(state):
    return _STATE_ICON.get(state, "?")


def init_cache(root_path):
    """
    扫描根目录下所有编号文件夹，读取 state.txt 构建内存缓存
    - 无 state.txt 的降级推断
    - state=6 回退为 0，state=7 回退为 3
    - 清理残留 state.txt.tmp
    返回缓存字典副本
    """
    global _root_dir, state_cache, failure_reason_cache
    with _lock:
        _root_dir = root_path
        state_cache = {}
        failure_reason_cache = {}

        # 清理残留临时文件
        file_utils.cleanup_tmp_state_files(root_path)

        folders = file_utils.get_numbered_folders(root_path)
        for fid in folders:
            folder_path = os.path.join(root_path, fid)
            content = file_utils.read_state_file(folder_path)
            state = file_utils.parse_state(content)

            if state == config.STATE_ABNORMAL:
                # 降级推断
                state = file_utils.infer_state_by_files(folder_path)
                log_warning(f"编号 {fid} 无 state.txt，降级推断为 state={state}")

            # 崩溃恢复：中间状态回退
            if state == config.STATE_TRANSCRIBING:
                file_utils.write_state_atomic(folder_path, "0")
                state = config.STATE_PENDING
                log_warning(f"编号 {fid} 上次转录中断，已回退为待录制")
            elif state == config.STATE_DISTILLING:
                file_utils.write_state_atomic(folder_path, "3")
                state = config.STATE_CORRECTED
                log_warning(f"编号 {fid} 上次蒸馏中断，已回退为已纠正")
            elif state == config.STATE_FAILED:
                # 失败状态保留，记录原因
                reason = file_utils.read_failure_reason(folder_path)
                if reason:
                    failure_reason_cache[fid] = reason

            state_cache[fid] = state

        log_info(f"状态缓存初始化完成，共 {len(state_cache)} 个片段")
        return state_cache.copy()


def get_state(folder_id):
    """从内存缓存获取指定编号的状态（线程安全）"""
    with _lock:
        return state_cache.get(folder_id, config.STATE_ABNORMAL)


def get_failure_reason(folder_id):
    """获取失败原因代码"""
    with _lock:
        return failure_reason_cache.get(folder_id, "")


def get_all_states():
    """获取全部状态缓存副本"""
    with _lock:
        return state_cache.copy()


def update_state(folder_id, new_state, reason="", skip_disk=False):
    """
    更新指定编号的状态
    - 先写磁盘 state.txt（原子写），再更新内存缓存
    - state=1（录制中）不写磁盘（skip_disk=True 也跳过）
    - state=8 时写入 "8:reason"
    - 全过程在 _lock 保护下

    参数：
        folder_id: 6 位编号
        new_state: 新状态编号
        reason: 失败原因（仅 state=8 时使用）
        skip_disk: 跳过磁盘写入（仅 state=1 时使用）
    返回：成功 True / 失败 False
    """
    with _lock:
        # state=1 始终不写磁盘
        if new_state == config.STATE_RECORDING:
            skip_disk = True

        if not skip_disk and _root_dir:
            folder_path = os.path.join(_root_dir, folder_id)
            try:
                if new_state == config.STATE_FAILED:
                    content = f"8:{reason}" if reason else "8:unknown"
                else:
                    content = str(new_state)
                file_utils.write_state_atomic(folder_path, content)
            except Exception as e:
                log_error(f"写入 state.txt 失败 {folder_id}: {e}")
                return False

        # 更新缓存
        state_cache[folder_id] = new_state
        if new_state == config.STATE_FAILED:
            failure_reason_cache[folder_id] = reason or "unknown"
        else:
            failure_reason_cache.pop(folder_id, None)
        return True


def remove_state(folder_id):
    """从缓存移除指定编号（删除/合并时调用）"""
    with _lock:
        state_cache.pop(folder_id, None)
        failure_reason_cache.pop(folder_id, None)


def rename_state(old_id, new_id):
    """重命名缓存 key（编号重排时调用）"""
    with _lock:
        if old_id in state_cache:
            state_cache[new_id] = state_cache.pop(old_id)
        if old_id in failure_reason_cache:
            failure_reason_cache[new_id] = failure_reason_cache.pop(old_id)


def refresh_cache():
    """重新扫描磁盘，刷新内存缓存"""
    with _lock:
        if not _root_dir:
            return {}
        return init_cache(_root_dir)


def get_state_list_with_text():
    """获取带文字/图标的状态列表（用于前端列表展示）"""
    with _lock:
        result = []
        for fid in sorted(state_cache.keys()):
            state = state_cache[fid]
            result.append({
                "id": fid,
                "state": state,
                "state_text": get_state_text(state),
                "icon": get_state_icon(state),
                "failure_reason": failure_reason_cache.get(fid, ""),
            })
        return result
