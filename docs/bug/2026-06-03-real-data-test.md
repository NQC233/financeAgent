# 真实数据测试 Bug 修复记录

**日期：** 2026-06-03
**触发场景：** 使用 2026 年 6 月真实账单数据（钱迹、微信、支付宝）首次端到端测试

---

## Bug 1：一对一匹配候选回退缺失

### 现象

支付宝有 2 笔同日同金额昆明地铁记录（06-01 10:08 ¥3.00、06-01 10:56 ¥3.00），钱迹也有对应 2 笔。程序只成功匹配第 1 笔，第 2 笔因候选已被占用而标记为「未匹配／已被其他外部流水占用」，导致误报为疑似漏记。

### 根因

`matching.py` 的 `reconcile_transactions` 在遍历外部流水时，`_match_one_with_config` 始终返回第一个满足级别的钱迹候选。当该候选已被前一笔外部流水占用时，直接将结果改为 `UNMATCHED`，但**不会尝试同级别的下一个可用候选**。

### 修复

`_match_one_with_config` 新增 `exclude_ids: set[int] | None` 参数。`reconcile_transactions` 维护 `used_qianji_ids` 集合，每次匹配后将成功占用的钱迹流水 `id` 加入集合，并传入下一次匹配调用。`_match_one_with_config` 在强匹配、中匹配、弱匹配各阶段从候选列表中排除已占用的 ID，自动回退到下一个可用候选。

### 验证

| 指标 | 修复前 | 修复后 |
|------|--------|--------|
| 强匹配 | 15 | **16** |
| 未匹配 | 7 | **6** |
| 阻止重复匹配 | 2 | **1** |
| 疑似漏记 | 3 笔 | **2 笔** |
| ¥3.00 昆明地铁 | 误报漏记 | **正确匹配** |

### 影响范围

- `src/finance_core/matching.py`：`reconcile_transactions`、`_match_one_with_config`

---

## Bug 2：特殊类型流水被误归类为手续费

### 现象

微信零钱提现 ¥1000.9 的备注为「服务费¥0.90」，程序同时将这条流水识别为「提现」（排除漏记）和「手续费支出」（fee_expenses 计数 +1），造成双重归类。

同时，`transfer_stats.fee_expenses` 在修复前报告 1 笔手续费，但实际上这 ¥1000.9 是提现本金，不是手续费。真正的 ¥0.90 手续费是钱迹内部记录，不存在于外部账单中。

### 根因

`transaction_rules.py` 的 `classify_transaction_treatment` 中，`fee_expense` 检查（第 3 步）位于 `transfer_candidate` 检查（第 6 步）之前，且没有排除已识别的特殊类型。`_build_search_text` 会拼接备注字段，「服务费」关键词命中后直接返回 `fee_expense`，但该交易的 `special_type` 已被解析器正确设为「提现」——整个交易金额是提现本金，不是手续费。

### 修复

新增 `_is_non_fee_special_type` 函数和 `_NON_FEE_SPECIAL_TYPES` 常量（`frozenset({"提现", "转账", "红包", "群收款", "退款"})`）。在 `classify_transaction_treatment` 第 3 步 `fee_expense` 检查前，先判断 `special_type` 是否属于这些特殊类型——如果是则跳过手续费分类，让流水按其主类型（提现、转账等）继续处理。

### 验证

| 指标 | 修复前 | 修复后 |
|------|--------|--------|
| fee_expenses | 1 | **0** |
| 微信 ¥1000.9 提现归类 | 双重（提现 + 手续费） | **仅提现** |

### 影响范围

- `src/finance_core/transaction_rules.py`：新增 `_is_non_fee_special_type`、`_NON_FEE_SPECIAL_TYPES`，修改 `classify_transaction_treatment` 第 3 步逻辑

---

## 非 Bug 发现

### 配置增强建议：银行关键词映射

支付宝中「农业银行储蓄卡(3573)」未命中 `reconcile_rules.example.json` 的 `contains` 规则（当前只配了 `招商银行`），回退到来源默认「支付宝余额」。用户在钱迹中记为「支付宝&农行」。

这不是代码 Bug，可通过在本地规则配置中增加银行关键词映射解决：

```json
{
  "source": "alipay",
  "keyword": "农业银行",
  "account": "农行卡"
}
```

### 提现金额不匹配（预期行为）

微信提现 ¥1000.9（含手续费 ¥0.9）vs 钱迹记录 ¥1000.0（本金），金额不一致导致无法自动匹配。当前策略（排除漏记 + 仅报告）是合理的，属于提现流水的天然特点。

---

## 测试结果

- 自动化测试：248 项全部通过
- 真实数据 CLI：退出码 0，3 个输出文件均生成
- 隐私检查：输出文件不含敏感字段