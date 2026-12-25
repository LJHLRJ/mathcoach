"""控制台兼容工具：统一标准流编码，供包入口与 scripts/ 独立脚本复用。"""
from __future__ import annotations

import sys


def configure_utf8_stdio() -> None:
    """将标准输出与标准错误流切换为 UTF-8。

    非 UTF-8 控制台（如 Windows cp1252）或重定向到管道、计划任务时，
    直接打印中文会触发 UnicodeEncodeError。已关闭、不可重配置或重配置
    失败的流保持原状，不阻断调用方继续启动。
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8")
        except (ValueError, OSError):
            pass
