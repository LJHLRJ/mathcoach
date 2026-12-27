"""设置页：数据与隐私、导出、清除与基础调度设置。

边界：
- 首次启动所需的设置读写、环境同步与字号样式由 ``ui.settings_runtime`` 提供；
- 本模块只承担设置页渲染，页面专属依赖均在使用点惰性导入；
- 不在设置页保存原始密钥，凭据写入独立本地文件。
"""
from __future__ import annotations

import os
from dataclasses import replace
from datetime import UTC, datetime
from datetime import time as dt_time
from typing import TYPE_CHECKING

import streamlit as st

from ..config import content_strict, db_path
from ..domain.settings import AppSettings
from ..safety.redlines import sanitize_text
from .components import (
    DANGER,
    DANGER_KEY,
    PRIMARY,
    SECONDARY,
    SKELETON_INLINE,
    SKELETON_PANEL,
    button_kwargs,
    loading_skeleton,
)
from .icons import ICON_CHECK, ICON_ERROR, ICON_EXPORT, ICON_INFO
from .settings_runtime import FONT_SIZE_CSS as FONT_SIZE_CSS
from .settings_runtime import (
    FONT_SIZE_LABELS,
    _is_guest,
    _rebuild_provider,
    _save_settings,
    apply_runtime_settings,
    current_settings,
)
from .settings_runtime import inject_font_size_css as inject_font_size_css
from .settings_runtime import load_settings as load_settings

if TYPE_CHECKING:
    from ..domain.models import Consent
    from ..llm import Provider
    from ..memory.repository import Repository

EXPORT_PAYLOAD_KEY: str = "settings_export_payload"
BACKUP_PAYLOAD_KEY: str = "settings_backup_payload"
SESSION_DATA_KEYS: tuple[str, ...] = (
    "engine",
    "_session_snapshot_json",
    "_session_restore_notice",
    "similar_state",
    "similar_source_id",
    "similar_impressions",
    "similar_fallback_used",
    "similar_transfer_count",
    "daily_state",
    "challenge_state",
    "review_state",
    "exam_state",
    "kc_mastery_snapshot",
    "dependence_signals",
    "weekly_report_narrative",
)
SESSION_DATA_PREFIXES: tuple[str, ...] = (
    "scratch_",
    "step_state_",
    "voice_text_",
    "quiz_reports:",
    "quiz_wrong:",
    "path_probe_",
    "independent_verify_",
    "feedback_complete:",
)
RESTORE_CACHE_KEYS: tuple[str, ...] = (
    "_knowledge_favorites",
    "_knowledge_recent",
    "_recent_usage",
    "layout_density",
    "learning_cards_enabled",
    "default_grade",
)
SCHEDULER_LABELS: dict[str, str] = {
    "FSRS（当前默认）": "fsrs",
    "SM-2（兼容）": "sm2",
}
THEME_LABELS: dict[str, str] = {
    "浅色": "light",
    "深色": "dark",
    "跟随系统": "system",
}
RESOURCE_NOTICE: str = (
    "- 背景：Pattern Craft（MIT）\n"
    "- 动效背景：Radiant（MIT）\n"
    "- 庆祝动效：canvas-confetti（ISC）\n"
    "- 反馈音：uisfx（音频 CC0 1.0）\n"
    "- 专注音频：Noisekun / Moodist / Open Lo-Fi（仅外部链接）\n"
    "- CozyPixels：仅参考配色，未使用任何图片\n"
    "- 未集成：css-doodle、streamlit-animate、weft-ui、matanim、"
    "handanim、bgvault、Quiz and Game Show Sound Effects、"
    "math-pattern-gen、tiks"
)
DISCLAIMER_TEXT: str = """## 免责声明

本项目集成的背景图案、音效与环境音来自第三方开源项目，其许可证以各项目仓库声明为准。我们已尽力核实许可证信息，但**不对第三方资源的版权状态作任何法律保证**，也不构成法律建议。

- CC0 / 公有领域资源：无需署名，但我们仍在 THIRD_PARTY_NOTICES.md 中列出来源以示尊重。
- MIT 资源：保留原版权声明与许可声明。
- 来源不明或许可证不清的资源：一律不使用。

若你是权利人并认为本项目使用不当，请通过仓库 Issue 联系，我们将在核实后移除相关内容。

用户自行选择的外部曲库与外部链接，其许可证与使用条款由对应项目负责，本项目仅提供入口，不承担相关责任。

### 动效与微交互

本项目的动态背景、庆祝动效与微交互参考了第三方开源资源，其许可证以各项目仓库声明为准。我们已尽力核实许可证信息，但**不对第三方资源的版权状态作任何法律保证**，也不构成法律建议。

- MIT / ISC / CC0 / 公有领域资源：按对应许可证使用；需要保留版权声明的，已在 THIRD_PARTY_NOTICES.md 中保留。
- 仅参考设计模式、未引入代码的资源：已注明“仅参考”。
- 来源不明或许可证不清的资源：一律不集成。

若你是权利人并认为本项目使用不当，请通过仓库 Issue 联系，我们将在核实后移除相关内容。

用户自行启用的动效与背景，其性能表现可能因设备而异，本项目不对特定设备上的帧率或耗电作保证。
"""


