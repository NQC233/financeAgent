# 第三阶段：余额、负债与月度报告 Spec

## 1. 背景

- 当前阶段要解决的问题：前两阶段已经能通过本地 CLI 完成钱迹、微信、支付宝账单对账，并通过规则配置增强账户映射、分类建议、特殊流水策略和弱匹配说明。但当前报告仍停留在「对账过程统计」，还不能承接用户每月实际余额、花呗 / 京东白条 / 美团月付等负债输入，也不能形成固定的月度财务报告结构。
- 上一阶段已完成内容：
  - `docs/specs/spec01-local-reconcile-cli.md` 已定义本地对账 CLI 闭环。
  - `docs/specs/spec02-reconcile-rules-account-mapping.md` 已定义规则配置、账户映射、分类建议、特殊流水策略和弱匹配候选。
  - `finance-reconcile reconcile` 已能生成疑似漏记 CSV、Markdown 报告和 JSON 摘要。
  - 当前实现不接入 AstrBot、FastAPI、PostgreSQL 和 LLM，适合继续在本地 CLI 层补齐月报能力。
- 相关文档或代码：
  - `docs/requirement.md`
  - `docs/roadmap.md`
  - `docs/spec-template.md`
  - `docs/specs/spec01-local-reconcile-cli.md`
  - `docs/specs/spec02-reconcile-rules-account-mapping.md`
  - `docs/real-bill-format-contract.md`
  - `src/finance_core/cli.py`
  - `src/finance_core/models.py`
  - `src/finance_core/parsers.py`
  - `src/finance_core/reports.py`
  - `tests/test_cli.py`
  - `tests/test_spec02_rules.py`

## 2. 目标

- 本阶段完成后用户能做到什么：
  - 在本地 CLI 对账时额外提供一段实际余额文本或余额文本文件。
  - 在同一份输入中记录总资产、各资产账户余额，以及花呗、京东白条、美团月付等负债余额。
  - 得到结构固定、可长期归档的月度 Markdown 财务报告，而不是只有对账过程报告。
  - 在报告中看到总资产余额核对结果、疑似漏记金额、负债摘要、消费结构、收入支出汇总、月度结余率和异常提示。
  - 在没有配置 LLM 的情况下，仍能得到完整的基础月报。
  - 使用钱迹专业版导出的本月账单 CSV 作为钱迹输入，只要包含既有核心字段，就能被解析和统计；专业版新增字段不得破坏现有解析。
- 可观察的成功结果：
  - CLI 新增可选参数 `--balance-text` 和 `--balance-file`，二者最多传入一个；未传入时仍能运行旧版对账命令。
  - 输出目录继续生成：
    - `missing-qianji-import-YYYY-MM.csv`
    - `reconcile-report-YYYY-MM.md`
    - `summary-YYYY-MM.json`
  - 当提供余额输入时，`reconcile-report-YYYY-MM.md` 新增或固定包含以下章节：
    - `## 月度总览`
    - `## 余额核对`
    - `## 负债摘要`
    - `## 收入支出`
    - `## 消费结构`
    - `## 异常提醒`
    - `## 疑似漏记流水`
    - `## 对账明细`
    - `## 已知限制`
  - `summary-YYYY-MM.json` 新增 `balance_check`、`liability_summary`、`cashflow_summary`、`spending_by_category`、`saving_rate` 和 `alerts`，且不包含完整余额原文、真实账户名、商户名、备注和绝对路径。
  - 总资产差异、负债合计、收入合计、支出合计、净结余和结余率全部使用 `Decimal` 或等价定点小数计算，不使用浮点数。

## 3. 非目标

