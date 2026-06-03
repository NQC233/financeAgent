# 阶段 3.5：信用账户、还款转账与手续费规则增强 Spec

## 1. 背景

- 当前阶段要解决的问题：
  - 阶段 1 到阶段 3 已经完成本地 CLI 对账、规则配置、账户映射、余额负债月报等能力，但真实账单验证暴露出几个会影响后续服务化的账务口径问题：
    - 花呗、京东白条、美团月付具有信用账户或负债账户性质，不能简单归到支付宝或普通消费分类。
    - 京东白条、美团月付消费不会稳定出现在支付宝账单中，更适合以钱迹手动记录为准。
    - 花呗消费会出现在支付宝账单中，但「等待确认收货」等状态与先用后付类似，不应立即生成钱迹导入 CSV。
    - 花呗、白条、月付还款本质是资产账户向负债账户转账，不应计入当月消费支出。
    - 微信向银行卡转账时，微信账单可能使用 `/` 表示收支方向，当前规则无法把它解释为转账候选。
    - 微信转账手续费需要作为单独支出记录，否则账户余额和消费统计都会出现偏差。
    - 真实支付宝账单中存在 0.00 元支出流水，当前可能被误判为疑似漏记。
    - 当前匹配逻辑是一条外部流水独立查找钱迹流水，缺少一对一占用约束，可能让同一条钱迹流水重复抵消多条外部流水。
- 上一阶段已完成内容：
  - `docs/specs/spec01-local-reconcile-cli.md` 已定义本地对账 CLI 闭环。
  - `docs/specs/spec02-reconcile-rules-account-mapping.md` 已定义规则配置、账户映射、分类建议、特殊流水策略和弱匹配候选。
  - `docs/specs/spec03-balance-liability-monthly-report.md` 已定义余额输入、负债摘要、月报结构和钱迹专业版导出兼容。
  - 当前 CLI 已能生成疑似漏记 CSV、月度 Markdown 报告和 JSON 摘要。
- 相关文档或代码：
  - `docs/requirement.md`
  - `docs/roadmap.md`
  - `docs/spec-template.md`
  - `docs/specs/spec02-reconcile-rules-account-mapping.md`
  - `docs/specs/spec03-balance-liability-monthly-report.md`
  - `src/finance_core/models.py`
  - `src/finance_core/parsers.py`
  - `src/finance_core/rules.py`
  - `src/finance_core/matching.py`
  - `src/finance_core/exporters.py`
  - `src/finance_core/reports.py`
  - `src/finance_core/cli.py`
  - `tests/test_spec02_rules.py`
  - `tests/test_spec03_balance_report.py`

## 2. 目标

- 本阶段完成后用户能做到什么：
  - 将花呗、京东白条、美团月付作为独立信用账户或负债账户处理，而不是把它们归入支付宝余额或普通消费分类。
  - 对白条、月付消费采用「钱迹手动记录为准」策略，外部账单缺失时不误报。
  - 对花呗消费按交易状态区分：
    - 已确认、已入账的花呗消费可以匹配或补录到账户 `花呗`。
    - 等待确认收货、待入账、先用后付类流水仅在报告中提示，不进入疑似漏记 CSV。
  - 将花呗、白条、月付还款识别为转账，不进入消费结构和疑似漏记支出。
  - 将微信 `/` 收支方向的银行卡转账识别为转账候选，在报告中提示用户复核。
  - 将转账手续费作为单独普通支出处理，建议分类为 `手续费`。
  - 默认排除 0.00 元外部流水，避免生成没有意义的导入行。
  - 使用一对一匹配，避免同一条钱迹流水重复匹配多条外部流水。
