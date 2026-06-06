# 阶段 6：AstrBot 插件与 QQ 手动上传模式 Spec

## 1. 背景

- 当前阶段要解决的问题：
  - 阶段 1 到阶段 5 已完成本地 CLI 闭环、规则增强、余额核对与月度报告、信用账户与手续费规则、FastAPI 服务化、PostgreSQL 持久化。核心对账能力已通过 HTTP API 对外提供，数据持久化已完成。
  - 但目前用户只能通过 API 或 CLI 使用对账功能，无法通过 QQ 直接交互。
  - 需要开发 AstrBot 插件作为轻量消息层，接收 QQ 文件和余额文本，调用 `finance-core` 服务完成对账，返回结果给用户。
  - AstrBot 当前使用容器化部署在服务器上（NapCat + AstrBot），`finance-core` 服务将来也可以部署在同一服务器或同一 Docker 网络中。

- 上一阶段已完成内容：
  - `docs/specs/spec05-postgresql-persistence.md` 已定义 PostgreSQL 持久化。
  - `src/finance_core/api/` 下完整 FastAPI 服务，支持创建任务、上传文件、提交余额、触发对账、下载结果、查询任务状态。
  - `src/finance_core/db/` 下完整数据库层，支持任务、文件、流水、匹配、漏记、报告的 CRUD 操作。
  - API 端点基础路径 `/api/v1`，端口默认 `8900`。
  - 文件上传使用 `multipart/form-data`，文件保存到临时目录，对账完成后删除原始文件。
  - 任务状态流转：`created` → `files_uploaded` → `reconciling` → `completed` / `failed`。

- 相关文档或代码：
  - `docs/requirement.md`（第 6–7 章、第 13 章、第 14 章、第 15 章、第 22 章、第 23 章）
  - `docs/roadmap.md`（阶段 6）
  - `docs/spec-template.md`
  - `docs/specs/spec04-fastapi-service.md`
  - `docs/specs/spec05-postgresql-persistence.md`
  - `src/finance_core/api/` 全部模块
  - AstrBot 官方文档：https://docs.astrbot.app/en/dev/star/guides/simple.html
  - AstrBot 消息事件：https://docs.astrbot.app/en/dev/star/guides/listen-message-event.html
  - AstrBot 发送消息：https://docs.astrbot.app/en/dev/star/guides/send-message.html
  - AstrBot 插件配置：https://docs.astrbot.app/en/dev/star/guides/plugin-config.html

## 2. 目标

- 本阶段完成后用户能做到什么：
  - 用户在 QQ 中通过私聊向机器人发送账单文件（钱迹导出 CSV、微信 XLSX、支付宝 CSV、钱迹导入模板 CSV），插件自动识别文件来源并上传到 `finance-core` 服务。
  - 用户在 QQ 中发送余额文本，插件解析并提交到 `finance-core` 服务。
  - 用户在 QQ 中使用 `/对账` 命令触发对账，获得简要摘要、钱迹导入 CSV 文件和月度 Markdown 报告。
  - 用户在 QQ 中使用 `/状态` 命令查询当前对账任务状态。
  - 用户缺失文件或余额时，插件能提示下一步操作。

- 可观察的成功结果：
  - AstrBot 插件成功加载，在 QQ 私聊中响应命令和文件消息。
  - 完整对账流程可通过 QQ 交互完成：发送文件 → 发送余额 → 触发对账 → 接收摘要和文件。
  - 插件层不包含任何核心对账逻辑，仅负责消息转发和 API 调用。
  - 真实原始文件不在插件目录中长期保存。

## 3. 非目标

- 本阶段明确不做：
  - 不实现定时提醒功能（阶段 7 负责）。
  - 不修改 `finance-core` 核心服务和 API，仅作为调用方使用现有 API。
  - 不实现加密 ZIP 解压（微信/支付宝邮箱导出的加密压缩包需用户自行解压后上传）。
  - 不实现群聊对账（第一版仅支持私聊）。
  - 不实现 LLM 总结与财务助理能力（阶段 8 负责）。
  - 不实现 Web 管理页（扩展阶段负责）。
  - 不实现多用户数据隔离（第一版固定 `user_id=default`）。
  - 不实现自动余额识别或其他智能解析（余额由用户按格式输入）。
  - 不在插件中实现核心对账逻辑的任何部分。

