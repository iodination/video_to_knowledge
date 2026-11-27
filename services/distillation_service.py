# -*- coding: utf-8 -*-
"""
蒸馏服务

职责：
- 调用 distiller.py 进行蒸馏（通过 importlib 加载）
- 管理蒸馏任务队列（串行，单线程）
- 状态转移：3（已纠正）→ 7（蒸馏中）→ 4（已蒸馏）/ 8（失败）
- 连续 3 次失败暂停流程
- 失败重试机制

线程模型：
- T5: 蒸馏工作线程（threading.Thread, daemon=False）
- 同一时刻仅一个蒸馏线程运行
- distillation_paused Event 控制暂停/继续
"""
import os
import time
import threading
import importlib.util

import config
from utils import file_utils
from utils.logger import log_info, log_success, log_warning, log_error
from services import state_service


# 蒸馏进度（受 _lock 保护）
_lock = threading.Lock()
_progress = {
    "total": 0,
    "processed": 0,
    "current": None,
    "failed": [],
    "running": False,
    "paused": False,
    "done": False,
    "status": "idle",          # idle / running / paused / done / stopped / failed
    "error": "",
}

_running_event = threading.Event()
_stop_event = threading.Event()
_pause_event = threading.Event()       # set 表示已暂停
_thread = None
_reset_failures = False                # continue_distillation() 触发，worker 恢复后清零 consecutive_failures

# distiller 模块缓存
_distiller_module = None
_distiller_loaded = False


def _get_progress():
    with _lock:
        return dict(_progress)


def _set_progress(**kwargs):
    with _lock:
        _progress.update(kwargs)


