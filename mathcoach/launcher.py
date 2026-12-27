"""已安装包的应用启动器：定位随包分发的 app.py 并交给 Streamlit。"""
from __future__ import annotations

import sys
from pathlib import Path

from .console import configure_utf8_stdio

SERVICE_FLAG: str = "--optimize-service"


def main() -> None:
    configure_utf8_stdio()
    if SERVICE_FLAG in sys.argv:
        index = sys.argv.index(SERVICE_FLAG)
        from .optimization.service import main as optimize_service_main

        raise SystemExit(optimize_service_main(sys.argv[index + 1 :]))

    import streamlit.web.cli as stcli

    app_path = Path(__file__).resolve().parents[1] / "app.py"
    if not app_path.exists():
        raise SystemExit("未找到 app.py，请从源码运行 streamlit run app.py")
    sys.argv = [
        "streamlit",
        "run",
        str(app_path),
        "--browser.gatherUsageStats=false",
        *sys.argv[1:],
    ]
    raise SystemExit(stcli.main())
