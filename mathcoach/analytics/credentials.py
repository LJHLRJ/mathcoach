"""学情分析专用凭据：独立文件与环境变量，不复用教学 AI 密钥。

优先级：显式参数 > ``MATHCOACH_ANALYSIS_*`` 环境变量 > 本地文件。
本地文件默认位于 ``~/.mathcoach/analysis-secrets.local``，不进入仓库。
"""
from __future__ import annotations

import os
from pathlib import Path

ENV_API_KEY: str = "MATHCOACH_ANALYSIS_API_KEY"
ENV_BASE_URL: str = "MATHCOACH_ANALYSIS_BASE_URL"
ENV_MODEL: str = "MATHCOACH_ANALYSIS_MODEL"

ANALYSIS_SECRETS_PATH: Path = (
    Path.home() / ".mathcoach" / "analysis-secrets.local"
)


def analysis_secrets_path() -> Path:
    """返回分析凭据文件路径。"""
    return ANALYSIS_SECRETS_PATH


def load_analysis_credentials(
    path: Path | str | None = None,
) -> tuple[str, str, str]:
    """读取分析凭据。

    环境变量优先于文件；文件缺失或损坏时返回空字符串。

    Args:
        path: 凭据文件路径；None 使用默认路径。

    Returns:
        ``(api_key, base_url, model)``。
    """
    from ..security.secret_files import load_secret_mapping

    target = Path(path) if path is not None else analysis_secrets_path()
    data = load_secret_mapping(target)
    file_key = str(data.get("api_key") or "")
    file_base = str(data.get("base_url") or "")
    file_model = str(data.get("model") or "")
    return (
        os.getenv(ENV_API_KEY, "") or file_key,
        os.getenv(ENV_BASE_URL, "") or file_base,
        os.getenv(ENV_MODEL, "") or file_model,
    )


def save_analysis_credentials(
    api_key: str,
    base_url: str = "",
    model: str = "",
    path: Path | str | None = None,
    *,
    warnings: list[str] | None = None,
) -> Path:
    """保存分析凭据；全部为空时删除文件。

    Args:
        api_key: 分析专用密钥。
        base_url: 兼容接口地址。
        model: 模型名。
        path: 凭据文件路径；None 使用默认路径。
        warnings: 可选列表；权限或加密降级提示会追加到其中。

    Returns:
        凭据文件路径。
    """
    from ..security.secret_files import (
        remove_secret_file,
        write_secret_mapping,
    )

    target = Path(path) if path is not None else analysis_secrets_path()
    key = api_key.strip()
    base = base_url.strip()
    name = model.strip()
    if not key and not base and not name:
        remove_secret_file(target)
        return target
    result = write_secret_mapping(
        {"api_key": key, "base_url": base, "model": name}, target
    )
    if warnings is not None and result.warning:
        warnings.append(result.warning)
    return target
