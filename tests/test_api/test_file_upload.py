"""Tests for file upload and role detection."""

from __future__ import annotations

import pytest


class TestFileUploadQianji:
    """Upload qianji_export CSV."""

    @pytest.mark.asyncio
    async def test_upload_qianji_export(self, client, sample_qianji_export):
        if sample_qianji_export is None:
            pytest.skip("No sanitized qianji_export sample")

        create_resp = await client.post("/api/v1/tasks", json={"month": "2026-05"})
        task_id = create_resp.json()["task_id"]

        files = {"file": ("qianji_export.csv", sample_qianji_export, "text/csv")}
        resp = await client.post(
            f"/api/v1/tasks/{task_id}/files",
            files=files,
            data={"role": "qianji_export"},
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["role"] == "qianji_export"
        assert data["detected_source"] == "qianji_export"
        assert data["filename"] == "qianji_export.csv"
        assert "file_id" in data

    @pytest.mark.asyncio
    async def test_upload_auto_detect_role(self, client, sample_qianji_export):
        """Upload without specifying role — auto-detection."""
        if sample_qianji_export is None:
            pytest.skip("No sanitized qianji_export sample")

        create_resp = await client.post("/api/v1/tasks", json={"month": "2026-05"})
        task_id = create_resp.json()["task_id"]

        files = {"file": ("qianji_export.csv", sample_qianji_export, "text/csv")}
        resp = await client.post(f"/api/v1/tasks/{task_id}/files", files=files)
        assert resp.status_code == 201
        data = resp.json()
        assert data["role"] == "qianji_export"
        assert data["detected_source"] == "qianji_export"


class TestFileUploadAlipay:
    """Upload alipay CSV."""

    @pytest.mark.asyncio
    async def test_upload_alipay(self, client, sample_alipay):
        if sample_alipay is None:
            pytest.skip("No sanitized alipay sample")

        create_resp = await client.post("/api/v1/tasks", json={"month": "2026-05"})
        task_id = create_resp.json()["task_id"]

        files = {"file": ("alipay.csv", sample_alipay, "text/csv")}
        resp = await client.post(
            f"/api/v1/tasks/{task_id}/files",
            files=files,
            data={"role": "alipay"},
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["role"] == "alipay"
        assert data["detected_source"] == "alipay"


class TestFileUploadTemplate:
    """Upload qianji_import_template CSV."""

    @pytest.mark.asyncio
    async def test_upload_template(self, client, sample_qianji_template):
        if sample_qianji_template is None:
            pytest.skip("No sanitized qianji_template sample")

        create_resp = await client.post("/api/v1/tasks", json={"month": "2026-05"})
        task_id = create_resp.json()["task_id"]

        files = {"file": ("qianji_import_template.csv", sample_qianji_template, "text/csv")}
        resp = await client.post(
            f"/api/v1/tasks/{task_id}/files",
            files=files,
            data={"role": "qianji_import_template"},
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["role"] == "qianji_import_template"
        assert data["detected_source"] == "qianji_import_template"


class TestFileUploadErrors:
    """Error cases for file upload."""

    @pytest.mark.asyncio
    async def test_upload_to_nonexistent_task(self, client, sample_qianji_export):
        if sample_qianji_export is None:
            pytest.skip("No sanitized qianji_export sample")

        files = {"file": ("test.csv", sample_qianji_export, "text/csv")}
        resp = await client.post("/api/v1/tasks/tsk_nonexistent/files", files=files)
        assert resp.status_code == 404

    @pytest.mark.asyncio
    async def test_upload_empty_file(self, client):
        create_resp = await client.post("/api/v1/tasks", json={"month": "2026-05"})
        task_id = create_resp.json()["task_id"]

        files = {"file": ("empty.csv", b"", "text/csv")}
        resp = await client.post(f"/api/v1/tasks/{task_id}/files", files=files)
        assert resp.status_code == 400

    @pytest.mark.asyncio
    async def test_upload_invalid_role(self, client, sample_qianji_export):
        if sample_qianji_export is None:
            pytest.skip("No sanitized qianji_export sample")

        create_resp = await client.post("/api/v1/tasks", json={"month": "2026-05"})
        task_id = create_resp.json()["task_id"]

        files = {"file": ("test.csv", sample_qianji_export, "text/csv")}
        resp = await client.post(
            f"/api/v1/tasks/{task_id}/files",
            files=files,
            data={"role": "invalid_role"},
        )
        assert resp.status_code == 400

    @pytest.mark.asyncio
    async def test_upload_unsupported_format(self, client):
        create_resp = await client.post("/api/v1/tasks", json={"month": "2026-05"})
        task_id = create_resp.json()["task_id"]

        files = {"file": ("test.txt", b"not a valid bill file", "text/plain")}
        resp = await client.post(f"/api/v1/tasks/{task_id}/files", files=files)
        assert resp.status_code == 415

    @pytest.mark.asyncio
    async def test_upload_role_mismatch(self, client, sample_qianji_export):
        """Upload qianji export but claim it's alipay."""
        if sample_qianji_export is None:
            pytest.skip("No sanitized qianji_export sample")

        create_resp = await client.post("/api/v1/tasks", json={"month": "2026-05"})
        task_id = create_resp.json()["task_id"]

        files = {"file": ("qianji.csv", sample_qianji_export, "text/csv")}
        resp = await client.post(
            f"/api/v1/tasks/{task_id}/files",
            files=files,
            data={"role": "alipay"},
        )
        assert resp.status_code == 415
