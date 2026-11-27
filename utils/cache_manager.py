# -*- coding: utf-8 -*-
"""
缓存管理器
- 简单的进程内缓存封装
- 健康检查结果缓存
- 模型实例缓存（Whisper 模型单例）
"""
import threading


class SimpleCache:
    """简单的线程安全键值缓存"""

    def __init__(self):
        self._data = {}
        self._lock = threading.Lock()

    def get(self, key, default=None):
        with self._lock:
            return self._data.get(key, default)

    def set(self, key, value):
        with self._lock:
            self._data[key] = value

    def remove(self, key):
        with self._lock:
            self._data.pop(key, None)

    def clear(self):
        with self._lock:
            self._data.clear()

    def has(self, key):
        with self._lock:
            return key in self._data


# 健康检查缓存
health_cache = SimpleCache()

# Whisper 模型缓存（避免重复加载）
_model_cache = SimpleCache()
_model_lock = threading.Lock()


def _setup_cuda_dlls():
    """
    自动注册 nvidia CUDA DLL 路径（cublas/cudnn等）
    扫描 site-packages/nvidia/*/bin，用 os.add_dll_directory 注册
    解决 ctranslate2 运行时找不到 cublas64_12.dll 的问题
    """
    import os
    import sys
    import glob

    # 查找所有 nvidia 子包的 bin 目录
    site_packages = os.path.join(os.path.dirname(sys.executable), "Lib", "site-packages")
    nvidia_bins = glob.glob(os.path.join(site_packages, "nvidia", "*", "bin"))

    for bin_dir in nvidia_bins:
        if os.path.isdir(bin_dir):
            # Windows 10+ 原生 DLL 注册
            if hasattr(os, "add_dll_directory"):
                try:
                    os.add_dll_directory(bin_dir)
                except Exception:
                    pass
            # 同时加入 PATH，兼容旧版加载方式
            if bin_dir not in os.environ.get("PATH", ""):
                os.environ["PATH"] = bin_dir + os.pathsep + os.environ.get("PATH", "")


def get_whisper_model():
    """
    获取/加载 Whisper 模型单例
    首次调用会下载模型（约 XXMB），后续复用
    """
    from faster_whisper import WhisperModel
    import config

    with _model_lock:
        model = _model_cache.get("whisper")
        if model is None:
            # 加载模型前注册 CUDA DLL 路径
            _setup_cuda_dlls()
            model = WhisperModel(
                config.WHISPER_MODEL,
                device=config.WHISPER_DEVICE,
                compute_type=config.WHISPER_COMPUTE_TYPE,
            )
            _model_cache.set("whisper", model)
        return model
