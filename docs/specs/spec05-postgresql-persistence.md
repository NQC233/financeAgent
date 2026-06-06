# 阶段 5：PostgreSQL 持久化 Spec

## 1. 背景

- 当前阶段要解决的问题：
  - 阶段 4（FastAPI 服务化）已完成，对账核心能力通过 HTTP API 对外提供。但任务状态、文件元数据、对账结果等均保存在内存字典和临时文件系统中，服务重启后全部丢失。
  - AstrBot 插件层（阶段 6）需要通过任务 ID 查询历史对账结果、下载历史报告，当前内存方案无法支持。
  - 月度对账任务需要持久化存储，以支持按月份查询历史、对比趋势、长期归档。
  - 敏感字段（商户名、备注、账户名等）需要明文存储在数据库中以供对账使用，但需要在日志和 API 响应中脱敏。字段加密留待后续阶段。
  - 数据库迁移需可重复执行，支持从空库到完整表结构的幂等部署。

- 上一阶段已完成内容：
  - `docs/specs/spec04-fastapi-service.md` 已定义 FastAPI 服务化。
  - 当前 API 支持：创建任务、上传文件、提交余额、触发对账、查询状态、下载结果。
  - `src/finance_core/api/services.py` 使用内存字典 `_tasks: dict[str, TaskState]` 保存任务状态。
  - `src/finance_core/api/file_manager.py` 使用临时文件系统保存上传文件和结果文件。
  - `src/finance_core/api/schemas.py` 定义了 Pydantic 请求/响应模型。
  - `src/finance_core/models.py` 定义了核心数据模型：`SourceType`、`Direction`、`MatchLevel`、`TransactionRecord`、`MatchResult`、`MissingTransaction`、`BalanceSnapshot`、`BalanceCheckResult`、`RulesConfig` 等。

- 相关文档或代码：
  - `docs/requirement.md`（第 17 章、第 24 章）
  - `docs/roadmap.md`（阶段 5）
  - `docs/spec-template.md`
  - `docs/specs/spec01-local-reconcile-cli.md`
  - `docs/specs/spec02-reconcile-rules-account-mapping.md`
  - `docs/specs/spec03-balance-liability-monthly-report.md`
  - `docs/specs/spec3.5-credit-account-transfer-fee-rules.md`
  - `docs/specs/spec04-fastapi-service.md`
  - `src/finance_core/api/services.py`（内存任务状态管理）
  - `src/finance_core/api/schemas.py`（API 模型定义）
  - `src/finance_core/models.py`（核心数据模型）

## 2. 目标

- 本阶段完成后用户能做到什么：
  - 服务重启后，历史任务状态、文件元数据、标准化流水、匹配结果、漏记记录、月度报告均可通过数据库查询恢复。
  - 通过 API 按月份查询历史对账任务列表。
  - 通过 API 获取已完成任务的 JSON 摘要，即使服务重启后仍可访问。
  - 数据库迁移可从空库一键初始化，部署流程明确。
  - 现有 API 行为不变，仅将数据持久化层从内存切换到 PostgreSQL。

- 可观察的成功结果：
  - 启动服务 → 创建任务 → 上传文件 → 触发对账 → 停止服务 → 重启服务 → 通过 API 查询到之前的任务状态和结果。
  - 所有阶段 1 到 4 的 CLI 测试和 API 测试全部通过，行为无变化。
  - 数据库包含任务、文件、流水、匹配、漏记、报告等完整数据。
  - 日志和 API 响应不泄露数据库连接串和敏感字段原文。
  - 数据库迁移脚本可幂等执行。

## 3. 非目标

- 本阶段明确不做：
  - 不实现用户认证、多租户或权限控制；第一版假设单用户使用，但数据模型预留 `user_id` 字段。
  - 不实现字段级加密（商户名、备注、账户名等明文存储）；需求文档明确"金额保留，商户和备注脱敏或加密"只要求脱敏，加密留待后续阶段。
  - 不修改核心对账逻辑（`parsers.py`、`matching.py`、`rules.py`、`transaction_rules.py`、`exporters.py`、`reports.py`、`balances.py`）。
  - 不修改 CLI 入口，CLI 继续使用本地文件模式运行。
  - 不实现 LLM 总结与财务助理能力。
  - 不接入 AstrBot 插件或 NapCat。
  - 不实现数据库备份加密；备份策略留待阶段 9（部署与运维）。
  - 不修改 `src/finance_core/models.py` 中已有的 frozen dataclass 定义；数据库 ORM 模型为独立新增模块。

