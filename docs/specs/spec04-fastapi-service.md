# 阶段 4：FastAPI 服务化 Spec

## 1. 背景

- 当前阶段要解决的问题：
  - 阶段 1 到阶段 3.5 已经完成本地 CLI 闭环，包括解析、标准化、规则匹配、信用账户处理、余额核对、月度报告等核心对账能力。但当前这些能力只能通过命令行调用，无法被 AstrBot 插件或其他外部系统通过网络调用。
  - 需要将本地 CLI 的核心流程封装为 HTTP API，使 AstrBot 插件层可以通过网络请求触发对账、上传文件、获取结果。
  - 需要在服务层处理文件上传、临时文件管理等 CLI 中不需要关注的边界情况。
  - 需要确保原始账单文件在上传和处理完成后安全删除，失败时短期保留以便排查。

- 上一阶段已完成内容：
  - `docs/specs/spec01-local-reconcile-cli.md` 已定义本地对账 CLI 闭环。
  - `docs/specs/spec02-reconcile-rules-account-mapping.md` 已定义规则配置、账户映射、分类建议。
  - `docs/specs/spec03-balance-liability-monthly-report.md` 已定义余额输入、负债摘要、月报结构。
  - `docs/specs/spec3.5-credit-account-transfer-fee-rules.md` 已定义信用账户、还款转账与手续费规则增强。
  - 当前 CLI 已能生成疑似漏记 CSV、月度 Markdown 报告和 JSON 摘要。
  - 核心业务逻辑集中在 `src/finance_core/` 下的 `parsers.py`、`config.py`、`rules.py`、`transaction_rules.py`、`matching.py`、`exporters.py`、`reports.py`、`balances.py`、`cli.py` 中。

- 相关文档或代码：
  - `docs/requirement.md`
  - `docs/roadmap.md`
  - `docs/spec-template.md`
  - `docs/specs/spec01-local-reconcile-cli.md`
  - `docs/specs/spec02-reconcile-rules-account-mapping.md`
  - `docs/specs/spec03-balance-liability-monthly-report.md`
  - `docs/specs/spec3.5-credit-account-transfer-fee-rules.md`
  - `src/finance_core/` 全部模块

## 2. 目标

- 本阶段完成后用户能做到什么：
  - 通过 HTTP API 创建对账任务、上传钱迹/微信/支付宝账单文件、提交余额文本、触发对账、下载结果文件（CSV 和 Markdown 报告）、查看 JSON 摘要。
  - 通过 HTTP API 查询任务状态和处理进度。
  - AstrBot 插件层可以通过标准 HTTP 调用完成对账全流程，无需直接调用 Python CLI。

- 可观察的成功结果：
  - `finance-core` 作为 FastAPI 服务启动后，所有阶段 1 到阶段 3.5 的 CLI 核心能力均通过 HTTP API 可用。
  - CLI 入口保持可用且向后兼容（`finance-reconcile reconcile` 命令行为不变）。
  - API 测试覆盖成功路径和常见错误（文件格式错误、缺失文件、重复上传等）。
  - 原始账单文件在上传后保存到临时目录，对账处理成功后删除，失败时保留 7 天（可配置）。
  - 所有 API 响应和日志不含敏感原文（完整商户名、备注、账户名、订单号、银行卡尾号、真实余额、文件绝对路径）。

## 3. 非目标

- 本阶段明确不做：
  - 不接入 AstrBot 插件、NapCat、QQ 消息或定时提醒。
  - 不接入 PostgreSQL 或其他数据库；任务状态和结果文件使用临时文件系统存储。
  - 不接入 LLM；对账逻辑和报告不变，仍完全基于规则。
  - 不实现用户认证、多租户或权限控制；第一版假设单用户使用。
  - 不实现 WebSocket 或长连接推送；任务状态通过轮询 API 查询。
  - 不实现文件长期归档；原始文件处理后按策略删除。
  - 不实现 ZIP 上传和解压；账单文件需用户逐一上传。加密 ZIP 解压留待后续阶段（AstrBot 插件层处理密码输入场景）。
  - 不修改现有 `src/finance_core/` 核心业务逻辑模块的内部行为；只在其上封装服务层。

