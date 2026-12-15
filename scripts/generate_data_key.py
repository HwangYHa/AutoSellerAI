"""Generate a 256-bit AutoSellerAI data-encryption key."""
from __future__ import annotations

import base64
import secrets


def main() -> int:
    key = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")
    print(key)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