def _load_distiller():
    """
    加载 scripts/distiller.py 模块
    使用 importlib 方式（推荐方案 A）
    """
    global _distiller_module, _distiller_loaded
    if _distiller_loaded and _distiller_module is not None:
        return _distiller_module

    distiller_path = os.path.join(config.SCRIPTS_DIR, "distiller.py")
    if not os.path.exists(distiller_path):
        log_error(f"未找到蒸馏脚本: {distiller_path}")
        _distiller_loaded = True
        return None

    try:
        spec = importlib.util.spec_from_file_location("distiller", distiller_path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _distiller_module = module
        _distiller_loaded = True
        log_info("蒸馏脚本已加载: scripts/distiller.py")
        return module
    except Exception as e:
        log_error(f"加载 distiller.py 失败: {e}")
        _distiller_loaded = True
        return None


def is_distiller_loaded():
    """检查 distiller.py 是否已加载"""
    if not _distiller_loaded:
        _load_distiller()
    return _distiller_module is not None


def get_distillation_list(root_path):
    """
    获取所有可蒸馏片段列表（state >= 2）
    - state=3：可选
    - state=4/5：不可选（已蒸馏/已冻结）
    - state=2：不可选（无纠正文本）
    - state=8（distill）：可选（重试）
    返回：{total, corrected, items}
    """
    all_states = state_service.get_all_states()
    items = []
    corrected = 0
    for fid in sorted(all_states.keys()):
        state = all_states[fid]
        if state < config.STATE_TRANSCRIBED and state != config.STATE_ABNORMAL:
            continue
        if state == config.STATE_TRANSCRIBED:
            selectable = False
            label = "无纠正文本"
        elif state == config.STATE_CORRECTED:
            selectable = True
            label = "待蒸馏"
            corrected += 1
        elif state in (config.STATE_DISTILLED, config.STATE_FROZEN):
            selectable = False
            label = state_service.get_state_text(state)
        elif state == config.STATE_DISTILLING:
            selectable = False
            label = "蒸馏中"
        elif state == config.STATE_FAILED:
            reason = state_service.get_failure_reason(fid)
            if reason == "distill":
                selectable = True
                label = "失败（可重试）"
            else:
                selectable = False
                label = "失败"
        else:
            selectable = False
            label = state_service.get_state_text(state)

        items.append({
            "id": fid,
            "state": state,
            "state_text": state_service.get_state_text(state),
            "icon": state_service.get_state_icon(state),
            "selectable": selectable,
            "label": label,
            "failure_reason": state_service.get_failure_reason(fid),
        })

    return {
        "total": len(items),
        "corrected": corrected,
        "items": items,
        "distiller_loaded": is_distiller_loaded(),
    }


def start_distillation(folder_ids, output_dir, callback=None):
    """
    启动批量蒸馏
    - 校验 distiller.py 是否存在
    - 校验存放目录是否可写
    - 逐个处理 state=3 的片段
    返回：{success, total}
    """
    global _thread

    # 校验 distiller
    if not is_distiller_loaded():
        return {"success": False, "error": "未找到蒸馏脚本 scripts/distiller.py"}

    # 校验存放目录
    if not file_utils.is_dir_writable(output_dir):
        return {"success": False, "error": "存放目录不可写或不存在"}

    # 过滤可蒸馏片段
    valid_ids = []
    for fid in folder_ids:
        state = state_service.get_state(fid)
        if state == config.STATE_CORRECTED or (
            state == config.STATE_FAILED and state_service.get_failure_reason(fid) == "distill"
        ):
            valid_ids.append(fid)

    if not valid_ids:
        return {"success": False, "error": "无可蒸馏的片段"}

    if _running_event.is_set():
        return {"success": False, "error": "已有蒸馏任务正在运行"}

    _stop_event.clear()
    _pause_event.clear()
    _running_event.set()
    _set_progress(
        total=len(valid_ids),
        processed=0,
        current=None,
        failed=[],
        running=True,
        paused=False,
        done=False,
        status="running",
        error="",
    )

    _thread = threading.Thread(
        target=_distill_worker,
        args=(valid_ids, output_dir, callback),
        name="distillation-worker",
        daemon=False,
    )
    _thread.start()
    log_info(f"蒸馏任务启动，共 {len(valid_ids)} 个片段")
    return {"success": True, "total": len(valid_ids)}


def _distill_worker(folder_ids, output_dir, callback):
    """蒸馏工作线程主函数"""
    root_path = state_service.get_root()
    distiller = _load_distiller()
    if distiller is None:
        _set_progress(running=False, status="failed", error="distiller.py 加载失败")
        _running_event.clear()
        return

    current_folder_id = None
    consecutive_failures = 0

    try:
        for fid in folder_ids:
            # 检查暂停
            while _pause_event.is_set():
                _set_progress(status="paused")
                time.sleep(0.5)
                continue

            # 暂停恢复后：按 continue_distillation() 的请求清零连续失败计数
            global _reset_failures
            if _reset_failures:
                consecutive_failures = 0
                _reset_failures = False
                log_info("连续失败计数已清零")

            # 检查停止
            if _stop_event.is_set():
                _set_progress(status="stopped")
                log_warning("蒸馏任务被用户停止")
                break

            # 前置检查：确认 state 仍为 3 或 8:distill
            current_state = state_service.get_state(fid)
            if current_state == config.STATE_CORRECTED:
                pass
            elif current_state == config.STATE_FAILED and state_service.get_failure_reason(fid) == "distill":
                pass
            else:
                log_warning(f"片段 {fid} 当前状态为 {state_service.get_state_text(current_state)}，跳过")
                _set_progress(processed=_get_progress()["processed"] + 1)
                continue

            current_folder_id = fid
            _set_progress(current=fid, status="running")

            # state → 7（蒸馏中）
            state_service.update_state(fid, config.STATE_DISTILLING)
            log_info(f"开始蒸馏 {fid}")

            # 读取 corrected.txt
            corrected_path = os.path.join(root_path, fid, "corrected.txt")
            try:
                with open(corrected_path, "r", encoding="utf-8") as f:
                    text = f.read()
            except Exception as e:
                log_error(f"读取 corrected.txt 失败 {fid}: {e}")
                state_service.update_state(fid, config.STATE_FAILED, reason="distill")
                prog = _get_progress()
                _set_progress(failed=prog["failed"] + [fid], processed=prog["processed"] + 1)
                consecutive_failures += 1
                if consecutive_failures >= config.DISTILL_CONSECUTIVE_FAIL_LIMIT:
                    _pause_event.set()
                    log_warning("⚠️ 连续3次蒸馏失败，流程已暂停。请检查 Ollama 服务后点击【继续蒸馏】")
                continue

            # 构造 prompt（模板替换）
            prompt = config.PROMPT_TEMPLATE.replace("{text}", text)

            # 调用 distiller.distill（带重试）
            result = _call_distiller_with_retry(distiller, text, prompt)

            if result.get("success"):
                # 写入蒸馏结果文件
                output_file = os.path.join(output_dir, f"{fid}.txt")
                try:
                    summary = result.get("summary", "")
                    full_text = result.get("full_text", "")
                    with open(output_file, "w", encoding="utf-8") as f:
                        f.write(summary + "\n" + full_text)
                except Exception as e:
                    log_error(f"写入蒸馏结果失败 {fid}: {e}")
                    state_service.update_state(fid, config.STATE_FAILED, reason="distill")
                    prog = _get_progress()
                    _set_progress(failed=prog["failed"] + [fid])
                    consecutive_failures += 1
                else:
                    # state 7 → 4（已蒸馏）
                    state_service.update_state(fid, config.STATE_DISTILLED)
                    log_success(f"蒸馏完成 {fid}")
                    consecutive_failures = 0
            else:
                # state 7 → 8（失败）
                state_service.update_state(fid, config.STATE_FAILED, reason="distill")
                prog = _get_progress()
                _set_progress(failed=prog["failed"] + [fid])
                log_error(f"蒸馏失败 {fid}: {result.get('error', '未知错误')}")
                consecutive_failures += 1

                if consecutive_failures >= config.DISTILL_CONSECUTIVE_FAIL_LIMIT:
                    _pause_event.set()
                    log_warning("⚠️ 连续3次蒸馏失败，流程已暂停。请检查 Ollama 服务后点击【继续蒸馏】")

            prog = _get_progress()
            _set_progress(processed=prog["processed"] + 1)

            if callback:
                callback(fid, result.get("success", False))

        # 完成判定
        if not _pause_event.is_set() and not _stop_event.is_set():
            _set_progress(current=None, done=True, status="done")
            prog = _get_progress()
            log_success(
                f"蒸馏全部完成：成功 {prog['processed'] - len(prog['failed'])}，"
                f"失败 {len(prog['failed'])}"
            )
            if prog["failed"]:
                log_warning(f"❌ 蒸馏失败片段（共 {len(prog['failed'])} 个）：{', '.join(prog['failed'])}")

    except Exception as e:
        log_error(f"蒸馏线程异常: {e}")
        _set_progress(status="failed", error=str(e))
        # 异常时修复当前片段状态
        if current_folder_id:
            cur = state_service.get_state(current_folder_id)
            if cur == config.STATE_DISTILLING:
                state_service.update_state(current_folder_id, config.STATE_FAILED, reason="distill")
    finally:
        _running_event.clear()
        _set_progress(running=False, current=None)


def _call_distiller_with_retry(distiller, text, prompt):
    """
    调用 distiller.distill，失败重试一次
    （distiller.py 内部已有重试，此处再包一层服务级重试）
    """
    try:
        result = distiller.distill(text, prompt)
        if result.get("success"):
            return result
    except Exception as e:
        result = {"success": False, "error": f"distiller 异常: {e}"}

    # 服务级重试一次
    log_warning("distiller 首次调用失败，服务级重试中...")
    try:
        result_retry = distiller.distill(text, prompt)
        if result_retry.get("success"):
            return result_retry
        return result_retry
    except Exception as e:
        return {"success": False, "error": f"重试异常: {e}"}


def continue_distillation():
    """继续被暂停的蒸馏任务（重置连续失败计数器）"""
    global _reset_failures
    _reset_failures = True
    _pause_event.clear()
    _set_progress(status="running", paused=False)
    log_info("蒸馏流程已继续（连续失败计数器将在下一个片段前清零）")
    return {"success": True}


def stop_distillation():
    """停止蒸馏任务"""
    _stop_event.set()
    _pause_event.clear()  # 同时清除暂停，让线程能退出
    log_info("已请求停止蒸馏，等待当前片段完成")
    return {"success": True}


def get_distillation_progress():
    """获取蒸馏进度"""
    return _get_progress()


def load_distilled_result(folder_id, output_dir):
    """
    加载蒸馏结果文件内容
    返回：{content, exists}
    """
    result_file = os.path.join(output_dir, f"{folder_id}.txt")
    if not os.path.exists(result_file):
        return {"content": "", "exists": False}
    try:
        with open(result_file, "r", encoding="utf-8") as f:
            return {"content": f.read(), "exists": True}
    except Exception as e:
        return {"content": f"读取失败: {e}", "exists": False}


def retry_distillation(folder_id, output_dir):
    """
    重试单个失败片段的蒸馏
    state 8 → 7 → 4 / 8
    """
    state = state_service.get_state(folder_id)
    if state != config.STATE_FAILED:
        return {"success": False, "error": "片段非失败状态，无法重试"}

    reason = state_service.get_failure_reason(folder_id)
    if reason != "distill":
        return {"success": False, "error": "失败原因非蒸馏，无法重试"}

    return start_distillation([folder_id], output_dir)