- 后续阶段再做：
  - 阶段 5：PostgreSQL 持久化。
  - 阶段 6：AstrBot 插件与 QQ 手动上传模式。
  - 阶段 7：定时提醒与月度流程固化。
  - 阶段 8：LLM 总结与财务助理能力。
  - 扩展阶段：加密 ZIP 解压（微信/支付宝邮箱导出的账单压缩包需密码解压）。

## 4. 输入与输出契约

### 4.1 API 总览

服务基础路径：`/api/v1`

| 方法 | 路径 | 功能 | 请求体 | 响应体 |
| --- | --- | --- | --- | --- |
| `POST` | `/tasks` | 创建对账任务 | JSON | `TaskResponse` |
| `POST` | `/tasks/{task_id}/files` | 上传账单文件 | `multipart/form-data` | `FileUploadResponse` |
| `POST` | `/tasks/{task_id}/balance` | 提交余额文本 | JSON | `BalanceResponse` |
| `POST` | `/tasks/{task_id}/reconcile` | 触发对账 | JSON（可选规则配置） | `ReconcileResponse` |
| `GET` | `/tasks/{task_id}` | 查询任务状态 | — | `TaskResponse` |
| `GET` | `/tasks/{task_id}/result` | 获取对账结果摘要 | — | `ReconcileResultResponse` |
| `GET` | `/tasks/{task_id}/files/{file_id}/download` | 下载结果文件 | — | 文件流 |

### 4.2 数据模型

#### TaskResponse

```json
{
  "task_id": "tsk_20260603_a1b2c3",
  "month": "2026-05",
  "status": "created | files_uploaded | reconciling | completed | failed",
  "created_at": "2026-06-03T10:00:00+08:00",
  "updated_at": "2026-06-03T10:00:00+08:00",
  "completed_at": null,
  "error_message": null
}
```

**状态流转：**

```text
created → files_uploaded → reconciling → completed
  ↓           ↓               ↓
failed      failed          failed
```

- `created`：任务已创建，尚未上传文件。
- `files_uploaded`：至少已上传钱迹导出、微信、支付宝账单和钱迹导入模板。
- `reconciling`：对账进行中。
- `completed`：对账完成，结果文件可下载。
- `failed`：对账失败或文件处理异常，`error_message` 包含脱敏错误描述。

#### FileUploadResponse

```json
{
  "file_id": "f_001",
  "role": "qianji_export | wechat | alipay | qianji_import_template",
  "detected_source": "qianji_export",
  "filename": "qianji_export.csv",
  "row_count": 120,
  "uploaded_at": "2026-06-03T10:01:00+08:00"
}
```

- `role`：上传时指定的文件角色。若不指定，服务尝试自动检测。
- `detected_source`：服务检测到的实际文件来源类型。
- `row_count`：解析后的流水行数（不含表头）。

#### BalanceResponse

```json
{
  "provided": true,
  "account_count": 5,
  "liability_count": 3
}
```

#### ReconcileResponse

```json
{
  "task_id": "tsk_20260603_a1b2c3",
  "status": "completed",
  "result_files": {
    "missing_csv": "missing-qianji-import-2026-05.csv",
    "report_md": "reconcile-report-2026-05.md",
    "summary_json": "summary-2026-05.json"
  },
  "summary": {
    "month": "2026-05",
    "qianji_filtered": 89,
    "wechat_filtered": 156,
    "alipay_filtered": 67,
    "match_strong": 55,
    "match_medium": 12,
    "match_weak": 3,
    "match_unmatched": 31,
    "missing_count": 8,
    "missing_total": "326.50",
    "processing_time_seconds": 2.3
  }
}
```

- `summary` 中的统计值均来自对账核心逻辑的输出，不含敏感原文。

#### ReconcileResultResponse

对账完成后的 JSON 摘要，结构与 `summary-{month}.json` 一致，但通过 API 返回而非文件下载。

### 4.3 输入

