# 运行优化操作日志规范

版本：1（`schema_version = 1`）  
适用：MathCoach 运行优化模块（`mathcoach.optimization`）

## 1. 设计原则

- **仅本机、追加写**：日志写入 MathCoach 数据目录，不联网、不上传、不自动删除或轮转。
- **可追溯**：每个优化动作在真正执行前记录一条 `phase=preview`（范围与预期效果），执行后记录一条 `phase=execute`（结果、耗时、指标、异常类名）。
- **防篡改可校验**：每条记录带前一条哈希与自身哈希，形成 SHA-256 哈希链；`audit --verify` 或设置页可校验。
- **最小化隐私**：只记录操作元数据；不记录题目、作答、草稿、姓名、手机号、API Key 等；文本字段统一脱敏与截断。

## 2. 存储位置与格式

| 项目 | 值 |
|---|---|
| 路径 | `<MathCoach 数据目录>/optimization/audit.jsonl`；数据目录由 `MATHCOACH_DB` 所在目录决定，默认是 `platformdirs.user_data_dir("mathcoach")` |
| 格式 | JSON Lines（每行一个 UTF-8 JSON 对象，行尾 `\n`） |
| 写入方式 | 追加模式；同进程内按路径加锁，哈希链依赖前一条记录 |
| 导出 | 设置页下载 JSON/CSV；CLI `audit --format json|csv` |

## 3. 记录字段

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `schema_version` | int | 是 | 日志结构版本，当前为 `1`。 |
| `seq` | int | 是 | 从 1 开始连续递增；哈希链校验要求连续。 |
| `ts` | string | 是 | UTC ISO-8601 时间戳，例如 `2026-12-24T10:00:00+00:00`。 |
| `run_id` | string | 是 | 一次运行的唯一标识（32 位十六进制或带前缀的合成 id，如 `first-run-...`、`service-install-...`）。 |
| `trigger` | string | 是 | 触发来源：`manual`（界面/手动）、`startup`（应用启动）、`service`（后台服务）、`cli`、`first_run`、`rollback`。 |
| `action_id` | string | 是 | 动作标识：`db_maintenance`、`prewarm`、`self_heal`、`experience`；事件类：`consent`、`settings`、`service_install`、`service_remove`、`rollback`。 |
| `phase` | string | 是 | 阶段：`preview`、`execute`、`rollback`、`first_run`、`service_install`、`service_remove`。 |
| `authorized` | bool | 是 | 当时是否具备用户授权。 |
| `detail` | string | 是 | 操作内容与结果的中文说明；最大 240 字符，写入前脱敏。 |
| `params` | object | 是 | 参数快照（最多 50 键、两层嵌套、列表最多 50 项、字符串最多 120 字符）。 |
| `metrics` | object | 是 | 执行指标（如 `freed_bytes`、`duration_ms`、`startup_ms`、`cache_trimmed`、`worker_reset`、`stores` 摘要）。 |
| `result` | string | 是 | 结果枚举，见第 4 节。 |
| `error_type` | string | 否 | 失败时的异常类名或固定错误标识（≤80 字符），不含堆栈与消息正文。 |
| `app_version` | string | 是 | 写入时的 `mathcoach.__version__`。 |
| `platform` | string | 是 | `sys.platform`（如 `win32`、`darwin`、`linux`）。 |
| `python_version` | string | 是 | 运行 Python 版本。 |
| `prev_hash` | string | 是 | 上一条记录的 `entry_hash`；第一条为 64 个 `0`。 |
| `entry_hash` | string | 是 | 本条记录（不含 `entry_hash` 字段）规范化 JSON 的 SHA-256 十六进制。 |

### 示例（哈希值为示意）

```json
{
  "action_id": "db_maintenance",
  "app_version": "0.13.0",
  "authorized": true,
  "detail": "已检查并维护 1 个自有 SQLite 库，回收 380928 字节；备份位于 optimization/backups/…",
  "entry_hash": "8d7af603b40555b08822670453ba5aecfc408c6b59e002ecbf470abf52060600",
  "error_type": "",
  "metrics": {"freed_bytes": 380928, "vacuumed": 1, "store_count": 1},
  "params": {"force": true},
  "phase": "execute",
  "platform": "win32",
  "prev_hash": "0000000000000000000000000000000000000000000000000000000000000000",
  "python_version": "3.14.7",
  "result": "success",
  "run_id": "a9f8ab209cd54b5a9ab54936b9b2ff90",
  "schema_version": 1,
  "seq": 1,
  "trigger": "cli",
  "ts": "2026-12-24T10:00:00+00:00"
}
```

