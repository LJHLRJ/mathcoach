"""本地模型运行时：标准化后端协议、注册表与内置 HTTP / CLI / Python 适配器。"""
from __future__ import annotations

import base64
import importlib
import importlib.metadata
import importlib.util
import json
import os
import shlex
import subprocess
import threading
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from .models import (
    ADAPTER_CLI,
    ADAPTER_OPENAI_HTTP,
    ADAPTER_PYTHON,
    CAP_CHAT,
    CAP_EMBED,
    CAP_IMAGE,
    CAP_SPEECH,
    CAP_TRANSCRIBE,
    CAP_VIDEO,
    CAP_VISION,
    InstalledModel,
    LocalModelRequest,
    LocalModelResponse,
    ModelBackendError,
    ModelVersion,
)

BackendFactory = Callable[[], "LocalModelBackend"]
ENTRY_POINT_GROUP: str = "mathcoach.local_models.backends"
DEFAULT_LOCAL_ENDPOINT: str = "http://127.0.0.1:8080/v1"
DEFAULT_BACKEND_TIMEOUT_S: float = 60.0
_MAX_ERROR_CHARS: int = 240


@dataclass(frozen=True)
class BackendContext:
    """一次后端调用所需的只读上下文。

    Attributes:
        version: 模型版本元数据。
        model_dir: 本地安装目录。
        installed: 安装记录；未安装时为 None。
        config: 该版本的后端配置覆盖。
    """

    version: ModelVersion
    model_dir: Path
    installed: InstalledModel | None = None
    config: Mapping[str, Any] = field(default_factory=dict)


class LocalModelBackend(Protocol):
    """标准化本地模型后端协议。

    Attributes:
        adapter_id: 适配器标识。
    """

    adapter_id: str

    def invoke(
        self, context: BackendContext, request: LocalModelRequest
    ) -> LocalModelResponse:
        """按标准化请求调用模型并返回标准化响应。"""
        ...


def _sanitize_error(value: object) -> str:
    """截断错误文本，避免把超长内容直接展示。"""
    text = str(value).replace("\n", " ").strip()
    return text[:_MAX_ERROR_CHARS]


class BackendRegistry:
    """适配器注册表：支持内置适配器、自定义注册与入口点发现。"""

    def __init__(self) -> None:
        """创建空注册表。"""
        self._factories: dict[str, BackendFactory] = {}
        self._lock = threading.Lock()
        self._entry_points_loaded = False

    def register(
        self,
        adapter_id: str,
        factory: BackendFactory,
        *,
        replace: bool = False,
    ) -> None:
        """注册适配器工厂；重复注册默认拒绝。"""
        key = str(adapter_id).strip()
        if not key or not callable(factory):
            raise ModelBackendError("适配器标识与工厂函数不能为空")
        with self._lock:
            if key in self._factories and not replace:
                raise ModelBackendError(f"适配器已注册：{key}")
            self._factories[key] = factory

    def _load_entry_points(self) -> None:
        """首次查询时加载入口点适配器；单个失败不影响其他适配器。"""
        with self._lock:
            if self._entry_points_loaded:
                return
            self._entry_points_loaded = True
        try:
            entry_points = importlib.metadata.entry_points(
                group=ENTRY_POINT_GROUP
            )
        except Exception:
            return
        for entry_point in entry_points:
            try:
                factory = entry_point.load()
                if callable(factory):
                    with self._lock:
                        self._factories.setdefault(entry_point.name, factory)
            except Exception:
                continue

    def create(self, adapter_id: str) -> LocalModelBackend:
        """创建指定适配器实例；未注册时抛出 ``ModelBackendError``。"""
        self._load_entry_points()
        with self._lock:
            factory = self._factories.get(str(adapter_id).strip())
        if factory is None:
            raise ModelBackendError(f"未注册的本地模型适配器：{adapter_id}")
        backend = factory()
        if not hasattr(backend, "invoke"):
            raise ModelBackendError(f"适配器缺少 invoke 方法：{adapter_id}")
        return backend

    def has(self, adapter_id: str) -> bool:
        """判断适配器是否可用。"""
        self._load_entry_points()
        with self._lock:
            return str(adapter_id).strip() in self._factories

    def list_adapters(self) -> tuple[str, ...]:
        """返回全部已注册适配器标识。"""
        self._load_entry_points()
        with self._lock:
            return tuple(sorted(self._factories))


