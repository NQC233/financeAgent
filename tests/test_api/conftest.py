"""Test fixtures for API tests."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from finance_core.api.app import app
from finance_core.api.services import _tasks


@pytest.fixture(autouse=True)
def _clear_tasks():
    """Clear the in-memory task store before each test."""
    _tasks.clear()
    yield
    _tasks.clear()


@pytest.fixture
def client():
    """FastAPI TestClient."""
    return TestClient(app)


@pytest.fixture
def sample_files_dir():
    """Path to sanitized sample files."""
    from pathlib import Path
    return Path(__file__).parent.parent.parent / "samples" / "sanitized"


@pytest.fixture
def sample_qianji_export(sample_files_dir):
    """Read sanitized qianji_export CSV content."""
    path = sample_files_dir / "qianji_export.csv"
    if path.exists():
        return path.read_bytes()
    return None


@pytest.fixture
def sample_wechat(sample_files_dir):
    """Path to sample WeChat XLSX file."""
    # We don't have a sanitized wechat xlsx in samples — tests should be
    # skipped if not available.
    path = sample_files_dir / "wechat.xlsx"
    if path.exists():
        return path.read_bytes()
    return None


@pytest.fixture
def sample_alipay(sample_files_dir):
    """Read sanitized alipay CSV content."""
    path = sample_files_dir / "alipay.csv"
    if path.exists():
        return path.read_bytes()
    return None


@pytest.fixture
def sample_qianji_template(sample_files_dir):
    """Read sanitized qianji_import_template CSV content."""
    path = sample_files_dir / "qianji_import_template.csv"
    if path.exists():
        return path.read_bytes()
    return None