def sanitized_connection_error(exc: Exception, api_key: str) -> str:
    """返回不含 API Key 的连接失败摘要。"""
    message = sanitize_text(str(exc))
    if api_key:
        message = message.replace(api_key, "[已脱敏]")
    return f"{type(exc).__name__}: {message}"[:240]


@st.fragment
def _render_connection_test(existing_key: str, existing_base: str) -> None:
    """渲染连接测试表单；测试不会覆盖已保存的密钥。"""
    from ..llm import OpenAICompatibleProvider, RenderTask

    st.caption("测试连接不会覆盖已保存的密钥。")
    with st.form("settings_test_connection"):
        key = st.text_input(
            "测试 API Key",
            type="password",
            value="",
            placeholder="留空使用已保存 Key" if existing_key else "",
        )
        base_url = st.text_input("测试 Base URL", value=existing_base)
        submitted = st.form_submit_button("测试连接")
    if not submitted:
        return
    test_key = key.strip() or existing_key
    if not test_key:
        st.warning("请先输入 API Key。")
        return
    try:
        provider = OpenAICompatibleProvider(
            api_key=test_key, base_url=base_url.strip() or None
        )
        with loading_skeleton(SKELETON_INLINE):
            provider.render(
                RenderTask(
                    kind="explain",
                    card_name="连接测试",
                    content="请只回复 OK",
                )
            )
    except Exception as exc:  # noqa: BLE001 - 需要把任意网络/鉴权错误转成页面提示
        st.error(f"连接失败：{sanitized_connection_error(exc, test_key)}")
    else:
        st.success("连接成功。")


def _render_ai_config(
    repository: Repository, consent: Consent, settings: AppSettings
) -> None:
    """渲染 AI 配置表单，密钥写入本地 secrets 文件。"""
    from ..memory.settings_repo import (
        load_ai_credentials,
        save_ai_credentials,
        secrets_path,
    )

    st.divider()
    st.markdown("### AI 配置")
    st.caption(
        f"API Key 与 Base URL 仅存本机：`{secrets_path()}`；"
        "不会写入 settings 表、导出文件或 git。"
    )
    existing_key, existing_base = load_ai_credentials()
    with st.form("settings_ai_form"):
        api_key = st.text_input(
            "API Key",
            type="password",
            value="",
            placeholder="已保存，留空表示不修改" if existing_key else "",
        )
        base_url = st.text_input("Base URL", value=existing_base)
        saved = st.form_submit_button(
            "保存 AI 配置", **button_kwargs(PRIMARY)
        )
    if saved:
        final_key = api_key.strip() or existing_key
        warnings: list[str] = []
        try:
            save_ai_credentials(final_key, base_url, warnings=warnings)
        except OSError as exc:
            st.error(
                f"{ICON_ERROR} 保存 AI 配置失败："
                f"{exc.strerror or exc}。"
            )
            return
        if warnings:
            st.session_state["settings_secret_warnings"] = warnings
        repository.record_audit("settings_ai", "ok")
        apply_runtime_settings(settings)
        _rebuild_provider()
        st.session_state["settings_saved"] = True
        st.rerun()
    _render_connection_test(existing_key, existing_base)


def _render_analysis_ai_config(repository: Repository) -> None:
    """渲染学情分析专用凭据表单；与教学 AI 密钥完全分开。"""
    # 延迟导入：仅打开学情分析配置区时才加载整个 analytics 包，避免首屏加载
    from ..analytics.credentials import (
        analysis_secrets_path,
        load_analysis_credentials,
        save_analysis_credentials,
    )

    st.divider()
    st.markdown("### 学情分析 AI 配置")
    st.caption(
        f"分析密钥独立保存：`{analysis_secrets_path()}`；"
        "不会复用教学 AI 密钥，也不会写入 settings 表、导出文件或 git。"
    )
    existing_key, existing_base, existing_model = load_analysis_credentials()
    with st.form("settings_analysis_ai_form"):
        api_key = st.text_input(
            "分析 API Key",
            type="password",
            value="",
            placeholder="已保存，留空表示不修改" if existing_key else "",
        )
        base_url = st.text_input("分析 Base URL", value=existing_base)
        model = st.text_input(
            "分析模型",
            value=existing_model,
            placeholder="留空使用 gpt-4o-mini",
        )
        saved = st.form_submit_button(
            "保存分析 AI 配置", **button_kwargs(PRIMARY)
        )
    if not saved:
        return
    final_key = api_key.strip() or existing_key
    warnings: list[str] = []
    try:
        save_analysis_credentials(
            final_key, base_url=base_url, model=model, warnings=warnings
        )
    except OSError as exc:
        st.error(
            f"{ICON_ERROR} 保存分析 AI 配置失败："
            f"{exc.strerror or exc}。"
        )
        return
    if warnings:
        st.session_state["settings_secret_warnings"] = warnings
    repository.record_audit("settings_analysis_ai", "ok")
    st.session_state["settings_saved"] = True
    st.rerun()


