"""模型文件下载：标准下载器协议与基于标准库的 HTTP / 文件下载实现。"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from .catalog import validate_artifact_filename
from .models import ModelDownloadError, ModelVersion

ProgressCallback = Callable[[int, int, str], None]
CHUNK_SIZE: int = 64 * 1024
DEFAULT_TIMEOUT_S: float = 30.0
_TOKEN_ENV_NAMES: tuple[str, ...] = ("MATHCOACH_MODEL_TOKEN", "HF_TOKEN")
_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")


class DownloadCancelled(ModelDownloadError):
    """下载被取消。"""


class Downloader(Protocol):
    """模型下载器协议：把版本文件写入目标目录并返回相对文件列表。"""

    def download(
        self,
        version: ModelVersion,
        destination: Path,
        progress: ProgressCallback,
        cancel: threading.Event,
    ) -> tuple[str, ...]:
        """下载一个版本的全部文件到目标目录。"""
        ...


@dataclass(frozen=True)
class RemoteFile:
    """解析后的远程文件条目。

    Attributes:
        path: 仓库内相对路径。
        url: 下载地址。
        size_bytes: 已知字节数；0 表示未知。
        sha256: 可选 SHA-256 校验值。
        required: 是否必须成功。
    """

    path: str
    url: str
    size_bytes: int = 0
    sha256: str = ""
    required: bool = True


def _endpoint() -> str:
    """返回 Hugging Face 服务地址；可用 ``HF_ENDPOINT`` 指向本地镜像。"""
    return os.getenv("HF_ENDPOINT", "https://huggingface.co").rstrip("/")


def _auth_token() -> str:
    """读取主动配置的模型仓库访问令牌；不写入日志或状态。"""
    for name in _TOKEN_ENV_NAMES:
        value = os.getenv(name, "").strip()
        if value:
            return value
    return ""


def _headers_for(url: str) -> dict[str, str]:
    """只为 Hugging Face 域名附加访问令牌。"""
    headers = {"User-Agent": "MathCoach-LocalModels/1"}
    parsed = urllib.parse.urlparse(url)
    endpoint = urllib.parse.urlparse(_endpoint())
    if parsed.netloc and parsed.netloc == endpoint.netloc:
        token = _auth_token()
        if token:
            headers["Authorization"] = f"Bearer {token}"
    return headers


def _open_url(url: str, timeout: float):
    """打开 URL；file 协议直接使用标准库。"""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https", "file"):
        raise ModelDownloadError(f"不支持的下载协议：{parsed.scheme or '未知'}")
    request = urllib.request.Request(url, headers=_headers_for(url))
    return urllib.request.urlopen(request, timeout=timeout)


def _http_error_message(exc: urllib.error.HTTPError) -> str:
    """把 HTTP 状态码转为可操作提示。"""
    if exc.code in (401, 403):
        return (
            f"上游拒绝访问（HTTP {exc.code}）：该模型可能需要在 Hugging Face "
            "接受许可证并配置 HF_TOKEN 或 MATHCOACH_MODEL_TOKEN 环境变量。"
        )
    if exc.code == 404:
        return "上游文件不存在（HTTP 404）：请检查版本仓库或扩展清单中的地址。"
    return f"下载失败（HTTP {exc.code}）。"


def _resolve_hf_files(version: ModelVersion, timeout: float) -> list[RemoteFile]:
    """通过 Hugging Face 仓库树接口解析版本文件列表。"""
    endpoint = _endpoint()
    repo = urllib.parse.quote(version.hf_repo, safe="/")
    revision = urllib.parse.quote(version.hf_revision, safe="")
    api_url = (
        f"{endpoint}/api/models/{repo}/tree/{revision}?recursive=true"
    )
    try:
        with _open_url(api_url, timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise ModelDownloadError(_http_error_message(exc)) from exc
    except (urllib.error.URLError, OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ModelDownloadError("无法读取上游模型文件列表，请检查网络或镜像设置。") from exc
    if not isinstance(payload, list):
        raise ModelDownloadError("上游模型文件列表格式异常。")
    entries: list[RemoteFile] = []
    patterns = version.include_patterns
    for item in payload:
        if not isinstance(item, dict) or item.get("type") != "file":
            continue
        path = str(item.get("path", "")).strip()
        if not path or path == ".gitattributes":
            continue
        clean_path = validate_artifact_filename(path)
        if patterns and not any(
            fnmatch.fnmatch(clean_path, pattern) for pattern in patterns
        ):
            continue
        lfs = item.get("lfs") if isinstance(item.get("lfs"), dict) else {}
        raw_size = lfs.get("size", item.get("size", 0))
        try:
            size_bytes = max(0, int(raw_size or 0))
        except (TypeError, ValueError):
            size_bytes = 0
        oid = str(lfs.get("oid", "")).strip().lower()
        sha256 = oid if _SHA256_PATTERN.match(oid) else ""
        encoded_path = urllib.parse.quote(clean_path, safe="/")
        entries.append(
            RemoteFile(
                path=clean_path,
                url=f"{endpoint}/{repo}/resolve/{revision}/{encoded_path}",
                size_bytes=size_bytes,
                sha256=sha256,
            )
        )
    if not entries:
        raise ModelDownloadError("上游仓库没有匹配的可下载文件。")
    return entries


def _artifact_files(version: ModelVersion) -> list[RemoteFile]:
    """把目录中的直接下载文件转为统一文件列表。"""
    entries: list[RemoteFile] = []
    for artifact in version.artifacts:
        entries.append(
            RemoteFile(
                path=validate_artifact_filename(artifact.filename),
                url=artifact.url,
                size_bytes=artifact.size_bytes,
                sha256=artifact.sha256,
                required=artifact.required,
            )
        )
    return entries


class HttpDownloader:
    """基于标准库的下载器：支持 HTTP(S)、本地 file 与 Hugging Face 仓库解析。

    Attributes:
        timeout_s: 单次网络请求超时秒数。
        chunk_size: 流式读取块大小。
    """

    def __init__(
        self,
        *,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        chunk_size: int = CHUNK_SIZE,
    ) -> None:
        """保存超时与块大小配置。"""
        self.timeout_s = float(timeout_s)
        self.chunk_size = max(1024, int(chunk_size))

    def _download_one(
        self,
        entry: RemoteFile,
        destination: Path,
        progress: ProgressCallback,
        cancel: threading.Event,
        *,
        downloaded_before: int,
        total_bytes: int,
    ) -> int:
        """下载单个文件并返回本次写入字节数。"""
        target = destination / entry.path
        try:
            resolved = target.resolve(strict=False)
            if not resolved.is_relative_to(destination.resolve(strict=False)):
                raise ModelDownloadError(f"模型文件路径越界：{entry.path}")
        except OSError as exc:
            raise ModelDownloadError(f"模型文件路径无法解析：{entry.path}") from exc
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(f".{target.name}.part")
        hasher = hashlib.sha256() if entry.sha256 else None
        written = 0
        try:
            with _open_url(entry.url, self.timeout_s) as response:
                expected_total = total_bytes
                if expected_total <= 0:
                    header = response.headers.get("Content-Length")
                    if header and str(header).isdigit():
                        expected_total = int(header)
                if entry.size_bytes > 0 and expected_total <= 0:
                    expected_total = entry.size_bytes
                if expected_total > 0:
                    progress(downloaded_before, expected_total, entry.path)
                with part.open("wb") as handle:
                    while True:
                        if cancel.is_set():
                            raise DownloadCancelled("下载已取消")
                        chunk = response.read(self.chunk_size)
                        if not chunk:
                            break
                        handle.write(chunk)
                        written += len(chunk)
                        if hasher is not None:
                            hasher.update(chunk)
                        progress(
                            downloaded_before + written,
                            expected_total,
                            entry.path,
                        )
            if cancel.is_set():
                raise DownloadCancelled("下载已取消")
            if entry.size_bytes > 0 and written != entry.size_bytes:
                raise ModelDownloadError(
                    f"文件大小不符：{entry.path}（期望 {entry.size_bytes}，实际 {written}）"
                )
            if hasher is not None and hasher.hexdigest() != entry.sha256:
                raise ModelDownloadError(f"文件 SHA-256 校验失败：{entry.path}")
            os.replace(part, target)
            return written
        except urllib.error.HTTPError as exc:
            raise ModelDownloadError(_http_error_message(exc)) from exc
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            raise ModelDownloadError(f"网络下载失败：{reason}") from exc
        except OSError as exc:
            raise ModelDownloadError(f"文件写入失败：{entry.path}") from exc
        finally:
            if part.exists():
                try:
                    part.unlink()
                except OSError:
                    pass

    def download(
        self,
        version: ModelVersion,
        destination: Path,
        progress: ProgressCallback,
        cancel: threading.Event,
    ) -> tuple[str, ...]:
        """下载版本文件到目标目录，返回相对文件列表。"""
        if version.artifacts:
            entries = _artifact_files(version)
        elif version.hf_repo:
            entries = _resolve_hf_files(version, self.timeout_s)
        else:
            raise ModelDownloadError("该版本没有配置下载来源。")
        destination.mkdir(parents=True, exist_ok=True)
        total_bytes = sum(
            entry.size_bytes for entry in entries if entry.size_bytes > 0
        )
        progress(0, total_bytes, "")
        files: list[str] = []
        downloaded = 0
        for entry in entries:
            if cancel.is_set():
                raise DownloadCancelled("下载已取消")
            try:
                written = self._download_one(
                    entry,
                    destination,
                    progress,
                    cancel,
                    downloaded_before=downloaded,
                    total_bytes=total_bytes,
                )
            except ModelDownloadError:
                if entry.required:
                    raise
                continue
            downloaded += written
            files.append(entry.path)
            progress(downloaded, total_bytes, entry.path)
        if not files:
            raise ModelDownloadError("没有成功下载任何模型文件。")
        return tuple(files)


__all__ = [
    "DownloadCancelled",
    "Downloader",
    "HttpDownloader",
    "ProgressCallback",
    "RemoteFile",
]
