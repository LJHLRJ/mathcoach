"""运行优化（后台）设置区块与首次启动一次性询问。"""
from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

import streamlit as st

from ..domain.models import Consent
from ..memory.repository import Repository
from .components import PRIMARY, SECONDARY, button_kwargs

if TYPE_CHECKING:
    from ..optimization.audit import AuditLog

_NOTICE_KEY = "optimizer_ui_notice"
_LAST_RUN_KEY = "optimizer_last_run"
_EXPERIENCE_KEYS = (
    "dynamic_background_enabled",
    "celebrations_enabled",
    "reduce_motion",
    "background_theme",
)


def _action_title(action_id: str) -> str:
    """把动作 id 转为标题；未知 id 原样返回。"""
    from ..optimization.models import ACTION_SPECS, ActionId

    try:
        return ACTION_SPECS[ActionId(action_id)].title
    except ValueError:
        return action_id


def _sync_experience_session_state() -> None:
    """优化或回滚后同步当前会话中的体验设置缓存。"""
    from ..optimization.experience import current_experience_values

    try:
        values = current_experience_values()
    except Exception:
        values = {}
    for key in _EXPERIENCE_KEYS:
        if key in values:
            st.session_state[key] = values[key]
    for key in (
        "_dynamic_background_cache",
        "_celebration_settings_cache",
        "_background_theme_cache",
    ):
        st.session_state.pop(key, None)


def _record_ui_audit(
    audit: AuditLog,
    *,
    run_id: str,
    trigger: str,
    action_id: str,
    phase: str,
    authorized: bool,
    detail: str,
    params: dict[str, Any] | None = None,
    result: str = "success",
) -> None:
    """界面侧事件写入优化审计日志；失败不阻断界面。"""
    try:
        audit.append(
            run_id=run_id,
            trigger=trigger,
            action_id=action_id,
            phase=phase,
            authorized=authorized,
            detail=detail,
            params=params or {},
            result=result,
        )
    except Exception:
        pass


def render_optimizer_first_run_prompt(repository: Repository) -> None:
    """首次启动时询问一次是否启用本机优化；回答后不再出现。"""
    from ..optimization.models import (
        ACTION_ORDER,
        ACTION_SPECS,
        ActionId,
        OptimizationSettings,
    )
    from ..optimization.settings import (
        load_optimization_settings,
        save_optimization_settings,
    )

    settings = load_optimization_settings()
    if settings.first_prompt_done:
        return
    with st.container(border=True):
        st.markdown("### 是否启用本机后台优化？")
        st.caption(
            "MathCoach 可在本机执行轻量优化：仅操作自身 SQLite 与设置，"
            "不删除用户文件、不访问其他应用数据、不联网、不收集隐私；"
            "执行前会展示范围与预期效果，并支持一键回滚。"
            "独立系统后台服务需稍后在设置页单独确认安装。"
        )
        with st.expander("查看可授权的优化动作"):
            for action in ACTION_ORDER:
                spec = ACTION_SPECS[action]
                st.markdown(
                    f"- **{spec.title}**：{spec.scope}。"
                    f"预期：{spec.expected_effect}。可逆性：{spec.reversible}"
                )
        columns = st.columns(3)
        chosen: tuple[str, bool, frozenset[ActionId], str] | None = None
        with columns[0]:
            if st.button(
                "启用推荐策略",
                key="opt_first_enable",
                **button_kwargs(PRIMARY),
            ):
                chosen = (
                    "full",
                    True,
                    frozenset(ACTION_ORDER),
                    "启用推荐策略",
                )
        with columns[1]:
            if st.button(
                "仅启用只读诊断",
                key="opt_first_diag",
                **button_kwargs(SECONDARY),
            ):
                chosen = ("diagnose", True, frozenset(), "仅启用只读诊断")
        with columns[2]:
            if st.button(
                "暂不启用",
                key="opt_first_skip",
                **button_kwargs(SECONDARY),
            ):
                chosen = ("off", False, frozenset(), "暂不启用")
        if chosen is not None:
            from ..optimization.audit import AuditLog

            decision, enabled, actions, label = chosen
            updated = OptimizationSettings(
                first_prompt_done=True,
                enabled=enabled,
                actions=actions,
                strategy=settings.strategy,
            )
            if save_optimization_settings(updated):
                audit = AuditLog()
                _record_ui_audit(
                    audit,
                    run_id=f"first-run-{int(time.time())}",
                    trigger="first_run",
                    action_id="consent",
                    phase="first_run",
                    authorized=enabled,
                    detail=f"首次启动询问：{label}",
                    params={
                        "decision": decision,
                        "actions": sorted(action.value for action in actions),
                    },
                )
                try:
                    repository.record_audit("optimizer_consent", decision)
                except Exception:
                    pass
                st.session_state[_NOTICE_KEY] = ("info", f"已保存选择：{label}")
                st.rerun()
            else:
                st.warning("保存优化授权失败，请检查本机数据目录是否可写。")


