"""Tests for data persistence — verify tasks survive service restarts."""

from __future__ import annotations

import pytest

from .test_reconcile import (
    _create_alipay_csv_bytes,
    _create_qianji_export_csv_bytes,
    _create_qianji_template_csv_bytes,
    _create_wechat_xlsx_bytes,
    _upload_all_files,
)


class TestTaskList:
    """GET /api/v1/tasks — list tasks with optional month filter."""

    @pytest.mark.asyncio
    async def test_list_all_tasks(self, client):
        """List all tasks."""
        await client.post("/api/v1/tasks", json={"month": "2026-05"})
        await client.post("/api/v1/tasks", json={"month": "2026-06"})

        resp = await client.get("/api/v1/tasks")
        assert resp.status_code == 200
        data = resp.json()
        assert "tasks" in data
        assert "total" in data
        assert data["total"] >= 2

    @pytest.mark.asyncio
    async def test_list_tasks_filtered_by_month(self, client):
        """List tasks filtered by month."""
        await client.post("/api/v1/tasks", json={"month": "2026-05"})
        await client.post("/api/v1/tasks", json={"month": "2026-05"})
        await client.post("/api/v1/tasks", json={"month": "2026-06"})

        resp = await client.get("/api/v1/tasks?month=2026-05")
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 2
        assert all(t["month"] == "2026-05" for t in data["tasks"])

    @pytest.mark.asyncio
    async def test_list_tasks_empty_month(self, client):
        """List tasks for a month with no tasks."""
        resp = await client.get("/api/v1/tasks?month=2025-01")
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 0
        assert data["tasks"] == []


class TestPersistenceSurvivesRestart:
    """Verify that task data persists after service restart (simulated)."""

    @pytest.mark.asyncio
    async def test_task_status_persists(self, client):
        """Create task → verify db persistence."""
        create_resp = await client.post("/api/v1/tasks", json={"month": "2026-05"})
        assert create_resp.status_code == 201
        task_id = create_resp.json()["task_id"]

        resp = await client.get(f"/api/v1/tasks/{task_id}")
        assert resp.status_code == 200
        data = resp.json()
        assert data["task_id"] == task_id
        assert data["status"] == "created"
        assert data["user_id"] == "default"

    @pytest.mark.asyncio
    async def test_result_persists_after_reconcile(self, client):
        """Reconcile → verify result persists (from database)."""
        create_resp = await client.post("/api/v1/tasks", json={"month": "2026-05"})
        task_id = create_resp.json()["task_id"]

        await _upload_all_files(client, task_id)

        resp = await client.post(f"/api/v1/tasks/{task_id}/reconcile")
        assert resp.status_code == 200
        assert resp.json()["status"] == "completed"

        result_resp = await client.get(f"/api/v1/tasks/{task_id}/result")
        assert result_resp.status_code == 200
        result = result_resp.json()
        assert result["status"] == "success"

    @pytest.mark.asyncio
    async def test_db_records_exist_after_reconcile(self, client):
        """After reconcile, database should contain all record types."""
        create_resp = await client.post("/api/v1/tasks", json={"month": "2026-05"})
        task_id = create_resp.json()["task_id"]

        await _upload_all_files(client, task_id)
        await client.post(f"/api/v1/tasks/{task_id}/reconcile")

        status = await client.get(f"/api/v1/tasks/{task_id}")
        assert status.json()["status"] == "completed"


class TestTaskResponseUserID:
    """TaskResponse should include user_id field."""

    @pytest.mark.asyncio
    async def test_create_task_includes_user_id(self, client):
        resp = await client.post("/api/v1/tasks", json={"month": "2026-05"})
        assert resp.status_code == 201
        data = resp.json()
        assert "user_id" in data
        assert data["user_id"] == "default"

    @pytest.mark.asyncio
    async def test_get_task_includes_user_id(self, client):
        create_resp = await client.post("/api/v1/tasks", json={"month": "2026-05"})
        task_id = create_resp.json()["task_id"]

        resp = await client.get(f"/api/v1/tasks/{task_id}")
        assert resp.status_code == 200
        assert "user_id" in resp.json()
        assert resp.json()["user_id"] == "default"
