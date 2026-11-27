# -*- coding: utf-8 -*-
"""
ADB 设备连接管理服务

职责：
- 检测当前 adb devices 中的在线设备
- 启动录制前自动确保设备已连接（必要时执行 adb connect 重连）
- 清理重复连接（同一设备多端口同时存在会导致 scrcpy -e 歧义）

设计原则：
- 不做配对（配对需要手机端配对码，必须人工完成一次）
- 仅做 connect / disconnect / devices 检测
- 失败时返回明确错误信息，由调用方决定如何处理
"""
import subprocess
import threading

import config
from utils.logger import log_info, log_success, log_warning, log_error

# 连接操作锁（避免并发 adb connect 互相干扰）
_lock = threading.Lock()


def _run_adb_cmd(args, timeout=None):
    """执行 adb 命令，返回 (returncode, stdout, stderr)"""
    if timeout is None:
        timeout = config.ADB_CONNECT_TIMEOUT
    try:
        result = subprocess.run(
            ["adb"] + args,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
        )
        out = result.stdout.decode("utf-8", errors="ignore")
        err = result.stderr.decode("utf-8", errors="ignore")
        return result.returncode, out, err
    except FileNotFoundError:
        return -1, "", "adb 未安装或不在 PATH"
    except subprocess.TimeoutExpired:
        return -2, "", "adb 命令超时"
    except Exception as e:
        return -3, "", str(e)


def get_connected_devices():
    """
    获取当前 adb devices 中状态为 device 的列表
    返回：[{"serial": "192.168.1.8:39919", "transport": "tcpip"}, ...]
    """
    code, out, _ = _run_adb_cmd(["devices"], timeout=5)
    if code != 0:
        return []

    devices = []
    lines = [l.strip() for l in out.split("\n") if l.strip()]
    # 第一行是 "List of devices attached"
    for line in lines[1:]:
        parts = line.split("\t")
        if len(parts) >= 2 and parts[1] == "device":
            serial = parts[0]
            transport = "tcpip" if serial.startswith(("192.", "10.", "172.", "127.")) or ":" in serial else "usb"
            devices.append({"serial": serial, "transport": transport})
    return devices


def is_device_online():
    """是否有任意设备在线"""
    return len(get_connected_devices()) > 0


def connect_device(ip=None, port=None):
    """
    执行 adb connect ip:port
    返回：(success, message)
    """
    ip = ip or config.ADB_DEVICE_IP
    port = port or config.ADB_DEVICE_PORT
    if not ip or not port:
        return False, "未配置 ADB_DEVICE_IP / ADB_DEVICE_PORT"

    target = f"{ip}:{port}"
    with _lock:
        code, out, err = _run_adb_cmd(["connect", target])
    # adb connect 成功输出包含 "connected to" 或 "already connected to"
    out_full = (out + err).lower()
    if code == 0 and ("connected to" in out_full or "already connected" in out_full):
        log_success(f"ADB 已连接: {target}")
        return True, f"已连接 {target}"
    log_error(f"ADB 连接失败 {target}: {out.strip()} {err.strip()}")
    return False, f"连接失败: {out.strip() or err.strip()}"


def disconnect_device(serial):
    """断开指定设备连接"""
    with _lock:
        _run_adb_cmd(["disconnect", serial], timeout=5)


def cleanup_duplicate_connections():
    """
    清理重复连接：同一设备若同时存在多个 serial，只保留第一个 tcpip 连接
    避免 scrcpy -e / -s 报 "Multiple ADB devices" 错误

    特别处理：adb-xxxx-yyy._adb-tls-connect._tcp 这种 mDNS 自动发现的连接
    与显式 adb connect 的 IP:端口 是同一设备，但 serial 不同，会导致 scrcpy 歧义
    """
    devices = get_connected_devices()
    if len(devices) <= 1:
        return

    # 优先保留 IP:端口 形式的连接（显式 adb connect 的），断开 mDNS 形式的
    ip_port_devices = [d for d in devices if ":" in d["serial"] and not d["serial"].startswith("adb-")]
    mdns_devices = [d for d in devices if d["serial"].startswith("adb-")]

    # 断开所有 mDNS 连接（它们与 IP:端口 是同一设备）
    for d in mdns_devices:
        log_warning(f"清理 mDNS 重复连接: {d['serial']}")
        disconnect_device(d["serial"])

    # 如果有多个 IP:端口 连接，只保留第一个
    if len(ip_port_devices) > 1:
        for d in ip_port_devices[1:]:
            log_warning(f"清理重复 IP 连接: {d['serial']}")
            disconnect_device(d["serial"])


def ensure_device_connected():
    """
    确保设备已连接（录制前调用）
    - 若已有设备在线，清理重复连接后返回成功
    - 若无设备且开启自动重连，尝试 adb connect
    返回：(success, serial_or_message)
        成功时第二个返回值是设备 serial（用于 scrcpy -s 参数）
        失败时第二个返回值是错误信息
    """
    # 步骤1: 检查当前是否已有设备
    devices = get_connected_devices()
    if devices:
        cleanup_duplicate_connections()
        # 清理后重新获取
        devices = get_connected_devices()
        if devices:
            serial = devices[0]["serial"]
            log_info(f"ADB 设备已在线: {serial}")
            return True, serial

    # 步骤2: 无设备，尝试自动重连
    if not config.ADB_AUTO_RECONNECT:
        return False, "无设备在线，且未开启自动重连"

    if not config.ADB_DEVICE_IP or not config.ADB_DEVICE_PORT:
        return False, "无设备在线，且未配置 ADB_DEVICE_IP / ADB_DEVICE_PORT"

    log_info(f"无设备在线，尝试自动连接 {config.ADB_DEVICE_IP}:{config.ADB_DEVICE_PORT}")
    success, msg = connect_device()
    if not success:
        return False, f"自动重连失败: {msg}"

    # 连接后清理可能的 mDNS 重复连接
    cleanup_duplicate_connections()
    devices = get_connected_devices()
    if devices:
        return True, devices[0]["serial"]

    return False, "adb connect 返回成功但 devices 仍为空，请检查手机无线调试是否开启"
