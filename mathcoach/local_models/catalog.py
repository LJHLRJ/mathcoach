"""离线本地模型目录：内置主流开源模型系列与公开版本，并支持扩展清单合并。

内置目录按模型类型组织，每个系列列出已知公开版本；版本元数据只包含
来源仓库、许可证、能力与适配器信息，不包含权重文件。扩展清单可通过
``MATHCOACH_LOCAL_MODELS_CATALOG`` 或模型目录下的 ``catalog.yaml`` /
``catalog.json`` 追加新系列或新版本，无需修改代码。
"""
from __future__ import annotations

import json
import os
import re
from collections.abc import Iterable, Mapping, Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any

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
    CAPABILITIES,
    CATEGORIES,
    CATEGORY_ASR,
    CATEGORY_EMBEDDING,
    CATEGORY_IMAGE,
    CATEGORY_LLM,
    CATEGORY_MULTIMODAL,
    CATEGORY_TTS,
    CATEGORY_VIDEO,
    ModelArtifact,
    ModelCatalogError,
    ModelFamily,
    ModelVersion,
)

_FAMILY_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_VERSION_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_HF_REPO_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_REVISION_PATTERN = re.compile(r"^[A-Za-z0-9._/-]{1,128}$")
_SLUG_PATTERN = re.compile(r"[^a-z0-9]+")
_OPENAI_HTTP_HINT = (
    "需准备本地 OpenAI 兼容推理服务（如 llama.cpp server、Ollama、vLLM、"
    "LocalAI 等），在本地模型接入设置中填写服务地址后调用。"
)
_CLI_HINT = "需准备对应命令行推理工具，并在扩展目录或后端配置中提供命令模板。"
_PYTHON_HINT = "需准备对应 Python 推理库或自定义后端模块，并在扩展目录中声明 callable。"


def slugify(value: str) -> str:
    """把版本标签转为稳定的小写标识片段。"""
    text = _SLUG_PATTERN.sub("-", value.strip().lower()).strip("-")
    return text or "version"


def validate_version_id(value: str) -> str:
    """校验版本标识格式；非法时抛出 ``ModelCatalogError``。"""
    text = value.strip()
    if not _VERSION_ID_PATTERN.match(text):
        raise ModelCatalogError(f"非法的模型版本标识：{value!r}")
    return text


def validate_family_id(value: str) -> str:
    """校验系列标识格式；非法时抛出 ``ModelCatalogError``。"""
    text = value.strip()
    if not _FAMILY_ID_PATTERN.match(text):
        raise ModelCatalogError(f"非法的模型系列标识：{value!r}")
    return text


def validate_artifact_filename(value: str) -> str:
    """校验归档内相对路径，拒绝绝对路径与目录穿越。"""
    text = value.strip().replace("\\", "/")
    if not text or text.startswith("/") or re.match(r"^[A-Za-z]:", text):
        raise ModelCatalogError(f"非法的模型文件名：{value!r}")
    parts = [part for part in text.split("/") if part]
    if not parts or any(part in (".", "..") for part in parts):
        raise ModelCatalogError(f"非法的模型文件名：{value!r}")
    return "/".join(parts)


def _hf_repo(value: str) -> str:
    """校验 Hugging Face 仓库标识；空串允许。"""
    text = value.strip()
    if not text:
        return ""
    if not _HF_REPO_PATTERN.match(text):
        raise ModelCatalogError(f"非法的 Hugging Face 仓库标识：{value!r}")
    return text


def _revision(value: str) -> str:
    """校验仓库修订标识；空串回退 main。"""
    text = value.strip() or "main"
    if not _REVISION_PATTERN.match(text) or ".." in text:
        raise ModelCatalogError(f"非法的仓库修订标识：{value!r}")
    return text


def _normalize_capabilities(
    values: Sequence[str] | None,
    default: tuple[str, ...],
) -> tuple[str, ...]:
    """校验能力列表并去重保序。"""
    if not values:
        return default
    result: list[str] = []
    for value in values:
        text = str(value).strip()
        if text not in CAPABILITIES:
            raise ModelCatalogError(f"未知模型能力：{value!r}")
        if text not in result:
            result.append(text)
    return tuple(result)


def _make_artifact(
    filename: str,
    url: str,
    *,
    size_bytes: int = 0,
    sha256: str = "",
    required: bool = True,
) -> ModelArtifact:
    """构造并校验一个直接下载文件。"""
    clean_name = validate_artifact_filename(filename)
    clean_url = url.strip()
    if not clean_url:
        raise ModelCatalogError(f"模型文件缺少下载地址：{clean_name}")
    return ModelArtifact(
        filename=clean_name,
        url=clean_url,
        size_bytes=max(0, int(size_bytes or 0)),
        sha256=sha256.strip().lower(),
        required=bool(required),
    )


def _make_family(
    family_id: str,
    name: str,
    category: str,
    publisher: str,
    license_text: str,
    capabilities: tuple[str, ...],
    adapter_id: str,
    runtime_hint: str,
    description: str,
    versions: Sequence[Any],
) -> ModelFamily:
    """由紧凑元组构建一个模型系列及全部版本。"""
    clean_family_id = validate_family_id(family_id)
    if category not in CATEGORIES:
        raise ModelCatalogError(f"未知模型类型：{category!r}")
    default_caps = _normalize_capabilities(capabilities, ())
    if not default_caps:
        raise ModelCatalogError(f"模型系列缺少能力声明：{clean_family_id}")
    built: list[ModelVersion] = []
    seen_ids: set[str] = set()
    for item in versions:
        if isinstance(item, ModelVersion):
            version = item
        else:
            label = str(item[0])
            repo = str(item[1]) if len(item) > 1 else ""
            extra = dict(item[2]) if len(item) > 2 else {}
            version_label = str(extra.get("version", label))
            version_id = validate_version_id(
                str(
                    extra.get(
                        "id",
                        f"{clean_family_id}:{slugify(version_label)}",
                    )
                )
            )
            version_caps = _normalize_capabilities(
                extra.get("capabilities"), default_caps
            )
            raw_artifacts = extra.get("artifacts") or ()
            artifacts: list[ModelArtifact] = []
            for raw in raw_artifacts:
                if isinstance(raw, ModelArtifact):
                    artifacts.append(raw)
                elif isinstance(raw, Mapping):
                    parsed = ModelArtifact.from_mapping(raw)
                    if parsed is None:
                        raise ModelCatalogError(
                            f"模型文件配置不完整：{version_id}"
                        )
                    artifacts.append(
                        _make_artifact(
                            parsed.filename,
                            parsed.url,
                            size_bytes=parsed.size_bytes,
                            sha256=parsed.sha256,
                            required=parsed.required,
                        )
                    )
            version = ModelVersion(
                id=version_id,
                family_id=clean_family_id,
                family_name=name,
                version=version_label,
                display_name=f"{name} {version_label}",
                category=category,
                capabilities=version_caps,
                adapter_id=str(
                    extra.get("adapter_id", adapter_id) or adapter_id
                ),
                hf_repo=_hf_repo(str(extra.get("hf_repo", repo) or "")),
                hf_revision=_revision(
                    str(extra.get("hf_revision", extra.get("revision", "main")))
                ),
                include_patterns=tuple(
                    str(pattern)
                    for pattern in (
                        extra.get(
                            "include_patterns",
                            extra.get("include", ()),
                        )
                        or ()
                    )
                ),
                artifacts=tuple(artifacts),
                parameter_size=str(extra.get("parameter_size", "")),
                license=str(extra.get("license", license_text)),
                released=str(extra.get("released", "")),
                runtime_hint=str(
                    extra.get("runtime_hint", runtime_hint)
                ),
                notes=str(extra.get("notes", "")),
                publisher=publisher,
                description=description,
                recommended=bool(extra.get("recommended", False)),
                custom=bool(extra.get("custom", False)),
            )
        if version.id in seen_ids:
            raise ModelCatalogError(f"模型版本标识重复：{version.id}")
        if not version.hf_repo and not version.artifacts:
            raise ModelCatalogError(
                f"模型版本缺少下载来源：{version.id}"
            )
        seen_ids.add(version.id)
        built.append(version)
    return ModelFamily(
        id=clean_family_id,
        name=name,
        category=category,
        publisher=publisher,
        description=description,
        license=license_text,
        capabilities=default_caps,
        adapter_id=adapter_id,
        runtime_hint=runtime_hint,
        versions=tuple(built),
    )