REGISTRY = BackendRegistry()


def register_backend(
    adapter_id: str, factory: BackendFactory, *, replace: bool = False
) -> None:
    """向全局注册表注册适配器。"""
    REGISTRY.register(adapter_id, factory, replace=replace)


def get_backend(adapter_id: str) -> LocalModelBackend:
    """从全局注册表创建适配器实例。"""
    return REGISTRY.create(adapter_id)


def list_backends() -> tuple[str, ...]:
    """返回全局注册表中的适配器标识。"""
    return REGISTRY.list_adapters()


def _endpoint_from_config(config: Mapping[str, Any]) -> str:
    """解析本地 HTTP 服务地址。"""
    value = (
        config.get("base_url")
        or config.get("endpoint")
        or os.getenv("MATHCOACH_LOCAL_MODEL_ENDPOINT", "")
        or DEFAULT_LOCAL_ENDPOINT
    )
    return str(value).strip().rstrip("/")


def _timeout_from_config(config: Mapping[str, Any]) -> float:
    """解析后端超时时间。"""
    raw = config.get("timeout_s", os.getenv("MATHCOACH_LOCAL_MODEL_TIMEOUT", ""))
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return DEFAULT_BACKEND_TIMEOUT_S
    return max(1.0, min(600.0, value))


def _model_name(context: BackendContext) -> str:
    """返回请求体中的模型标识。"""
    configured = context.config.get("model")
    if configured:
        return str(configured)
    return context.version.hf_repo or context.version.id


def _image_data_url(value: object) -> str | None:
    """把图片字节、路径或地址转为 OpenAI 兼容 image_url。"""
    if isinstance(value, (bytes, bytearray)):
        encoded = base64.b64encode(bytes(value)).decode("ascii")
        return f"data:image/png;base64,{encoded}"
    if isinstance(value, Path):
        try:
            encoded = base64.b64encode(value.read_bytes()).decode("ascii")
        except OSError:
            return None
        return f"data:image/png;base64,{encoded}"
    text = str(value).strip()
    if not text:
        return None
    if text.startswith(("http://", "https://", "data:")):
        return text
    candidate = Path(text)
    if candidate.is_file():
        try:
            encoded = base64.b64encode(candidate.read_bytes()).decode("ascii")
        except OSError:
            return None
        return f"data:image/png;base64,{encoded}"
    return None


