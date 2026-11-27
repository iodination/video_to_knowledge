# -*- coding: utf-8 -*-
"""
转录服务（faster-whisper）

职责：
- 调用 faster-whisper 将 recording.wav 转为文字
- 管理转录任务队列（串行，单线程）
- 状态转移：0（待录制）→ 6（转录中）→ 2（已转录）/ 8（失败）

线程模型：
- T4: 转录工作线程（threading.Thread, daemon=False）
- 同一时刻仅一个转录线程运行（_running Event）
- 每个片段处理前检查 state 是否仍为 0
"""
import os
import threading

import config
from utils.logger import log_info, log_success, log_warning, log_error
from utils.cache_manager import get_whisper_model
from services import state_service


# 转录进度（受 _lock 保护）
_lock = threading.Lock()
_progress = {
    "total": 0,
    "processed": 0,
    "current": None,        # 当前处理编号
    "failed": [],           # 失败编号列表
    "running": False,
    "done": False,
}
_running_event = threading.Event()
_stop_event = threading.Event()
_thread = None


def _get_progress():
    with _lock:
        return dict(_progress)


def _set_progress(**kwargs):
    with _lock:
        _progress.update(kwargs)


def transcribe_audio(audio_path, output_path):
    """
    单个音频转录
    - 加载 faster-whisper 模型（单例缓存）
    - 调用 model.transcribe(language="zh")
    - 写入 original.txt
    返回：成功 True / 失败 False
    """
    import os
    if not os.path.exists(audio_path):
        log_error(f"音频文件不存在: {audio_path}")
        return False

    try:
        model = get_whisper_model()
        # faster-whisper 的 transcribe 是惰性迭代器，需要消费 segments 才会真正执行
        # 用 list() 强制消费，配合 beam_size 限制计算量
        # 反幻觉参数：关闭前文条件切断重复循环 + VAD 过滤非语音段 + 压缩比阈值丢弃重复段
        segments, info = model.transcribe(
            audio_path,
            language=config.WHISPER_LANGUAGE,
            beam_size=5,
            vad_filter=config.WHISPER_VAD_FILTER,
            condition_on_previous_text=config.WHISPER_CONDITION_ON_PREV,
            no_speech_threshold=config.WHISPER_NO_SPEECH_THRESH,
            compression_ratio_threshold=config.WHISPER_COMPRESSION_RATIO_THRESH,
        )
        text = "".join([seg.text for seg in segments]).strip()
        if not text:
            log_warning(f"转录结果为空: {audio_path}")
        with open(output_path, "w", encoding="utf-8") as f:
            f.write(text)
        return True
    except Exception as e:
        log_error(f"转录失败 {audio_path}: {e}")
        return False


def start_transcription(folder_ids, callback=None):
    """
    批量转录（停止录制后自动触发）
    - 同一时刻仅一个转录线程运行
    - 串行处理每个片段
    返回：{total, success, failed}
    """
    global _thread

    if _running_event.is_set():
        log_warning("已有转录任务正在运行")
        return {"total": len(folder_ids), "success": 0, "failed": [], "skipped": True}

    if not folder_ids:
        return {"total": 0, "success": 0, "failed": []}

    _stop_event.clear()
    _running_event.set()
    _set_progress(
        total=len(folder_ids),
        processed=0,
        current=None,
        failed=[],
        running=True,
        done=False,
    )

    _thread = threading.Thread(
        target=_transcribe_worker,
        args=(folder_ids, callback),
        name="transcription-worker",
        daemon=False,
    )
    _thread.start()
    log_info(f"转录任务启动，共 {len(folder_ids)} 个片段")
    return {"total": len(folder_ids), "success": 0, "failed": []}


def _transcribe_worker(folder_ids, callback):
    """转录工作线程主函数"""
    root_path = state_service.get_root()
    current_folder_id = None
    try:
        for fid in folder_ids:
            # 检查停止标志
            if _stop_event.is_set():
                log_warning("转录任务被用户停止")
                break

            # 前置检查：确认 state 仍为 0
            current_state = state_service.get_state(fid)
            if current_state != config.STATE_PENDING:
                log_warning(f"片段 {fid} 当前状态为 {current_state}，跳过转录")
                _set_progress(processed=_get_progress()["processed"] + 1)
                continue

            current_folder_id = fid
            _set_progress(current=fid)

            # state 0 → 6（转录中）
            state_service.update_state(fid, config.STATE_TRANSCRIBING)
            log_info(f"开始转录 {fid}")

            audio_path = os.path.join(root_path, fid, "recording.wav")
            output_path = os.path.join(root_path, fid, "original.txt")

            # 调用 faster-whisper（带重试）
            success = False
            for attempt in range(config.WHISPER_MAX_RETRIES + 1):
                if transcribe_audio(audio_path, output_path):
                    success = True
                    break
                if attempt < config.WHISPER_MAX_RETRIES:
                    log_warning(f"转录失败 {fid}，重试中（{attempt + 1}/{config.WHISPER_MAX_RETRIES}）")

            if success:
                # state 6 → 2（已转录）
                state_service.update_state(fid, config.STATE_TRANSCRIBED)
                log_success(f"转录完成 {fid}")
            else:
                # state 6 → 8（失败）
                state_service.update_state(fid, config.STATE_FAILED, reason="transcribe")
                prog = _get_progress()
                failed = prog["failed"] + [fid]
                _set_progress(failed=failed)
                log_error(f"转录失败 {fid}（重试耗尽）")

            prog = _get_progress()
            _set_progress(processed=prog["processed"] + 1)

            if callback:
                callback(fid, success)

        _set_progress(current=None, done=True)
        prog = _get_progress()
        log_success(
            f"转录全部完成：成功 {prog['processed'] - len(prog['failed'])}，"
            f"失败 {len(prog['failed'])}"
        )
        if prog["failed"]:
            log_warning(f"失败片段：{', '.join(prog['failed'])}")

    except Exception as e:
        log_error(f"转录线程异常: {e}")
        # 异常时修复当前片段状态
        if current_folder_id:
            cur = state_service.get_state(current_folder_id)
            if cur == config.STATE_TRANSCRIBING:
                state_service.update_state(current_folder_id, config.STATE_FAILED, reason="transcribe")
    finally:
        _running_event.clear()
        _set_progress(running=False, current=None)


def stop_transcription():
    """停止转录任务（等待当前片段完成）"""
    _stop_event.set()
    log_info("已请求停止转录，等待当前片段完成")
    return True


def get_transcription_progress():
    """获取转录进度"""
    return _get_progress()


def retry_transcription(folder_id):
    """
    重试单个片段的转录
    - state 8（失败）→ 6 → 2 / 8
    - state 0（待录制，但 recording.wav 已存在，如服务重启后回退的片段）→ 6 → 2 / 8
    """
    state = state_service.get_state(folder_id)

    if state == config.STATE_FAILED:
        reason = state_service.get_failure_reason(folder_id)
        if reason != "transcribe":
            return {"success": False, "error": "失败原因非转录，无法重试"}
    elif state == config.STATE_PENDING:
        # state=0 的片段需确认 recording.wav 存在才允许重新转录
        root_path = state_service.get_root()
        if not root_path:
            return {"success": False, "error": "未设置根目录"}
        audio_path = os.path.join(root_path, folder_id, "recording.wav")
        if not os.path.exists(audio_path):
            return {"success": False, "error": "片段无音频文件，无法重新转录"}
    else:
        return {"success": False, "error": f"当前状态({state_service.get_state_text(state)})不允许重新转录"}

    # 启动单片段转录线程
    return start_transcription([folder_id])
