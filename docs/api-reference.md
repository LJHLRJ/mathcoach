# MathCoach 接口开发文档

本文档面向二次开发与集成人员，说明模块分层、核心协议、扩展点、数据契约与测试约定。确定性判定、安全层与调度核心是系统边界：外部模型只输出受校验的措辞，不得改变判分、BKT、FSRS 与写操作红线。

## 1. 模块分层

| 层 | 模块 | 说明 |
|---|---|---|
| 装配层 | `app.py`、`mathcoach/ui/*` | Streamlit 页面装配、侧栏导航、设置页与各模式页面 |
| 领域层 | `mathcoach/domain/*` | 纯数据模型、判题、诊断、收据、BKT、FSRS、先修、叙事、复习包组合 |
| 状态机 | `mathcoach/session/*` | 答题会话阶段推进、每日挑战/挑战赛状态与快照 |
| 记忆层 | `mathcoach/memory/*` | `Repository` 协议、内存/SQLite 实现、调度、周报、仪表盘、复习包 |
| 内容层 | `mathcoach/content/*`、`content/` | YAML 卡片加载与严格校验 |
| 验证与安全 | `mathcoach/verify/*`、`mathcoach/safety/*`、`mathcoach/security/*` | AST 白名单、符号验证门、注入守卫、写操作红线、密钥加固、本应用自检 |
| 教学与练习 | `mathcoach/tutor/*`、`steps/*`、`mastery/*`、`recall/*`、`planner/*`、`worksheet/*`、`report/*`、`analytics/*` | KC 目录、追问、分步判定、影子掌握度、召回、练习册、报告与归因 |
| AI 增强 | `mathcoach/llm/*`、`mathcoach/ai_practice/*`、`mathcoach/llm_budget.py` | Provider 装配、出题/批改/提示/答疑、统一时间预算调用 |
| 学习与考试 | `mathcoach/learning/*`、`mathcoach/study/*`、`mathcoach/exam/*` | 先学后做门禁、学习行为存储、模拟考试 |
| 运维能力 | `mathcoach/optimization/*`、`mathcoach/backup/*`、`mathcoach/local_models/*` | 运行优化与审计、备份恢复、离线本地模型管理 |

## 2. Repository 协议

`mathcoach/memory/repository.py::Repository` 是学习数据的最小契约，包含：

- 授权与收据：`save_consent`、`load_consent`、`save_receipt`、`update_receipt_restatement`、`list_receipts`、`list_receipts_for_card`。
- 错题与复习：`save_mistake`、`find_mistake`、`update_mistake_error_type`、`list_mistakes`、`record_review`、`list_review_items`、`list_due_mistakes`。
- 聚合查询：`card_practice_counts`、`practice_counts_by_card`、`receipt_totals`、`receipt_card_ids`、`count_due_review_items`。
- 掌握度：`get_mastery`、`mastery_map`、`list_mastery_history`、`set_mastery`、`record_mastery`。
- 其他：`record_audit`、`list_audit`、每日挑战/挑战赛结果、会话快照、`close`。

兼容助手（`*_for`）用于旧实现或测试替身回退：

```python
from mathcoach.memory.repository import (
    count_due_review_items_for,
    mastery_map_for,
    practice_counts_by_card_for,
    receipt_card_ids_for,
    receipt_totals_for,
)
```

新增实现至少应提供全量 `list_receipts`、`list_mistakes`、`list_review_items`、`list_mastery_history`，其余定向方法缺失时由助手回退。

## 3. LLM Provider 与统一预算

- Provider 协议位于 `mathcoach/llm/base.py`：`render(task)`、`parse_freeform(text, exercise)`，可选 `complete(system_prompt, user_prompt)`。
- `build_provider()` 按环境装配：显式本地模型接入 → OpenAI 兼容 → 离线模板；异常时由 `FallbackProvider` 降级并标记 `degraded`。
- 所有增强型 `complete` 调用统一走 `mathcoach/llm_budget.py`：

