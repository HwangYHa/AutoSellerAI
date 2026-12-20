# MercantOS supplier live-data verification & operator workbench

## What is verified

- `/products/mapping#live-audit`: real PostgreSQL products and supplier offers,
  excluding seller-channel import placeholders. Flags unknown price, delivery
  fee, stock, MOQ, unverified offers and duplicate supplier identities.
- `/products/mapping#sync-history`: latest scheduled/manual refresh runs with
  target/success/error counts, plus append-only change events in os_audit_events.
- `/quick-collect`: order API polling, supplier candidate preview, supplier
  offer refresh. Work is queued; live marketplace changes/real supplier purchases
  are not triggered here.
- `/sku-matching`: two-pane manual comparison, with explicit candidate search.

## Owner-PC validation after DB backup

Run in PowerShell at G:\Dev\python-workspace\AutoSellerAI:

```powershell
python scripts/postgres_backup.py backup-and-drill --output-dir backups

# Default: DB reads only, NO external supplier requests, NO data changes.
docker compose exec -T seller-api python scripts/verify_supplier_live_data.py

# Optional: explicit sample of at most one existing linked item per supplier.
# May consume provider API quota; no credentials or buyer information are printed.
docker compose exec -T seller-api python scripts/verify_supplier_live_data.py --remote-sample --per-supplier 1
```

Check `cross_product_duplicate_count`, `unlinked_dropship_products` and
per-provider `price_unknown` / `moq_unknown` / `verification_pending`.
A nonzero cross-product duplicate causes CLI exit 2 and requires review. A
sample API result of `DIFFERENT` does **not** automatically overwrite saved
data; assess shipping, identity and option before applying refresh.

## Periodic refresh, safety and verification

The `supplier_offer_sync` scheduler is seeded as **disabled** and defaults
to 360-minute intervals. Set it explicitly on /products/mapping when your
provider credentials and quotas are verified. Each successful run persists an
OSBackgroundTask result; changed values/new or removed options create
append-only `supplier.offer.facts.changed` OS audit events. No historical
events are deleted. No direct marketplace pricing, order, or inventory mutation.

To inspect recent jobs, open /operations; user-approved dangerous actions are
still governed by Approval -> Outbox -> Worker.

## Exit conditions

An API configured badge is *not* proof that all operations work. Verify
actual provider sample responses, live order collection count, and mapping
review queue; only then enable periodic sync or approved external changes.

## Full-catalog refresh cursor

Automatic `supplier_offer_sync` remembers its last processed supplier-offer ID
from the successful task journal, and continues on the next scheduled run.
A manual refresh does not advance the automatic cursor. An empty/final page
resets to the beginning. The mapping history screen shows the next cursor.
Because each run is bounded, a large catalog can require multiple cycles;
choose the interval and batch size according to provider API quotas.
