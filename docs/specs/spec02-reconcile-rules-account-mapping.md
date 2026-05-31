# 第二阶段：对账规则与账户映射增强 Spec

## 1. 背景

- 当前阶段要解决的问题：第一阶段已经能通过本地 CLI 跑通钱迹、微信、支付宝账单的月度对账闭环，但账户、分类、特殊流水和弱匹配仍偏粗糙。阶段 2 需要在不引入数据库、机器人和 LLM 的前提下，让对账结果更可解释、更适合导入钱迹。
- 上一阶段已完成内容：
  - `docs/specs/spec01-local-reconcile-cli.md` 已定义本地对账 CLI 闭环。
  - `finance-reconcile reconcile` 已能接收目标月份、钱迹导出账单、微信账单、支付宝账单、钱迹导入模板和输出目录。
  - 当前实现已能生成疑似漏记 CSV、Markdown 报告和 JSON 摘要。
  - 当前匹配规则已覆盖强匹配和中匹配，特殊流水已能排除退款、转账、红包、提现、群收款。
- 相关文档或代码：
  - `docs/requirement.md`
  - `docs/roadmap.md`
  - `docs/spec-template.md`
  - `docs/specs/spec01-local-reconcile-cli.md`
  - `src/finance_core/cli.py`
  - `src/finance_core/matching.py`
  - `src/finance_core/exporters.py`
  - `src/finance_core/models.py`
  - `src/finance_core/reports.py`
  - `tests/test_cli.py`

## 2. 目标

- 本阶段完成后用户能做到什么：
  - 通过可选规则配置文件定义微信、支付宝付款方式到钱迹账户的映射。
  - 通过可选规则配置文件定义最小分类建议规则，使疑似漏记 CSV 不再全部落到「待分类」。
  - 在报告中看到每条匹配结果的匹配级别、规则依据和未匹配原因。
  - 在报告中看到特殊流水的处理策略，例如「排除漏记」「仅报告」「作为手续费支出参与漏记」。
  - 看到弱匹配候选提示，但默认不让弱匹配直接抵消疑似漏记，避免漏掉真正未记账流水。
- 可观察的成功结果：
  - CLI 新增可选参数 `--rules-config`；未传入时使用内置默认规则，第一阶段命令仍可继续工作。
  - 疑似漏记 CSV 的「账户1」优先使用账户映射结果，「分类」「二级分类」优先使用分类建议结果。
  - Markdown 报告新增或增强以下内容：
    - 匹配规则说明。
    - 强 / 中 / 弱候选 / 未匹配统计。
    - 未匹配原因分布。
    - 账户映射命中统计。
    - 分类建议命中统计。
    - 特殊流水策略统计。
  - `summary-YYYY-MM.json` 新增机器可读的规则统计，但仍不包含完整商户名、备注、账户名、原始账单行和绝对路径。
  - 核心金额核对仍完全基于本地规则，不调用 LLM。

## 3. 非目标

- 本阶段明确不做：
  - 不接入 AstrBot、NapCat、QQ 消息、文件收发或定时提醒。
  - 不启动 FastAPI 服务，不设计 HTTP API。
  - 不接入 PostgreSQL，不做持久化数据表。
  - 不接入 LLM，不使用 LLM 判断金额匹配、分类、账户或备注。
  - 不做余额文本解析、总资产余额核对、负债月报和结余率分析。
  - 不解析 ZIP、邮箱附件、京东白条或美团月付结构化账单。
  - 不自动修改钱迹账本，不调用钱迹 API。
  - 不引入模糊到不可解释的机器学习或黑盒相似度模型。
  - 不提交真实个人账单或真实账户配置。
- 后续阶段再做：
  - 阶段 3：余额、负债和固定月报结构。
  - 阶段 4：FastAPI 服务化。
  - 阶段 5：PostgreSQL 持久化。
  - 阶段 6 以后：AstrBot、提醒、LLM、部署和扩展账单来源。

## 4. 输入与输出契约

### 输入