```python
from mathcoach.llm_budget import call_complete_with_budget

result = call_complete_with_budget(provider, system_prompt, user_prompt)
# result.text: 非空文本或 None；result.timed_out / result.error 标明降级原因
```

- 默认预算 `DEFAULT_LLM_BUDGET_S = 1.5` 秒；在途线程上限 `MAX_INFLIGHT_CALLS = 8`，超过时立即返回 `busy`，防止超时遗留线程累积。
- 追问问法（`tutor/dialog/wording.py`）、报告叙事（`report/narrative.py`）、归因叙事（`analytics/narrative.py`）均通过该函数调用并保持 `llm_unavailable` / 模板回退语义。

## 4. 离线本地模型扩展接口

### 4.1 后端协议

`mathcoach/local_models/runtime.py` 定义标准化后端：实现 `invoke(context, request) -> LocalModelResponse`，覆盖 `chat`、`vision`、`image`、`video`、`transcribe`、`speech`、`embed` 能力。

- 注册方式：`register_backend(adapter_id, factory, replace=False)`，或通过 `importlib.metadata` 入口点组 `mathcoach.local_models.backends` 注册。
- 内置适配器：`openai_http`（OpenAI 兼容本地服务）、`cli`（命令模板占位符）、`python`（模块路径 + 可调用对象）。
- 上下文 `BackendContext` 提供 `version`、`model_dir`、`installed`、`config`；请求 `LocalModelRequest(capability, payload)`；响应 `LocalModelResponse.success/failure`。

### 4.2 下载器协议

实现 `download(version, destination, progress, cancel) -> tuple[str, ...]` 即可替换下载实现。内置 `HttpDownloader` 支持 `http/https/file` 与 Hugging Face 仓库树解析（`hf_repo`、`hf_revision`、`include_patterns`），逐文件校验大小与 SHA-256。

### 4.3 扩展模型目录

通过 `MATHCOACH_LOCAL_MODELS_CATALOG`（`os.pathsep` 分隔）或模型目录下 `catalog.yaml` / `catalog.json` 追加系列或版本：

```json
{
  "families": [
    {
      "id": "custom-demo",
      "name": "Custom Demo",
      "category": "llm",
      "publisher": "Example",
      "license": "MIT",
      "capabilities": ["chat"],
      "adapter": "openai_http",
      "versions": [
        {
          "id": "custom-demo:1-0",
          "version": "1.0",
          "hf_repo": "org/model",
          "hf_revision": "main",
          "include_patterns": ["*.json", "*.safetensors"]
        }
      ]
    }
  ]
}
```

校验规则：类型必须属于 7 类；能力必须合法；版本标识唯一且只含安全字符；文件名不得越界或为绝对路径；必须提供 `hf_repo` 或 `artifacts`。

### 4.4 管理器与接入

- `LocalModelManager`：`set_feature_enabled`、`start_download`、`cancel_download`、`enable`/`disable`、`set_active`、`set_provider_enabled`、`invoke`、`uninstall`、`verify_installed`、`set_models_root`。
- 默认状态全部关闭；未开启功能、未安装、未启用时分别抛出 `ModelFeatureDisabledError`、`ModelNotInstalledError`、`ModelNotEnabledError`。
- 接入同步：`mathcoach/local_models/integration.py::sync_provider_env` 将当前对话模型版本写入 `MATHCOACH_LOCAL_LLM_VERSION`。

## 5. 备份与恢复 API

```python
from mathcoach.backup import create_backup, inspect_backup, restore_backup, backup_stores

stores = backup_stores()
created = create_backup("backup.mcbak", passphrase="optional")
manifest = inspect_backup("backup.mcbak", passphrase="optional")
result = restore_backup("backup.mcbak", passphrase="optional", auto_backup=True)
```