class OpenAIHttpBackend:
    """OpenAI 兼容本地服务适配器：覆盖对话、视觉、图像、语音与向量能力。

    兼容 llama.cpp server、Ollama、vLLM、LocalAI、faster-whisper-server、
    Kokoro 兼容服务等常见本地推理服务。
    """

    adapter_id: str = ADAPTER_OPENAI_HTTP

    def _request_json(
        self,
        method: str,
        url: str,
        payload: Mapping[str, Any] | None,
        timeout: float,
        *,
        headers: Mapping[str, str] | None = None,
    ) -> tuple[bytes, Mapping[str, str]]:
        """发送 JSON 或原始请求并返回响应字节与响应头。"""
        data = None
        request_headers = {"User-Agent": "MathCoach-LocalModels/1"}
        if headers:
            request_headers.update(headers)
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            request_headers.setdefault("Content-Type", "application/json")
        api_key = str(
            self._api_key
        ).strip()
        if api_key:
            request_headers.setdefault("Authorization", f"Bearer {api_key}")
        request = urllib.request.Request(
            url, data=data, headers=request_headers, method=method
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read()
            response_headers = {
                key.lower(): value for key, value in response.headers.items()
            }
            return body, response_headers

    def __init__(self) -> None:
        """创建适配器实例。"""
        self._api_key = ""

    def _invoke_chat(
        self,
        context: BackendContext,
        request: LocalModelRequest,
        timeout: float,
        base_url: str,
    ) -> LocalModelResponse:
        """处理对话与视觉理解请求。"""
        payload = request.payload
        messages = payload.get("messages")
        if not isinstance(messages, list):
            content = str(payload.get("prompt", payload.get("text", "")))
            images = payload.get("images") or ()
            if request.capability == CAP_VISION and images:
                parts: list[dict[str, Any]] = [{"type": "text", "text": content}]
                for image in images:
                    data_url = _image_data_url(image)
                    if data_url:
                        parts.append(
                            {
                                "type": "image_url",
                                "image_url": {"url": data_url},
                            }
                        )
                messages = [{"role": "user", "content": parts}]
            else:
                messages = [{"role": "user", "content": content}]
        body: dict[str, Any] = {
            "model": _model_name(context),
            "messages": messages,
        }
        for key in ("temperature", "max_tokens", "top_p"):
            if key in payload:
                body[key] = payload[key]
        raw, _ = self._request_json(
            "POST",
            f"{base_url}/chat/completions",
            body,
            timeout,
        )
        data = json.loads(raw.decode("utf-8"))
        choices = data.get("choices") if isinstance(data, dict) else None
        if not isinstance(choices, list) or not choices:
            return LocalModelResponse.failure("本地服务返回的对话结果为空。")
        message = choices[0].get("message", {})
        content = message.get("content", "") if isinstance(message, dict) else ""
        if isinstance(content, list):
            content = "".join(
                str(part.get("text", ""))
                for part in content
                if isinstance(part, dict)
            )
        return LocalModelResponse.success(
            text=str(content),
            data={"usage": data.get("usage", {})},
            metadata={"model": data.get("model", _model_name(context))},
        )

    def _invoke_image(
        self,
        context: BackendContext,
        request: LocalModelRequest,
        timeout: float,
        base_url: str,
    ) -> LocalModelResponse:
        """处理图像生成请求。"""
        payload = request.payload
        body: dict[str, Any] = {
            "model": _model_name(context),
            "prompt": str(payload.get("prompt", "")),
            "n": int(payload.get("n", 1) or 1),
        }
        for key in ("size", "quality", "style", "response_format"):
            if key in payload:
                body[key] = payload[key]
        raw, _ = self._request_json(
            "POST", f"{base_url}/images/generations", body, timeout
        )
        data = json.loads(raw.decode("utf-8"))
        items = data.get("data") if isinstance(data, dict) else None
        if not isinstance(items, list) or not items:
            return LocalModelResponse.failure("本地服务返回的图像结果为空。")
        images: list[bytes] = []
        urls: list[str] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            if item.get("b64_json"):
                try:
                    images.append(base64.b64decode(str(item["b64_json"])))
                except (ValueError, TypeError):
                    continue
            elif item.get("url"):
                urls.append(str(item["url"]))
        if not images and not urls:
            return LocalModelResponse.failure("本地服务未返回可用图像。")
        return LocalModelResponse.success(
            data={"images": images, "urls": urls}
        )

    def _invoke_transcribe(
        self,
        context: BackendContext,
        request: LocalModelRequest,
        timeout: float,
        base_url: str,
    ) -> LocalModelResponse:
        """处理语音识别请求（multipart 上传）。"""
        payload = request.payload
        audio = payload.get("audio_bytes")
        if audio is None and payload.get("audio_path"):
            audio = Path(str(payload["audio_path"])).read_bytes()
        if not isinstance(audio, (bytes, bytearray)):
            return LocalModelResponse.failure("语音识别请求缺少 audio_bytes 或 audio_path。")
        boundary = "----MathCoachLocalModelBoundary"
        filename = str(payload.get("filename", "audio.wav"))
        language = str(payload.get("language", "")).strip()
        parts: list[bytes] = []

        def add_field(name: str, value: str) -> None:
            parts.append(
                (
                    f"--{boundary}\r\n"
                    f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
                    f"{value}\r\n"
                ).encode("utf-8")
            )

        add_field("model", _model_name(context))
        if language:
            add_field("language", language)
        parts.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="file"; '
                f'filename="{filename}"\r\n'
                "Content-Type: application/octet-stream\r\n\r\n"
            ).encode("utf-8")
        )
        parts.append(bytes(audio))
        parts.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
        body_bytes = b"".join(parts)
        request_headers = {
            "User-Agent": "MathCoach-LocalModels/1",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        }
        api_key = str(
            context.config.get("api_key")
            or os.getenv("MATHCOACH_LOCAL_MODEL_API_KEY", "")
        ).strip()
        if api_key:
            request_headers["Authorization"] = f"Bearer {api_key}"
        request_obj = urllib.request.Request(
            f"{base_url}/audio/transcriptions",
            data=body_bytes,
            headers=request_headers,
            method="POST",
        )
        with urllib.request.urlopen(request_obj, timeout=timeout) as response:
            raw = response.read()
        data = json.loads(raw.decode("utf-8"))
        text = data.get("text", "") if isinstance(data, dict) else ""
        return LocalModelResponse.success(text=str(text), data={"raw": data})

    def _invoke_speech(
        self,
        context: BackendContext,
        request: LocalModelRequest,
        timeout: float,
        base_url: str,
    ) -> LocalModelResponse:
        """处理语音合成请求。"""
        payload = request.payload
        body: dict[str, Any] = {
            "model": _model_name(context),
            "input": str(payload.get("text", payload.get("input", ""))),
            "voice": str(payload.get("voice", "alloy")),
        }
        for key in ("response_format", "speed"):
            if key in payload:
                body[key] = payload[key]
        self._api_key = str(
            context.config.get("api_key")
            or os.getenv("MATHCOACH_LOCAL_MODEL_API_KEY", "")
        )
        raw, headers = self._request_json(
            "POST", f"{base_url}/audio/speech", body, timeout
        )
        return LocalModelResponse.success(
            data={
                "audio_bytes": raw,
                "content_type": headers.get("content-type", "audio/mpeg"),
            }
        )

    def _invoke_embed(
        self,
        context: BackendContext,
        request: LocalModelRequest,
        timeout: float,
        base_url: str,
    ) -> LocalModelResponse:
        """处理文本向量请求。"""
        payload = request.payload
        body = {
            "model": _model_name(context),
            "input": payload.get("input", payload.get("text", "")),
        }
        raw, _ = self._request_json(
            "POST", f"{base_url}/embeddings", body, timeout
        )
        data = json.loads(raw.decode("utf-8"))
        items = data.get("data") if isinstance(data, dict) else None
        if not isinstance(items, list) or not items:
            return LocalModelResponse.failure("本地服务返回的向量结果为空。")
        embeddings = [
            item.get("embedding", [])
            for item in items
            if isinstance(item, dict)
        ]
        return LocalModelResponse.success(data={"embeddings": embeddings})

    def invoke(
        self, context: BackendContext, request: LocalModelRequest
    ) -> LocalModelResponse:
        """按能力分发到对应的 OpenAI 兼容端点。"""
        base_url = _endpoint_from_config(context.config)
        timeout = _timeout_from_config(context.config)
        self._api_key = str(
            context.config.get("api_key")
            or os.getenv("MATHCOACH_LOCAL_MODEL_API_KEY", "")
        )
        try:
            if request.capability in (CAP_CHAT, CAP_VISION):
                return self._invoke_chat(context, request, timeout, base_url)
            if request.capability == CAP_IMAGE:
                return self._invoke_image(context, request, timeout, base_url)
            if request.capability == CAP_TRANSCRIBE:
                return self._invoke_transcribe(context, request, timeout, base_url)
            if request.capability == CAP_SPEECH:
                return self._invoke_speech(context, request, timeout, base_url)
            if request.capability == CAP_EMBED:
                return self._invoke_embed(context, request, timeout, base_url)
            if request.capability == CAP_VIDEO:
                return LocalModelResponse.failure(
                    "HTTP 适配器未定义视频生成端点，请使用 Python 或 CLI 适配器。"
                )
            return LocalModelResponse.failure(
                f"HTTP 适配器不支持能力：{request.capability}"
            )
        except urllib.error.HTTPError as exc:
            return LocalModelResponse.failure(
                f"本地服务返回 HTTP {exc.code}。"
            )
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            return LocalModelResponse.failure(
                _sanitize_error(f"无法连接本地推理服务：{reason}")
            )
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
            return LocalModelResponse.failure(
                _sanitize_error(f"本地服务响应解析失败：{type(exc).__name__}")
            )


