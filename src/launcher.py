"""语音输入法启动器：被桌面快捷方式调用，无控制台窗口。

做什么：
- 设好工程根目录（统一相对路径基准）
- 把 src/ 加进 sys.path，让 main.py 能 import 兄弟模块
- 直接调用 main.main()，捕获 Ctrl+C 优雅退出

我们用 sys.frozen 兼容 PyInstaller 打包，但默认就走普通 Python 解释器。
"""
from __future__ import annotations
import os
import sys


def _setup() -> None:
    # 工程根 = 本文件所在目录的上一级（launcher.py 计划放在工程根或 src/；
    # 这里兼容两种放法）
    here = os.path.abspath(os.path.dirname(__file__))
    if os.path.basename(here).lower() == "src":
        project_root = os.path.dirname(here)
        src_dir = here
    else:
        project_root = here
        src_dir = os.path.join(here, "src")
    if not os.path.isdir(src_dir):
        # 退而求其次：project_root/src
        src_dir = os.path.join(project_root, "src")
    os.chdir(project_root)  # 统一工作目录为工程根（托盘图标的相对路径解析）
    if src_dir not in sys.path:
        sys.path.insert(0, src_dir)


def main() -> int:
    try:
        _setup()
        # 由 launcher 自己包一层 try/except，确保崩溃时弹个托盘消息而不是静默死掉
        import main as _main  # type: ignore
    except Exception as e:
        # 启动期崩溃：尝试用消息框告诉用户，避免双击啥都没发生
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                None,
                f"启动失败：{e}\n\n请确认已安装 requirements.txt 并联网完成首次模型下载。",
                "语音输入法",
                0x10,  # MB_ICONERROR
            )
        except Exception:
            pass
        return 1
    try:
        _main.main()
    except KeyboardInterrupt:
        pass
    except Exception as e:
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                None, f"运行异常：{e}", "语音输入法", 0x10
            )
        except Exception:
            pass
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
