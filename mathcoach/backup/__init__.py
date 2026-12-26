"""学习数据备份与恢复：在线快照、清单校验、可选加密与恢复前自动备份。

边界：
- 只处理登记 SQLite 学习库，不打包密钥文件，不写入仓库目录；
- 备份格式与恢复入口集中在 ``backup.service`` 与 ``backup.archive``。
"""
from .archive import (
    BACKUP_FORMAT,
    BackupError,
    BackupIncompatibleError,
    BackupManifest,
    BackupStoreEntry,
)
from .service import (
    BACKUP_EXTENSION,
    BackupCreateResult,
    BackupRestoreResult,
    BackupStore,
    backup_stores,
    create_backup,
    create_backup_payload,
    default_backup_dir,
    inspect_backup,
    restore_backup,
)

__all__ = [
    "BACKUP_EXTENSION",
    "BACKUP_FORMAT",
    "BackupCreateResult",
    "BackupError",
    "BackupIncompatibleError",
    "BackupManifest",
    "BackupRestoreResult",
    "BackupStore",
    "BackupStoreEntry",
    "backup_stores",
    "create_backup",
    "create_backup_payload",
    "default_backup_dir",
    "inspect_backup",
    "restore_backup",
]