- 后续阶段再做：
  - 阶段 7：定时提醒与月度流程固化。
  - 阶段 8：LLM 总结与财务助理能力。
  - 阶段 9：部署与运维（Docker Compose 编排、生产配置）。
  - 扩展阶段：卡片消息、群聊支持、邮箱自动收信。

## 4. 输入与输出契约

### 4.1 输入

| 输入 | 类型 / 格式 | 来源 | 约束 |
| --- | --- | --- | --- |
| QQ 文件消息 | CSV / XLSX 文件 | 用户私聊发送 | 4 种角色：钱迹导出、微信、支付宝、钱迹导入模板；插件自动识别角色或用户指定 |
| QQ 文本消息 | 余额文本 | 用户私聊发送 | 格式："本月实际余额：\n总资产：12800.50\n微信余额：230.00\n..." |
| `/对账` 命令 | 命令 | 用户私聊发送 | 触发对账，前提是所有必要文件已上传 |
| `/对账 2026-05` 命令 | 命令带参数 | 用户私聊发送 | 指定月份对账 |
| `/状态` 命令 | 命令 | 用户私聊发送 | 查询当前任务状态 |
| `/取消` 命令 | 命令 | 用户私聊发送 | 取消当前进行中的任务 |
| `/帮助` 命令 | 命令 | 用户私聊发送 | 显示使用说明 |
| finance-core API | HTTP | 本地或同网络服务 | 已有完整 API（spec04、spec05） |

### 4.2 输出

| 输出 | 类型 / 格式 | 去向 | 验收标准 |
| --- | --- | --- | --- |
| 文件接收确认 | QQ 文本消息 | 用户私聊 | 显示识别到的文件角色和行数 |
| 余额接收确认 | QQ 文本消息 | 用户私聊 | 显示识别到的账户数量和负债数量 |
| 对账摘要 | QQ 文本消息 | 用户私聊 | 包含月份、流水统计、匹配统计、漏记统计、余额核对结果（脱敏） |
| 钱迹导入 CSV | QQ 文件消息 | 用户私聊 | 与 API 下载的文件格式完全一致 |
| 月度报告 Markdown | QQ 文件消息 | 用户私聊 | 与 API 下载的文件格式完全一致 |
| 任务状态信息 | QQ 文本消息 | 用户私聊 | 显示当前任务 ID、月份、状态、已上传文件角色列表 |
| 错误提示 | QQ 文本消息 | 用户私聊 | 脱敏错误信息，不包含敏感原文 |
| 使用帮助 | QQ 文本消息 | 用户私聊 | 列出所有命令和用法 |

## 5. 设计与实现约束

### 5.1 项目结构

AstrBot 插件作为独立 Python 包，与 `finance-core` 分离，放在项目根目录的 `astrbot_plugin/` 下：

```text
astrbot_plugin/
├── main.py                    # 插件入口，Star 类定义
├── _conf_schema.json          # AstrBot 插件配置 Schema
├── metadata.yaml              # 插件元数据
├── finance_core_client.py     # finance-core HTTP API 客户端
├── session_manager.py         # 用户会话状态管理
├── message_formatter.py        # 摘要格式化、帮助文本
└── __init__.py
```

插件不在 `src/finance_core/` 内，是独立模块，通过 HTTP 调用 `finance-core` 服务。

### 5.2 AstrBot 插件元数据

`metadata.yaml`：

```yaml
name: finance_reconcile
display_name: 财务核对助手
description: 个人财务对账机器人插件 — 支持通过 QQ 上传账单、提交余额、触发对账并获取结果
version: 0.1.0
author: finance-agent
astrbot_version: ">=3.5"
support_platforms:
  - aiocqhttp
repo: ""
```

### 5.3 插件配置 Schema

`_conf_schema.json`：

