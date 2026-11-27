# -*- coding: utf-8 -*-
"""
录制控制服务

职责：
- 启动/停止 scrcpy 录制手机音频（子进程）
- 停止后调用 ffmpeg 转码为 16kHz/mono WAV
- 调用 pydub 静音检测 + 分割
- 为每个片段创建编号文件夹，写入 state=0
- 自动触发转录任务

数据流（来自原型文档"录制分割数据流时序图"）：
  scrcpy → temp/scrcpy_raw.mp4 → ffmpeg → temp/raw_recording.wav →
  pydub 静音检测 → 分割 → 编号文件夹/recording.wav + state.txt(0) →
  触发转录线程

线程模型：
- T1: scrcpy 子进程（subprocess.Popen，非 Python 线程）
- T2+T3: 后处理线程（转码 + 分割，threading.Thread, daemon=False）
"""
import os
import time
import threading
import subprocess

import config
from utils import file_utils
from utils.logger import log_info, log_success, log_warning, log_error
from services import state_service, audio_service, transcription_service, adb_service


# 录制状态（受 _lock 保护）
_lock = threading.Lock()
_recording_state = {
    "is_recording": False,           # 是否正在录制
    "scrcpy_proc": None,             # scrcpy 子进程句柄
    "start_time": None,              # 录制开始时间戳
    "current_folder_id": None,       # 当前录制片段编号（实时分割用，本方案停止后分割，固定为起始编号）
    "is_post_processing": False,     # 是否正在后处理（转码+分割）
    "raw_mp4_path": None,            # scrcpy 原始输出路径
}


def _get_state():
    with _lock:
        return dict(_recording_state)


def _set_state(**kwargs):
    with _lock:
        _recording_state.update(kwargs)


def start_recording(root_path, callback=None):
    """
    启动 scrcpy 录制音频
    - 命令：scrcpy --no-video --record={输出文件}
    - 输出 MP4/MKV 容器，停止后由 ffmpeg 转码
    返回：启动成功 True / 失败 False
    """
    state = _get_state()
    if state["is_recording"]:
        log_warning("已有录制任务正在运行")
        return False

    if not root_path:
        log_error("未设置根目录")
        return False

    # 启动录制前自动确保 ADB 设备在线（必要时自动重连无线设备）
    device_ok, device_serial = adb_service.ensure_device_connected()
    if not device_ok:
        log_error(f"ADB 设备不可用: {device_serial}")
        return False
    log_info(f"ADB 设备就绪: {device_serial}")

    # 准备 temp 目录
    temp_dir = os.path.join(root_path, config.TEMP_DIR)
    os.makedirs(temp_dir, exist_ok=True)
    raw_mp4 = os.path.join(temp_dir, config.SCRCPY_RECORD_FILE)

    # 启动 scrcpy 子进程
    try:
        cmd = [
            config.SCRCPY_PATH,
            "-s", device_serial,                # 指定具体设备 serial，避免多设备歧义
            "--no-video",                       # 不录视频，只录音频
            "--no-playback",                    # 不播放镜像，纯录制模式
            f"--record={raw_mp4}",
        ]
        log_info(f"scrcpy 启动命令: {' '.join(cmd)}")
        # Windows: 创建独立进程组，以便后续发送 CTRL_BREAK_EVENT 优雅停止
        # scrcpy 收到 Ctrl+C 会正常退出并刷盘，避免缓冲区数据丢失
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,       # 保留 stdin，停止时关闭它触发 scrcpy 自然退出
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=creationflags,
        )
    except FileNotFoundError:
        log_error(f"scrcpy 未安装或不在 PATH: {config.SCRCPY_PATH}")
        return False
    except Exception as e:
        log_error(f"scrcpy 启动失败: {e}")
        return False

    # 检查进程是否立即退出（设备未连接等）
    # scrcpy 启动需要时间初始化设备连接
    time.sleep(3)
    if proc.poll() is not None:
        # scrcpy 的版本横幅在 stderr 开头，真正错误在末尾，取尾部500字符
        stderr = proc.stderr.read().decode("utf-8", errors="ignore")[-500:] if proc.stderr else ""
        log_error(f"scrcpy 启动后立即退出（末尾500字符）: {stderr}")
        return False

    # 启动成功后，检查文件是否开始生成（5秒后应有数据写入）
    time.sleep(3)
    if os.path.exists(raw_mp4):
        log_info(f"录制文件开始生成: {raw_mp4} ({os.path.getsize(raw_mp4)} bytes)")
    else:
        log_warning(f"录制文件尚未生成: {raw_mp4}（可能仍在初始化）")

    _set_state(
        is_recording=True,
        scrcpy_proc=proc,
        start_time=time.time(),
        raw_mp4_path=raw_mp4,
        is_post_processing=False,
    )
    log_info("录制已开始（scrcpy --no-video）")
    return True


