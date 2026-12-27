"""设置页离线本地模型管理：默认关闭，自主选择模型类型、版本与操作。"""
from __future__ import annotations

import json
from typing import TYPE_CHECKING

import streamlit as st

from ..local_models.integration import (
    ENV_LOCAL_LLM_VERSION,
    sync_provider_env,
)
from ..local_models.manager import LocalModelManager
from ..local_models.models import (
    ADAPTER_CLI,
    ADAPTER_OPENAI_HTTP,
    ADAPTER_PYTHON,
    CAP_CHAT,
    CAPABILITIES,
    CAPABILITY_LABELS,
    CATEGORIES,
    CATEGORY_LABELS,
    TASK_STATUS_LABELS,
    TERMINAL_TASK_STATUSES,
    DownloadTaskSnapshot,
    ModelVersion,
)
from ..local_models.storage import (
    disk_usage_text,
    format_bytes,
)
from .components import DANGER, PRIMARY, SECONDARY, button_kwargs
from .icons import ICON_PLAY

if TYPE_CHECKING:
    from ..domain.models import Consent
    from ..memory.repository import Repository

_NOTICE_KEY: str = "_local_models_notice"
_ACTIVE_TASK_KEY: str = "_local_models_active_task_ids"
_STATUS_LABELS: dict[str, str] = {
    "not_installed": "未下载",
    "downloading": "下载中",
    "installed": "已安装（未启用）",
    "enabled": "已启用",
}
_ADAPTER_LABELS: dict[str, str] = {
    ADAPTER_OPENAI_HTTP: "OpenAI 兼容本地 HTTP 服务",
    ADAPTER_CLI: "本地命令行工具",
    ADAPTER_PYTHON: "Python 模块 / 自定义后端",
}


def _set_notice(kind: str, text: str) -> None:
    """记录一次性操作提示，下一次重跑在区块顶部展示。"""
    st.session_state[_NOTICE_KEY] = (kind, text)


def _render_notice() -> None:
    """展示并消费操作提示。"""
    notice = st.session_state.pop(_NOTICE_KEY, None)
    if not isinstance(notice, tuple) or len(notice) != 2:
        return
    kind, text = notice
    renderer = getattr(st, str(kind), None)
    if callable(renderer):
        renderer(str(text))


def _refresh_provider() -> None:
    """同步本地模型环境变量并重建会话 Provider。"""
    sync_provider_env()
    from .settings_runtime import _rebuild_provider

    _rebuild_provider()


def _capability_text(values: tuple[str, ...]) -> str:
    """把能力标识转为中文列表。"""
    return "、".join(
        CAPABILITY_LABELS.get(value, value) for value in values
    )


def _task_detail(task: DownloadTaskSnapshot) -> str:
    """生成下载任务进度说明。"""
    detail = f"已下载 {format_bytes(task.downloaded_bytes)}"
    if task.total_bytes > 0:
        detail += (
            f" / {format_bytes(task.total_bytes)}"
            f"（{task.percent:.1f}%）"
        )
    if task.current_file:
        detail += f" · 当前文件：{task.current_file}"
    if task.files_total > 0:
        detail += f" · 文件 {task.files_done}/{task.files_total}"
    return detail


def _render_task_rows(
    manager: LocalModelManager,
    tasks: list[DownloadTaskSnapshot],
) -> None:
    """渲染活动下载任务进度与取消按钮。"""
    for task in tasks:
        try:
            version = manager.get_version(task.version_id)
            label = version.display_name
        except Exception:
            label = task.version_id
        status_label = TASK_STATUS_LABELS.get(task.status, task.status)
        progress_value = min(1.0, max(0.0, task.percent / 100.0))
        st.progress(
            progress_value,
            text=f"{label} · {status_label}",
        )
        st.caption(_task_detail(task))
        if st.button(
            "取消下载",
            key=f"local_models_task_cancel_{task.id}",
            **button_kwargs(SECONDARY),
        ):
            manager.cancel_download(task.id)
            st.rerun()


