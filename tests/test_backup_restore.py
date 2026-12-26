"""学习数据备份恢复：往返一致、完整性校验、版本拒绝与加密口令。"""
from __future__ import annotations

import dataclasses
import json
import sqlite3
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pytest

from mathcoach.backup import (
    BackupError,
    BackupIncompatibleError,
    BackupManifest,
    BackupStore,
    backup_stores,
    create_backup,
    inspect_backup,
    restore_backup,
)
from mathcoach.backup.archive import (
    MANIFEST_NAME,
    build_archive,
    parse_archive,
)
from mathcoach.backup.cli import PASSPHRASE_ENV
from mathcoach.backup.cli import main as backup_cli
from mathcoach.domain.models import (
    Consent,
    ExerciseKind,
    Independence,
    Receipt,
    Stage,
)
from mathcoach.memory.sqlite_repo import SCHEMA_VERSION, SQLiteRepository

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 26, 8, 0, tzinfo=UTC)
SIDECAR_KEYS = (
    "steps",
    "dialog",
    "recall",
    "kc",
    "representation",
    "scratch",
    "study",
)


def _receipt(index: int = 1) -> Receipt:
    """构造收据样例。"""
    return Receipt(
        card_id="hs-trig-002",
        stage=Stage.HIGH_SCHOOL,
        course="函数与导数",
        exercise_type=ExerciseKind.CHOICE,
        duration_s=20,
        max_hint_level=1,
        goal="理解同角平方关系",
        independence=Independence.INDEPENDENT,
        created_at=NOW,
        exercise_id=f"ex-{index}",
    )


def _stores(base: Path) -> tuple[BackupStore, ...]:
    """构造测试用 8 个存储路径，全部位于临时目录。"""
    overrides = {key: base / f"{key}.sqlite3" for key in SIDECAR_KEYS}
    return backup_stores(overrides, main_path=base / "main.sqlite3")


def _add_receipt(path: Path, index: int) -> None:
    """向主库追加一条收据。"""
    repository = SQLiteRepository(path)
    try:
        repository.save_receipt(_receipt(index), f"ex-{index}")
    finally:
        repository.close()


def _seed_main(path: Path, receipt_count: int = 1) -> None:
    """写入可恢复的主库内容。"""
    repository = SQLiteRepository(path)
    try:
        repository.record_audit("seed", "ok")
    finally:
        repository.close()
    for index in range(1, receipt_count + 1):
        _add_receipt(path, index)


def _write_sidecar(path: Path, note: str) -> None:
    """写入一个旁路 SQLite 库。"""
    connection = sqlite3.connect(str(path))
    try:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS step_runs "
            "(id TEXT PRIMARY KEY, note TEXT NOT NULL)"
        )
        connection.execute(
            "INSERT INTO step_runs(id, note) VALUES ('run-1', ?) "
            "ON CONFLICT(id) DO UPDATE SET note = excluded.note",
            (note,),
        )
        connection.commit()
    finally:
        connection.close()


def _receipt_count(path: Path) -> int:
    """读取主库收据数量。"""
    repository = SQLiteRepository(path)
    try:
        return len(repository.list_receipts(limit=None))
    finally:
        repository.close()


def _step_note(path: Path) -> str:
    """读取旁路库记录值。"""
    connection = sqlite3.connect(str(path))
    try:
        row = connection.execute(
            "SELECT note FROM step_runs WHERE id = 'run-1'"
        ).fetchone()
        return str(row[0]) if row else ""
    finally:
        connection.close()


def test_backup_modify_restore_round_trip(tmp_path):
    """备份后修改数据并新增旁路库，恢复后回到备份时刻并保留恢复前备份。"""
    stores = _stores(tmp_path)
    main = stores[0].path
    steps = stores[1].path
    _seed_main(main, receipt_count=1)
    _write_sidecar(steps, "before")
    backup_path = tmp_path / "first.mcbak"

    created = create_backup(backup_path, stores=stores, now=NOW)

    assert created.path == backup_path
    manifest = inspect_backup(backup_path)
    assert manifest.main_schema_version == SCHEMA_VERSION
    entries = {entry.key: entry for entry in manifest.stores}
    assert entries["main"].exists is True
    assert entries["steps"].exists is True
    assert entries["scratch"].exists is False
    assert set(entries) == {"main", *SIDECAR_KEYS}

    _add_receipt(main, 2)
    _write_sidecar(steps, "after")
    _write_sidecar(stores[6].path, "new")
    assert _receipt_count(main) == 2
    assert _step_note(steps) == "after"

    restored = restore_backup(backup_path, stores=stores, now=NOW)
    assert restored.restored == ("main", "steps")
    assert "scratch" in restored.removed
    assert not stores[6].path.exists()
    assert _receipt_count(main) == 1
    assert _step_note(steps) == "before"
    assert restored.pre_restore_backup is not None
    assert restored.pre_restore_backup.is_file()
    assert "pre-restore" in restored.pre_restore_backup.name

    recovered = tmp_path / "recovered"
    recovered_stores = _stores(recovered)
    restore_backup(
        restored.pre_restore_backup,
        stores=recovered_stores,
        auto_backup=False,
    )
    assert _receipt_count(recovered_stores[0].path) == 2
    assert _step_note(recovered_stores[1].path) == "after"