def _build_builtin_families() -> tuple[ModelFamily, ...]:
    """构建内置模型目录；覆盖七类主流开源模型及已知公开版本。"""
    families: list[ModelFamily] = [
        _make_family(
            "llama",
            "Llama",
            CATEGORY_LLM,
            "Meta",
            "Llama Community License",
            (CAP_CHAT,),
            ADAPTER_OPENAI_HTTP,
            _OPENAI_HTTP_HINT,
            "Meta Llama 系列开源权重模型，覆盖 3 至 4 代主要公开版本。",
            (
                ("3-8B-Instruct", "meta-llama/Meta-Llama-3-8B-Instruct"),
                ("3-70B-Instruct", "meta-llama/Meta-Llama-3-70B-Instruct"),
                ("3.1-8B-Instruct", "meta-llama/Llama-3.1-8B-Instruct"),
                ("3.1-70B-Instruct", "meta-llama/Llama-3.1-70B-Instruct"),
                ("3.1-405B-Instruct", "meta-llama/Llama-3.1-405B-Instruct"),
                ("3.2-1B-Instruct", "meta-llama/Llama-3.2-1B-Instruct"),
                ("3.2-3B-Instruct", "meta-llama/Llama-3.2-3B-Instruct"),
                ("3.3-70B-Instruct", "meta-llama/Llama-3.3-70B-Instruct"),
                (
                    "4-Scout-17B-16E-Instruct",
                    "meta-llama/Llama-4-Scout-17B-16E-Instruct",
                ),
                (
                    "4-Maverick-17B-128E-Instruct",
                    "meta-llama/Llama-4-Maverick-17B-128E-Instruct",
                ),
            ),
        ),
        _make_family(
            "qwen",
            "Qwen",
            CATEGORY_LLM,
            "Alibaba",
            "Apache-2.0 / Qwen License",
            (CAP_CHAT,),
            ADAPTER_OPENAI_HTTP,
            _OPENAI_HTTP_HINT,
            "通义千问开源系列，覆盖 Qwen 1 至 Qwen3 各公开尺寸。",
            (
                ("1-7B", "Qwen/Qwen-7B"),
                ("1-14B", "Qwen/Qwen-14B"),
                ("1-72B", "Qwen/Qwen-72B"),
                ("1.5-0.5B-Chat", "Qwen/Qwen1.5-0.5B-Chat"),
                ("1.5-1.8B-Chat", "Qwen/Qwen1.5-1.8B-Chat"),
                ("1.5-4B-Chat", "Qwen/Qwen1.5-4B-Chat"),
                ("1.5-7B-Chat", "Qwen/Qwen1.5-7B-Chat"),
                ("1.5-14B-Chat", "Qwen/Qwen1.5-14B-Chat"),
                ("1.5-32B-Chat", "Qwen/Qwen1.5-32B-Chat"),
                ("1.5-72B-Chat", "Qwen/Qwen1.5-72B-Chat"),
                ("2-0.5B-Instruct", "Qwen/Qwen2-0.5B-Instruct"),
                ("2-1.5B-Instruct", "Qwen/Qwen2-1.5B-Instruct"),
                ("2-7B-Instruct", "Qwen/Qwen2-7B-Instruct"),
                ("2-57B-A14B-Instruct", "Qwen/Qwen2-57B-A14B-Instruct"),
                ("2-72B-Instruct", "Qwen/Qwen2-72B-Instruct"),
                ("2.5-0.5B-Instruct", "Qwen/Qwen2.5-0.5B-Instruct"),
                ("2.5-1.5B-Instruct", "Qwen/Qwen2.5-1.5B-Instruct"),
                ("2.5-3B-Instruct", "Qwen/Qwen2.5-3B-Instruct"),
                ("2.5-7B-Instruct", "Qwen/Qwen2.5-7B-Instruct"),
                ("2.5-14B-Instruct", "Qwen/Qwen2.5-14B-Instruct"),
                ("2.5-32B-Instruct", "Qwen/Qwen2.5-32B-Instruct"),
                ("2.5-72B-Instruct", "Qwen/Qwen2.5-72B-Instruct"),
                ("3-0.6B", "Qwen/Qwen3-0.6B"),
                ("3-1.7B", "Qwen/Qwen3-1.7B"),
                ("3-4B", "Qwen/Qwen3-4B"),
                ("3-8B", "Qwen/Qwen3-8B"),
                ("3-14B", "Qwen/Qwen3-14B"),
                ("3-32B", "Qwen/Qwen3-32B"),
                ("3-235B-A22B", "Qwen/Qwen3-235B-A22B"),
            ),
        ),
        _make_family(
            "deepseek",
            "DeepSeek",
            CATEGORY_LLM,
            "DeepSeek",
            "MIT / DeepSeek Model License",
            (CAP_CHAT,),
            ADAPTER_OPENAI_HTTP,
            _OPENAI_HTTP_HINT,
            "DeepSeek 开源语言与推理模型，覆盖 LLM、Coder、V 系列与 R1 蒸馏版。",
            (
                ("LLM-7B-Chat", "deepseek-ai/deepseek-llm-7b-chat"),
                ("LLM-67B-Chat", "deepseek-ai/deepseek-llm-67b-chat"),
                (
                    "Coder-6.7B-Instruct",
                    "deepseek-ai/deepseek-coder-6.7b-instruct",
                ),
                (
                    "Coder-33B-Instruct",
                    "deepseek-ai/deepseek-coder-33b-instruct",
                ),
                (
                    "Math-7B-Instruct",
                    "deepseek-ai/deepseek-math-7b-instruct",
                ),
                ("V2-Chat", "deepseek-ai/DeepSeek-V2-Chat"),
                ("V2.5", "deepseek-ai/DeepSeek-V2.5"),
                ("V3", "deepseek-ai/DeepSeek-V3"),
                ("V3.1", "deepseek-ai/DeepSeek-V3.1"),
                ("V3.2", "deepseek-ai/DeepSeek-V3.2"),
                ("R1", "deepseek-ai/DeepSeek-R1"),
                ("R1-0528", "deepseek-ai/DeepSeek-R1-0528"),
                (
                    "R1-Distill-Qwen-1.5B",
                    "deepseek-ai/DeepSeek-R1-Distill-Qwen-1.5B",
                ),
                (
                    "R1-Distill-Qwen-7B",
                    "deepseek-ai/DeepSeek-R1-Distill-Qwen-7B",
                ),
                (
                    "R1-Distill-Qwen-14B",
                    "deepseek-ai/DeepSeek-R1-Distill-Qwen-14B",
                ),
                (
                    "R1-Distill-Qwen-32B",
                    "deepseek-ai/DeepSeek-R1-Distill-Qwen-32B",
                ),
                (
                    "R1-Distill-Llama-8B",
                    "deepseek-ai/DeepSeek-R1-Distill-Llama-8B",
                ),
                (
                    "R1-Distill-Llama-70B",
                    "deepseek-ai/DeepSeek-R1-Distill-Llama-70B",
                ),
            ),
        ),
        _make_family(
            "mistral",
            "Mistral",
            CATEGORY_LLM,
            "Mistral AI",
            "Apache-2.0 / Mistral Research License",
            (CAP_CHAT,),
            ADAPTER_OPENAI_HTTP,
            _OPENAI_HTTP_HINT,
            "Mistral AI 开源模型，覆盖 Mistral 7B、Mixtral、NeMo 与 Small 系列。",
            (
                ("7B-v0.1", "mistralai/Mistral-7B-v0.1"),
                ("7B-v0.2", "mistralai/Mistral-7B-v0.2"),
                ("7B-v0.3", "mistralai/Mistral-7B-v0.3"),
                (
                    "Mixtral-8x7B-Instruct-v0.1",
                    "mistralai/Mixtral-8x7B-Instruct-v0.1",
                ),
                (
                    "Mixtral-8x22B-Instruct-v0.1",
                    "mistralai/Mixtral-8x22B-Instruct-v0.1",
                ),
                ("NeMo-Instruct-2407", "mistralai/Mistral-Nemo-Instruct-2407"),
                (
                    "Small-24B-Instruct-2501",
                    "mistralai/Mistral-Small-24B-Instruct-2501",
                ),
                (
                    "Small-3.1-24B-Instruct-2503",
                    "mistralai/Mistral-Small-3.1-24B-Instruct-2503",
                ),
                (
                    "Small-3.2-24B-Instruct-2506",
                    "mistralai/Mistral-Small-3.2-24B-Instruct-2506",
                ),
                (
                    "Large-Instruct-2407",
                    "mistralai/Mistral-Large-Instruct-2407",
                ),
            ),
        ),
        _make_family(
            "gemma",
            "Gemma",
            CATEGORY_LLM,
            "Google",
            "Gemma Terms of Use",
            (CAP_CHAT,),
            ADAPTER_OPENAI_HTTP,
            _OPENAI_HTTP_HINT,
            "Google Gemma 开源系列，覆盖 Gemma 1、2、3 与 3n 公开版本。",
            (
                ("1-2B", "google/gemma-2b"),
                ("1-7B", "google/gemma-7b"),
                ("1-2B-IT", "google/gemma-2b-it"),
                ("1-7B-IT", "google/gemma-7b-it"),
                ("2-2B", "google/gemma-2-2b"),
                ("2-2B-IT", "google/gemma-2-2b-it"),
                ("2-9B", "google/gemma-2-9b"),
                ("2-9B-IT", "google/gemma-2-9b-it"),
                ("2-27B", "google/gemma-2-27b"),
                ("2-27B-IT", "google/gemma-2-27b-it"),
                ("3-1B-IT", "google/gemma-3-1b-it"),
                (
                    "3-4B-IT",
                    "google/gemma-3-4b-it",
                    {"capabilities": (CAP_CHAT, CAP_VISION)},
                ),
                (
                    "3-12B-IT",
                    "google/gemma-3-12b-it",
                    {"capabilities": (CAP_CHAT, CAP_VISION)},
                ),
                (
                    "3-27B-IT",
                    "google/gemma-3-27b-it",
                    {"capabilities": (CAP_CHAT, CAP_VISION)},
                ),
                ("3n-E2B-IT", "google/gemma-3n-E2B-it"),
                ("3n-E4B-IT", "google/gemma-3n-E4B-it"),
            ),
        ),
        _make_family(
            "phi",
            "Phi",
            CATEGORY_LLM,
            "Microsoft",
            "MIT",
            (CAP_CHAT,),
            ADAPTER_OPENAI_HTTP,
            _OPENAI_HTTP_HINT,
            "Microsoft Phi 小参数语言模型，覆盖 Phi-1 至 Phi-4 公开版本。",
            (
                ("1", "microsoft/phi-1"),
                ("1.5", "microsoft/phi-1_5"),
                ("2", "microsoft/phi-2"),
                (
                    "3-mini-4k-instruct",
                    "microsoft/Phi-3-mini-4k-instruct",
                ),
                (
                    "3-mini-128k-instruct",
                    "microsoft/Phi-3-mini-128k-instruct",
                ),
                (
                    "3-small-8k-instruct",
                    "microsoft/Phi-3-small-8k-instruct",
                ),
                (
                    "3-medium-4k-instruct",
                    "microsoft/Phi-3-medium-4k-instruct",
                ),
                (
                    "3.5-mini-instruct",
                    "microsoft/Phi-3.5-mini-instruct",
                ),
                ("4", "microsoft/phi-4"),
                ("4-mini-instruct", "microsoft/Phi-4-mini-instruct"),
            ),
        ),
        _make_family(
            "yi",
            "Yi",
            CATEGORY_LLM,
            "01.AI",
            "Apache-2.0",
            (CAP_CHAT,),
            ADAPTER_OPENAI_HTTP,
            _OPENAI_HTTP_HINT,
            "零一万物 Yi 开源语言模型，覆盖 Yi 1 与 Yi-1.5 各尺寸。",
            (
                ("1-6B", "01-ai/Yi-6B"),
                ("1-34B", "01-ai/Yi-34B"),
                ("1-6B-Chat", "01-ai/Yi-6B-Chat"),
                ("1-34B-Chat", "01-ai/Yi-34B-Chat"),
                ("1.5-6B", "01-ai/Yi-1.5-6B"),
                ("1.5-6B-Chat", "01-ai/Yi-1.5-6B-Chat"),
                ("1.5-9B", "01-ai/Yi-1.5-9B"),
                ("1.5-9B-Chat", "01-ai/Yi-1.5-9B-Chat"),
                ("1.5-34B-Chat", "01-ai/Yi-1.5-34B-Chat"),
            ),
        ),
        _make_family(
            "glm",
            "GLM",
            CATEGORY_LLM,
            "Zhipu / THUDM",
            "Apache-2.0 / GLM License",
            (CAP_CHAT,),
            ADAPTER_OPENAI_HTTP,
            _OPENAI_HTTP_HINT,
            "智谱 GLM 与 ChatGLM 开源系列，覆盖 ChatGLM 1 至 GLM-4.5。",
            (
                ("ChatGLM-6B", "THUDM/chatglm-6b"),
                ("ChatGLM2-6B", "THUDM/chatglm2-6b"),
                ("ChatGLM3-6B", "THUDM/chatglm3-6b"),
                ("GLM-4-9B", "THUDM/glm-4-9b"),
                ("GLM-4-9B-Chat", "THUDM/glm-4-9b-chat"),
                ("GLM-4-32B-0414", "THUDM/GLM-4-32B-0414"),
                ("GLM-4.5", "zai-org/GLM-4.5"),
                ("GLM-4.5-Air", "zai-org/GLM-4.5-Air"),
            ),
        ),
        _make_family(
            "baichuan",
            "Baichuan",
            CATEGORY_LLM,
            "Baichuan AI",
            "Baichuan Model License",
            (CAP_CHAT,),
            ADAPTER_OPENAI_HTTP,
            _OPENAI_HTTP_HINT,
            "百川智能开源模型，覆盖 Baichuan 1 与 Baichuan2 公开版本。",
            (
                ("1-7B", "baichuan-inc/Baichuan-7B"),
                ("1-13B-Base", "baichuan-inc/Baichuan-13B-Base"),
                ("1-13B-Chat", "baichuan-inc/Baichuan-13B-Chat"),
                ("2-7B-Base", "baichuan-inc/Baichuan2-7B-Base"),
                ("2-7B-Chat", "baichuan-inc/Baichuan2-7B-Chat"),
                ("2-13B-Base", "baichuan-inc/Baichuan2-13B-Base"),
                ("2-13B-Chat", "baichuan-inc/Baichuan2-13B-Chat"),
            ),
        ),
        _make_family(
            "internlm",
            "InternLM",
            CATEGORY_LLM,
            "Shanghai AI Lab",
            "Apache-2.0 / InternLM License",
            (CAP_CHAT,),
            ADAPTER_OPENAI_HTTP,
            _OPENAI_HTTP_HINT,
            "书生浦语 InternLM 开源系列，覆盖 1、2、2.5 与 3。",
            (
                ("1-7B", "internlm/internlm-7b"),
                ("1-20B", "internlm/internlm-20b"),
                ("2-7B", "internlm/internlm2-7b"),
                ("2-20B", "internlm/internlm2-20b"),
                ("2.5-7B-Chat", "internlm/internlm2_5-7b-chat"),
                ("2.5-20B-Chat", "internlm/internlm2_5-20b-chat"),
                ("3-8B-Instruct", "internlm/internlm3-8b-instruct"),
            ),
        ),
        _make_family(
            "falcon",
            "Falcon",
            CATEGORY_LLM,
            "TII",
            "Apache-2.0 / TII Falcon License",
            (CAP_CHAT,),
            ADAPTER_OPENAI_HTTP,
            _OPENAI_HTTP_HINT,
            "TII Falcon 开源系列，覆盖 Falcon 1、2 与 Falcon3。",
            (
                ("1-7B", "tiiuae/falcon-7b"),
                ("1-40B", "tiiuae/falcon-40b"),
                ("1-180B", "tiiuae/falcon-180b"),
                ("2-11B", "tiiuae/falcon-11B"),
                ("3-1B-Instruct", "tiiuae/Falcon3-1B-Instruct"),
                ("3-3B-Instruct", "tiiuae/Falcon3-3B-Instruct"),
                ("3-7B-Instruct", "tiiuae/Falcon3-7B-Instruct"),
                ("3-10B-Instruct", "tiiuae/Falcon3-10B-Instruct"),
            ),
        ),
        _make_family(
            "minicpm",
            "MiniCPM",
            CATEGORY_LLM,
            "OpenBMB",
            "Apache-2.0 / MiniCPM Model License",
            (CAP_CHAT,),
            ADAPTER_OPENAI_HTTP,
            _OPENAI_HTTP_HINT,
            "面壁智能 MiniCPM 端侧语言模型公开版本。",
            (
                ("2B-SFT", "openbmb/MiniCPM-2B-sft-bf16"),
                ("2B-DPO", "openbmb/MiniCPM-2B-dpo-bf16"),
                ("3-4B", "openbmb/MiniCPM3-4B"),
                ("4-8B", "openbmb/MiniCPM4-8B"),
            ),
        ),
        _make_family(
            "smollm",
            "SmolLM",
            CATEGORY_LLM,
            "Hugging Face",
            "Apache-2.0",
            (CAP_CHAT,),
            ADAPTER_OPENAI_HTTP,
            _OPENAI_HTTP_HINT,
            "Hugging Face SmolLM 轻量语言模型，适合低资源本地部署。",
            (
                ("1-135M", "HuggingFaceTB/SmolLM-135M"),
                ("1-360M", "HuggingFaceTB/SmolLM-360M"),
                ("1-1.7B", "HuggingFaceTB/SmolLM-1.7B"),
                (
                    "2-135M-Instruct",
                    "HuggingFaceTB/SmolLM2-135M-Instruct",
                ),
                (
                    "2-360M-Instruct",
                    "HuggingFaceTB/SmolLM2-360M-Instruct",
                ),
                (
                    "2-1.7B-Instruct",
                    "HuggingFaceTB/SmolLM2-1.7B-Instruct",
                ),
            ),
        ),
        _make_family(
            "llava",
            "LLaVA",
            CATEGORY_MULTIMODAL,
            "LLaVA Team",
            "Apache-2.0 / LLaMA License",
            (CAP_CHAT, CAP_VISION),
            ADAPTER_OPENAI_HTTP,
            _OPENAI_HTTP_HINT,
            "LLaVA 视觉语言模型，覆盖 1.5、1.6 与 OneVision。",
            (
                ("1.5-7B", "liuhaotian/llava-v1.5-7b"),
                ("1.5-13B", "liuhaotian/llava-v1.5-13b"),
                ("1.6-mistral-7B", "liuhaotian/llava-v1.6-mistral-7b-hf"),
                ("1.6-vicuna-7B", "liuhaotian/llava-v1.6-vicuna-7b-hf"),
                ("1.6-34B", "liuhaotian/llava-v1.6-34b-hf"),
                (
                    "OneVision-0.5B",
                    "llava-hf/llava-onevision-qwen2-0.5b-ov-hf",
                ),
                (
                    "OneVision-7B",
                    "llava-hf/llava-onevision-qwen2-7b-ov-hf",
                ),
            ),
        ),
        _make_family(
            "qwen-vl",
            "Qwen-VL",
            CATEGORY_MULTIMODAL,
            "Alibaba",
            "Apache-2.0 / Qwen License",
            (CAP_CHAT, CAP_VISION),
            ADAPTER_OPENAI_HTTP,
            _OPENAI_HTTP_HINT,
            "通义千问视觉语言模型，覆盖 Qwen-VL、Qwen2-VL 与 Qwen2.5-VL。",
            (
                ("1-VL", "Qwen/Qwen-VL"),
                ("1-VL-Chat", "Qwen/Qwen-VL-Chat"),
                ("2-VL-2B-Instruct", "Qwen/Qwen2-VL-2B-Instruct"),
                ("2-VL-7B-Instruct", "Qwen/Qwen2-VL-7B-Instruct"),
                ("2-VL-72B-Instruct", "Qwen/Qwen2-VL-72B-Instruct"),
                ("2.5-VL-3B-Instruct", "Qwen/Qwen2.5-VL-3B-Instruct"),
                ("2.5-VL-7B-Instruct", "Qwen/Qwen2.5-VL-7B-Instruct"),
                ("2.5-VL-32B-Instruct", "Qwen/Qwen2.5-VL-32B-Instruct"),
                ("2.5-VL-72B-Instruct", "Qwen/Qwen2.5-VL-72B-Instruct"),
            ),
        ),
        _make_family(
            "internvl",
            "InternVL",
            CATEGORY_MULTIMODAL,
            "OpenGVLab",
            "Apache-2.0 / InternVL License",
            (CAP_CHAT, CAP_VISION),
            ADAPTER_OPENAI_HTTP,
            _OPENAI_HTTP_HINT,
            "OpenGVLab InternVL 视觉语言模型，覆盖 2、2.5 与 3。",
            (
                ("2-1B", "OpenGVLab/InternVL2-1B"),
                ("2-8B", "OpenGVLab/InternVL2-8B"),
                ("2-26B", "OpenGVLab/InternVL2-26B"),
                ("2-76B", "OpenGVLab/InternVL2-76B"),
                ("2.5-1B", "OpenGVLab/InternVL2_5-1B"),
                ("2.5-8B", "OpenGVLab/InternVL2_5-8B"),
                ("2.5-26B", "OpenGVLab/InternVL2_5-26B"),
                ("2.5-78B", "OpenGVLab/InternVL2_5-78B"),
                ("3-1B", "OpenGVLab/InternVL3-1B"),
                ("3-8B", "OpenGVLab/InternVL3-8B"),
                ("3-14B", "OpenGVLab/InternVL3-14B"),
                ("3-38B", "OpenGVLab/InternVL3-38B"),
                ("3-78B", "OpenGVLab/InternVL3-78B"),
            ),
        ),
        _make_family(
            "minicpm-v",
            "MiniCPM-V",
            CATEGORY_MULTIMODAL,
            "OpenBMB",
            "Apache-2.0 / MiniCPM Model License",
            (CAP_CHAT, CAP_VISION),
            ADAPTER_OPENAI_HTTP,
            _OPENAI_HTTP_HINT,
            "MiniCPM 多模态端侧系列，覆盖 V 1 至 4.5 与 o-2.6。",
            (
                ("1", "openbmb/MiniCPM-V"),
                ("2", "openbmb/MiniCPM-V-2"),
                ("2.5", "openbmb/MiniCPM-Llama3-V-2_5"),
                ("2.6", "openbmb/MiniCPM-V-2_6"),
                ("4", "openbmb/MiniCPM-V-4"),
                ("4.5", "openbmb/MiniCPM-V-4_5"),
                ("o-2.6", "openbmb/MiniCPM-o-2_6"),
            ),
        ),
        _make_family(
            "cogvlm",
            "CogVLM",
            CATEGORY_MULTIMODAL,
            "THUDM",
            "Apache-2.0 / CogVLM License",
            (CAP_CHAT, CAP_VISION),
            ADAPTER_OPENAI_HTTP,
            _OPENAI_HTTP_HINT,
            "智谱 CogVLM 视觉语言模型，覆盖 CogVLM 与 CogVLM2。",
            (
                ("1-Chat", "THUDM/cogvlm-chat-hf"),
                ("1-Grounding", "THUDM/cogvlm-grounding-generalist-hf"),
                ("2-19B", "THUDM/cogvlm2-llama3-chat-19B"),
                ("2-19B-INT4", "THUDM/cogvlm2-llama3-chat-19B-int4"),
            ),
        ),
        _make_family(
            "idefics",
            "Idefics",
            CATEGORY_MULTIMODAL,
            "Hugging Face",
            "Apache-2.0 / Llama License",
            (CAP_CHAT, CAP_VISION),
            ADAPTER_OPENAI_HTTP,
            _OPENAI_HTTP_HINT,
            "Hugging Face Idefics 视觉语言模型，覆盖 1、2 与 3。",
            (
                ("1-9B", "HuggingFaceM4/idefics-9b"),
                ("1-80B", "HuggingFaceM4/idefics-80b"),
                ("2-8B", "HuggingFaceM4/idefics2-8b"),
                ("3-8B", "HuggingFaceM4/Idefics3-8B-Llama3"),
            ),
        ),
        _make_family(
            "llama-vision",
            "Llama Vision",
            CATEGORY_MULTIMODAL,
            "Meta",
            "Llama Community License",
            (CAP_CHAT, CAP_VISION),
            ADAPTER_OPENAI_HTTP,
            _OPENAI_HTTP_HINT,
            "Meta Llama 3.2 视觉语言模型公开版本。",
            (
                (
                    "3.2-11B-Vision-Instruct",
                    "meta-llama/Llama-3.2-11B-Vision-Instruct",
                ),
                (
                    "3.2-90B-Vision-Instruct",
                    "meta-llama/Llama-3.2-90B-Vision-Instruct",
                ),
            ),
        ),
        _make_family(
            "phi-vision",
            "Phi Vision",
            CATEGORY_MULTIMODAL,
            "Microsoft",
            "MIT",
            (CAP_CHAT, CAP_VISION),
            ADAPTER_OPENAI_HTTP,
            _OPENAI_HTTP_HINT,
            "Microsoft Phi 多模态版本。",
            (
                (
                    "3.5-Vision-Instruct",
                    "microsoft/Phi-3.5-vision-instruct",
                ),
                (
                    "4-Multimodal-Instruct",
                    "microsoft/Phi-4-multimodal-instruct",
                ),
            ),
        ),
        _make_family(
            "stable-diffusion",
            "Stable Diffusion",
            CATEGORY_IMAGE,
            "Stability AI / CompVis",
            "CreativeML OpenRAIL-M",
            (CAP_IMAGE,),
            ADAPTER_OPENAI_HTTP,
            _OPENAI_HTTP_HINT,
            "Stable Diffusion 1.x 与 2.x 系列图像生成模型。",
            (
                ("1.1", "CompVis/stable-diffusion-v1-1"),
                ("1.2", "CompVis/stable-diffusion-v1-2"),
                ("1.3", "CompVis/stable-diffusion-v1-3"),
                ("1.4", "CompVis/stable-diffusion-v1-4"),
                ("1.5", "stable-diffusion-v1-5/stable-diffusion-v1-5"),
                ("2.0", "stabilityai/stable-diffusion-2"),
                ("2.0-base", "stabilityai/stable-diffusion-2-base"),
                ("2.1", "stabilityai/stable-diffusion-2-1"),
                ("2.1-base", "stabilityai/stable-diffusion-2-1-base"),
            ),
        ),
        _make_family(
            "sdxl",
            "Stable Diffusion XL",
            CATEGORY_IMAGE,
            "Stability AI",
            "CreativeML OpenRAIL++-M",
            (CAP_IMAGE,),
            ADAPTER_OPENAI_HTTP,
            _OPENAI_HTTP_HINT,
            "SDXL 基础、精修与 Turbo 版本。",
            (
                ("1.0-base", "stabilityai/stable-diffusion-xl-base-1.0"),
                (
                    "1.0-refiner",
                    "stabilityai/stable-diffusion-xl-refiner-1.0",
                ),
                ("Turbo", "stabilityai/sdxl-turbo"),
            ),
        ),
        _make_family(
            "sd3",
            "Stable Diffusion 3",
            CATEGORY_IMAGE,
            "Stability AI",
            "Stability Community License",
            (CAP_IMAGE,),
            ADAPTER_OPENAI_HTTP,
            _OPENAI_HTTP_HINT,
            "Stable Diffusion 3 与 3.5 系列公开版本。",
            (
                ("3-Medium", "stabilityai/stable-diffusion-3-medium"),
                ("3.5-Medium", "stabilityai/stable-diffusion-3.5-medium"),
                ("3.5-Large", "stabilityai/stable-diffusion-3.5-large"),
                (
                    "3.5-Large-Turbo",
                    "stabilityai/stable-diffusion-3.5-large-turbo",
                ),
            ),
        ),
        _make_family(
            "flux",
            "FLUX.1",
            CATEGORY_IMAGE,
            "Black Forest Labs",
            "Apache-2.0 / FLUX.1 Non-Commercial License",
            (CAP_IMAGE,),
            ADAPTER_OPENAI_HTTP,
            _OPENAI_HTTP_HINT,
            "FLUX.1 开源图像生成模型，含 Schnell、Dev 与 Kontext 版本。",
            (
                ("1-Schnell", "black-forest-labs/FLUX.1-schnell"),
                ("1-Dev", "black-forest-labs/FLUX.1-dev"),
                ("1-Krea-Dev", "black-forest-labs/FLUX.1-Krea-dev"),
                ("1-Kontext-Dev", "black-forest-labs/FLUX.1-Kontext-dev"),
            ),
        ),
        _make_family(
            "pixart",
            "PixArt",
            CATEGORY_IMAGE,
            "PixArt-α Team",
            "OpenRAIL++-M",
            (CAP_IMAGE,),
            ADAPTER_OPENAI_HTTP,
            _OPENAI_HTTP_HINT,
            "PixArt Alpha、Sigma 与 Delta 图像生成模型。",
            (
                (
                    "Alpha-XL-2-1024",
                    "PixArt-alpha/PixArt-XL-2-1024-MS",
                ),
                (
                    "Sigma-XL-2-1024",
                    "PixArt-alpha/PixArt-Sigma-XL-2-1024-MS",
                ),
                (
                    "Delta-XL-2-1024",
                    "PixArt-alpha/PixArt-Delta-XL-2-1024-MS",
                ),
            ),
        ),
        _make_family(
            "kolors",
            "Kolors",
            CATEGORY_IMAGE,
            "Kuaishou",
            "Kolors Model License",
            (CAP_IMAGE,),
            ADAPTER_OPENAI_HTTP,
            _OPENAI_HTTP_HINT,
            "快手可图 Kolors 中英双语图像生成模型。",
            (
                ("1.0", "Kwai-Kolors/Kolors"),
                ("1.0-diffusers", "Kwai-Kolors/Kolors-diffusers"),
            ),
        ),
        _make_family(
            "hunyuan-dit",
            "Hunyuan-DiT",
            CATEGORY_IMAGE,
            "Tencent",
            "Tencent Hunyuan Community License",
            (CAP_IMAGE,),
            ADAPTER_OPENAI_HTTP,
            _OPENAI_HTTP_HINT,
            "腾讯混元 DiT 图像生成模型公开版本。",
            (
                ("1.0", "Tencent-Hunyuan/HunyuanDiT"),
                ("1.2", "Tencent-Hunyuan/HunyuanDiT-v1.2"),
            ),
        ),
        _make_family(
            "deepfloyd-if",
            "DeepFloyd IF",
            CATEGORY_IMAGE,
            "DeepFloyd",
            "DeepFloyd IF License",
            (CAP_IMAGE,),
            ADAPTER_OPENAI_HTTP,
            _OPENAI_HTTP_HINT,
            "DeepFloyd IF 级联像素空间图像生成模型。",
            (
                ("I-M-v1.0", "DeepFloyd/IF-I-M-v1.0"),
                ("I-XL-v1.0", "DeepFloyd/IF-I-XL-v1.0"),
                ("II-L-v1.0", "DeepFloyd/IF-II-L-v1.0"),
            ),
        ),
        _make_family(
            "wuerstchen",
            "Wuerstchen",
            CATEGORY_IMAGE,
            "Warp Diffusion",
            "MIT",
            (CAP_IMAGE,),
            ADAPTER_PYTHON,
            _PYTHON_HINT,
            "Wuerstchen 高效潜空间图像生成模型。",
            (("2", "warp-diffusion/wuerstchen"),),
        ),
        _make_family(
            "wan",
            "Wan",
            CATEGORY_VIDEO,
            "Alibaba",
            "Apache-2.0",
            (CAP_VIDEO,),
            ADAPTER_PYTHON,
            _PYTHON_HINT,
            "通义万相 Wan 视频生成模型，覆盖 2.1 与 2.2 公开版本。",
            (
                ("2.1-T2V-1.3B", "Wan-AI/Wan2.1-T2V-1.3B"),
                ("2.1-T2V-14B", "Wan-AI/Wan2.1-T2V-14B"),
                ("2.1-I2V-14B-480P", "Wan-AI/Wan2.1-I2V-14B-480P"),
                ("2.1-I2V-14B-720P", "Wan-AI/Wan2.1-I2V-14B-720P"),
                ("2.2-T2V-A14B", "Wan-AI/Wan2.2-T2V-A14B"),
                ("2.2-I2V-A14B", "Wan-AI/Wan2.2-I2V-A14B"),
                ("2.2-TI2V-5B", "Wan-AI/Wan2.2-TI2V-5B"),
            ),
        ),
        _make_family(
            "hunyuan-video",
            "HunyuanVideo",
            CATEGORY_VIDEO,
            "Tencent",
            "Tencent Hunyuan Community License",
            (CAP_VIDEO,),
            ADAPTER_PYTHON,
            _PYTHON_HINT,
            "腾讯混元视频生成模型公开版本。",
            (
                ("1.0", "tencent/HunyuanVideo"),
                ("1.0-I2V", "tencent/HunyuanVideo-I2V"),
                ("1.5", "tencent/HunyuanVideo-1.5"),
            ),
        ),
        _make_family(
            "cogvideox",
            "CogVideoX",
            CATEGORY_VIDEO,
            "THUDM",
            "CogVideoX License",
            (CAP_VIDEO,),
            ADAPTER_PYTHON,
            _PYTHON_HINT,
            "智谱 CogVideoX 视频生成模型，覆盖 1 与 1.5。",
            (
                ("1-2B", "THUDM/CogVideoX-2b"),
                ("1-5B", "THUDM/CogVideoX-5b"),
                ("1.5-5B", "THUDM/CogVideoX1.5-5B"),
                ("1.5-5B-I2V", "THUDM/CogVideoX1.5-5B-I2V"),
            ),
        ),
        _make_family(
            "mochi",
            "Mochi",
            CATEGORY_VIDEO,
            "Genmo",
            "Apache-2.0",
            (CAP_VIDEO,),
            ADAPTER_PYTHON,
            _PYTHON_HINT,
            "Genmo Mochi 视频生成模型预览版。",
            (("1-preview", "genmo/mochi-1-preview"),),
        ),
        _make_family(
            "ltx-video",
            "LTX-Video",
            CATEGORY_VIDEO,
            "Lightricks",
            "OpenRAIL-M",
            (CAP_VIDEO,),
            ADAPTER_PYTHON,
            _PYTHON_HINT,
            "Lightricks LTX-Video 实时视频生成模型。",
            (
                ("0.9", "Lightricks/LTX-Video"),
                ("0.9.5", "Lightricks/LTX-Video-0.9.5"),
                ("0.9.6-dev", "Lightricks/LTX-Video-0.9.6-dev"),
            ),
        ),
        _make_family(
            "whisper",
            "Whisper",
            CATEGORY_ASR,
            "OpenAI",
            "MIT",
            (CAP_TRANSCRIBE,),
            ADAPTER_OPENAI_HTTP,
            "需准备本地 Whisper 兼容服务（faster-whisper-server、whisper.cpp server 等）或配置 CLI 后端。",
            "OpenAI Whisper 语音识别模型，覆盖全部公开尺寸与 large-v3-turbo。",
            (
                ("tiny", "openai/whisper-tiny"),
                ("tiny.en", "openai/whisper-tiny.en"),
                ("base", "openai/whisper-base"),
                ("base.en", "openai/whisper-base.en"),
                ("small", "openai/whisper-small"),
                ("small.en", "openai/whisper-small.en"),
                ("medium", "openai/whisper-medium"),
                ("medium.en", "openai/whisper-medium.en"),
                ("large-v1", "openai/whisper-large-v1"),
                ("large-v2", "openai/whisper-large-v2"),
                ("large-v3", "openai/whisper-large-v3"),
                ("large-v3-turbo", "openai/whisper-large-v3-turbo"),
            ),
        ),
        _make_family(
            "distil-whisper",
            "Distil-Whisper",
            CATEGORY_ASR,
            "Hugging Face",
            "MIT",
            (CAP_TRANSCRIBE,),
            ADAPTER_OPENAI_HTTP,
            "需准备本地 Whisper 兼容服务或配置 CLI 后端。",
            "Whisper 蒸馏加速版本，覆盖 small、medium 与 large 公开版本。",
            (
                ("distil-small.en", "distil-whisper/distil-small.en"),
                ("distil-medium.en", "distil-whisper/distil-medium.en"),
                ("distil-large-v2", "distil-whisper/distil-large-v2"),
                ("distil-large-v3", "distil-whisper/distil-large-v3"),
            ),
        ),
        _make_family(
            "funasr",
            "FunASR / SenseVoice",
            CATEGORY_ASR,
            "Alibaba FunAudioLLM",
            "MIT / Apache-2.0",
            (CAP_TRANSCRIBE,),
            ADAPTER_OPENAI_HTTP,
            "需准备本地 FunASR 服务或配置 Python 后端。",
            "阿里 FunASR 与 SenseVoice 语音识别模型。",
            (
                ("paraformer-zh", "funasr/paraformer-zh"),
                ("paraformer-en", "funasr/paraformer-en"),
                ("paraformer-large", "funasr/paraformer-large"),
                ("SenseVoiceSmall", "FunAudioLLM/SenseVoiceSmall"),
                ("SenseVoiceLarge", "FunAudioLLM/SenseVoiceLarge"),
            ),
        ),
        _make_family(
            "wav2vec2",
            "Wav2Vec2 / XLS-R",
            CATEGORY_ASR,
            "Meta",
            "Apache-2.0 / MIT",
            (CAP_TRANSCRIBE,),
            ADAPTER_PYTHON,
            _PYTHON_HINT,
            "Meta Wav2Vec2 与 XLS-R 多语言语音识别模型。",
            (
                ("base-960h", "facebook/wav2vec2-base-960h"),
                ("large-960h", "facebook/wav2vec2-large-960h"),
                ("large-xlsr-53", "facebook/wav2vec2-large-xlsr-53"),
                ("xls-r-300m", "facebook/wav2vec2-xls-r-300m"),
                ("xls-r-1b", "facebook/wav2vec2-xls-r-1b"),
                ("xls-r-2b", "facebook/wav2vec2-xls-r-2b"),
            ),
        ),
        _make_family(
            "moonshine",
            "Moonshine",
            CATEGORY_ASR,
            "Useful Sensors",
            "MIT",
            (CAP_TRANSCRIBE,),
            ADAPTER_PYTHON,
            _PYTHON_HINT,
            "Moonshine 面向短语音与端侧设备的语音识别模型。",
            (
                ("tiny", "UsefulSensors/moonshine-tiny"),
                ("base", "UsefulSensors/moonshine-base"),
            ),
        ),
        _make_family(
            "xtts",
            "XTTS",
            CATEGORY_TTS,
            "Coqui",
            "Coqui Public Model License",
            (CAP_SPEECH,),
            ADAPTER_OPENAI_HTTP,
            "需准备本地 OpenAI 兼容语音合成服务或配置 Python 后端。",
            "Coqui XTTS 多语言语音合成模型。",
            (
                ("v1", "coqui/XTTS-v1"),
                ("v2", "coqui/XTTS-v2"),
            ),
        ),
        _make_family(
            "bark",
            "Bark",
            CATEGORY_TTS,
            "Suno",
            "MIT",
            (CAP_SPEECH,),
            ADAPTER_PYTHON,
            _PYTHON_HINT,
            "Suno Bark 文本到语音与音效生成模型。",
            (
                ("v1", "suno/bark"),
                ("small", "suno/bark-small"),
            ),
        ),
        _make_family(
            "piper",
            "Piper",
            CATEGORY_TTS,
            "Rhasspy",
            "MIT",
            (CAP_SPEECH,),
            ADAPTER_CLI,
            "需准备 piper 命令行工具并在扩展目录或后端配置中提供命令模板。",
            "Piper 轻量端侧语音合成，按语音包提供版本选择。",
            (
                (
                    "zh-CN-huayan-medium",
                    "rhasspy/piper-voices",
                    {"include": ("zh/zh_CN/huayan/medium/*",)},
                ),
                (
                    "en-US-lessac-medium",
                    "rhasspy/piper-voices",
                    {"include": ("en/en_US/lessac/medium/*",)},
                ),
                (
                    "en-US-amy-medium",
                    "rhasspy/piper-voices",
                    {"include": ("en/en_US/amy/medium/*",)},
                ),
                (
                    "en-GB-alba-medium",
                    "rhasspy/piper-voices",
                    {"include": ("en/en_GB/alba/medium/*",)},
                ),
            ),
        ),
        _make_family(
            "fish-speech",
            "Fish Speech",
            CATEGORY_TTS,
            "Fish Audio",
            "Fish Audio Research License / Apache-2.0",
            (CAP_SPEECH,),
            ADAPTER_OPENAI_HTTP,
            "需准备本地 OpenAI 兼容语音合成服务或配置 Python 后端。",
            "Fish Speech 开源语音合成模型公开版本。",
            (
                ("1.4", "fishaudio/fish-speech-1.4"),
                ("1.5", "fishaudio/fish-speech-1.5"),
            ),
        ),
        _make_family(
            "chattts",
            "ChatTTS",
            CATEGORY_TTS,
            "2Noise",
            "CC-BY-NC-4.0",
            (CAP_SPEECH,),
            ADAPTER_PYTHON,
            _PYTHON_HINT,
            "ChatTTS 对话场景语音合成模型。",
            (("main", "2Noise/ChatTTS"),),
        ),
        _make_family(
            "cosyvoice",
            "CosyVoice",
            CATEGORY_TTS,
            "Alibaba FunAudioLLM",
            "Apache-2.0",
            (CAP_SPEECH,),
            ADAPTER_OPENAI_HTTP,
            "需准备本地 CosyVoice 服务或配置 Python 后端。",
            "阿里 CosyVoice 语音合成模型，覆盖 1 与 2。",
            (
                ("1-300M", "FunAudioLLM/CosyVoice-300M"),
                ("1-300M-SFT", "FunAudioLLM/CosyVoice-300M-SFT"),
                ("1-300M-Instruct", "FunAudioLLM/CosyVoice-300M-Instruct"),
                ("2-0.5B", "FunAudioLLM/CosyVoice2-0.5B"),
            ),
        ),
        _make_family(
            "kokoro",
            "Kokoro",
            CATEGORY_TTS,
            "Hexgrad",
            "Apache-2.0",
            (CAP_SPEECH,),
            ADAPTER_OPENAI_HTTP,
            "需准备本地 Kokoro 兼容服务或配置 Python 后端。",
            "Kokoro 轻量高质量语音合成模型。",
            (
                ("82M", "hexgrad/Kokoro-82M"),
                ("82M-v1.1-zh", "hexgrad/Kokoro-82M-v1.1-zh"),
            ),
        ),
        _make_family(
            "gpt-sovits",
            "GPT-SoVITS",
            CATEGORY_TTS,
            "RVC-Boss",
            "MIT",
            (CAP_SPEECH,),
            ADAPTER_PYTHON,
            _PYTHON_HINT,
            "GPT-SoVITS 少样本语音克隆与合成模型。",
            (
                ("v1", "lj1995/GPT-SoVITS"),
                ("v2", "lj1995/GPT-SoVITS-v2"),
            ),
        ),
        _make_family(
            "openvoice",
            "OpenVoice",
            CATEGORY_TTS,
            "MyShell",
            "MIT",
            (CAP_SPEECH,),
            ADAPTER_PYTHON,
            _PYTHON_HINT,
            "OpenVoice 多语言语音克隆与合成模型。",
            (
                ("v1", "myshell-ai/OpenVoice"),
                ("v2", "myshell-ai/OpenVoiceV2"),
            ),
        ),
        _make_family(
            "styletts2",
            "StyleTTS2",
            CATEGORY_TTS,
            "Yale",
            "MIT",
            (CAP_SPEECH,),
            ADAPTER_PYTHON,
            _PYTHON_HINT,
            "StyleTTS2 高自然度语音合成模型。",
            (
                ("LJSpeech", "yl4579/StyleTTS2-LJSpeech"),
                ("LibriTTS", "yl4579/StyleTTS2-LibriTTS"),
            ),
        ),
        _make_family(
            "bge",
            "BGE",
            CATEGORY_EMBEDDING,
            "BAAI",
            "MIT",
            (CAP_EMBED,),
            ADAPTER_OPENAI_HTTP,
            "需准备本地 OpenAI 兼容向量服务或配置 Python 后端。",
            "智源 BGE 向量与重排模型，覆盖中英文 v1.5、M3 与重排版本。",
            (
                ("small-en-v1.5", "BAAI/bge-small-en-v1.5"),
                ("base-en-v1.5", "BAAI/bge-base-en-v1.5"),
                ("large-en-v1.5", "BAAI/bge-large-en-v1.5"),
                ("small-zh-v1.5", "BAAI/bge-small-zh-v1.5"),
                ("base-zh-v1.5", "BAAI/bge-base-zh-v1.5"),
                ("large-zh-v1.5", "BAAI/bge-large-zh-v1.5"),
                ("m3", "BAAI/bge-m3"),
                ("reranker-v2-m3", "BAAI/bge-reranker-v2-m3"),
            ),
        ),
        _make_family(
            "e5",
            "E5",
            CATEGORY_EMBEDDING,
            "Microsoft",
            "MIT",
            (CAP_EMBED,),
            ADAPTER_OPENAI_HTTP,
            "需准备本地 OpenAI 兼容向量服务或配置 Python 后端。",
            "Microsoft E5 文本与多语言向量模型。",
            (
                ("small-v1", "intfloat/e5-small"),
                ("base-v1", "intfloat/e5-base"),
                ("large-v1", "intfloat/e5-large"),
                ("small-v2", "intfloat/e5-small-v2"),
                ("base-v2", "intfloat/e5-base-v2"),
                ("large-v2", "intfloat/e5-large-v2"),
                ("multilingual-small", "intfloat/multilingual-e5-small"),
                ("multilingual-base", "intfloat/multilingual-e5-base"),
                ("multilingual-large", "intfloat/multilingual-e5-large"),
                (
                    "mistral-7b-instruct",
                    "intfloat/e5-mistral-7b-instruct",
                ),
            ),
        ),
        _make_family(
            "gte",
            "GTE",
            CATEGORY_EMBEDDING,
            "Alibaba",
            "Apache-2.0 / MIT",
            (CAP_EMBED,),
            ADAPTER_OPENAI_HTTP,
            "需准备本地 OpenAI 兼容向量服务或配置 Python 后端。",
            "阿里 GTE 文本与多语言向量模型。",
            (
                ("small", "Alibaba-NLP/gte-small"),
                ("base", "Alibaba-NLP/gte-base"),
                ("large", "Alibaba-NLP/gte-large"),
                ("multilingual-base", "Alibaba-NLP/gte-multilingual-base"),
                (
                    "Qwen2-1.5B-Instruct",
                    "Alibaba-NLP/gte-Qwen2-1.5B-instruct",
                ),
                (
                    "Qwen2-7B-Instruct",
                    "Alibaba-NLP/gte-Qwen2-7B-instruct",
                ),
            ),
        ),
        _make_family(
            "nomic-embed",
            "Nomic Embed",
            CATEGORY_EMBEDDING,
            "Nomic AI",
            "Apache-2.0",
            (CAP_EMBED,),
            ADAPTER_OPENAI_HTTP,
            "需准备本地 OpenAI 兼容向量服务或配置 Python 后端。",
            "Nomic 开源文本向量模型，覆盖 v1、v1.5 与 v2 MoE。",
            (
                ("v1", "nomic-ai/nomic-embed-text-v1"),
                ("v1.5", "nomic-ai/nomic-embed-text-v1.5"),
                ("v2-moe", "nomic-ai/nomic-embed-text-v2-moe"),
            ),
        ),
        _make_family(
            "jina-embeddings",
            "Jina Embeddings",
            CATEGORY_EMBEDDING,
            "Jina AI",
            "Apache-2.0 / CC-BY-NC-4.0",
            (CAP_EMBED,),
            ADAPTER_OPENAI_HTTP,
            "需准备本地 OpenAI 兼容向量服务或配置 Python 后端。",
            "Jina Embeddings 多语言文本向量模型。",
            (
                ("v2-small-en", "jinaai/jina-embeddings-v2-small-en"),
                ("v2-base-en", "jinaai/jina-embeddings-v2-base-en"),
                ("v3", "jinaai/jina-embeddings-v3"),
                ("v4", "jinaai/jina-embeddings-v4"),
            ),
        ),
        _make_family(
            "qwen3-embedding",
            "Qwen3-Embedding",
            CATEGORY_EMBEDDING,
            "Alibaba",
            "Apache-2.0",
            (CAP_EMBED,),
            ADAPTER_OPENAI_HTTP,
            "需准备本地 OpenAI 兼容向量服务或配置 Python 后端。",
            "通义 Qwen3 向量模型，覆盖 0.6B、4B 与 8B。",
            (
                ("0.6B", "Qwen/Qwen3-Embedding-0.6B"),
                ("4B", "Qwen/Qwen3-Embedding-4B"),
                ("8B", "Qwen/Qwen3-Embedding-8B"),
            ),
        ),
    ]
    return tuple(families)


