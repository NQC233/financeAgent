"""用户会话状态管理模块。

每个 QQ 用户同时只维护一个活跃会话，会话保存在内存中，
24 小时未操作自动过期。AstrBot 重启后所有会话丢失。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

# ── 角色定义 ────────────────────────────────────────────────────────────

ALL_REQUIRED_ROLES: frozenset[str] = frozenset({
    "qianji_export",
    "wechat",
    "alipay",
    "qianji_import_template",
})

VALID_STATUSES: frozenset[str] = frozenset({
    "idle",
    "created",
    "files_uploaded",
    "reconciling",
    "completed",
    "failed",
})

UPLOADABLE_STATUSES: frozenset[str] = frozenset({"created", "files_uploaded"})
BALANCE_STATUSES: frozenset[str] = frozenset({"created", "files_uploaded"})


# ── UserSession ──────────────────────────────────────────────────────────


@dataclass
class UserSession:
    """单个用户的当前对账会话。"""

    user_id: str
    task_id: str | None = None
    month: str | None = None
    status: str = "idle"
    uploaded_roles: set[str] = field(default_factory=set)
    balance_submitted: bool = False
    awaiting_balance_text: bool = False
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    last_activity: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def touch(self) -> None:
        """更新最后活动时间。"""
        self.last_activity = datetime.now(timezone.utc)

    def missing_roles(self) -> set[str]:
        """返回还缺失的文件角色集合。"""
        return set(ALL_REQUIRED_ROLES) - self.uploaded_roles

    def all_files_uploaded(self) -> bool:
        """是否所有必要文件都已上传。"""
        return self.missing_roles() == set()


# ── SessionManager ───────────────────────────────────────────────────────


class SessionManager:
    """内存会话管理器。

    每个用户（QQ 号）同时只维护一个活跃会话。
    超过 SESSION_TTL 未活动的会话在 get() 时自动清理。
    """

    SESSION_TTL: timedelta = timedelta(hours=24)

    def __init__(self) -> None:
        self._sessions: dict[str, UserSession] = {}

    # ── 核心 CRUD ──────────────────────────────────────────────────────

    def get(self, user_id: str) -> UserSession | None:
        """获取用户会话，过期或不存在返回 None。"""
        session = self._sessions.get(user_id)
        if session is None:
            return None
        if self._is_expired(session):
            del self._sessions[user_id]
            return None
        return session

    def get_or_none(self, user_id: str) -> UserSession | None:
        """get() 的别名，语义更明确。"""
        return self.get(user_id)

    def create(self, user_id: str, task_id: str, month: str) -> UserSession:
        """创建新会话，覆盖该用户的旧会话（如果有）。"""
        now = datetime.now(timezone.utc)
        session = UserSession(
            user_id=user_id,
            task_id=task_id,
            month=month,
            status="created",
            created_at=now,
            last_activity=now,
        )
        self._sessions[user_id] = session
        return session

    def remove(self, user_id: str) -> None:
        """删除用户会话。"""
        self._sessions.pop(user_id, None)

    def update_status(self, user_id: str, status: str) -> None:
        """更新会话状态。"""
        session = self._sessions.get(user_id)
        if session is None:
            return
        session.status = status
        session.touch()

    # ── 文件 / 余额操作 ────────────────────────────────────────────────

    def add_uploaded_role(self, user_id: str, role: str) -> None:
        """记录已上传的文件角色。"""
        session = self._sessions.get(user_id)
        if session is None:
            return
        session.uploaded_roles.add(role)
        session.touch()
        # 状态转换：如果还在 created 状态且至少上传了一个文件 → files_uploaded
        if session.status == "created":
            session.status = "files_uploaded"

    def set_balance_submitted(self, user_id: str) -> None:
        """标记余额已提交。"""
        session = self._sessions.get(user_id)
        if session is None:
            return
        session.balance_submitted = True
        session.touch()

    # ── Two-step 余额流程 ──────────────────────────────────────────────

    def set_awaiting_balance(self, user_id: str) -> None:
        """设置等待余额文本标志（two-step flow）。"""
        session = self._sessions.get(user_id)
        if session is None:
            return
        session.awaiting_balance_text = True
        session.touch()

    def clear_awaiting_balance(self, user_id: str) -> None:
        """清除等待余额文本标志。"""
        session = self._sessions.get(user_id)
        if session is None:
            return
        session.awaiting_balance_text = False
        session.touch()

    # ── 谓词 ───────────────────────────────────────────────────────────

    def is_awaiting_balance(self, user_id: str) -> bool:
        """用户是否处于 two-step 余额流程中。"""
        session = self.get(user_id)
        return session is not None and session.awaiting_balance_text

    def can_upload_file(self, user_id: str) -> bool:
        """当前是否允许上传文件。"""
        session = self.get(user_id)
        return session is not None and session.status in UPLOADABLE_STATUSES

    def can_submit_balance(self, user_id: str) -> bool:
        """当前是否允许提交余额。"""
        session = self.get(user_id)
        if session is None:
            return False
        if session.status not in BALANCE_STATUSES:
            return False
        if session.balance_submitted:
            return False
        return True

    def can_reconcile(self, user_id: str) -> bool:
        """当前是否允许触发对账。必须所有文件齐备。"""
        session = self.get(user_id)
        if session is None:
            return False
        if session.status not in ("files_uploaded",):
            return False
        return session.all_files_uploaded()

    def missing_roles(self, user_id: str) -> set[str]:
        """返回还缺失的文件角色集合。"""
        session = self.get(user_id)
        if session is None:
            return set(ALL_REQUIRED_ROLES)
        return session.missing_roles()

    # ── 维护 ───────────────────────────────────────────────────────────

    def cleanup_expired(self) -> int:
        """清理所有过期会话，返回清理数量。"""
        expired = [
            uid
            for uid, s in self._sessions.items()
            if self._is_expired(s)
        ]
        for uid in expired:
            del self._sessions[uid]
        return len(expired)

    def _is_expired(self, session: UserSession) -> bool:
        """检查会话是否已过期。"""
        now = datetime.now(timezone.utc)
        return (now - session.last_activity) > self.SESSION_TTL
