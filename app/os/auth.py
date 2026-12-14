"""Tenant-scoped authentication and RBAC for Commerce OS v4."""
from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

import bcrypt

from app.db import get_db
from app.os.saas_models import OSUser, OSUserSession, OSTenant
from app.os.plans import require_resource_capacity
from app.os.schema import ensure_os_schema


ROLES: Final[tuple[str, ...]] = ("viewer", "operator", "admin", "owner")
ROLE_PERMISSIONS: Final[dict[str, frozenset[str]]] = {
    "viewer": frozenset({"read"}),
    "operator": frozenset({"read", "operate"}),
    "admin": frozenset({
        "read", "operate", "approve", "workflow.manage",
        "operations.recover", "integrations.manage",
    }),
    "owner": frozenset({
        "read", "operate", "approve", "workflow.manage",
        "operations.recover", "integrations.manage", "users.manage",
    }),
}


@dataclass(frozen=True)
class AuthActor:
    tenant_id: int
    user_id: int | None
    email: str
    display_name: str
    role: str
    session_id: int | None
    local_fallback: bool = False

    def can(self, permission: str) -> bool:
        return permission in ROLE_PERMISSIONS.get(self.role, frozenset())


def _normalize_email(email: str) -> str:
    return str(email or "").strip().lower()