- 可观察的成功结果：
  - CLI 参数保持兼容；第一到第三阶段的命令无需改动即可运行。
  - `samples/sanitized/reconcile_rules.example.json` 增加信用账户、延期入账、转账候选和 0 元流水策略示例。
  - 疑似漏记 CSV 不包含：
    - 0.00 元流水。
    - 花呗等待确认收货或先用后付待入账流水。
    - 花呗、白条、月付还款流水。
    - 微信 `/` 方向的转账候选本金。
  - 疑似漏记 CSV 可以包含：
    - 已确认且未匹配的钱迹应记普通消费。
    - 已确认且未匹配的花呗消费，账户建议为 `花呗`。
    - 转账手续费，账户为实际扣款账户，分类建议为 `手续费`。
  - Markdown 报告新增或增强以下内容：
    - 信用账户处理摘要。
    - 延期入账 / 待确认流水提示。
    - 还款转账统计。
    - 微信 `/` 方向转账候选统计。
    - 手续费支出统计。
    - 0 元流水排除统计。
    - 一对一匹配占用统计。
  - `summary-YYYY-MM.json` 新增机器可读统计，但不包含完整商户名、备注、账户名、订单号、银行卡尾号或真实路径。

## 3. 非目标

- 本阶段明确不做：
  - 不接入 AstrBot、NapCat、QQ 消息、文件收发或定时提醒。
  - 不启动 FastAPI 服务，不设计 HTTP API。
  - 不接入 PostgreSQL，不做持久化数据表。
  - 不接入 LLM，不使用 LLM 判断金额匹配、分类、账户、还款或转账。
  - 不解析京东白条、美团月付或花呗结构化账单。
  - 不自动登录支付宝、微信、京东、美团或钱迹。
  - 不自动修改钱迹账本，不调用钱迹 API。
  - 不推断分期、还款日、利息、最低还款额或账单周期。
  - 不根据真实账单内容生成可提交样例；仓库只保留脱敏结构样例。
- 后续阶段再做：
  - 阶段 4：FastAPI 服务化。
  - 阶段 5：PostgreSQL 持久化。
  - 阶段 6：AstrBot 插件与 QQ 手动上传模式。
  - 扩展阶段：京东白条、美团月付结构化账单解析，以及更完整的信用账户账单周期分析。

## 4. 输入与输出契约

### 输入

| 输入 | 类型 / 格式 | 来源 | 约束 |
| --- | --- | --- | --- |
| 目标月份 | `YYYY-MM` 字符串 | CLI 参数 `--month` | 沿用前 3 个阶段规则；必填 |
| 钱迹导出账单 | CSV，UTF-8 BOM | CLI 参数 `--qianji-export` | 沿用前 3 个阶段规则；必填；钱迹中用户手动记录的白条、月付、花呗和转账记录作为主账本事实 |
| 微信账单 | XLSX，`Sheet1` | CLI 参数 `--wechat-bill` | 沿用前 3 个阶段规则；必填；`收/支` 为 `/` 的记录不得按普通收入或普通支出处理 |
| 支付宝账单 | CSV，GB18030 | CLI 参数 `--alipay-bill` | 沿用前 3 个阶段规则；必填；花呗、等待确认收货、还款和 0 元流水需要特殊处理 |
| 钱迹导入模板 | CSV，UTF-8 BOM | CLI 参数 `--qianji-template` | 沿用前 3 个阶段规则；必填；导出 CSV 字段顺序保持模板顺序 |
| 规则配置文件 | JSON | CLI 参数 `--rules-config` | 可选；未传入时使用增强后的内置默认规则；存在但格式错误时返回退出码 `2` |
| 余额文本 | UTF-8 文本 | CLI 参数 `--balance-text` | 可选；沿用第三阶段规则 |
| 余额文本文件 | UTF-8 文本文件 | CLI 参数 `--balance-file` | 可选；沿用第三阶段规则 |
| 输出目录 | 本地目录路径 | CLI 参数 `--output-dir` | 沿用前 3 个阶段规则；必填 |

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

规则配置文件新增或增强结构：

