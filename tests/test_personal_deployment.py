from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from dotenv import dotenv_values

from scripts.init_personal_env import apply as apply_personal_env, plan as plan_personal_env
from scripts.ensure_data_key import ensure as ensure_data_key


def test_personal_env_initializer_preserves_integrations_and_generates_only_missing_security(tmp_path: Path):
    template = tmp_path / ".env.example"
    env = tmp_path / ".env"
    template.write_text(
        "ENV=local\nDEBUG=true\nCOUPANG_ACCESS_KEY=existing-access\n"
        "SECRET_KEY=\nSELLER_API_TOKEN=\nAUTOSELLER_DATA_ENCRYPTION_KEY=\n"
        "TRACKING_HASH_SALT=\nPOSTGRES_PASSWORD=autoseller_local\n",
        encoding="utf-8",
    )
    result = apply_personal_env(env, template)
    values = dotenv_values(env)

    assert result["ok"] is True
    assert values["ENV"] == "production"
    assert values["DEBUG"] == "false"
    assert values["AUTOSELLER_DEPLOYMENT_MODE"] == "personal_local"
    assert values["AUTOSELLER_BIND_HOST"] == "127.0.0.1"
    assert values["COUPANG_ACCESS_KEY"] == "existing-access"
    assert values["SECRET_KEY"]
    assert values["SELLER_API_TOKEN"]
    assert not values.get("AUTOSELLER_DATA_ENCRYPTION_KEY")
    assert result["postgres_needs_rotation"] is True


def test_personal_env_plan_does_not_overwrite_existing_secrets(tmp_path: Path):
    env = tmp_path / ".env"
    env.write_text(
        "ENV=production\nDEBUG=false\nAUTOSELLER_DEPLOYMENT_MODE=personal_local\n"
        "AUTOSELLER_BIND_HOST=127.0.0.1\nAUTOSELLER_COOKIE_SECURE=false\n"
        "SECRET_KEY=keep-secret\nSELLER_API_TOKEN=keep-token\n"
        "TRACKING_HASH_SALT=keep-salt\nPOSTGRES_PASSWORD=custom-db-password\n",
        encoding="utf-8",
    )
    result = plan_personal_env(env)
    assert "SECRET_KEY" not in result["changes"]
    assert "SELLER_API_TOKEN" not in result["changes"]
    assert "TRACKING_HASH_SALT" not in result["changes"]
    assert result["postgres_needs_rotation"] is False


def test_data_key_initializer_refuses_new_key_when_existing_ciphertext(monkeypatch, tmp_path: Path):
    env = tmp_path / ".env"
    env.write_text("AUTOSELLER_DATA_ENCRYPTION_KEY=\nAUTOSELLER_DATA_ENCRYPTION_KEY_FILE=\n", encoding="utf-8")
    monkeypatch.setattr("scripts.ensure_data_key._encrypted_value_count", lambda: 3)
    try:
        ensure_data_key(env)
        assert False, "must refuse replacing a lost existing key"
    except RuntimeError as exc:
        assert "기존 암호화 주문" in str(exc)


def test_data_key_initializer_creates_key_only_when_no_ciphertext(monkeypatch, tmp_path: Path):
    env = tmp_path / ".env"
    env.write_text("AUTOSELLER_DATA_ENCRYPTION_KEY=\nAUTOSELLER_DATA_ENCRYPTION_KEY_FILE=\n", encoding="utf-8")
    monkeypatch.setattr("scripts.ensure_data_key._encrypted_value_count", lambda: 0)
    result = ensure_data_key(env)
    values = dotenv_values(env)
    assert result["created"] is True
    assert values["AUTOSELLER_DATA_ENCRYPTION_KEY"]