- 本阶段明确不做：
  - 不接入 AstrBot、NapCat、QQ 消息、文件收发或定时提醒。
  - 不启动 FastAPI 服务，不设计 HTTP API。
  - 不接入 PostgreSQL，不做持久化数据表。
  - 不接入 LLM，不生成 AI 总结建议，不调用联网模型解释消费。
  - 不自动读取钱迹 App 余额，不调用钱迹 API，不自动修改钱迹账本。
  - 不解析京东白条、美团月付或花呗结构化账单，只接收用户手动输入的负债余额。
  - 不做跨月趋势图、不做年度报告、不做预算管理。
  - 不提交用户真实余额文本、真实账户名、真实账单文件、真实输出报告或本机私人路径。
  - 不把钱迹专业版的账单图片 URL、关联账单 ID、记账者等字段输出到报告、JSON 摘要或日志。
- 后续阶段再做：
  - 阶段 4：FastAPI 服务化。
  - 阶段 5：PostgreSQL 持久化。
  - 阶段 6：AstrBot 插件与 QQ 手动上传模式。
  - 阶段 7：定时提醒与月度流程固化。
  - 阶段 8：LLM 总结与财务助理能力。

## 4. 输入与输出契约

### 输入

| 输入 | 类型 / 格式 | 来源 | 约束 |
| --- | --- | --- | --- |
| 目标月份 | `YYYY-MM` 字符串 | CLI 参数 `--month` | 沿用前两阶段规则；必填 |
| 钱迹导出账单 | CSV，UTF-8 BOM | CLI 参数 `--qianji-export` | 沿用前两阶段规则；必填；需兼容包含专业版扩展字段的钱迹导出 |
| 微信账单 | XLSX，`Sheet1` | CLI 参数 `--wechat-bill` | 沿用前两阶段规则；必填 |
| 支付宝账单 | CSV，GB18030 | CLI 参数 `--alipay-bill` | 沿用前两阶段规则；必填 |
| 钱迹导入模板 | CSV，UTF-8 BOM | CLI 参数 `--qianji-template` | 沿用前两阶段规则；必填 |
| 规则配置文件 | JSON | CLI 参数 `--rules-config` | 沿用第二阶段规则；可选 |
| 余额文本 | UTF-8 文本 | CLI 参数 `--balance-text` | 可选；和 `--balance-file` 互斥；内容不得原样写入日志、摘要或测试快照 |
| 余额文本文件 | UTF-8 文本文件 | CLI 参数 `--balance-file` | 可选；和 `--balance-text` 互斥；文件路径不得写入摘要或报告 |
| 输出目录 | 本地目录路径 | CLI 参数 `--output-dir` | 沿用前两阶段规则；必填 |

建议命令形态：

```bash
finance-reconcile reconcile \
  --month 2026-05 \
  --qianji-export samples/sanitized/qianji_export.csv \
  --wechat-bill .tmp/reconcile/fixtures/wechat-2026-05.xlsx \
  --alipay-bill samples/sanitized/alipay.csv \
  --qianji-template samples/sanitized/qianji_import_template.csv \
  --rules-config samples/sanitized/reconcile_rules.example.json \
  --balance-file .tmp/local-inputs/balance-2026-05.txt \
  --output-dir .tmp/reconcile-report/2026-05
```

余额文本格式：

```text
本月实际余额：
总资产：12800.50
微信余额：230.00
支付宝余额：80.20
招商银行卡：9200.30
花呗欠款：1200.00
京东白条：350.00
美团月付：0.00
```

余额文本解析规则：

| 行类型 | 识别规则 | 输出归类 | 示例 |
| --- | --- | --- | --- |
| 标题行 | 不包含金额或以冒号结尾但金额为空 | 忽略 | `本月实际余额：` |
| 总资产 | 名称精确等于 `总资产` | `total_assets` | `总资产：12800.50` |
| 普通资产账户 | 名称不包含负债关键词 | `asset_accounts` | `微信余额：230.00` |
| 负债账户 | 名称包含 `欠款`、`负债`、`花呗`、`白条`、`月付` 任一关键词 | `liability_accounts` | `京东白条：350.00` |

金额解析规则：

