"""支持 ``python -m mathcoach.backup`` 运行备份命令行。"""
from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
