# 第一阶段：本地对账 CLI 闭环 Spec

## 1. 背景

- 当前阶段要解决的问题：在不接入 AstrBot、FastAPI、PostgreSQL 和 LLM 的前提下，先让 `finance-core` 能通过本地命令行读取钱迹、微信、支付宝账单，完成目标月份过滤、规则匹配、疑似漏记识别，并生成钱迹可导入 CSV 和月度 Markdown 报告。
- 上一阶段已完成内容：
  - `docs/real-bill-format-contract.md` 已锁定钱迹导出 CSV、钱迹导入模板 V10、微信支付 XLSX、支付宝交易明细 CSV 的真实字段格式。
  - `src/finance_core/` 已有基础解析、匹配和钱迹导入 CSV 导出能力。
  - `tests/test_real_format_contract.py` 已覆盖脱敏样例的格式识别、解析、匹配和导出模板顺序。
- 相关文档或代码：
  - `docs/requirement.md`
  - `docs/roadmap.md`
  - `docs/spec-template.md`
  - `src/finance_core/parsers.py`
  - `src/finance_core/matching.py`
  - `src/finance_core/exporters.py`
  - `src/finance_core/models.py`

## 2. 目标

- 本阶段完成后用户能做到什么：
  - 在本地通过一条 CLI 命令输入钱迹导出账单、微信账单、支付宝账单、钱迹导入模板和目标月份。
  - 得到本月疑似漏记流水 CSV，可手动导入钱迹。
  - 得到本月 Markdown 对账报告，可查看处理统计、匹配统计、疑似漏记概览和特殊流水概览。
  - 在命令行看到脱敏处理摘要，确认本次处理成功或失败原因。
- 可观察的成功结果：
  - 命令成功时退出码为 `0`。
  - 输出目录中生成固定命名文件：
    - `missing-qianji-import-YYYY-MM.csv`
    - `reconcile-report-YYYY-MM.md`
    - `summary-YYYY-MM.json`
  - 报告中包含钱迹、微信、支付宝的目标月份流水数量、支出总额、收入总额、强匹配数、中匹配数、未匹配数、疑似漏记笔数和疑似漏记总金额。
  - CLI 不打印完整商户名、备注、账户名、余额文本或原始账单内容。

## 3. 非目标

- 本阶段明确不做：
  - 不接入 AstrBot、NapCat、QQ 消息、文件收发或定时提醒。
  - 不启动 FastAPI 服务，不设计 HTTP API。
  - 不接入 PostgreSQL，不做持久化数据表。
  - 不接入 LLM，不生成 AI 总结建议。
  - 不解析 ZIP、加密压缩包、邮箱附件、京东白条或美团月付结构化账单。
  - 不做真实余额文本解析和总资产余额核对。
  - 不实现复杂分类建议、账户映射配置或商户关键词弱匹配。
  - 不自动修改钱迹账本，不调用钱迹 API。
- 后续阶段再做：
  - 阶段 2：账户映射、特殊流水策略增强和可解释匹配规则增强。
  - 阶段 3：余额、负债和固定月报结构增强。
  - 阶段 4 以后：FastAPI、PostgreSQL、AstrBot、提醒、LLM 和部署。

## 4. 输入与输出契约

### 输入

| 输入 | 类型 / 格式 | 来源 | 约束 |
| --- | --- | --- | --- |
| 目标月份 | `YYYY-MM` 字符串 | CLI 参数 `--month` | 必填；按本地日期过滤，包含当月第一天 `00:00:00`，不包含下月第一天 `00:00:00` |
| 钱迹导出账单 | CSV，UTF-8 BOM | CLI 参数 `--qianji-export` | 必填；可能是初始账本全量导出，必须按目标月份过滤 |
| 微信账单 | XLSX，`Sheet1` | CLI 参数 `--wechat-bill` | 必填；表头按 `docs/real-bill-format-contract.md` 扫描识别 |
| 支付宝账单 | CSV，GB18030 | CLI 参数 `--alipay-bill` | 必填；需跳过导出说明并定位交易明细表头 |
| 钱迹导入模板 | CSV，UTF-8 BOM | CLI 参数 `--qianji-template` | 必填；导出 CSV 必须保持模板字段顺序 |
| 输出目录 | 本地目录路径 | CLI 参数 `--output-dir` | 必填；不存在时自动创建，已存在时只覆盖本阶段约定命名的输出文件 |

建议命令形态：

```bash
python -m finance_core.cli reconcile \
  --month 2026-05 \
  --qianji-export samples/sanitized/qianji_export.csv \
  --wechat-bill .tmp/reconcile/fixtures/wechat-2026-05.xlsx \
  --alipay-bill samples/sanitized/alipay.csv \
  --qianji-template samples/sanitized/qianji_import_template.csv \
  --output-dir out/reconcile/2026-05
```

