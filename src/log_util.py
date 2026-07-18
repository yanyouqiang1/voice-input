"""统一日志：通过环境变量 VOICE_INPUT_LOG 控制等级。

默认 WARN — 启动和错误会出，运行期的 [main] ALT down 那类噪声不再打。
调试时：set VOICE_INPUT_LOG=DEBUG （或 VOICE_INPUT_LOG=INFO）再跑。
"""
from __future__ import annotations
import logging
import os


_LEVELS = {
    "CRITICAL": logging.CRITICAL,
    "ERROR":    logging.ERROR,
    "WARN":     logging.WARNING,
    "WARNING":  logging.WARNING,
    "INFO":     logging.INFO,
    "DEBUG":    logging.DEBUG,
}

_initialized = False


def _init_root() -> None:
    global _initialized
    if _initialized:
        return
    lvl_name = (os.environ.get("VOICE_INPUT_LOG") or "WARN").upper()
    lvl = _LEVELS.get(lvl_name, logging.WARNING)
    root = logging.getLogger()
    root.setLevel(lvl)
    # 清理已有 handler（重复加会重复打）
    for h in list(root.handlers):
        root.removeHandler(h)
    h = logging.StreamHandler()
    h.setFormatter(logging.Formatter("[%(levelname)s] %(name)s: %(message)s"))
    root.addHandler(h)
    _initialized = True


def get_logger(name: str) -> logging.Logger:
    _init_root()
    return logging.getLogger(name)