class CliBackend:
    """命令行推理适配器：用命令模板调用本地可执行工具。

    命令模板支持占位符 ``{model_dir}``、``{version_id}``、``{version}``、
    ``{prompt}``、``{text}``、``{language}``、``{input}``、``{output}``；
    请求 JSON 也会写入标准输入。
    """

    adapter_id: str = ADAPTER_CLI

    def _command_list(self, config: Mapping[str, Any]) -> list[str]:
        """解析命令配置为参数列表。"""
        raw = config.get("command")
        if isinstance(raw, (list, tuple)):
            command = [str(item) for item in raw if str(item).strip()]
        elif isinstance(raw, str) and raw.strip():
            command = shlex.split(raw.strip(), posix=os.name != "nt")
        else:
            command = []
        if not command:
            raise ModelBackendError("CLI 后端缺少 command 配置")
        return command

    def invoke(
        self, context: BackendContext, request: LocalModelRequest
    ) -> LocalModelResponse:
        """执行命令模板并读取输出文件或标准输出。"""
        payload = request.payload
        try:
            command = self._command_list(context.config)
        except ModelBackendError as exc:
            return LocalModelResponse.failure(str(exc))
        timeout = _timeout_from_config(context.config)
        values = {
            "model_dir": str(context.model_dir),
            "version_id": context.version.id,
            "version": context.version.version,
            "family": context.version.family_id,
            "prompt": str(payload.get("prompt", payload.get("text", ""))),
            "text": str(payload.get("text", payload.get("prompt", ""))),
            "language": str(payload.get("language", "")),
            "input": str(payload.get("input_path", "")),
            "output": str(payload.get("output_path", "")),
        }

        def substitute(part: str) -> str:
            result = part
            for key, value in values.items():
                result = result.replace("{" + key + "}", value)
            return result

        argv = [substitute(part) for part in command]
        stdin_text = json.dumps(request.to_mapping(), ensure_ascii=False)
        try:
            completed = subprocess.run(
                argv,
                input=stdin_text.encode("utf-8"),
                capture_output=True,
                timeout=timeout,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return LocalModelResponse.failure(
                _sanitize_error(f"CLI 后端执行失败：{exc}")
            )
        if completed.returncode != 0:
            stderr = completed.stderr.decode("utf-8", "replace").strip()
            return LocalModelResponse.failure(
                _sanitize_error(
                    f"CLI 后端返回码 {completed.returncode}：{stderr or '无错误输出'}"
                )
            )
        output_path = str(payload.get("output_path", "")).strip()
        data: dict[str, Any] = {}
        text = ""
        if output_path:
            target = Path(output_path)
            if target.is_file():
                raw_bytes = target.read_bytes()
                try:
                    decoded = raw_bytes.decode("utf-8")
                except UnicodeDecodeError:
                    data["output_bytes"] = raw_bytes
                else:
                    data["output_text"] = decoded
                    text = decoded.strip()
        stdout = completed.stdout.decode("utf-8", "replace").strip()
        if stdout:
            text = text or stdout
            try:
                parsed = json.loads(stdout)
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, dict):
                data["parsed"] = parsed
                if not text:
                    text = str(parsed.get("text", ""))
        return LocalModelResponse.success(
            text=text,
            data=data,
            metadata={"returncode": completed.returncode},
        )