def render_optimization_section(
    repository: Repository,
    consent: Consent,
) -> None:
    """渲染设置页“运行优化（后台）”区块。"""
    from ..optimization import platform_service
    from ..optimization.audit import AuditLog
    from ..optimization.audit import export_csv as export_optimization_csv
    from ..optimization.audit import export_json as export_optimization_json
    from ..optimization.engine import run_actions
    from ..optimization.models import (
        ACTION_ORDER,
        ACTION_SPECS,
        ActionId,
        OptimizationSettings,
        StrategyParams,
        normalize_action_ids,
    )
    from ..optimization.preview import build_previews
    from ..optimization.rollback import pending_runs, rollback_pending
    from ..optimization.settings import (
        load_optimization_settings,
        save_optimization_settings,
    )
    from ..optimization.strategy import authorized_actions, current_utc

    _ = consent
    st.markdown("### 运行优化（后台）")
    notice = st.session_state.pop(_NOTICE_KEY, None)
    if notice:
        kind, text = notice
        getattr(st, kind)(text)

    settings = load_optimization_settings()
    audit = AuditLog()
    try:
        status = platform_service.service_status()
    except Exception:
        status = None

    st.caption(
        "边界：只操作 MathCoach 自有数据目录与设置，不删除用户文件、"
        "不访问其他应用数据、不联网、不收集隐私；系统后台服务仅在下方勾选确认后安装。"
    )
    action_label = "、".join(
        ACTION_SPECS[action].title for action in authorized_actions(settings)
    )
    st.caption(
        f"授权状态：{'已启用' if settings.enabled else '未启用'}；"
        f"已授权动作：{action_label or '无（仅只读诊断）'}；"
        f"首次询问：{'已完成' if settings.first_prompt_done else '未完成'}"
    )
    if status is not None:
        st.caption(f"后台服务：{status.detail}（后端：{status.backend}）")

    with st.form("optimizer_settings_form"):
        enabled = st.toggle(
            "启用本机优化",
            value=settings.enabled,
            key="opt_enabled",
        )
        st.caption("关闭后不会执行任何优化动作；已安装的后台服务也会在下次运行时跳过。")
        selected_actions: list[ActionId] = []
        for action in ACTION_ORDER:
            spec = ACTION_SPECS[action]
            checked = st.checkbox(
                spec.title,
                value=action in settings.actions,
                key=f"opt_action_{action.value}",
            )
            if checked:
                selected_actions.append(action)
            st.caption(
                f"范围：{spec.scope}。预期：{spec.expected_effect}。可逆性：{spec.reversible}"
            )
        st.markdown("**策略参数**")
        left, right = st.columns(2)
        with left:
            interval = st.number_input(
                "后台运行间隔（分钟）",
                min_value=15,
                max_value=720,
                value=settings.strategy.interval_minutes,
                step=5,
                key="opt_interval",
            )
            min_hours = st.number_input(
                "自库维护最小间隔（小时）",
                min_value=1,
                max_value=720,
                value=settings.strategy.maintenance_min_interval_hours,
                step=1,
                key="opt_min_hours",
            )
            wal_mb = st.number_input(
                "WAL 截断阈值（MB）",
                min_value=1,
                max_value=1024,
                value=settings.strategy.wal_checkpoint_threshold_mb,
                step=1,
                key="opt_wal_mb",
            )
        with right:
            vacuum_mb = st.number_input(
                "VACUUM 最小回收空间（MB）",
                min_value=0,
                max_value=4096,
                value=settings.strategy.vacuum_min_reclaim_mb,
                step=1,
                key="opt_vacuum_mb",
            )
            cache_max = st.number_input(
                "判题缓存上限（条）",
                min_value=64,
                max_value=4096,
                value=settings.strategy.verdict_cache_max,
                step=64,
                key="opt_cache_max",
            )
            warm = st.toggle(
                "启动时预热符号验证 worker",
                value=settings.strategy.warm_symbolic_on_startup,
                key="opt_warm",
            )
            heal = st.toggle(
                "启动时自动执行轻量自愈",
                value=settings.strategy.auto_heal,
                key="opt_heal",
            )
        saved = st.form_submit_button("保存优化设置", **button_kwargs(PRIMARY))
    if saved:
        updated = OptimizationSettings(
            first_prompt_done=True,
            enabled=bool(enabled),
            actions=normalize_action_ids(selected_actions),
            strategy=StrategyParams(
                interval_minutes=int(interval),
                maintenance_min_interval_hours=int(min_hours),
                wal_checkpoint_threshold_mb=int(wal_mb),
                vacuum_min_reclaim_mb=int(vacuum_mb),
                verdict_cache_max=int(cache_max),
                warm_symbolic_on_startup=bool(warm),
                auto_heal=bool(heal),
            ),
        )
        if save_optimization_settings(updated):
            repository.record_audit("optimizer_settings", "ok")
            _record_ui_audit(
                audit,
                run_id=f"settings-{int(time.time())}",
                trigger="manual",
                action_id="settings",
                phase="execute",
                authorized=updated.enabled,
                detail="更新优化授权与策略",
                params={
                    "enabled": updated.enabled,
                    "actions": sorted(action.value for action in updated.actions),
                    "strategy": updated.strategy.to_mapping(),
                },
            )
            st.session_state[_NOTICE_KEY] = ("success", "优化设置已保存。")
            st.rerun()
        else:
            st.error("保存优化设置失败，请检查本机数据目录是否可写。")

    previews = build_previews(settings)
    st.markdown("#### 优化计划与预期效果（执行前告知）")
    with st.expander("查看范围、预期效果与当前估算"):
        for preview in previews:
            flag = "已授权" if preview.authorized else "未授权"
            st.markdown(
                f"**{preview.title}**（{flag}）  \n"
                f"范围：{preview.scope}  \n"
                f"预期效果：{preview.expected_effect}  \n"
                f"可逆性：{preview.reversible}  \n"
                f"当前估算：{preview.estimated}"
            )

    last_run = st.session_state.get(_LAST_RUN_KEY)
    if last_run:
        st.markdown("#### 最近一次执行结果")
        for line in last_run:
            st.markdown(f"- {line}")

    st.markdown("#### 立即执行")
    st.caption("执行前请确认上方优化范围与预期效果；执行过程会写入本机优化审计日志。")
    confirm_execute = st.checkbox(
        "我已知晓上述优化范围与预期效果，确认立即执行已授权动作",
        key="opt_confirm_execute",
    )
    if st.button(
        "执行已授权优化",
        key="opt_run_now",
        disabled=not confirm_execute,
        **button_kwargs(PRIMARY),
    ):
        if not confirm_execute:
            st.warning("请先勾选确认。")
        else:
            with st.spinner("正在执行优化…"):
                summary = run_actions(
                    trigger="manual",
                    actions=None,
                    confirmed=True,
                    settings=settings,
                    audit=audit,
                    force=True,
                )
            _sync_experience_session_state()
            if not summary.results:
                st.session_state[_LAST_RUN_KEY] = []
            else:
                st.session_state[_LAST_RUN_KEY] = [
                    f"{_action_title(result.action_id)}：{result.status} - {result.detail}"
                    for result in summary.results
                ]
            try:
                repository.record_audit(
                    "optimizer_run", "ok" if summary.ok else "error"
                )
            except Exception:
                pass
            st.rerun()

    st.markdown("#### 一键回滚")
    pending = pending_runs()
    if pending:
        st.caption(f"存在 {len(pending)} 次未回滚的优化改动，可恢复到优化前取值。")
    else:
        st.caption("当前没有待回滚的优化改动。")
    if st.button(
        "一键回滚优化改动",
        key="opt_rollback",
        disabled=not pending,
        **button_kwargs(SECONDARY),
    ):
        result = rollback_pending(audit=audit, trigger="manual")
        if result.status == "success":
            _sync_experience_session_state()
            try:
                repository.record_audit("optimizer_rollback", "ok")
            except Exception:
                pass
            st.session_state[_NOTICE_KEY] = ("success", result.detail)
            st.rerun()
        elif result.status == "failed":
            try:
                repository.record_audit("optimizer_rollback", "error")
            except Exception:
                pass
            st.error(result.detail)
        else:
            st.info(result.detail)

    st.markdown("#### 后台服务（用户级，可选）")
    if status is None or not status.supported:
        detail = status.detail if status is not None else "无法查询后台服务状态"
        st.info(detail)
    else:
        st.caption(
            "仅在勾选确认后才会注册当前用户级任务/定时器；不需要管理员权限，"
            "不写入系统级配置，卸载不会删除学习数据、优化日志或备份。"
        )
        if not status.installed:
            try:
                plan = platform_service.build_install_plan(
                    settings.strategy.interval_minutes
                )
            except platform_service.ServiceUnavailableError as exc:
                plan = None
                st.warning(str(exc))
            if plan is not None:
                with st.expander("查看安装变更清单（确认前不会执行）"):
                    st.text(plan.summary())
                service_confirm = st.checkbox(
                    "我确认上述系统变更（仅当前用户级，无管理员权限）",
                    key="opt_service_confirm",
                )
                if st.button(
                    "安装后台服务",
                    key="opt_service_install",
                    disabled=not service_confirm,
                    **button_kwargs(SECONDARY),
                ):
                    if not service_confirm:
                        st.warning("请先勾选确认。")
                    else:
                        ok, text = platform_service.install_service(
                            settings.strategy.interval_minutes,
                            confirmed=True,
                            audit=audit,
                            trigger="manual",
                        )
                        try:
                            repository.record_audit(
                                "optimizer_service_install", "ok" if ok else "error"
                            )
                        except Exception:
                            pass
                        if ok:
                            st.session_state[_NOTICE_KEY] = (
                                "success",
                                "后台服务已安装。",
                            )
                            st.rerun()
                        else:
                            st.error(f"安装失败：{text}")
        else:
            try:
                remove_plan = platform_service.build_remove_plan()
            except platform_service.ServiceUnavailableError:
                remove_plan = None
            if remove_plan is not None:
                with st.expander("查看移除变更清单（确认前不会执行）"):
                    st.text(remove_plan.summary())
            service_confirm = st.checkbox(
                "我确认移除后台服务（不会删除学习数据、优化日志或备份）",
                key="opt_service_remove_confirm",
            )
            if st.button(
                "移除后台服务",
                key="opt_service_remove",
                disabled=not service_confirm,
                **button_kwargs(SECONDARY),
            ):
                if not service_confirm:
                    st.warning("请先勾选确认。")
                else:
                    ok, text = platform_service.remove_service(
                        confirmed=True,
                        audit=audit,
                        trigger="manual",
                    )
                    try:
                        repository.record_audit(
                            "optimizer_service_remove", "ok" if ok else "error"
                        )
                    except Exception:
                        pass
                    if ok:
                        st.session_state[_NOTICE_KEY] = (
                            "success",
                            "后台服务已移除。",
                        )
                        st.rerun()
                    else:
                        st.error(f"移除失败：{text}")

    with st.expander("优化审计日志（本机）"):
        ok, count, message = audit.verify_chain()
        st.caption(
            f"共 {count} 条记录；哈希链校验：{'通过' if ok else '失败'}（{message}）"
        )
        records = audit.recent(10)
        if not records:
            st.caption("暂无优化审计记录。")
        else:
            for record in records:
                st.markdown(
                    f"- `{record.get('ts', '')}` · {record.get('trigger', '')} · "
                    f"{record.get('action_id', '')} · {record.get('phase', '')} · "
                    f"{record.get('result', '')} · {record.get('detail', '')}"
                )
            now = current_utc()
            st.download_button(
                "下载优化审计 JSON",
                data=export_optimization_json(records, now),
                file_name="mathcoach-optimizer-audit.json",
                mime="application/json",
                key="opt_audit_json",
            )
            st.download_button(
                "下载优化审计 CSV",
                data=export_optimization_csv(records),
                file_name="mathcoach-optimizer-audit.csv",
                mime="text/csv",
                key="opt_audit_csv",
            )