def stop_recording():
    """
    停止录制
    1. 终止 scrcpy 子进程（SIGTERM）
    2. 启动后处理线程：ffmpeg 转码 → pydub 分割 → 创建编号文件夹 → 触发转录
    返回：成功 True / 失败 False
    """
    state = _get_state()
    if not state["is_recording"]:
        log_warning("当前未在录制")
        return False

    proc = state["scrcpy_proc"]
    raw_mp4 = state["raw_mp4_path"]

    # 优雅停止 scrcpy，确保缓冲区数据刷盘
    # 多层策略：关闭stdin → Ctrl+Break → terminate → kill
    import signal as _signal
    try:
        # 步骤1: 关闭 stdin，scrcpy 检测到 EOF 会自然退出
        if proc.stdin:
            try:
                proc.stdin.close()
            except Exception:
                pass
        # 等待 2 秒让 scrcpy 自然退出（刷盘缓冲区）
        try:
            proc.wait(timeout=2)
            log_info("scrcpy 已通过 stdin 关闭自然退出")
        except subprocess.TimeoutExpired:
            # 步骤2: 发送 CTRL_BREAK_EVENT（Windows）或 SIGTERM（Linux）
            # 这相当于 Ctrl+C，scrcpy 会正常退出并写完文件
            try:
                if os.name == "nt":
                    os.kill(proc.pid, _signal.CTRL_BREAK_EVENT)
                else:
                    proc.terminate()
                log_info("已发送停止信号，等待 scrcpy 刷盘退出...")
                proc.wait(timeout=8)
                log_info("scrcpy 已正常退出")
            except subprocess.TimeoutExpired:
                # 步骤3: 超时后强制终止
                log_warning("scrcpy 未响应停止信号，强制终止")
                proc.kill()
                proc.wait(timeout=3)
    except Exception as e:
        log_error(f"停止 scrcpy 进程异常: {e}")

    # 给文件系统一点时间刷新（Windows 上关闭文件后可能延迟可见）
    time.sleep(0.5)

    # 验证录制文件是否生成
    if not os.path.exists(raw_mp4):
        log_error(f"录制文件未生成: {raw_mp4}（scrcpy 可能未成功录制）")
        _set_state(
            is_recording=False,
            scrcpy_proc=None,
            is_post_processing=False,
        )
        return False

    log_info(f"录制文件已生成: {raw_mp4} ({os.path.getsize(raw_mp4)} bytes)")

    _set_state(
        is_recording=False,
        scrcpy_proc=None,
        is_post_processing=True,
    )
    log_info("录制已停止，开始后处理（转码+分割）")

    # 启动后处理线程
    root_path = state_service.get_root()
    thread = threading.Thread(
        target=_post_process_worker,
        args=(root_path, raw_mp4),
        name="post-process-worker",
        daemon=False,
    )
    thread.start()
    return True