@lru_cache(maxsize=1)
def builtin_catalog() -> tuple[ModelFamily, ...]:
    """返回内置模型目录（进程内缓存）。"""
    return _build_builtin_families()


def _parse_extra_versions(
    family_id: str,
    family_name: str,
    category: str,
    default_caps: tuple[str, ...],
    default_adapter: str,
    default_license: str,
    default_hint: str,
    raw_versions: object,
    *,
    family_custom: bool,
) -> tuple[ModelVersion, ...]:
    """解析扩展清单中的版本列表。"""
    if not isinstance(raw_versions, (list, tuple)):
        raise ModelCatalogError(f"扩展系列 versions 必须是列表：{family_id}")
    versions: list[ModelVersion] = []
    seen: set[str] = set()
    for raw in raw_versions:
        if not isinstance(raw, Mapping):
            raise ModelCatalogError(f"扩展版本必须是映射：{family_id}")
        label = str(raw.get("version", raw.get("name", ""))).strip()
        if not label:
            raise ModelCatalogError(f"扩展版本缺少 version：{family_id}")
        version_id = validate_version_id(
            str(raw.get("id") or f"{family_id}:{slugify(label)}")
        )
        if version_id in seen:
            raise ModelCatalogError(f"扩展版本标识重复：{version_id}")
        version_caps = _normalize_capabilities(
            raw.get("capabilities"), default_caps
        )
        artifacts: list[ModelArtifact] = []
        raw_artifacts = raw.get("artifacts") or ()
        if not isinstance(raw_artifacts, (list, tuple)):
            raise ModelCatalogError(f"artifacts 必须是列表：{version_id}")
        for item in raw_artifacts:
            if not isinstance(item, Mapping):
                raise ModelCatalogError(f"模型文件配置非法：{version_id}")
            artifact = ModelArtifact.from_mapping(item)
            if artifact is None:
                raise ModelCatalogError(f"模型文件配置不完整：{version_id}")
            artifacts.append(
                _make_artifact(
                    artifact.filename,
                    artifact.url,
                    size_bytes=artifact.size_bytes,
                    sha256=artifact.sha256,
                    required=artifact.required,
                )
            )
        hf_repo = _hf_repo(str(raw.get("hf_repo", raw.get("repo_id", "")) or ""))
        if not hf_repo and not artifacts:
            raise ModelCatalogError(f"扩展版本缺少下载来源：{version_id}")
        include_raw = raw.get("include_patterns", raw.get("include", ()))
        include = (
            tuple(str(item) for item in include_raw)
            if isinstance(include_raw, (list, tuple))
            else ()
        )
        versions.append(
            ModelVersion(
                id=version_id,
                family_id=family_id,
                family_name=family_name,
                version=label,
                display_name=str(
                    raw.get("display_name", f"{family_name} {label}")
                ),
                category=category,
                capabilities=version_caps,
                adapter_id=str(
                    raw.get("adapter_id", raw.get("adapter", default_adapter))
                    or default_adapter
                ),
                hf_repo=hf_repo,
                hf_revision=_revision(
                    str(raw.get("hf_revision", raw.get("revision", "main")))
                ),
                include_patterns=include,
                artifacts=tuple(artifacts),
                parameter_size=str(raw.get("parameter_size", "")),
                license=str(raw.get("license", default_license)),
                released=str(raw.get("released", "")),
                runtime_hint=str(raw.get("runtime_hint", default_hint)),
                notes=str(raw.get("notes", "")),
                publisher=str(raw.get("publisher", "")),
                description=str(raw.get("description", "")),
                recommended=bool(raw.get("recommended", False)),
                custom=True,
            )
        )
        seen.add(version_id)
    return tuple(versions)