- 后续阶段再做：
  - 阶段 6：AstrBot 插件与 QQ 手动上传模式。
  - 阶段 7：定时提醒与月度流程固化。
  - 阶段 8：LLM 总结与财务助理能力。
  - 阶段 9：部署与运维（Docker Compose、数据库备份加密、日志轮转）。
  - 扩展：字段级加密、轻量 Web 管理页。

## 4. 输入与输出契约

### 4.1 输入

| 输入 | 类型 / 格式 | 来源 | 约束 |
| --- | --- | --- | --- |
| 数据库连接配置 | 环境变量或配置文件 | `FINANCE_CORE_DATABASE_URL` | 必填；格式 `postgresql+asyncpg://user:pass@host:port/dbname` |
| 任务创建请求 | `POST /api/v1/tasks` | API 客户端 | 同 spec04 |
| 文件上传请求 | `POST /api/v1/tasks/{task_id}/files` | API 客户端 | 同 spec04 |
| 余额提交请求 | `POST /api/v1/tasks/{task_id}/balance` | API 客户端 | 同 spec04 |
| 对账触发请求 | `POST /api/v1/tasks/{task_id}/reconcile` | API 客户端 | 同 spec04 |
| 历史查询请求 | `GET /api/v1/tasks?month={YYYY-MM}` | API 客户端 | 新增；按月份筛选任务 |

### 4.2 输出

| 输出 | 类型 / 格式 | 去向 | 验收标准 |
| --- | --- | --- | --- |
| 任务 CRUD 响应 | JSON | API 客户端 | 与 spec04 一致，新增 `user_id` 字段（默认值 `"default"`） |
| 任务列表响应 | JSON | `GET /api/v1/tasks` | 新增；返回任务列表，支持按月份筛选 |
| 数据库表 | PostgreSQL | 持久化存储 | 包含 `task`、`bill_file`、`transaction_record`、`transaction_match`、`missing_transaction`、`monthly_report` 六张核心表 |
| 迁移脚本 | SQL / Alembic | 数据库 | 幂等可重复执行 |
| 健康检查 | JSON | `GET /health` | 新增数据库连接状态检查 |

## 5. 设计与实现约束

### 5.1 技术选型

| 项目 | 选择 | 理由 |
| --- | --- | --- |
| ORM | SQLAlchemy 2.0（async）+ asyncpg | Python 生态成熟、异步支持、与 FastAPI 天然配合 |
| 迁移工具 | Alembic | SQLAlchemy 生态标准迁移工具 |
| 数据库驱动 | asyncpg | 高性能异步 PostgreSQL 驱动 |
| 数据库 | PostgreSQL 16+ | 需求文档明确要求 |
| 连接方式 | `postgresql+asyncpg://` | 异步驱动连接串 |

### 5.2 项目结构

新增 `src/finance_core/db/` 目录，将数据库层与 API 层和核心业务逻辑分离：

```text
src/finance_core/
├── __init__.py
├── api/                     # 不变
│   ├── app.py               # 微调：注入数据库依赖
│   ├── routers/tasks.py     # 修改：使用数据库操作替代内存字典
│   ├── schemas.py           # 微调：新增任务列表响应模型
│   ├── services.py          # 重构：使用数据库操作替代内存字典
│   ├── file_manager.py      # 不变（文件仍存临时目录）
│   └── config.py            # 修改：新增数据库配置
├── db/                      # 新增：数据库层
│   ├── __init__.py
│   ├── database.py           # 数据库引擎、会话管理、连接池
│   ├── models.py            # SQLAlchemy ORM 模型定义
│   ├── repositories.py       # 数据访问层（CRUD 操作）
│   └── migrations/           # Alembic 迁移目录
│       ├── env.py
│       ├── alembic.ini       # Alembic 配置（指向项目根目录）
│       └── versions/          # 迁移版本文件
│           └── 001_initial.py # 初始表结构迁移
├── cli.py                   # 不变
├── config.py                # 不变
├── exporters.py             # 不变
├── matching.py              # 不变
├── models.py                # 不变
├── parsers.py               # 不变
├── periods.py               # 不变
├── reports.py               # 不变
├── rules.py                 # 不变
├── transaction_rules.py     # 不变
└── balances.py              # 不变
```

测试结构：