def _render_notices() -> None:
    """消费并展示各设置表单留下的一次性成功提示。"""
    if st.session_state.pop("settings_saved", False):
        st.success("设置已保存。")
    if st.session_state.pop("settings_ratio_saved", False):
        st.success("复习配比已保存。")
    if st.session_state.pop("settings_appearance_saved", False):
        st.success("外观设置已保存。")
    if st.session_state.pop("settings_sound_saved", False):
        st.success("声音设置已保存。")
    if st.session_state.pop("settings_motion_saved", False):
        st.success("动效设置已保存。")
    if st.session_state.pop("settings_focus_audio_saved", False):
        st.success("专注音频设置已保存。")
    if st.session_state.pop("settings_grade_saved", False):
        st.success("学习入口设置已保存。")
    cleared = st.session_state.pop("settings_cleared", None)
    if cleared is not None:
        st.success(f"学习数据已清除，共删除 {cleared} 条记录。")
    failures = st.session_state.pop("settings_clear_failures", None)
    if failures:
        st.warning(
            "以下旁路数据未能清除："
            + "；".join(sanitize_text(item) for item in failures)
        )
    secret_warnings = st.session_state.pop("settings_secret_warnings", None)
    if secret_warnings:
        st.warning(
            "密钥文件加固提示："
            + "；".join(sanitize_text(str(item)) for item in secret_warnings)
        )
    restore_notice = st.session_state.pop("settings_restore_notice", None)
    if isinstance(restore_notice, tuple) and len(restore_notice) == 2:
        level, message = restore_notice
        if level == "error":
            st.error(message)
        else:
            st.success(message)


def _build_export_payloads(
    repository: Repository, consent: Consent
) -> dict[str, str]:
    """按需构建 4 个导出 payload；仅由界面点击触发。"""
    from ..domain.settings import (
        export_json,
        export_markdown,
        export_mistakes_csv,
        export_receipts_csv,
    )

    receipts = repository.list_receipts(limit=None)
    mistakes = repository.list_mistakes(limit=None)
    review_items = repository.list_review_items()
    now = datetime.now(UTC)
    stamp = now.strftime("%Y%m%d-%H%M%S")
    settings = current_settings(consent)
    return {
        "stamp": stamp,
        "json": export_json(
            receipts=receipts,
            mistakes=mistakes,
            review_items=review_items,
            settings=settings,
            now=now,
        ),
        "receipts": export_receipts_csv(receipts),
        "mistakes": export_mistakes_csv(mistakes),
        "markdown": export_markdown(
            receipts=receipts,
            mistakes=mistakes,
            settings=settings,
            now=now,
        ),
    }


def _render_export(repository: Repository, consent: Consent) -> None:
    """渲染导出按钮；payload 按需生成并缓存在会话。"""
    st.divider()
    st.markdown("### 导出学习数据")
    if _is_guest(consent):
        st.info(f"{ICON_INFO} 游客模式没有持久学习数据可导出。")
        return

    st.caption("导出不包含 API 密钥、secrets 文件或审计日志。")
    payload = st.session_state.get(EXPORT_PAYLOAD_KEY)
    if not isinstance(payload, dict):
        payload = None
    label = "生成 / 刷新导出数据"
    role = SECONDARY if payload is not None else PRIMARY
    if st.button(
        label,
        key="settings_prepare_export",
        icon=ICON_EXPORT,
        **button_kwargs(role),
    ):
        with loading_skeleton(SKELETON_PANEL):
            payload = _build_export_payloads(repository, consent)
            st.session_state[EXPORT_PAYLOAD_KEY] = payload
    if payload is None:
        st.caption("按需生成：点击按钮后显示下载入口；学习数据变化后请刷新。")
        return
    stamp = payload["stamp"]
    st.caption(f"导出数据生成于 {stamp}；如学习数据已变化，请刷新。")
    st.download_button(
        "下载完整 JSON",
        data=payload["json"],
        file_name=f"mathcoach-{stamp}.json",
        mime="application/json",
        key="settings_export_json",
    )
    left, right = st.columns(2)
    with left:
        st.download_button(
            "下载收据 CSV",
            data=payload["receipts"],
            file_name=f"mathcoach-receipts-{stamp}.csv",
            mime="text/csv",
            key="settings_export_receipts",
        )
    with right:
        st.download_button(
            "下载错题 CSV",
            data=payload["mistakes"],
            file_name=f"mathcoach-mistakes-{stamp}.csv",
            mime="text/csv",
            key="settings_export_mistakes",
        )
    st.download_button(
        "下载 Markdown 报告",
        data=payload["markdown"],
        file_name=f"mathcoach-report-{stamp}.md",
        mime="text/markdown",
        key="settings_export_markdown",
    )