def _load_extra_file(path: Path) -> dict[str, Any]:
    """读取 YAML 或 JSON 扩展清单；格式错误时抛出 ``ModelCatalogError``。"""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ModelCatalogError(f"无法读取扩展模型清单：{path}") from exc
    suffix = path.suffix.lower()
    try:
        if suffix == ".json":
            data = json.loads(text)
        else:
            import yaml

            data = yaml.safe_load(text)
    except Exception as exc:
        raise ModelCatalogError(f"扩展模型清单解析失败：{path}") from exc
    if not isinstance(data, Mapping):
        raise ModelCatalogError(f"扩展模型清单顶层必须是映射：{path}")
    return dict(data)


def _merge_extension_families(
    families: list[ModelFamily], data: Mapping[str, Any], source: Path
) -> None:
    """把扩展清单中的系列合并进目录列表。"""
    raw_families = data.get("families", ())
    if not isinstance(raw_families, (list, tuple)):
        raise ModelCatalogError(f"扩展清单 families 必须是列表：{source}")
    index = {family.id: position for position, family in enumerate(families)}
    for raw in raw_families:
        if not isinstance(raw, Mapping):
            raise ModelCatalogError(f"扩展系列必须是映射：{source}")
        family_id = validate_family_id(str(raw.get("id", "")))
        category = str(raw.get("category", "")).strip()
        if category not in CATEGORIES:
            raise ModelCatalogError(f"扩展系列类型非法：{family_id}")
        if family_id in index:
            existing = families[index[family_id]]
            if existing.category != category:
                raise ModelCatalogError(
                    f"扩展系列类型与内置目录冲突：{family_id}"
                )
            new_versions = _parse_extra_versions(
                family_id,
                existing.name,
                existing.category,
                existing.capabilities,
                existing.adapter_id,
                existing.license,
                existing.runtime_hint,
                raw.get("versions", ()),
                family_custom=True,
            )
            known_ids = {item.id for item in existing.versions}
            for version in new_versions:
                if version.id in known_ids:
                    raise ModelCatalogError(
                        f"扩展版本标识与内置目录重复：{version.id}"
                    )
            families[index[family_id]] = ModelFamily(
                id=existing.id,
                name=existing.name,
                category=existing.category,
                publisher=existing.publisher,
                description=existing.description,
                license=existing.license,
                capabilities=existing.capabilities,
                adapter_id=existing.adapter_id,
                runtime_hint=existing.runtime_hint,
                versions=existing.versions + new_versions,
                custom=existing.custom,
            )
            continue
        name = str(raw.get("name", family_id)).strip() or family_id
        capabilities = _normalize_capabilities(
            raw.get("capabilities"), ()
        )
        if not capabilities:
            raise ModelCatalogError(f"扩展系列缺少能力声明：{family_id}")
        adapter_id = str(
            raw.get("adapter_id", raw.get("adapter", ADAPTER_OPENAI_HTTP))
            or ADAPTER_OPENAI_HTTP
        )
        license_text = str(raw.get("license", ""))
        runtime_hint = str(raw.get("runtime_hint", ""))
        versions = _parse_extra_versions(
            family_id,
            name,
            category,
            capabilities,
            adapter_id,
            license_text,
            runtime_hint,
            raw.get("versions", ()),
            family_custom=True,
        )
        if not versions:
            raise ModelCatalogError(f"扩展系列至少需要一个版本：{family_id}")
        families.append(
            ModelFamily(
                id=family_id,
                name=name,
                category=category,
                publisher=str(raw.get("publisher", "")),
                description=str(raw.get("description", "")),
                license=license_text,
                capabilities=capabilities,
                adapter_id=adapter_id,
                runtime_hint=runtime_hint,
                versions=versions,
                custom=True,
            )
        )
        index[family_id] = len(families) - 1