```json
{
  "finance_core_url": {
    "type": "string",
    "description": "finance-core 服务地址",
    "hint": "例如 http://localhost:8900 或 http://finance-core:8900（Docker 网络）",
    "default": "http://localhost:8900"
  },
  "finance_core_timeout": {
    "type": "int",
    "description": "API 请求超时（秒）",
    "hint": "对账计算可能耗时较长，建议不低于 120 秒",
    "default": 180
  }
}
```

### 5.4 插件类定义

`main.py` 核心结构：

```python
from astrbot.api.event import filter, AstrMessageEvent
from astrbot.api.star import Context, Star
from astrbot.api import logger
from astrbot.api.message_components import File, Plain

class FinanceReconcilePlugin(Star):
    def __init__(self, context: Context, config: dict):
        super().__init__(context)
        self.config = config
        self.client = FinanceCoreClient(
            base_url=config.get("finance_core_url", "http://localhost:8900"),
            timeout=config.get("finance_core_timeout", 180),
        )
        self.session_manager = SessionManager()

    @filter.command_group("对账")
    async def reconcile_group(self, event: AstrMessageEvent):
        """财务核对相关命令"""
        pass

    @reconcile_group.command("开始")
    async def reconcile_start(self, event: AstrMessageEvent, month: str = ""):
        """开始对账任务。用法: /对账 开始 [YYYY-MM]"""
        ...

    @reconcile_group.command("状态")
    async def reconcile_status(self, event: AstrMessageEvent):
        """查询当前对账任务状态。用法: /对账 状态"""
        ...

    @reconcile_group.command("余额")
    async def reconcile_balance(self, event: AstrMessageEvent):
        """提交余额文本。用法: /对账 余额\n本月实际余额：\n总资产：12800.50\n微信余额：230.00\n..."""
        ...

    @reconcile_group.command("执行")
    async def reconcile_execute(self, event: AstrMessageEvent):
        """触发对账计算。用法: /对账 执行"""
        ...

    @reconcile_group.command("取消")
    async def reconcile_cancel(self, event: AstrMessageEvent):
        """取消当前任务。用法: /对账 取消"""
        ...

    @filter.event_message_type(filter.EventMessageType.ALL)
    async def on_file_message(self, event: AstrMessageEvent):
        """监听文件消息，自动识别并上传账单文件"""
        ...

    async def terminate(self):
        """插件卸载时清理资源"""
        ...
```

### 5.5 会话状态管理

`session_manager.py` 管理每个用户（QQ 号）的会话状态：

```python
@dataclass
class UserSession:
    user_id: str                # QQ 号
    task_id: str | None         # 当前任务 ID
    month: str | None           # 当前任务月份
    status: str                 # 任务状态: idle | created | files_uploaded | reconciling | completed | failed
    uploaded_roles: set[str]    # 已上传文件角色集合
    balance_submitted: bool     # 是否已提交余额
    created_at: datetime        # 会话创建时间
```

会话为内存管理，不持久化。服务重启后会话丢失，用户需重新创建任务。

**会话策略：**
- 每个用户同时只维护一个活跃会话。
- 用户发送 `/对账 开始` 创建新会话（覆盖旧会话）。
- 对账完成后会话自动归档，用户可开始新任务。
- 超过 24 小时未操作的会话自动清理。

### 5.6 finance-core API 客户端

`finance_core_client.py` 封装所有与 `finance-core` 服务的 HTTP 交互：

```python
class FinanceCoreClient:
    def __init__(self, base_url: str, timeout: int = 180):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    async def create_task(self, month: str) -> dict: ...
    async def upload_file(self, task_id: str, filename: str, content: bytes, role: str | None = None) -> dict: ...
    async def submit_balance(self, task_id: str, balance_text: str) -> dict: ...
    async def trigger_reconcile(self, task_id: str, rules_config: dict | None = None) -> dict: ...
    async def get_task_status(self, task_id: str) -> dict | None: ...
    async def get_task_result(self, task_id: str) -> dict | None: ...
    async def download_result_file(self, task_id: str, file_id: str) -> bytes | None: ...
    async def list_tasks(self, month: str | None = None) -> dict: ...

    async def health_check(self) -> bool: ...
```

使用 `httpx` AsyncClient 发起请求。对账可能耗时较长（大文件解析），`trigger_reconcile` 的超时使用配置项 `finance_core_timeout`（默认 180 秒）。

