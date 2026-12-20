# MercantOS private HTTPS and mobile operator access

## Security boundary (owner-only)

Commerce web stays bound to `127.0.0.1:3000`; Seller API `127.0.0.1:8001`
and Social API `127.0.0.1:8000` are **not** exposed externally.
PostgreSQL/Redis are not host published. Tailscale Serve terminates TLS on a
`*.ts.net` domain and proxies **only** the web port to `127.0.0.1:3000`.
Browser still requires MercantOS authentication. Use tailnet **grants** to
restrict which owner device/user may reach TCP 443.

Tailscale requires MagicDNS/HTTPS certificates and a logged-in client on each
device. Check current [Tailscale Serve docs](https://tailscale.com/docs/features/tailscale-serve)
and [grants](https://tailscale.com/docs/features/access-control/grants) for the
exact tailnet control panel. Do **not** enable Funnel, an open TCP port,
port-forwarding, or expose ports 5432/6379/8001/3000 on `0.0.0.0`.

## Setup on the owner Windows PC

Start Docker Desktop, deploy MercantOS and confirm
`http://127.0.0.1:3000/api/health` returns 200. Sign in to Tailscale on
Windows and the phone under a permitted tailnet account. Run PowerShell as
administrator if the Windows client requires it:

```powershell
cd G:\Dev\python-workspace\AutoSellerAI
powershell -ExecutionPolicy Bypass -File .\scripts\configure_private_https.ps1
powershell -ExecutionPolicy Bypass -File .\scripts\configure_private_https.ps1 -CheckOnly
```

Use the returned **private** `https://<device>.<tailnet>.ts.net/` URL from
the phone with mobile data and Tailscale running. Confirm MercantOS login,
then open `/mobile` and test order/product/settlement cards.

To disable just the Serve entry:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\configure_private_https.ps1 -Disable
```

This action does not disable Windows Tailscale itself and does not touch DB.

## Verification checklist

1. On Windows: `docker compose ps`, `tailscale status`, `tailscale serve status`.
2. From a mobile device not joined to the tailnet, the URL must be inaccessible.
3. With Tailscale signed in and permitted: HTTPS certificate valid; login screen
   appears and navigation to `/mobile`, `/orders`, `/products`,
   `/settlement`, `/operations`, `/help` works.
4. Force mobile logout and confirm sensitive pages require a session.
5. Confirm supplier-order / listing-publish functions still require explicit
   approval. Never treat Tailnet access alone as application authentication.
6. If a desktop restarts, confirm Serve is still configured with
   `tailscale serve status`.

## PWA

In Chrome for Android select **Add to Home screen** or **Install app**.
For iOS Safari, choose **Share → Add to Home Screen**. The service worker
caches only a static offline fallback, never API/order/address/settlement
responses. Offline operation cannot sync orders or update state.


## Live supplier validation troubleshooting (2026-12-20)

A successful PostgreSQL backup and Docker health check do **not** prove five
supplier APIs are working. Run the database-only supplier audit first:

```powershell
docker compose exec -T seller-api python scripts/verify_supplier_live_data.py
```

After correcting API connection settings and validating the product identifiers,
explicitly run the remote read-only audit:

```powershell
docker compose exec -T seller-api python scripts/verify_supplier_live_data.py --remote-sample --per-supplier 1
```

Statuses `MISSING_REMOTE`, `UNCONFIGURED`, `NO_LINKED_SAMPLE`,
`INCOMPLETE_REMOTE`, `INCOMPLETE_SAVED`, `MOQ_NOT_ONE`,
`OUT_OF_STOCK`, `DIFFERENT` and `API_ERROR` block activation.
Only `MATCH` confirms all required facts for the sampled item.
Provider errors and missing facts are **not** treated as zero-priced or
in-stock items; use the SKU matching review workspace for manual resolution.
