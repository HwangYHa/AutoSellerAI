"""Marketplace adapter registry for Commerce OS."""
from __future__ import annotations

from app.os.ports import MarketplaceAdapterPort
from .adapters import CoupangMarketplaceAdapter, SmartStoreMarketplaceAdapter


def get_marketplace_adapter(platform: str, *, account_key: str = "default") -> MarketplaceAdapterPort:
    code = str(platform or "").strip().lower()
    if code == "coupang":
        return CoupangMarketplaceAdapter(account_key=account_key)
    if code == "smartstore":
        return SmartStoreMarketplaceAdapter(account_key=account_key)
    raise ValueError(f"지원하지 않는 판매채널: {platform}")


def list_marketplace_adapters() -> list[str]:
    return ["coupang", "smartstore"]