```text
tests/
├── test_real_format_contract.py   # 不变
├── test_cli.py                    # 不变
├── test_spec02_rules.py           # 不变
├── test_spec03_balance_report.py  # 不变
├── test_spec35_credit_transfer.py  # 不变
├── test_api/                      # 修改：使用测试数据库
│   ├── conftest.py                # 修改：设置测试数据库
│   ├── test_tasks.py              # 修改：适配数据库操作
│   ├── test_file_upload.py        # 不变（文件操作不涉及数据库）
│   ├── test_reconcile.py          # 修改：适配数据库操作
│   └── test_privacy.py            # 不变
└── test_db/                       # 新增
    ├── __init__.py
    ├── conftest.py                # 测试数据库固件
    ├── test_models.py             # ORM 模型测试
    ├── test_repositories.py       # CRUD 操作测试
    └── test_migrations.py          # 迁移测试
```

### 5.3 数据库模型定义

#### `task` 表

月度核对任务表。对应 `services.py` 中的 `TaskState`。

```sql
CREATE TABLE task (
    id              SERIAL PRIMARY KEY,
    task_id         VARCHAR(32) NOT NULL UNIQUE,  -- 'tsk_20260603_a1b2c3'
    user_id         VARCHAR(64) NOT NULL DEFAULT 'default',
    month           VARCHAR(7) NOT NULL,            -- 'YYYY-MM'
    status          VARCHAR(20) NOT NULL DEFAULT 'created',
                    -- created | files_uploaded | reconciling | completed | failed
    balance_text    TEXT,                           -- 加密前暂存原文，后续版本加密
    rules_config    JSONB,                          -- 可选的自定义规则配置
    error_message   TEXT,                           -- 脱敏错误信息
    result_json     JSONB,                          -- 对账结果 JSON 摘要
    created_at      TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    completed_at    TIMESTAMP WITH TIME ZONE
);

CREATE INDEX idx_task_task_id ON task(task_id);
CREATE INDEX idx_task_user_month ON task(user_id, month);
CREATE INDEX idx_task_status ON task(status);
```

#### `bill_file` 表

账单文件表。对应 `services.py` 中的 `FileInfo`。

```sql
CREATE TABLE bill_file (
    id              SERIAL PRIMARY KEY,
    task_id         VARCHAR(32) NOT NULL REFERENCES task(task_id),
    file_id         VARCHAR(32) NOT NULL UNIQUE,   -- 'f_a1b2c3'
    role            VARCHAR(32) NOT NULL,
                    -- qianji_export | wechat | alipay | qianji_import_template
    detected_source VARCHAR(32) NOT NULL,
                    -- qianji_export | wechat | alipay | qianji_import_template
    filename        VARCHAR(255) NOT NULL,          -- 仅文件名，不含路径
    row_count       INTEGER NOT NULL DEFAULT 0,
    uploaded_at     TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_bill_file_task_id ON bill_file(task_id);
CREATE INDEX idx_bill_file_role ON bill_file(task_id, role);
```

**注意：** `bill_file` 表不存储文件绝对路径。文件实际存储路径仍由 `file_manager.py` 管理（临时目录 `{UPLOAD_DIR}/{task_id}/`），数据库只记录文件元数据。

#### `transaction_record` 表

标准化流水表。对账解析后的每条流水记录持久化存储。

```sql
CREATE TABLE transaction_record (
    id                  SERIAL PRIMARY KEY,
    task_id             VARCHAR(32) NOT NULL REFERENCES task(task_id),
    source              VARCHAR(32) NOT NULL,
                        -- qianji_export | wechat | alipay | qianji_import_template
    transaction_time    TIMESTAMP WITH TIME ZONE NOT NULL,
    amount              NUMERIC(18, 2) NOT NULL,
    direction           VARCHAR(16) NOT NULL,
                        -- income | expense | transfer | neutral
    account_name        VARCHAR(255) NOT NULL DEFAULT '',
    counterparty        VARCHAR(255) NOT NULL DEFAULT '',
    category            VARCHAR(128) NOT NULL DEFAULT '',
    subcategory         VARCHAR(128) NOT NULL DEFAULT '',
    description         TEXT NOT NULL DEFAULT '',
    special_type        VARCHAR(64) NOT NULL DEFAULT '普通消费',
    raw_data            JSONB,                      -- 原始行数据脱敏存储
    normalized_hash     VARCHAR(64),                 -- 流水去重哈希
    created_at          TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_txn_task_id ON transaction_record(task_id);
CREATE INDEX idx_txn_source ON transaction_record(task_id, source);
CREATE INDEX idx_txn_time ON transaction_record(task_id, transaction_time);
CREATE INDEX idx_txn_hash ON transaction_record(task_id, normalized_hash);
```

