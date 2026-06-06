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

    @pytest.mark.asyncio
    async def test_error_response_no_absolute_path(self, client):
        """Error responses should not contain absolute file paths."""
        resp = await client.get("/api/v1/tasks/tsk_nonexistent")
        assert resp.status_code == 404
        data = resp.json()
        detail = str(data.get("detail", ""))
        assert "/tmp" not in detail
        assert "/Users" not in detail

    @pytest.mark.asyncio
    async def test_task_response_no_sensitive_fields(self, client):
        """TaskResponse should only contain non-sensitive fields."""
        create_resp = await client.post("/api/v1/tasks", json={"month": "2026-05"})
        data = create_resp.json()
        allowed_keys = {"task_id", "user_id", "month", "status", "created_at",
                        "updated_at", "completed_at", "error_message"}
        assert set(data.keys()).issubset(allowed_keys)

    @pytest.mark.asyncio
    async def test_json_summary_matches_cli_format(self, client):
        """JSON summary should have the same structure as CLI output."""
        create_resp = await client.post("/api/v1/tasks", json={"month": "2026-05"})
        task_id = create_resp.json()["task_id"]

        await _upload_all_files(client, task_id)
        await client.post(f"/api/v1/tasks/{task_id}/reconcile")

        result_resp = await client.get(f"/api/v1/tasks/{task_id}/result")
        assert result_resp.status_code == 200
        result = result_resp.json()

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

    @pytest.mark.asyncio
    async def test_summary_no_raw_counterparty(self, client):
        """JSON summary should not contain counterparty names or raw bill data."""
        create_resp = await client.post("/api/v1/tasks", json={"month": "2026-05"})
        task_id = create_resp.json()["task_id"]

        await _upload_all_files(client, task_id)
        await client.post(f"/api/v1/tasks/{task_id}/reconcile")

        result_resp = await client.get(f"/api/v1/tasks/{task_id}/result")
        result = result_resp.json()

        text = json.dumps(result, ensure_ascii=False)

        sensitive_terms = ["交易单号", "商户单号", "对方账号", "交易订单号", "商家订单号"]
        for term in sensitive_terms:
            assert term not in text, f"Found sensitive term in summary: {term}"

    @pytest.mark.asyncio
    async def test_download_result_csv_no_zero_amount_flows(self, client):
        """Result CSV should not contain 0-yuan transactions."""
        create_resp = await client.post("/api/v1/tasks", json={"month": "2026-05"})
        task_id = create_resp.json()["task_id"]

        await _upload_all_files(client, task_id)
        await client.post(f"/api/v1/tasks/{task_id}/reconcile")

        download_resp = await client.get(
            f"/api/v1/tasks/{task_id}/files/missing_csv/download"
        )
        assert download_resp.status_code == 200
        content = download_resp.text

        import csv
        import io
        reader = csv.DictReader(io.StringIO(content))
        for row in reader:
            amount_str = row.get("金额", "0")
            if amount_str and row.get("时间"):
                assert amount_str != "0.00", "Result CSV contains 0-yuan transaction"