### 5.7 文件消息处理流程

```text
用户发送文件
  ↓
on_file_message 事件触发
  ↓
检查是否有活跃会话
  ↓ 无活跃会话
  自动创建任务（月份从文件名推断或使用当前月上月）
  ↓ 有活跃会话且 status=created|files_uploaded
  下载文件到临时目录
  ↓
调用 finance-core upload_file API
  ↓ 上传成功
  更新会话 uploaded_roles
  回复：✅ 已接收 {role} 账单（{row_count} 行），还需上传：{missing_roles}
  ↓ 上传失败
  回复：❌ 文件识别失败：{sanitized_error}
```

**文件下载方式：**

AstrBot 的 `File` 消息组件提供 `file`（本地路径）和 `url`（HTTP URL）两种方式获取文件内容：

1. 如果 `File.file` 非空，直接读取本地路径。
2. 如果 `File.url` 非空且 `File.file` 为空，通过 HTTP 下载 URL 获取内容。
3. 如果两者都为空，回复用户文件获取失败。

**文件来源自动识别：**

上传文件时 `role` 参数传 `None`，由 `finance-core` 服务自动检测文件来源类型（钱迹导出、微信、支付宝、钱迹导入模板）。

### 5.8 余额文本处理流程

```text
用户发送 /对账 余额\n本月实际余额：\n总资产：12800.50\n微信余额：230.00\n...
或用户发送 /对账 余额 后再发送余额文本（下一条消息）
  ↓
检查是否有活跃会话且 status=created|files_uploaded
  ↓
提取余额文本
  ↓
调用 finance-core submit_balance API
  ↓ 提交成功
  更新会话 balance_submitted=True
  回复：✅ 已提交余额（{account_count} 个资产账户，{liability_count} 个负债账户）
  ↓ 提交失败
  回复：❌ 余额解析失败，请检查格式。正确格式示例：...
```

### 5.9 对账触发与结果返回流程

```text
用户发送 /对账 执行
  ↓
检查是否有活跃会话且 status=files_uploaded
  ↓ 缺少文件
  回复：❌ 还缺少以下文件：{missing_roles}，请先上传
  ↓ 所有文件齐全
  调用 finance-core trigger_reconcile API
  ↓ 对账成功（status=completed）
  1. 回复文本摘要（脱敏）
  2. 下载 missing_csv → 发送文件消息
  3. 下载 report_md → 发送文件消息
  ↓ 对账失败
  回复：❌ 对账失败：{sanitized_error}
```

**文本摘要格式：**

```text
📊 {month} 月对账完成

钱迹流水：{qianji_filtered} 条
微信流水：{wechat_filtered} 条
支付宝流水：{alipay_filtered} 条

强匹配：{strong} 条 | 中匹配：{medium} 条
弱匹配：{weak} 条 | 未匹配：{unmatched} 条

疑似漏记：{missing_count} 笔，总金额 ¥{missing_total}

已发送钱迹导入 CSV 和月度报告，请查收。
```

**余额核对结果（如已提交余额）：**

```text
💰 余额核对：{status}
总资产核对：¥{total_assets}（账面 ¥{ledger_estimate}，差异 ¥{difference}）
```

### 5.10 命令总览

| 命令 | 功能 | 前提条件 |
| --- | --- | --- |
| `/对账 开始 [月份]` | 创建对账任务，默认使用上月 | 无活跃会话或覆盖旧会话 |
| `/对账 状态` | 查询当前任务状态 | 有活跃会话 |
| `/对账 余额` | 提交余额文本 | 有活跃会话且状态为 created/files_uploaded |
| `/对账 执行` | 触发对账计算 | 有活跃会话且所有必要文件已上传 |
| `/对账 取消` | 取消当前任务 | 有活跃会话 |
| `/帮助` | 显示使用说明 | 无 |

**文件消息不需要命令前缀：** 用户直接发送文件，插件自动识别并上传到当前活跃会话。

### 5.11 与 finance-core 服务的连接