```json
{
  "credit_accounts": {
    "accounts": {
      "huabei": "花呗",
      "jd_baitiao": "京东白条",
      "meituan_monthly": "美团月付"
    },
    "manual_sources": ["jd_baitiao", "meituan_monthly"],
    "delayed_keywords": ["等待确认收货", "待入账", "先用后付", "确认收货后付款"],
    "repayment_keywords": ["还款", "自动还款", "主动还款", "信用购还款"]
  },
  "transfer_rules": {
    "slash_direction_as_transfer_candidate": true,
    "transfer_keywords": ["转账", "提现", "转入银行卡", "转出到银行卡"],
    "fee_keywords": ["手续费", "服务费"],
    "fee_category": "手续费",
    "fee_subcategory": ""
  },
  "zero_amount_policy": {
    "external_zero_amount": "report_only"
  }
}
```

配置语义：

| 字段 | 含义 | 默认值 |
| --- | --- | --- |
| `credit_accounts.accounts.huabei` | 钱迹中的花呗账户名 | `花呗` |
| `credit_accounts.accounts.jd_baitiao` | 钱迹中的京东白条账户名 | `京东白条` |
| `credit_accounts.accounts.meituan_monthly` | 钱迹中的美团月付账户名 | `美团月付` |
| `credit_accounts.manual_sources` | 不从微信 / 支付宝自动补录消费、以钱迹手动账为准的信用账户来源 | `["jd_baitiao", "meituan_monthly"]` |
| `credit_accounts.delayed_keywords` | 命中后视为延期入账或待确认流水的关键词 | 见上方 JSON 示例 |
| `credit_accounts.repayment_keywords` | 命中后视为还款转账的关键词 | 见上方 JSON 示例 |
| `transfer_rules.slash_direction_as_transfer_candidate` | 是否把微信 `/` 方向流水列为转账候选 | `true` |
| `transfer_rules.transfer_keywords` | 识别转账候选的关键词 | 见上方 JSON 示例 |
| `transfer_rules.fee_keywords` | 识别手续费支出的关键词 | `["手续费", "服务费"]` |
| `transfer_rules.fee_category` | 手续费导入钱迹时的建议分类 | `手续费` |
| `transfer_rules.fee_subcategory` | 手续费导入钱迹时的建议二级分类 | 空字符串 |
| `zero_amount_policy.external_zero_amount` | 外部 0 元流水处理策略 | `report_only` |

`zero_amount_policy.external_zero_amount` 可选值：

| 策略值 | 含义 |
| --- | --- |
| `exclude` | 完全排除，不进入报告统计 |
| `report_only` | 不进入疑似漏记 CSV，仅在报告和 JSON 摘要中统计 |
| `include` | 进入正常匹配流程；该模式必须由用户显式配置 |

### 输出

| 输出 | 类型 / 格式 | 去向 | 验收标准 |
| --- | --- | --- | --- |
| 疑似漏记导入文件 | CSV，字段顺序等于钱迹导入模板 V10 | 输出目录 `missing-qianji-import-YYYY-MM.csv` | 不包含 0 元流水、延期入账流水、还款转账本金和转账候选本金；可包含已确认花呗消费和手续费支出 |
| 月度财务报告 | Markdown | 输出目录 `reconcile-report-YYYY-MM.md` | 包含信用账户、延期入账、还款转账、转账候选、手续费、0 元流水和一对一匹配统计 |
| 机器可读摘要 | JSON | 输出目录 `summary-YYYY-MM.json` | 新增 `credit_account_stats`、`transfer_stats`、`zero_amount_stats`、`one_to_one_match_stats`；不得包含敏感原文 |
| 终端摘要 | 标准输出 | 当前终端 | 可新增信用账户、转账候选、手续费和 0 元流水统计；不得打印完整商户、备注、账户名和绝对路径 |
| 错误信息 | 标准错误 | 当前终端 | 规则配置格式错误时返回可理解提示，不输出配置文件绝对路径和敏感值 |

建议 `summary-YYYY-MM.json` 新增结构：

```json
{
  "credit_account_stats": {
    "huabei_expense_confirmed": 2,
    "delayed_report_only": 3,
    "manual_source_skipped": 0,
    "repayment_transfer": 1
  },
  "transfer_stats": {
    "slash_direction_candidates": 2,
    "repayment_transfers": 1,
    "fee_expenses": 1
  },
  "zero_amount_stats": {
    "external_zero_amount": 2,
    "report_only": 2,
    "included": 0
  },
  "one_to_one_match_stats": {
    "matched_external": 178,
    "unique_qianji_matched": 178,
    "duplicate_prevented": 4
  }
}
```

