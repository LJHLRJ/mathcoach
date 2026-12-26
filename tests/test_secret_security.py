"""密钥文件加固：原子写入、备份清理、权限收紧与可选加密。"""
from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from mathcoach.analytics.credentials import (
    load_analysis_credentials,
    save_analysis_credentials,
)
from mathcoach.memory.settings_repo import (
    load_ai_credentials,
    save_ai_credentials,
)
from mathcoach.security import secret_files


def test_secure_write_backs_up_previous_value_and_cleans_temp(
    tmp_path,
):
    """二次写入保留旧值备份，目录不残留临时文件。"""
    path = tmp_path / "secrets.local"
    first = secret_files.write_secret_mapping({"api_key": "one"}, path)
    second = secret_files.write_secret_mapping({"api_key": "two"}, path)

    assert first.backup_path is None
    assert second.backup_path == tmp_path / "secrets.local.bak"
    assert "two" in path.read_text(encoding="utf-8")
    assert "one" in second.backup_path.read_text(encoding="utf-8")
    leftovers = [item.name for item in tmp_path.iterdir() if item.name.endswith(".tmp")]
    assert leftovers == []
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert stat.S_IMODE(second.backup_path.stat().st_mode) == 0o600
        assert stat.S_IMODE(tmp_path.stat().st_mode) == 0o700


def test_clearing_credentials_removes_backup_copy(tmp_path):
    """清空凭据同时删除备份，避免残留旧密钥。"""
    path = tmp_path / "secrets.local"
    save_ai_credentials("sk-one", "https://one.example", path=path)
    save_ai_credentials("sk-two", "https://two.example", path=path)
    backup = tmp_path / "secrets.local.bak"
    assert backup.is_file()

    save_ai_credentials("", "", path=path)

    assert not path.exists()
    assert not backup.exists()
    assert load_ai_credentials(path) == ("", "")


def test_permission_hardening_failure_warns_without_blocking(
    tmp_path, monkeypatch
):
    """权限收紧失败只返回提示，不阻断凭据写入。"""
    monkeypatch.setattr(
        secret_files,
        "harden_directory",
        lambda _path: "目录权限加固失败：PermissionError",
    )
    monkeypatch.setattr(
        secret_files,
        "harden_file",
        lambda _path: "文件权限加固失败：PermissionError",
    )
    warnings: list[str] = []
    path = tmp_path / "secrets.local"

    save_ai_credentials("sk-still-saved", "", path=path, warnings=warnings)

    assert load_ai_credentials(path) == ("sk-still-saved", "")
    assert any("权限加固失败" in item for item in warnings)


def test_icacls_failure_returns_warning(monkeypatch):
    """icacls 异常或非零退出码转换为提示而不抛出。"""
    def raise_missing(*_args, **_kwargs):
        raise OSError("missing")

    monkeypatch.setattr(secret_files.subprocess, "run", raise_missing)
    assert "权限加固失败" in secret_files._run_icacls(
        Path("placeholder"), directory=False
    )

    class _Done:
        returncode = 5

    monkeypatch.setattr(
        secret_files.subprocess,
        "run",
        lambda *_args, **_kwargs: _Done(),
    )
    assert "icacls 返回 5" in secret_files._run_icacls(
        Path("placeholder"), directory=False
    )


def test_permission_notice_flags_loose_posix_mode(tmp_path, monkeypatch):
    """POSIX 权限过宽时返回可展示提示。"""
    path = tmp_path / "secrets.local"
    path.write_text("{}", encoding="utf-8")
    if os.name == "nt":
        assert secret_files.permission_notice(path) == ""
        return
    os.chmod(path, 0o644)
    assert "权限较宽" in secret_files.permission_notice(path)
    os.chmod(path, 0o600)
    assert secret_files.permission_notice(path) == ""


def test_unknown_or_corrupted_envelope_falls_back_to_empty(tmp_path):
    """损坏 JSON、未知信封与空映射都安全回退为空凭据。"""
    path = tmp_path / "secrets.local"
    path.write_text("{not-json", encoding="utf-8")
    assert load_ai_credentials(path) == ("", "")
    path.write_text('{"format": "unknown-v9", "data": "x"}', encoding="utf-8")
    assert load_ai_credentials(path) == ("", "")
    path.write_text('{"format": "dpapi-v9", "data": "x"}', encoding="utf-8")
    assert load_ai_credentials(path) == ("", "")


def test_symlink_secret_file_is_rejected(tmp_path):
    """符号链接目标被拒绝写入，避免凭据被重定向泄露。"""
    real = tmp_path / "real.txt"
    real.write_text("{}", encoding="utf-8")
    link = tmp_path / "secrets.local"
    try:
        link.symlink_to(real)
    except (OSError, NotImplementedError):
        pytest.skip("当前平台无法创建符号链接")
    with pytest.raises(OSError):
        secret_files.write_secret_text(link, "{}")
    assert real.read_text(encoding="utf-8") == "{}"


@pytest.mark.skipif(os.name != "nt", reason="DPAPI 仅 Windows 可用")
def test_dpapi_encrypted_credentials_round_trip(tmp_path, monkeypatch):
    """启用 DPAPI 后文件不含明文密钥，读取可还原且清空删除备份。"""
    monkeypatch.setenv(secret_files.ENCRYPTION_ENV, secret_files.ENCRYPTION_DPAPI)
    path = tmp_path / "analysis-secrets.local"

    save_analysis_credentials(
        "sk-hidden", "https://hidden.example", "hidden-model", path=path
    )
    raw = path.read_text(encoding="utf-8")
    assert "sk-hidden" not in raw
    assert secret_files.DPAPI_ENVELOPE_FORMAT in raw
    assert load_analysis_credentials(path) == (
        "sk-hidden",
        "https://hidden.example",
        "hidden-model",
    )

    save_analysis_credentials(
        "sk-hidden-2", "https://hidden.example", "hidden-model", path=path
    )
    backup = tmp_path / "analysis-secrets.local.bak"
    assert backup.is_file()
    assert "sk-hidden" not in backup.read_text(encoding="utf-8")

    save_analysis_credentials("", path=path)
    assert not path.exists()
    assert not backup.exists()


def test_encryption_failure_falls_back_to_plaintext(tmp_path, monkeypatch):
    """加密不可用时给出提示并按明文保存，保证凭据可读写。"""
    path = tmp_path / "secrets.local"
    monkeypatch.setenv(secret_files.ENCRYPTION_ENV, secret_files.ENCRYPTION_DPAPI)
    if os.name == "nt":
        monkeypatch.setattr(
            secret_files,
            "_dpapi_protect",
            lambda _data: (_ for _ in ()).throw(OSError("dpapi unavailable")),
        )
        expected = "系统加密不可用"
    else:
        expected = "当前平台不支持"

    result = secret_files.write_secret_mapping({"api_key": "sk-plain"}, path)

    assert result.encrypted is False
    assert expected in result.warning
    assert load_ai_credentials(path) == ("sk-plain", "")