def _render_backup_section(
    repository: Repository, consent: Consent
) -> None:
    """渲染备份与恢复区块；游客模式禁用，恢复前自动备份并校验。"""
    from ..backup import BackupError, create_backup_payload, inspect_backup, restore_backup

    st.divider()
    st.markdown("### 备份与恢复")
    if _is_guest(consent):
        st.info(
            f"{ICON_INFO} 游客模式没有持久学习数据，不提供备份或恢复。"
        )
        return
    st.caption(
        "备份仅包含主库与 7 个旁路学习库，不包含 API 密钥、"
        "secrets 文件或内容资产；恢复前会校验并自动备份当前数据。"
    )
    backup_passphrase = st.text_input(
        "备份口令（可选）",
        type="password",
        value="",
        key="settings_backup_passphrase",
        help="留空生成普通备份；填写后使用口令加密，口令丢失将无法恢复。",
    )
    payload = st.session_state.get(BACKUP_PAYLOAD_KEY)
    if not isinstance(payload, dict):
        payload = None
    role = SECONDARY if payload is not None else PRIMARY
    if st.button(
        "生成备份文件",
        key="settings_prepare_backup",
        icon=ICON_EXPORT,
        **button_kwargs(role),
    ):
        with loading_skeleton(SKELETON_PANEL):
            try:
                result = create_backup_payload(
                    passphrase=backup_passphrase.strip() or None
                )
            except BackupError as exc:
                st.error(
                    f"{ICON_ERROR} 生成备份失败：{sanitize_text(str(exc))}"
                )
            else:
                payload = {
                    "data": result.data,
                    "filename": result.filename,
                    "encrypted": result.encrypted,
                    "created_at": result.manifest.created_at,
                    "main_schema_version": (
                        result.manifest.main_schema_version
                    ),
                }
                st.session_state[BACKUP_PAYLOAD_KEY] = payload
                repository.record_audit("settings_backup", "ok")
    if payload is None:
        st.caption("按需生成：点击按钮后显示下载入口；备份数据变化后请重新生成。")
    else:
        st.caption(
            f"备份生成于 {payload['created_at']}；"
            f"主库 schema v{payload['main_schema_version']}；"
            f"{'已加密' if payload['encrypted'] else '未加密'}。"
        )
        st.download_button(
            "下载备份文件",
            data=payload["data"],
            file_name=payload["filename"],
            mime="application/octet-stream",
            key="settings_backup_download",
        )

    st.markdown("#### 从备份恢复")
    uploaded = st.file_uploader(
        "选择备份文件（.mcbak）",
        type=["mcbak"],
        key="settings_backup_upload",
    )
    restore_passphrase = st.text_input(
        "备份口令（加密备份必填）",
        type="password",
        value="",
        key="settings_restore_passphrase",
    )
    if st.button("校验备份", key="settings_verify_backup"):
        if uploaded is None:
            st.warning("请先选择备份文件。")
        else:
            try:
                manifest = inspect_backup(
                    uploaded.getvalue(),
                    passphrase=restore_passphrase.strip() or None,
                )
            except BackupError as exc:
                st.error(
                    f"{ICON_ERROR} 校验失败：{sanitize_text(str(exc))}"
                )
            else:
                present = [
                    entry.key for entry in manifest.stores if entry.exists
                ]
                st.success(
                    f"校验通过：生成于 {manifest.created_at}；"
                    f"主库 schema v{manifest.main_schema_version}；"
                    f"{'已加密' if manifest.encrypted else '未加密'}；"
                    f"包含 {', '.join(present)}。"
                )
    with st.form("settings_restore_form"):
        confirmation = st.text_input(
            "输入 RESTORE 确认恢复", key="settings_restore_confirm"
        )
        submitted = st.form_submit_button(
            "恢复备份并覆盖当前数据",
            key="settings_restore_submit",
            **button_kwargs(DANGER),
        )
    if not submitted:
        return
    if confirmation != "RESTORE":
        st.error(f"{ICON_ERROR} 未执行：请输入 RESTORE。")
        return
    if uploaded is None:
        st.error(f"{ICON_ERROR} 请先选择备份文件。")
        return
    data = uploaded.getvalue()
    _close_session_stores_for_restore()
    try:
        result = restore_backup(
            data, passphrase=restore_passphrase.strip() or None
        )
    except (BackupError, OSError) as exc:
        message = (
            str(exc)
            if isinstance(exc, BackupError)
            else "本机文件读写失败，请检查磁盘空间或文件占用后重试"
        )
        st.session_state["settings_restore_notice"] = (
            "error",
            f"{ICON_ERROR} 恢复失败：{sanitize_text(message)}",
        )
        _reset_session_after_restore()
        st.rerun()
    notice = f"已从备份恢复：{', '.join(result.restored)}"
    if result.removed:
        notice += f"；移除：{', '.join(result.removed)}"
    if result.pre_restore_backup is not None:
        notice += f"；恢复前自动备份：{result.pre_restore_backup}"
    st.session_state["settings_restore_notice"] = ("success", notice)
    _reset_session_after_restore()
    st.rerun()


