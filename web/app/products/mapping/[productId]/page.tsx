import Link from "next/link";

import { PageShell } from "@/components/page-shell";
import {
  commerceGet,
  type ProductDetail,
  type SupplierCandidateSearch,
  type SupplierOfferVerificationBoard,
} from "@/lib/api";
import { linkSupplierCandidate } from "./actions";
import { saveSupplierOfferVerification } from "./verification-actions";

const won = new Intl.NumberFormat("ko-KR");

function textParam(value: string | string[] | undefined) {
  return String(Array.isArray(value) ? value[0] ?? "" : value ?? "").trim();
}

function boolParam(value: string | string[] | undefined) {
  return textParam(value) === "1";
}

function knownBadge(known: boolean, value: string) {
  return (
    <span className={known ? "statePill" : "riskPill"}>
      {known ? value : "미검증"}
    </span>
  );
}

export default async function SupplierMappingDetailPage({
  params,
  searchParams,
}: {
  params: Promise<{ productId: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const route = await params;
  const queryParams = await searchParams;
  const productId = Number(route.productId);
  const query = textParam(queryParams.q);
  const supplier = textParam(queryParams.supplier).toLowerCase();
  const shouldSearch = boolParam(queryParams.search);
  const notice = textParam(queryParams.notice);
  const error = textParam(queryParams.error);

  const [detail, verificationBoard] = await Promise.all([
    commerceGet<ProductDetail>(`/products/${productId}`),
    commerceGet<SupplierOfferVerificationBoard>(
      `/product-mapping/${productId}/offers`,
    ),
  ]);
  const defaultQuery = query || detail.product.name;

  let candidates: SupplierCandidateSearch | null = null;
  if (shouldSearch) {
    const api = new URLSearchParams({
      keyword: defaultQuery,
      limit: "30",
    });
    if (supplier) api.set("supplier", supplier);
    candidates = await commerceGet<SupplierCandidateSearch>(
      `/product-mapping/${productId}/candidates?${api.toString()}`,
    );
  }

  return (
    <PageShell
      eyebrow="상품 데이터 · 공급처 매핑 및 검증"
      title="공급상품 연결"
      description="실제 공급처 후보를 연결하고, 확인된 공급가·배송비·재고·MOQ·옵션 정보만 검증값으로 승격합니다."
    >
      <div className="mappingDetailHeader">
        <Link className="ghostButton" href="/products/mapping">
          ← 매핑센터
        </Link>
        <div>
          <strong>{detail.product.name}</strong>
          <small className="cellSub mono">{detail.product.sku}</small>
          <small className="cellSub">
            {detail.product.brand || "브랜드 미지정"} · {detail.product.category || "카테고리 미지정"}
          </small>
        </div>
      </div>

      {notice ? <div className="noticeBanner">{notice}</div> : null}
      {error ? <div className="errorBanner">{error}</div> : null}

      {verificationBoard.items.length ? (
        <section className="panel supplierVerificationPanel">
          <div className="panelHead">
            <div>
              <span className="eyebrow">연결된 공급처 오퍼</span>
              <h2>공급정보 검증 편집기</h2>
            </div>
            <small className="muted">
              검증 체크한 항목만 표준 값으로 확정됩니다.
            </small>
          </div>

          <div className="supplierVerificationList">
            {verificationBoard.items.map((offer) => (
              <form
                action={saveSupplierOfferVerification}
                className="supplierVerificationCard"
                key={offer.offer_id}
              >
                <input type="hidden" name="product_id" value={productId} />
                <input type="hidden" name="offer_id" value={offer.offer_id} />
                <input type="hidden" name="query" value={defaultQuery} />
                <input type="hidden" name="search_supplier" value={supplier} />
                <input
                  type="hidden"
                  name="search_active"
                  value={shouldSearch ? "1" : "0"}
                />

                <div className="verificationCardHead">
                  <div>
                    <strong>{offer.supplier_name}</strong>
                    <small className="cellSub">
                      {offer.supplier_code} · {offer.supplier_product_id}
                    </small>
                    {offer.source_url ? (
                      <a
                        className="inlineLink"
                        href={offer.source_url}
                        target="_blank"
                        rel="noreferrer"
                      >
                        공급처 원본 확인 ↗
                      </a>
                    ) : null}
                  </div>
                  <div className="verificationReadyState">
                    <span className={offer.dropship_order_ready ? "statePill" : "riskPill"}>
                      {offer.dropship_order_ready ? "발주 준비 완료" : "검증 필요"}
                    </span>
                    {offer.verification.verified_at ? (
                      <small>
                        마지막 검증 {new Date(offer.verification.verified_at).toLocaleString("ko-KR")}
                      </small>
                    ) : (
                      <small>수동 검증 이력 없음</small>
                    )}
                  </div>
                </div>

                <div className="verificationFieldGrid">
                  <label className="verificationField">
                    <span>공급가</span>
                    <input
                      type="number"
                      min="0"
                      name="supply_price_krw"
                      defaultValue={offer.supply_price_krw || ""}
                      placeholder="실제 공급가"
                    />
                    <span className="verificationCheck">
                      <input
                        type="checkbox"
                        name="price_known"
                        defaultChecked={offer.verification.price_known}
                      />
                      실제값 확인
                    </span>
                  </label>

                  <label className="verificationField">
                    <span>배송비</span>
                    <input
                      type="number"
                      min="0"
                      name="shipping_fee_krw"
                      defaultValue={
                        offer.verification.shipping_fee_known &&
                        offer.shipping_fee_krw !== null
                          ? offer.shipping_fee_krw
                          : ""
                      }
                      placeholder="실제 배송비"
                    />
                    <span className="verificationCheck">
                      <input
                        type="checkbox"
                        name="shipping_fee_known"
                        defaultChecked={offer.verification.shipping_fee_known}
                      />
                      실제값 확인
                    </span>
                  </label>

                  <label className="verificationField">
                    <span>재고</span>
                    <input
                      type="number"
                      min="0"
                      name="stock_qty"
                      defaultValue={
                        offer.verification.stock_known && offer.stock_qty !== null
                          ? offer.stock_qty
                          : ""
                      }
                      placeholder="실제 재고"
                    />
                    <span className="verificationCheck">
                      <input
                        type="checkbox"
                        name="stock_known"
                        defaultChecked={offer.verification.stock_known}
                      />
                      실제값 확인
                    </span>
                  </label>

                  <label className="verificationField">
                    <span>MOQ</span>
                    <input
                      type="number"
                      min="1"
                      name="moq"
                      defaultValue={
                        offer.verification.moq_known && offer.moq !== null
                          ? offer.moq
                          : ""
                      }
                      placeholder="최소주문수량"
                    />
                    <span className="verificationCheck">
                      <input
                        type="checkbox"
                        name="moq_known"
                        defaultChecked={offer.verification.moq_known}
                      />
                      실제값 확인
                    </span>
                  </label>
                </div>

                <div className="verificationFlags">
                  <label>
                    <input
                      type="checkbox"
                      name="variant_identity_verified"
                      defaultChecked={offer.verification.variant_identity_verified}
                    />
                    옵션 식별 확인
                  </label>
                  <label>
                    <input
                      type="checkbox"
                      name="online_sale_allowed_known"
                      defaultChecked={offer.verification.online_sale_allowed_known}
                    />
                    온라인 판매조건 확인 완료
                  </label>
                  <label>
                    <input
                      type="checkbox"
                      name="online_sale_allowed"
                      defaultChecked={offer.verification.online_sale_allowed}
                    />
                    온라인 판매 허용됨
                  </label>
                  <label>
                    <input
                      type="checkbox"
                      name="authenticity_evidence_known"
                      defaultChecked={offer.verification.authenticity_evidence_known}
                    />
                    정품/진위 조건 확인 완료
                  </label>
                  <label>
                    <input
                      type="checkbox"
                      name="authenticity_evidence_available"
                      defaultChecked={offer.verification.authenticity_evidence_available}
                    />
                    정품/진위 근거 있음
                  </label>
                </div>

                <div className="verificationEvidenceGrid">
                  <label>
                    <span>검증 근거</span>
                    <select
                      name="verification_source"
                      defaultValue={
                        offer.verification.verification_source || "operator:supplier-page"
                      }
                    >
                      <option value="operator:supplier-page">공급처 상품페이지 직접 확인</option>
                      <option value="operator:supplier-api">공급처 API 응답 확인</option>
                      <option value="operator:invoice">공급처 거래/정산 자료 확인</option>
                      <option value="operator:manual">기타 수동 확인</option>
                    </select>
                  </label>
                  <label>
                    <span>검증 메모</span>
                    <textarea
                      name="note"
                      defaultValue={offer.verification.note}
                      maxLength={4000}
                      placeholder="확인한 페이지, 조건, 옵션 차이 등 근거를 남겨주세요."
                    />
                  </label>
                </div>

                <div className="verificationFooter">
                  <div className="verificationChecklist">
                    {knownBadge(offer.verification.price_known, "공급가")}
                    {knownBadge(offer.verification.shipping_fee_known, "배송비")}
                    {knownBadge(offer.verification.stock_known, "재고")}
                    {knownBadge(offer.verification.moq_known, "MOQ")}
                    {knownBadge(
                      offer.verification.variant_identity_verified,
                      "옵션 식별",
                    )}
                    {knownBadge(
                      offer.verification.online_sale_allowed_known,
                      offer.verification.online_sale_allowed
                        ? "온라인 판매 허용"
                        : "온라인 판매 조건",
                    )}
                    {knownBadge(
                      offer.verification.authenticity_evidence_known,
                      offer.verification.authenticity_evidence_available
                        ? "정품 근거 있음"
                        : "정품 근거 조건",
                    )}
                  </div>
                  <button className="primaryButton" type="submit">
                    검증 상태 저장
                  </button>
                </div>
              </form>
            ))}
          </div>
        </section>
      ) : (
        <section className="panel candidateEmptyState">
          <span className="eyebrow">연결된 실제 공급처 오퍼 없음</span>
          <h2>아직 연결된 실제 공급상품이 없습니다.</h2>
          <p>
            아래 공급처 검색에서 후보를 직접 선택해 연결하면 이 영역에 검증 편집기가 생성됩니다.
          </p>
        </section>
      )}

      <section className="panel supplierCandidateSearchPanel">
        <div className="panelHead">
          <div>
            <span className="eyebrow">실시간 공급처 검색</span>
            <h2>공급처 후보 검색</h2>
          </div>
        </div>

        <form className="workspaceSearch mappingCandidateSearch" method="get">
          <div className="searchField">
            <span>⌕</span>
            <input
              name="q"
              defaultValue={defaultQuery}
              placeholder="온채널: 상품명 검색 · 오너클랜: 상품코드 검색"
            />
          </div>
          <select name="supplier" defaultValue={supplier}>
            <option value="">온채널 + 오너클랜</option>
            <option value="onchannel">온채널</option>
            <option value="ownerclan">오너클랜</option>
          </select>
          <input type="hidden" name="search" value="1" />
          <button className="primaryButton" type="submit">실시간 검색</button>
        </form>

        <div className="mappingSearchGuide">
          <span>온채널</span>
          <p>상품명으로 검색합니다. 로그인 계정에서 확인 가능한 공급가만 검증값으로 인정합니다.</p>
          <span>오너클랜</span>
          <p>현재 안전 지원 범위는 상품코드 직접 조회입니다. 상품명 검색 결과를 임의 추측하지 않습니다.</p>
        </div>
      </section>

      {candidates ? (
        <>
          <section className="candidateSourceStatus">
            {candidates.sources.map((source) => (
              <div className="panel candidateSourceCard" key={source.supplier_code}>
                <span>{source.supplier_code}</span>
                <strong>{source.available ? `${source.count}건` : "연동 안 됨"}</strong>
                <small>
                  {source.error || (source.available ? "조회 완료" : "연동 설정을 확인하세요.")}
                </small>
              </div>
            ))}
          </section>

          <section className="panel tablePanel supplierCandidateTable">
            <div className="panelHead">
              <div>
                <span className="eyebrow">OPERATOR SELECTED MAPPING</span>
                <h2>검색 후보 {candidates.count}건</h2>
              </div>
              <small className="muted">
                후보 선택만으로 외부 주문·가격·재고 변경은 발생하지 않습니다.
              </small>
            </div>

            <div className="tableWrap">
              <table>
                <thead>
                  <tr>
                    <th>공급처 / 상품</th>
                    <th>유사도</th>
                    <th>공급가</th>
                    <th>재고</th>
                    <th>배송비</th>
                    <th>MOQ</th>
                    <th>옵션 식별</th>
                    <th>연결 후 상태</th>
                    <th>작업</th>
                  </tr>
                </thead>
                <tbody>
                  {candidates.items.map((row) => (
                    <tr key={`${row.supplier_code}:${row.supplier_product_id}`}>
                      <td className="candidateIdentityCell">
                        <strong>{row.name}</strong>
                        <small className="cellSub">
                          {row.supplier_code} · {row.supplier_product_id}
                        </small>
                        <small className="cellSub">
                          {row.brand || "브랜드 미확인"} · {row.category || "카테고리 미확인"}
                        </small>
                        {row.source_url ? (
                          <a
                            className="inlineLink"
                            href={row.source_url}
                            target="_blank"
                            rel="noreferrer"
                          >
                            공급처 원본 보기 ↗
                          </a>
                        ) : null}
                      </td>
                      <td>
                        <strong>{Math.round(row.similarity * 100)}%</strong>
                        <small className="cellSub">상품명 참고 점수</small>
                      </td>
                      <td>
                        {knownBadge(
                          row.evidence.price_known,
                          row.supply_price_krw ? `₩${won.format(row.supply_price_krw)}` : "0원",
                        )}
                      </td>
                      <td>
                        {knownBadge(
                          row.evidence.stock_known,
                          row.stock_qty === null ? "미확인" : won.format(row.stock_qty),
                        )}
                      </td>
                      <td>
                        {knownBadge(
                          row.evidence.shipping_fee_known,
                          row.shipping_fee_krw === null
                            ? "미확인"
                            : `₩${won.format(row.shipping_fee_krw)}`,
                        )}
                      </td>
                      <td>
                        {knownBadge(
                          row.evidence.moq_known,
                          row.moq === null ? "미확인" : String(row.moq),
                        )}
                      </td>
                      <td>
                        {knownBadge(
                          row.evidence.variant_identity_verified,
                          row.option_groups ? `${row.option_groups}개 그룹` : "단일상품",
                        )}
                      </td>
                      <td>
                        <span className={row.ready_after_link ? "statePill" : "riskPill"}>
                          {row.ready_after_link ? "발주 준비 가능" : "추가 검증 필요"}
                        </span>
                      </td>
                      <td>
                        <form action={linkSupplierCandidate}>
                          <input type="hidden" name="product_id" value={productId} />
                          <input type="hidden" name="supplier_code" value={row.supplier_code} />
                          <input type="hidden" name="supplier_product_id" value={row.supplier_product_id} />
                          <input type="hidden" name="query" value={defaultQuery} />
                          <input type="hidden" name="search_supplier" value={supplier} />
                          <button className="primaryButton compactButton" type="submit">
                            이 상품 연결
                          </button>
                        </form>
                      </td>
                    </tr>
                  ))}
                  {!candidates.items.length ? (
                    <tr>
                      <td className="emptyCell" colSpan={9}>
                        검색 결과가 없습니다. 온채널은 다른 상품명으로, 오너클랜은 정확한 상품코드로 다시 검색해보세요.
                      </td>
                    </tr>
                  ) : null}
                </tbody>
              </table>
            </div>
          </section>
        </>
      ) : (
        <section className="panel candidateEmptyState">
          <span className="eyebrow">START MAPPING</span>
          <h2>검색 후 후보를 직접 선택하세요.</h2>
          <p>
            AutoSellerAI는 상품명 유사도만으로 공급처를 자동 확정하지 않습니다.
            잘못된 공급상품 연결은 실제 발주 사고로 이어질 수 있으므로 운영자가 후보를 확인한 뒤 연결해야 합니다.
          </p>
        </section>
      )}

      <section className="panel mappingSafetyPanel">
        <span className="eyebrow">VERIFICATION POLICY</span>
        <h2>검증 체크한 실제 확인값만 자동화 입력으로 사용합니다.</h2>
        <p>
          공급가·배송비·재고·MOQ·옵션 식별정보 중 실제로 확인하지 않은 항목은 미검증으로 유지됩니다.
          모든 필수 상업정보가 확인되기 전에는 자동발주가 차단되며, 저장한 검증 변경은 Audit Event에 기록됩니다.
        </p>
      </section>
    </PageShell>
  );
}