- 支持半角冒号 `:` 和全角冒号 `：`。
- 支持金额中的英文逗号，例如 `12,800.50`。
- 支持前后空白。
- 金额必须是非负数，最多 2 位小数。
- 空行忽略。
- 同名账户重复出现时视为输入错误，返回退出码 `2`。
- `总资产` 缺失时余额输入无效，返回退出码 `2`。

钱迹专业版导出兼容要求：

| 字段 | 本阶段处理 |
| --- | --- |
| `ID` | 可读入 `raw_data`，不得输出到报告或摘要 |
| `时间`、`分类`、`二级分类`、`类型`、`金额`、`账户1`、`账户2`、`备注` | 继续作为核心解析字段 |
| `币种` | 只接受 `CNY` 或空值；非 `CNY` 本阶段返回解析失败，避免多币种误算 |
| `手续费`、`优惠券` | 可用于后续增强；本阶段不参与总额二次计算，避免和 `金额` 重复 |
| `已报销` | 本阶段只统计非空数量，不改变收支金额 |
| `记账者`、`账单标记`、`标签` | 不输出真实值；可在脱敏摘要中只统计非空数量 |
| `账单图片`、`关联账单` | 不输出、不下载、不联网访问；只允许统计是否存在非空值 |

### 输出

| 输出 | 类型 / 格式 | 去向 | 验收标准 |
| --- | --- | --- | --- |
| 疑似漏记导入文件 | CSV，字段顺序等于钱迹导入模板 V10 | 输出目录 `missing-qianji-import-YYYY-MM.csv` | 沿用第二阶段验收标准 |
| 月度财务报告 | Markdown | 输出目录 `reconcile-report-YYYY-MM.md` | 包含固定月报章节；余额输入存在时展示余额核对和负债摘要；未提供余额输入时明确标记「未提供余额」 |
| 机器可读摘要 | JSON | 输出目录 `summary-YYYY-MM.json` | 新增余额、负债、现金流、分类统计、结余率、异常提示；不得包含余额原文、真实账户名和私人路径 |
| 终端摘要 | 标准输出 | 当前终端 | 可新增总资产差异、负债合计、结余率和异常提示数量；不得打印完整账户名、余额文本和绝对路径 |
| 错误信息 | 标准错误 | 当前终端 | 余额文本格式错误、金额错误、重复账户、缺少总资产时返回可理解提示，不输出原始余额全文 |

建议 `summary-YYYY-MM.json` 新增结构：

```json
{
  "balance_check": {
    "provided": true,
    "total_assets": "12800.50",
    "ledger_assets_estimate": "12760.50",
    "difference": "40.00",
    "status": "warning"
  },
  "liability_summary": {
    "provided": true,
    "total_liabilities": "1550.00",
    "count": 3
  },
  "cashflow_summary": {
    "income_total": "4500.00",
    "expense_total": "3200.00",
    "missing_expense_total": "80.00",
    "net_cashflow": "1300.00"
  },
  "saving_rate": {
    "available": true,
    "rate": "28.89"
  },
  "spending_by_category": [
    {
      "category": "餐饮",
      "amount": "1200.00",
      "count": 40,
      "ratio": "37.50"
    }
  ],
  "alerts": [
    {
      "level": "warning",
      "code": "balance_difference",
      "message": "总资产与账本估算存在差异"
    }
  ]
}
```

`status` 可选值：

| 值 | 含义 |
| --- | --- |
| `ok` | 差异绝对值小于等于 1.00 元 |
| `warning` | 差异绝对值大于 1.00 元，且小于等于疑似漏记总金额加 10.00 元 |
| `mismatch` | 差异无法由疑似漏记金额合理解释，需要用户人工复核 |
| `not_provided` | 未提供余额输入 |

## 5. 设计与实现约束

