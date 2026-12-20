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


def test_retirement_never_prints_compose_environment_or_uses_ps51_json():
    script = Path("scripts/retire_streamlit_local.ps1").read_text(encoding="utf-8")
    assert "& $py scripts/check_compose_legacy_ports.py --from-compose --port 8501" in script
    assert "docker compose config --format json |" not in script
    assert "ConvertFrom-Json" not in script
    assert "Write-Output $published" not in script


def test_secret_safe_compose_port_scanner():
    from scripts.check_compose_legacy_ports import find_published_services

    compose = {
        "services": {
            "web-console": {
                "environment": {"API_KEY": "DO_NOT_ECHO_THIS"},
                "ports": [{"published": "3000", "target": 3000}],
            },
            "seller-api": {"ports": [{"published": "8001", "target": 8001}]},
        }
    }
    assert find_published_services(compose, 8501) == []
    compose["services"]["legacy"] = {"ports": [{"published": "8501", "target": 9000}]}
    assert find_published_services(compose, 8501) == ["legacy"]


def test_secret_safe_scanner_cli_does_not_echo_secrets():
    import io
    import contextlib
    from unittest.mock import patch
    from scripts.check_compose_legacy_ports import main

    payload = '{"services":{"web":{"ports":[],"environment":{"KEY":"PRIVATE_TEST_TOKEN"}}}}'
    out = io.StringIO()
    err = io.StringIO()
    with patch("sys.argv", ["check_compose_legacy_ports.py"]), patch("sys.stdin", io.StringIO(payload)), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        assert main() == 0
    assert "PRIVATE_TEST_TOKEN" not in out.getvalue() + err.getvalue()



def test_compose_scanner_captures_native_output_without_power_shell():
    import json
    from types import SimpleNamespace
    from unittest.mock import patch
    from scripts.check_compose_legacy_ports import capture_compose_config

    fake = {
        "services": {
            "seller-api": {
                "environment": {"SECRET_KEY": "SUPER_PRIVATE"},
                "ports": [{"published": "8001", "target": 8001}],
            }
        }
    }
    completed = SimpleNamespace(returncode=0, stdout=json.dumps(fake).encode(), stderr=b"API_KEY=NOT_FOR_OUTPUT")
    with patch("subprocess.run", return_value=completed) as invoke:
        assert capture_compose_config() == fake
        invoke.assert_called_once()
        args, kwargs = invoke.call_args
        assert args[0] == ["docker", "compose", "config", "--format", "json"]
        assert kwargs["stdout"] == -1  # subprocess.PIPE
        assert kwargs["stderr"] == -1
        assert kwargs["timeout"] > 0


def test_compose_scanner_hides_docker_errors_and_secrets():
    import contextlib
    import io
    from types import SimpleNamespace
    from unittest.mock import patch
    from scripts.check_compose_legacy_ports import main

    out = io.StringIO()
    err = io.StringIO()
    fail = SimpleNamespace(returncode=1, stdout=b"EXPOSED_SECRET_VALUE", stderr=b"EXPOSED_SECRET_VALUE")
    with patch("sys.argv", ["scan", "--from-compose"]), patch("subprocess.run", return_value=fail):
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            assert main() == 3
    assert "EXPOSED_SECRET_VALUE" not in (out.getvalue() + err.getvalue())


def test_compose_scanner_detects_published_port_ranges():
    from scripts.check_compose_legacy_ports import find_published_services
    entries = {"services": {"legacy": {"ports": [{"published": "8500-8502", "target": 8500}]}}}
    assert find_published_services(entries, 8501) == ["legacy"]