def _resolve_callable(config: Mapping[str, Any]) -> Callable[..., Any]:
    """解析 Python 后端 callable：支持模块名、文件路径与冒号分隔。"""
    target = str(config.get("callable", "")).strip()
    module_name = str(config.get("module", "")).strip()
    attr_name = str(config.get("function", "")).strip()
    module_path = str(config.get("module_path", "")).strip()
    if module_path:
        path = Path(module_path).expanduser()
        if not path.is_file():
            raise ModelBackendError(f"Python 后端模块文件不存在：{path}")
        spec = importlib.util.spec_from_file_location(
            f"mathcoach_local_backend_{abs(hash(str(path)))}", path
        )
        if spec is None or spec.loader is None:
            raise ModelBackendError("无法加载 Python 后端模块文件")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        if not attr_name:
            if ":" in target:
                attr_name = target.split(":", 1)[1]
            elif target:
                attr_name = target
            else:
                attr_name = "invoke"
    else:
        if target:
            if ":" in target:
                module_name, attr_name = target.split(":", 1)
            elif not module_name:
                module_name, _, attr_name = target.rpartition(".")
        if not module_name or not attr_name:
            raise ModelBackendError(
                "Python 后端需要 callable（module:function）或 module/function 配置"
            )
        try:
            module = importlib.import_module(module_name)
        except Exception as exc:
            raise ModelBackendError(
                f"无法导入 Python 后端模块：{module_name}"
            ) from exc
    obj: Any = module
    for part in attr_name.split("."):
        obj = getattr(obj, part)
    if not callable(obj):
        raise ModelBackendError(f"Python 后端目标不可调用：{attr_name}")
    return obj