- 归档成员白名单为主库 + 7 个旁路库；`manifest.json` 记录格式、版本、逐库大小、SHA-256 与 schema。
- 恢复流程：校验 → 预置回滚快照 → 逐库原子替换/移除；任一库失败时逆序还原并抛出 `BackupError`（消息含“已自动回滚”或“自动回滚未完成”）。
- CLI 入口：`python -m mathcoach.backup {backup,verify,restore}`；`restore` 需要 `--confirm`。

## 6. 学习行为、考试与报告

- `mathcoach/study/store.py::StudyStore`：学习进度、存疑、AI 练习卷、作答与提示/答疑事件；游客模式使用内存实现。
- `mathcoach/exam/mock.py`：`ExamConfig`、`build_exam_state`、`set_exam_answer`、`submit_exam`、`build_exam_report`、`record_exam_result`、快照序列化；`ExamState.save_error` 为非空失败标记，界面展示固定提示。
- `mathcoach/report/narrative.py`：`generate_report_narrative(report, client=...)` 只接受与结论集合一致、数字受白名单约束、无因果判断的改写。
- `mathcoach/analytics/narrative.py`：`LLMNarrator` 校验 `error_type`、`confidence`、`needs_verification`、建议动作与证据 `metric_id` 均来自规则归因，否则回退 `TemplateNarrator`。

## 7. 安全与自检接口

- 注入检测与脱敏：`mathcoach/safety/guards.py`、`mathcoach/safety/redlines.py`。
- 密钥文件加固：`mathcoach/security/secret_files.py`（原子写入、权限收紧、可选 DPAPI 信封、符号链接拒绝）。
- 本应用自检：`mathcoach/security/self_check.py` 提供 `run_self_check`、`record_manual_self_check`、`maybe_start_background_self_check`、`background_self_check_state`、`load_last_report`、`save_self_check_enabled`。后台状态取值为 `idle`/`running`/`completed`/`skipped`/`failed`。

## 8. 运行优化接口

- `mathcoach/optimization/strategy.py`：`is_maintenance_due`、`should_vacuum`、`should_checkpoint_wal`、`authorized_actions`、`service_actions`。
- 执行与回滚：`engine.run_actions`、`rollback.rollback_pending`；审计：`audit.AuditLog`（哈希链校验、JSON/CSV 导出）。
- 平台服务：`platform_service.build_install_plan`/`install_service`/`remove_service`/`service_status`。
- CLI：`python -m mathcoach.optimization {status,preview,run,rollback,audit,service}`。

## 9. 扩展指南

1. **新增知识内容**：在 `content/` 下按现有 schema 添加卡片 YAML、学习卡片与题库绑定，运行 `MATHCOACH_CONTENT_STRICT=1 python -m pytest -q tests/test_content_validator.py tests/test_prerequisites_validation.py`。
2. **新增本地模型系列**：优先使用扩展目录清单；需要新推理协议时实现后端并 `register_backend`。
3. **新增 Provider**：实现 `render`/`parse_freeform`（可选 `complete`），确保离线回退可用，并接入 `build_provider()`。
4. **新增仓储实现**：实现 `Repository` 全量方法，按需补充定向方法；使用 `*_for` 助手验证兼容回退。
5. **新增页面/模式**：在 `mathcoach/ui/navigation.py` 登记分组与模式，页面模块保持按需导入，避免加入 `app.py` 顶层导入。

## 10. 测试与质量约定

- 全量：`MATHCOACH_CONTENT_STRICT=1 python -m pytest -q`；静态：`python -m ruff check .`、`python -m compileall -q app.py mathcoach`。
- 性能相关：`tests/test_ui_latency.py`、`tests/test_data_performance.py`、`tests/test_import_laziness.py`。
- 安全相关：`tests/test_guards.py`、`tests/test_redlines.py`、`tests/test_secret_security.py`、`tests/test_security_self_check.py`。
- 新增代码注释与文档字符串采用中文 Google 风格，分节标题使用英文；避免在代码注释中出现模糊称谓与待办标记。
