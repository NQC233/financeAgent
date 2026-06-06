"""SessionManager 单元测试。"""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

import pytest

from astrbot_plugin.session_manager import (
    SessionManager,
    UserSession,
    ALL_REQUIRED_ROLES,
)


class TestUserSession:
    """UserSession 数据类测试。"""

    def test_create_session_defaults(self) -> None:
        """新会话有正确的默认值。"""
        s = UserSession(user_id="test_user")
        assert s.user_id == "test_user"
        assert s.task_id is None
        assert s.month is None
        assert s.status == "idle"
        assert s.uploaded_roles == set()
        assert s.balance_submitted is False
        assert s.awaiting_balance_text is False
        assert s.created_at is not None
        assert s.last_activity is not None

    def test_create_session_with_fields(self) -> None:
        """可以指定字段创建会话。"""
        s = UserSession(
            user_id="user123",
            task_id="tsk_20260606_abc123",
            month="2026-05",
            status="created",
        )
        assert s.user_id == "user123"
        assert s.task_id == "tsk_20260606_abc123"
        assert s.month == "2026-05"
        assert s.status == "created"

    def test_touch_updates_last_activity(self) -> None:
        """touch() 更新最后活动时间。"""
        s = UserSession(user_id="test")
        old_time = s.last_activity
        time.sleep(0.001)  # 确保时间差异
        s.touch()
        assert s.last_activity > old_time

    def test_missing_roles_empty_initially(self) -> None:
        """新会话所有角色都缺失。"""
        s = UserSession(user_id="test")
        assert s.missing_roles() == set(ALL_REQUIRED_ROLES)

    def test_missing_roles_after_upload(self) -> None:
        """上传后缺失角色减少。"""
        s = UserSession(user_id="test")
        s.uploaded_roles.add("qianji_export")
        assert "qianji_export" not in s.missing_roles()
        assert "wechat" in s.missing_roles()

    def test_all_files_uploaded_true(self) -> None:
        """所有角色上传完成后 all_files_uploaded() 返回 True。"""
        s = UserSession(user_id="test")
        s.uploaded_roles = set(ALL_REQUIRED_ROLES)
        assert s.all_files_uploaded() is True

    def test_all_files_uploaded_false(self) -> None:
        """未上传完成时返回 False。"""
        s = UserSession(user_id="test")
        s.uploaded_roles = {"qianji_export", "wechat"}
        assert s.all_files_uploaded() is False


class TestSessionManagerCRUD:
    """SessionManager 基本 CRUD 测试。"""

    def test_create_and_get(self, session_manager: SessionManager) -> None:
        """创建会话后可正确获取。"""
        session_manager.create("user1", "tsk_001", "2026-05")
        s = session_manager.get("user1")
        assert s is not None
        assert s.user_id == "user1"
        assert s.task_id == "tsk_001"
        assert s.month == "2026-05"
        assert s.status == "created"

    def test_get_nonexistent(self, session_manager: SessionManager) -> None:
        """不存在的用户返回 None。"""
        assert session_manager.get("no_such_user") is None

    def test_create_overwrites(self, session_manager: SessionManager) -> None:
        """同一用户创建新会话覆盖旧会话。"""
        session_manager.create("user1", "tsk_001", "2026-05")
        session_manager.create("user1", "tsk_002", "2026-06")
        s = session_manager.get("user1")
        assert s is not None
        assert s.task_id == "tsk_002"
        assert s.month == "2026-06"

    def test_remove(self, session_manager: SessionManager) -> None:
        """remove() 删除会话后 get() 返回 None。"""
        session_manager.create("user1", "tsk_001", "2026-05")
        session_manager.remove("user1")
        assert session_manager.get("user1") is None

    def test_remove_nonexistent_no_error(self, session_manager: SessionManager) -> None:
        """删除不存在的会话不报错。"""
        session_manager.remove("no_such_user")

    def test_update_status(self, session_manager: SessionManager) -> None:
        """update_status 更新会话状态。"""
        session_manager.create("user1", "tsk_001", "2026-05")
        session_manager.update_status("user1", "files_uploaded")
        s = session_manager.get("user1")
        assert s is not None
        assert s.status == "files_uploaded"

    def test_update_status_nonexistent_no_error(
        self, session_manager: SessionManager,
    ) -> None:
        """更新不存在会话不报错。"""
        session_manager.update_status("no_such_user", "completed")

    def test_get_or_none(self, session_manager: SessionManager) -> None:
        """get_or_none 别名方法。"""
        assert session_manager.get_or_none("user1") is None
        session_manager.create("user1", "tsk_001", "2026-05")
        assert session_manager.get_or_none("user1") is not None