def _post_process_worker(root_path, raw_mp4):
    """
    后处理工作线程（T2+T3）
    - ffmpeg 转码 MKV → WAV
    - pydub 静音检测 + 分割
    - 为每个片段创建编号文件夹，写入 state=0
    - 启动转录线程
    """
    try:
        temp_dir = os.path.join(root_path, config.TEMP_DIR)
        raw_wav = os.path.join(temp_dir, "raw_recording.wav")

        # 步骤1: ffmpeg 转码
        log_info("正在转码音频（ffmpeg）...")
        if not audio_service.transcode_to_wav(raw_mp4, raw_wav):
            log_error("音频转码失败，保留原始录制文件")
            _set_state(is_post_processing=False)
            return

        # 转码完成，删除原始录制文件
        try:
            os.remove(raw_mp4)
        except Exception:
            pass

        # 步骤2: 静音检测
        log_info("正在检测静音分割点...")
        silence_points = audio_service.detect_silence(raw_wav)

        # 步骤3: 分割
        start_number = int(file_utils.get_next_folder_number(root_path))
        log_info(f"本次起始编号: {start_number:06d}")

        # 临时片段输出目录
        clips_temp_dir = os.path.join(temp_dir, "clips")
        segments = audio_service.split_audio(raw_wav, silence_points, clips_temp_dir, start_number)

        if not segments:
            log_error("音频分割失败，未生成任何片段")
            _set_state(is_post_processing=False)
            return

        # 步骤4: 创建编号文件夹，移动片段，写入 state=0
        folder_ids = []
        for folder_id, clip_path, duration_ms in segments:
            folder_path = os.path.join(root_path, folder_id)
            os.makedirs(folder_path, exist_ok=True)
            final_wav = os.path.join(folder_path, "recording.wav")
            # 移动片段文件
            try:
                os.replace(clip_path, final_wav)
            except Exception:
                # 跨盘移动可能失败，复制后删除
                import shutil
                shutil.copy2(clip_path, final_wav)
                os.remove(clip_path)

            # 写入 state=0，更新缓存
            state_service.update_state(folder_id, config.STATE_PENDING)
            folder_ids.append(folder_id)

        # 清理临时片段目录
        try:
            os.rmdir(clips_temp_dir)
        except Exception:
            pass

        log_success(f"分割完成，共 {len(folder_ids)} 个片段，开始自动转录")

        # 步骤5: 启动转录线程
        transcription_service.start_transcription(folder_ids)

    except Exception as e:
        log_error(f"后处理线程异常: {e}")
    finally:
        _set_state(is_post_processing=False, current_folder_id=None)


def get_recording_status():
    """
    获取录制状态
    返回：{is_recording, duration, current_id, is_post_processing}
    """
    state = _get_state()
    duration = 0
    if state["is_recording"] and state["start_time"]:
        duration = int(time.time() - state["start_time"])

    return {
        "is_recording": state["is_recording"],
        "duration": duration,
        "current_id": state["current_folder_id"],
        "is_post_processing": state["is_post_processing"],
    }


def get_next_folder_number(root_path):
    """获取下一个可用编号（最大编号+1，空目录返回1）"""
    return file_utils.get_next_folder_number(root_path)


def get_clips_list(root_path):
    """
    获取片段列表（用于录制分割界面）
    按编号降序排列，最新在顶部
    返回：[{id, duration, state, state_text, icon}]
    """
    folders = file_utils.get_numbered_folders(root_path)
    folders.sort(reverse=True)  # 降序

    result = []
    for fid in folders:
        folder_path = os.path.join(root_path, fid)
        audio_path = os.path.join(folder_path, "recording.wav")
        has_audio = os.path.exists(audio_path)
        duration_ms = file_utils.get_audio_duration_ms(audio_path) if has_audio else 0
        state = state_service.get_state(fid)
        result.append({
            "id": fid,
            "duration": file_utils.format_duration(duration_ms),
            "duration_ms": duration_ms,
            "state": state,
            "state_text": state_service.get_state_text(state),
            "icon": state_service.get_state_icon(state),
            "has_audio": has_audio,
        })
    return result


def delete_clip(root_path, folder_id):
    """
    删除片段（原子化保护）
    - 校验 state：state=1/4/5/-1 锁定不可删除
    - 先移入 _trash/，再编号重排
    返回：{success, renamed}
    """
    if not file_utils.is_valid_folder_id(folder_id):
        return {"success": False, "error": "编号格式非法"}

    state = state_service.get_state(folder_id)
    if state in (config.STATE_RECORDING, config.STATE_DISTILLED,
                 config.STATE_FROZEN, config.STATE_ABNORMAL,
                 config.STATE_TRANSCRIBING, config.STATE_DISTILLING):
        return {"success": False, "error": f"当前状态({state_service.get_state_text(state)})不允许删除"}

    folder_path = os.path.join(root_path, folder_id)
    if not os.path.isdir(folder_path):
        return {"success": False, "error": "片段不存在"}

    # 步骤1: 备份到 _trash/
    file_utils.move_to_trash(root_path, [folder_id], op_tag="delete")
    state_service.remove_state(folder_id)
    log_info(f"已删除片段 {folder_id}（已备份至 _trash/）")

    # 步骤2: 编号重排
    renamed = _renumber_after_delete(root_path)
    return {"success": True, "renamed": renamed}