### 输出

| 输出 | 类型 / 格式 | 去向 | 验收标准 |
| --- | --- | --- | --- |
| 疑似漏记导入文件 | CSV，字段顺序等于钱迹导入模板 V10 | 输出目录 `missing-qianji-import-YYYY-MM.csv` | 首行为模板表头；只包含疑似漏记支出；金额保留 2 位小数；时间格式兼容钱迹导入 |
| 月度对账报告 | Markdown | 输出目录 `reconcile-report-YYYY-MM.md` | 包含处理摘要、输入文件识别结果、匹配统计、疑似漏记表格、特殊流水概览和已知限制 |
| 机器可读摘要 | JSON | 输出目录 `summary-YYYY-MM.json` | 不包含完整商户名、备注、账户名；包含数量、金额汇总、输出文件名和退出状态 |
| 终端摘要 | 标准输出 | 当前终端 | 只打印目标月份、输入来源类型、记录数量、匹配数量、疑似漏记数量、输出文件路径 |
| 错误信息 | 标准错误 | 当前终端 | 失败时包含错误类型和处理建议，不包含原始账单行内容和敏感字段 |

### 退出码

| 退出码 | 含义 | 触发条件 |
| --- | --- | --- |
| `0` | 成功 | 已生成全部约定输出文件 |
| `2` | 参数错误 | 缺少必填参数、月份格式错误、路径不存在或输出路径不可写 |
| `3` | 文件识别或解析失败 | 无法识别账单来源、找不到表头、时间或金额无法解析 |
| `4` | 对账失败 | 标准化、月份过滤、匹配或导出过程中出现业务异常 |
| `5` | 隐私保护失败 | 输出摘要或日志检测到不应打印的敏感原文 |

## 5. 设计与实现约束

- 需要新增或修改的模块：
  - 新增 `src/finance_core/cli.py`：解析 CLI 参数、编排本地对账流程、写出文件、控制退出码。
  - 新增 `src/finance_core/reports.py`：生成 Markdown 报告和脱敏 JSON 摘要。
  - 可新增 `src/finance_core/periods.py`：解析 `YYYY-MM` 并过滤目标月份流水。
  - 可修改 `src/finance_core/__init__.py`：只导出后续公共 API 需要的稳定函数。
  - 可修改 `pyproject.toml`：如需要，增加 console script，例如 `finance-reconcile = "finance_core.cli:main"`；若增加入口，测试必须覆盖。
  - 新增或修改 `tests/` 下测试，覆盖本阶段 CLI 闭环。
- 关键接口、函数或命令：
  - `run_reconcile_cli(argv: list[str]) -> int` 或同等可测试入口，用于单元测试绕开真实进程。
  - `filter_transactions_by_month(records, month)`，只保留目标月份流水。
  - `build_markdown_report(...) -> str`，生成固定结构 Markdown。
  - `build_summary_json(...) -> dict`，生成脱敏摘要。
  - `main() -> int`，作为 `python -m finance_core.cli` 入口。
- 数据结构或字段映射：
  - 标准化流水继续使用 `TransactionRecord`。
  - 匹配结果继续使用 `MatchResult`，阶段 1 只要求强匹配和中匹配：
    - 强匹配：金额一致、日期一致、收支方向一致。
    - 中匹配：金额一致、日期相差 1 天以内、收支方向一致。
    - 未匹配：不满足强 / 中匹配。
  - 疑似漏记继续使用 `MissingTransaction`。
  - 特殊流水排除范围沿用当前最小集合：退款、转账、红包、提现、群收款；手续费可作为普通支出参与漏记识别。
  - 钱迹导入 CSV 字段顺序以用户提供的钱迹导入模板为准，不在代码中重新排列成另一套顺序。
- 月份过滤要求：
  - 钱迹导出账单必须按目标月份过滤，因为当前用户未购买钱迹专业版，只能导出初始账本全量数据。
  - 微信和支付宝账单也必须按目标月份过滤，避免账单文件跨月时污染统计。
  - 时间比较使用账单中的本地时间，不在本阶段引入时区转换。
- 报告结构要求：
  - `# YYYY-MM 月度本地对账报告`
  - `## 处理摘要`
  - `## 输入文件`
  - `## 流水统计`
  - `## 匹配结果`
  - `## 疑似漏记流水`
  - `## 特殊流水概览`
  - `## 输出文件`
  - `## 已知限制`