class TestSessionManagerRoles:
    """角色/文件上传相关测试。"""

    def test_add_uploaded_role(self, session_manager: SessionManager) -> None:
        """添加已上传角色。"""
        session_manager.create("user1", "tsk_001", "2026-05")
        session_manager.add_uploaded_role("user1", "qianji_export")
        s = session_manager.get("user1")
        assert s is not None
        assert "qianji_export" in s.uploaded_roles

    def test_add_uploaded_role_transitions_status(
        self, session_manager: SessionManager,
    ) -> None:
        """首次上传文件时状态从 created → files_uploaded。"""
        session_manager.create("user1", "tsk_001", "2026-05")
        assert session_manager.get("user1").status == "created"
        session_manager.add_uploaded_role("user1", "qianji_export")
        assert session_manager.get("user1").status == "files_uploaded"

    def test_add_duplicate_role(self, session_manager: SessionManager) -> None:
        """重复上传同一角色不影响集合。"""
        session_manager.create("user1", "tsk_001", "2026-05")
        session_manager.add_uploaded_role("user1", "qianji_export")
        session_manager.add_uploaded_role("user1", "qianji_export")
        s = session_manager.get("user1")
        assert len(s.uploaded_roles) == 1

    def test_missing_roles(self, session_manager: SessionManager) -> None:
        """missing_roles 返回正确差异。"""
        session_manager.create("user1", "tsk_001", "2026-05")
        session_manager.add_uploaded_role("user1", "qianji_export")
        session_manager.add_uploaded_role("user1", "wechat")
        missing = session_manager.missing_roles("user1")
        assert "qianji_export" not in missing
        assert "wechat" not in missing
        assert "alipay" in missing
        assert "qianji_import_template" in missing

    def test_missing_roles_no_session(self, session_manager: SessionManager) -> None:
        """无会话时返回全部角色。"""
        missing = session_manager.missing_roles("no_user")
        assert missing == set(ALL_REQUIRED_ROLES)


class TestSessionManagerBalance:
    """余额相关测试。"""

    def test_set_balance_submitted(self, session_manager: SessionManager) -> None:
        """提交余额后标记正确。"""
        session_manager.create("user1", "tsk_001", "2026-05")
        session_manager.set_balance_submitted("user1")
        s = session_manager.get("user1")
        assert s is not None
        assert s.balance_submitted is True

    def test_awaiting_balance_flag(self, session_manager: SessionManager) -> None:
        """two-step 余额流程标志。"""
        session_manager.create("user1", "tsk_001", "2026-05")
        assert session_manager.is_awaiting_balance("user1") is False

        session_manager.set_awaiting_balance("user1")
        assert session_manager.is_awaiting_balance("user1") is True

        session_manager.clear_awaiting_balance("user1")
        assert session_manager.is_awaiting_balance("user1") is False


