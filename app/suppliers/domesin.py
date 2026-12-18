"""도매의신 판매자 API 클라이언트.

공식 판매자 API만 사용한다.
- 상품: data.domesin.com/API/v13 (신규/변경/상세)
- 주문/클레임/문의: domesin.com/API/v11
공급사(vender_*) API는 사용자가 도매의신 공급사 역할일 때만 해당하므로 이 클라이언트에서는
판매자용 기능과 섞지 않는다.

실제 주문/취소/문의 작성은 외부 mutation이다. 이 모듈은 transport만 제공하며
MercantOS에서는 Approval -> Outbox -> dangerous worker 경계 뒤에서만 호출해야 한다.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import httpx

from app.config import get_settings

READ_V13 = "https://data.domesin.com/API/v13"
SELLER_V11 = "https://domesin.com/API/v11"
TIMEOUT = 30


class DomesinAPIError(RuntimeError):
    pass


def _first(mapping: dict[str, Any], *names: str, default: Any = None) -> Any:
    for name in names:
        value = mapping.get(name)
        if value not in (None, ""):
            return value
    return default


class DomesinClient:
    def __init__(self) -> None:
        s = get_settings()
        self.api_key = str(getattr(s, "domesin_api_key", "") or "").strip()
        self.member_id = str(getattr(s, "domesin_member_id", "") or "").strip()

    def is_available(self) -> bool:
        return bool(self.api_key and self.member_id)

    def _auth(self) -> dict[str, str]:
        if not self.is_available():
            raise DomesinAPIError("DOMESIN_API_KEY / DOMESIN_MEMBER_ID가 설정되지 않았습니다.")
        return {"api_key": self.api_key, "m_id": self.member_id}

    @staticmethod
    def _check(payload: Any, *, context: str) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise DomesinAPIError(f"{context}: JSON 객체 응답이 아닙니다.")
        code = str(payload.get("code") or "")
        # 상품 API 일부 응답은 code 없이 items만 반환할 수 있으므로 명시적 오류 코드만 실패 처리.
        if code and code != "0000":
            raise DomesinAPIError(f"{context}: {code} {payload.get('message') or ''}".strip())
        return payload

    def _form(self, endpoint: str, data: dict[str, Any]) -> dict[str, Any]:
        response = httpx.post(
            f"{READ_V13}/{endpoint}",
            data={**self._auth(), **data},
            headers={"Accept": "application/json"},
            timeout=TIMEOUT,
        )
        response.raise_for_status()
        return self._check(response.json(), context=endpoint)

    def _json(self, endpoint: str, data: dict[str, Any]) -> dict[str, Any]:
        response = httpx.post(
            f"{SELLER_V11}/{endpoint}",
            json={**self._auth(), **data},
            headers={"Accept": "application/json", "Content-Type": "application/json"},
            timeout=TIMEOUT,
        )
        response.raise_for_status()
        return self._check(response.json(), context=endpoint)

    def list_new_items(
        self,
        *,
        start_date: str,
        end_date: str | None = None,
        page: int = 1,
        rows: int = 100,
        category_id: int | None = None,
        vendor_code: str = "",
        is_option: int = 0,
    ) -> dict[str, Any]:
        data: dict[str, Any] = {
            "page": max(1, int(page)),
            "start_date": str(start_date),
            "end_date": str(end_date or date.today().isoformat()),
            "rows": max(1, min(int(rows), 500)),
            "is_option": int(is_option),
        }
        if category_id is not None:
            data["cid"] = int(category_id)
        if vendor_code:
            data["vender_m_code"] = str(vendor_code)
        return self._form("item_list.php", data)

    def list_changed_items(
        self,
        *,
        start_date: str,
        end_date: str | None = None,
        page: int = 1,
        rows: int = 100,
    ) -> dict[str, Any]:
        return self._form(
            "item_change_list.php",
            {
                "page": max(1, int(page)),
                "start_date": str(start_date),
                "end_date": str(end_date or date.today().isoformat()),
                "rows": max(1, min(int(rows), 500)),
            },
        )

    def get_item(self, icode: str) -> dict[str, Any] | None:
        payload = self._form("item_info.php", {"icode": str(icode or "").strip()})
        item = payload.get("item") or payload.get("data")
        if isinstance(item, list):
            item = item[0] if item else None
        if isinstance(item, dict):
            return item
        # 문서/계정 버전에 따라 상품 필드가 최상위에 오는 경우도 보존한다.
        if payload.get("icode") or payload.get("iname"):
            return payload
        return None

    def search_recent(self, keyword: str, *, days: int = 90, limit: int = 50) -> list[dict[str, Any]]:
        """공식 신규상품 API를 bounded read로 조회한 뒤 상품명/키워드를 로컬 필터링한다.

        도매의신 판매자 상품 API에 임의의 미문서화 keyword 파라미터를 보내지 않는다.
        """
        token = str(keyword or "").strip().lower()
        if not token:
            return []
        start = (date.today() - timedelta(days=max(1, min(int(days), 365)))).isoformat()
        payload = self.list_new_items(start_date=start, rows=max(100, min(500, int(limit) * 8)))
        rows = payload.get("items") or payload.get("list") or payload.get("data") or []
        if isinstance(rows, dict):
            rows = rows.get("items") or rows.get("list") or []
        if not isinstance(rows, list):
            return []
        matched: list[dict[str, Any]] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            haystack = " ".join(
                str(_first(row, key, default="") or "")
                for key in ("iname", "name", "keyword", "icode", "model")
            ).lower()
            if token in haystack:
                matched.append(row)
                if len(matched) >= max(1, int(limit)):
                    break
        return matched

    def test_connection(self) -> dict[str, Any]:
        if not self.is_available():
            return {"ok": False, "error": "도매의신 API KEY/회원ID 미설정"}
        try:
            today = date.today()
            payload = self.list_new_items(
                start_date=(today - timedelta(days=1)).isoformat(),
                end_date=today.isoformat(),
                rows=1,
            )
            return {
                "ok": True,
                "api": "item_list v13",
                "message": str(payload.get("message") or "읽기 전용 연결 성공"),
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)[:500]}

    # ---- Seller order APIs -------------------------------------------------
    def simulate_order(self, order_payload: dict[str, Any]) -> dict[str, Any]:
        """도매의신 공식 테스트 주문 endpoint. 실제 주문은 생성하지 않는다."""
        return self._json("order_request_test.php", order_payload)

    def create_order(self, order_payload: dict[str, Any]) -> dict[str, Any]:
        """실제 주문 생성. 반드시 dangerous worker/Approval 경계 뒤에서만 호출."""
        return self._json("order.php", order_payload)

    def get_order_status(self, order_code: str) -> dict[str, Any]:
        return self._json("order_status.php", {"order_code": str(order_code)})

    def cancel_order_item(self, order_code: str, order_list_code: int) -> dict[str, Any]:
        return self._json(
            "order_cancel.php",
            {"order_code": str(order_code), "order_list_code": int(order_list_code)},
        )

    def get_balance(self) -> dict[str, Any]:
        # 공식 my_cash.php는 form-urlencoded.
        response = httpx.post(
            f"{SELLER_V11}/my_cash.php",
            data=self._auth(),
            headers={"Accept": "application/json"},
            timeout=TIMEOUT,
        )
        response.raise_for_status()
        return self._check(response.json(), context="my_cash.php")

    def qna(self, action: str, **payload: Any) -> dict[str, Any]:
        action = str(action or "").strip().lower()
        if action not in {"list", "view", "answer", "write"}:
            raise ValueError("seller_qna action은 list/view/answer/write 중 하나여야 합니다.")
        return self._json("seller_qna.php", {"action": action, **payload})


_client: DomesinClient | None = None


def get_domesin_client() -> DomesinClient:
    global _client
    if _client is None:
        _client = DomesinClient()
    return _client


def reset_domesin_client() -> None:
    global _client
    _client = None