## 5. 设计与实现约束

- 需要新增或修改的模块：
  - 可新增 `src/finance_core/transaction_rules.py`：集中定义信用账户、还款转账、延期入账、0 元流水和手续费识别逻辑。
  - 修改 `src/finance_core/models.py`：补充必要的数据结构，例如 `TransactionTreatment`、`TreatmentType`、`CreditAccountStats`、`TransferStats`、`ZeroAmountStats`、`OneToOneMatchStats`。如实现者选择更小的数据类，也必须保证报告和 JSON 摘要有明确来源。
  - 修改 `src/finance_core/config.py`：加载和校验新增配置段，必须从默认配置开始合并，只覆盖用户显式提供的字段。
  - 修改 `src/finance_core/rules.py`：保留已有账户映射和分类建议行为，并调用新的处理策略。
  - 修改 `src/finance_core/matching.py`：实现一对一匹配占用；外部流水匹配到钱迹流水后，该钱迹流水不得再次匹配其他外部流水。
  - 修改 `src/finance_core/exporters.py`：确保延期入账、还款转账、转账候选本金和 0 元流水不会进入疑似漏记 CSV；手续费可以按普通支出导出。
  - 修改 `src/finance_core/reports.py`：新增或增强相关统计章节。
  - 修改 `src/finance_core/cli.py`：将新增统计传入报告和摘要生成流程。
  - 修改 `samples/sanitized/reconcile_rules.example.json`：增加脱敏示例配置。
  - 新增或修改 `tests/` 下测试，覆盖本阶段规则行为。
- 关键接口、函数或命令：
  - `classify_transaction_treatment(transaction, config) -> TransactionTreatment`：返回普通消费、延期入账、还款转账、转账候选、手续费、0 元流水等处理结果。
  - `is_delayed_credit_transaction(transaction, config) -> bool`：识别花呗等待确认收货、待入账、先用后付等暂不补录流水。
  - `is_credit_repayment(transaction, config) -> bool`：识别花呗、白条、月付还款转账。
  - `is_transfer_candidate(transaction, config) -> bool`：识别微信 `/` 方向或关键词命中的转账候选。
  - `is_fee_expense(transaction, config) -> bool`：识别转账手续费和服务费支出。
  - `is_zero_amount_external(transaction, config) -> bool`：识别外部 0 元流水并按配置处理。
  - `reconcile_transactions(qianji_transactions, external_transactions, config=None)`：保持函数名兼容，但内部必须保证一对一匹配占用。
  - `find_missing_transactions(qianji_transactions, external_transactions, config=None)`：保持函数名兼容，但必须尊重新增处理策略。
  - `run_reconcile_cli(argv: list[str]) -> int`：继续作为可测试 CLI 入口。
- 数据结构或字段映射：
  - 花呗消费：
    - 若外部流水付款方式或文本命中花呗，且未命中延期入账关键词，则账户建议为 `credit_accounts.accounts.huabei`。
    - 若命中延期入账关键词，则处理为 `report_only`，不进入疑似漏记 CSV。
  - 京东白条和美团月付：
    - 本阶段不解析结构化账单。
    - 若只在钱迹中手动记录，不要求微信 / 支付宝存在对应流水。
    - 若外部流水文本偶然命中白条或月付，但来源不可靠，默认只报告，不自动补录。
  - 还款转账：
    - 花呗、白条、月付还款均视为资产账户到信用账户的转账。
    - 还款本金不进入消费结构，不进入疑似漏记 CSV。
    - 报告中只统计笔数和金额，不输出完整账户名或备注。
  - 微信 `/` 方向：
    - 不应被 `_parse_direction` 解析为普通收入或普通支出。
    - 若命中转账关键词或支付方式 / 交易类型可解释为转账，则列为转账候选。
    - 转账候选默认不进入疑似漏记 CSV，需要用户在钱迹中通过快速记账或手动记账确认。
  - 手续费：
    - 手续费为真实支出，可以进入疑似漏记 CSV。
    - 建议分类为 `transfer_rules.fee_category`，二级分类为 `transfer_rules.fee_subcategory`。
    - 金额必须大于 0。
  - 0 元流水：
    - 外部 0 元流水默认 `report_only`。
    - 不进入疑似漏记 CSV。
    - 不参与消费结构和疑似漏记金额合计。
  - 一对一匹配：
    - 钱迹流水一旦被强匹配、中匹配或确认弱匹配占用，不得再次匹配其他外部流水。
    - 匹配优先级为强匹配优先，中匹配其次，确认弱匹配最后。
    - 同级别多个候选时，优先选择日期差最小、时间差最小、关键词交集最多的候选；仍并列时按钱迹流水原始顺序选择，并在报告中统计歧义候选。
