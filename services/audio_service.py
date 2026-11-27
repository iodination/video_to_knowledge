# -*- coding: utf-8 -*-
"""
音频处理服务
- 静音检测（pydub.silence）
- 音频分割
- 音频拼接
- ffmpeg 转码（scrcpy MP4 → 16kHz/mono WAV）
"""
import os
import subprocess

import config
from utils.logger import log_info, log_warning, log_error


def transcode_to_wav(input_path, output_path):
    """
    使用 ffmpeg 将 scrcpy 输出（MP4/MKV）转码为标准 WAV
    规格：16kHz / 16bit / 单声道
    命令：ffmpeg -i {input} -ar 16000 -ac 1 -sample_fmt s16 {output}
    返回：成功 True / 失败 False
    """
    cmd = [
        config.FFMPEG_PATH, "-y",
        "-i", input_path,
        "-ar", str(config.WAV_SAMPLE_RATE),
        "-ac", str(config.WAV_CHANNELS),
        "-sample_fmt", config.WAV_SAMPLE_FMT,
        output_path,
    ]
    try:
        result = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=120,
        )
        if result.returncode != 0:
            # ffmpeg 把版本横幅打印到 stderr 开头，真正的错误原因在末尾，所以取尾部
            err_tail = result.stderr.decode('utf-8', errors='ignore')[-500:]
            log_error(f"ffmpeg 转码失败（末尾500字符）: {err_tail}")
            return False
        return True
    except subprocess.TimeoutExpired:
        log_error("ffmpeg 转码超时（120秒）")
        return False
    except FileNotFoundError:
        log_error(f"ffmpeg 未找到：{config.FFMPEG_PATH}（请在 config.py 配置 FFMPEG_PATH 或加入 PATH）")
        return False
    except Exception as e:
        log_error(f"ffmpeg 转码异常: {e}")
        return False


def detect_silence(audio_path):
    """
    静音检测：识别音频中的静音段，返回静音分割点时间戳列表（毫秒）
    使用 pydub.silence.detect_silence
    参数从 config 读取
    """
    from pydub import AudioSegment
    from pydub.silence import detect_silence as pd_detect_silence

    audio = AudioSegment.from_file(audio_path)
    # detect_silence 返回 [start_ms, end_ms] 列表
    silent_ranges = pd_detect_silence(
        audio,
        min_silence_len=config.MIN_SILENCE_LEN,
        silence_thresh=config.SILENCE_THRESH,
        seek_step=config.SEEK_STEP,
    )

    # 转换为分割点：取每个静音段的中点作为分割点
    split_points = []
    for start, end in silent_ranges:
        midpoint = (start + end) // 2
        split_points.append(midpoint)

    log_info(f"静音检测完成，共 {len(split_points)} 个分割点")
    return split_points


def split_audio(audio_path, silence_points, output_dir, start_number):
    """
    按静音点分割音频
    - 每个片段时长 < MIN_SEGMENT_LEN 则合并到前一个
    - 无静音点时作为单个片段
    返回：[(folder_id, segment_path)] 列表
    """
    from pydub import AudioSegment

    audio = AudioSegment.from_file(audio_path)
    total_len = len(audio)
    segments = []

    if not silence_points:
        # 无静音点，作为单个片段
        segments.append((0, total_len, audio))
    else:
        # 构造分割区间
        prev = 0
        for point in silence_points:
            if point - prev >= config.MIN_SEGMENT_LEN:
                segments.append((prev, point, audio[prev:point]))
            # 否则跳过（过短，合并到下一个）
            prev = point
        # 最后一段
        if total_len - prev >= config.MIN_SEGMENT_LEN:
            segments.append((prev, total_len, audio[prev:total_len]))
        elif segments:
            # 末尾过短合并到前一段
            s, e, seg = segments[-1]
            segments[-1] = (s, total_len, audio[s:total_len])

    # 导出每个片段，过滤纯静音片段（开头/结尾静音产生的空片段）
    result = []
    os.makedirs(output_dir, exist_ok=True)
    skipped = 0
    for start, end, seg in segments:
        # 检查片段是否为纯静音：平均音量低于静音阈值则跳过
        try:
            seg_dbfs = seg.dBFS
        except Exception:
            seg_dbfs = -100
        if seg_dbfs <= -60:
            log_info(f"片段 {start}-{end}ms 为纯静音（{seg_dbfs:.1f}dBFS），已跳过")
            skipped += 1
            continue
        folder_id = f"{start_number + len(result):06d}"
        seg_path = os.path.join(output_dir, f"clip_{folder_id}.wav")
        seg.export(seg_path, format="wav")
        result.append((folder_id, seg_path, end - start))

    log_info(f"音频分割完成，共 {len(result)} 个有效片段（跳过 {skipped} 个静音片段）")
    return result


def merge_audio(audio_paths, output_path):
    """
    合并多个音频片段为一个文件
    """
    from pydub import AudioSegment

    if not audio_paths:
        return False
    try:
        combined = AudioSegment.from_file(audio_paths[0])
        for p in audio_paths[1:]:
            seg = AudioSegment.from_file(p)
            combined += seg
        combined.export(output_path, format="wav")
        return True
    except Exception as e:
        log_error(f"音频合并失败: {e}")
        return False


def get_audio_duration(audio_path):
    """获取音频时长（毫秒）"""
    from pydub import AudioSegment
    try:
        audio = AudioSegment.from_file(audio_path)
        return len(audio)
    except Exception:
        return 0
