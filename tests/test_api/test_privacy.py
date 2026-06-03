"""Tests for privacy and sanitization in API responses."""

from __future__ import annotations

import json
import pytest

from .test_reconcile import (
    _create_alipay_csv_bytes,
    _create_qianji_export_csv_bytes,
    _create_qianji_template_csv_bytes,
    _create_wechat_xlsx_bytes,
    _upload_all_files,
)


class TestPrivacyInResponses:
    """Verify API responses do not contain sensitive data."""

    def test_error_response_no_absolute_path(self, client):
        """Error responses should not contain absolute file paths."""
        resp = client.get("/api/v1/tasks/tsk_nonexistent")
        assert resp.status_code == 404
        data = resp.json()
        detail = str(data.get("detail", ""))
        # Should not contain any absolute path
        assert "/tmp" not in detail
        assert "/Users" not in detail

    def test_task_response_no_sensitive_fields(self, client):
        """TaskResponse should only contain non-sensitive fields."""
        create_resp = client.post("/api/v1/tasks", json={"month": "2026-05"})
        data = create_resp.json()
        # These are the allowed fields per spec
        allowed_keys = {"task_id", "month", "status", "created_at", "updated_at",
                        "completed_at", "error_message"}
        assert set(data.keys()).issubset(allowed_keys)

    def test_json_summary_matches_cli_format(self, client):
        """JSON summary should have the same structure as CLI output."""
        create_resp = client.post("/api/v1/tasks", json={"month": "2026-05"})
        task_id = create_resp.json()["task_id"]

        _upload_all_files(client, task_id)
        client.post(f"/api/v1/tasks/{task_id}/reconcile")

        result_resp = client.get(f"/api/v1/tasks/{task_id}/result")
        assert result_resp.status_code == 200
        result = result_resp.json()

        # Core fields that should always be present (same as CLI summary)
        required_keys = [
            "month", "processed_at", "status", "counts", "match_stats",
            "missing", "special_count", "output_files", "rule_stats",
            "mapping_stats", "category_stats", "special_policy_stats",
            "weak_match_stats", "balance_check", "liability_summary",
            "cashflow_summary", "spending_by_category", "saving_rate",
            "alerts", "credit_account_stats", "transfer_stats",
            "zero_amount_stats", "one_to_one_match_stats",
        ]
        for key in required_keys:
            assert key in result, f"Missing required key: {key}"

    def test_summary_no_raw_counterparty(self, client):
        """JSON summary should not contain counterparty names or raw bill data."""
        create_resp = client.post("/api/v1/tasks", json={"month": "2026-05"})
        task_id = create_resp.json()["task_id"]

        _upload_all_files(client, task_id)
        client.post(f"/api/v1/tasks/{task_id}/reconcile")

        result_resp = client.get(f"/api/v1/tasks/{task_id}/result")
        result = result_resp.json()

        # Serialize to string for checking
        text = json.dumps(result, ensure_ascii=False)

        # These sensitive items should not appear in the summary
        sensitive_terms = ["交易单号", "商户单号", "对方账号", "交易订单号", "商家订单号"]
        for term in sensitive_terms:
            assert term not in text, f"Found sensitive term in summary: {term}"

    def test_download_result_csv_no_zero_amount_flows(self, client):
        """Result CSV should not contain 0-yuan transactions."""
        create_resp = client.post("/api/v1/tasks", json={"month": "2026-05"})
        task_id = create_resp.json()["task_id"]

        _upload_all_files(client, task_id)
        client.post(f"/api/v1/tasks/{task_id}/reconcile")

        download_resp = client.get(
            f"/api/v1/tasks/{task_id}/files/missing_csv/download"
        )
        assert download_resp.status_code == 200
        content = download_resp.text

        # Should not contain 0.00 amounts in CSV
        import csv
        import io
        reader = csv.DictReader(io.StringIO(content))
        for row in reader:
            amount_str = row.get("金额", "0")
            # Allow 0 only if it's not a data row
            if amount_str and row.get("时间"):  # has time = data row
                assert amount_str != "0.00", "Result CSV contains 0-yuan transaction"