**敏感字段说明：**

| 字段 | 存储方式 | 理由 |
| --- | --- | --- |
| `account_name` | 明文 | 账户映射需要原文匹配 |
| `counterparty` | 明文 | 匹配和报告需要，日志脱敏 |
| `description` | 明文 | 匹配和分类需要，日志脱敏 |
| `raw_data` | JSONB（含原文） | 对账排查需要，仅数据库存储，日志不打印 |
| `amount` | 明文 | 金额核对核心数据，需求文档明确要求明文 |
| `category` / `subcategory` | 明文 | 分类统计需要 |

#### `transaction_match` 表

流水匹配结果表。每条匹配记录对应一条外部流水与零条或一条钱迹流水的匹配。

```sql
CREATE TABLE transaction_match (
    id                      SERIAL PRIMARY KEY,
    task_id                 VARCHAR(32) NOT NULL REFERENCES task(task_id),
    external_txn_id         INTEGER NOT NULL REFERENCES transaction_record(id),
    qianji_txn_id           INTEGER REFERENCES transaction_record(id),
                            -- NULL 表示未匹配
    match_level             VARCHAR(16) NOT NULL,
                            -- strong | medium | weak | unmatched
    match_reason            TEXT NOT NULL DEFAULT '',
    weak_match_candidates   JSONB,
                            -- 弱匹配候选列表 [{qianji_txn_id, reason}]
    created_at              TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_match_task_id ON transaction_match(task_id);
CREATE INDEX idx_match_level ON transaction_match(task_id, match_level);
CREATE INDEX idx_match_external ON transaction_match(external_txn_id);
CREATE INDEX idx_match_qianji ON transaction_match(qianji_txn_id);
```

#### `missing_transaction` 表

疑似漏记流水表。未匹配的外部流水经分类处理后进入此表。

```sql
CREATE TABLE missing_transaction (
    id                          SERIAL PRIMARY KEY,
    task_id                     VARCHAR(32) NOT NULL REFERENCES task(task_id),
    external_txn_id             INTEGER NOT NULL REFERENCES transaction_record(id),
    suggested_category          VARCHAR(128) NOT NULL DEFAULT '',
    suggested_subcategory       VARCHAR(128) NOT NULL DEFAULT '',
    suggested_account           VARCHAR(128) NOT NULL DEFAULT '',
    suggested_note              TEXT NOT NULL DEFAULT '',
    treatment_type               VARCHAR(64) NOT NULL DEFAULT 'normal_expense',
                                -- normal_expense | delayed_credit | credit_repayment |
                                -- transfer_candidate | fee_expense | zero_amount | manual_source
    export_status               VARCHAR(32) NOT NULL DEFAULT 'pending',
                                -- pending | exported | skipped
    created_at                  TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_missing_task_id ON missing_transaction(task_id);
CREATE INDEX idx_missing_treatment ON missing_transaction(task_id, treatment_type);
```

#### `monthly_report` 表

月度报告表。存储报告元数据和摘要统计。

```sql
CREATE TABLE monthly_report (
    id                  SERIAL PRIMARY KEY,
    task_id             VARCHAR(32) NOT NULL UNIQUE REFERENCES task(task_id),
    month               VARCHAR(7) NOT NULL,            -- 'YYYY-MM'
    summary_json        JSONB NOT NULL,                 -- 完整摘要 JSON
    missing_csv_path    VARCHAR(255) NOT NULL DEFAULT '',
                            -- 结果文件相对路径（文件名）
    report_md_path      VARCHAR(255) NOT NULL DEFAULT '',
                            -- 结果文件相对路径（文件名）
    expense_total       NUMERIC(18, 2),
    income_total        NUMERIC(18, 2),
    missing_count       INTEGER NOT NULL DEFAULT 0,
    missing_amount      NUMERIC(18, 2),
    created_at          TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_report_task_id ON monthly_report(task_id);
CREATE INDEX idx_report_month ON monthly_report(month);
```

### 5.4 ORM 模型（SQLAlchemy）

`src/finance_core/db/models.py` 使用 SQLAlchemy 2.0 声明式映射，与上述 DDL 一一对应：

- `Task` → `task` 表
- `BillFile` → `bill_file` 表
- `TransactionRecord` → `transaction_record` 表
- `TransactionMatch` → `transaction_match` 表
- `MissingTransaction` → `missing_transaction` 表
- `MonthlyReport` → `monthly_report` 表