| 输入 | 类型 / 格式 | 来源 | 约束 |
| --- | --- | --- | --- |
| 目标月份 | `YYYY-MM` 字符串 | CLI 参数 `--month` | 沿用第一阶段规则；必填 |
| 钱迹导出账单 | CSV，UTF-8 BOM | CLI 参数 `--qianji-export` | 沿用第一阶段规则；必填 |
| 微信账单 | XLSX，`Sheet1` | CLI 参数 `--wechat-bill` | 沿用第一阶段规则；必填 |
| 支付宝账单 | CSV，GB18030 | CLI 参数 `--alipay-bill` | 沿用第一阶段规则；必填 |
| 钱迹导入模板 | CSV，UTF-8 BOM | CLI 参数 `--qianji-template` | 沿用第一阶段规则；必填 |
| 输出目录 | 本地目录路径 | CLI 参数 `--output-dir` | 沿用第一阶段规则；必填 |
| 规则配置文件 | JSON | CLI 参数 `--rules-config` | 可选；不存在时使用内置默认规则；存在但格式错误时返回退出码 `2` |

建议命令形态：

```bash
python -m finance_core.cli reconcile \
  --month 2026-05 \
  --qianji-export samples/sanitized/qianji_export.csv \
  --wechat-bill .tmp/reconcile/fixtures/wechat-2026-05.xlsx \
  --alipay-bill samples/sanitized/alipay.csv \
  --qianji-template samples/sanitized/qianji_import_template.csv \
  --rules-config samples/sanitized/reconcile_rules.example.json \
  --output-dir out/reconcile/2026-05
```

规则配置文件结构：

```json
{
  "account_mapping": {
    "default_account": "待确认账户",
    "source_defaults": {
      "wechat": "微信零钱",
      "alipay": "支付宝余额"
    },
    "exact": {
      "wechat:零钱": "微信零钱",
      "wechat:零钱通": "微信零钱通",
      "alipay:余额": "支付宝余额",
      "alipay:余额宝": "余额宝",
      "alipay:花呗": "花呗"
    },
    "contains": [
      {
        "source": "alipay",
        "keyword": "招商银行",
        "account": "招商银行卡"
      },
      {
        "source": "wechat",
        "keyword": "银行卡",
        "account": "银行卡"
      }
    ]
  },
  "category_rules": [
    {
      "keywords": ["早餐", "餐饮", "饭店", "咖啡", "外卖"],
      "category": "餐饮",
      "subcategory": ""
    },
    {
      "keywords": ["地铁", "公交", "打车", "停车"],
      "category": "交通",
      "subcategory": ""
    },
    {
      "keywords": ["超市", "便利店", "淘宝", "拼多多", "京东"],
      "category": "购物",
      "subcategory": ""
    }
  ],
  "special_flow_policy": {
    "退款": "report_only",
    "转账": "exclude_missing",
    "红包": "report_only",
    "提现": "exclude_missing",
    "手续费": "include_expense",
    "群收款": "report_only"
  },
  "weak_match": {
    "mode": "suggest_only",
    "max_days": 3,
    "min_keyword_length": 2
  }
}
```

配置语义：

| 字段 | 含义 | 默认值 |
| --- | --- | --- |
| `account_mapping.default_account` | 无法映射时写入钱迹导入 CSV 的账户 | `待确认账户` |
| `account_mapping.source_defaults` | 某个来源没有命中具体规则时的来源默认账户 | `wechat -> 微信零钱`，`alipay -> 支付宝余额` |
| `account_mapping.exact` | `source:原始付款方式` 精确映射 | 见上方 JSON 示例 |
| `account_mapping.contains` | 原始付款方式包含关键词时的映射 | 银行卡类最小规则 |
| `category_rules` | 按交易对方、商品说明、备注、交易类型命中的分类建议 | 餐饮、交通、购物最小规则 |
| `special_flow_policy` | 特殊流水处理策略 | 见上方 JSON 示例 |
| `weak_match.mode` | 弱匹配模式 | `suggest_only` |
| `weak_match.max_days` | 弱匹配最大日期差 | `3` |
| `weak_match.min_keyword_length` | 参与关键词交集的最短关键词长度 | `2` |

`special_flow_policy` 可选值：

| 策略值 | 含义 |
| --- | --- |
| `exclude_missing` | 不进入疑似漏记 CSV，但在报告中统计 |
| `report_only` | 不进入疑似漏记 CSV，仅在报告中展示 |
| `include_expense` | 若为支出且未匹配，则可以进入疑似漏记 CSV |

`weak_match.mode` 可选值：

