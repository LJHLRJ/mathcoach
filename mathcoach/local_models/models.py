"""离线本地模型的数据模型与常量：只描述元数据、状态与任务，不执行推理。"""
from __future__ import annotations

import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

MODEL_STATE_SCHEMA_VERSION: int = 1

CATEGORY_LLM: str = "llm"
CATEGORY_MULTIMODAL: str = "multimodal"
CATEGORY_IMAGE: str = "image"
CATEGORY_VIDEO: str = "video"
CATEGORY_ASR: str = "asr"
CATEGORY_TTS: str = "tts"
CATEGORY_EMBEDDING: str = "embedding"

CATEGORIES: tuple[str, ...] = (
    CATEGORY_LLM,
    CATEGORY_MULTIMODAL,
    CATEGORY_IMAGE,
    CATEGORY_VIDEO,
    CATEGORY_ASR,
    CATEGORY_TTS,
    CATEGORY_EMBEDDING,
)
CATEGORY_LABELS: dict[str, str] = {
    CATEGORY_LLM: "大语言模型",
    CATEGORY_MULTIMODAL: "多模态模型",
    CATEGORY_IMAGE: "图像生成模型",
    CATEGORY_VIDEO: "视频生成模型",
    CATEGORY_ASR: "语音识别模型",
    CATEGORY_TTS: "语音合成模型",
    CATEGORY_EMBEDDING: "向量嵌入模型",
}

CAP_CHAT: str = "chat"
CAP_VISION: str = "vision"
CAP_IMAGE: str = "image"
CAP_VIDEO: str = "video"
CAP_TRANSCRIBE: str = "transcribe"
CAP_SPEECH: str = "speech"
CAP_EMBED: str = "embed"

CAPABILITIES: tuple[str, ...] = (
    CAP_CHAT,
    CAP_VISION,
    CAP_IMAGE,
    CAP_VIDEO,
    CAP_TRANSCRIBE,
    CAP_SPEECH,
    CAP_EMBED,
)
CAPABILITY_LABELS: dict[str, str] = {
    CAP_CHAT: "对话生成",
    CAP_VISION: "视觉理解",
    CAP_IMAGE: "图像生成",
    CAP_VIDEO: "视频生成",
    CAP_TRANSCRIBE: "语音识别",
    CAP_SPEECH: "语音合成",
    CAP_EMBED: "文本向量",
}

TASK_QUEUED: str = "queued"
TASK_RUNNING: str = "running"
TASK_COMPLETED: str = "completed"
TASK_FAILED: str = "failed"
TASK_CANCELLED: str = "cancelled"
TASK_STATUSES: tuple[str, ...] = (
    TASK_QUEUED,
    TASK_RUNNING,
    TASK_COMPLETED,
    TASK_FAILED,
    TASK_CANCELLED,
)
TERMINAL_TASK_STATUSES: frozenset[str] = frozenset(
    {TASK_COMPLETED, TASK_FAILED, TASK_CANCELLED}
)
TASK_STATUS_LABELS: dict[str, str] = {
    TASK_QUEUED: "排队中",
    TASK_RUNNING: "下载中",
    TASK_COMPLETED: "已完成",
    TASK_FAILED: "失败",
    TASK_CANCELLED: "已取消",
}

ADAPTER_OPENAI_HTTP: str = "openai_http"
ADAPTER_CLI: str = "cli"
ADAPTER_PYTHON: str = "python"


class LocalModelError(RuntimeError):
    """离线本地模型操作的基类异常；消息可直接展示。"""


class ModelCatalogError(LocalModelError):
    """模型目录或扩展清单格式非法。"""


class ModelNotFoundError(LocalModelError):
    """指定版本不在模型目录中。"""


class ModelNotInstalledError(LocalModelError):
    """指定版本尚未下载安装。"""


class ModelAlreadyInstalledError(LocalModelError):
    """指定版本已经安装。"""


class ModelNotEnabledError(LocalModelError):
    """指定版本尚未启用。"""


class ModelFeatureDisabledError(LocalModelError):
    """本地模型功能未开启。"""


class ModelPathError(LocalModelError):
    """存储路径不合法或不可写。"""


class ModelDownloadError(LocalModelError):
    """下载任务失败或取消。"""


class ModelBackendError(LocalModelError):
    """运行时后端未注册、配置缺失或调用失败。"""


def utc_now_iso() -> str:
    """返回当前 UTC 时间 ISO 字符串。"""
    return datetime.now(timezone.utc).isoformat()