class TestSessionManagerPredicates:
    """can_* 谓词测试。"""

    def test_can_upload_file_created(self, session_manager: SessionManager) -> None:
        """status=created 时允许上传。"""
        session_manager.create("user1", "tsk_001", "2026-05")
        assert session_manager.can_upload_file("user1") is True

    def test_can_upload_file_files_uploaded(
        self, session_manager: SessionManager,
    ) -> None:
        """status=files_uploaded 时允许上传。"""
        session_manager.create("user1", "tsk_001", "2026-05")
        session_manager.update_status("user1", "files_uploaded")
        assert session_manager.can_upload_file("user1") is True

    def test_can_upload_file_completed(self, session_manager: SessionManager) -> None:
        """status=completed 时不允许上传。"""
        session_manager.create("user1", "tsk_001", "2026-05")
        session_manager.update_status("user1", "completed")
        assert session_manager.can_upload_file("user1") is False

    def test_can_upload_file_no_session(
        self, session_manager: SessionManager,
    ) -> None:
        """无会话时不允许上传。"""
        assert session_manager.can_upload_file("no_user") is False

    def test_can_submit_balance(self, session_manager: SessionManager) -> None:
        """已创建且未提交余额时允许。"""
        session_manager.create("user1", "tsk_001", "2026-05")
        assert session_manager.can_submit_balance("user1") is True

    def test_can_submit_balance_already_submitted(
        self, session_manager: SessionManager,
    ) -> None:
        """已提交余额后不允许重复提交。"""
        session_manager.create("user1", "tsk_001", "2026-05")
        session_manager.set_balance_submitted("user1")
        assert session_manager.can_submit_balance("user1") is False

    def test_can_reconcile_all_files(self, session_manager: SessionManager) -> None:
        """所有文件齐备时允许对账。"""
        session_manager.create("user1", "tsk_001", "2026-05")
        session_manager.update_status("user1", "files_uploaded")
        for role in ALL_REQUIRED_ROLES:
            session_manager.add_uploaded_role("user1", role)
        # add_uploaded_role 会设置状态为 files_uploaded，再手动确保
        session_manager.update_status("user1", "files_uploaded")
        assert session_manager.can_reconcile("user1") is True

    def test_can_reconcile_missing_files(
        self, session_manager: SessionManager,
    ) -> None:
        """缺少文件时不允许对账。"""
        session_manager.create("user1", "tsk_001", "2026-05")
        session_manager.update_status("user1", "files_uploaded")
        session_manager.add_uploaded_role("user1", "qianji_export")
        assert session_manager.can_reconcile("user1") is False

    def test_can_reconcile_wrong_status(
        self, session_manager: SessionManager,
    ) -> None:
        """状态不是 files_uploaded 时不允许对账。"""
        session_manager.create("user1", "tsk_001", "2026-05")
        # status 是 created
        assert session_manager.can_reconcile("user1") is False


class TestSessionExpiry:
    """会话过期测试。"""

    def test_session_not_expired_when_fresh(
        self, session_manager: SessionManager,
    ) -> None:
        """新创建的会话不过期。"""
        session_manager.create("user1", "tsk_001", "2026-05")
        assert session_manager.get("user1") is not None

    def test_session_expired_returns_none(
        self, session_manager: SessionManager,
    ) -> None:
        """超过 TTL 的会话返回 None。"""
        session_manager.create("user1", "tsk_001", "2026-05")
        s = session_manager._sessions.get("user1")
        # 手动设置为 25 小时前
        s.last_activity = datetime.now(timezone.utc) - timedelta(hours=25)
        assert session_manager.get("user1") is None

    def test_cleanup_expired(self, session_manager: SessionManager) -> None:
        """cleanup_expired 清理过期会话。"""
        session_manager.create("user1", "tsk_001", "2026-05")
        session_manager.create("user2", "tsk_002", "2026-06")

        # 手动设置 user1 过期
        s1 = session_manager._sessions.get("user1")
        s1.last_activity = datetime.now(timezone.utc) - timedelta(hours=25)

        count = session_manager.cleanup_expired()
        assert count == 1
        assert session_manager.get("user1") is None
        assert session_manager.get("user2") is not None

    def test_bump_last_activity_on_operation(
        self, session_manager: SessionManager,
    ) -> None:
        """操作自动更新 last_activity。"""
        session_manager.create("user1", "tsk_001", "2026-05")
        old_time = session_manager._sessions["user1"].last_activity
        time.sleep(0.001)
        session_manager.add_uploaded_role("user1", "qianji_export")
        new_time = session_manager._sessions["user1"].last_activity
        assert new_time > old_time