| 输入 | 类型 / 格式 | 来源 | 约束 |
| --- | --- | --- | --- |
| 目标月份 | `YYYY-MM` 字符串 | `POST /tasks` 请求体 | 必填；格式校验 |
| 钱迹导出账单 | CSV，UTF-8 BOM | `POST /tasks/{task_id}/files` 上传 | 必填；角色 `qianji_export` |
| 微信账单 | XLSX，`Sheet1` | `POST /tasks/{task_id}/files` 上传 | 必填；角色 `wechat` |
| 支付宝账单 | CSV，GB18030 | `POST /tasks/{task_id}/files` 上传 | 必填；角色 `alipay` |
| 钱迹导入模板 | CSV，UTF-8 BOM | `POST /tasks/{task_id}/files` 上传 | 必填；角色 `qianji_import_template` |
| 规则配置 | JSON | `POST /tasks/{task_id}/reconcile` 请求体 | 可选；不传则使用内置默认规则 |
| 余额文本 | UTF-8 字符串 | `POST /tasks/{task_id}/balance` 请求体 | 可选 |

### 4.4 输出

| 输出 | 类型 / 格式 | 去向 | 验收标准 |
| --- | --- | --- | --- |
| 对账任务状态 | JSON | `GET /tasks/{task_id}` | 包含任务 ID、月份、状态、时间戳和脱敏错误信息 |
| 疑似漏记导入文件 | CSV | `GET /tasks/{task_id}/files/{file_id}/download` | 与 CLI 输出格式完全一致 |
| 月度财务报告 | Markdown | `GET /tasks/{task_id}/files/{file_id}/download` | 与 CLI 输出格式完全一致 |
| 机器可读摘要 | JSON | `GET /tasks/{task_id}/result` 或文件下载 | 与 CLI `summary-{month}.json` 格式一致 |
| 错误响应 | JSON | 所有 API 端点 | 包含 `detail` 字段，进行脱敏；不包含原始文件内容、绝对路径或敏感值 |

### 4.5 错误码

| HTTP 状态码 | 场景 | 错误类型 |
| --- | --- | --- |
| `400` | 月份格式错误、余额文本与文件互斥、缺失必填字段 | `bad_request` |
| `404` | 任务不存在、文件不存在 | `not_found` |
| `409` | 重复上传同一角色文件、任务状态不允许该操作 | `conflict` |
| `415` | 文件格式无法识别 | `unsupported_media_type` |
| `422` | 规则配置 JSON 格式错误 | `validation_error` |
| `500` | 内部对账异常 | `internal_error` |

## 5. 设计与实现约束

### 5.1 项目结构

新增 `src/finance_core/api/` 目录，将 FastAPI 服务层与核心业务逻辑分离：

```text
src/finance_core/
├── __init__.py          # 不变
├── api/                 # 新增：FastAPI 服务层
│   ├── __init__.py
│   ├── app.py           # FastAPI 应用、中间件、生命周期
│   ├── routers/
│   │   ├── __init__.py
│   │   └── tasks.py     # 任务相关路由
│   ├── schemas.py       # Pydantic 请求/响应模型
│   ├── services.py      # 业务编排层（调用 finance_core 核心模块）
│   ├── file_manager.py  # 文件上传、存储、清理
│   └── config.py        # API 配置（端口、临时目录、清理策略等）
├── cli.py               # 不变
├── config.py            # 不变
├── exporters.py         # 不变
├── ...                  # 其他核心模块不变
```

测试结构：

```text
tests/
├── test_real_format_contract.py  # 不变
├── test_cli.py                   # 不变
├── test_spec02_rules.py          # 不变
├── test_spec03_balance_report.py # 不变
├── test_spec35_credit_transfer.py # 不变
└── test_api/                     # 新增
    ├── __init__.py
    ├── conftest.py               # 测试固件、TestClient
    ├── test_tasks.py              # 任务 CRUD 和状态流转测试
    ├── test_file_upload.py        # 文件上传、角色检测测试
    ├── test_reconcile.py          # 对账触发和结果获取测试
    └── test_privacy.py            # 脱敏和隐私保护测试
```

### 5.2 需要新增或修改的模块

#### 新增模块