ORM 模型使用 `Mapped` 和 `mapped_column` 类型注解风格，字段类型与 DDL 对应。

**注意：** ORM 模型与 `src/finance_core/models.py` 中的 frozen dataclass 是独立的。ORM 模型用于数据库持久化，dataclass 用于核心业务逻辑。两者之间通过 `repositories.py` 中的转换函数进行映射。

### 5.5 数据访问层（`repositories.py`）

`src/finance_core/db/repositories.py` 提供纯 CRUD 操作函数，每个函数接收 `AsyncSession` 参数：

```python
# 任务操作
async def create_task(db: AsyncSession, month: str, user_id: str = "default") -> Task
async def get_task_by_task_id(db: AsyncSession, task_id: str) -> Task | None
async def get_tasks_by_month(db: AsyncSession, month: str, user_id: str = "default") -> list[Task]
async def update_task_status(db: AsyncSession, task_id: str, status: str, error_message: str | None = None) -> Task
async def update_task_balance(db: AsyncSession, task_id: str, balance_text: str) -> Task
async def update_task_result(db: AsyncSession, task_id: str, result_json: dict) -> Task

# 文件操作
async def create_bill_file(db: AsyncSession, task_id: str, file_id: str, role: str, ...) -> BillFile
async def get_bill_files_by_task(db: AsyncSession, task_id: str) -> list[BillFile]
async def get_bill_file_by_role(db: AsyncSession, task_id: str, role: str) -> BillFile | None

# 流水操作
async def bulk_create_transaction_records(db: AsyncSession, task_id: str, records: list[TransactionRecord]) -> list[TransactionRecordDB]
async def get_transaction_records_by_task(db: AsyncSession, task_id: str, source: str | None = None) -> list[TransactionRecordDB]

# 匹配操作
async def bulk_create_matches(db: AsyncSession, task_id: str, matches: list[dict]) -> list[TransactionMatch]
async def get_matches_by_task(db: AsyncSession, task_id: str) -> list[TransactionMatch]

# 漏记操作
async def bulk_create_missing_transactions(db: AsyncSession, task_id: str, missing: list[dict]) -> list[MissingTransaction]
async def get_missing_transactions_by_task(db: AsyncSession, task_id: str) -> list[MissingTransaction]

# 报告操作
async def create_monthly_report(db: AsyncSession, task_id: str, ...) -> MonthlyReport
async def get_monthly_report_by_task(db: AsyncSession, task_id: str) -> MonthlyReport | None
async def get_monthly_report_by_month(db: AsyncSession, month: str, user_id: str = "default") -> MonthlyReport | None
```

### 5.6 services.py 重构

`src/finance_core/api/services.py` 从内存字典切换到数据库操作：

1. **移除内存字典 `_tasks`**，所有任务状态读写改为数据库操作。
2. **`create_task`** → 调用 `repositories.create_task`，数据库插入后返回。
3. **`upload_file`** → 调用 `repositories.create_bill_file` 记录文件元数据。
4. **`submit_balance`** → 调用 `repositories.update_task_balance` 保存余额文本。
5. **`trigger_reconcile`** → 对账完成后：
   - 调用 `repositories.bulk_create_transaction_records` 保存钱迹、微信、支付宝流水。
   - 调用 `repositories.bulk_create_matches` 保存匹配结果。
   - 调用 `repositories.bulk_create_missing_transactions` 保存漏记记录。
   - 调用 `repositories.create_monthly_report` 保存报告摘要。
   - 调用 `repositories.update_task_status` 更新任务为 `completed`。
6. **`get_task_status`** → 从数据库查询。
7. **`get_reconcile_result`** → 从数据库查询 `monthly_report.summary_json`。
8. **`get_result_file_path`** → 仍从文件系统读取，但文件路径从数据库获取。
9. **新增 `list_tasks`** → 调用 `repositories.get_tasks_by_month`，支持按月份查询历史任务。

路由层（`routers/tasks.py`）需提供数据库会话依赖注入：

```python
# src/finance_core/db/database.py
async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI 依赖注入：获取数据库会话。"""
    async with async_session_maker() as session:
        yield session
```

### 5.7 新增 API 端点

| 方法 | 路径 | 功能 | 请求参数 | 响应体 |
| --- | --- | --- | --- | --- |
| `GET` | `/tasks` | 列出任务 | `?month={YYYY-MM}`（可选） | `TaskListResponse` |

**`TaskListResponse`：**

