from __future__ import annotations

import json
from pathlib import Path

from finance_core.models import RulesConfig

_VALID_POLICIES = {"exclude_missing", "report_only", "include_expense"}
_VALID_WEAK_MODES = {"off", "suggest_only", "confirm"}


def load_rules_config(path: str | Path | None) -> RulesConfig:
    """Load a rules configuration file.

    Args:
        path: Path to JSON config file, or ``None`` for built-in defaults.

    Returns:
        A validated ``RulesConfig``.

    Raises:
        FileNotFoundError: The config file does not exist.
        ValueError: The config is not valid JSON, or contains invalid field
            types / enum values.
    """
    if path is None:
        return RulesConfig()

    config_path = Path(path)

    if not config_path.exists():
        raise FileNotFoundError(f"规则配置文件不存在: {config_path.name}")

    try:
        raw_text = config_path.read_text(encoding="utf-8")
    except Exception as exc:
        raise ValueError(f"规则配置文件无法读取: {exc}")

    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"规则配置文件不是合法 JSON: {exc}")

    if not isinstance(data, dict):
        raise ValueError("规则配置文件必须是 JSON 对象")

    return _build_config(data)


def _build_config(data: dict) -> RulesConfig:
    """Build a RulesConfig from a parsed JSON dict, validating as we go.

    Starts from built-in defaults and only overrides fields explicitly
    provided by the user.  Missing optional fields keep their default values.
    """
    defaults = RulesConfig()

    # ── account_mapping ──────────────────────────────────────────────
    mapping_data = data.get("account_mapping")
    default_account = defaults.default_account
    source_defaults = defaults.source_defaults
    exact_accounts = defaults.exact_accounts
    contains_accounts = defaults.contains_accounts

    if mapping_data is not None:
        if not isinstance(mapping_data, dict):
            raise ValueError("account_mapping 必须是 JSON 对象")

        if "default_account" in mapping_data:
            default_account = _str_field(mapping_data, "default_account", default_account)

        if "source_defaults" in mapping_data:
            sd = mapping_data["source_defaults"]
            if not isinstance(sd, dict):
                raise ValueError("account_mapping.source_defaults 必须是 JSON 对象")
            source_defaults = {str(k): str(v) for k, v in sd.items()}

        if "exact" in mapping_data:
            exact = mapping_data["exact"]
            if not isinstance(exact, dict):
                raise ValueError("account_mapping.exact 必须是 JSON 对象")
            exact_accounts = {str(k): str(v) for k, v in exact.items()}

        if "contains" in mapping_data:
            contains = mapping_data["contains"]
            if not isinstance(contains, list):
                raise ValueError("account_mapping.contains 必须是 JSON 数组")
            contains_accounts = []
            for i, item in enumerate(contains):
                if not isinstance(item, dict):
                    raise ValueError(f"account_mapping.contains[{i}] 必须是 JSON 对象")
                source = str(item.get("source", ""))
                keyword = str(item.get("keyword", ""))
                account = str(item.get("account", ""))
                if not source or not keyword or not account:
                    raise ValueError(
                        f"account_mapping.contains[{i}] 缺少必填字段（source, keyword, account）"
                    )
                contains_accounts.append(
                    {"source": source, "keyword": keyword, "account": account}
                )

    # ── category_rules ──────────────────────────────────────────────
    category_rules = defaults.category_rules
    if "category_rules" in data:
        category_rules_data = data["category_rules"]
        if not isinstance(category_rules_data, list):
            raise ValueError("category_rules 必须是 JSON 数组")
        category_rules = []
        for i, rule in enumerate(category_rules_data):
            if not isinstance(rule, dict):
                raise ValueError(f"category_rules[{i}] 必须是 JSON 对象")
            keywords = rule.get("keywords", [])
            if not isinstance(keywords, list):
                raise ValueError(f"category_rules[{i}].keywords 必须是 JSON 数组")
            category = str(rule.get("category", "待分类"))
            subcategory = str(rule.get("subcategory", ""))
            category_rules.append(
                {
                    "keywords": [str(k) for k in keywords],
                    "category": category,
                    "subcategory": subcategory,
                }
            )

    # ── special_flow_policy ─────────────────────────────────────────
    special_flow_policy = defaults.special_flow_policy
    if "special_flow_policy" in data:
        policy_data = data["special_flow_policy"]
        if not isinstance(policy_data, dict):
            raise ValueError("special_flow_policy 必须是 JSON 对象")
        special_flow_policy = {}
        for key, value in policy_data.items():
            val = str(value)
            if val not in _VALID_POLICIES:
                raise ValueError(
                    f"special_flow_policy['{key}'] 无效策略值 '{val}'，"
                    f"有效值: {', '.join(sorted(_VALID_POLICIES))}"
                )
            special_flow_policy[str(key)] = val

    # ── weak_match ──────────────────────────────────────────────────
    weak_mode = defaults.weak_match_mode
    max_days = defaults.weak_match_max_days
    min_keyword_length = defaults.weak_match_min_keyword_length

    if "weak_match" in data:
        weak_data = data["weak_match"]
        if not isinstance(weak_data, dict):
            raise ValueError("weak_match 必须是 JSON 对象")

        if "mode" in weak_data:
            weak_mode = str(weak_data["mode"])
            if weak_mode not in _VALID_WEAK_MODES:
                raise ValueError(
                    f"weak_match.mode 无效值 '{weak_mode}'，"
                    f"有效值: {', '.join(sorted(_VALID_WEAK_MODES))}"
                )

        if "max_days" in weak_data:
            raw_days = weak_data["max_days"]
            if not isinstance(raw_days, (int, float)) or isinstance(raw_days, bool):
                raise ValueError("weak_match.max_days 必须是数字")
            max_days = int(raw_days)
            if max_days < 0:
                raise ValueError("weak_match.max_days 不能为负数")

        if "min_keyword_length" in weak_data:
            raw_len = weak_data["min_keyword_length"]
            if not isinstance(raw_len, (int, float)) or isinstance(raw_len, bool):
                raise ValueError("weak_match.min_keyword_length 必须是数字")
            min_keyword_length = int(raw_len)
            if min_keyword_length < 1:
                raise ValueError("weak_match.min_keyword_length 必须 >= 1")

    return RulesConfig(
        default_account=default_account,
        source_defaults=source_defaults,
        exact_accounts=exact_accounts,
        contains_accounts=contains_accounts,
        category_rules=category_rules,
        special_flow_policy=special_flow_policy,
        weak_match_mode=weak_mode,
        weak_match_max_days=max_days,
        weak_match_min_keyword_length=min_keyword_length,
    )


def _str_field(data: dict, key: str, default: str) -> str:
    value = data.get(key, default)
    if not isinstance(value, str):
        raise ValueError(f"account_mapping.{key} 必须是字符串")
    return value
