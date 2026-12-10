"""草稿本地存储：独立 SQLite，仅本机可见，不参与判分或学习档案。"""
from .store import (
    SCRATCH_DB_ENV,
    SCRATCH_DB_NAME,
    ScratchStore,
    scratch_db_path,
)

__all__ = [
    "SCRATCH_DB_ENV",
    "SCRATCH_DB_NAME",
    "ScratchStore",
    "scratch_db_path",
]