- 错误处理要求：
  - 新增配置段类型错误、枚举值错误、金额策略错误时返回退出码 `2`。
  - 新增策略识别失败不得导致整次对账失败；无法识别的外部流水按原有普通规则处理，但报告中不得伪造处理结论。
  - 若一对一匹配过程中出现内部状态不一致，返回退出码 `4`，错误信息不包含原始流水内容。
- 隐私与脱敏要求：
  - 终端输出、日志和 JSON 摘要不得包含完整商户名、备注、账户名、订单号、银行卡尾号、真实余额文本或输入文件绝对路径。
  - Markdown 报告可以展示必要的脱敏统计和建议分类 / 建议账户，但不得额外展开原始账单行。
  - 测试只能使用脱敏样例或临时构造数据。
  - 真实个人账单只允许本地只读验证，不得复制到仓库、测试快照、报告样例或提交历史。

## 6. 测试计划

- 单元测试：
  - `classify_transaction_treatment` 能识别：
    - 已确认花呗消费。
    - 花呗等待确认收货。
    - 花呗还款。
    - 京东白条和美团月付手动账口径。
    - 微信 `/` 方向转账候选。
    - 转账手续费。
    - 外部 0 元流水。
  - `load_rules_config` 在只提供部分新增配置时，仍保留默认账户映射、分类规则、特殊流水策略和弱匹配配置。
  - `find_missing_transactions` 不返回 0 元流水、延期入账流水、还款转账本金和转账候选本金。
  - `find_missing_transactions` 能返回未匹配的已确认花呗消费，且建议账户为 `花呗`。
  - `find_missing_transactions` 能返回未匹配的手续费支出，且建议分类为 `手续费`。
  - `reconcile_transactions` 对同一条钱迹流水执行一对一占用，不允许重复抵消。
  - 报告统计函数能统计信用账户、转账候选、手续费、0 元流水和一对一匹配占用结果。
- 集成或端到端测试：
  - 使用 `samples/sanitized/qianji_export.csv`、`samples/sanitized/alipay.csv`、测试临时生成的微信 XLSX、`samples/sanitized/qianji_import_template.csv` 和 `samples/sanitized/reconcile_rules.example.json` 跑通 CLI。
  - 断言输出目录生成：
    - `missing-qianji-import-YYYY-MM.csv`
    - `reconcile-report-YYYY-MM.md`
    - `summary-YYYY-MM.json`
  - 断言疑似漏记 CSV 中不包含 0 元流水、还款转账本金、延期入账流水和转账候选本金。
  - 断言疑似漏记 CSV 中手续费支出保留为普通支出。
  - 断言 Markdown 报告包含信用账户、延期入账、还款转账、转账候选、手续费和 0 元流水统计章节或条目。
  - 断言 JSON 摘要包含新增统计字段，且不包含敏感原文。
- 真实文件只读验证（如适用）：
  - 用户确认 Spec 后，实现阶段可在本地使用真实文件路径进行只读验证。
  - 验证命令不写入真实账单所在目录，只写入 `.tmp/` 或 `/tmp/` 下的显式输出目录。
  - 验证记录只保留命令形态、退出码和脱敏统计，不保留文件内容。
  - 重点确认真实支付宝 0 元流水不再进入疑似漏记 CSV，真实微信 `/` 方向流水进入转账候选统计。
