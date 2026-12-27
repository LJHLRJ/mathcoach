"""本地模型管理器：目录查询、下载任务、启用禁用、卸载与标准化调用。"""
from __future__ import annotations

import os
import threading
import uuid
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from .catalog import builtin_catalog, find_version, load_catalog
from .download import DownloadCancelled, Downloader, HttpDownloader
from .models import (
    CAP_CHAT,
    CAPABILITIES,
    TASK_CANCELLED,
    TASK_COMPLETED,
    TASK_FAILED,
    TASK_RUNNING,
    DownloadTask,
    DownloadTaskSnapshot,
    InstalledModel,
    LocalModelRequest,
    LocalModelResponse,
    ModelAlreadyInstalledError,
    ModelBackendError,
    ModelCatalogError,
    ModelDownloadError,
    ModelFamily,
    ModelFeatureDisabledError,
    ModelNotEnabledError,
    ModelNotFoundError,
    ModelNotInstalledError,
    ModelPathError,
    ModelState,
    ModelVersion,
    utc_now_iso,
)
from .runtime import BackendContext, get_backend
from .storage import (
    default_models_root,
    default_state_path,
    directory_size,
    ensure_models_root,
    list_installed_files,
    load_state,
    model_install_dir,
    path_within,
    remove_tree,
    save_state,
    validate_models_root,
)


class TaskRegistry:
    """进程内下载任务表：按状态文件路径共享，跨 Streamlit 重跑可见。"""

    def __init__(self) -> None:
        """创建空任务表。"""
        self._tasks: dict[str, DownloadTask] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._lock = threading.Lock()

    def add(self, task: DownloadTask) -> None:
        """登记新任务。"""
        with self._lock:
            self._tasks[task.id] = task

    def reserve(self, task: DownloadTask) -> None:
        """原子登记新任务；同一版本已有活动任务时拒绝。"""
        with self._lock:
            if any(
                existing.version_id == task.version_id and existing.active
                for existing in self._tasks.values()
            ):
                raise ModelDownloadError("该版本正在下载中。")
            self._tasks[task.id] = task

    def get(self, task_id: str) -> DownloadTask | None:
        """按标识取任务对象。"""
        with self._lock:
            return self._tasks.get(task_id)

    def register_thread(self, task_id: str, thread: threading.Thread) -> None:
        """登记任务线程，供等待完成使用。"""
        with self._lock:
            self._threads[task_id] = thread

    def snapshots(self, *, active_only: bool = False, limit: int = 50) -> list[DownloadTaskSnapshot]:
        """返回按创建时间倒序的任务快照。"""
        with self._lock:
            tasks = list(self._tasks.values())
        items = [task.snapshot() for task in tasks]
        if active_only:
            items = [item for item in items if item.active]
        items.sort(key=lambda item: item.created_at, reverse=True)
        return items[: max(1, int(limit))]

    def has_active(self, version_id: str) -> bool:
        """判断某版本是否有排队或运行中的任务。"""
        with self._lock:
            tasks = list(self._tasks.values())
        return any(
            task.version_id == version_id and task.active for task in tasks
        )

    def active_tasks(self) -> list[DownloadTask]:
        """返回全部活动任务对象。"""
        with self._lock:
            return [task for task in self._tasks.values() if task.active]

    def wait(self, task_id: str, timeout: float) -> DownloadTaskSnapshot | None:
        """等待任务线程结束并返回快照。"""
        with self._lock:
            thread = self._threads.get(task_id)
            task = self._tasks.get(task_id)
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=max(0.0, float(timeout)))
        return task.snapshot() if task is not None else None


_TASK_REGISTRIES: dict[str, TaskRegistry] = {}
_TASK_REGISTRIES_LOCK = threading.Lock()


def task_registry_for(state_path: Path | str) -> TaskRegistry:
    """按状态文件路径返回共享任务表。"""
    key = str(Path(state_path).resolve(strict=False))
    with _TASK_REGISTRIES_LOCK:
        registry = _TASK_REGISTRIES.get(key)
        if registry is None:
            registry = TaskRegistry()
            _TASK_REGISTRIES[key] = registry
        return registry


