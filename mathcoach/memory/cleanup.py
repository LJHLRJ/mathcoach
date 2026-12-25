"""统一清理学习数据：主库之外的所有旁路 SQLite 库。

主库由 ``SQLiteSettingsStore.clear_learning_data`` 清理；
本模块负责步骤、追问、召回、影子掌握、表示信号与草稿库，
并提供可注入路径的接口，便于测试不触碰真实用户数据。
"""
from __future__ import annotations

import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from ..recall.store import RECALL_TABLE, recall_db_path
from ..representation.store import (
    REPRESENTATION_TABLE,
    representation_db_path,
)
from ..scratchpad.store import SCRATCH_TABLE, scratch_db_path
from ..steps.store import (
    STEP_ATTEMPTS_TABLE,
    STEP_RUNS_TABLE,
    step_db_path,
)
from ..study.store import STUDY_TABLES, study_db_path
from ..tutor.dialog.store import DIALOG_TABLE, dialog_db_path
from ..tutor.mastery_store import SHADOW_TABLE, shadow_db_path


@dataclass(frozen=True)
class AuxiliaryStore:
    """一个旁路学习数据库及其需要清空的表。"""

    key: str
    path: Path
    tables: tuple[str, ...]


@dataclass(frozen=True)
class AuxiliaryClearResult:
    """旁路库清理结果；失败项供设置页提示，不伪装成全部成功。"""

    counts: dict[str, int]
    failures: tuple[str, ...]


def auxiliary_stores(
    overrides: Mapping[str, Path | str] | None = None,
) -> tuple[AuxiliaryStore, ...]:
    """返回所有旁路库；``overrides`` 可按 key 替换路径（测试用）。

    Args:
        overrides: 形如 ``{"scratch": tmp_path / "scratch.sqlite3"}`` 的
            路径覆盖，只允许已登记的 key。

    Returns:
        旁路库清单，顺序固定，便于测试与展示。
    """
    paths = {
        "steps": step_db_path(),
        "dialog": dialog_db_path(),
        "recall": recall_db_path(),
        "kc": shadow_db_path(),
        "representation": representation_db_path(),
        "scratch": scratch_db_path(),
        "study": study_db_path(),
    }
    for key, value in (overrides or {}).items():
        if key not in paths:
            raise KeyError(f"未知的旁路库：{key}")
        paths[key] = Path(value)
    return (
        AuxiliaryStore(
            "steps",
            paths["steps"],
            (STEP_RUNS_TABLE, STEP_ATTEMPTS_TABLE),
        ),
        AuxiliaryStore("dialog", paths["dialog"], (DIALOG_TABLE,)),
        AuxiliaryStore("recall", paths["recall"], (RECALL_TABLE,)),
        AuxiliaryStore("kc", paths["kc"], (SHADOW_TABLE,)),
        AuxiliaryStore(
            "representation",
            paths["representation"],
            (REPRESENTATION_TABLE,),
        ),
        AuxiliaryStore("scratch", paths["scratch"], (SCRATCH_TABLE,)),
        AuxiliaryStore("study", paths["study"], STUDY_TABLES),
    )


def clear_auxiliary_stores(
    stores: Sequence[AuxiliaryStore] | None = None,
) -> AuxiliaryClearResult:
    """清空旁路库中的学习数据，返回删除统计与失败项。

    数据库不存在时跳过；单个库被占用或损坏时继续清理其它库，
    并把失败项返回给界面，不静默伪装成全部成功。

    Args:
        stores: 待清理的库；缺省使用 ``auxiliary_stores()``。

    Returns:
        ``AuxiliaryClearResult``；``counts`` 形如
        ``{"scratch.scratch_entries": 2}``，``failures`` 为可展示的失败说明。
    """
    counts: dict[str, int] = {}
    failures: list[str] = []
    for store in stores if stores is not None else auxiliary_stores():
        if not store.path.exists():
            continue
        try:
            connection = sqlite3.connect(str(store.path), timeout=5)
        except (OSError, sqlite3.Error) as exc:
            failures.append(
                f"{store.key}（{store.path.name}）：{type(exc).__name__}"
            )
            continue
        try:
            with connection:
                for table in store.tables:
                    try:
                        row = connection.execute(
                            f"SELECT COUNT(*) FROM {table}"
                        ).fetchone()
                        connection.execute(f"DELETE FROM {table}")
                        counts[f"{store.key}.{table}"] = int(
                            row[0] if row is not None else 0
                        )
                    except sqlite3.OperationalError as exc:
                        if "no such table" in str(exc).lower():
                            continue
                        failures.append(
                            f"{store.key}.{table}：{type(exc).__name__}"
                        )
                    except sqlite3.Error as exc:
                        failures.append(
                            f"{store.key}.{table}：{type(exc).__name__}"
                        )
                try:
                    connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                except sqlite3.Error:
                    pass
        finally:
            connection.close()
    return AuxiliaryClearResult(counts, tuple(failures))
