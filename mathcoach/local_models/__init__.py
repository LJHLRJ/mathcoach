"""离线本地 AI 模型：默认关闭的模型目录、下载管理、存储与标准化调用接口。"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .manager import LocalModelManager
    from .models import (
        DownloadTaskSnapshot,
        LocalModelRequest,
        LocalModelResponse,
        ModelFamily,
        ModelState,
        ModelVersion,
    )
    from .runtime import BackendContext, LocalModelBackend

_EXPORTS: dict[str, tuple[str, str]] = {
    "LocalModelManager": (".manager", "LocalModelManager"),
    "ModelFamily": (".models", "ModelFamily"),
    "ModelVersion": (".models", "ModelVersion"),
    "ModelState": (".models", "ModelState"),
    "DownloadTaskSnapshot": (".models", "DownloadTaskSnapshot"),
    "LocalModelRequest": (".models", "LocalModelRequest"),
    "LocalModelResponse": (".models", "LocalModelResponse"),
    "BackendContext": (".runtime", "BackendContext"),
    "LocalModelBackend": (".runtime", "LocalModelBackend"),
    "register_backend": (".runtime", "register_backend"),
    "load_catalog": (".catalog", "load_catalog"),
}

__all__ = [
    "BackendContext",
    "DownloadTaskSnapshot",
    "LocalModelBackend",
    "LocalModelManager",
    "LocalModelRequest",
    "LocalModelResponse",
    "ModelFamily",
    "ModelState",
    "ModelVersion",
    "load_catalog",
    "register_backend",
]


def __getattr__(name: str) -> Any:
    """按需加载公开导出，避免导入包时加载全部实现。"""
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from importlib import import_module

    module_name, attribute = target
    module = import_module(module_name, __name__)
    value = getattr(module, attribute)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    """返回包含公开导出的目录列表。"""
    return sorted(set(globals()) | set(__all__))