def _hash_password(password: str) -> str:
    raw = str(password or "")
    if len(raw) < 10:
        raise ValueError("비밀번호는 10자 이상이어야 합니다.")
    return bcrypt.hashpw(raw.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode("utf-8")


def _verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(
            str(password or "").encode("utf-8"),
            str(password_hash or "").encode("utf-8"),
        )
    except Exception:
        return False


def _token_hash(token: str) -> str:
    return hashlib.sha256(str(token or "").encode("utf-8")).hexdigest()


def bootstrap_owner(
    *,
    tenant_id: int,
    email: str,
    password: str,
    display_name: str = "",
) -> dict:
    """Create the first owner for a tenant exactly once."""
    ensure_os_schema()
    normalized = _normalize_email(email)
    if not normalized or "@" not in normalized:
        raise ValueError("올바른 이메일이 필요합니다.")

    with get_db() as db:
        tenant = db.get(OSTenant, int(tenant_id))
        if tenant is None or tenant.status != "active":
            raise LookupError("활성 Tenant를 찾을 수 없습니다.")
        existing = db.query(OSUser).filter(
            OSUser.tenant_id == int(tenant_id),
            OSUser.status == "active",
        ).count()
        if existing:
            raise ValueError("이미 사용자가 존재합니다. bootstrap-owner는 최초 1회만 가능합니다.")

        now = datetime.utcnow()
        user = OSUser(
            tenant_id=int(tenant_id),
            email=normalized,
            display_name=str(display_name or "")[:120],
            role="owner",
            status="active",
            password_hash=_hash_password(password),
            password_changed_at=now,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        return {
            "ok": True,
            "user_id": int(user.id),
            "tenant_id": int(user.tenant_id),
            "email": user.email,
            "role": user.role,
        }


def create_user(
    *,
    tenant_id: int,
    email: str,
    password: str,
    role: str,
    display_name: str = "",
) -> dict:
    ensure_os_schema()
    normalized = _normalize_email(email)
    normalized_role = str(role or "").strip().lower()
    if normalized_role not in ROLES:
        raise ValueError(f"지원하지 않는 role입니다: {normalized_role}")
    if not normalized or "@" not in normalized:
        raise ValueError("올바른 이메일이 필요합니다.")

    require_resource_capacity(tenant_id, "users", additional=1)

    with get_db() as db:
        duplicate = db.query(OSUser).filter(
            OSUser.tenant_id == int(tenant_id),
            OSUser.email == normalized,
        ).first()
        if duplicate:
            raise ValueError("같은 Tenant에 이미 존재하는 이메일입니다.")

        now = datetime.utcnow()
        row = OSUser(
            tenant_id=int(tenant_id),
            email=normalized,
            display_name=str(display_name or "")[:120],
            role=normalized_role,
            status="active",
            password_hash=_hash_password(password),
            password_changed_at=now,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return {
            "ok": True,
            "user_id": int(row.id),
            "tenant_id": int(row.tenant_id),
            "email": row.email,
            "display_name": row.display_name,
            "role": row.role,
            "status": row.status,
        }


def authenticate(
    *,
    tenant_slug: str,
    email: str,
    password: str,
    ttl_minutes: int = 1440,
) -> dict:
    ensure_os_schema()
    normalized = _normalize_email(email)
    slug = str(tenant_slug or "default").strip() or "default"
    now = datetime.utcnow()

    with get_db() as db:
        tenant = db.query(OSTenant).filter(
            OSTenant.slug == slug,
            OSTenant.status == "active",
        ).first()
        if tenant is None:
            raise ValueError("로그인 정보가 올바르지 않습니다.")
        user = db.query(OSUser).filter(
            OSUser.tenant_id == int(tenant.id),
            OSUser.email == normalized,
            OSUser.status == "active",
        ).first()
        if user is None or not user.password_hash or not _verify_password(password, user.password_hash):
            raise ValueError("로그인 정보가 올바르지 않습니다.")

        token = secrets.token_urlsafe(48)
        session = OSUserSession(
            tenant_id=int(tenant.id),
            user_id=int(user.id),
            token_hash=_token_hash(token),
            expires_at=now + timedelta(minutes=max(15, min(int(ttl_minutes), 60 * 24 * 30))),
            last_seen_at=now,
            created_at=now,
        )
        user.last_login_at = now
        db.add(session)
        db.commit()
        db.refresh(session)
        return {
            "ok": True,
            "session_token": token,
            "expires_at": session.expires_at,
            "actor": {
                "tenant_id": int(tenant.id),
                "tenant_slug": tenant.slug,
                "user_id": int(user.id),
                "email": user.email,
                "display_name": user.display_name,
                "role": user.role,
                "permissions": sorted(ROLE_PERMISSIONS.get(user.role, frozenset())),
            },
        }


def resolve_session(token: str, *, touch: bool = True) -> AuthActor | None:
    raw = str(token or "").strip()
    if not raw:
        return None
    now = datetime.utcnow()
    digest = _token_hash(raw)
    with get_db() as db:
        row = db.query(OSUserSession, OSUser, OSTenant).join(
            OSUser, OSUser.id == OSUserSession.user_id
        ).join(
            OSTenant, OSTenant.id == OSUserSession.tenant_id
        ).filter(
            OSUserSession.token_hash == digest,
            OSUserSession.revoked_at.is_(None),
            OSUserSession.expires_at > now,
            OSUser.status == "active",
            OSTenant.status == "active",
        ).first()
        if row is None:
            return None
        session, user, tenant = row
        if int(user.tenant_id) != int(session.tenant_id) or int(tenant.id) != int(session.tenant_id):
            return None
        if touch:
            session.last_seen_at = now
            db.commit()
        return AuthActor(
            tenant_id=int(session.tenant_id),
            user_id=int(user.id),
            email=user.email,
            display_name=user.display_name,
            role=user.role,
            session_id=int(session.id),
        )


def revoke_session(token: str) -> bool:
    raw = str(token or "").strip()
    if not raw:
        return False
    with get_db() as db:
        row = db.query(OSUserSession).filter(
            OSUserSession.token_hash == _token_hash(raw),
            OSUserSession.revoked_at.is_(None),
        ).first()
        if row is None:
            return False
        row.revoked_at = datetime.utcnow()
        db.commit()
        return True


def list_users(tenant_id: int) -> list[dict]:
    ensure_os_schema()
    with get_db() as db:
        rows = db.query(OSUser).filter(
            OSUser.tenant_id == int(tenant_id),
        ).order_by(OSUser.created_at.asc(), OSUser.id.asc()).all()
        return [{
            "id": int(row.id),
            "email": row.email,
            "display_name": row.display_name,
            "role": row.role,
            "status": row.status,
            "last_login_at": row.last_login_at,
            "created_at": row.created_at,
        } for row in rows]



def update_user_role(
    *,
    tenant_id: int,
    user_id: int,
    role: str,
) -> dict:
    ensure_os_schema()
    normalized_role = str(role or "").strip().lower()
    if normalized_role not in ROLES:
        raise ValueError(f"지원하지 않는 role입니다: {normalized_role}")

    with get_db() as db:
        row = db.query(OSUser).filter(
            OSUser.id == int(user_id),
            OSUser.tenant_id == int(tenant_id),
        ).first()
        if row is None:
            raise LookupError("사용자를 찾을 수 없습니다.")

        if row.role == "owner" and normalized_role != "owner":
            owner_count = db.query(OSUser).filter(
                OSUser.tenant_id == int(tenant_id),
                OSUser.role == "owner",
                OSUser.status == "active",
            ).count()
            if owner_count <= 1 and row.status == "active":
                raise ValueError("마지막 활성 Owner의 역할은 변경할 수 없습니다.")

        row.role = normalized_role
        db.commit()
        return {
            "ok": True,
            "user_id": int(row.id),
            "role": row.role,
            "status": row.status,
        }


def update_user_status(
    *,
    tenant_id: int,
    user_id: int,
    status: str,
    actor_user_id: int | None = None,
) -> dict:
    ensure_os_schema()
    normalized = str(status or "").strip().lower()
    if normalized not in {"active", "disabled"}:
        raise ValueError("status는 active/disabled 중 하나여야 합니다.")

    with get_db() as db:
        row = db.query(OSUser).filter(
            OSUser.id == int(user_id),
            OSUser.tenant_id == int(tenant_id),
        ).first()
        if row is None:
            raise LookupError("사용자를 찾을 수 없습니다.")

        if normalized == "active" and row.status != "active":
            # Count capacity before reactivating a disabled user.
            require_resource_capacity(tenant_id, "users", additional=1)

        if normalized == "disabled":
            if actor_user_id is not None and int(row.id) == int(actor_user_id):
                raise ValueError("현재 로그인한 자기 계정은 비활성화할 수 없습니다.")
            if row.role == "owner" and row.status == "active":
                owner_count = db.query(OSUser).filter(
                    OSUser.tenant_id == int(tenant_id),
                    OSUser.role == "owner",
                    OSUser.status == "active",
                ).count()
                if owner_count <= 1:
                    raise ValueError("마지막 활성 Owner는 비활성화할 수 없습니다.")

        row.status = normalized
        if normalized == "disabled":
            now = datetime.utcnow()
            sessions = db.query(OSUserSession).filter(
                OSUserSession.tenant_id == int(tenant_id),
                OSUserSession.user_id == int(row.id),
                OSUserSession.revoked_at.is_(None),
            ).all()
            for session in sessions:
                session.revoked_at = now
        db.commit()
        return {
            "ok": True,
            "user_id": int(row.id),
            "role": row.role,
            "status": row.status,
        }