| 模式 | 含义 |
| --- | --- |
| `off` | 不计算弱匹配候选 |
| `suggest_only` | 默认模式；报告弱匹配候选，但匹配级别仍视为未匹配，不阻止生成疑似漏记 |
| `confirm` | 将弱匹配视为正式匹配，不进入疑似漏记；该模式必须由用户显式配置 |

### 输出

| 输出 | 类型 / 格式 | 去向 | 验收标准 |
| --- | --- | --- | --- |
| 疑似漏记导入文件 | CSV，字段顺序等于钱迹导入模板 V10 | 输出目录 `missing-qianji-import-YYYY-MM.csv` | 「账户1」使用账户映射结果；「分类」「二级分类」使用分类建议结果；无法命中时使用默认账户和「待分类」 |
| 月度对账报告 | Markdown | 输出目录 `reconcile-report-YYYY-MM.md` | 包含规则配置摘要、匹配规则说明、匹配原因统计、弱匹配候选统计、账户映射统计、分类建议统计和特殊流水策略统计 |
| 机器可读摘要 | JSON | 输出目录 `summary-YYYY-MM.json` | 包含 `rule_stats`、`mapping_stats`、`category_stats`、`special_policy_stats`、`weak_match_stats`；不包含敏感原文 |
| 终端摘要 | 标准输出 | 当前终端 | 可新增规则配置状态、弱匹配候选数、账户映射命中数；不得打印完整商户、备注、账户名和绝对路径 |
| 错误信息 | 标准错误 | 当前终端 | 配置缺失、JSON 格式错误、字段类型错误时返回可理解提示，不输出配置文件绝对路径和敏感值 |

建议 `summary-YYYY-MM.json` 新增结构：

```json
{
  "rule_stats": {
    "rules_config": "custom",
    "weak_match_mode": "suggest_only"
  },
  "mapping_stats": {
    "exact": 1,
    "contains": 1,
    "source_default": 2,
    "fallback_default": 1
  },
  "category_stats": {
    "matched": 3,
    "fallback_uncategorized": 2
  },
  "special_policy_stats": {
    "exclude_missing": 2,
    "report_only": 1,
    "include_expense": 1
  },
  "weak_match_stats": {
    "candidates": 2,
    "confirmed": 0
  }
}
```

## 5. 设计与实现约束

- 需要新增或修改的模块：
  - 新增 `src/finance_core/rules.py`：定义规则配置数据结构、内置默认规则、账户映射、分类建议、特殊流水策略和弱匹配候选判断。
  - 可新增 `src/finance_core/config.py`：如实现者希望拆分职责，可单独负责 JSON 读取、默认值合并和字段校验。
  - 修改 `src/finance_core/models.py`：补充规则结果所需的数据结构，例如 `RulesConfig`、`AccountMappingResult`、`CategorySuggestion`、`WeakMatchCandidate`；如新增 `MatchLevel.WEAK`，必须保持现有强 / 中 / 未匹配行为兼容。
  - 修改 `src/finance_core/matching.py`：让 `reconcile_transactions` 可接收规则配置或匹配选项，输出可解释原因和弱匹配候选。
  - 修改 `src/finance_core/exporters.py`：导出疑似漏记 CSV 时使用规则后的建议账户、分类和备注。
  - 修改 `src/finance_core/reports.py`：报告规则配置状态、匹配原因、账户映射、分类建议、特殊流水策略和弱匹配候选。
  - 修改 `src/finance_core/cli.py`：新增 `--rules-config` 参数，加载规则并传入对账、导出和报告流程。
  - 修改 `src/finance_core/__init__.py`：只导出稳定且测试需要使用的公共函数或类型。
  - 新增 `samples/sanitized/reconcile_rules.example.json`：提供脱敏、可提交的示例规则配置。
  - 新增或修改 `tests/` 下测试，覆盖本阶段规则行为。
- 关键接口、函数或命令：
  - `load_rules_config(path: str | Path | None) -> RulesConfig`：未传路径时返回内置默认规则；传入非法 JSON 或非法字段时抛出可转换为退出码 `2` 的错误。
  - `map_account(transaction: TransactionRecord, config: RulesConfig) -> AccountMappingResult`：返回建议账户和命中方式。
  - `suggest_category(transaction: TransactionRecord, config: RulesConfig) -> CategorySuggestion`：返回建议分类、二级分类和命中关键词；未命中时返回「待分类」。
  - `resolve_special_policy(transaction: TransactionRecord, config: RulesConfig) -> str`：返回 `exclude_missing`、`report_only` 或 `include_expense`。
  - `find_weak_match_candidates(external, qianji_transactions, config) -> list[WeakMatchCandidate]`：只基于金额一致、收支方向一致、日期差不超过配置值、关键词交集存在来判断。
  - `find_missing_transactions(qianji_transactions, external_transactions, config=None)`：继续支持不传配置，默认规则行为兼容第一阶段。
  - `run_reconcile_cli(argv: list[str]) -> int`：新增 `--rules-config` 参数后仍保持可测试入口。