- 插件通过 HTTP 调用 `finance-core` API，两者可部署在同一 Docker 网络或同一服务器。
- 插件启动时检查 `finance-core` 健康状态（`GET /health`），如果服务不可用，所有命令返回错误提示。
- API 基础路径：`{FINANCE_CORE_URL}/api/v1`。
- 文件上传使用 `multipart/form-data`。
- 所有 API 错误信息进行脱敏处理后再返回给用户。

### 5.12 错误处理要求

- `finance-core` 服务不可用时，回复明确提示：`❌ 对账服务暂时不可用，请稍后重试。`
- API 返回 `415` 错误（文件格式不识别）时，回复：`❌ 无法识别文件类型，请确认发送的是钱迹导出、微信或支付宝账单。`
- API 返回 `409` 错误（重复上传）时，回复：`❌ 该类型文件已上传，如需重新上传请先取消当前任务。`
- API 返回 `500` 错误时，回复：`❌ 对账处理失败，请稍后重试或联系管理员。`，不暴露内部错误详情。
- 插件自身异常（文件下载失败、网络超时等）统一捕获，回复脱敏后的错误信息。
- 不在 QQ 消息中暴露 API 请求/响应中的敏感字段（商户名、备注、账户名、订单号、银行卡尾号、余额具体数值）。

### 5.13 隐私与脱敏要求

- QQ 消息中不包含：
  - 原始账单完整内容。
  - 完整商户名、备注、账户名、订单号、银行卡尾号。
  - 用户完整余额文本原文。
  - API 请求/响应中的原始文件路径或连接串。
  - finance-core 服务内部错误堆栈。
- QQ 消息中允许包含：
  - 任务 ID、月份、状态。
  - 统计数字（流水数量、匹配数量、金额合计）。
  - 文件接收确认（角色、行数）。
  - 对账摘要中的汇总金额。
  - 脱敏后的错误提示。

### 5.14 日志要求

- 使用 AstrBot 提供的 `astrbot.api.logger`。
- 日志级别：
  - `INFO`：任务创建、文件上传、对账触发、对账完成。
  - `WARNING`：文件格式不匹配、服务连接异常、会话超时。
  - `ERROR`：API 调用失败、文件下载失败、内部异常。
- 日志脱敏：不打印商户名、备注、账户名、余额原文、API 响应中的敏感字段。

### 5.15 依赖新增

```
# astrbot_plugin/requirements.txt 或 pyproject.toml
httpx>=0.27
```

- `httpx`：异步 HTTP 客户端，用于调用 `finance-core` API。
- AstrBot 相关依赖由 AstrBot 环境提供，不重复声明。

### 5.16 不修改的模块

- `src/finance_core/` 下所有模块不变。AstrBot 插件是纯消费者，仅通过 HTTP API 调用 `finance-core` 服务。
- `tests/` 下所有现有测试不变。

## 6. 测试计划

### 6.1 单元测试

- **`tests/test_astrbot_plugin/test_finance_core_client.py`**
  - `FinanceCoreClient.create_task` 请求正确、响应解析正确。
  - `FinanceCoreClient.upload_file` 文件上传请求正确。
  - `FinanceCoreClient.submit_balance` 余额文本提交正确。
  - `FinanceCoreClient.trigger_reconcile` 对账触发请求正确。
  - `FinanceCoreClient.health_check` 服务可用/不可用返回正确。
  - 所有方法在 API 返回错误时正确处理并抛出异常。
  - 使用 `httpx` 的 `AsyncMockTransport` 或 `respx` mock HTTP 响应。

- **`tests/test_astrbot_plugin/test_session_manager.py`**
  - 创建新会话返回正确状态。
  - 同一用户重复创建会话覆盖旧会话。
  - 更新会话状态正确。
  - 超时会话清理正确。
  - 无活跃会话时查询返回 None。

### 6.2 集成测试

- **`tests/test_astrbot_plugin/test_plugin_flow.py`**
  - **完整流程测试**（需要运行中的 `finance-core` 服务）：
    1. 创建任务 → 上传脱敏样例文件 → 提交余额 → 触发对账 → 获取摘要和文件。
    2. 断言 QQ 回复消息包含关键统计信息。
  - **缺少文件时触发对账**：回复包含缺失文件角色提示。
  - **重复文件上传**：回复包含冲突提示。
  - **服务不可用**：回复包含服务不可用提示。