- **`src/finance_core/api/app.py`**
  - 创建 FastAPI 应用实例。
  - 配置 CORS（允许 AstrBot 插件跨域调用）。
  - 配置生命周期事件：启动时创建临时目录，关闭时清理超期临时文件。
  - 挂载路由。

- **`src/finance_core/api/routers/tasks.py`**
  - 定义 `/api/v1/tasks` 相关路由。
  - `POST /tasks`：创建对账任务，接收 `month` 参数，返回 `TaskResponse`。
  - `POST /tasks/{task_id}/files`：上传账单文件，接收 `multipart/form-data`，可选 `role` 参数指定文件角色。
  - `POST /tasks/{task_id}/balance`：提交余额文本，接收 `balance_text` 字符串。
  - `POST /tasks/{task_id}/reconcile`：触发对账，可选 `rules_config` JSON。
  - `GET /tasks/{task_id}`：查询任务状态。
  - `GET /tasks/{task_id}/result`：获取对账结果摘要。
  - `GET /tasks/{task_id}/files/{file_id}/download`：下载结果文件。

- **`src/finance_core/api/schemas.py`**
  - 定义所有 Pydantic 请求/响应模型：
    - `TaskCreateRequest`：`month: str`。
    - `TaskResponse`：含 `task_id`、`month`、`status`、时间戳、`error_message`。
    - `FileUploadResponse`：含 `file_id`、`role`、`detected_source`、`filename`、`row_count`、`uploaded_at`。
    - `BalanceSubmitRequest`：`balance_text: str`。
    - `BalanceResponse`：`provided`、`account_count`、`liability_count`。
    - `ReconcileRequest`：可选 `rules_config: dict | None`。
    - `ReconcileResponse`：含任务 ID、状态、结果文件名、摘要统计。
    - `ReconcileResultResponse`：对账完成后 JSON 摘要。
    - `ErrorResponse`：`detail: str`、`error_type: str`。

- **`src/finance_core/api/services.py`**
  - 业务编排层，负责：
    - 创建任务，生成 `task_id`，创建任务临时目录。
    - 管理任务状态流转（`created` → `files_uploaded` → `reconciling` → `completed` / `failed`）。
    - 调用 `finance_core` 核心模块执行对账：
      - `parse_bill_file`、`detect_source`、`filter_transactions_by_month`
      - `reconcile_transactions`、`find_missing_transactions`
      - `export_qianji_import_csv`、`build_markdown_report`、`build_summary_json`
      - `build_balance_check`、`build_liability_summary`、`build_cashflow_summary` 等
    - 将对账结果写入任务目录，更新任务状态。
    - 任务状态和结果文件信息保存在内存字典中（不使用数据库，阶段 5 再持久化）。

- **`src/finance_core/api/file_manager.py`**
  - 文件管理，负责：
    - 接收上传文件，保存到任务临时目录 `{UPLOAD_DIR}/{task_id}/`。
    - 自动检测文件来源类型（调用 `detect_source`）。
    - 验证上传文件的角色（`role`）与检测类型是否一致。
    - 文件清理策略：
      - 对账成功后删除原始账单文件。
      - 清理超期临时文件（默认 7 天）。
    - 结果文件管理：对账完成后生成的 CSV、MD、JSON 文件保存在 `{UPLOAD_DIR}/{task_id}/result/`。

- **`src/finance_core/api/config.py`**
  - API 配置，从环境变量读取：
    - `FINANCE_CORE_HOST`：监听地址，默认 `0.0.0.0`。
    - `FINANCE_CORE_PORT`：监听端口，默认 `8900`。
    - `FINANCE_CORE_UPLOAD_DIR`：临时文件目录，默认 `/tmp/finance_core_uploads`。
    - `FINANCE_CORE_RETENTION_DAYS`：原始文件保留天数，默认 `7`。
    - `FINANCE_CORE_LOG_LEVEL`：日志级别，默认 `INFO`。

#### 不修改的模块

- `src/finance_core/parsers.py`、`config.py`、`rules.py`、`transaction_rules.py`、`matching.py`、`exporters.py`、`reports.py`、`balances.py`、`periods.py`、`models.py`：核心业务逻辑不变。
- `src/finance_core/cli.py`：CLI 入口保持向后兼容，不修改。