- 需要新增或修改的模块：
  - 新增 `src/finance_core/balances.py`：解析余额文本，定义余额账户、负债账户、余额核对结果和异常提示。
  - 可修改 `src/finance_core/models.py`：新增 `BalanceSnapshot`、`BalanceAccount`、`BalanceCheckResult`、`LiabilitySummary`、`CashflowSummary`、`MonthlyAlert` 等数据结构；如实现者选择放在 `balances.py` 中，也必须保持类型边界清晰。
  - 修改 `src/finance_core/parsers.py`：确认钱迹专业版扩展字段不会破坏 `detect_source` 和 `parse_bill_file`；对 `币种` 做最小校验。
  - 修改 `src/finance_core/reports.py`：将现有对账报告升级为固定月度财务报告，保留对账明细章节。
  - 修改 `src/finance_core/cli.py`：新增 `--balance-text` 和 `--balance-file` 参数，完成互斥校验、余额解析和报告数据传递。
  - 新增或修改 `tests/` 下测试，覆盖余额解析、负债统计、月报结构、专业版导出兼容和隐私保护。
  - 可新增 `samples/sanitized/qianji_pro_export.csv`：只包含结构脱敏行，用于验证专业版扩展字段；不得从真实账单复制真实商户、备注、图片 URL 或账户名。
- 关键接口、函数或命令：
  - `parse_balance_text(text: str) -> BalanceSnapshot`：解析用户提供的余额文本；不记录原始文本。
  - `load_balance_input(balance_text: str | None, balance_file: Path | None) -> BalanceSnapshot | None`：处理 CLI 参数互斥、文件读取和错误映射。
  - `build_balance_check(snapshot: BalanceSnapshot | None, qianji_transactions: list[TransactionRecord], missing_transactions: list[MissingTransaction]) -> BalanceCheckResult`：计算账本估算资产、实际资产差异和状态。
  - `build_liability_summary(snapshot: BalanceSnapshot | None) -> LiabilitySummary`：汇总花呗、京东白条、美团月付等负债。
  - `build_cashflow_summary(qianji_transactions: list[TransactionRecord], missing_transactions: list[MissingTransaction]) -> CashflowSummary`：计算收入、支出、疑似漏记支出和净结余。
  - `build_spending_by_category(qianji_transactions: list[TransactionRecord], missing_transactions: list[MissingTransaction]) -> list[dict]`：按分类统计支出金额、笔数和占比。
  - `build_monthly_alerts(...) -> list[MonthlyAlert]`：生成余额差异、负债存在、疑似漏记金额较高、异常单笔支出等基础提醒。
  - `build_markdown_report(...)` 和 `build_summary_json(...)` 可继续沿用函数名，但参数需扩展；如改名，CLI 和测试必须同步更新。
- 数据结构或字段映射：
  - `BalanceSnapshot` 至少包含：
    - `total_assets: Decimal`
    - `asset_accounts: list[BalanceAccount]`
    - `liability_accounts: list[BalanceAccount]`
  - `BalanceAccount` 至少包含：
    - `name: str`
    - `amount: Decimal`
    - `kind: "asset" | "liability" | "total"`
  - 余额账户名称属于敏感字段：
    - Markdown 报告可以展示用户输入的账户显示名，但不得进入 `summary-YYYY-MM.json` 和终端摘要。
    - 若测试快照需要断言账户，必须使用脱敏样例名称。
  - 月度现金流默认以钱迹目标月份流水为主：
    - 收入合计：钱迹中 `类型 = 收入` 的金额合计。
    - 支出合计：钱迹中 `类型 = 支出` 的金额合计。
    - 疑似漏记支出：疑似漏记 CSV 中支出金额合计。
    - 净结余：收入合计减支出合计减疑似漏记支出。
    - 结余率：`净结余 / 收入合计 * 100`；收入合计为 `0` 时标记为不可计算。
  - 消费结构默认合并钱迹已记支出和疑似漏记支出：
    - 钱迹已记支出按钱迹 `分类` 统计。
    - 疑似漏记支出按建议分类统计。
    - 转账、退款、提现、红包、群收款和不计收支不进入消费结构。
  - 异常提示最小规则：
    - `balance_difference`：余额核对状态为 `warning` 或 `mismatch`。
    - `missing_transactions_present`：疑似漏记笔数大于 `0`。
    - `liabilities_present`：负债合计大于 `0`。
    - `large_single_expense`：单笔支出大于当月支出合计的 20%，且金额大于等于 100.00 元。
    - `uncategorized_spending`：待分类支出金额大于 `0`。