- 由于 AstrBot 插件依赖 AstrBot 运行时环境，集成测试可采用以下方式之一：
  1. **Mock 方式**：Mock `AstrMessageEvent` 和 `FinanceCoreClient`，测试插件逻辑。
  2. **API 级别测试**：只测试 `FinanceCoreClient` 与真实 `finance-core` 服务的交互，跳过 AstrBot 消息处理。
  3. **手动端到端测试**：在服务器上部署 AstrBot + NapCat + finance-core，实际通过 QQ 交互验证。

### 6.3 真实文件只读验证

- 在服务器上启动 AstrBot + NapCat + finance-core 完整环境。
- 通过 QQ 私聊发送真实账单文件，验证完整对账流程。
- 验证返回的 CSV 和报告与 CLI/API 运行结果一致。
- 验证真实文件不在 AstrBot 插件目录中长期保存。
- 验证完成后删除真实测试文件，不提交到仓库。

### 6.4 不应进入仓库的文件或数据

- 真实钱迹、微信、支付宝账单。
- 真实余额文本。
- QQ 号、API 密钥、数据库连接串。
- `.env` 文件或其他包含敏感配置的文件。
- 本地验证输出的真实报告、真实导入 CSV 和真实 JSON 摘要。

## 7. 验收 Checklist

- [ ] Spec 已经用户确认。
- [ ] 实现严格遵循本 Spec，没有扩大范围到定时提醒、LLM 总结、群聊支持或核心对账逻辑。
- [ ] AstrBot 插件可成功加载，不报错。
- [ ] `/对账 开始` 命令正确创建任务并返回任务 ID 和月份。
- [ ] 发送 QQ 文件消息后插件自动识别文件、上传到 finance-core，返回确认信息。
- [ ] `/对账 余额` 命令正确提交余额文本到 finance-core。
- [ ] `/对账 执行` 命令触发对账，返回脱敏摘要和结果文件。
- [ ] `/对账 状态` 命令正确显示任务状态和已上传文件列表。
- [ ] `/对账 取消` 命令正确取消任务。
- [ ] `/帮助` 命令显示完整使用说明。
- [ ] 缺少文件时触发对账提示缺失文件角色。
- [ ] finance-core 服务不可用时返回明确错误提示。
- [ ] QQ 消息不包含敏感原文（商户名、备注、账户名、余额文本、文件路径）。
- [ ] 真实原始文件不在插件目录中长期保存。
- [ ] 插件层不包含核心对账逻辑，仅通过 HTTP 调用 finance-core API。
- [ ] `FinanceCoreClient` 单元测试通过。
- [ ] `SessionManager` 单元测试通过。
- [ ] 现有 finance-core 测试全部通过（不受插件影响）。
- [ ] 没有提交真实账单、QQ 号、密钥等敏感信息。
- [ ] Codex review 通过。
- [ ] `docs/checklist.md` 已更新。

## 8. 交付说明

- 实现分支：本 Spec 确认后，在当前工作树或用户指定的隔离 worktree 中实施。
- 主要提交：本 Spec 仅定义实施范围；实现提交在下一阶段按中文提交规范产生。
- 验证命令与结果：
  - 插件单元测试：`pytest tests/test_astrbot_plugin/ -v`
  - finance-core 回归测试：`pytest tests/ -v`（不受影响）
  - 手动端到端验证：QQ 私聊发送文件和命令，验证完整流程
- 已知限制：
  - 会话状态保存在内存中，AstrBot 重启后会话丢失，用户需重新创建任务。
  - 第一版仅支持 QQ 私聊，不支持群聊对账。
  - 第一版固定 `user_id=default`，不支持多用户数据隔离。
  - 加密 ZIP 文件需用户自行解压后上传，插件不支持密码输入和 ZIP 解压。
  - 文件从 QQ 下载到临时目录后上传到 finance-core，临时文件在处理完成后删除。
  - 对账过程为同步等待，大文件可能耗时较长（最长 180 秒），期间用户需等待回复。