```json
{
  "tasks": [
    {
      "task_id": "tsk_20260603_a1b2c3",
      "month": "2026-05",
      "status": "completed",
      "created_at": "2026-06-03T10:00:00+08:00",
      "completed_at": "2026-06-03T10:02:30+08:00"
    }
  ],
  "total": 1
}
```

### 5.8 API 响应模型变更

`TaskResponse` 新增 `user_id` 字段：

```json
{
  "task_id": "tsk_20260603_a1b2c3",
  "user_id": "default",
  "month": "2026-05",
  "status": "completed",
  "created_at": "2026-06-03T10:00:00+08:00",
  "updated_at": "2026-06-03T10:02:30+08:00",
  "completed_at": "2026-06-03T10:02:30+08:00",
  "error_message": null
}
```

`user_id` 当前固定为 `"default"`，为后续多用户扩展预留。

### 5.9 数据库生命周期管理

- **启动时：** 应用启动时建立数据库连接池，检查连接。
- **关闭时：** 应用关闭时释放连接池。
- **初始化：** 提供 `finance-core-db-init` CLI 命令执行迁移，创建表结构。
- **测试：** 测试使用独立测试数据库，每个测试函数在事务中运行并在结束后回滚。

```python
# src/finance_core/db/database.py

from sqlalchemy.ext.asyncio import create_async_engine, async_session_maker, AsyncSession
from finance_core.api.config import FINANCE_CORE_DATABASE_URL

engine = create_async_engine(FINANCE_CORE_DATABASE_URL, echo=False)
async_session_maker = async_session_maker(engine, expire_on_commit=False)
```

```python
# 应用生命周期（app.py lifespan 修改）

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    ensure_upload_dir()
    # 验证数据库连接
    async with engine.begin() as conn:
        await conn.run_sync(lambda _: None)  # 空操作，验证连接
    logger.info("API 服务启动 database=connected")
    yield
    # Shutdown
    await engine.dispose()
    cleaned = cleanup_expired_tasks()
    if cleaned > 0:
        logger.info("清理超期文件: %d 个任务目录", cleaned)
```

### 5.10 配置变更

`src/finance_core/api/config.py` 新增：

```python
FINANCE_CORE_DATABASE_URL: str = _env(
    "FINANCE_CORE_DATABASE_URL",
    "postgresql+asyncpg://finance:finance@localhost:5432/finance_core"
)
```

### 5.11 CLI 迁移命令

在 `pyproject.toml` 新增脚本入口：

```toml
[project.scripts]
finance-reconcile = "finance_core.cli:main"
finance-core-api = "finance_core.api.app:main"
finance-core-db-init = "finance_core.db.migrations:cli_init"
```

`finance-core-db-init` 命令行为：

1. 读取 `FINANCE_CORE_DATABASE_URL`。
2. 运行 Alembic 迁移，创建/更新所有表。
3. 输出迁移结果。
4. 失败时返回非零退出码。

### 5.12 对账流程的数据持久化时序

```
1. POST /tasks → 创建 task 记录（status=created）
2. POST /tasks/{task_id}/files → 创建 bill_file 记录（每个文件），更新 task.status
3. POST /tasks/{task_id}/balance → 更新 task.balance_text
4. POST /tasks/{task_id}/reconcile →
   a. 更新 task.status=reconciling
   b. 执行核心对账逻辑（纯内存计算，与现有一致）
   c. 批量插入 transaction_record（钱迹、微信、支付宝流水）
   d. 批量插入 transaction_match（匹配结果）
   e. 批量插入 missing_transaction（漏记记录）
   f. 插入 monthly_report（报告摘要）
   g. 更新 task.status=completed, task.result_json=摘要
   h. 清理原始文件（保留结果文件）
   i. 如果任何步骤失败：更新 task.status=failed, task.error_message=脱敏错误
```

### 5.13 错误处理要求

- 数据库连接失败时，API 启动失败并输出明确错误信息。
- 数据库操作异常统一捕获，转换为对应的 HTTP 状态码：
  - 唯一约束冲突 → `409 Conflict`
  - 外键约束失败 → `404 Not Found`（任务不存在）
  - 其他数据库异常 → `500 Internal Error`（脱敏后）
- 数据库异常信息不包含 SQL 语句、表名、连接串。
- 所有数据库操作使用事务，对账流程整体在一个事务中完成，失败时回滚数据库操作（文件系统操作不回滚，由清理策略处理）。

### 5.14 隐私与脱敏要求

以下要求与 spec04 一致，不因引入数据库而放松：