def _close_session_stores_for_restore() -> None:
    """恢复前关闭会话内持有的数据库连接，避免文件占用导致替换失败。"""
    for key in ("repository", "_study_store"):
        handle = st.session_state.get(key)
        close = getattr(handle, "close", None)
        if callable(close):
            try:
                close()
            except Exception:  # noqa: BLE001 - 关闭失败不阻断恢复尝试
                pass


def _clear_session_data_state() -> None:
    """清理与学习数据或当前会话绑定的状态，保留页面提示与控件键。"""
    for key in SESSION_DATA_KEYS:
        st.session_state.pop(key, None)
    for key in list(st.session_state.keys()):
        if isinstance(key, str) and key.startswith(SESSION_DATA_PREFIXES):
            st.session_state.pop(key, None)


def _reset_session_after_restore() -> None:
    """恢复后清理会话缓存，下次重跑从已恢复的数据库重建状态。"""
    _clear_session_data_state()
    for key in (
        "repository",
        "settings",
        "consent",
        "provider",
        "_study_store",
        "_study_store_consent",
        "guest_settings",
        "onboarding_had_history",
        "_background_theme_cache",
        "_dynamic_background_cache",
        "_celebration_settings_cache",
        "_security_self_check_enabled",
        "_security_self_check_report",
        "_security_self_check_last_run",
        "_self_check_bg_checked",
        "_self_check_bg_started",
        "_self_check_bg_notified",
        BACKUP_PAYLOAD_KEY,
        *RESTORE_CACHE_KEYS,
    ):
        st.session_state.pop(key, None)


def _render_clear(repository: Repository, consent: Consent) -> None:
    """渲染清除确认表单；必须输入 DELETE 才执行。"""
    # 延迟导入：仅执行清除时才加载旁路库清理（其会拉入 steps 等旁路库模块）
    from ..memory.cleanup import clear_auxiliary_stores
    from ..memory.settings_repo import SQLiteSettingsStore
    from .milestones import celebrate_mistakes_cleared

    st.divider()
    st.markdown("### 清除全部学习数据")
    if _is_guest(consent):
        st.info(f"{ICON_INFO} 游客模式没有持久数据，无需清除。")
        return

    st.caption(
        "范围：收据、错题本、复习队列、每日挑战、挑战赛、掌握概率。"
        "设置与审计日志默认保留。"
    )
    with st.form("settings_clear_form"):
        confirmation = st.text_input(
            "输入 DELETE 确认", key="settings_clear_confirm"
        )
        purge_audit = st.checkbox(
            "同时删除安全审计日志", key="settings_clear_audit"
        )
        submitted = st.form_submit_button(
            "永久清除学习数据",
            key=DANGER_KEY,
            **button_kwargs(DANGER),
        )
    if not submitted:
        return
    if confirmation != "DELETE":
        st.error(f"{ICON_ERROR} 未执行：请输入 DELETE。")
        return
    store = SQLiteSettingsStore(db_path())
    try:
        counts = store.clear_learning_data(keep_audit=not purge_audit)
    finally:
        store.close()
    aux = clear_auxiliary_stores()
    counts.update(aux.counts)
    st.session_state["settings_clear_failures"] = aux.failures
    celebrate_mistakes_cleared(consent, counts.get("mistakes", 0))
    repository.record_audit("settings_clear", "ok")
    st.session_state["settings_cleared"] = sum(counts.values())
    # 清掉当前会话与草稿控件，避免刷新后又从内存写回已删除的数据
    _clear_session_data_state()
    st.rerun()


def _render_audit(repository: Repository, consent: Consent) -> None:
    """渲染只读审计日志与下载入口。"""
    st.divider()
    st.markdown("### 安全审计日志（只读）")
    with st.expander(
        "查看审计日志", expanded=False, on_change="rerun"
    ) as expander:
        if expander.open:
            from ..domain.settings import export_audit_csv, export_audit_json

            entries = repository.list_audit(limit=200)
            if not entries:
                st.caption("暂无审计记录。")
            else:
                rows = [
                    {
                        "id": entry.id,
                        "时间": entry.created_at.isoformat(),
                        "操作": sanitize_text(entry.op),
                        "结果": sanitize_text(entry.result),
                    }
                    for entry in entries
                ]
                st.dataframe(rows, hide_index=True)
                now = datetime.now(UTC)
                stamp = now.strftime("%Y%m%d-%H%M%S")
                st.download_button(
                    "下载审计 CSV",
                    data=export_audit_csv(entries),
                    file_name=f"mathcoach-audit-{stamp}.csv",
                    mime="text/csv",
                    key="settings_audit_csv",
                )
                st.download_button(
                    "下载审计 JSON",
                    data=export_audit_json(entries, now),
                    file_name=f"mathcoach-audit-{stamp}.json",
                    mime="application/json",
                    key="settings_audit_json",
                )
    st.caption("审计日志只读；展开后加载最近 200 条记录与下载入口。")


