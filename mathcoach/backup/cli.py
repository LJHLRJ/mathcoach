"""命令行入口：生成、校验与恢复学习数据备份。

口令不通过命令行参数传递，仅从环境变量 ``MATHCOACH_BACKUP_PASSPHRASE`` 读取，
避免出现在进程列表或 shell 历史中。
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path

from ..console import configure_utf8_stdio
from .archive import BackupError
from .service import (
    create_backup,
    inspect_backup,
    restore_backup,
)

PASSPHRASE_ENV: str = "MATHCOACH_BACKUP_PASSPHRASE"


def _passphrase(required: bool) -> str | None:
    """从环境变量读取备份口令；加密操作缺少口令时返回 None。"""
    value = os.getenv(PASSPHRASE_ENV, "").strip()
    if value:
        return value
    return None if required else ""


def _cmd_backup(args: argparse.Namespace) -> int:
    """生成备份文件；加密时必须提供环境变量口令。"""
    passphrase = _passphrase(required=args.encrypt)
    if args.encrypt and passphrase is None:
        print(
            f"缺少加密口令：请设置环境变量 {PASSPHRASE_ENV} 后重试。"
        )
        return 2
    try:
        result = create_backup(
            Path(args.output) if args.output else None,
            passphrase=passphrase if args.encrypt else None,
        )
    except BackupError as exc:
        print(f"备份失败：{exc}")
        return 1
    print(f"备份已生成：{result.path}")
    print(
        f"格式：{result.manifest.format}；主库 schema v"
        f"{result.manifest.main_schema_version}；"
        f"加密：{'是' if result.encrypted else '否'}"
    )
    existing = [
        entry.key for entry in result.manifest.stores if entry.exists
    ]
    print(f"包含存储：{', '.join(existing) if existing else '无'}")
    return 0


def _cmd_verify(args: argparse.Namespace) -> int:
    """校验备份完整性、版本与可选口令。"""
    passphrase = _passphrase(required=False) or None
    try:
        manifest = inspect_backup(args.backup, passphrase=passphrase)
    except BackupError as exc:
        if "请输入备份口令" in str(exc):
            passphrase = _passphrase(required=True)
            try:
                manifest = inspect_backup(
                    args.backup, passphrase=passphrase
                )
            except BackupError as retry_exc:
                print(f"校验失败：{retry_exc}")
                return 1
        else:
            print(f"校验失败：{exc}")
            return 1
    print(
        f"校验通过：{manifest.format}；生成时间 {manifest.created_at}；"
        f"主库 schema v{manifest.main_schema_version}；"
        f"加密：{'是' if manifest.encrypted else '否'}"
    )
    for entry in manifest.stores:
        state = "存在" if entry.exists else "缺失"
        print(f"- {entry.key}: {state}")
    return 0


def _cmd_restore(args: argparse.Namespace) -> int:
    """恢复备份；必须显式 --confirm 且默认先自动备份当前数据。"""
    if not args.confirm:
        print("未执行：需要 --confirm 明确确认后才会覆盖当前学习数据。")
        return 2
    passphrase = _passphrase(required=False) or None
    try:
        result = restore_backup(
            args.backup,
            passphrase=passphrase,
            auto_backup=not args.no_auto_backup,
        )
    except BackupError as exc:
        if "请输入备份口令" in str(exc):
            passphrase = _passphrase(required=True)
            if passphrase is not None:
                try:
                    result = restore_backup(
                        args.backup,
                        passphrase=passphrase,
                        auto_backup=not args.no_auto_backup,
                    )
                except BackupError as retry_exc:
                    print(f"恢复失败：{retry_exc}")
                    return 1
            else:
                print(f"恢复失败：{exc}")
                return 1
        else:
            print(f"恢复失败：{exc}")
            return 1
    print(f"恢复完成：{', '.join(result.restored)}")
    if result.removed:
        print(f"已移除备份中不存在的存储：{', '.join(result.removed)}")
    if result.pre_restore_backup is not None:
        print(f"恢复前自动备份：{result.pre_restore_backup}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """构建命令行解析器。"""
    parser = argparse.ArgumentParser(
        prog="python -m mathcoach.backup",
        description="MathCoach 学习数据备份与恢复工具",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    backup = sub.add_parser("backup", help="生成学习数据备份")
    backup.add_argument(
        "--output", help="备份输出文件路径（必须在仓库目录之外）"
    )
    backup.add_argument(
        "--encrypt",
        action="store_true",
        help=f"使用口令加密（读取环境变量 {PASSPHRASE_ENV}）",
    )
    backup.set_defaults(func=_cmd_backup)

    verify = sub.add_parser("verify", help="校验备份完整性与版本兼容性")
    verify.add_argument("backup", help="备份文件路径")
    verify.add_argument(
        "--encrypt",
        action="store_true",
        help="按加密备份处理（也可在需要口令时自动重试）",
    )
    verify.set_defaults(func=_cmd_verify)

    restore = sub.add_parser("restore", help="恢复学习数据备份")
    restore.add_argument("backup", help="备份文件路径")
    restore.add_argument(
        "--confirm", action="store_true", help="明确确认覆盖当前学习数据"
    )
    restore.add_argument(
        "--no-auto-backup",
        action="store_true",
        help="跳过恢复前自动备份（不推荐）",
    )
    restore.set_defaults(func=_cmd_restore)
    return parser


def main(argv: list[str] | None = None) -> int:
    """命令行入口。"""
    configure_utf8_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    handler = getattr(args, "func", None)
    if handler is None:
        parser.print_help()
        return 2
    return int(handler(args))


if __name__ == "__main__":
    raise SystemExit(main())
