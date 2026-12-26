"""设置页“后台风险自检”区块：开关、手动自检、通知卡片与固定免责声明。

边界：
- 只展示本应用安全自检结果，不调用系统级杀毒或全盘扫描能力；
- 开关保存后立即影响后台调度；游客模式只写会话状态；
- 结果与文件信息只保存在本机设置表或会话状态。
"""
from __future__ import annotations

from pathlib import Path

import streamlit as st

from ..domain.models import Consent
from ..security.self_check import (
    DISCLAIMER_TEXT,
    LOCAL_STORAGE_NOTICE,
    REFERENCE_SUFFIX,
    RISK_LEVEL_HIGH,
    RISK_LEVEL_LOW,
    RISK_LEVEL_MEDIUM,
    ScanReport,
    SelfCheckTargets,
    format_finished_for_display,
    load_last_report,
    load_self_check_enabled,
    notification_body,
    record_manual_self_check,
    risk_level_label,
    save_self_check_enabled,
)
from .components import (
    PRIMARY,
    SKELETON_INLINE,
    button_kwargs,
    loading_skeleton,
)
from .icons import ICON_INFO, ICON_PLAY
from .layout import kpi_row

SELF_CHECK_CSS: str = """
<style>
.mc-selfcheck-disclaimer {
  position: fixed;
  right: 16px;
  bottom: 16px;
  z-index: 9999;
  max-width: 340px;
  padding: 10px 12px;
  border: 1px solid rgba(38, 39, 48, 0.18);
  border-radius: 10px;
  background: rgba(255, 255, 255, 0.97);
  color: #334155;
  font-size: 12px;
  line-height: 1.55;
  box-shadow: 0 8px 24px rgba(15, 23, 42, 0.12);
}
@media (max-width: 768px) {
  .mc-selfcheck-disclaimer {
    left: 12px;
    right: 12px;
    bottom: 12px;
    max-width: none;
  }
}
</style>
"""


def _render_disclaimer_corner() -> None:
    """在通知界面固定角落展示完整免责声明。"""
    st.markdown(
        '<div class="mc-selfcheck-disclaimer" role="note" '
        'aria-label="免责声明">'
        f"{DISCLAIMER_TEXT}</div>",
        unsafe_allow_html=True,
    )


def render_notification(report: ScanReport) -> None:
    """渲染扫描完成通知、风险等级统计与固定免责声明。"""
    st.markdown(SELF_CHECK_CSS, unsafe_allow_html=True)
    st.markdown("**扫描结果通知**")
    counts = report.risk_counts
    kpi_row(
        [
            ("检查文件总数", str(report.checked_files)),
            ("风险项数量", str(report.risk_count)),
            ("高风险", str(counts[RISK_LEVEL_HIGH])),
            ("中风险", str(counts[RISK_LEVEL_MEDIUM])),
            ("低风险", str(counts[RISK_LEVEL_LOW])),
        ]
    )
    trigger_label = (
        "后台自检" if report.trigger == "background" else "手动自检"
    )
    st.caption(
        f"触发方式：{trigger_label} · 完成时间："
        f"{format_finished_for_display(report.finished_at)} · "
        f"耗时 {report.duration_ms} ms · 平台：{report.platform}"
    )
    if report.risk_items:
        st.markdown("**风险项明细**")
        for item in report.risk_items:
            st.markdown(
                f"- **[{risk_level_label(item.level)}] {item.title}**"
            )
            st.caption(f"位置：{item.path or '（无路径）'}")
            if item.detail:
                st.caption(f"说明：{item.detail}")
            if item.suggestion:
                st.caption(f"建议：{item.suggestion}")
    else:
        st.caption("本次未发现本应用范围内的风险项。")
    st.caption(f"本地存储说明：{LOCAL_STORAGE_NOTICE}")
    st.info(notification_body(report))
    _render_disclaimer_corner()


def render_security_self_check_section(
    consent: Consent,
    *,
    repository: object | None = None,
    path: Path | None = None,
    targets: SelfCheckTargets | None = None,
) -> None:
    """渲染设置页“后台风险自检”区块。"""
    st.divider()
    st.markdown("### 后台风险自检（仅本应用）")
    st.caption(
        "仅检查 MathCoach 自有数据目录、SQLite 数据库、备份归档与本地密钥文件，"
        "不遍历其他应用或系统文件，不包含病毒库或杀毒引擎；用于发现权限过宽、"
        "符号链接、损坏数据库或备份、异常可执行扩展名等本应用范围内的风险。"
    )
    st.caption(f"隐私说明：{LOCAL_STORAGE_NOTICE}")
    guest = not (consent.memory or consent.mistake_book)
    if guest:
        st.caption(
            "游客模式：开关与最近报告仅保存在当前会话，不启动后台自动扫描；"
            "仍可手动执行本应用自检。"
        )
    enabled = load_self_check_enabled(consent, path)
    new_enabled = st.toggle(
        "开启后台风险自检（低优先级，仅本应用文件）",
        value=enabled,
        key="security_self_check_toggle",
        help="关闭后不再自动执行任何后台自检任务；手动自检可按需触发。",
    )
    if new_enabled != enabled:
        if save_self_check_enabled(consent, new_enabled, path):
            if new_enabled:
                st.session_state.pop("_self_check_bg_checked", None)
                st.session_state.pop("_self_check_bg_started", None)
                st.session_state.pop("_self_check_bg_notified", None)
                st.success("已开启后台风险自检，将按 24 小时间隔在后台检查。")
            else:
                st.session_state["_self_check_bg_checked"] = True
                st.success("已关闭后台风险自检，后续不再自动执行后台扫描。")
            record_audit = getattr(repository, "record_audit", None)
            if callable(record_audit):
                try:
                    record_audit("security_self_check_toggle", "ok")
                except Exception:
                    pass
        else:
            st.warning("开关保存失败，当前设置未生效。")
    st.caption(
        "后台自检仅在应用运行期间以守护线程低优先级执行，每 24 小时最多一次，"
        "不阻塞界面，不弹窗打扰；关闭后不再自动执行。"
    )
    if st.button(
        "立即执行本应用自检",
        key="security_self_check_run",
        icon=ICON_PLAY,
        **button_kwargs(PRIMARY),
    ):
        with loading_skeleton(SKELETON_INLINE):
            try:
                report = record_manual_self_check(
                    consent,
                    path=path,
                    targets=targets,
                )
            except Exception as exc:
                st.error(f"自检失败：{type(exc).__name__}")
            else:
                record_audit = getattr(repository, "record_audit", None)
                if callable(record_audit):
                    try:
                        record_audit("security_self_check", "ok")
                    except Exception:
                        pass
                st.rerun()
    report = load_last_report(consent, path)
    if report is not None:
        render_notification(report)
        return
    st.caption(
        f"{ICON_INFO} 尚未执行自检；点击“立即执行本应用自检”"
        "检查本应用本地文件。"
    )
    st.caption(
        f"通知正文末尾将固定标注“{REFERENCE_SUFFIX}”，"
        "结果仅保存在本机。"
    )