def _render_dev_panel(consent: Consent, settings: AppSettings) -> None:
    """渲染只读的开发者信息面板。"""
    st.divider()
    with st.expander("开发者信息（只读）", expanded=False):
        st.caption(
            f"存储后端：{'游客内存' if _is_guest(consent) else 'SQLite'}"
        )
        if not _is_guest(consent):
            st.caption(f"数据库路径：{db_path()}")
        st.caption(
            f"MATHCOACH_CONTENT_STRICT：{'1' if content_strict() else '0'}"
        )
        st.caption(
            "调度环境："
            f"{os.environ.get('MATHCOACH_SCHEDULER', 'fsrs')}"
        )
        st.caption(
            f"主题偏好：{settings.theme}（需重启或手动修改 "
            ".streamlit/config.toml 生效）"
        )
        st.caption("本面板只读，不提供写入口。")


def _render_grade_default_form(
    repository: Repository, consent: Consent
) -> None:
    """渲染默认年级设置表单。"""
    from .grade_page import (
        GRADE_OPTIONS,
        grade_label,
        load_default_grade,
        save_default_grade,
    )

    st.divider()
    st.markdown("### 学习入口")
    st.caption(
        "默认进入年级只影响“按年级”页的初始筛选，"
        "不隔离收据、错题本与复习队列。"
    )
    current = load_default_grade(consent)
    index = GRADE_OPTIONS.index(current) if current in GRADE_OPTIONS else 0
    with st.form("settings_grade_form"):
        selected = st.selectbox(
            "默认进入年级",
            GRADE_OPTIONS,
            index=index,
            format_func=lambda value: (
                "不指定（全部年级）"
                if value == "all"
                else grade_label(value)
            ),
            key="settings_default_grade",
        )
        saved = st.form_submit_button(
            "保存学习入口设置", **button_kwargs(PRIMARY)
        )
    if not saved:
        return
    if save_default_grade(consent, selected):
        repository.record_audit("settings_grade", "ok")
        st.session_state["settings_grade_saved"] = True
        st.rerun()
    else:
        st.error(f"{ICON_ERROR} 学习入口设置保存失败，请重试。")


def _render_appearance_form(
    repository: Repository, consent: Consent
) -> None:
    """渲染背景、动效、密度与学习卡片开关。"""
    from .knowledge_browser import (
        load_learning_cards_enabled,
        save_learning_cards_enabled,
    )
    from .motion import (
        load_dynamic_background,
        save_dynamic_background,
    )
    from .theme import (
        DENSITY_COMFORTABLE,
        DENSITY_COMPACT,
        layout_density,
        save_layout_density,
    )
    from .theme_background import (
        BACKGROUND_OPTIONS,
        load_background,
        save_background,
    )

    st.markdown("### 外观")
    st.caption(
        "背景默认关闭；仅使用常量 CSS，不加载外部图片。"
        "背景随实际生效的浅色/深色主题切换，主题变更需重启。"
    )
    current = load_background(consent)
    current_dynamic = load_dynamic_background(consent)
    current_density = layout_density(consent)
    current_cards = load_learning_cards_enabled(consent)
    labels = list(BACKGROUND_OPTIONS.values())
    keys = list(BACKGROUND_OPTIONS)
    index = keys.index(current) if current in keys else 0
    with st.form("settings_appearance_form"):
        label = st.selectbox(
            "背景",
            labels,
            index=index,
            key="settings_background",
        )
        dynamic_background = st.toggle(
            "动态背景（实验性）",
            value=current_dynamic,
            key="settings_dynamic_background",
            help="仅在仪表盘和空状态显示；默认关闭。",
        )
        compact_layout = st.toggle(
            "紧凑布局",
            value=current_density == DENSITY_COMPACT,
            key="settings_compact_layout",
            help="减少区块间距；保存后立即生效。",
        )
        show_cards = st.toggle(
            "显示学习卡片",
            value=current_cards,
            key="settings_learning_cards",
            help="关闭后隐藏答题前的学习入口与卡片内容。",
        )
        saved = st.form_submit_button(
            "保存外观设置", **button_kwargs(PRIMARY)
        )
    if not saved:
        return
    choice = keys[labels.index(label)]
    background_saved = save_background(consent, choice)
    motion_saved = save_dynamic_background(consent, dynamic_background)
    density_saved = save_layout_density(
        consent,
        DENSITY_COMPACT if compact_layout else DENSITY_COMFORTABLE,
    )
    cards_saved = save_learning_cards_enabled(consent, show_cards)
    if background_saved and motion_saved and density_saved and cards_saved:
        repository.record_audit("settings_appearance", "ok")
        st.session_state["settings_appearance_saved"] = True
        st.rerun()
    else:
        st.error(f"{ICON_ERROR} 外观设置保存失败，请重试。")