def test_restore_rejects_tampered_member_and_keeps_current_data(tmp_path):
    """归档成员被篡改时拒绝恢复，当前数据保持原样。"""
    stores = _stores(tmp_path)
    _seed_main(stores[0].path, receipt_count=1)
    created = create_backup(
        tmp_path / "snapshot.mcbak", stores=stores, now=NOW
    )
    manifest, files = parse_archive(created.data)

    original = files["main"]
    tampered = dict(files)
    tampered["main"] = bytes([original[0] ^ 0xFF]) + original[1:]
    bad_zip = build_archive(manifest, tampered)

    with pytest.raises(BackupError, match="校验失败"):
        restore_backup(bad_zip, stores=stores, auto_backup=False)
    assert _receipt_count(stores[0].path) == 1


def test_restore_rejects_corrupted_zip_and_bad_manifest(tmp_path):
    """非归档字节与错误清单格式均被拒绝。"""
    stores = _stores(tmp_path)
    with pytest.raises(BackupError, match="归档"):
        restore_backup(b"not-a-zip", stores=stores, auto_backup=False)

    buffer = tmp_path / "bad-manifest.zip"
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(MANIFEST_NAME, json.dumps({"format": "x"}))
    with pytest.raises(BackupError):
        inspect_backup(buffer)


def test_restore_rejects_newer_schema_version(tmp_path):
    """主库 schema 高于当前应用时拒绝恢复。"""
    stores = _stores(tmp_path)
    _seed_main(stores[0].path, receipt_count=1)
    created = create_backup(
        tmp_path / "snapshot.mcbak", stores=stores, now=NOW
    )
    manifest, files = parse_archive(created.data)
    entries = tuple(
        dataclasses.replace(
            entry,
            schema_version=SCHEMA_VERSION + 1,
        )
        if entry.key == "main"
        else entry
        for entry in manifest.stores
    )
    newer = BackupManifest(
        format=manifest.format,
        created_at=manifest.created_at,
        app_version=manifest.app_version,
        main_schema_version=SCHEMA_VERSION + 1,
        encrypted=False,
        stores=entries,
    )
    bad_zip = build_archive(newer, files)

    with pytest.raises(BackupIncompatibleError, match="版本高于"):
        restore_backup(bad_zip, stores=stores, auto_backup=False)


def test_backup_refuses_repo_destination_and_secret_store(tmp_path):
    """备份目标不得位于仓库内，来源不得指向密钥文件。"""
    stores = _stores(tmp_path)
    _seed_main(stores[0].path, receipt_count=1)
    with pytest.raises(BackupError, match="仓库内禁止写入"):
        create_backup(ROOT / "forbidden-backup.mcbak", stores=stores)
    assert not (ROOT / "forbidden-backup.mcbak").exists()

    secret_stores = tuple(
        BackupStore("main", stores[0].path)
        if store.key == "main"
        else store
        for store in stores
    )
    secret = tmp_path / "secrets.local"
    secret.write_text("{}", encoding="utf-8")
    patched = tuple(
        BackupStore("scratch", secret) if s.key == "scratch" else s
        for s in secret_stores
    )
    with pytest.raises(BackupError, match="密钥文件"):
        create_backup(Path(tmp_path / "x.mcbak"), stores=patched)


