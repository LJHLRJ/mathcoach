# 离线本地 AI 模型集成部署

MathCoach 提供离线本地 AI 模型的选择、下载、存储、启用/禁用、卸载与标准化调用接口。默认安装与首次启动**不下载任何模型，也不接入任何本地模型**，所有操作均由使用者在设置页“离线本地 AI 模型（默认关闭）”区块中自主决定。

## 1. 默认行为与边界

- 首次启动不会创建模型目录或状态文件，不会访问网络，不会加载本地模型模块；`build_provider()` 在没有显式开启接入时保持原有离线模板或在线 API Key 逻辑。
- 设置页总开关 `开启离线本地模型功能` 默认关闭；关闭时禁止下载、启用与接入，已安装文件保留，可继续卸载。
- 本地模型状态与文件独立于学习数据：清除学习数据、导出学习包与备份归档均不删除或打包模型权重。
- 不新增第三方依赖：下载使用标准库 `urllib`，后端适配器使用标准库 HTTP / `subprocess` / `importlib`。
- 本软件不内置任何模型权重，也不捆绑推理引擎；离线推理需要本机已安装兼容引擎（如 llama.cpp server、Ollama、vLLM、LocalAI、faster-whisper-server、Piper 等）或自定义 Python/CLI 后端。

## 2. 模型类型与版本目录

内置目录覆盖 7 类主流开源模型，共 56 个系列、325 个版本：

| 类型 | 标识 | 系列示例 |
|---|---|---|
| 大语言模型 | `llm` | Llama、Qwen、DeepSeek、Mistral、Gemma、Phi、Yi、GLM、Baichuan、InternLM、Falcon、MiniCPM、SmolLM |
| 多模态模型 | `multimodal` | LLaVA、Qwen-VL、InternVL、MiniCPM-V、CogVLM、Idefics、Llama Vision、Phi Vision |
| 图像生成模型 | `image` | Stable Diffusion、SDXL、SD3、FLUX.1、PixArt、Kolors、Hunyuan-DiT、DeepFloyd IF、Wuerstchen |
| 视频生成模型 | `video` | Wan、HunyuanVideo、CogVideoX、Mochi、LTX-Video |
| 语音识别模型 | `asr` | Whisper（全部 12 个公开尺寸，含 large-v3-turbo）、Distil-Whisper、FunASR / SenseVoice、Wav2Vec2 / XLS-R、Moonshine |
| 语音合成模型 | `tts` | XTTS、Bark、Piper（多语音包）、Fish Speech、ChatTTS、CosyVoice、Kokoro、GPT-SoVITS、OpenVoice、StyleTTS2 |
| 向量嵌入模型 | `embedding` | BGE、E5、GTE、Nomic Embed、Jina Embeddings、Qwen3-Embedding |

内置目录为截至 2026-12 的已知公开版本元数据；模型权重不随仓库分发。版本来源为 Hugging Face 仓库（下载时解析上游文件列表）或扩展清单中的直接地址。上游许可证与访问限制以对应仓库声明为准；受限制仓库需在 Hugging Face 接受许可证并配置 `HF_TOKEN` 或 `MATHCOACH_MODEL_TOKEN` 环境变量。

### 扩展目录（无需改代码接入新系列/新版本）

扩展清单可通过 `MATHCOACH_LOCAL_MODELS_CATALOG`（多个路径用系统路径分隔符连接）或模型存储目录下的 `catalog.yaml` / `catalog.json` 自动加载，支持新增系列或为已有系列追加版本：

```yaml
families:
  - id: custom-llm
    name: Custom LLM
    category: llm
    publisher: Example
    license: MIT
    capabilities: [chat]
    adapter: python
    runtime_hint: 自定义 Python 后端
    versions:
      - version: "1.0"
        hf_repo: org/model-repo
        hf_revision: main
        include_patterns: ["*.safetensors", "*.json"]
      - version: "2.0"
        artifacts:
          - filename: model.bin
            url: file:///D:/models/model.bin
            size_bytes: 12345
            sha256: "<64 位十六进制>"
```