def extension_catalog_paths(
    models_root: Path | str | None = None,
    extra_paths: Iterable[Path | str] | None = None,
) -> tuple[Path, ...]:
    """收集扩展清单路径：显式路径、环境变量与模型目录默认文件。"""
    paths: list[Path] = []
    if extra_paths is not None:
        paths.extend(Path(item) for item in extra_paths)
    env_value = os.getenv("MATHCOACH_LOCAL_MODELS_CATALOG", "")
    if env_value:
        paths.extend(
            Path(item)
            for item in env_value.split(os.pathsep)
            if item.strip()
        )
    if models_root is not None:
        root = Path(models_root)
        paths.extend((root / "catalog.yaml", root / "catalog.json"))
    unique: list[Path] = []
    seen: set[str] = set()
    for path in paths:
        key = str(path.resolve(strict=False))
        if key in seen:
            continue
        seen.add(key)
        if path.exists():
            unique.append(path)
    return tuple(unique)


def load_catalog(
    *,
    extra_paths: Iterable[Path | str] | None = None,
    models_root: Path | str | None = None,
) -> tuple[ModelFamily, ...]:
    """加载内置目录并合并扩展清单；扩展文件非法时抛出异常。"""
    families = list(builtin_catalog())
    for path in extension_catalog_paths(models_root, extra_paths):
        data = _load_extra_file(path)
        _merge_extension_families(families, data, path)
    return tuple(families)


def find_version(
    families: Sequence[ModelFamily], version_id: str
) -> ModelVersion | None:
    """在目录中按版本标识查找版本。"""
    for family in families:
        found = family.version(version_id)
        if found is not None:
            return found
    return None


__all__ = [
    "builtin_catalog",
    "extension_catalog_paths",
    "find_version",
    "load_catalog",
    "slugify",
    "validate_artifact_filename",
    "validate_family_id",
    "validate_version_id",
]