## 4. 枚举与语义

### 4.1 `result`

| 值 | 含义 |
|---|---|
| `prepared` | 执行前预告已记录（`phase=preview`），准备执行。 |
| `success` | 动作执行成功（含完成修复/修改）。 |
| `noop` | 无需操作（如已处于轻量档、没有数据库文件、状态正常）。 |
| `skipped` | 用户尚未确认或后台判定未到期，未执行。 |
| `unauthorized` | 优化器未启用或该动作未授权，未执行。 |
| `failed` | 执行失败或完整性检查未通过；详见 `detail` 与 `error_type`。 |

### 4.2 各动作典型 `metrics`

- `db_maintenance`：`stores[]`（名称、前后字节、回收字节、是否 checkpoint/vacuum、错误码）、`store_count`、`vacuumed`、`checkpointed`、`total_before_bytes`、`total_after_bytes`、`freed_bytes`、`backup_dir`、`backup_failures`、`integrity_failed`。
- `prewarm`：`worker_ready_before`、`worker_ready_after`；启动触发时附加 `startup_ms`。
- `self_heal`：`cache_limit_before/after`、`cache_entries_before/after`、`cache_trimmed`、`worker_ready`、`worker_alive`、`worker_reset`、`repaired_settings[]`、`db_accessible`。
- `experience`：`profile`（`light`）、`changed_keys[]`、`rollback_recorded`。
- `service_install` / `service_remove`：`interval_minutes`、`backend`、`success`。
- `rollback`：`restored_keys[]`。

## 5. 哈希链算法

1. 取记录对象去除 `entry_hash` 后的全部字段。
2. 以 `json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))` 生成规范化文本，UTF-8 编码。
3. `entry_hash = sha256(规范化字节).hexdigest()`。
4. 追加时从上一条记录读取 `seq` 与 `entry_hash` 作为新记录的 `prev_hash`；文件不存在或为空时 `seq=1`、`prev_hash=64 个 0`。
5. 校验时逐行检查：合法 JSON → 重新计算哈希等于 `entry_hash` → `prev_hash` 等于上一条 `entry_hash` → `seq` 连续。

任意一行内容被修改、删除、插入或乱序都会导致校验失败并指出行号与原因。当前为单文件追加链，不做跨文件合并或自动修复。

## 6. 隐私与脱敏规则

- `detail`：经 `mathcoach.safety.redlines.sanitize_text` 脱敏（覆盖 Token/API Key/密码/手机号/身份证/内网地址等模式）并截断到 240 字符。
- `params` / `metrics`：仅接受标量、短列表与两层映射；字符串脱敏并截断到 120 字符；键名包含 `token`、`api_key`、`password`、`secret`、`authorization`、`credential`（忽略大小写与 `_-`）时整值写为 `[已脱敏]`。
- `error_type`：仅记录异常类名或固定标识，不记录异常消息（可能包含路径或用户文本）。
- 优化器不会把题目、作答、草稿、学习记录、API 配置写入日志；测试中专门验证敏感值不会出现在日志中。

## 7. 查询、校验与导出

```bash
# 最近 20 条文本摘要
python -m mathcoach.optimization audit

# 校验哈希链（失败返回退出码 1）
python -m mathcoach.optimization audit --verify

# 导出 JSON / CSV（全部或最近 N 条）
python -m mathcoach.optimization audit --format json --limit 0
python -m mathcoach.optimization audit --format csv --limit 100
```

- 导出 JSON：`{"generated_at": "...", "schema_version": 1, "audit": [<EXPORT_FIELDS 行>]}`。
- 导出 CSV 表头：`seq, ts, run_id, trigger, action_id, phase, authorized, detail, params, metrics, result, error_type, app_version, platform, python_version, prev_hash, entry_hash`；其中 `params` / `metrics` 以紧凑 JSON 字符串写入，文本字段再次脱敏。
- 设置页“优化审计日志（本机）”展示最近 10 条、哈希链状态与 JSON/CSV 下载按钮。

## 8. 保留与完整性

- 优化器不自动删除、截断或轮转日志，避免误删审计证据；如日志过大，用户可自行备份后手动处理。
- 数据库维护的备份清单（`optimization/backups/<run_id>/manifest.json`）独立保存，记录每个被备份库的文件名、大小与 SHA-256，可与审计日志互相印证。
- 回滚记录保存在 `optimization/state/rollback.json`，回滚后记录保留并标记 `restored=true` 与 `restored_at`，便于审计追踪。