@st.fragment(run_every=1)
def _render_task_progress_fragment() -> None:
    """在存在活动下载时周期性刷新进度；结束后触发整页刷新。"""
    manager = LocalModelManager()
    tasks = manager.list_tasks(limit=20)
    active = [item for item in tasks if item.active]
    if not active:
        if st.session_state.get(_ACTIVE_TASK_KEY):
            st.session_state[_ACTIVE_TASK_KEY] = []
            st.rerun(scope="app")
        return
    st.session_state[_ACTIVE_TASK_KEY] = [item.id for item in active]
    _render_task_rows(manager, active)


def _render_task_area(manager: LocalModelManager) -> None:
    """展示活动下载任务与最近任务摘要。"""
    tasks = manager.list_tasks(limit=20)
    if not tasks:
        return
    active = [item for item in tasks if item.active]
    if active:
        st.markdown("**下载任务与进度**")
        _render_task_progress_fragment()
    terminal = [
        item for item in tasks if item.status in TERMINAL_TASK_STATUSES
    ][:3]
    if terminal:
        with st.expander("最近下载任务", expanded=False):
            for task in terminal:
                status_label = TASK_STATUS_LABELS.get(task.status, task.status)
                error_text = f" · {task.error}" if task.error else ""
                st.caption(
                    f"{task.version_id} · {status_label}{error_text} · "
                    f"{task.finished_at or task.created_at}"
                )


def _render_storage_section(manager: LocalModelManager) -> None:
    """渲染本地模型存储路径管理。"""
    st.markdown("**本地模型存储路径**")
    root = manager.models_root()
    installed = manager.installed_versions()
    total_size = sum(item.size_bytes for item in installed)
    summary = (
        f"当前路径：{root}；已安装 {len(installed)} 个版本，"
        f"占用 {format_bytes(total_size)}"
    )
    free_text = disk_usage_text(root)
    if free_text:
        summary += f"；所在磁盘可用 {free_text}"
    st.caption(summary)
    st.caption(
        "修改路径只影响后续下载；已安装模型保持原目录并可继续使用或卸载。"
    )
    new_root = st.text_input(
        "模型存储目录",
        value=str(root),
        key="local_models_root_input",
        help=(
            "必须是绝对路径，不能位于应用源码仓库内，也不能是符号链接；"
            "保存时会创建目录。"
        ),
    )
    if st.button(
        "保存存储路径",
        key="local_models_root_save",
        **button_kwargs(SECONDARY),
    ):
        try:
            saved = manager.set_models_root(new_root)
        except Exception as exc:
            _set_notice("error", f"存储路径保存失败：{exc}")
        else:
            _set_notice(
                "success",
                f"模型存储路径已保存：{saved}；已安装模型保持原路径。",
            )
        st.rerun()


def _render_provider_section(manager: LocalModelManager) -> None:
    """渲染本地对话模型接入 AI 提示与答疑的开关。"""
    st.markdown("**本地语言模型接入（可选，默认不接入）**")
    chat_versions = [
        version
        for version in manager.versions()
        if CAP_CHAT in version.capabilities
        and manager.installed(version.id) is not None
        and manager.is_enabled(version.id)
    ]
    if not chat_versions:
        st.caption(
            "尚未启用任何本地对话模型；安装并启用后可在此选择接入，"
            "默认不接入任何本地模型。"
        )
        return
    labels = {version.id: version.display_name for version in chat_versions}
    active = manager.active_version(CAP_CHAT)
    options = ["__none__"] + [version.id for version in chat_versions]
    index = options.index(active) if active in options else 0
    selected = st.selectbox(
        "当前本地对话模型",
        options,
        index=index,
        format_func=lambda value: (
            "不选择" if value == "__none__" else labels.get(value, value)
        ),
        key="local_models_active_chat",
    )
    provider_on = st.toggle(
        "将本地对话模型接入 AI 提示与答疑",
        value=manager.provider_enabled,
        key="local_models_provider_toggle",
        disabled=not manager.feature_enabled,
        help="开启后 AI 提示、追问与自由文本解析优先调用本地模型，失败时自动回退离线模板。",
    )
    st.caption(
        "接入后默认调用 http://127.0.0.1:8080/v1；可在所选版本的"
        "“运行后端配置”中修改 base_url，或设置环境变量 "
        "MATHCOACH_LOCAL_MODEL_ENDPOINT。"
    )
    if st.button(
        "保存接入设置",
        key="local_models_provider_save",
        disabled=not manager.feature_enabled,
        **button_kwargs(PRIMARY),
    ):
        try:
            version_id = None if selected == "__none__" else selected
            if provider_on and version_id is None:
                raise ValueError("开启接入前请先选择当前本地对话模型。")
            manager.set_active(CAP_CHAT, version_id)
            manager.set_provider_enabled(provider_on)
            _refresh_provider()
        except Exception as exc:
            _set_notice("error", f"保存接入设置失败：{exc}")
        else:
            if manager.provider_enabled:
                message = (
                    "已保存本地模型接入设置：AI 提示与答疑将优先使用本地模型，"
                    "失败时自动回退离线模板。"
                )
            else:
                message = (
                    "已关闭本地模型接入：AI 提示与答疑继续使用离线模板或既有配置。"
                )
            _set_notice("success", message)
        st.rerun()