class LocalModelManager:
    """离线本地模型管理器：默认关闭，不自动下载也不自动接入。"""

    def __init__(
        self,
        *,
        state_path: Path | str | None = None,
        models_root: Path | str | None = None,
        catalog: Iterable[ModelFamily] | None = None,
        downloader: Downloader | None = None,
        task_registry: TaskRegistry | None = None,
    ) -> None:
        """加载状态与目录；不创建目录、不访问网络、不下载模型。

        Args:
            state_path: 状态文件路径；缺省使用数据目录下的默认路径。
            models_root: 存储根目录覆盖；状态中已保存自定义目录时优先。
            catalog: 显式模型目录；缺省加载内置目录与扩展清单。
            downloader: 下载器；缺省使用 ``HttpDownloader``。
            task_registry: 任务表；缺省按状态路径复用进程内任务表。
        """
        self.state_path = (
            Path(state_path) if state_path is not None else default_state_path()
        )
        self._explicit_root = (
            Path(models_root) if models_root is not None else None
        )
        self._lock = threading.RLock()
        self._state = load_state(self.state_path)
        self._catalog_error = ""
        if catalog is not None:
            families = tuple(catalog)
        else:
            try:
                families = load_catalog(
                    models_root=self._catalog_root()
                )
            except ModelCatalogError as exc:
                self._catalog_error = str(exc)
                families = builtin_catalog()
        self._families = families
        self._versions: dict[str, ModelVersion] = {}
        for family in families:
            for version in family.versions:
                self._versions[version.id] = version
        self._downloader = downloader or HttpDownloader()
        self._registry = task_registry or task_registry_for(self.state_path)

    @property
    def catalog_error(self) -> str:
        """扩展目录加载失败原因；正常时为空串。"""
        return self._catalog_error

    def _catalog_root(self) -> Path | None:
        """返回可用于读取扩展清单的存储根目录；非法路径返回 None。"""
        try:
            return validate_models_root(self.models_root())
        except ModelPathError:
            return None

    def _save_locked(self) -> None:
        """在持有锁时保存状态文件。"""
        save_state(self._state, self.state_path)

    def _persist(self) -> None:
        """线程安全地保存状态。"""
        with self._lock:
            self._save_locked()

    def reload(self) -> None:
        """从磁盘重新读取状态，保留当前目录与任务表。"""
        with self._lock:
            self._state = load_state(self.state_path)

    @property
    def state(self) -> ModelState:
        """返回当前状态副本，避免外部直接修改内部对象。"""
        with self._lock:
            return ModelState.from_mapping(self._state.to_mapping())

    @property
    def feature_enabled(self) -> bool:
        """本地模型功能总开关，默认关闭。"""
        with self._lock:
            return self._state.feature_enabled

    @property
    def provider_enabled(self) -> bool:
        """是否已将本地语言模型接入 AI 提示与答疑，默认关闭。"""
        with self._lock:
            return self._state.provider_enabled

    def set_feature_enabled(self, enabled: bool) -> None:
        """开启或关闭本地模型功能；关闭时不删除已安装文件。"""
        with self._lock:
            value = bool(enabled)
            if self._state.feature_enabled == value:
                return
            self._state.feature_enabled = value
            if not value:
                self._state.provider_enabled = False
            self._save_locked()

    def set_provider_enabled(self, enabled: bool) -> None:
        """开启或关闭本地语言模型接入；开启前要求已启用可用对话模型。"""
        with self._lock:
            value = bool(enabled)
            if value:
                if not self._state.feature_enabled:
                    raise ModelFeatureDisabledError("请先开启离线本地模型功能。")
                active = self._state.active.get(CAP_CHAT)
                if (
                    not active
                    or active not in self._state.installed
                    or active not in self._state.enabled
                ):
                    raise ModelBackendError(
                        "请先启用并选择一个本地对话模型，再开启接入。"
                    )
            self._state.provider_enabled = value
            self._save_locked()

    def models_root(self) -> Path:
        """返回当前存储根目录；不会创建目录。"""
        with self._lock:
            custom = self._state.models_root
        if custom:
            return Path(custom)
        if self._explicit_root is not None:
            return self._explicit_root
        return default_models_root()

    def set_models_root(self, path: Path | str) -> Path:
        """保存并创建新的存储根目录；已安装模型保持原路径。"""
        target = ensure_models_root(path)
        with self._lock:
            self._state.models_root = str(target)
            self._save_locked()
        return target

    def families(self) -> tuple[ModelFamily, ...]:
        """返回全部模型系列。"""
        return self._families

    def versions(self, *, category: str | None = None) -> list[ModelVersion]:
        """按目录顺序返回版本列表，可按类型过滤。"""
        result: list[ModelVersion] = []
        for family in self._families:
            if category is not None and family.category != category:
                continue
            result.extend(family.versions)
        return result

    def get_version(self, version_id: str) -> ModelVersion:
        """按版本标识取元数据；不存在时抛出 ``ModelNotFoundError``。"""
        version = self._versions.get(version_id) or find_version(
            self._families, version_id
        )
        if version is None:
            raise ModelNotFoundError(f"未找到模型版本：{version_id}")
        return version

    def installed(self, version_id: str) -> InstalledModel | None:
        """返回安装记录；未安装时为 None。"""
        with self._lock:
            return self._state.installed.get(version_id)

    def installed_versions(self) -> list[InstalledModel]:
        """按安装时间倒序返回已安装记录。"""
        with self._lock:
            items = list(self._state.installed.values())
        items.sort(key=lambda item: item.installed_at, reverse=True)
        return items

    def enabled_versions(self) -> tuple[str, ...]:
        """返回已启用版本标识。"""
        with self._lock:
            return tuple(sorted(self._state.enabled))

    def is_enabled(self, version_id: str) -> bool:
        """判断版本是否已启用。"""
        with self._lock:
            return version_id in self._state.enabled

    def enable(self, version_id: str) -> None:
        """启用已安装版本；不会触发下载或自动接入。"""
        version = self.get_version(version_id)
        with self._lock:
            if not self._state.feature_enabled:
                raise ModelFeatureDisabledError("请先开启离线本地模型功能。")
            if version_id not in self._state.installed:
                raise ModelNotInstalledError("请先下载并安装该模型版本。")
            self._state.enabled.add(version_id)
            if (
                CAP_CHAT in version.capabilities
                and CAP_CHAT not in self._state.active
            ):
                self._state.active[CAP_CHAT] = version_id
            self._save_locked()

    def disable(self, version_id: str) -> None:
        """禁用版本并清除其当前能力选择；如接入依赖它则关闭接入。"""
        with self._lock:
            self._state.enabled.discard(version_id)
            removed_active = [
                key
                for key, value in self._state.active.items()
                if value == version_id
            ]
            for key in removed_active:
                self._state.active.pop(key, None)
            if self._state.provider_enabled and not self._state.active.get(
                CAP_CHAT
            ):
                self._state.provider_enabled = False
            self._save_locked()

    def set_active(self, capability: str, version_id: str | None) -> None:
        """设置某能力当前选中的版本；None 表示取消选择。"""
        if capability not in CAPABILITIES:
            raise ModelBackendError(f"未知模型能力：{capability}")
        with self._lock:
            if version_id is None:
                self._state.active.pop(capability, None)
                if capability == CAP_CHAT:
                    self._state.provider_enabled = False
                self._save_locked()
                return
            version = self.get_version(version_id)
            if capability not in version.capabilities:
                raise ModelBackendError("该模型版本不支持所选能力。")
            if version_id not in self._state.installed:
                raise ModelNotInstalledError("请先下载并安装该模型版本。")
            if version_id not in self._state.enabled:
                raise ModelNotEnabledError("请先启用该模型版本。")
            self._state.active[capability] = version_id
            self._save_locked()

    def active_version(self, capability: str) -> str | None:
        """返回某能力当前选中的版本标识。"""
        with self._lock:
            return self._state.active.get(capability)

    def backend_config(self, version_id: str) -> dict[str, Any]:
        """返回某版本的后端配置副本。"""
        with self._lock:
            return dict(self._state.backend_configs.get(version_id, {}))

    def set_backend_config(
        self, version_id: str, config: Mapping[str, Any]
    ) -> None:
        """保存某版本的后端配置覆盖。"""
        self.get_version(version_id)
        cleaned = {
            str(key): value
            for key, value in config.items()
            if isinstance(key, str) and key.strip()
        }
        with self._lock:
            if cleaned:
                self._state.backend_configs[version_id] = cleaned
            else:
                self._state.backend_configs.pop(version_id, None)
            self._save_locked()

    def version_status(self, version_id: str) -> str:
        """返回版本状态：not_installed / downloading / installed / enabled。"""
        if self._registry.has_active(version_id):
            return "downloading"
        if self.installed(version_id) is not None:
            return "enabled" if self.is_enabled(version_id) else "installed"
        return "not_installed"

    def start_download(
        self,
        version_id: str,
        *,
        background: bool = True,
        downloader: Downloader | None = None,
        allow_installed: bool = False,
    ) -> DownloadTaskSnapshot:
        """开始下载指定版本；默认后台线程执行并可轮询进度。"""
        version = self.get_version(version_id)
        with self._lock:
            if not self._state.feature_enabled:
                raise ModelFeatureDisabledError("请先开启离线本地模型功能。")
            if not version.has_download_source:
                raise ModelDownloadError("该版本没有配置下载来源。")
            if (
                version_id in self._state.installed
                and not allow_installed
            ):
                raise ModelAlreadyInstalledError("该版本已安装，如需重装请先卸载。")
        if self._registry.has_active(version_id):
            raise ModelDownloadError("该版本正在下载中。")
        root = ensure_models_root(self.models_root())
        final_dir = model_install_dir(root, version)
        task_id = uuid.uuid4().hex[:12]
        staging = final_dir.with_name(
            f".{final_dir.name}.partial-{task_id}"
        )
        if not path_within(staging, root):
            raise ModelPathError("下载临时目录越出存储根目录")
        if staging.exists():
            remove_tree(staging, root)
        task = DownloadTask(id=task_id, version_id=version_id)
        self._registry.reserve(task)
        downloader_instance = downloader or self._downloader

        def progress(downloaded: int, total: int, current_file: str) -> None:
            updates: dict[str, Any] = {
                "downloaded_bytes": max(0, int(downloaded)),
            }
            if total > 0:
                updates["total_bytes"] = int(total)
            if current_file:
                updates["current_file"] = current_file
            task.update(**updates)

        def run() -> None:
            task.update(status=TASK_RUNNING, started_at=utc_now_iso())
            try:
                files = downloader_instance.download(
                    version, staging, progress, task._cancel
                )
                if task.cancelled:
                    raise DownloadCancelled("下载已取消")
                if not staging.is_dir():
                    raise ModelDownloadError("下载器未生成模型目录。")
                size_bytes = directory_size(staging)
                with self._lock:
                    old_record = self._state.installed.get(version_id)
                    if old_record is not None and old_record.path:
                        old_root = old_record.root or str(root)
                        if path_within(old_record.path, old_root):
                            remove_tree(old_record.path, old_root)
                    if final_dir.exists():
                        remove_tree(final_dir, root)
                    final_dir.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(staging, final_dir)
                    installed_files = list_installed_files(final_dir)
                    record = InstalledModel(
                        version_id=version.id,
                        family_id=version.family_id,
                        version=version.version,
                        category=version.category,
                        display_name=version.display_name,
                        path=str(final_dir),
                        installed_at=utc_now_iso(),
                        size_bytes=size_bytes,
                        files=installed_files or tuple(files),
                        adapter_id=version.adapter_id,
                        root=str(root),
                    )
                    self._state.installed[version_id] = record
                    self._save_locked()
                total_bytes = task.total_bytes or size_bytes
                task.update(
                    status=TASK_COMPLETED,
                    downloaded_bytes=total_bytes,
                    total_bytes=total_bytes,
                    current_file="",
                    files_done=len(installed_files or files),
                    files_total=len(installed_files or files),
                    finished_at=utc_now_iso(),
                    error="",
                )
            except DownloadCancelled:
                if staging.exists():
                    try:
                        remove_tree(staging, root)
                    except ModelPathError:
                        pass
                task.update(
                    status=TASK_CANCELLED,
                    current_file="",
                    error="下载已取消",
                    finished_at=utc_now_iso(),
                )
            except ModelDownloadError as exc:
                if staging.exists():
                    try:
                        remove_tree(staging, root)
                    except ModelPathError:
                        pass
                cancelled = task.cancelled or isinstance(
                    exc, DownloadCancelled
                )
                task.update(
                    status=TASK_CANCELLED if cancelled else TASK_FAILED,
                    current_file="",
                    error=(
                        "下载已取消"
                        if cancelled
                        else str(exc)[:240]
                    ),
                    finished_at=utc_now_iso(),
                )
            except Exception:
                if staging.exists():
                    try:
                        remove_tree(staging, root)
                    except ModelPathError:
                        pass
                task.update(
                    status=TASK_FAILED,
                    current_file="",
                    error="下载失败，请检查网络连接、磁盘空间与模型文件配置后重试。",
                    finished_at=utc_now_iso(),
                )

        if background:
            thread = threading.Thread(
                target=run,
                name=f"local-model-download-{task_id[:8]}",
                daemon=True,
            )
            self._registry.register_thread(task_id, thread)
            thread.start()
            return task.snapshot()
        run()
        return task.snapshot()

    def get_task(self, task_id: str) -> DownloadTaskSnapshot | None:
        """返回单个任务快照。"""
        task = self._registry.get(task_id)
        return task.snapshot() if task is not None else None

    def list_tasks(
        self, *, active_only: bool = False, limit: int = 50
    ) -> list[DownloadTaskSnapshot]:
        """返回任务快照列表，按创建时间倒序。"""
        return self._registry.snapshots(active_only=active_only, limit=limit)

    def wait_for_task(
        self, task_id: str, timeout: float = 10.0
    ) -> DownloadTaskSnapshot | None:
        """等待任务结束并返回快照。"""
        return self._registry.wait(task_id, timeout)

    def cancel_download(self, task_id: str) -> bool:
        """请求取消排队或运行中的任务。"""
        task = self._registry.get(task_id)
        if task is None or not task.active:
            return False
        task.cancel()
        return True

    def cancel_all_downloads(self) -> int:
        """请求取消全部活动任务，返回取消数量。"""
        tasks = self._registry.active_tasks()
        for task in tasks:
            task.cancel()
        return len(tasks)

    def verify_installed(self, version_id: str) -> tuple[bool, list[str]]:
        """检查安装目录与文件是否完整；返回是否完整与问题列表。"""
        record = self.installed(version_id)
        if record is None:
            return False, ["该版本尚未安装。"]
        issues: list[str] = []
        base = Path(record.path)
        if not base.exists() or not base.is_dir():
            issues.append("安装目录不存在。")
            return False, issues
        for relative in record.files:
            if ".." in Path(relative).parts or Path(relative).is_absolute():
                issues.append(f"文件记录非法：{relative}")
                continue
            if not (base / relative).is_file():
                issues.append(f"缺少文件：{relative}")
        if not record.files and not list_installed_files(base):
            issues.append("安装目录为空。")
        return not issues, issues

    def uninstall(self, version_id: str) -> int:
        """卸载版本：删除本地文件并清理启用、选中与接入状态，返回释放字节。"""
        if self._registry.has_active(version_id):
            raise ModelDownloadError("该版本正在下载中，请先取消下载。")
        with self._lock:
            record = self._state.installed.get(version_id)
        if record is None:
            raise ModelNotInstalledError("该版本尚未安装。")
        root_text = record.root or str(self.models_root())
        if not path_within(record.path, root_text):
            raise ModelPathError("拒绝删除存储根目录之外的模型文件。")
        freed = remove_tree(record.path, root_text)
        with self._lock:
            self._state.installed.pop(version_id, None)
            self._state.enabled.discard(version_id)
            for capability, selected in list(self._state.active.items()):
                if selected == version_id:
                    self._state.active.pop(capability, None)
            if self._state.provider_enabled and not self._state.active.get(
                CAP_CHAT
            ):
                self._state.provider_enabled = False
            self._state.backend_configs.pop(version_id, None)
            self._save_locked()
        return freed

    def invoke(
        self,
        version_id: str,
        request: LocalModelRequest,
        *,
        backend_config: Mapping[str, Any] | None = None,
    ) -> LocalModelResponse:
        """通过标准化接口调用已启用版本；默认关闭或未启用时拒绝。"""
        version = self.get_version(version_id)
        with self._lock:
            if not self._state.feature_enabled:
                raise ModelFeatureDisabledError("请先开启离线本地模型功能。")
            record = self._state.installed.get(version_id)
            if record is None:
                raise ModelNotInstalledError("该版本尚未安装。")
            if version_id not in self._state.enabled:
                raise ModelNotEnabledError("该版本尚未启用。")
            if request.capability not in version.capabilities:
                raise ModelBackendError(
                    f"该模型版本不支持能力：{request.capability}"
                )
            config = dict(self._state.backend_configs.get(version_id, {}))
        if not Path(record.path).is_dir():
            raise ModelNotInstalledError("安装文件缺失，请重新下载或校验。")
        if backend_config is not None:
            config.update(dict(backend_config))
        adapter_id = str(
            config.get("adapter", config.get("adapter_id", version.adapter_id))
        ).strip()
        context = BackendContext(
            version=version,
            model_dir=Path(record.path),
            installed=record,
            config=config,
        )
        try:
            backend = get_backend(adapter_id)
            return backend.invoke(context, request)
        except ModelBackendError as exc:
            return LocalModelResponse.failure(str(exc))
        except Exception:
            return LocalModelResponse.failure(
                "本地模型调用失败，请检查本地服务与后端配置后重试。"
            )


__all__ = ["LocalModelManager", "TaskRegistry", "task_registry_for"]