def merge_clips(root_path, folder_ids):
    """
    合并相邻片段
    - 校验：仅相邻编号可合并
    - 校验 state：state=1/4/5/-1 锁定不可合并
    - 取最小编号作为新编号
    - 备份原始文件夹到 _trash/merge_backup_时间戳/
    - 拼接音频，写入新文件夹 state=0
    - 后续编号前移
    返回：{success, new_id, renamed}
    """
    if not folder_ids or len(folder_ids) < 2:
        return {"success": False, "error": "至少选择两个片段才能合并"}

    # 校验编号格式
    for fid in folder_ids:
        if not file_utils.is_valid_folder_id(fid):
            return {"success": False, "error": f"编号格式非法: {fid}"}

    # 排序，校验相邻
    folder_ids_sorted = sorted(folder_ids)
    for i in range(len(folder_ids_sorted) - 1):
        if int(folder_ids_sorted[i + 1]) - int(folder_ids_sorted[i]) != 1:
            return {"success": False, "error": "仅允许合并相邻编号的片段"}

    # 校验状态
    for fid in folder_ids_sorted:
        state = state_service.get_state(fid)
        if state in (config.STATE_RECORDING, config.STATE_DISTILLED,
                     config.STATE_FROZEN, config.STATE_ABNORMAL,
                     config.STATE_TRANSCRIBING, config.STATE_DISTILLING):
            return {"success": False, "error": f"片段 {fid} 当前状态({state_service.get_state_text(state)})不允许合并"}

    # 步骤1: 备份原始文件夹
    file_utils.move_to_trash(root_path, folder_ids_sorted, op_tag="merge")
    for fid in folder_ids_sorted:
        state_service.remove_state(fid)

    # 步骤2: 从 _trash 读取备份，拼接音频
    import shutil
    trash_root = os.path.join(root_path, config.TRASH_DIR)
    backups = sorted(os.listdir(trash_root)) if os.path.isdir(trash_root) else []
    # 找到最新的 merge 备份目录
    merge_backup_dir = None
    for b in reversed(backups):
        if b.startswith("merge_"):
            merge_backup_dir = os.path.join(trash_root, b)
            break

    audio_paths = []
    if merge_backup_dir:
        for fid in folder_ids_sorted:
            src_audio = os.path.join(merge_backup_dir, fid, "recording.wav")
            if os.path.exists(src_audio):
                audio_paths.append(src_audio)

    new_id = folder_ids_sorted[0]
    new_folder = os.path.join(root_path, new_id)
    os.makedirs(new_folder, exist_ok=True)
    new_audio = os.path.join(new_folder, "recording.wav")

    if audio_paths:
        if not audio_service.merge_audio(audio_paths, new_audio):
            log_error("音频合并失败")

    # 写入 state=0
    state_service.update_state(new_id, config.STATE_PENDING)
    log_success(f"已合并片段 {'+'.join(folder_ids_sorted)} → {new_id}")

    # 步骤3: 后续编号前移
    renamed = _renumber_after_delete(root_path)
    return {"success": True, "new_id": new_id, "renamed": renamed}


def _renumber_after_delete(root_path):
    """
    删除/合并后重排编号，保持连续无空洞
    返回 {old_id: new_id} 映射
    """
    folders = file_utils.get_numbered_folders(root_path)
    folders.sort()
    mapping = {}
    # 临时重命名避免冲突
    temp_mapping = {}
    for i, fid in enumerate(folders):
        tmp_name = f"_tmp_{i:06d}"
        src = os.path.join(root_path, fid)
        dst = os.path.join(root_path, tmp_name)
        try:
            os.rename(src, dst)
            temp_mapping[tmp_name] = fid
        except Exception:
            temp_mapping[fid] = fid

    # 从 000001 开始连续编号
    for i, (tmp_name, old_id) in enumerate(temp_mapping.items()):
        new_id = f"{i + 1:06d}"
        src = os.path.join(root_path, tmp_name)
        dst = os.path.join(root_path, new_id)
        try:
            os.rename(src, dst)
            if old_id != new_id:
                state_service.rename_state(old_id, new_id)
                mapping[old_id] = new_id
        except Exception:
            pass

    if mapping:
        log_info(f"编号重排完成: {mapping}")
    return mapping