- 错误处理要求：
  - `--balance-text` 和 `--balance-file` 同时传入时返回退出码 `2`。
  - `--balance-file` 指向不存在文件、目录或不可读文件时返回退出码 `2`。
  - 余额文本存在重复账户、非法金额、负数金额、缺少总资产或无法识别的金额行时返回退出码 `2`。
  - 余额解析失败不得影响旧命令：只有用户显式传入余额输入时才触发余额校验。
  - 钱迹导出中出现非 `CNY` 币种时返回退出码 `3`，错误信息只说明「检测到暂不支持的币种」，不输出原始行。
- 隐私与脱敏要求：
  - 终端输出、日志和 JSON 摘要不得包含完整余额文本、真实账户名、真实商户、真实备注、账单图片 URL、关联账单 ID、输入文件绝对路径。
  - Markdown 报告可以作为用户本地查看产物展示必要账户名和金额，但该报告属于敏感输出，不得提交仓库。
  - 自动化测试只能使用 `samples/sanitized/` 下脱敏样例或测试临时生成文件。
  - 真实钱迹专业版账单只允许本地只读验证；不得复制到仓库、测试快照、报告样例或提交历史。

## 6. 测试计划

- 单元测试：
  - `parse_balance_text` 能解析全角冒号、半角冒号、金额逗号、空行和标题行。
  - `parse_balance_text` 能将 `总资产` 归为总资产，将普通余额归为资产账户，将花呗、白条、月付、欠款归为负债账户。
  - `parse_balance_text` 拒绝重复账户、非法金额、负数金额、超过 2 位小数和缺少总资产。
  - `load_balance_input` 拒绝同时传入 `--balance-text` 和 `--balance-file`。
  - `build_cashflow_summary` 使用 `Decimal` 计算收入、支出、疑似漏记支出、净结余和结余率。
  - `build_spending_by_category` 排除转账、退款、提现、红包、群收款和不计收支。
  - `build_monthly_alerts` 能产生余额差异、负债存在、疑似漏记、异常单笔支出和待分类支出提醒。
  - 钱迹专业版扩展字段样例能被 `detect_source` 识别为钱迹导出，核心流水能被 `parse_bill_file` 正常解析。
  - 非 `CNY` 币种在钱迹导出中会被拒绝。
- 集成或端到端测试：
  - 未传入余额参数时，沿用第二阶段命令仍能成功运行，报告中显示「未提供余额」。
  - 传入 `--balance-text` 时，CLI 成功生成 3 个输出文件，报告包含固定月报章节。
  - 传入 `--balance-file` 时，CLI 成功生成 3 个输出文件，`summary-YYYY-MM.json` 包含余额、负债、现金流、消费结构和异常提示字段。
  - 断言终端摘要和 JSON 摘要不包含余额输入中的账户名、不包含绝对路径。
  - 断言 Markdown 报告中的消费结构金额等于钱迹已记支出加疑似漏记支出。
  - 断言 `summary-YYYY-MM.json` 中的所有金额使用字符串表示，不使用二进制浮点数。
- 真实文件只读验证（如适用）：
  - 用户确认 Spec 后，实现阶段可使用用户提供的钱迹专业版导出文件做本地只读验证。
  - 验证命令必须把输出写入 `.tmp/` 或其他仓库忽略目录，不得写回真实账单所在目录。
  - 验证记录只保留命令形态、退出码、字段兼容结论和脱敏统计，不保留文件内容、真实账户名、真实商户名、备注、图片 URL、私人路径或余额文本。