- 数据结构或字段映射：
  - 账户映射使用来源和原始付款方式组合判断：
    - `wechat:零钱` 优先于来源默认 `wechat`。
    - `alipay:余额` 优先于来源默认 `alipay`。
    - `contains` 规则按配置顺序匹配，第一条命中生效。
    - 均未命中时使用 `account_mapping.default_account`。
  - 分类建议使用交易对方、商品说明、备注、原始分类的合并文本进行关键词匹配：
    - 按 `category_rules` 配置顺序匹配，第一条命中生效。
    - 未命中时分类为「待分类」，二级分类为空。
    - 不得使用 LLM、联网 API 或外部模型做分类。
  - 特殊流水策略由 `transaction.special_type` 决定：
    - `exclude_missing` 和 `report_only` 均不进入疑似漏记 CSV。
    - `include_expense` 只有在方向为支出且未匹配时才进入疑似漏记 CSV。
    - 未配置的特殊类型按 `report_only` 处理，并在报告中提示「使用默认特殊策略」。
  - 弱匹配候选只使用可解释字段：
    - 金额必须完全一致。
    - 收支方向必须一致。
    - 日期差不超过 `weak_match.max_days`。
    - 交易对方、商品说明、备注、分类中存在长度不小于 `weak_match.min_keyword_length` 的共同关键词。
    - 共同关键词应通过本地字符串规范化得到：去空白、统一大小写、过滤常见无意义词，例如「支付」「付款」「消费」「订单」。
  - 弱匹配默认模式为 `suggest_only`：
    - 报告中展示弱匹配候选和原因。
    - `MatchLevel` 可仍为 `UNMATCHED`，疑似漏记 CSV 仍生成该流水。
    - 只有用户在配置中显式设置 `weak_match.mode = "confirm"` 时，弱匹配才可作为正式匹配。
- 错误处理要求：
  - `--rules-config` 指向不存在的文件，返回退出码 `2`。
  - 配置文件不是合法 JSON，返回退出码 `2`。
  - 配置字段类型错误或策略值不在允许枚举内，返回退出码 `2`。
  - 单条规则缺少可选字段时应使用默认值；缺少必填字段时整个配置无效。
  - 规则配置错误不得导致输出部分成功；进入对账前必须完成配置校验。
- 隐私与脱敏要求：
  - 示例规则只能使用脱敏账户名和泛化关键词，不得提交真实银行卡尾号、真实商户、真实备注和私人路径。
  - 终端输出和 JSON 摘要只能报告命中数量、策略名称和文件名，不打印完整原始付款方式、商户名、备注、账户名和绝对路径。
  - Markdown 报告可以展示建议账户、建议分类、匹配级别和原因，但不得额外展开原始账单行。
  - 测试用例只能使用 `samples/sanitized/` 下脱敏样例或测试临时生成文件。

## 6. 测试计划

- 单元测试：
  - `load_rules_config(None)` 返回内置默认规则。
  - 合法 JSON 配置能覆盖默认账户、来源默认账户、精确映射、包含关键词映射、分类规则、特殊流水策略和弱匹配参数。
  - 非法 JSON、非法策略值、非法弱匹配模式、错误字段类型会被拒绝，并可映射为退出码 `2`。
  - 账户映射优先级为：精确映射 > 包含关键词映射 > 来源默认账户 > 全局默认账户。
  - 分类建议按规则顺序命中，未命中时返回「待分类」。
  - 特殊流水策略能区分 `exclude_missing`、`report_only` 和 `include_expense`。
  - 弱匹配候选必须满足金额一致、方向一致、日期差范围内和关键词交集存在；任一条件不满足都不能成为候选。
  - `weak_match.mode = "suggest_only"` 时弱候选不阻止疑似漏记生成。
  - `weak_match.mode = "confirm"` 时弱候选可作为正式匹配，并从疑似漏记中排除。