也可以为已有系列追加版本（例如 `id: llama` 下新增未来版本），版本标识自动生成 `family_id:slug`，重复标识会被拒绝。

## 3. 存储与状态

- 默认状态文件：`<数据目录>/local_models/state.json`（可用 `MATHCOACH_LOCAL_MODELS_STATE` 覆盖）。
- 默认模型根目录：`<数据目录>/models`（可用 `MATHCOACH_MODELS_DIR` 覆盖；设置页可保存自定义绝对路径，路径不能位于应用源码仓库内、不能是符号链接或磁盘根目录）。
- 安装布局：`<根目录>/<类型>/<系列>/<版本>/`，下载先写入同目录 `.partial-*` 临时目录，校验完成后原子替换；失败或取消会清理临时目录。
- 状态字段：`feature_enabled`、`provider_enabled`、`models_root`、`installed`、`enabled`、`active`、`backend_configs`；损坏状态文件回退为默认关闭状态并跳过非法记录。
- 修改存储路径只影响后续下载，已安装模型保留原路径并继续可用、可校验、可卸载。

## 4. 标准化调用接口

核心协议位于 `mathcoach/local_models/runtime.py`：

```python
class LocalModelBackend(Protocol):
    adapter_id: str

    def invoke(
        self, context: BackendContext, request: LocalModelRequest
    ) -> LocalModelResponse: ...
```

- `LocalModelRequest(capability, payload)`：能力标识为 `chat` / `vision` / `image` / `video` / `transcribe` / `speech` / `embed` 之一。
- `LocalModelResponse(ok, text, data, error, metadata)`：统一返回文本、结构化数据（图像/音频字节、向量等）或失败原因。
- `BackendContext`：提供版本元数据、本地安装目录、安装记录与后端配置覆盖。
- 管理器入口：`LocalModelManager.invoke(version_id, request, backend_config=None)`；未开启功能、未安装、未启用或能力不匹配时明确拒绝，后端执行异常返回 `ok=False` 而不抛出到界面。
- 适配器注册：`register_backend(adapter_id, factory)` 可注册自定义适配器；同时支持 `mathcoach.local_models.backends` 入口点自动发现。后端配置可在设置页所选版本的“运行后端配置（JSON）”中覆盖 `adapter`、`base_url`、`command`、`callable`、`module_path` 等字段。

### 内置适配器

1. `openai_http`：OpenAI 兼容本地服务。默认地址 `http://127.0.0.1:8080/v1`（可用 `base_url` 或 `MATHCOACH_LOCAL_MODEL_ENDPOINT` 覆盖），支持 `/chat/completions`（对话与视觉）、`/images/generations`、`/audio/transcriptions`（multipart）、`/audio/speech`、`/embeddings`；超时可用 `timeout_s` 或 `MATHCOACH_LOCAL_MODEL_TIMEOUT` 配置。
2. `cli`：命令行工具适配器。`command` 为参数列表或字符串模板，支持 `{model_dir}`、`{version_id}`、`{version}`、`{family}`、`{prompt}`、`{text}`、`{language}`、`{input}`、`{output}` 占位符，请求 JSON 同时写入标准输入；可读取 `output_path` 文件或标准输出。
3. `python`：自定义 Python 适配器。配置 `callable: "module:function"`、`module`/`function` 或 `module_path` + `callable`；函数接收统一请求映射（含 `capability`、`payload`、`version_id`、`model_dir`、`config` 等），返回字符串、字节、映射或 `LocalModelResponse`。

### 接入 AI 提示与答疑

设置页“本地语言模型接入（可选，默认不接入）”可选择已启用对话模型并开启接入。接入状态会写入 `MATHCOACH_LOCAL_LLM_VERSION` 环境变量，`build_provider()` 据此返回 `FallbackProvider(LocalModelProvider, OfflineProvider)`；本地服务失败或返回格式非法时自动回退离线模板并标记降级。默认不设置该变量，因此不会接入任何本地模型。