- 不应进入仓库的文件或数据：
  - 真实钱迹、微信、支付宝账单。
  - 真实余额文本。
  - 真实账户映射配置。
  - 真实月度报告、真实 JSON 摘要和真实疑似漏记 CSV。
  - 包含真实银行卡尾号、商户、备注、余额、订单号、图片 URL、邮箱或本机私人路径的任何文件。
  - API Key、数据库连接串、机器人 Token 或其他密钥。

建议验证命令：

```bash
pytest
finance-reconcile reconcile \
  --month 2026-05 \
  --qianji-export samples/sanitized/qianji_pro_export.csv \
  --wechat-bill .tmp/reconcile/fixtures/wechat-2026-05.xlsx \
  --alipay-bill samples/sanitized/alipay.csv \
  --qianji-template samples/sanitized/qianji_import_template.csv \
  --rules-config samples/sanitized/reconcile_rules.example.json \
  --balance-text "总资产：12800.50
微信余额：230.00
支付宝余额：80.20
花呗欠款：1200.00
京东白条：350.00
美团月付：0.00" \
  --output-dir .tmp/reconcile-report/2026-05
```

## 7. 验收 Checklist

- [ ] Spec 已经用户确认。
- [ ] CLI 支持 `--balance-text` 和 `--balance-file`，且二者互斥。
- [ ] 未传余额输入时，第二阶段旧命令仍能成功运行。
- [ ] 余额文本能解析总资产、资产账户和负债账户。
- [ ] 余额解析失败时返回退出码 `2`，错误信息不泄露余额全文。
- [ ] 钱迹专业版导出 CSV 的扩展字段不会破坏现有解析。
- [ ] 钱迹导出中的非 `CNY` 币种会被拒绝，避免多币种误算。
- [ ] 月度 Markdown 报告包含固定章节：月度总览、余额核对、负债摘要、收入支出、消费结构、异常提醒、疑似漏记流水、对账明细、已知限制。
- [ ] JSON 摘要包含 `balance_check`、`liability_summary`、`cashflow_summary`、`spending_by_category`、`saving_rate` 和 `alerts`。
- [ ] 金额、差异、结余率全部使用 `Decimal` 或等价定点小数计算，不使用浮点数。
- [ ] 消费结构排除转账、退款、提现、红包、群收款和不计收支。
- [ ] 没有 LLM 配置时仍能生成完整基础月报。
- [ ] 终端输出、错误信息、JSON 摘要和测试快照不泄露完整账户名、余额文本、商户、备注、账单图片 URL、原始账单内容或真实路径。
- [ ] 自动化测试通过。
- [ ] 必要的真实样例只读验证通过。
- [ ] 没有提交真实账单、真实余额、密钥、路径等敏感信息。
- [ ] Codex review 通过。
- [ ] `docs/checklist.md` 已更新。

## 8. 交付说明

- 实现分支：本 Spec 确认后，在当前工作树或用户指定的隔离 worktree 中实施。
- 主要提交：本 Spec 仅定义实施范围；实现提交在下一阶段按中文提交规范产生。
- 验证命令与结果：实现阶段至少运行 `pytest`、一次不带余额输入的兼容 CLI 验证、一次带脱敏余额输入的 CLI 验证，以及一次钱迹专业版真实文件只读验证。
- 已知限制：
  - 本阶段只解析用户手动输入的余额和负债，不自动从钱迹、支付宝、微信或白条平台获取余额。
  - 总资产核对是辅助判断，不能替代用户对真实账户余额的人工确认。
  - 负债只做余额呈现和提醒，不解析分期、还款日、利息和账单明细。
  - 消费结构依赖钱迹分类和本地规则建议，可能存在待分类或分类不准确。
  - 月报不接 LLM，因此不生成自然语言 AI 建议，只输出规则统计和基础提醒。
  - 钱迹专业版的图片、关联账单、记账者、标签等扩展字段本阶段只做兼容和隐私保护，不进入统计模型。
