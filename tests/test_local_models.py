"""离线本地 AI 模型：目录、默认关闭、下载、存储、启用禁用、卸载与接口测试。"""
from __future__ import annotations

import hashlib
import http.server
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from streamlit.testing.v1 import AppTest

from mathcoach.domain.models import Exercise, ExerciseKind
from mathcoach.llm import FallbackProvider, OfflineProvider, build_provider
from mathcoach.llm.base import RenderTask
from mathcoach.local_models.catalog import (
    builtin_catalog,
    load_catalog,
    validate_artifact_filename,
)
from mathcoach.local_models.download import HttpDownloader
from mathcoach.local_models.integration import sync_provider_env
from mathcoach.local_models.manager import LocalModelManager
from mathcoach.local_models.models import (
    ADAPTER_CLI,
    ADAPTER_OPENAI_HTTP,
    ADAPTER_PYTHON,
    CAP_CHAT,
    CAP_EMBED,
    CAP_IMAGE,
    CAP_SPEECH,
    CAP_TRANSCRIBE,
    CAP_VISION,
    CATEGORIES,
    CATEGORY_EMBEDDING,
    CATEGORY_IMAGE,
    CATEGORY_LLM,
    CATEGORY_MULTIMODAL,
    CATEGORY_TTS,
    CATEGORY_VIDEO,
    LocalModelRequest,
    ModelAlreadyInstalledError,
    ModelBackendError,
    ModelCatalogError,
    ModelDownloadError,
    ModelFamily,
    ModelFeatureDisabledError,
    ModelNotEnabledError,
    ModelNotInstalledError,
    ModelPathError,
    ModelState,
    ModelVersion,
)
from mathcoach.local_models.runtime import (
    BackendRegistry,
    register_backend,
)
from mathcoach.local_models.storage import (
    load_state,
    save_state,
)

ROOT = Path(__file__).resolve().parents[1]
APP_PATH = ROOT / "app.py"