class PythonModuleBackend:
    """Python 模块适配器：把任意架构封装为统一请求映射的可调用对象。"""

    adapter_id: str = ADAPTER_PYTHON

    def invoke(
        self, context: BackendContext, request: LocalModelRequest
    ) -> LocalModelResponse:
        """加载并调用自定义 callable。"""
        try:
            function = _resolve_callable(context.config)
        except (ModelBackendError, AttributeError, ImportError) as exc:
            return LocalModelResponse.failure(_sanitize_error(str(exc)))
        payload = {
            "version_id": context.version.id,
            "family_id": context.version.family_id,
            "version": context.version.version,
            "category": context.version.category,
            "capability": request.capability,
            "payload": dict(request.payload),
            "model_dir": str(context.model_dir),
            "config": dict(context.config),
        }
        try:
            result = function(payload)
        except Exception as exc:
            return LocalModelResponse.failure(
                _sanitize_error(f"Python 后端调用失败：{type(exc).__name__}: {exc}")
            )
        if isinstance(result, LocalModelResponse):
            return result
        if isinstance(result, str):
            return LocalModelResponse.success(text=result)
        if isinstance(result, (bytes, bytearray)):
            return LocalModelResponse.success(data={"bytes": bytes(result)})
        if isinstance(result, Mapping):
            if "ok" in result:
                return LocalModelResponse(
                    ok=bool(result.get("ok")),
                    text=str(result.get("text", "")),
                    data=dict(result.get("data", {}) or {}),
                    error=str(result.get("error", "")),
                    metadata=dict(result.get("metadata", {}) or {}),
                )
            data = dict(result)
            text = str(data.pop("text", ""))
            return LocalModelResponse.success(text=text, data=data)
        return LocalModelResponse.success(text=str(result))


def _register_builtin_backends() -> None:
    """注册内置 HTTP、CLI 与 Python 适配器。"""
    REGISTRY.register(ADAPTER_OPENAI_HTTP, OpenAIHttpBackend, replace=True)
    REGISTRY.register(ADAPTER_CLI, CliBackend, replace=True)
    REGISTRY.register(ADAPTER_PYTHON, PythonModuleBackend, replace=True)


_register_builtin_backends()


__all__ = [
    "BackendContext",
    "BackendRegistry",
    "CliBackend",
    "ENTRY_POINT_GROUP",
    "LocalModelBackend",
    "OpenAIHttpBackend",
    "PythonModuleBackend",
    "REGISTRY",
    "get_backend",
    "list_backends",
    "register_backend",
]