- 集成或端到端测试：
  - 使用第一阶段的脱敏样例和 `samples/sanitized/reconcile_rules.example.json` 跑通 CLI。
  - 断言疑似漏记 CSV 中的「账户1」来自映射规则，而不是直接复制外部账单付款方式。
  - 断言疑似漏记 CSV 中至少一条记录能命中分类建议；未命中记录保持「待分类」。
  - 断言 Markdown 报告包含「规则配置」「账户映射」「分类建议」「弱匹配候选」「特殊流水策略」等章节或统计项。
  - 断言 JSON 摘要包含 `rule_stats`、`mapping_stats`、`category_stats`、`special_policy_stats` 和 `weak_match_stats`。
  - 断言未传 `--rules-config` 的旧命令仍能成功运行。
- 真实文件只读验证（如适用）：
  - 用户确认 Spec 后，实现阶段可在本地使用真实文件路径进行只读验证。
  - 真实规则配置应保存在仓库外，例如 `.tmp/local-rules/reconcile_rules.local.json`，不得提交。
  - 验证记录只保留命令形态、退出码和脱敏统计，不保留文件内容、真实账户名、真实商户名或私人路径。
- 不应进入仓库的文件或数据：
  - 真实钱迹、微信、支付宝账单。
  - 真实账户映射配置。
  - 包含真实银行卡尾号、真实商户、真实备注、余额、订单号、邮箱或本机私人路径的输出文件。
  - 临时输出目录和本地验证产物。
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
  --output-dir .tmp/reconcile-rules/2026-05
```

## 7. 验收 Checklist

- [ ] Spec 已经用户确认。
- [ ] CLI 支持可选参数 `--rules-config`，未传入时保持第一阶段默认行为可用。
- [ ] 新增脱敏示例配置 `samples/sanitized/reconcile_rules.example.json`。
- [ ] 账户映射支持精确映射、包含关键词映射、来源默认账户和全局默认账户。
- [ ] 疑似漏记 CSV 的「账户1」使用账户映射结果。
- [ ] 分类建议支持关键词规则，未命中时使用「待分类」。
- [ ] 疑似漏记 CSV 的「分类」「二级分类」使用分类建议结果。
- [ ] 特殊流水策略支持 `exclude_missing`、`report_only` 和 `include_expense`。
- [ ] 强匹配、中匹配和未匹配原因在报告中可解释。
- [ ] 弱匹配候选支持 `off`、`suggest_only` 和 `confirm` 三种模式。
- [ ] 默认 `suggest_only` 模式下，弱匹配候选不阻止疑似漏记生成。
- [ ] 配置错误在进入对账前返回退出码 `2`，不生成部分输出。
- [ ] Markdown 报告包含规则配置、账户映射、分类建议、弱匹配候选和特殊流水策略统计。
- [ ] JSON 摘要包含规则统计，但不包含完整商户、备注、账户名、原始账单行或绝对路径。
- [ ] 核心金额核对不依赖 LLM、联网 API 或外部模型。
- [ ] 自动化测试通过。
- [ ] 必要的真实样例只读验证通过。
- [ ] 没有提交真实账单、真实账户配置、密钥、私人路径等敏感信息。
- [ ] Codex review 通过。
- [ ] `docs/checklist.md` 已更新。

## 8. 交付说明

- 实现分支：本 Spec 确认后，在当前工作树或用户指定的隔离 worktree 中实施。
- 主要提交：本 Spec 仅定义实施范围；实现提交在下一阶段按中文提交规范产生。
- 验证命令与结果：实现阶段至少运行 `pytest`，并分别验证带 `--rules-config` 和不带 `--rules-config` 的 CLI 闭环。
- 已知限制：
  - 阶段 2 仍不做余额核对，因此无法判断总资产是否完全对齐。
  - 阶段 2 的分类建议只做本地关键词规则，不保证一次命中真实钱迹分类体系中的所有分类。
  - 弱匹配默认只作为候选提示，不默认抵消疑似漏记；如用户显式启用 `confirm`，需要在验收时重点检查误匹配风险。
  - 账户映射默认值只能提供通用兜底；用户的真实账户名需要在仓库外的本地配置中维护。
  - 阶段 2 不接 LLM，报告只包含规则统计和基础说明。