- **数据库存储：** `counterparty`（商户名）、`description`（备注）、`account_name`（账户名）明文存储，因为对账逻辑需要原文匹配。
- **日志脱敏：** 不打印数据库连接串（仅打印 host 和 port），不打印完整 SQL 语句（`echo=False`），不打印 `raw_data` JSONB 内容。
- **API 响应脱敏：** 与 spec04 一致，不包含商户名、备注、账户名、订单号、银行卡尾号。
- **错误信息脱敏：** 数据库异常信息不暴露给 API 客户端；所有异常统一脱敏后返回。

### 5.15 日志要求

在 spec04 基础上新增：

- `INFO`：数据库连接成功、迁移执行完成。
- `WARNING`：数据库连接慢、事务重试。
- `ERROR`：数据库连接失败、迁移失败、ORM 操作异常。
- 日志不包含数据库连接串（仅打印 host:port/dbname）。
- 日志不包含完整 SQL 语句（SQLAlchemy `echo=False`）。
- 日志不包含 `raw_data` JSONB 内容。

### 5.16 依赖新增

```
# pyproject.toml dependencies 新增
sqlalchemy[asyncio]>=2.0
asyncpg>=0.29
alembic>=1.13

# pyproject.toml dev dependencies 新增
pytest-asyncio>=0.23
```

### 5.17 Docker 开发环境（辅助但非阻塞）

提供 `docker-compose.dev.yml` 用于本地开发数据库：

```yaml
services:
  postgres:
    image: postgres:16
    environment:
      POSTGRES_USER: finance
      POSTGRES_PASSWORD: finance
      POSTGRES_DB: finance_core
    ports:
      - "5432:5432"
    volumes:
      - pgdata:/var/lib/postgresql/data

volumes:
  pgdata:
```

此文件不用于生产部署（阶段 9 负责），仅用于开发测试。

## 6. 测试计划

### 6.1 单元测试

- **`test_db/test_models.py`**
  - 每个 ORM 模型可创建、读取、更新。
  - 字段类型和约束正确（`task_id` 唯一、`status` 枚举值、外键关联）。
  - `task.task_id` 唯一约束违反抛出 `IntegrityError`。
  - `bill_file` 外键指向存在的 `task`。
  - `transaction_match.external_txn_id` 和 `qianji_txn_id` 外键正确。

- **`test_db/test_repositories.py`**
  - `create_task` 插入后 `get_task_by_task_id` 可查到。
  - `update_task_status` 正确更新状态和时间戳。
  - `get_tasks_by_month` 按月份筛选正确。
  - `create_bill_file` 插入后 `get_bill_files_by_task` 返回正确列表。
  - `get_bill_file_by_role` 按角色查询正确。
  - 重复上传同一角色文件抛出唯一约束异常。
  - `bulk_create_transaction_records` 批量插入流水记录。
  - `bulk_create_matches` 批量插入匹配记录。
  - `bulk_create_missing_transactions` 批量插入漏记记录。
  - `create_monthly_report` 和 `get_monthly_report_by_month` 正确。

- **`test_db/test_migrations.py`**
  - 从空数据库运行 `finance-core-db-init`，所有表创建成功。
  - 幂等执行：再次运行不报错。
  - 回滚测试：`alembic downgrade` 降级后表结构正确。

### 6.2 集成测试

- **`test_api/test_tasks.py`**（修改）
  - 创建任务 → 数据库中查到对应 `task` 记录。
  - 查询不存在的任务返回 `404`。
  - 任务状态流转正确，状态变更反映在数据库中。
  - 新增 `GET /api/v1/tasks` 按月份筛选任务列表。

- **`test_api/test_reconcile.py`**（修改）
  - 使用脱敏样例数据完成全流程对账：
    - 数据库中查到 `transaction_record` 记录。
    - 数据库中查到 `transaction_match` 记录。
    - 数据库中查到 `missing_transaction` 记录。
    - 数据库中查到 `monthly_report` 记录。
  - 服务重启后，`GET /tasks/{task_id}` 仍返回 `completed`。
  - 服务重启后，`GET /tasks/{task_id}/result` 仍返回 JSON 摘要。

- **`test_api/test_persistence.py`**（新增）
  - 创建任务 → 对账完成 → 停止服务 → 重新启动服务 → 通过 API 查询到之前的任务状态。
  - 按月份查询历史任务列表。
  - 数据库连接断开时 API 返回 `503 Service Unavailable`。

### 6.3 回归测试