### 5.3 关键接口与函数

#### `services.py` 核心函数

```python
def create_task(month: str) -> TaskResponse:
    """创建对账任务，分配 task_id，创建任务目录。"""

def upload_file(task_id: str, file: UploadFile, role: str | None) -> FileUploadResponse:
    """上传账单文件，保存到任务目录，自动检测来源类型。"""

def submit_balance(task_id: str, balance_text: str) -> BalanceResponse:
    """提交余额文本。"""

def trigger_reconcile(task_id: str, rules_config: dict | None) -> ReconcileResponse:
    """触发对账，编排核心模块调用流程。"""

def get_task_status(task_id: str) -> TaskResponse:
    """查询任务状态。"""

def get_reconcile_result(task_id: str) -> ReconcileResultResponse:
    """获取对账结果摘要。"""

def download_result_file(task_id: str, file_id: str) -> Path:
    """获取结果文件路径。"""
```

#### `file_manager.py` 核心函数

```python
def save_upload(task_id: str, filename: str, content: bytes) -> Path:
    """保存上传文件到任务目录。"""

def detect_and_validate_file(filepath: Path, expected_role: str | None) -> SourceType:
    """自动检测文件来源类型，可选验证角色。"""

def cleanup_task_files(task_id: str, keep_results: bool = True) -> None:
    """清理任务目录中的原始文件，保留结果文件。"""

def cleanup_expired_tasks(upload_dir: Path, retention_days: int) -> int:
    """清理超期临时文件，返回清理数量。"""
```

### 5.4 任务 ID 生成规则

- 格式：`tsk_{YYYYMMDD}_{6位随机字母数字}`
- 示例：`tsk_20260603_a1b2c3`
- 目的：可读、无序、无敏感信息。

### 5.5 任务状态管理

- 使用内存字典 `_tasks: dict[str, TaskState]` 保存任务状态。
- `TaskState` 包含：`task_id`、`month`、`status`、`created_at`、`updated_at`、`completed_at`、`error_message`、`files: dict[str, FileInfo]`、`balance_snapshot`（可选）、`result: ReconcileResult | None`。
- 服务重启后任务状态丢失，阶段 5 持久化后可解决。第一版可接受此限制。

### 5.6 加密 ZIP 与文件打包

本阶段不支持 ZIP 上传和解压。微信/支付宝通过邮箱导出的账单压缩包是加密 ZIP，需密码解压，此场景留待后续阶段（AstrBot 插件层处理密码输入）。

当前阶段用户需逐一上传单个账单文件（CSV/XLSX）。如果用户已单独解压了账单文件，可直接上传解压后的文件。

### 5.7 对账编排流程

`trigger_reconcile` 函数的编排流程与 CLI 中 `run_reconcile_cli` 一致，但通过内存中的任务状态而非命令行参数传递数据：

```text
1. 校验任务状态为 files_uploaded
2. 校验四种角色的文件均已上传
3. 加载余额（如已提交）
4. 加载规则配置（如提交则使用，否则使用默认）
5. 解析四种账单文件
6. 按月份过滤
7. 执行对账
8. 统计计算（与 CLI 中步骤 7 一致）
9. 生成输出文件，写入任务结果目录
10. 更新任务状态为 completed
11. 清理原始账单文件（保留结果文件）
12. 如果任何步骤失败，更新状态为 failed，记录脱敏错误信息
13. 返回 ReconcileResponse
```

### 5.8 错误处理要求

- 所有异常在 API 层捕获，转换为对应 HTTP 状态码和 `ErrorResponse`。
- 错误信息进行脱敏处理：
  - 不包含原始文件绝对路径（只包含文件名）。
  - 不包含商户名、备注、账户名、订单号、银行卡尾号。
  - 不包含规则配置中的账户映射值。
  - 不包含余额或其他敏感数值。
- 文件解析失败返回 `415`，规则配置错误返回 `422`，内部对账异常返回 `500`。

### 5.9 隐私与脱敏要求