- 错误处理要求：
  - 参数校验失败时，在进入文件解析前返回退出码 `2`。
  - 某个文件无法识别或解析时，返回退出码 `3`，错误信息指出文件角色，例如「微信账单解析失败」，但不输出原始行内容。
  - 输出目录创建或写文件失败时，返回退出码 `2` 或 `4`，并提示检查路径权限。
  - 任一输出文件生成失败时，本次命令视为失败，不报告部分成功。
- 隐私与脱敏要求：
  - 终端输出、日志和 `summary-YYYY-MM.json` 禁止包含完整商户名、备注、账户名、原始账单行、绝对输入文件路径。
  - Markdown 报告可以包含疑似漏记流水的必要排查信息，但应优先使用「来源、日期、金额、类型、特殊标记、建议备注」这类最小字段；如包含商户或备注，必须来自待导入 CSV 的必要备注字段，不额外展开原始账单内容。
  - 测试用例只能使用 `samples/sanitized/` 下脱敏样例或测试临时生成文件。
  - 真实个人账单文件只允许本地只读验证，不得复制到仓库、测试快照或提交历史。

## 6. 测试计划

- 单元测试：
  - 月份解析：接受 `2026-05`，拒绝 `2026/05`、`2026-5`、空值。
  - 月份过滤：钱迹全量导出中只保留目标月份，跨月边界记录不进入结果。
  - 报告生成：Markdown 包含固定章节、核心统计和输出文件名。
  - 摘要生成：JSON 不包含完整商户、备注、账户名和绝对输入路径。
  - 退出码映射：参数错误、文件不存在、解析失败分别返回约定退出码。
- 集成或端到端测试：
  - 使用 `samples/sanitized/qianji_export.csv`、`samples/sanitized/alipay.csv`、测试临时生成的微信 XLSX 和 `samples/sanitized/qianji_import_template.csv` 跑通 CLI。
  - 断言输出目录生成 `missing-qianji-import-YYYY-MM.csv`、`reconcile-report-YYYY-MM.md`、`summary-YYYY-MM.json`。
  - 断言导入 CSV 表头等于钱迹导入模板 V10 字段顺序。
  - 断言疑似漏记 CSV 只包含未匹配的普通支出，不包含退款、转账、红包、提现、群收款。
- 真实文件只读验证（如适用）：
  - 用户确认 Spec 后，实现阶段可在本地使用真实文件路径进行只读验证。
  - 验证命令不写入真实账单所在目录，只写入显式指定的临时输出目录。
  - 验证记录只保留命令形态、退出码和脱敏统计，不保留文件内容。
- 不应进入仓库的文件或数据：
  - 真实钱迹、微信、支付宝账单。
  - 包含真实商户、备注、账户、余额、订单号、邮箱或本机私人路径的输出文件。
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
  --output-dir .tmp/reconcile/2026-05
```

## 7. 验收 Checklist

- [ ] Spec 已经用户确认。
- [ ] CLI 支持 `--month`、`--qianji-export`、`--wechat-bill`、`--alipay-bill`、`--qianji-template`、`--output-dir`。
- [ ] 钱迹、微信、支付宝流水均按目标月份过滤。
- [ ] 对账规则严格使用金额、日期、收支方向，不使用 LLM 判断金额是否匹配。
- [ ] 疑似漏记只包含外部账单存在、钱迹未匹配的普通支出。
- [ ] 退款、转账、红包、提现、群收款不会进入疑似漏记 CSV。
- [ ] 钱迹导入 CSV 字段顺序与模板 V10 一致。
- [ ] Markdown 报告和 JSON 摘要生成成功。
- [ ] 终端输出、错误信息、JSON 摘要和测试快照不泄露完整商户、备注、账户名、原始账单内容或真实路径。
- [ ] 自动化测试通过。
- [ ] 必要的真实样例只读验证通过。
- [ ] 没有提交真实账单、密钥、路径等敏感信息。
- [ ] Codex review 通过。
- [ ] `docs/checklist.md` 已更新。

## 8. 交付说明

- 实现分支：本 Spec 确认后，在当前工作树或用户指定的隔离 worktree 中实施。
- 主要提交：本 Spec 仅定义实施范围；实现提交在下一阶段按中文提交规范产生。
- 验证命令与结果：实现阶段至少运行 `pytest` 和一次本地 CLI 闭环验证，并在交付说明中记录脱敏结果。
- 已知限制：
  - 阶段 1 不做余额核对，因此报告不能判断总资产是否完全对齐。
  - 阶段 1 不做账户映射配置，支付宝银行卡付款方式会先按账单中的账户字段写入建议账户。
  - 阶段 1 不做商户关键词弱匹配，可能存在同金额、近日期交易的误匹配或漏匹配，需要在阶段 2 增强可解释规则。
  - 阶段 1 不接 LLM，报告只包含规则统计和基础说明。