- 所有现有 CLI 测试（`tests/test_cli.py`、`tests/test_spec02_rules.py`、`tests/test_spec03_balance_report.py`、`tests/test_spec35_credit_transfer.py`）必须通过，CLI 不受数据库影响。
- 所有现有 API 测试（`tests/test_api/`）必须通过，行为无变化。

### 6.4 真实文件只读验证

- 在本地启动 PostgreSQL 和 API 服务。
- 使用真实文件执行完整对账流程。
- 验证数据库中流水记录数量与解析结果一致。
- 验证匹配结果与 CLI 运行结果一致。
- 验证服务重启后仍可查询历史任务。
- 验证记录只保留脱敏统计，不保留文件内容。

### 6.5 不应进入仓库的文件或数据

- 真实钱迹、微信、支付宝账单。
- 真实余额文本。
- 数据库连接串、密码。
- 本地验证输出的真实报告、真实导入 CSV 和真实 JSON 摘要。
- `docker-compose.dev.yml` 中的密码仅用于开发，不用于生产。

## 7. 验收 Checklist

- [ ] Spec 已经用户确认。
- [ ] 实现严格遵循本 Spec，没有扩大范围到 AstrBot、LLM、认证、字段加密或 Web 管理页。
- [ ] 数据库迁移可从空库一键执行（`finance-core-db-init`）。
- [ ] 迁移幂等执行不报错。
- [ ] 服务启动时验证数据库连接，连接失败时给出明确错误。
- [ ] 所有 API 端点从内存字典切换到数据库操作，行为与 spec04 一致。
- [ ] `POST /api/v1/tasks` 创建任务后数据库中存在对应记录。
- [ ] `POST /api/v1/tasks/{task_id}/files` 上传文件后数据库中存在 `bill_file` 记录。
- [ ] `POST /api/v1/tasks/{task_id}/balance` 提交余额后数据库中 `balance_text` 已更新。
- [ ] `POST /api/v1/tasks/{task_id}/reconcile` 对账完成后数据库中存在 `transaction_record`、`transaction_match`、`missing_transaction`、`monthly_report` 记录。
- [ ] `GET /api/v1/tasks` 新增按月份查询历史任务。
- [ ] `GET /api/v1/tasks/{task_id}` 服务重启后仍返回正确任务状态。
- [ ] `GET /api/v1/tasks/{task_id}/result` 服务重启后仍返回 JSON 摘要。
- [ ] `TaskResponse` 新增 `user_id` 字段，默认值 `"default"`。
- [ ] CLI `finance-reconcile` 行为不变，不依赖数据库。
- [ ] 现有 CLI 测试全部通过。
- [ ] 现有 API 测试全部通过（适配数据库后）。
- [ ] 新增数据库模型、仓储、迁移测试通过。
- [ ] 新增持久化集成测试通过（服务重启后查询）。
- [ ] 日志不泄露数据库连接串、SQL 语句、`raw_data` 内容。
- [ ] API 响应不含商户名、备注、账户名、订单号、银行卡尾号、绝对路径。
- [ ] 没有提交真实账单、密钥、数据库密码等敏感信息。
- [ ] Codex review 通过。
- [ ] `docs/checklist.md` 已更新。

## 8. 交付说明

- 实现分支：本 Spec 确认后，在当前工作树或用户指定的隔离 worktree 中实施。
- 主要提交：本 Spec 仅定义实施范围；实现提交在下一阶段按中文提交规范产生。
- 验证命令与结果：
  - 数据库初始化：`finance-core-db-init`
  - API 启动：`uvicorn finance_core.api.app:app --port 8900`
  - 数据库测试：`pytest tests/test_db/ -v`
  - API 测试：`pytest tests/test_api/ -v`
  - CLI 回归测试：`pytest tests/ -v`
  - 持久化集成测试：`pytest tests/test_api/test_persistence.py -v`
  - 本地数据库：`docker compose -f docker-compose.dev.yml up -d postgres`
- 已知限制：
  - `user_id` 当前固定为 `"default"`，多用户数据隔离待后续阶段实现。
  - 敏感字段（商户名、备注、账户名）明文存储在数据库中，字段级加密待后续阶段实现。
  - 原始账单文件仍存储在临时文件系统中，不在数据库中存储二进制内容。文件清理策略与 spec04 一致。
  - 数据库备份加密策略留待阶段 9（部署与运维）。
  - CLI 模式不使用数据库，继续使用本地文件模式运行，不受本阶段影响。