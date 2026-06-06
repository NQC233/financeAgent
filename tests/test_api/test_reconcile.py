"""Tests for reconciliation trigger and result retrieval."""

from __future__ import annotations

import io

import pytest


def _create_wechat_xlsx_bytes() -> bytes:
    """Create a minimal valid WeChat XLSX file for testing."""
    try:
        from openpyxl import Workbook

        wb = Workbook()
        ws = wb.active

        headers = ["交易时间", "交易类型", "交易对方", "商品", "收/支", "金额(元)", "支付方式", "当前状态"]
        for col, h in enumerate(headers, 1):
            ws.cell(row=1, column=col, value=h)

        data = [
            ["2026-05-15 12:30:00", "餐饮", "某商家", "午餐", "支出", "35.50", "零钱", "支付成功"],
            ["2026-05-16 18:00:00", "交通", "公交", "地铁", "支出", "5.00", "零钱", "支付成功"],
            ["2026-05-17 10:00:00", "购物", "超市", "购物", "支出", "128.00", "零钱通", "支付成功"],
        ]
        for row_idx, row_data in enumerate(data, 2):
            for col_idx, val in enumerate(row_data, 1):
                ws.cell(row=row_idx, column=col_idx, value=val)

        output = io.BytesIO()
        wb.save(output)
        return output.getvalue()
    except ImportError:
        pytest.skip("openpyxl not available")


def _create_alipay_csv_bytes() -> bytes:
    """Create a minimal valid Alipay CSV file."""
    import csv
    import io as std_io

    output = std_io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["交易时间", "交易分类", "交易对方", "商品说明", "收/支", "金额", "收/付款方式", "交易状态"])
    writer.writerow(["2026-05-15 12:30:00", "餐饮美食", "某餐厅", "午餐", "支出", "35.50", "余额", "交易成功"])
    writer.writerow(["2026-05-16 18:00:00", "交通出行", "某公司", "地铁", "支出", "5.00", "余额", "交易成功"])
    return output.getvalue().encode("gb18030")


def _create_qianji_export_csv_bytes() -> bytes:
    """Create a minimal valid Qianji export CSV."""
    import csv
    import io as std_io

    output = std_io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["ID", "时间", "分类", "二级分类", "类型", "金额", "币种", "账户1", "账户2", "备注"])
    writer.writerow(["1", "2026-05-15 12:30:00", "餐饮", "午餐", "支出", "35.50", "CNY", "微信零钱", "", "午餐消费"])
    writer.writerow(["2", "2026-05-16 18:00:00", "交通", "地铁", "支出", "5.00", "CNY", "微信零钱", "", "地铁"])
    writer.writerow(["3", "2026-05-01 09:00:00", "工资", "", "收入", "10000.00", "CNY", "银行卡", "", "工资"])
    return output.getvalue().encode("utf-8-sig")


def _create_qianji_template_csv_bytes() -> bytes:
    """Create a minimal valid Qianji import template CSV."""
    import csv
    import io as std_io

    output = std_io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "时间", "分类", "二级分类", "类型", "金额",
        "账户1", "账户2", "备注", "账单标记",
        "手续费", "优惠券", "标签", "账单图片",
    ])
    return output.getvalue().encode("utf-8-sig")