def _isolate_app_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> dict[str, Path]:
    """把主库、旁路库与本地模型路径全部指向临时目录。"""
    db = tmp_path / "mathcoach.sqlite3"
    monkeypatch.setenv("MATHCOACH_DB", str(db))
    for suffix in (
        "STEP",
        "DIALOG",
        "KC",
        "RECALL",
        "REPRESENTATION",
        "SCRATCH",
        "STUDY",
    ):
        monkeypatch.setenv(
            f"MATHCOACH_{suffix}_DB",
            str(tmp_path / f"{suffix.lower()}.sqlite3"),
        )
    models_root = tmp_path / "models"
    state_path = tmp_path / "local-models-state.json"
    catalog_path = tmp_path / "local-models-catalog.json"
    monkeypatch.setenv("MATHCOACH_MODELS_DIR", str(models_root))
    monkeypatch.setenv("MATHCOACH_LOCAL_MODELS_STATE", str(state_path))
    monkeypatch.setenv("MATHCOACH_LOCAL_MODELS_CATALOG", str(catalog_path))
    monkeypatch.delenv("MATHCOACH_LOCAL_LLM_VERSION", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    return {
        "db": db,
        "models_root": models_root,
        "state_path": state_path,
        "catalog_path": catalog_path,
    }


def _write_custom_catalog(
    path: Path,
    fixture: Path,
    *,
    family_id: str = "custom-demo",
    versions: tuple[str, ...] = ("1.0",),
    adapter: str = "custom_test",
    category: str = CATEGORY_LLM,
    capabilities: tuple[str, ...] = (CAP_CHAT,),
) -> Path:
    """写入一个使用本地 file:// 文件作为下载源的扩展目录。"""
    payload = fixture.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    data = {
        "families": [
            {
                "id": family_id,
                "name": "Custom Demo",
                "category": category,
                "publisher": "Test Publisher",
                "license": "MIT",
                "capabilities": list(capabilities),
                "adapter": adapter,
                "runtime_hint": "测试后端",
                "description": "用于测试的本地模型系列",
                "versions": [
                    {
                        "version": version,
                        "artifacts": [
                            {
                                "filename": "model.bin",
                                "url": fixture.as_uri(),
                                "size_bytes": len(payload),
                                "sha256": digest,
                            }
                        ],
                    }
                    for version in versions
                ],
            }
        ]
    }
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return path


def _manager_for(
    tmp_path: Path,
    catalog_path: Path,
    *,
    models_root: Path | None = None,
    state_path: Path | None = None,
    downloader: Any = None,
) -> LocalModelManager:
    """基于扩展目录创建隔离的管理器。"""
    return LocalModelManager(
        state_path=state_path or tmp_path / "state.json",
        models_root=models_root or tmp_path / "models",
        catalog=load_catalog(extra_paths=[catalog_path]),
        downloader=downloader,
    )


def _download_and_enable(
    manager: LocalModelManager,
    version_id: str,
    *,
    config: dict[str, Any] | None = None,
) -> None:
    """同步下载并启用一个版本，按需写入后端配置。"""
    if not manager.feature_enabled:
        manager.set_feature_enabled(True)
    task = manager.start_download(version_id, background=False)
    assert task.status == "completed", task.error
    manager.enable(version_id)
    if config is not None:
        manager.set_backend_config(version_id, config)


class _FakeBackend:
    """测试用自定义后端：返回能力与版本标识。"""

    adapter_id = "custom_test"

    def invoke(self, context, request):
        from mathcoach.local_models.models import LocalModelResponse

        if request.payload.get("fail"):
            return LocalModelResponse.failure("模拟后端失败")
        return LocalModelResponse.success(
            text=(
                f"{request.capability}:{context.version.version}:"
                f"{request.payload.get('prompt', '')}"
            )
        )


def test_builtin_catalog_covers_categories_families_and_versions() -> None:
    """内置目录覆盖七类模型与主流公开版本，版本标识唯一且都有下载来源。"""
    families = builtin_catalog()
    assert len(families) >= 40
    versions = [version for family in families for version in family.versions]
    assert len(versions) >= 250
    assert {family.category for family in families} == set(CATEGORIES)
    for category in CATEGORIES:
        category_versions = [
            version for version in versions if version.category == category
        ]
        assert len(category_versions) >= 10, category
    ids = [version.id for version in versions]
    assert len(ids) == len(set(ids))
    assert all(
        version.hf_repo or version.artifacts for version in versions
    )
    assert all(version.capabilities for version in versions)

    by_family = {family.id: family for family in families}
    llama_versions = {item.version for item in by_family["llama"].versions}
    assert {"3.1-8B-Instruct", "3.2-1B-Instruct", "3.3-70B-Instruct"} <= (
        llama_versions
    )
    qwen_versions = {item.version for item in by_family["qwen"].versions}
    assert {"2.5-7B-Instruct", "3-8B"} <= qwen_versions
    whisper_versions = {item.version for item in by_family["whisper"].versions}
    assert {
        "tiny",
        "base",
        "small",
        "medium",
        "large-v1",
        "large-v2",
        "large-v3",
        "large-v3-turbo",
    } <= whisper_versions
    sd_versions = {
        item.version for item in by_family["stable-diffusion"].versions
    }
    assert {"1.5", "2.1"} <= sd_versions
    assert by_family["sdxl"].category == CATEGORY_IMAGE
    assert by_family["flux"].category == CATEGORY_IMAGE
    assert by_family["qwen-vl"].category == CATEGORY_MULTIMODAL
    assert by_family["wan"].category == CATEGORY_VIDEO
    assert by_family["xtts"].category == CATEGORY_TTS
    assert by_family["bge"].category == CATEGORY_EMBEDDING


def test_extension_catalog_merges_and_validates(tmp_path: Path) -> None:
    """扩展清单可新增系列、为已有系列追加版本，并拒绝非法配置。"""
    fixture = tmp_path / "fixture.bin"
    fixture.write_bytes(b"model")
    catalog_path = _write_custom_catalog(tmp_path / "catalog.json", fixture)
    merged = load_catalog(extra_paths=[catalog_path])
    custom = next(family for family in merged if family.id == "custom-demo")
    assert custom.custom is True
    assert custom.versions[0].id == "custom-demo:1-0"
    assert custom.versions[0].artifacts[0].url.startswith("file://")

    extend_path = tmp_path / "extend.yaml"
    extend_path.write_text(
        (
            "families:\n"
            "  - id: llama\n"
            "    category: llm\n"
            "    versions:\n"
            "      - version: '5-1B-Instruct'\n"
            "        hf_repo: meta-llama/Llama-5-1B-Instruct\n"
        ),
        encoding="utf-8",
    )
    extended = load_catalog(extra_paths=[extend_path])
    llama = next(family for family in extended if family.id == "llama")
    assert any(
        version.version == "5-1B-Instruct" for version in llama.versions
    )

    bad_path = tmp_path / "bad.json"
    bad_path.write_text(
        json.dumps(
            {
                "families": [
                    {
                        "id": "bad-family",
                        "category": "unknown-type",
                        "capabilities": ["chat"],
                        "versions": [],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ModelCatalogError):
        load_catalog(extra_paths=[bad_path])
    with pytest.raises(ModelCatalogError):
        validate_artifact_filename("../evil.bin")
    with pytest.raises(ModelCatalogError):
        validate_artifact_filename("/abs.bin")


def test_default_state_is_closed_and_never_downloads_or_connects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """默认状态不写状态文件、不创建目录、不访问网络、不接入 Provider。"""
    state_path = tmp_path / "state.json"
    models_root = tmp_path / "models"
    manager = LocalModelManager(
        state_path=state_path,
        models_root=models_root,
    )
    assert manager.feature_enabled is False
    assert manager.provider_enabled is False
    assert manager.installed_versions() == []
    assert manager.enabled_versions() == ()
    assert manager.list_tasks() == []
    assert not state_path.exists()
    assert not models_root.exists()
    assert manager.versions(category=CATEGORY_LLM)
    assert manager.version_status("llama:3-1-8b-instruct") == "not_installed"

    def fail_network(*_args, **_kwargs):
        raise AssertionError("默认状态不得发起网络请求")

    monkeypatch.setattr("urllib.request.urlopen", fail_network)
    with pytest.raises(ModelFeatureDisabledError):
        manager.set_provider_enabled(True)
    with pytest.raises(ModelFeatureDisabledError):
        manager.start_download("llama:3-1-8b-instruct", background=False)

    env: dict[str, str] = {}
    assert sync_provider_env(state_path=state_path, environ=env) is None
    assert env == {}
    monkeypatch.delenv("MATHCOACH_LOCAL_LLM_VERSION", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert isinstance(build_provider(), OfflineProvider)


def test_download_flow_persists_install_and_all_versions(tmp_path: Path) -> None:
    """下载指定系列的全部版本：进度完成、文件落盘、状态持久化且可重建读取。"""
    fixture = tmp_path / "fixture.bin"
    payload = b"local-model-weights"
    fixture.write_bytes(payload)
    catalog_path = _write_custom_catalog(
        tmp_path / "catalog.json",
        fixture,
        versions=("1.0", "2.0", "3.0"),
    )
    state_path = tmp_path / "state.json"
    manager = _manager_for(
        tmp_path,
        catalog_path,
        state_path=state_path,
        models_root=tmp_path / "models",
    )
    manager.set_feature_enabled(True)
    for version_id in ("custom-demo:1-0", "custom-demo:2-0", "custom-demo:3-0"):
        task = manager.start_download(version_id, background=False)
        assert task.status == "completed"
        assert task.percent == 100.0
        assert task.downloaded_bytes == len(payload)
        assert task.total_bytes == len(payload)
        record = manager.installed(version_id)
        assert record is not None
        assert record.size_bytes == len(payload)
        assert record.root == str(tmp_path / "models")
        assert (Path(record.path) / "model.bin").read_bytes() == payload
        assert manager.verify_installed(version_id)[0] is True
    assert len(manager.installed_versions()) == 3
    assert state_path.is_file()

    reloaded = LocalModelManager(
        state_path=state_path,
        models_root=tmp_path / "models",
        catalog=load_catalog(extra_paths=[catalog_path]),
    )
    assert len(reloaded.installed_versions()) == 3
    assert reloaded.is_enabled("custom-demo:1-0") is False
    with pytest.raises(ModelAlreadyInstalledError):
        reloaded.start_download("custom-demo:1-0", background=False)


def test_download_progress_monitoring_cancel_and_failure_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """后台下载可监控进度并取消；校验失败时清理临时文件且不写入安装状态。"""
    fixture = tmp_path / "fixture.bin"
    payload = b"0123456789" * 10
    fixture.write_bytes(payload)
    catalog_path = _write_custom_catalog(
        tmp_path / "catalog.json", fixture, versions=("1.0", "2.0")
    )
    manager = _manager_for(tmp_path, catalog_path)
    manager.set_feature_enabled(True)

    started = threading.Event()

    class SlowDownloader:
        def download(self, version, destination, progress, cancel):
            destination.mkdir(parents=True, exist_ok=True)
            progress(50, 100, "slow.bin")
            started.set()
            deadline = time.time() + 5
            while time.time() < deadline:
                if cancel.is_set():
                    raise ModelDownloadError("下载已取消")
                time.sleep(0.01)
            (destination / "slow.bin").write_bytes(b"done")
            progress(100, 100, "slow.bin")
            return ("slow.bin",)

    snapshot = manager.start_download(
        "custom-demo:1-0", background=True, downloader=SlowDownloader()
    )
    assert started.wait(2)
    deadline = time.time() + 2
    current = snapshot
    while time.time() < deadline:
        current = manager.get_task(snapshot.id) or current
        if current.downloaded_bytes == 50:
            break
        time.sleep(0.01)
    assert current.status == "running"
    assert current.percent == 50.0
    assert current.current_file == "slow.bin"
    assert manager.cancel_download(snapshot.id) is True
    finished = manager.wait_for_task(snapshot.id, timeout=3)
    assert finished is not None and finished.status == "cancelled"
    assert manager.installed("custom-demo:1-0") is None
    partial_dirs = list((tmp_path / "models").rglob("*.partial-*"))
    assert partial_dirs == []

    class FailingDownloader:
        def download(self, version, destination, progress, cancel):
            destination.mkdir(parents=True, exist_ok=True)
            (destination / "broken.bin").write_bytes(b"x")
            progress(1, 2, "broken.bin")
            raise ModelDownloadError("模拟下载失败")

    failed = manager.start_download(
        "custom-demo:2-0", background=False, downloader=FailingDownloader()
    )
    assert failed.status == "failed"
    assert "模拟下载失败" in failed.error
    assert manager.installed("custom-demo:2-0") is None
    assert list((tmp_path / "models").rglob("*.partial-*")) == []

    bad_fixture = tmp_path / "bad.bin"
    bad_fixture.write_bytes(b"wrong-content")
    bad_catalog = tmp_path / "bad-catalog.json"
    bad_data = json.loads(catalog_path.read_text(encoding="utf-8"))
    artifact = bad_data["families"][0]["versions"][0]["artifacts"][0]
    artifact["url"] = bad_fixture.as_uri()
    artifact["size_bytes"] = len(b"wrong-content")
    artifact["sha256"] = "0" * 64
    bad_catalog.write_text(json.dumps(bad_data), encoding="utf-8")
    bad_manager = _manager_for(
        tmp_path,
        bad_catalog,
        state_path=tmp_path / "bad-state.json",
        models_root=tmp_path / "bad-models",
    )
    bad_manager.set_feature_enabled(True)
    bad_task = bad_manager.start_download("custom-demo:1-0", background=False)
    assert bad_task.status == "failed"
    assert "SHA-256" in bad_task.error
    assert bad_manager.installed("custom-demo:1-0") is None


def test_http_downloader_resolves_hf_repo_via_endpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Hugging Face 仓库解析路径可通过本地 HTTP 端点离线验证。"""
    files = {
        "config.json": b'{"model": "demo"}',
        "model.bin": b"weights-data",
        "README.md": b"ignored by include pattern",
    }

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            if self.path.startswith("/api/models/org/demo/tree/main"):
                payload = json.dumps(
                    [
                        {
                            "type": "file",
                            "path": name,
                            "size": len(content),
                            "lfs": {
                                "size": len(content),
                                "oid": hashlib.sha256(content).hexdigest(),
                            },
                        }
                        for name, content in files.items()
                    ]
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return
            prefix = "/org/demo/resolve/main/"
            if self.path.startswith(prefix):
                name = self.path[len(prefix) :]
                content = files.get(name)
                if content is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)
                return
            self.send_response(404)
            self.end_headers()

        def log_message(self, *_args):
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv(
        "HF_ENDPOINT", f"http://127.0.0.1:{server.server_address[1]}"
    )
    try:
        version = ModelVersion(
            id="hf-demo:1-0",
            family_id="hf-demo",
            family_name="HF Demo",
            version="1.0",
            display_name="HF Demo 1.0",
            category=CATEGORY_LLM,
            capabilities=(CAP_CHAT,),
            adapter_id=ADAPTER_OPENAI_HTTP,
            hf_repo="org/demo",
            hf_revision="main",
            include_patterns=("*.json", "*.bin"),
        )
        family = ModelFamily(
            id="hf-demo",
            name="HF Demo",
            category=CATEGORY_LLM,
            publisher="Test",
            description="",
            license="MIT",
            capabilities=(CAP_CHAT,),
            adapter_id=ADAPTER_OPENAI_HTTP,
            runtime_hint="",
            versions=(version,),
        )
        manager = LocalModelManager(
            state_path=tmp_path / "state.json",
            models_root=tmp_path / "models",
            catalog=[family],
            downloader=HttpDownloader(timeout_s=5),
        )
        manager.set_feature_enabled(True)
        task = manager.start_download("hf-demo:1-0", background=False)
        assert task.status == "completed", task.error
        record = manager.installed("hf-demo:1-0")
        assert record is not None
        base = Path(record.path)
        assert (base / "config.json").read_bytes() == files["config.json"]
        assert (base / "model.bin").read_bytes() == files["model.bin"]
        assert not (base / "README.md").exists()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_enable_disable_and_invoke_requires_explicit_state(
    tmp_path: Path,
) -> None:
    """未开启功能、未安装、未启用均拒绝调用；启用后通过注册后端稳定调用。"""
    fixture = tmp_path / "fixture.bin"
    fixture.write_bytes(b"weights")
    catalog_path = _write_custom_catalog(tmp_path / "catalog.json", fixture)
    manager = _manager_for(tmp_path, catalog_path)
    version_id = "custom-demo:1-0"
    register_backend("custom_test", _FakeBackend, replace=True)
    with pytest.raises(ModelFeatureDisabledError):
        manager.enable(version_id)
    manager.set_feature_enabled(True)
    with pytest.raises(ModelNotInstalledError):
        manager.enable(version_id)
    with pytest.raises(ModelNotInstalledError):
        manager.invoke(version_id, LocalModelRequest(CAP_CHAT, {}))
    task = manager.start_download(version_id, background=False)
    assert task.status == "completed"
    with pytest.raises(ModelNotEnabledError):
        manager.invoke(version_id, LocalModelRequest(CAP_CHAT, {}))
    manager.enable(version_id)
    assert manager.is_enabled(version_id) is True
    assert manager.active_version(CAP_CHAT) == version_id
    response = manager.invoke(
        version_id, LocalModelRequest(CAP_CHAT, {"prompt": "hi"})
    )
    assert response.ok and response.text == "chat:1.0:hi"
    with pytest.raises(ModelBackendError):
        manager.invoke(version_id, LocalModelRequest(CAP_IMAGE, {}))
    failure = manager.invoke(
        version_id, LocalModelRequest(CAP_CHAT, {"fail": True})
    )
    assert failure.ok is False and "模拟后端失败" in failure.error
    manager.disable(version_id)
    with pytest.raises(ModelNotEnabledError):
        manager.invoke(version_id, LocalModelRequest(CAP_CHAT, {}))
    assert manager.active_version(CAP_CHAT) is None
    manager.set_feature_enabled(False)
    with pytest.raises(ModelFeatureDisabledError):
        manager.invoke(version_id, LocalModelRequest(CAP_CHAT, {}))


def test_storage_root_management_and_path_safety(tmp_path: Path) -> None:
    """存储路径可保存切换，旧安装保持可用；非法路径被拒绝。"""
    fixture = tmp_path / "fixture.bin"
    fixture.write_bytes(b"weights")
    catalog_path = _write_custom_catalog(
        tmp_path / "catalog.json", fixture, versions=("1.0", "2.0")
    )
    first_root = tmp_path / "models-first"
    second_root = tmp_path / "models-second"
    manager = _manager_for(
        tmp_path, catalog_path, models_root=first_root
    )
    assert manager.models_root() == first_root
    manager.set_feature_enabled(True)
    manager.start_download("custom-demo:1-0", background=False)
    old_record = manager.installed("custom-demo:1-0")
    assert old_record is not None
    assert Path(old_record.path).is_relative_to(first_root)

    saved = manager.set_models_root(second_root)
    assert saved == second_root
    assert second_root.is_dir()
    assert manager.models_root() == second_root
    manager.start_download("custom-demo:2-0", background=False)
    new_record = manager.installed("custom-demo:2-0")
    assert new_record is not None
    assert Path(new_record.path).is_relative_to(second_root)
    assert Path(old_record.path).is_dir()

    for invalid in (
        "relative/models",
        str(ROOT / "models-should-not-write"),
        str(tmp_path / "not-a-dir"),
    ):
        if invalid.endswith("not-a-dir"):
            (tmp_path / "not-a-dir").write_text("file", encoding="utf-8")
        with pytest.raises(ModelPathError):
            manager.set_models_root(invalid)
    assert manager.models_root() == second_root

    freed = manager.uninstall("custom-demo:1-0")
    assert freed == len(b"weights")
    assert not Path(old_record.path).exists()
    assert manager.installed("custom-demo:1-0") is None
    with pytest.raises(ModelNotInstalledError):
        manager.uninstall("custom-demo:1-0")


def test_uninstall_clears_enabled_active_and_provider_state(
    tmp_path: Path,
) -> None:
    """卸载清理启用、当前模型与接入状态，避免悬空引用。"""
    fixture = tmp_path / "fixture.bin"
    fixture.write_bytes(b"weights")
    catalog_path = _write_custom_catalog(tmp_path / "catalog.json", fixture)
    manager = _manager_for(tmp_path, catalog_path)
    register_backend("custom_test", _FakeBackend, replace=True)
    _download_and_enable(manager, "custom-demo:1-0")
    manager.set_active(CAP_CHAT, "custom-demo:1-0")
    manager.set_provider_enabled(True)
    assert manager.provider_enabled is True
    manager.uninstall("custom-demo:1-0")
    assert manager.installed("custom-demo:1-0") is None
    assert manager.is_enabled("custom-demo:1-0") is False
    assert manager.active_version(CAP_CHAT) is None
    assert manager.provider_enabled is False
    env: dict[str, str] = {}
    assert (
        sync_provider_env(state_path=manager.state_path, environ=env) is None
    )


def test_state_file_corruption_keeps_safe_defaults(tmp_path: Path) -> None:
    """损坏状态文件按默认关闭处理；非法安装记录被跳过。"""
    state_path = tmp_path / "state.json"
    state_path.write_text("{broken", encoding="utf-8")
    state = load_state(state_path)
    assert state.feature_enabled is False
    assert state.provider_enabled is False
    assert state.installed == {}
    assert state.enabled == set()
    parsed = ModelState.from_mapping(
        {
            "feature_enabled": True,
            "installed": {
                "bad": {"version_id": "bad"},
                "ok": {
                    "version_id": "ok",
                    "family_id": "f",
                    "version": "1",
                    "category": CATEGORY_LLM,
                    "display_name": "OK",
                    "path": str(tmp_path / "p"),
                    "installed_at": "2026-12-27T00:00:00+00:00",
                },
            },
            "enabled": ["ok", "missing"],
            "active": {"chat": "ok", "unknown": "ok", "image": "missing"},
            "provider_enabled": True,
        }
    )
    assert set(parsed.installed) == {"ok"}
    assert parsed.enabled == {"ok"}
    assert parsed.active == {CAP_CHAT: "ok"}
    assert parsed.provider_enabled is True
    save_state(parsed, state_path)
    assert load_state(state_path).installed["ok"].display_name == "OK"


def test_runtime_http_cli_and_python_backends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """标准化接口覆盖 HTTP、CLI 与 Python 后端，可调用不同能力。"""
    fixture = tmp_path / "fixture.bin"
    fixture.write_bytes(b"weights")
    catalog_path = _write_custom_catalog(
        tmp_path / "catalog.json",
        fixture,
        adapter="unused",
        capabilities=(
            CAP_CHAT,
            CAP_VISION,
            CAP_IMAGE,
            CAP_TRANSCRIBE,
            CAP_SPEECH,
            CAP_EMBED,
        ),
    )
    requests_seen: list[tuple[str, bytes]] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length)
            requests_seen.append((self.path, body))
            if self.path.endswith("/chat/completions"):
                payload = json.dumps(
                    {
                        "model": "local-demo",
                        "choices": [
                            {"message": {"content": "本地回答"}}
                        ],
                    }
                ).encode("utf-8")
                self._send_json(payload)
            elif self.path.endswith("/images/generations"):
                import base64

                payload = json.dumps(
                    {"data": [{"b64_json": base64.b64encode(b"img").decode()}]}
                ).encode("utf-8")
                self._send_json(payload)
            elif self.path.endswith("/audio/transcriptions"):
                payload = json.dumps({"text": "转写结果"}).encode("utf-8")
                self._send_json(payload)
            elif self.path.endswith("/audio/speech"):
                payload = b"audio-bytes"
                self.send_response(200)
                self.send_header("Content-Type", "audio/mpeg")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            elif self.path.endswith("/embeddings"):
                payload = json.dumps(
                    {"data": [{"embedding": [0.1, 0.2]}]}
                ).encode("utf-8")
                self._send_json(payload)
            else:
                self.send_response(404)
                self.end_headers()

        def _send_json(self, payload: bytes) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_args):
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        manager = _manager_for(tmp_path, catalog_path)
        register_backend("custom_test", _FakeBackend, replace=True)
        _download_and_enable(
            manager,
            "custom-demo:1-0",
            config={
                "adapter": ADAPTER_OPENAI_HTTP,
                "base_url": f"http://127.0.0.1:{server.server_address[1]}/v1",
            },
        )
        chat = manager.invoke(
            "custom-demo:1-0",
            LocalModelRequest(CAP_CHAT, {"prompt": "你好"}),
        )
        assert chat.ok and chat.text == "本地回答"
        vision = manager.invoke(
            "custom-demo:1-0",
            LocalModelRequest(
                CAP_VISION,
                {"prompt": "看图", "images": [b"png-bytes"]},
            ),
        )
        assert vision.ok and vision.text == "本地回答"
        image = manager.invoke(
            "custom-demo:1-0",
            LocalModelRequest(CAP_IMAGE, {"prompt": "画一只猫"}),
        )
        assert image.ok and image.data["images"] == [b"img"]
        transcribe = manager.invoke(
            "custom-demo:1-0",
            LocalModelRequest(CAP_TRANSCRIBE, {"audio_bytes": b"wav"}),
        )
        assert transcribe.ok and transcribe.text == "转写结果"
        speech = manager.invoke(
            "custom-demo:1-0",
            LocalModelRequest(CAP_SPEECH, {"text": "朗读"}),
        )
        assert speech.ok and speech.data["audio_bytes"] == b"audio-bytes"
        embed = manager.invoke(
            "custom-demo:1-0",
            LocalModelRequest(CAP_EMBED, {"input": "文本"}),
        )
        assert embed.ok and embed.data["embeddings"] == [[0.1, 0.2]]
        paths = [path for path, _ in requests_seen]
        assert any(path.endswith("/chat/completions") for path in paths)
        assert any(path.endswith("/audio/transcriptions") for path in paths)

        cli_config = {
            "adapter": ADAPTER_CLI,
            "command": [sys.executable, "-c", "print('cli-ok')"],
        }
        manager.set_backend_config("custom-demo:1-0", cli_config)
        cli = manager.invoke(
            "custom-demo:1-0",
            LocalModelRequest(CAP_CHAT, {"prompt": "hi"}),
        )
        assert cli.ok and cli.text == "cli-ok"

        module_file = tmp_path / "custom_backend_module.py"
        module_file.write_text(
            (
                "def handle(request):\n"
                "    if request['capability'] == 'image':\n"
                "        return {'images': [b'custom-img']}\n"
                "    return {'text': f\"py:{request['capability']}:"
                "{request['payload'].get('prompt', '')}\"}\n"
            ),
            encoding="utf-8",
        )
        manager.set_backend_config(
            "custom-demo:1-0",
            {
                "adapter": ADAPTER_PYTHON,
                "module_path": str(module_file),
                "callable": "handle",
            },
        )
        py_text = manager.invoke(
            "custom-demo:1-0",
            LocalModelRequest(CAP_CHAT, {"prompt": "你好"}),
        )
        assert py_text.ok and py_text.text == "py:chat:你好"
        py_image = manager.invoke(
            "custom-demo:1-0",
            LocalModelRequest(CAP_IMAGE, {"prompt": "图"}),
        )
        assert py_image.ok and py_image.data["images"] == [b"custom-img"]

        manager.set_backend_config(
            "custom-demo:1-0",
            {"adapter": "missing-adapter"},
        )
        missing = manager.invoke(
            "custom-demo:1-0",
            LocalModelRequest(CAP_CHAT, {"prompt": "x"}),
        )
        assert missing.ok is False and "未注册" in missing.error
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)

    registry = BackendRegistry()
    registry.register("x", _FakeBackend)
    with pytest.raises(ModelBackendError):
        registry.register("x", _FakeBackend)
    assert "x" in registry.list_adapters()
    with pytest.raises(ModelBackendError):
        registry.create("missing")


def test_interface_supports_different_versions_and_capabilities(
    tmp_path: Path,
) -> None:
    """预留接口可同时接入不同版本与不同能力的模型并稳定返回结果。"""
    fixture = tmp_path / "fixture.bin"
    fixture.write_bytes(b"weights")
    catalog_path = _write_custom_catalog(
        tmp_path / "catalog.json",
        fixture,
        family_id="multi-type",
        versions=("llm-v1", "image-v2", "asr-v3", "tts-v4"),
        adapter="python",
        category=CATEGORY_LLM,
        capabilities=(CAP_CHAT, CAP_IMAGE, CAP_TRANSCRIBE, CAP_SPEECH),
    )
    manager = _manager_for(tmp_path, catalog_path)
    manager.set_feature_enabled(True)
    module_file = tmp_path / "multi_backend.py"
    module_file.write_text(
        (
            "def handle(request):\n"
            "    capability = request['capability']\n"
            "    version = request['version']\n"
            "    if capability == 'image':\n"
            "        return {'images': [f'img-{version}'.encode()]}\n"
            "    if capability == 'speech':\n"
            "        return {'audio_bytes': f'audio-{version}'.encode()}\n"
            "    return {'text': f'{capability}:{version}'}\n"
        ),
        encoding="utf-8",
    )
    for version_id in (
        "multi-type:llm-v1",
        "multi-type:image-v2",
        "multi-type:asr-v3",
        "multi-type:tts-v4",
    ):
        manager.start_download(version_id, background=False)
        manager.enable(version_id)
        manager.set_backend_config(
            version_id,
            {
                "adapter": ADAPTER_PYTHON,
                "module_path": str(module_file),
                "callable": "handle",
            },
        )
    llm = manager.invoke(
        "multi-type:llm-v1", LocalModelRequest(CAP_CHAT, {"prompt": "hi"})
    )
    image = manager.invoke(
        "multi-type:image-v2", LocalModelRequest(CAP_IMAGE, {"prompt": "画"})
    )
    asr = manager.invoke(
        "multi-type:asr-v3",
        LocalModelRequest(CAP_TRANSCRIBE, {"audio_bytes": b"wav"}),
    )
    tts = manager.invoke(
        "multi-type:tts-v4", LocalModelRequest(CAP_SPEECH, {"text": "说"})
    )
    assert llm.ok and llm.text == "chat:llm-v1"
    assert image.ok and image.data["images"] == [b"img-image-v2"]
    assert asr.ok and asr.text == "transcribe:asr-v3"
    assert tts.ok and tts.data["audio_bytes"] == b"audio-tts-v4"


def test_local_provider_integration_and_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """显式开启接入后 Provider 走本地模型；后端失败时自动回退离线模板。"""
    paths = _isolate_app_env(tmp_path, monkeypatch)
    fixture = tmp_path / "fixture.bin"
    fixture.write_bytes(b"weights")
    _write_custom_catalog(
        paths["catalog_path"], fixture, adapter="provider_test"
    )
    manager = LocalModelManager()
    calls: list[dict[str, Any]] = []

    class ProviderBackend:
        adapter_id = "provider_test"

        def invoke(self, context, request):
            from mathcoach.local_models.models import LocalModelResponse

            calls.append(dict(request.payload))
            messages = request.payload.get("messages", [])
            system = messages[0]["content"] if messages else ""
            if context.config.get("fail"):
                return LocalModelResponse.failure("本地服务不可用")
            if "JSON" in system or "json" in system:
                return LocalModelResponse.success(
                    text=json.dumps(
                        {
                            "normalized_value": "2",
                            "confidence": 0.9,
                            "reason": "本地解析",
                        },
                        ensure_ascii=False,
                    )
                )
            return LocalModelResponse.success(text="本地润色结果")

    register_backend("provider_test", ProviderBackend, replace=True)
    manager.set_feature_enabled(True)
    manager.start_download("custom-demo:1-0", background=False)
    manager.enable("custom-demo:1-0")
    manager.set_active(CAP_CHAT, "custom-demo:1-0")
    manager.set_provider_enabled(True)
    synced = sync_provider_env()
    assert synced == "custom-demo:1-0"
    provider = build_provider()
    assert isinstance(provider, FallbackProvider)
    rendered = provider.render(
        RenderTask(kind="explain", card_name="函数", content="讲解素材")
    )
    assert rendered == "本地润色结果"
    assert provider.complete("system", "user") == "本地润色结果"
    exercise = Exercise(
        id="ex-1",
        card_id="card-1",
        kind=ExerciseKind.FILL,
        stem="1+1=？",
        answer="2",
        solution_outline="直接相加",
    )
    parsed = provider.parse_freeform("二", exercise)
    assert parsed.normalized_value == "2"
    assert parsed.confidence == 0.9
    assert parsed.reason == "本地解析"
    assert calls

    manager.set_backend_config("custom-demo:1-0", {"fail": True})
    provider = build_provider()
    degraded = provider.render(
        RenderTask(kind="explain", card_name="函数", content="讲解素材")
    )
    assert isinstance(degraded, str) and degraded
    assert getattr(provider, "degraded", False) is True

    manager.set_provider_enabled(False)
    assert sync_provider_env() is None
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert isinstance(build_provider(), OfflineProvider)


def test_local_models_import_laziness() -> None:
    """导入设置页与 LLM 装配层不加载本地模型实现模块。"""
    code = (
        "import sys; import mathcoach.ui.settings; import mathcoach.llm; "
        "print('mathcoach.local_models' not in sys.modules, "
        "'mathcoach.local_models.manager' not in sys.modules)"
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT)
    completed = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == "True True"


def test_settings_ui_default_and_management_flow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """设置页默认不下载不接入；可保存路径、下载、启用并卸载指定版本。"""
    paths = _isolate_app_env(tmp_path, monkeypatch)
    fixture = tmp_path / "fixture.bin"
    fixture.write_bytes(b"ui-model-weights")
    _write_custom_catalog(
        paths["catalog_path"],
        fixture,
        family_id="custom-ui",
        versions=("1.0",),
    )
    at = AppTest.from_file(APP_PATH, default_timeout=30)
    at.run()
    assert not at.exception
    at.session_state["main_tabs"] = "设置"
    at.run()
    assert not at.exception
    markdown = " ".join(item.value for item in at.markdown)
    assert "离线本地 AI 模型（默认关闭）" in markdown
    assert any(
        "未下载任何本地模型，也未接入任何本地模型" in item.value
        for item in at.info
    )
    toggle = next(
        item
        for item in at.toggle
        if item.key == "local_models_feature_toggle"
    )
    assert toggle.value is False
    assert not paths["state_path"].exists()
    assert not paths["models_root"].exists()

    toggle.set_value(True).run()
    assert not at.exception
    state = load_state(paths["state_path"])
    assert state.feature_enabled is True
    assert state.installed == {}
    assert not paths["models_root"].exists()

    new_root = tmp_path / "ui-models-root"
    next(
        item for item in at.text_input if item.label == "模型存储目录"
    ).set_value(str(new_root)).run()
    next(
        button
        for button in at.button
        if button.label == "保存存储路径"
    ).click().run()
    assert not at.exception
    assert new_root.is_dir()
    assert load_state(paths["state_path"]).models_root == str(new_root)

    next(
        item for item in at.selectbox if item.label == "模型系列"
    ).select("custom-ui").run()
    assert not at.exception
    next(
        item for item in at.selectbox if item.label == "模型版本"
    ).select("custom-ui:1-0").run()
    assert not at.exception
    download_button = next(
        button
        for button in at.button
        if button.key == "local_models_download_custom-ui:1-0"
    )
    assert download_button.disabled is False
    download_button.click().run()
    deadline = time.time() + 10
    manager = LocalModelManager()
    while time.time() < deadline:
        if manager.installed("custom-ui:1-0") is not None:
            break
        time.sleep(0.05)
        at.run()
    assert manager.installed("custom-ui:1-0") is not None
    assert Path(manager.installed("custom-ui:1-0").path).is_relative_to(
        new_root
    )
    assert not at.exception

    enable_button = next(
        button
        for button in at.button
        if button.key == "local_models_enable_custom-ui:1-0"
    )
    enable_button.click().run()
    assert not at.exception
    manager = LocalModelManager()
    assert manager.is_enabled("custom-ui:1-0") is True
    assert manager.provider_enabled is False
    assert any("已启用" in item.value for item in at.success)

    confirm = next(
        box
        for box in at.checkbox
        if box.label.startswith("确认卸载")
    )
    confirm.set_value(True).run()
    next(
        button
        for button in at.button
        if button.key == "local_models_uninstall_custom-ui:1-0"
    ).click().run()
    assert not at.exception
    manager = LocalModelManager()
    assert manager.installed("custom-ui:1-0") is None
    assert not list(new_root.rglob("model.bin"))
    assert any("已卸载" in item.value for item in at.success)