def _render_sound_form(
    repository: Repository, consent: Consent
) -> None:
    """渲染声音开关、反馈音与试听按钮。"""
    from .sound import cue_bytes, load_sound_settings, save_sound_settings

    st.markdown("### 声音")
    st.caption(
        "默认关闭；音量由浏览器原生播放器控制。"
        "首次播放需要你点击；不会在进入应用时自动播放。"
    )
    current = load_sound_settings(consent)
    with st.form("settings_sound_form"):
        enabled = st.toggle(
            "启用声音",
            value=current.enabled,
            key="settings_sound_enabled",
        )
        feedback = st.toggle(
            "答题反馈音",
            value=current.feedback_enabled,
            key="settings_feedback_enabled",
        )
        saved = st.form_submit_button(
            "保存声音设置", **button_kwargs(PRIMARY)
        )
    if saved:
        if save_sound_settings(
            consent,
            enabled=enabled,
            feedback_enabled=feedback,
        ):
            repository.record_audit("settings_sound", "ok")
            st.session_state["settings_sound_saved"] = True
            st.rerun()
        else:
            st.error(f"{ICON_ERROR} 声音设置保存失败，请重试。")
    st.caption("试听使用原生播放器；浏览器可能拦截自动播放。")
    if st.button("试听正确音", key="sound_preview_correct"):
        if not current.enabled:
            st.info("请先启用声音并保存。")
        else:
            st.audio(
                cue_bytes("correct"),
                format="audio/mpeg",
                autoplay=True,
            )
    if st.button("试听点击音", key="sound_preview_click"):
        if not current.enabled:
            st.info("请先启用声音并保存。")
        else:
            st.audio(
                cue_bytes("click"),
                format="audio/mpeg",
                autoplay=True,
            )


def _render_about() -> None:
    """渲染第三方资源说明与免责声明。"""
    with st.expander("关于 / 致谢", expanded=False):
        st.markdown("**第三方资源**")
        st.markdown(RESOURCE_NOTICE)
        st.caption(
            "完整清单见仓库根目录 THIRD_PARTY_NOTICES.md；"
            "核实人：待人工复核。"
        )
        st.markdown(DISCLAIMER_TEXT)


def _render_motion_form(
    repository: Repository, consent: Consent
) -> None:
    """渲染庆祝动效与减少动效开关。"""
    from .motion import (
        load_celebration_settings,
        save_celebration_settings,
    )

    st.markdown("### 动效")
    st.caption(
        "庆祝动效默认开启；减少动效优先；动态背景默认关闭。"
        "浏览器 prefers-reduced-motion 也会禁用动画。"
    )
    current = load_celebration_settings(consent)
    with st.form("settings_motion_form"):
        celebrations = st.toggle(
            "庆祝动效",
            value=current.enabled,
            key="settings_celebrations",
        )
        reduce_motion = st.toggle(
            "减少动效",
            value=current.reduce_motion,
            key="settings_reduce_motion",
        )
        saved = st.form_submit_button(
            "保存动效设置", **button_kwargs(PRIMARY)
        )
    if saved:
        if save_celebration_settings(
            consent,
            enabled=celebrations,
            reduce_motion=reduce_motion,
        ):
            repository.record_audit("settings_motion", "ok")
            st.session_state["settings_motion_saved"] = True
            st.rerun()
        else:
            st.error(f"{ICON_ERROR} 动效设置保存失败，请重试。")


def _render_review_ratio_form(
    repository: Repository, consent: Consent, settings: AppSettings
) -> None:
    """渲染新卡占比设置；保存后重建设置。"""
    st.markdown("### 复习配比")
    st.caption("先修缺口 1 + 错题变式 1 固定；其余题位按新卡占比分配。")
    with st.form("settings_review_ratio_form"):
        ratio = st.slider(
            "新卡占比（%）",
            min_value=0,
            max_value=100,
            value=settings.new_review_ratio,
            step=5,
            key="settings_new_review_ratio",
            help=(
                "新卡占比越高，复习包中新卡越多；"
                "先修缺口 1 与错题变式 1 固定，其余题位按比例分配。"
                "0% 即保持到期 3 + 新卡 0 的 1+3+1 结构。"
            ),
        )
        st.caption("范围 0–100，步长 5；0% 保持 1+3+1。")
        saved = st.form_submit_button(
            "保存复习配比", **button_kwargs(PRIMARY)
        )
    if saved:
        new_settings = replace(settings, new_review_ratio=int(ratio))
        _save_settings(consent, new_settings)
        repository.record_audit("settings_review_ratio", "ok")
        st.session_state["settings_ratio_saved"] = True
        st.rerun()