def _render_version_actions(
    manager: LocalModelManager,
    version: ModelVersion,
    repository: Repository,
) -> None:
    """渲染选中版本的下载、启用、校验、卸载与后端配置操作。"""
    installed = manager.installed(version.id)
    active_tasks = [
        task
        for task in manager.list_tasks(limit=50)
        if task.version_id == version.id and task.active
    ]
    for task in active_tasks:
        progress_value = min(1.0, max(0.0, task.percent / 100.0))
        st.progress(
            progress_value,
            text=(
                f"{TASK_STATUS_LABELS.get(task.status, task.status)}"
                f" · {task.current_file or '准备中'}"
            ),
        )
        st.caption(_task_detail(task))
        if st.button(
            "取消下载",
            key=f"local_models_cancel_{version.id}_{task.id}",
            **button_kwargs(SECONDARY),
        ):
            manager.cancel_download(task.id)
            _set_notice("info", "已请求取消下载。")
            st.rerun()

    if installed is None and not active_tasks:
        can_download = manager.feature_enabled and version.has_download_source
        if st.button(
            "下载此版本",
            key=f"local_models_download_{version.id}",
            disabled=not can_download,
            icon=ICON_PLAY,
            **button_kwargs(PRIMARY),
        ):
            try:
                manager.start_download(version.id, background=True)
            except Exception as exc:
                _set_notice("error", f"无法开始下载：{exc}")
            else:
                _set_notice(
                    "success",
                    f"已开始下载 {version.display_name}；"
                    "可在“下载任务与进度”查看实时进度。",
                )
            st.rerun()
        if not manager.feature_enabled:
            st.caption("请先开启离线本地模型功能后再下载。")
        elif not version.has_download_source:
            st.caption("该版本未配置下载来源，请在扩展目录中补充。")

    if installed is not None:
        st.caption(
            f"安装目录：{installed.path} · 大小：{format_bytes(installed.size_bytes)}"
            f" · 安装时间：{installed.installed_at}"
        )
        if manager.is_enabled(version.id):
            if st.button(
                "禁用此模型",
                key=f"local_models_disable_{version.id}",
                **button_kwargs(SECONDARY),
            ):
                manager.disable(version.id)
                _refresh_provider()
                _set_notice(
                    "success",
                    f"已禁用 {version.display_name}；本地文件保留，可随时重新启用或卸载。",
                )
                st.rerun()
        else:
            if st.button(
                "启用此模型",
                key=f"local_models_enable_{version.id}",
                disabled=not manager.feature_enabled,
                **button_kwargs(PRIMARY),
            ):
                try:
                    manager.enable(version.id)
                except Exception as exc:
                    _set_notice("error", f"启用失败：{exc}")
                else:
                    _set_notice(
                        "success",
                        f"已启用 {version.display_name}；未自动接入 AI 提示与答疑，"
                        "如需接入请在上方手动开启。",
                    )
                st.rerun()
            if not manager.feature_enabled:
                st.caption("请先开启离线本地模型功能后再启用。")
        if st.button(
            "校验安装文件",
            key=f"local_models_verify_{version.id}",
            **button_kwargs(SECONDARY),
        ):
            ok, issues = manager.verify_installed(version.id)
            if ok:
                _set_notice("success", f"{version.display_name} 安装文件完整。")
            else:
                _set_notice(
                    "error",
                    "安装文件异常：" + "；".join(issues),
                )
            st.rerun()
        confirm = st.checkbox(
            f"确认卸载：删除 {version.display_name} 的本地文件",
            key=f"local_models_uninstall_confirm_{version.id}",
        )
        if st.button(
            "卸载此模型",
            key=f"local_models_uninstall_{version.id}",
            disabled=not confirm,
            **button_kwargs(DANGER),
        ):
            try:
                freed = manager.uninstall(version.id)
            except Exception as exc:
                _set_notice("error", f"卸载失败：{exc}")
            else:
                _refresh_provider()
                try:
                    repository.record_audit("local_model_uninstall", "ok")
                except Exception:
                    pass
                _set_notice(
                    "success",
                    f"已卸载 {version.display_name}，释放 {format_bytes(freed)}。",
                )
            st.rerun()

    with st.expander("运行后端配置（可选）", expanded=False):
        st.caption(
            "HTTP 适配器可配置 base_url/model/timeout_s；CLI 适配器配置 "
            "command（列表或字符串）；Python 适配器配置 callable 或 "
            "module_path；adapter 可覆盖默认适配器。"
        )
        current_config = manager.backend_config(version.id)
        config_text = st.text_area(
            "后端配置（JSON）",
            value=(
                json.dumps(current_config, ensure_ascii=False, indent=2)
                if current_config
                else "{}"
            ),
            key=f"local_models_backend_config_{version.id}",
            height=100,
        )
        if st.button(
            "保存后端配置",
            key=f"local_models_save_config_{version.id}",
            **button_kwargs(SECONDARY),
        ):
            try:
                parsed = json.loads(config_text or "{}")
                if not isinstance(parsed, dict):
                    raise ValueError("配置必须是 JSON 对象")
                manager.set_backend_config(version.id, parsed)
            except Exception as exc:
                _set_notice("error", f"后端配置保存失败：{exc}")
            else:
                _set_notice(
                    "success",
                    f"已保存 {version.display_name} 的后端配置。",
                )
            st.rerun()


