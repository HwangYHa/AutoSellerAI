"""FastAPI authentication helpers for Commerce OS v4."""
from __future__ import annotations

from fastapi import Depends, Header, HTTPException

from app.config import get_settings
from app.os.auth import AuthActor, resolve_session
from app.os.read_model_v4 import require_active_tenant
from app.os.saas_models import DEFAULT_TENANT_ID


_LOCAL_ENVS = {"local", "dev", "development", "test"}


def current_actor(
    x_autoseller_session: str | None = Header(default=None, alias="X-AutoSeller-Session"),
    x_autoseller_tenant: int | None = Header(default=None, alias="X-AutoSeller-Tenant"),
) -> AuthActor:
    """Resolve a real user session, with owner fallback only in local/dev/test."""
    token = str(x_autoseller_session or "").strip()
    if token:
        actor = resolve_session(token)
        if actor is None:
            raise HTTPException(status_code=401, detail="유효한 사용자 세션이 필요합니다.")
        if x_autoseller_tenant is not None and int(x_autoseller_tenant) != int(actor.tenant_id):
            raise HTTPException(status_code=403, detail="세션 Tenant와 요청 Tenant가 일치하지 않습니다.")
        return actor

    env = str(get_settings().env or "local").strip().lower()
    if env not in _LOCAL_ENVS:
        raise HTTPException(status_code=401, detail="production에서는 사용자 세션이 필요합니다.")

    tid = int(x_autoseller_tenant or DEFAULT_TENANT_ID)
    try:
        require_active_tenant(tid)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Tenant를 찾을 수 없습니다.") from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    return AuthActor(
        tenant_id=tid,
        user_id=None,
        email="local@autoseller.internal",
        display_name="Local Owner",
        role="owner",
        session_id=None,
        local_fallback=True,
    )


def tenant_id(actor: AuthActor = Depends(current_actor)) -> int:
    return int(actor.tenant_id)


def require_permission(permission: str):
    def dependency(actor: AuthActor = Depends(current_actor)) -> AuthActor:
        if not actor.can(permission):
            raise HTTPException(
                status_code=403,
                detail=f"권한이 없습니다: {permission}",
            )
        return actor
    return dependency