def _as_bool(value: object, default: bool = False) -> bool:
    """严格解析布尔值；无法识别时返回默认值。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in {"true", "1", "yes", "on"}:
            return True
        if text in {"false", "0", "no", "off"}:
            return False
    return default


@dataclass(frozen=True)
class ModelArtifact:
    """一个可直接下载的模型文件。

    Attributes:
        filename: 相对版本目录的文件路径。
        url: 下载地址，支持 http(s) 与 file。
        size_bytes: 已知字节数；0 表示未知。
        sha256: 可选 SHA-256 校验值。
        required: 是否必须成功下载。
    """

    filename: str
    url: str
    size_bytes: int = 0
    sha256: str = ""
    required: bool = True

    def to_mapping(self) -> dict[str, Any]:
        """转为可 JSON 序列化的字典。"""
        return {
            "filename": self.filename,
            "url": self.url,
            "size_bytes": self.size_bytes,
            "sha256": self.sha256,
            "required": self.required,
        }

    @classmethod
    def from_mapping(cls, data: object) -> ModelArtifact | None:
        """从映射恢复；字段非法时返回 None。"""
        if not isinstance(data, Mapping):
            return None
        filename = str(data.get("filename", "")).strip()
        url = str(data.get("url", "")).strip()
        if not filename or not url:
            return None
        try:
            size_bytes = max(0, int(data.get("size_bytes", 0) or 0))
        except (TypeError, ValueError):
            size_bytes = 0
        sha256 = str(data.get("sha256", "")).strip().lower()
        return cls(
            filename=filename,
            url=url,
            size_bytes=size_bytes,
            sha256=sha256,
            required=_as_bool(data.get("required", True), True),
        )


@dataclass(frozen=True)
class ModelVersion:
    """模型系列下的一个公开版本。

    Attributes:
        id: 全局唯一版本标识，格式 ``family_id:version_slug``。
        family_id: 所属模型系列标识。
        family_name: 模型系列名称。
        version: 版本标签，如 ``3.1-8B-Instruct``。
        display_name: 界面展示名称。
        category: 模型类型，取值见 ``CATEGORIES``。
        capabilities: 支持的能力集合。
        adapter_id: 默认运行时适配器标识。
        hf_repo: Hugging Face 仓库标识；下载时解析仓库文件列表。
        hf_revision: 仓库分支、标签或提交。
        include_patterns: 仓库文件过滤通配符；为空表示全部文件。
        artifacts: 直接下载文件列表。
        parameter_size: 参数量或规格说明。
        license: 许可证名称。
        released: 发布日期或版本时间说明。
        runtime_hint: 推荐本地推理引擎说明。
        notes: 版本补充说明。
        publisher: 发布方。
        description: 模型系列简介。
        recommended: 是否标记为推荐入门版本。
        custom: 是否来自扩展目录。
    """

    id: str
    family_id: str
    family_name: str
    version: str
    display_name: str
    category: str
    capabilities: tuple[str, ...]
    adapter_id: str = ADAPTER_OPENAI_HTTP
    hf_repo: str = ""
    hf_revision: str = "main"
    include_patterns: tuple[str, ...] = ()
    artifacts: tuple[ModelArtifact, ...] = ()
    parameter_size: str = ""
    license: str = ""
    released: str = ""
    runtime_hint: str = ""
    notes: str = ""
    publisher: str = ""
    description: str = ""
    recommended: bool = False
    custom: bool = False

    @property
    def source_repo(self) -> str:
        """返回上游仓库地址或首个直接下载地址。"""
        if self.hf_repo:
            return f"https://huggingface.co/{self.hf_repo}"
        if self.artifacts:
            return self.artifacts[0].url
        return ""

    @property
    def has_download_source(self) -> bool:
        """是否存在可解析的下载来源。"""
        return bool(self.hf_repo or self.artifacts)

    def to_mapping(self) -> dict[str, Any]:
        """转为可 JSON 序列化的字典。"""
        return {
            "id": self.id,
            "family_id": self.family_id,
            "family_name": self.family_name,
            "version": self.version,
            "display_name": self.display_name,
            "category": self.category,
            "capabilities": list(self.capabilities),
            "adapter_id": self.adapter_id,
            "hf_repo": self.hf_repo,
            "hf_revision": self.hf_revision,
            "include_patterns": list(self.include_patterns),
            "artifacts": [item.to_mapping() for item in self.artifacts],
            "parameter_size": self.parameter_size,
            "license": self.license,
            "released": self.released,
            "runtime_hint": self.runtime_hint,
            "notes": self.notes,
            "publisher": self.publisher,
            "description": self.description,
            "recommended": self.recommended,
            "custom": self.custom,
        }


@dataclass(frozen=True)
class ModelFamily:
    """一组同源模型及其全部版本。

    Attributes:
        id: 模型系列标识。
        name: 模型系列名称。
        category: 模型类型。
        publisher: 发布方。
        description: 系列简介。
        license: 默认许可证。
        capabilities: 默认能力集合。
        adapter_id: 默认运行时适配器。
        runtime_hint: 默认推理引擎说明。
        versions: 版本列表，按展示顺序排列。
        custom: 是否来自扩展目录。
    """

    id: str
    name: str
    category: str
    publisher: str
    description: str
    license: str
    capabilities: tuple[str, ...]
    adapter_id: str
    runtime_hint: str
    versions: tuple[ModelVersion, ...]
    custom: bool = False

    def version(self, version_id: str) -> ModelVersion | None:
        """按版本 ID 查找版本；不存在时返回 None。"""
        return next(
            (item for item in self.versions if item.id == version_id), None
        )

    def to_mapping(self) -> dict[str, Any]:
        """转为可 JSON 序列化的字典。"""
        return {
            "id": self.id,
            "name": self.name,
            "category": self.category,
            "publisher": self.publisher,
            "description": self.description,
            "license": self.license,
            "capabilities": list(self.capabilities),
            "adapter_id": self.adapter_id,
            "runtime_hint": self.runtime_hint,
            "custom": self.custom,
            "versions": [item.to_mapping() for item in self.versions],
        }


@dataclass(frozen=True)
class InstalledModel:
    """一个已安装的模型版本记录。

    Attributes:
        version_id: 版本标识。
        family_id: 模型系列标识。
        version: 版本标签。
        category: 模型类型。
        display_name: 展示名称。
        path: 本地安装目录绝对路径。
        installed_at: 安装完成时间 ISO 字符串。
        size_bytes: 安装文件总字节数。
        files: 相对安装目录的文件列表。
        adapter_id: 安装时记录的默认适配器。
        root: 安装时使用的存储根目录。
    """

    version_id: str
    family_id: str
    version: str
    category: str
    display_name: str
    path: str
    installed_at: str
    size_bytes: int = 0
    files: tuple[str, ...] = ()
    adapter_id: str = ADAPTER_OPENAI_HTTP
    root: str = ""

    def to_mapping(self) -> dict[str, Any]:
        """转为可 JSON 序列化的字典。"""
        return {
            "version_id": self.version_id,
            "family_id": self.family_id,
            "version": self.version,
            "category": self.category,
            "display_name": self.display_name,
            "path": self.path,
            "installed_at": self.installed_at,
            "size_bytes": self.size_bytes,
            "files": list(self.files),
            "adapter_id": self.adapter_id,
            "root": self.root,
        }

    @classmethod
    def from_mapping(cls, data: object) -> InstalledModel | None:
        """从映射恢复；关键字段缺失或非法时返回 None。"""
        if not isinstance(data, Mapping):
            return None
        version_id = str(data.get("version_id", "")).strip()
        path = str(data.get("path", "")).strip()
        if not version_id or not path:
            return None
        try:
            size_bytes = max(0, int(data.get("size_bytes", 0) or 0))
        except (TypeError, ValueError):
            size_bytes = 0
        raw_files = data.get("files")
        files = (
            tuple(str(item) for item in raw_files if isinstance(item, str))
            if isinstance(raw_files, (list, tuple))
            else ()
        )
        return cls(
            version_id=version_id,
            family_id=str(data.get("family_id", "")),
            version=str(data.get("version", "")),
            category=str(data.get("category", "")),
            display_name=str(data.get("display_name", version_id)),
            path=path,
            installed_at=str(data.get("installed_at", "")),
            size_bytes=size_bytes,
            files=files,
            adapter_id=str(
                data.get("adapter_id", ADAPTER_OPENAI_HTTP)
            ),
            root=str(data.get("root", "") or ""),
        )


@dataclass
class ModelState:
    """本地模型功能的持久化状态；默认全部关闭且没有任何模型。

    Attributes:
        schema_version: 状态文件版本。
        feature_enabled: 本地模型功能总开关，默认关闭。
        provider_enabled: 是否将本地语言模型接入 AI 提示与答疑，默认关闭。
        models_root: 自定义存储目录；空串表示使用默认目录。
        installed: 已安装版本映射，键为版本 ID。
        enabled: 已启用版本 ID 集合。
        active: 各能力当前选中的版本 ID。
        backend_configs: 各版本的后端配置覆盖。
        updated_at: 最近更新时间 ISO 字符串。
    """

    schema_version: int = MODEL_STATE_SCHEMA_VERSION
    feature_enabled: bool = False
    provider_enabled: bool = False
    models_root: str = ""
    installed: dict[str, InstalledModel] = field(default_factory=dict)
    enabled: set[str] = field(default_factory=set)
    active: dict[str, str] = field(default_factory=dict)
    backend_configs: dict[str, dict[str, Any]] = field(default_factory=dict)
    updated_at: str = ""

    def to_mapping(self) -> dict[str, Any]:
        """转为可 JSON 序列化的字典。"""
        return {
            "schema_version": MODEL_STATE_SCHEMA_VERSION,
            "feature_enabled": self.feature_enabled,
            "provider_enabled": self.provider_enabled,
            "models_root": self.models_root,
            "installed": {
                key: value.to_mapping()
                for key, value in sorted(self.installed.items())
            },
            "enabled": sorted(self.enabled),
            "active": dict(sorted(self.active.items())),
            "backend_configs": {
                key: dict(value)
                for key, value in sorted(self.backend_configs.items())
            },
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_mapping(cls, data: object) -> ModelState:
        """从映射恢复；损坏字段被跳过，默认值保持关闭状态。"""
        if not isinstance(data, Mapping):
            return cls()
        installed: dict[str, InstalledModel] = {}
        raw_installed = data.get("installed")
        if isinstance(raw_installed, Mapping):
            for key, value in raw_installed.items():
                item = InstalledModel.from_mapping(value)
                if item is not None and item.version_id == str(key):
                    installed[item.version_id] = item
        enabled: set[str] = set()
        raw_enabled = data.get("enabled")
        if isinstance(raw_enabled, (list, tuple, set)):
            for item in raw_enabled:
                if isinstance(item, str) and item in installed:
                    enabled.add(item)
        active: dict[str, str] = {}
        raw_active = data.get("active")
        if isinstance(raw_active, Mapping):
            for capability, version_id in raw_active.items():
                if (
                    capability in CAPABILITIES
                    and isinstance(version_id, str)
                    and version_id in installed
                ):
                    active[capability] = version_id
        backend_configs: dict[str, dict[str, Any]] = {}
        raw_configs = data.get("backend_configs")
        if isinstance(raw_configs, Mapping):
            for version_id, config in raw_configs.items():
                if isinstance(version_id, str) and isinstance(config, Mapping):
                    backend_configs[version_id] = dict(config)
        return cls(
            schema_version=MODEL_STATE_SCHEMA_VERSION,
            feature_enabled=_as_bool(data.get("feature_enabled", False)),
            provider_enabled=_as_bool(data.get("provider_enabled", False)),
            models_root=str(data.get("models_root", "") or "").strip(),
            installed=installed,
            enabled=enabled,
            active=active,
            backend_configs=backend_configs,
            updated_at=str(data.get("updated_at", "") or ""),
        )


@dataclass(frozen=True)
class DownloadTaskSnapshot:
    """下载任务的只读快照，供界面与测试读取。

    Attributes:
        id: 任务标识。
        version_id: 版本标识。
        status: 任务状态。
        downloaded_bytes: 已下载字节数。
        total_bytes: 已知总字节数；0 表示未知。
        current_file: 当前文件。
        files_done: 已完成文件数。
        files_total: 总文件数；0 表示未知。
        error: 失败原因。
        created_at: 创建时间。
        started_at: 开始时间。
        finished_at: 结束时间。
        percent: 百分比 0–100；未知总量时为 0。
        active: 是否仍在排队或运行。
    """

    id: str
    version_id: str
    status: str
    downloaded_bytes: int
    total_bytes: int
    current_file: str
    files_done: int
    files_total: int
    error: str
    created_at: str
    started_at: str
    finished_at: str
    percent: float
    active: bool

    def to_mapping(self) -> dict[str, Any]:
        """转为可 JSON 序列化的字典。"""
        return {
            "id": self.id,
            "version_id": self.version_id,
            "status": self.status,
            "downloaded_bytes": self.downloaded_bytes,
            "total_bytes": self.total_bytes,
            "current_file": self.current_file,
            "files_done": self.files_done,
            "files_total": self.files_total,
            "error": self.error,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "percent": self.percent,
            "active": self.active,
        }


@dataclass
class DownloadTask:
    """可变的下载任务状态；由管理器线程更新，读取时使用快照。

    Attributes:
        id: 任务标识。
        version_id: 版本标识。
        status: 当前状态。
        downloaded_bytes: 已下载字节数。
        total_bytes: 已知总字节数。
        current_file: 当前文件。
        files_done: 已完成文件数。
        files_total: 总文件数。
        error: 失败原因。
        created_at: 创建时间。
        started_at: 开始时间。
        finished_at: 结束时间。
    """

    id: str
    version_id: str
    status: str = TASK_QUEUED
    downloaded_bytes: int = 0
    total_bytes: int = 0
    current_file: str = ""
    files_done: int = 0
    files_total: int = 0
    error: str = ""
    created_at: str = field(default_factory=utc_now_iso)
    started_at: str = ""
    finished_at: str = ""
    _lock: threading.Lock = field(
        default_factory=threading.Lock, repr=False, compare=False
    )
    _cancel: threading.Event = field(
        default_factory=threading.Event, repr=False, compare=False
    )

    def update(self, **fields: Any) -> None:
        """线程安全地更新任务字段。"""
        with self._lock:
            for key, value in fields.items():
                setattr(self, key, value)

    def cancel(self) -> None:
        """请求取消任务。"""
        self._cancel.set()

    @property
    def cancelled(self) -> bool:
        """是否已请求取消。"""
        return self._cancel.is_set()

    @property
    def active(self) -> bool:
        """是否仍在排队或运行。"""
        return self.status in (TASK_QUEUED, TASK_RUNNING)

    @property
    def percent(self) -> float:
        """返回 0–100 的进度百分比。"""
        if self.status == TASK_COMPLETED:
            return 100.0
        if self.total_bytes <= 0:
            return 0.0
        return max(
            0.0,
            min(100.0, self.downloaded_bytes / self.total_bytes * 100.0),
        )

    def snapshot(self) -> DownloadTaskSnapshot:
        """返回线程安全的只读快照。"""
        with self._lock:
            return DownloadTaskSnapshot(
                id=self.id,
                version_id=self.version_id,
                status=self.status,
                downloaded_bytes=self.downloaded_bytes,
                total_bytes=self.total_bytes,
                current_file=self.current_file,
                files_done=self.files_done,
                files_total=self.files_total,
                error=self.error,
                created_at=self.created_at,
                started_at=self.started_at,
                finished_at=self.finished_at,
                percent=self.percent,
                active=self.active,
            )


@dataclass(frozen=True)
class LocalModelRequest:
    """标准化本地模型调用请求。

    Attributes:
        capability: 能力标识，取值见 ``CAPABILITIES``。
        payload: 能力相关的输入参数。
    """

    capability: str
    payload: Mapping[str, Any] = field(default_factory=dict)

    def to_mapping(self) -> dict[str, Any]:
        """转为可 JSON 序列化的字典。"""
        return {
            "capability": self.capability,
            "payload": dict(self.payload),
        }


@dataclass(frozen=True)
class LocalModelResponse:
    """标准化本地模型调用结果。

    Attributes:
        ok: 是否成功。
        text: 文本结果（对话、转写或合成说明）。
        data: 结构化结果（如图像/音频字节、向量）。
        error: 失败原因。
        metadata: 后端附加信息。
    """

    ok: bool
    text: str = ""
    data: Mapping[str, Any] = field(default_factory=dict)
    error: str = ""
    metadata: Mapping[str, Any] = field(default_factory=dict)

    @classmethod
    def success(
        cls,
        *,
        text: str = "",
        data: Mapping[str, Any] | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> LocalModelResponse:
        """构造成功响应。"""
        return cls(
            ok=True,
            text=text,
            data=dict(data or {}),
            metadata=dict(metadata or {}),
        )

    @classmethod
    def failure(
        cls,
        error: str,
        *,
        metadata: Mapping[str, Any] | None = None,
    ) -> LocalModelResponse:
        """构造失败响应。"""
        return cls(
            ok=False,
            error=error,
            metadata=dict(metadata or {}),
        )

    def to_mapping(self) -> dict[str, Any]:
        """转为可 JSON 序列化的字典；字节字段替换为长度说明。"""
        safe_data: dict[str, Any] = {}
        for key, value in self.data.items():
            if isinstance(value, (bytes, bytearray)):
                safe_data[key] = f"<{len(value)} bytes>"
            else:
                safe_data[key] = value
        return {
            "ok": self.ok,
            "text": self.text,
            "data": safe_data,
            "error": self.error,
            "metadata": dict(self.metadata),
        }