def _render_catalog_section(
    manager: LocalModelManager,
    repository: Repository,
) -> None:
    """渲染模型类型、系列与版本选择及管理操作。"""
    st.markdown("**模型目录与版本管理**")
    families = manager.families()
    categories = [
        category
        for category in CATEGORIES
        if any(family.category == category for family in families)
    ]
    if not categories:
        st.info("当前没有可选的本地模型目录。")
        return
    category_counts = {
        category: sum(
            len(family.versions)
            for family in families
            if family.category == category
        )
        for category in categories
    }
    category = st.selectbox(
        "模型类型",
        categories,
        format_func=lambda value: (
            f"{CATEGORY_LABELS.get(value, value)}"
            f"（{category_counts.get(value, 0)} 个版本）"
        ),
        key="local_models_category",
    )
    family_list = [
        family for family in families if family.category == category
    ]
    family_by_id = {family.id: family for family in family_list}
    family_ids = [family.id for family in family_list]
    family_id = st.selectbox(
        "模型系列",
        family_ids,
        format_func=lambda value: (
            f"{family_by_id[value].name}（{family_by_id[value].publisher}，"
            f"{len(family_by_id[value].versions)} 个版本）"
        ),
        key=f"local_models_family_{category}",
    )
    family = family_by_id[family_id]
    if family.description:
        st.caption(family.description)
    st.caption(
        f"发布方：{family.publisher} · 许可证：{family.license or '以上游仓库为准'}"
        f"（具体以上游仓库声明为准） · 默认后端：{family.adapter_id}"
    )
    st.caption(f"推荐引擎：{family.runtime_hint or '—'}")
    version_lines: list[str] = []
    for version in family.versions:
        status_label = _STATUS_LABELS.get(
            manager.version_status(version.id), "未知"
        )
        capabilities = _capability_text(version.capabilities)
        version_lines.append(
            f"- {version.display_name}（{version.version}） · "
            f"能力：{capabilities} · 状态：{status_label}"
        )
    st.markdown(
        f"**版本列表（共 {len(family.versions)} 个）**\n"
        + "\n".join(version_lines)
    )
    version_by_id = {version.id: version for version in family.versions}
    version_ids = [version.id for version in family.versions]
    version_id = st.selectbox(
        "模型版本",
        version_ids,
        format_func=lambda value: (
            f"{version_by_id[value].display_name}（{version_by_id[value].version}）"
            f" · {_STATUS_LABELS.get(manager.version_status(value), '未知')}"
        ),
        key=f"local_models_version_{family.id}",
    )
    version = version_by_id[version_id]
    st.markdown(f"**{version.display_name}**")
    st.caption(
        f"版本标识：{version.id} · 参数/规格：{version.parameter_size or '未标注'}"
        f" · 能力：{_capability_text(version.capabilities)}"
        f" · 许可证：{version.license or '以上游仓库为准'}"
    )
    st.caption(
        f"默认后端：{version.adapter_id}"
        f"（{_ADAPTER_LABELS.get(version.adapter_id, version.adapter_id)}）"
        f" · 推荐引擎：{version.runtime_hint or '—'}"
    )
    if version.hf_repo:
        st.caption(
            f"下载来源：Hugging Face 仓库 {version.hf_repo}"
            f"（修订 {version.hf_revision}）；下载时解析上游文件列表，"
            "需要网络或可用的 HF_ENDPOINT 镜像。"
        )
    elif version.artifacts:
        names = "、".join(item.filename for item in version.artifacts[:4])
        suffix = " 等" if len(version.artifacts) > 4 else ""
        st.caption(f"下载来源：{names}{suffix}")
    if version.notes:
        st.caption(version.notes)
    _render_version_actions(manager, version, repository)