- API 响应体和日志中禁止出现：
  - 完整商户名、备注、账户名、订单号、银行卡尾号。
  - 原始账单完整内容。
  - 用户完整余额文本。
  - 文件绝对路径（只返回文件名或相对路径）。
  - 规则配置中的账户映射值。
- API 响应体中允许出现：
  - 任务 ID、月份、状态、时间戳。
  - 统计数字（流水数量、匹配数量、金额合计）。
  - 文件名（不含路径）。
  - 脱敏后的错误信息。
  - JSON 摘要（不含敏感原文，与 CLI 输出一致）。

### 5.10 日志要求

- 使用 `logging` 标准库（与 FastAPI 生态一致）。
- 日志级别：
  - `INFO`：任务创建、文件上传、对账开始、对账完成、文件清理。
  - `WARNING`：文件格式不匹配、规则配置使用默认值。
  - `ERROR`：对账失败、文件解析失败、内部异常。
- 日志脱敏：
  - 不打印原始账单内容。
  - 不打印商户名、备注、账户名、订单号、银行卡尾号。
  - 不打印文件绝对路径（只打印文件名）。
  - 不打印配置中的敏感值。

### 5.11 依赖新增

```
fastapi>=0.110
uvicorn>=0.29
python-multipart>=0.0.9
```

- `fastapi`：Web 框架。
- `uvicorn`：ASGI 服务器。
- `python-multipart`：处理文件上传。

### 5.12 CLI 启动命令

新增服务启动入口：

```bash
# 开发模式
python -m finance_core.api.app

# 或使用 uvicorn
uvicorn finance_core.api.app:app --host 0.0.0.0 --port 8900

# 生产模式（后续 Docker Compose）
uvicorn finance_core.api.app:app --host 0.0.0.0 --port 8900 --workers 4
```

### 5.13 pyproject.toml 更新

在 `dependencies` 中新增：

```toml
dependencies = [
    "openpyxl>=3.1",
    "fastapi>=0.110",
    "uvicorn>=0.29",
    "python-multipart>=0.0.9",
]
```

在 `[project.scripts]` 中新增：

```toml
[project.scripts]
finance-reconcile = "finance_core.cli:main"
finance-core-api = "finance_core.api.app:main"
```

## 6. 测试计划

### 6.1 单元测试

- **`test_tasks.py`**
  - 创建任务返回正确的 `TaskResponse`，包含 `task_id`、`month`、`status=created`。
  - 创建任务月份格式校验（`YYYY-MM`）。
  - 查询不存在的任务返回 `404`。
  - 任务状态流转：`created` → `files_uploaded` → `reconciling` → `completed`。
  - 任务状态流转失败：`created` 时触发对账返回 `409`。
  - 重复上传同一角色文件返回 `409`。

- **`test_file_upload.py`**
  - 上传钱迹导出账单返回正确的 `FileUploadResponse`。
  - 上传微信账单 XLSX 返回正确的 `FileUploadResponse`。
  - 上传支付宝账单 CSV 返回正确的 `FileUploadResponse`。
  - 上传格式不匹配的文件返回 `415`。
  - 上传空文件返回 `400`。
  - 不指定 `role` 时自动检测角色。

- **`test_reconcile.py`**
  - 使用脱敏样例数据完成全流程对账。
  - 对账返回正确的 `ReconcileResponse`，包含统计摘要。
  - 结果文件可下载（CSV、Markdown、JSON）。
  - 提交余额文本后对账包含余额核对结果。
  - 提交自定义规则配置后对账使用自定义规则。
  - 规则配置格式错误返回 `422`。
  - 对账失败时任务状态为 `failed`，错误信息已脱敏。
  - 未上传全部必要文件时触发对账返回 `409`。

- **`test_privacy.py`**
  - API 响应体不包含完整商户名、备注、账户名、订单号、银行卡尾号。
  - API 错误响应不包含文件绝对路径。
  - JSON 摘要与 CLI 输出一致，不含敏感信息。
  - 下载的结果文件与 CLI 生成的文件格式一致。

### 6.2 集成或端到端测试

