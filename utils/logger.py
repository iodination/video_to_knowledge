# -*- coding: utf-8 -*-
"""
统一日志系统
- 内存保留最近 LOG_MAX_ENTRIES 条
- 四个级别：INFO(蓝) / SUCCESS(绿) / WARNING(橙) / ERROR(红)
- 提供 get_logs() 供前端加载
"""
import threading
from datetime import datetime
from collections import deque

import config


class Logger:
    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._init()
        return cls._instance

    def _init(self):
        self._entries = deque(maxlen=config.LOG_MAX_ENTRIES)
        self._rw_lock = threading.Lock()

    def _append(self, level, message):
        entry = {
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "level": level,
            "message": str(message),
        }
        with self._rw_lock:
            self._entries.append(entry)

    def info(self, message):
        self._append("info", message)

    def success(self, message):
        self._append("success", message)

    def warning(self, message):
        self._append("warning", message)

    def error(self, message):
        self._append("error", message)

    def get_logs(self):
        with self._rw_lock:
            return list(self._entries)

    def clear(self):
        with self._rw_lock:
            self._entries.clear()


# 模块级单例
log = Logger()


def log_info(message):
    log.info(message)


def log_success(message):
    log.success(message)


def log_warning(message):
    log.warning(message)


def log_error(message):
    log.error(message)


def get_logs():
    return log.get_logs()


def clear_logs():
    log.clear()