def test_personal_local_readiness_allows_http_cookie_only_on_loopback(monkeypatch):
    import app.os.release_readiness as release

    monkeypatch.setenv("AUTOSELLER_DEPLOYMENT_MODE", "personal_local")
    monkeypatch.setenv("AUTOSELLER_BIND_HOST", "127.0.0.1")
    monkeypatch.setenv("AUTOSELLER_COOKIE_SECURE", "false")
    monkeypatch.setenv("SELLER_API_TOKEN", "t" * 48)
    monkeypatch.setenv("POSTGRES_PASSWORD", "strong-db-password")
    monkeypatch.setattr(release, "get_runtime_health", lambda: {
        "ready": True, "status": "ok",
        "database": {"status": "ok", "dialect": "postgresql"},
        "rq": {"worker_count": 1},
    })
    monkeypatch.setattr(release, "integration_board", lambda tenant_id: {
        "metrics": {"marketplaces": 1, "marketplaces_configured": 1, "suppliers": 1, "suppliers_configured": 1}
    })
    monkeypatch.setattr(release, "observability_status", lambda name: {"sentry_enabled": False, "otel_enabled": False})
    monkeypatch.setattr(release, "pii_protection_status", lambda: {
        "key_configured": True, "rows": 0, "plaintext_values": 0, "encrypted_values": 0
    })
    monkeypatch.setattr(release, "get_settings", lambda: SimpleNamespace(
        env="production", secret_key="s" * 48, debug=False, fulfillment_auto_purchase_enabled=False
    ))

    class Q:
        def filter(self, *args, **kwargs): return self
        def all(self): return [SimpleNamespace(password_hash="hashed")]
    class DB:
        def query(self, model): return Q()
    class CM:
        def __enter__(self): return DB()
        def __exit__(self, *args): return False
    monkeypatch.setattr(release, "get_db", lambda: CM())

    report = release.get_production_readiness(1, strict=True)
    secure = next(row for row in report["checks"] if row["key"] == "secure_cookie")
    bind = next(row for row in report["checks"] if row["key"] == "personal_local_bind")
    assert secure["status"] == "pass"
    assert bind["status"] == "pass"

    monkeypatch.setenv("AUTOSELLER_BIND_HOST", "0.0.0.0")
    report = release.get_production_readiness(1, strict=True)
    assert "personal_local_bind" in report["blocker_keys"]



def test_personal_exposed_ports_are_loopback_only():
    compose = Path("docker-compose.yml").read_text(encoding="utf-8").splitlines()
    published = [line.strip() for line in compose if line.strip().startswith('- "')]
    assert '- "127.0.0.1:3000:3000"' in published
    assert '- "127.0.0.1:8000:8000"' in published
    assert '- "127.0.0.1:8001:8001"' in published
    assert not any("8501" in port for port in published)
    assert '- "127.0.0.1:8443:443"' in published


def test_postgres_rotation_skips_existing_custom_password(tmp_path: Path):
    from scripts.rotate_postgres_password import rotate

    env = tmp_path / ".env"
    env.write_text("POSTGRES_PASSWORD=already-strong-custom\n", encoding="utf-8")
    result = rotate(env)
    assert result["rotated"] is False


def test_personal_deploy_docker_probe_uses_exit_code_not_native_stderr():
    script = Path("scripts/deploy_personal.ps1").read_text(encoding="utf-8")
    assert 'cmd.exe /d /c "docker info 1>NUL 2>NUL"' in script
    assert "& docker info *> $null" not in script
    assert "$dockerInfoExitCode = $LASTEXITCODE" in script


def test_personal_web_health_probe_is_auth_independent():
    compose = Path("docker-compose.yml").read_text(encoding="utf-8")
    dockerfile = Path("web/Dockerfile").read_text(encoding="utf-8")
    deploy = Path("scripts/deploy_personal.ps1").read_text(encoding="utf-8")
    route = Path("web/app/api/health/route.ts").read_text(encoding="utf-8")
    api = Path("web/lib/api.ts").read_text(encoding="utf-8")

    assert "ENV HOSTNAME=0.0.0.0" in dockerfile
    assert "fetch('http://127.0.0.1:3000/api/health')" in compose
    assert "http://127.0.0.1:3000/api/health" in deploy
    assert 'service: "autoseller-web-console"' in route
    assert 'redirect("/login")' in api


def test_personal_deploy_pauses_scheduler_and_gracefully_stops_workers():
    script = Path("scripts/deploy_personal.ps1").read_text(encoding="utf-8")
    assert "seller-os:maintenance:reset deploy EX 600" in script
    assert "docker compose stop -t 60 seller-scheduler outbox-dispatcher" in script
    assert "docker compose stop -t 180 seller-worker image-worker seller-dangerous-worker threads-worker" in script
    assert "redis-cli DEL seller-os:maintenance:reset" in script
    assert "& docker compose down -v" not in script
