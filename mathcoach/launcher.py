"""已安装包的应用启动器：定位随包分发的 app.py 并交给 Streamlit。"""
from __future__ import annotations

import sys
from pathlib import Path

SERVICE_FLAG = "--optimize-service"


def _configure_utf8_stdio() -> None:
    """统一标准输出为 UTF-8，避免非 UTF-8 控制台或重定向打印中文失败。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8")
            except (ValueError, OSError):
                pass


def main() -> None:
    _configure_utf8_stdio()
    if SERVICE_FLAG in sys.argv:
        index = sys.argv.index(SERVICE_FLAG)
        from .optimization.service import main as optimize_service_main

        raise SystemExit(optimize_service_main(sys.argv[index + 1 :]))

    import streamlit.web.cli as stcli

    app_path = Path(__file__).resolve().parents[1] / "app.py"
    if not app_path.exists():
        raise SystemExit("未找到 app.py，请从源码运行 streamlit run app.py")
    sys.argv = ["streamlit", "run", str(app_path), *sys.argv[1:]]
    raise SystemExit(stcli.main())