- 使用 `TestClient`（FastAPI）进行集成测试：
  - 创建任务 → 上传脱敏样例文件 → 提交余额 → 触发对账 → 查询状态 → 下载结果。
  - 使用 `samples/sanitized/` 下的样例文件作为测试输入。
  - 断言 `summary` 中的统计数字与 CLI 运行结果一致。
  - 断言结果 CSV 中不包含 0 元流水、延期入账流水、还款转账本金和转账候选本金。

### 6.3 真实文件只读验证（如适用）

- 用户确认 Spec 后，实现阶段可在本地启动服务并使用真实文件对 API 进行只读验证。
- 验证方法：
  1. 启动服务：`python -m finance_core.api.app`
  2. 使用 `curl` 或 HTTP 客户端调用 API。
  3. 传入真实文件路径进行对账。
  4. 验证结果与 CLI 运行结果一致。
- 验证记录只保留脱敏统计，不保留文件内容。

### 6.4 不应进入仓库的文件或数据

- 真实钱迹、微信、支付宝账单。
- 真实余额文本。
- API Key、密钥或数据库连接串。
- 本地验证输出的真实报告、真实导入 CSV 和真实 JSON 摘要。

## 7. 验收 Checklist

- [ ] Spec 已经用户确认。
- [ ] 实现严格遵循本 Spec，没有扩大范围到数据库、AstrBot、LLM 或认证。
- [ ] CLI 入口 `finance-reconcile reconcile` 行为不变，现有 CLI 测试全部通过。
- [ ] FastAPI 服务可启动，监听可配置端口（默认 8900）。
- [ ] `POST /api/v1/tasks` 创建对账任务返回正确的 `TaskResponse`。
- [ ] `POST /api/v1/tasks/{task_id}/files` 上传账单文件，自动检测来源类型。
- [ ] `POST /api/v1/tasks/{task_id}/balance` 提交余额文本。
- [ ] `POST /api/v1/tasks/{task_id}/reconcile` 触发对账，返回 `ReconcileResponse`。
- [ ] `GET /api/v1/tasks/{task_id}` 查询任务状态。
- [ ] `GET /api/v1/tasks/{task_id}/result` 获取对账结果摘要。
- [ ] `GET /api/v1/tasks/{task_id}/files/{file_id}/download` 下载结果文件。
- [ ] 对账结果与 CLI 输出完全一致（CSV、Markdown、JSON 摘要）。
- [ ] 任务状态流转正确：`created` → `files_uploaded` → `reconciling` → `completed` / `failed`。
- [ ] 原始账单文件对账成功后删除，失败时保留。
- [ ] API 响应和日志不含敏感原文（商户名、备注、账户名、订单号、银行卡尾号、绝对路径、余额文本）。
- [ ] 规则配置格式错误返回 `422`。
- [ ] 文件格式不匹配返回 `415`。
- [ ] 操作与任务状态冲突返回 `409`。
- [ ] 任务不存在返回 `404`。
- [ ] 自动化测试通过（`pytest`）。
- [ ] 现有 CLI 测试全部通过（`pytest tests/test_cli.py`）。
- [ ] 没有提交真实账单、密钥、路径等敏感信息。
- [ ] Codex review 通过。
- [ ] `docs/checklist.md` 已更新。

## 8. 交付说明

- 实现分支：本 Spec 确认后，在当前工作树或用户指定的隔离 worktree 中实施。
- 主要提交：本 Spec 仅定义实施范围；实现提交在下一阶段按中文提交规范产生。
- 验证命令与结果：
  - 单元测试：`pytest tests/test_api/ -v`
  - CLI 回归测试：`pytest tests/ -v`
  - API 手动验证：`uvicorn finance_core.api.app:app --port 8900` 后使用 HTTP 客户端测试全流程。
- 已知限制：
  - 任务状态保存在内存中，服务重启后丢失。阶段 5 引入 PostgreSQL 后解决。
  - 不支持多用户或认证。第一版假设单用户使用。
  - 不支持 ZIP 上传和解压。微信/支付宝邮箱导出的加密 ZIP 需密码解压，留待后续阶段处理。
  - 任务对账为同步执行，大文件可能导致请求超时。后续可改为异步任务。
  - 不支持 WebSocket 或 SSE 推送，任务状态需轮询查询。