def render_local_models_section(
    repository: Repository,
    consent: Consent | None = None,
    *,
    manager: LocalModelManager | None = None,
) -> None:
    """渲染设置页“离线本地 AI 模型”区块。"""
    st.divider()
    st.markdown("### 离线本地 AI 模型（默认关闭）")
    st.caption(
        "默认不下载任何模型，也不接入任何本地模型；所有模型类型与版本均由你"
        "自主选择是否开启、下载与启用。模型文件只保存在本机，不随学习数据"
        "清除、导出或备份打包。"
    )
    st.caption(
        "离线推理需要本机已安装对应推理引擎或自定义后端；本区块提供模型"
        "目录、下载、存储、启用与标准化调用接口。"
    )
    if consent is not None and not (consent.memory or consent.mistake_book):
        st.caption(
            "游客模式：本地模型状态与文件仍保存在本机数据目录，不随会话结束"
            "删除；学习数据继续按游客规则不落盘。"
        )
    _render_notice()
    try:
        active_manager = manager if manager is not None else LocalModelManager()
    except Exception as exc:
        st.error(f"本地模型管理器初始化失败：{exc}")
        return
    if active_manager.catalog_error:
        st.warning(
            "扩展模型目录加载失败，已回退内置目录："
            f"{active_manager.catalog_error}"
        )
    installed = active_manager.installed_versions()
    tasks = active_manager.list_tasks(limit=20)
    if not active_manager.feature_enabled and not installed and not tasks:
        st.info(
            "当前处于默认关闭状态：未下载任何本地模型，也未接入任何本地模型。"
        )
    enabled = active_manager.feature_enabled
    new_enabled = st.toggle(
        "开启离线本地模型功能",
        value=enabled,
        key="local_models_feature_toggle",
        help="开启后可自主选择版本下载、启用与接入；不会自动下载或接入任何模型。",
    )
    if new_enabled != enabled:
        try:
            active_manager.set_feature_enabled(new_enabled)
            if not new_enabled:
                cancelled = active_manager.cancel_all_downloads()
                _refresh_provider()
                message = (
                    "已关闭离线本地模型功能：后续不再允许下载、启用或接入模型；"
                    "已安装文件保留，可随时重新开启或卸载。"
                )
                if cancelled:
                    message += f" 已请求取消 {cancelled} 个下载任务。"
                _set_notice("success", message)
            else:
                _set_notice(
                    "success",
                    "已开启离线本地模型功能；仍需手动选择并下载版本，"
                    "不会自动下载或接入任何模型。",
                )
        except Exception as exc:
            _set_notice("error", f"切换本地模型功能失败：{exc}")
        st.rerun()
    _render_storage_section(active_manager)
    _render_task_area(active_manager)
    _render_provider_section(active_manager)
    _render_catalog_section(active_manager, repository)
    st.caption(
        f"接入开关环境变量：{ENV_LOCAL_LLM_VERSION}；"
        f"支持能力：{_capability_text(CAPABILITIES)}。"
    )


__all__ = ["render_local_models_section"]