- 不应进入仓库的文件或数据：
  - 真实钱迹、微信、支付宝账单。
  - 真实京东白条、美团月付、花呗账单或截图。
  - 真实账户名、银行卡尾号、商户名、备注、订单号、余额文本、邮箱地址和本机私人路径。
  - 本地验证输出的真实报告、真实导入 CSV 和真实 JSON 摘要。
  - API Key、数据库连接串、机器人 Token 或其他密钥。

建议验证命令：

```bash
pytest
python -m finance_core.cli reconcile \
  --month 2026-05 \
  --qianji-export samples/sanitized/qianji_export.csv \
  --wechat-bill .tmp/reconcile/fixtures/wechat-2026-05.xlsx \
  --alipay-bill samples/sanitized/alipay.csv \
  --qianji-template samples/sanitized/qianji_import_template.csv \
  --rules-config samples/sanitized/reconcile_rules.example.json \
  --balance-file .tmp/local-inputs/balance-2026-05.txt \
  --output-dir .tmp/reconcile-report/2026-05
```

## 7. 验收 Checklist

- [ ] Spec 已经用户确认。
- [ ] 实现严格遵循本 Spec，没有扩大范围到 FastAPI、数据库、机器人或 LLM。
- [ ] CLI 参数保持向后兼容，阶段 1 到阶段 3 的命令仍可运行。
- [ ] 花呗、京东白条、美团月付作为信用账户或负债账户处理，不默认归入支付宝余额。
- [ ] 白条、月付消费默认以钱迹手动账为准，不要求支付宝账单中存在对应消费。
- [ ] 花呗等待确认收货、待入账、先用后付类流水不会进入疑似漏记 CSV。
- [ ] 花呗已确认消费未匹配时可以生成疑似漏记，建议账户为 `花呗`。
- [ ] 花呗、白条、月付还款识别为转账，不进入消费结构和疑似漏记 CSV。
- [ ] 微信 `/` 方向流水进入转账候选统计，不作为普通收入或普通支出。
- [ ] 转账手续费可以作为普通支出进入疑似漏记 CSV，建议分类为 `手续费`。
- [ ] 外部 0 元流水默认不进入疑似漏记 CSV。
- [ ] 匹配逻辑保证一条钱迹流水最多匹配一条外部流水。
- [ ] Markdown 报告包含信用账户、延期入账、还款转账、转账候选、手续费、0 元流水和一对一匹配统计。
- [ ] JSON 摘要包含新增机器可读统计，且不包含完整商户、备注、账户名、订单号、银行卡尾号、真实路径或原始账单行。
- [ ] 自动化测试通过。
- [ ] 必要的真实样例只读验证通过。
- [ ] 没有提交真实账单、真实账户配置、密钥、私人路径等敏感信息。
- [ ] Codex review 通过。
- [ ] `docs/checklist.md` 已更新。

## 8. 交付说明

- 实现分支：本 Spec 确认后，在当前工作树或用户指定的隔离 worktree 中实施。
- 主要提交：本 Spec 仅定义实施范围；实现提交在下一阶段按中文提交规范产生。
- 验证命令与结果：实现阶段至少运行 `pytest`，并运行一次脱敏样例 CLI 闭环；如用户提供真实账单路径，再进行一次只读真实烟测并记录脱敏统计。
- 已知限制：
  - 本阶段不解析京东白条、美团月付或花呗结构化账单，只处理微信、支付宝和钱迹账单中的可见信息。
  - 本阶段不能判断真实还款日、分期手续费、最低还款额或账单周期。
  - 微信 `/` 方向流水默认只作为转账候选，仍需要用户在钱迹中通过快速记账或手动记账确认本金转账。
  - 白条、月付消费建议由用户手动记账；程序只在余额和负债报告中辅助呈现，不自动补录这两类消费。
  - 花呗等待确认收货和先用后付类流水默认延后处理，避免在真实扣款或入账前重复记账。
