# Streamlit / :8501 retirement — MercantOS

MercantOS's only supported operator UI is Next.js on http://127.0.0.1:3000.
The main Docker Compose file no longer defines a Streamlit service.
Streamlit settings under .streamlit have been removed from the repository.

## Preserved business capabilities

- FastAPI :8001, Social/Threads API :8000, RQ workers and PostgreSQL remain.
- Legacy Python adapter/data code is retained when referenced by these services.
- Orders, master products, supplier mappings, encryption and audit trails remain untouched.
- The local cleanup script modifies only the legacy UI URLs in .env (after backup)
  and uninstalls Streamlit from the selected local virtual environment.
- The old :8501 port must not be used as the Threads OAuth success URL; use
  the existing /threads page on :3000.

## Safe migration

1. Run scripts/postgres_backup.py backup-and-drill --output-dir backups.
2. Deploy MercantOS using scripts/deploy_personal.ps1 -SkipGitSync.
3. Check /operations and /settings/integrations in the Next.js console.
4. Run scripts/retire_streamlit_local.ps1 to update local URL defaults and uninstall
   the obsolete Streamlit package (do not execute against a different Python venv).
5. Verify docker compose ps and localhost:8501 is no longer serving a legacy UI.
6. Verify Threads OAuth callback and the public HTTPS URL separately if used.

Do not run docker compose down -v. Never delete data/, PostgreSQL volumes,
or customer order records as part of UI retirement.