def test_encrypted_backup_requires_passphrase_and_round_trips(tmp_path):
    """口令加密备份不含明文成员，错误口令被拒绝，正确口令可恢复。"""
    pytest.importorskip("cryptography")
    stores = _stores(tmp_path)
    _seed_main(stores[0].path, receipt_count=1)
    _write_sidecar(stores[1].path, "secret-note")
    backup_path = tmp_path / "encrypted.mcbak"

    created = create_backup(
        backup_path, passphrase="correct horse", stores=stores, now=NOW
    )

    raw = backup_path.read_bytes()
    assert created.encrypted is True
    assert not raw.startswith(b"PK")
    assert b"manifest.json" not in raw
    assert b"SQLite format 3" not in raw
    with pytest.raises(BackupError, match="口令"):
        inspect_backup(backup_path)
    with pytest.raises(BackupError, match="口令错误|损坏"):
        inspect_backup(backup_path, passphrase="wrong")
    manifest = inspect_backup(backup_path, passphrase="correct horse")
    assert manifest.encrypted is True

    _add_receipt(stores[0].path, 2)
    restored = restore_backup(
        backup_path, passphrase="correct horse", stores=stores, now=NOW
    )
    assert _receipt_count(stores[0].path) == 1
    assert _step_note(stores[1].path) == "secret-note"
    assert restored.pre_restore_backup is not None
    raw_pre = restored.pre_restore_backup.read_bytes()
    assert b"SQLite format 3" not in raw_pre
    assert (
        inspect_backup(
            restored.pre_restore_backup, passphrase="correct horse"
        ).encrypted
        is True
    )


def test_backup_stores_keys_follow_env_override(tmp_path, monkeypatch):
    """默认存储清单包含主库与 7 个旁路库，路径随环境变量解析。"""
    main = tmp_path / "app.sqlite3"
    monkeypatch.setenv("MATHCOACH_DB", str(main))

    stores = backup_stores()

    assert [store.key for store in stores] == ["main", *SIDECAR_KEYS]
    assert stores[0].path == main
    assert all(store.path.parent == tmp_path for store in stores)


def test_cli_backup_verify_restore_flow(tmp_path, monkeypatch):
    """CLI 完成生成、校验、确认保护与恢复全流程。"""
    main = tmp_path / "app.sqlite3"
    monkeypatch.setenv("MATHCOACH_DB", str(main))
    _seed_main(main, receipt_count=1)
    backup_path = tmp_path / "cli.mcbak"

    assert backup_cli(["backup", "--output", str(backup_path)]) == 0
    assert backup_path.is_file()
    assert backup_cli(["verify", str(backup_path)]) == 0

    _add_receipt(main, 2)
    assert _receipt_count(main) == 2
    assert backup_cli(["restore", str(backup_path)]) == 2
    assert _receipt_count(main) == 2
    assert backup_cli(["restore", str(backup_path), "--confirm"]) == 0
    assert _receipt_count(main) == 1


def test_cli_encrypted_backup_requires_env_passphrase(tmp_path, monkeypatch):
    """CLI 加密备份必须从环境变量读取口令，不写入命令行参数。"""
    pytest.importorskip("cryptography")
    main = tmp_path / "app.sqlite3"
    monkeypatch.setenv("MATHCOACH_DB", str(main))
    _seed_main(main, receipt_count=1)
    backup_path = tmp_path / "cli-encrypted.mcbak"

    monkeypatch.delenv(PASSPHRASE_ENV, raising=False)
    assert (
        backup_cli(["backup", "--output", str(backup_path), "--encrypt"]) == 2
    )
    assert not backup_path.exists()

    monkeypatch.setenv(PASSPHRASE_ENV, "env-passphrase")
    assert (
        backup_cli(["backup", "--output", str(backup_path), "--encrypt"]) == 0
    )
    assert backup_path.read_bytes().startswith(
        b"MATHCOACH-BACKUP-ENCRYPTED-V1"
    )
    assert backup_cli(["verify", str(backup_path)]) == 0

    _add_receipt(main, 2)
    assert (
        backup_cli(["restore", str(backup_path), "--confirm"]) == 0
    )
    assert _receipt_count(main) == 1


def test_restore_accepts_consent_after_round_trip(tmp_path):
    """恢复后的主库仍可正常加载授权并写入。"""
    stores = _stores(tmp_path)
    _seed_main(stores[0].path, receipt_count=1)
    created = create_backup(
        tmp_path / "snapshot.mcbak", stores=stores, now=NOW
    )

    restored = restore_backup(created.data, stores=stores, auto_backup=False)
    assert restored.restored == ("main",)
    repository = SQLiteRepository(stores[0].path)
    try:
        assert repository.load_consent() == Consent(
            memory=True, mistake_book=True
        )
        repository.save_receipt(_receipt(9), "ex-9")
        assert len(repository.list_receipts(limit=None)) == 2
    finally:
        repository.close()
