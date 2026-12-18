"""온채널 공식 OpenAPI 판매사 클라이언트.

OAS3: https://api.onch3.co.kr/openapi
인증: Bearer JWT (ONCHANNEL_API_TOKEN)
판매사 역할에서 제공되는 상품/주문 API만 사용한다.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any
from urllib.parse import quote

import httpx

from app.config import get_settings

BASE = "https://api.onch3.co.kr"
TIMEOUT = 30


class OnChannelOpenAPIError(RuntimeError):
    pass


class OnChannelOpenAPIClient:
    def __init__(self) -> None:
        s = get_settings()
        self.token = str(getattr(s, "onchannel_api_token", "") or "").strip()

    def is_available(self) -> bool:
        return bool(self.token)

    def _headers(self) -> dict[str, str]:
        if not self.token:
            raise OnChannelOpenAPIError("ONCHANNEL_API_TOKEN이 설정되지 않았습니다.")
        return {"Authorization": f"Bearer {self.token}", "Accept": "application/json"}

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        response = httpx.request(
            method.upper(),
            f"{BASE}{path}",
            headers=self._headers(),
            params=params or {},
            json=json_body,
            timeout=TIMEOUT,
        )
        if response.status_code not in (200, 201):
            raise OnChannelOpenAPIError(
                f"온채널 OpenAPI {method.upper()} {path} HTTP {response.status_code}: {response.text[:400]}"
            )
        payload = response.json()
        if not isinstance(payload, dict):
            raise OnChannelOpenAPIError("온채널 OpenAPI 응답이 JSON 객체가 아닙니다.")
        if payload.get("success") is False or str(payload.get("code") or "") in {"400","401","403","404","500"}:
            raise OnChannelOpenAPIError(str(payload.get("message") or payload)[:500])
        return payload

    @staticmethod
    def _result(payload: dict[str, Any]) -> Any:
        return payload.get("result", payload)

    def test_connection(self) -> dict[str, Any]:
        if not self.is_available():
            return {"ok": False, "error": "ONCHANNEL_API_TOKEN 미설정"}
        try:
            payload = self._request("GET", "/openapi/common/member/point")
            return {"ok": True, "api": "common/member/point", "message": "공식 OpenAPI 인증 성공", "result": self._result(payload)}
        except Exception as exc:
            return {"ok": False, "error": str(exc)[:500]}

    def categories(self) -> Any:
        return self._result(self._request("GET", "/openapi/common/category"))

    def forbidden_words(self, keywords: str, category: str = "") -> Any:
        params={"keywords": str(keywords)}
        if category:
            params["category"]=str(category)
        return self._result(self._request("GET", "/openapi/common/forbidden/words", params=params))

    def gosi(self) -> Any:
        return self._result(self._request("GET", "/openapi/common/gosi"))

    def kc_types(self) -> Any:
        return self._result(self._request("GET", "/openapi/common/kc"))

    def member_point(self) -> Any:
        return self._result(self._request("GET", "/openapi/common/member/point"))

    def list_products(self, *, page: int = 1, page_size: int = 100, status: int | None = 1) -> dict[str, Any]:
        params: dict[str, Any]={"page":max(1,int(page)),"page_size":max(1,min(int(page_size),100))}
        if status is not None:
            params["status"]=int(status)
        result=self._result(self._request("GET","/openapi/seller/product",params=params))
        return result if isinstance(result,dict) else {"items":[]}

    def get_product(self, code: str) -> dict[str, Any] | None:
        result=self._result(self._request("GET",f"/openapi/seller/product/{quote(str(code),safe='')}"))
        return result if isinstance(result,dict) else None

    def search_products(self, keyword: str, *, limit: int = 50, max_pages: int = 5) -> list[dict[str, Any]]:
        """공식 상품리스트 API를 bounded read한 뒤 로컬에서 상품명/코드 필터."""
        token=str(keyword or "").strip().lower()
        if not token:
            return []
        out:list[dict[str,Any]]=[]
        for page in range(1,max(1,min(int(max_pages),20))+1):
            result=self.list_products(page=page,page_size=100,status=1)
            items=result.get("items") or result.get("datas") or []
            if not isinstance(items,list):
                break
            for row in items:
                if not isinstance(row,dict):
                    continue
                haystack=f"{row.get('name','')} {row.get('product_name','')} {row.get('product_code','')} {row.get('prd_code','')}".lower()
                if token in haystack:
                    out.append(row)
                    if len(out)>=max(1,int(limit)):
                        return out
            pager=result.get("_pager") or {}
            if not items or (isinstance(pager,dict) and pager.get("has_more") is False):
                break
        return out

    def list_orders(
        self,
        *,
        start_at: str | None = None,
        end_at: str | None = None,
        page: int = 1,
        page_size: int = 100,
        status: int | None = None,
    ) -> dict[str, Any]:
        end=date.today()
        start=end-timedelta(days=29)
        params:dict[str,Any]={
            "page":max(1,int(page)),
            "page_size":max(1,min(int(page_size),100)),
            "start_at":str(start_at or start.isoformat()),
            "end_at":str(end_at or end.isoformat()),
        }
        if status is not None:
            params["status"]=int(status)
        result=self._result(self._request("GET","/openapi/seller/order",params=params))
        return result if isinstance(result,dict) else {"items":[]}

    def get_order(self, code: str) -> dict[str, Any] | None:
        result=self._result(self._request("GET",f"/openapi/seller/order/{quote(str(code),safe='')}"))
        return result if isinstance(result,dict) else None

    def create_order(self, payload: dict[str, Any]) -> dict[str, Any]:
        """실제 주문 생성. MercantOS dangerous worker 바깥에서 직접 호출 금지."""
        result=self._result(self._request("POST","/openapi/seller/order/regist",json_body=payload))
        return result if isinstance(result,dict) else {"result":result}


_client:OnChannelOpenAPIClient|None=None

def get_onchannel_openapi_client()->OnChannelOpenAPIClient:
    global _client
    if _client is None:
        _client=OnChannelOpenAPIClient()
    return _client

def reset_onchannel_openapi_client()->None:
    global _client
    _client=None
