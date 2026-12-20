from __future__ import annotations

import inspect
from pathlib import Path

from scripts.activate_supplier_refresh import enable_refresh_schedule
from app.os.api_v4 import update_supplier_automation


def test_cli_persists_activation_proof_with_schedule():
    source = inspect.getsource(enable_refresh_schedule)
    assert 'supplier.refresh.activation_gate.passed' in source
    assert "db.commit()" in source


def test_web_requires_recent_activation_gate_proof():
    source = inspect.getsource(update_supplier_automation)
    assert 'supplier.refresh.activation_gate.passed' in source
    assert "timedelta(hours=24)" in source
    assert "HTTPException(status_code=409" in source


def test_windows_rollout_preserves_volumes_and_checks_actual_api():
    script = Path("scripts/operational_rollout.ps1").read_text(encoding="utf-8")
    assert "backup-and-drill" in script
    assert "--confirm-live-readonly --enable" in script
    assert "docker compose down -v" not in script
    tailscale = Path("scripts/configure_private_https.ps1").read_text(encoding="utf-8")
    assert '"http://127.0.0.1:3000"' in tailscale
    assert "serve --bg --https=443" in tailscale
    assert "& $cli funnel" not in tailscale.lower()


def test_mobile_pages_and_help_are_available():
    assert Path("web/app/mobile/page.tsx").is_file()
    assert Path("web/components/mobile-workspace-cards.tsx").is_file()
    assert Path("web/components/help-search.tsx").is_file()


def test_windows_rollout_uses_direct_http_without_broken_nested_command():
    script = Path("scripts/operational_rollout.ps1").read_text(encoding="utf-8")
    assert "Invoke-WebRequest -UseBasicParsing" in script
    assert 'powershell -NoProfile -Command' not in script
    assert '$global:LASTEXITCODE = 0' in script


def test_legacy_streamlit_retirement_is_opt_in_and_preserves_db():
    script = Path("scripts/retire_streamlit_local.ps1").read_text(encoding="utf-8")
    assert "[switch]$UninstallLocalStreamlit" in script
    assert "pip uninstall -y streamlit" in script
    assert "docker compose down" not in script
    assert "docker compose rm" not in script