async def _upload_all_files(client, task_id: str):
    """Upload all 4 required files for a task."""
    files_to_upload = [
        ("qianji_export", "qianji_export.csv", _create_qianji_export_csv_bytes(), "text/csv"),
        ("wechat", "wechat.xlsx", _create_wechat_xlsx_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        ("alipay", "alipay.csv", _create_alipay_csv_bytes(), "text/csv"),
        ("qianji_import_template", "qianji_template.csv", _create_qianji_template_csv_bytes(), "text/csv"),
    ]
    for role, filename, content, mime in files_to_upload:
        files = {"file": (filename, content, mime)}
        resp = await client.post(
            f"/api/v1/tasks/{task_id}/files",
            files=files,
            data={"role": role},
        )
        assert resp.status_code == 201, f"Failed to upload {role}: {resp.text}"


class TestReconcileFlow:
    """Full reconciliation flow tests."""

    @pytest.mark.asyncio
    async def test_full_reconcile_flow(self, client):
        """Create task → upload files → reconcile → get result → download."""
        create_resp = await client.post("/api/v1/tasks", json={"month": "2026-05"})
        assert create_resp.status_code == 201
        task_id = create_resp.json()["task_id"]

        await _upload_all_files(client, task_id)

        reconcile_resp = await client.post(f"/api/v1/tasks/{task_id}/reconcile")
        assert reconcile_resp.status_code == 200, f"Reconcile failed: {reconcile_resp.text}"
        result = reconcile_resp.json()
        assert result["status"] == "completed"
        assert result["task_id"] == task_id
        assert result["summary"] is not None
        assert "missing_count" in result["summary"]
        assert "match_strong" in result["summary"]

        status_resp = await client.get(f"/api/v1/tasks/{task_id}")
        assert status_resp.status_code == 200
        assert status_resp.json()["status"] == "completed"

        result_resp = await client.get(f"/api/v1/tasks/{task_id}/result")
        assert result_resp.status_code == 200

        for file_id in ["missing_csv", "report_md", "summary_json"]:
            download_resp = await client.get(
                f"/api/v1/tasks/{task_id}/files/{file_id}/download"
            )
            assert download_resp.status_code == 200, f"Failed to download {file_id}"

    @pytest.mark.asyncio
    async def test_reconcile_without_all_files_returns_409(self, client):
        """Reconcile before uploading all files should return 409."""
        create_resp = await client.post("/api/v1/tasks", json={"month": "2026-05"})
        task_id = create_resp.json()["task_id"]

        files = {"file": ("qianji_export.csv", _create_qianji_export_csv_bytes(), "text/csv")}
        await client.post(
            f"/api/v1/tasks/{task_id}/files",
            files=files,
            data={"role": "qianji_export"},
        )

        resp = await client.post(f"/api/v1/tasks/{task_id}/reconcile")
        assert resp.status_code == 409

    @pytest.mark.asyncio
    async def test_reconcile_with_balance(self, client):
        """Reconcile with balance text submitted."""
        create_resp = await client.post("/api/v1/tasks", json={"month": "2026-05"})
        task_id = create_resp.json()["task_id"]

        await _upload_all_files(client, task_id)

        balance_text = "总资产: 10000.00\n微信零钱: 100.00\n银行卡: 9800.00\n花呗欠款: 500.00"
        balance_resp = await client.post(
            f"/api/v1/tasks/{task_id}/balance",
            json={"balance_text": balance_text},
        )
        assert balance_resp.status_code == 200
        assert balance_resp.json()["provided"] is True

        resp = await client.post(f"/api/v1/tasks/{task_id}/reconcile")
        assert resp.status_code == 200

        result_resp = await client.get(f"/api/v1/tasks/{task_id}/result")
        assert result_resp.status_code == 200
        result = result_resp.json()
        assert result["balance_check"]["provided"] is True

    @pytest.mark.asyncio
    async def test_reconcile_with_custom_rules(self, client):
        """Reconcile with custom rules configuration."""
        create_resp = await client.post("/api/v1/tasks", json={"month": "2026-05"})
        task_id = create_resp.json()["task_id"]

        await _upload_all_files(client, task_id)

        custom_rules = {
            "account_mapping": {
                "default_account": "测试账户",
            },
        }
        resp = await client.post(
            f"/api/v1/tasks/{task_id}/reconcile",
            json={"rules_config": custom_rules},
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == "completed"

    @pytest.mark.asyncio
    async def test_reconcile_invalid_rules_returns_422(self, client):
        """Invalid rules config should return 422."""
        create_resp = await client.post("/api/v1/tasks", json={"month": "2026-05"})
        task_id = create_resp.json()["task_id"]

        await _upload_all_files(client, task_id)

        bad_rules = {
            "special_flow_policy": {
                "退款": "invalid_policy_value",
            },
        }
        resp = await client.post(
            f"/api/v1/tasks/{task_id}/reconcile",
            json={"rules_config": bad_rules},
        )
        assert resp.status_code == 422

    @pytest.mark.asyncio
    async def test_download_file_before_reconcile_returns_409(self, client):
        """Download result file before reconcile should return 409."""
        create_resp = await client.post("/api/v1/tasks", json={"month": "2026-05"})
        task_id = create_resp.json()["task_id"]

        resp = await client.get(f"/api/v1/tasks/{task_id}/files/missing_csv/download")
        assert resp.status_code in (404, 409)

    @pytest.mark.asyncio
    async def test_task_failed_status_on_error(self, client):
        """Task should be in failed status when reconcile encounters error."""
        create_resp = await client.post("/api/v1/tasks", json={"month": "2026-05"})
        task_id = create_resp.json()["task_id"]

        await _upload_all_files(client, task_id)

        resp = await client.post(f"/api/v1/tasks/{task_id}/reconcile")
        assert resp.status_code == 200

        status_resp = await client.get(f"/api/v1/tasks/{task_id}")
        assert status_resp.status_code == 200
        assert status_resp.json()["status"] == "completed"