## 5. 设置页管理功能

设置页区块包含：

- 总开关：开启后才允许下载、启用与接入；不会自动下载或接入任何模型。
- 存储路径：显示当前目录、已安装数量、占用大小与磁盘可用空间；可保存新的绝对路径。
- 下载任务与进度：展示活动任务进度条、当前文件、已下载/总字节、百分比与取消按钮；任务结束后自动刷新页面状态，并保留最近任务摘要。
- 模型目录：按模型类型 → 模型系列 → 模型版本三级选择；展示该系列全部版本列表、能力、参数规格、许可证、默认后端、推荐引擎与下载来源。
- 版本操作：下载此版本、取消下载、启用/禁用、校验安装文件、确认卸载（需勾选确认，卸载后释放空间并清理启用/接入状态）、运行后端配置。
- 所有操作均通过成功/错误/提示消息反馈；功能关闭、未选择模型或未勾选确认时禁用按钮并给出说明。

## 6. 测试与验证

新增 `tests/test_local_models.py` 15 项，覆盖：

1. 内置目录覆盖 7 类模型、40+ 系列、250+ 版本，版本标识唯一且均有下载来源；
2. 扩展目录新增系列/追加版本与非法配置拒绝；
3. 默认状态不写状态文件、不创建目录、不发起网络请求、不接入 Provider；
4. 下载指定系列全部版本的文件落盘、进度完成、状态持久化与重装保护；
5. 后台下载进度监控、取消、失败与 SHA-256 校验失败清理；
6. 通过本地 HTTP 端点验证 Hugging Face 仓库解析与 include 过滤；
7. 未开启功能/未安装/未启用/不支持能力时的调用拒绝与启用后稳定调用；
8. 存储路径保存切换、旧安装保持可用、非法路径拒绝与卸载清理；
9. 卸载清理启用、当前模型与 Provider 接入状态；
10. 损坏状态文件回退默认关闭与非法记录跳过；
11. HTTP / CLI / Python 后端覆盖对话、视觉、图像、语音识别、语音合成、向量六类能力；
12. 不同版本与不同能力通过统一接口稳定调用；
13. 本地 Provider 接入、自由文本 JSON 解析与后端失败自动回退离线模板；
14. 导入设置页与 LLM 装配层不加载本地模型实现模块；
15. 设置页 AppTest：默认关闭提示、开启总开关、保存路径、下载、启用与确认卸载全流程。

验证命令：

```powershell
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m compileall -q app.py mathcoach scripts tests/test_local_models.py
.\.venv\Scripts\python.exe -m pytest -q tests/test_local_models.py
$env:MATHCOACH_CONTENT_STRICT="1"; .\.venv\Scripts\python.exe -m pytest -q
```

本机结果：`tests/test_local_models.py` 15 passed；设置/Provider/懒加载定向 69 passed、2 skipped；全量 `MATHCOACH_CONTENT_STRICT=1 python -m pytest -q`：**1240 passed, 8 skipped in 483.90s**（上一轮 1225 passed, 8 skipped；新增 15 项通过）；`ruff check .` All checks passed；`compileall` 通过；新增代码禁用措辞/待办标记扫描 0 命中。

## 7. 已知限制

- 内置目录是静态元数据，不联网检查上游最新发布；新版本或未收录模型可通过扩展目录清单加入，无需修改代码。
- 上游 Hugging Face 仓库可能因许可证、地区或改名导致 401/403/404；界面会给出对应提示，可通过扩展清单替换 `hf_repo` 或直接 `artifacts` 地址。
- 测试使用本地 `file://` 与本地 HTTP 模拟服务验证下载与调用，未实际下载数十 GB 真实权重；真实推理引擎与模型权重需在本机另行准备。
- 真实 Linux/macOS 权限、移动真机与跨平台 CI 结果需在推送后由 CI 与目标设备验证；本机为 Windows 11 / Python 3.14.7。
