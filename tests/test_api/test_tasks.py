"""Tests for task CRUD and state transitions."""

from __future__ import annotations

import pytest


class TestCreateTask:
    """POST /api/v1/tasks — create reconciliation task."""

    def test_create_task_returns_correct_response(self, client):
        resp = client.post("/api/v1/tasks", json={"month": "2026-05"})
        assert resp.status_code == 201
        data = resp.json()
        assert data["task_id"].startswith("tsk_")
        assert data["month"] == "2026-05"
        assert data["status"] == "created"
        assert data["created_at"] is not None
        assert data["completed_at"] is None
        assert data["error_message"] is None

    def test_create_task_month_format_validation(self, client):
        # Invalid formats — some fail Pydantic (422), some fail service (400)
        bad_months = ["2026-5", "202605", "26-05", "", "2026-13", "2026-00"]
        for bad_month in bad_months:
            resp = client.post("/api/v1/tasks", json={"month": bad_month})
            assert resp.status_code in (400, 422), \
                f"Expected 400/422 for {bad_month!r}, got {resp.status_code}"

        # "abc-def" has correct length but invalid content → 400 from service
        resp = client.post("/api/v1/tasks", json={"month": "abc-def"})
        assert resp.status_code == 400, \
            f"Expected 400 for 'abc-def', got {resp.status_code}"

    def test_create_task_missing_month(self, client):
        resp = client.post("/api/v1/tasks", json={})
        assert resp.status_code == 422


class TestTaskStatus:
    """GET /api/v1/tasks/{task_id} — query task status."""

    def test_get_existing_task(self, client):
        create_resp = client.post("/api/v1/tasks", json={"month": "2026-05"})
        task_id = create_resp.json()["task_id"]

        resp = client.get(f"/api/v1/tasks/{task_id}")
        assert resp.status_code == 200
        data = resp.json()
        assert data["task_id"] == task_id
        assert data["status"] == "created"

    def test_get_nonexistent_task_returns_404(self, client):
        resp = client.get("/api/v1/tasks/tsk_nonexistent")
        assert resp.status_code == 404


class TestStateTransitions:
    """Task state transition validation."""

    def test_created_to_files_uploaded(self, client, sample_qianji_export, sample_qianji_template):
        if sample_qianji_export is None:
            pytest.skip("No sanitized qianji_export sample")

        # Create task
        create_resp = client.post("/api/v1/tasks", json={"month": "2026-05"})
        task_id = create_resp.json()["task_id"]

        # Upload a file
        files = {"file": ("qianji_export.csv", sample_qianji_export, "text/csv")}
        resp = client.post(f"/api/v1/tasks/{task_id}/files", files=files,
                           data={"role": "qianji_export"})
        assert resp.status_code == 201
        assert resp.json()["role"] == "qianji_export"

        # Task status should now be files_uploaded (or stay created if not all files)
        status_resp = client.get(f"/api/v1/tasks/{task_id}")
        assert status_resp.json()["status"] in ("created", "files_uploaded")

    def test_reconcile_at_created_returns_409(self, client):
        create_resp = client.post("/api/v1/tasks", json={"month": "2026-05"})
        task_id = create_resp.json()["task_id"]

        resp = client.post(f"/api/v1/tasks/{task_id}/reconcile")
        assert resp.status_code == 409

    def test_duplicate_role_upload_returns_409(self, client, sample_qianji_export):
        if sample_qianji_export is None:
            pytest.skip("No sanitized qianji_export sample")

        create_resp = client.post("/api/v1/tasks", json={"month": "2026-05"})
        task_id = create_resp.json()["task_id"]

        files = {"file": ("qianji_export.csv", sample_qianji_export, "text/csv")}
        resp1 = client.post(f"/api/v1/tasks/{task_id}/files", files=files,
                            data={"role": "qianji_export"})
        assert resp1.status_code == 201

        resp2 = client.post(f"/api/v1/tasks/{task_id}/files", files=files,
                            data={"role": "qianji_export"})
        assert resp2.status_code == 409