def render_settings_page(
    repository: Repository, consent: Consent, provider: Provider
) -> None:
    """渲染设置 Tab：状态、基础设置、导出与数据清除。"""
    from ..llm import OfflineProvider
    from .focus_audio import render_focus_audio
    from .local_models import render_local_models_section
    from .optimization import render_optimization_section
    from .security_self_check import render_security_self_check_section

    st.subheader("设置")
    _render_notices()
    if _is_guest(consent):
        st.warning("游客模式：设置与学习数据仅保存在当前会话，关闭后不保留。")
        st.caption("存储：游客内存（进程结束即丢弃）")
    else:
        st.caption(f"存储：本地 SQLite · {db_path()}")

    settings = current_settings(consent)
    offline = isinstance(provider, OfflineProvider) or getattr(
        provider, "degraded", False
    )
    if offline:
        st.info(f"{ICON_INFO} 当前模式：离线模板")
    else:
        st.success(f"{ICON_CHECK} 当前模式：AI")

    _render_ai_config(repository, consent, settings)
    _render_analysis_ai_config(repository)

    st.markdown("### 基础设置")
    current_scheduler = next(
        label
        for label, value in SCHEDULER_LABELS.items()
        if value == settings.scheduler
    )
    current_font = next(
        label
        for label, value in FONT_SIZE_LABELS.items()
        if value == settings.font_size
    )
    current_theme = next(
        label
        for label, value in THEME_LABELS.items()
        if value == settings.theme
    )
    with st.form("settings_general_form"):
        ai_enabled = st.toggle(
            "启用 AI 模式",
            value=settings.ai_enabled,
            key="settings_ai_enabled",
        )
        analysis_online_enabled = st.toggle(
            "启用在线学情分析",
            value=settings.analysis_online_enabled,
            key="settings_analysis_online_enabled",
        )
        st.caption(
            "仅发送统计摘要，不发送原始作答；需单独配置分析 API Key。"
        )
        daily_limit = st.number_input(
            "每日复习上限（0 = 不限制）",
            min_value=0,
            max_value=999,
            value=settings.daily_review_limit,
            step=1,
            key="settings_daily_limit",
        )
        scheduler_label = st.radio(
            "调度算法",
            list(SCHEDULER_LABELS),
            index=list(SCHEDULER_LABELS).index(current_scheduler),
            horizontal=True,
            key="settings_scheduler",
        )
        st.caption("仅影响后续复习调度，不改写历史收据。")
        font_label = st.select_slider(
            "界面字号",
            options=list(FONT_SIZE_LABELS),
            value=current_font,
            key="settings_font_size",
        )
        theme_label = st.selectbox(
            "主题",
            list(THEME_LABELS),
            index=list(THEME_LABELS).index(current_theme),
            key="settings_theme",
        )
        st.caption(
            "主题需重启应用或手动修改 .streamlit/config.toml 生效；"
            "此选项只记录偏好，不做即时切换。"
        )
        reminder_enabled = st.toggle(
            "复习提醒",
            value=settings.reminder_enabled,
            key="settings_reminder_enabled",
        )
        reminder_time = st.time_input(
            "提醒时间",
            value=dt_time.fromisoformat(settings.reminder_time),
            key="settings_reminder_time",
        )
        st.caption("提醒仅在应用打开时生效，不发送系统通知。")
        with st.expander("高级参数（默认锁定）"):
            from ..domain.fsrs import DEFAULT_PARAMS

            st.caption(
                f"FSRS 目标记忆率：{DEFAULT_PARAMS.desired_retention}"
            )
            st.caption(f"最大复习间隔：{DEFAULT_PARAMS.max_interval_days} 天")
            st.caption("高级参数使用内置默认值，当前不可编辑。")
        saved = st.form_submit_button(
            "保存设置", **button_kwargs(PRIMARY)
        )
    if saved:
        new_settings = AppSettings(
            ai_enabled=ai_enabled,
            analysis_online_enabled=analysis_online_enabled,
            daily_review_limit=int(daily_limit),
            new_review_ratio=settings.new_review_ratio,
            scheduler=SCHEDULER_LABELS[scheduler_label],
            font_size=FONT_SIZE_LABELS[font_label],
            theme=THEME_LABELS[theme_label],
            reminder_enabled=reminder_enabled,
            reminder_time=reminder_time.strftime("%H:%M"),
        )
        scheduler_changed = new_settings.scheduler != settings.scheduler
        _save_settings(consent, new_settings)
        repository.record_audit("settings_save", "ok")
        if scheduler_changed:
            repository.record_audit("settings_scheduler", "ok")
        st.session_state["settings_saved"] = True
        st.rerun()

    if offline and settings.ai_enabled:
        st.warning(
            "已启用 AI 模式，但当前未检测到可用 API Key；"
            "请在 AI 配置中填写密钥，或关闭 AI 模式。"
        )
    elif offline:
        st.caption("未配置 API Key 时使用离线模板，判分逻辑不变。")

    _render_grade_default_form(repository, consent)
    _render_appearance_form(repository, consent)
    _render_sound_form(repository, consent)
    _render_motion_form(repository, consent)
    render_focus_audio(repository, consent)
    render_optimization_section(repository, consent)
    render_local_models_section(repository, consent)
    _render_review_ratio_form(repository, consent, settings)
    _render_export(repository, consent)
    _render_backup_section(repository, consent)
    render_security_self_check_section(consent, repository=repository)
    _render_clear(repository, consent)
    _render_audit(repository, consent)
    _render_dev_panel(consent, settings)
    _render_about()
