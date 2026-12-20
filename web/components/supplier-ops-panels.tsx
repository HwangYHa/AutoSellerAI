import Link from "next/link";

export type SupplierLiveAudit = {
  read_only: boolean; total_dropship_products: number; linked_dropship_products: number;
  unlinked_dropship_products: number; active_real_offers: number;
  cross_product_duplicate_count: number; sample_unlinked_product_ids: number[];
  suppliers: Array<{ code: string; offers: number; price_unknown: number;
    shipping_unknown: number; stock_unknown: number; moq_unknown: number;
    moq_not_one: number; verification_pending: number; duplicate_cross_product: number }>;
};

export type SupplierSyncHistory = {
  runs: Array<{ id: number; status: string; started_at: string | null;
    finished_at: string | null; targets: number; synced: number;
    unavailable: number; failed: number; facts_changed: number;
    source: string; start_after: number; next_cursor: number }>;
  changes: Array<{ id: number; offer_id: string; product_id: number;
    event: string; changed_fields: string[]; created_at: string | null;
    before: Record<string, number | string | null>;
    after: Record<string, number | string | null> }>;
};

const won = new Intl.NumberFormat("ko-KR");
export function SupplierOpsPanels({
  audit, history,
}: { audit: SupplierLiveAudit | null; history: SupplierSyncHistory | null }) {
  return <>
    <section className="panel batchMatchPanel" id="live-audit">
      <div className="panelHead">
        <div><span className="eyebrow">PostgreSQL 공급처 원장 · 읽기 전용</span><h2>실데이터 매칭 검증</h2></div>
        <Link className="ghostButton" href="/sku-matching">SKU 검토</Link>
      </div>
      {audit ? <>
        <div className="batchMatchStats">
          <span>위탁 상품 <strong>{won.format(audit.total_dropship_products)}</strong></span>
          <span>연결 상품 <strong>{won.format(audit.linked_dropship_products)}</strong></span>
          <span>미연결 상품 <strong>{won.format(audit.unlinked_dropship_products)}</strong></span>
          <span>타 상품과 중복 연결 <strong>{won.format(audit.cross_product_duplicate_count)}</strong></span>
        </div>
        <p className="muted">현재 데이터베이스만 검증한 결과입니다. 공급처 실제 API 응답은 별도 읽기 전용 샘플 검증으로 확인해야 합니다.</p>
        <div className="tableWrap"><table><thead>
          <tr><th>공급처</th><th>오퍼</th><th>공급가 미확인</th><th>배송비 미확인</th><th>재고 미확인</th><th>MOQ 미확인/불일치</th><th>검증 대기</th><th>타 상품 중복</th></tr>
        </thead><tbody>
          {audit.suppliers.map((s) => <tr key={s.code}>
            <td>{s.code}</td><td>{s.offers}</td><td>{s.price_unknown}</td><td>{s.shipping_unknown}</td>
            <td>{s.stock_unknown}</td><td>{s.moq_unknown + s.moq_not_one}</td>
            <td>{s.verification_pending}</td><td>{s.duplicate_cross_product}</td>
          </tr>)}
          {!audit.suppliers.length && <tr><td colSpan={8}>실공급처로 연결된 오퍼가 없습니다.</td></tr>}
        </tbody></table></div>
      </> : <div className="errorBanner">검증 API를 불러오지 못했습니다. Seller API 배포 버전을 확인하세요.</div>}
    </section>
    <section className="panel batchMatchPanel" id="sync-history">
      <div className="panelHead">
        <div><span className="eyebrow">주기 동기화 · 감사 로그</span><h2>공급가·배송비·재고·MOQ·옵션 변경 이력</h2></div>
        <Link className="ghostButton" href="/quick-collect">즉시 동기화</Link>
      </div>
      <p className="muted">갱신 작업 실행 여부는 작업 원장, 공급정보 변경 전후는 별도 감사 원장에 기록합니다. 기존 기록을 삭제하지 않습니다.</p>
      {history ? <>
        <h3>최근 공급정보 동기화 ({history.runs.length}건)</h3>
        <div className="tableWrap"><table><thead><tr><th>작업</th><th>유형</th><th>상태</th><th>대상</th><th>성공</th><th>실패/미연동</th><th>변경</th><th>다음 처리 위치</th><th>완료 시각(UTC)</th></tr></thead>
          <tbody>{history.runs.map((r) => <tr key={r.id}>
            <td>#{r.id}</td><td>{r.source === "auto" ? "정기" : r.source === "manual" ? "수동" : "이전 기록"}</td><td>{r.status}</td><td>{r.targets}</td><td>{r.synced}</td>
            <td>{r.failed}/{r.unavailable}</td><td>{r.facts_changed}</td><td>{r.source === "auto" ? (r.next_cursor || "처음부터") : "—"}</td><td>{r.finished_at || "—"}</td>
          </tr>)}
            {!history.runs.length && <tr><td colSpan={9}>등록된 동기화 작업이 없습니다.</td></tr>}
          </tbody></table></div>
        <details className="journalDetails"><summary>공급정보 전후 변경 이력 ({history.changes.length}건)</summary>
          <div className="tableWrap"><table><thead>
            <tr><th>이력</th><th>상품 ID</th><th>오퍼</th><th>유형</th><th>변경 필드</th><th>이전 값</th><th>갱신 값</th><th>시간(UTC)</th></tr>
          </thead><tbody>{history.changes.map((c) => <tr key={c.id}>
            <td>#{c.id}</td><td>{c.product_id}</td><td>{c.offer_id}</td><td>{c.event}</td>
            <td>{c.changed_fields.join(", ") || "옵션"}</td>
            <td><code>{JSON.stringify(c.before)}</code></td>
            <td><code>{JSON.stringify(c.after)}</code></td>
            <td>{c.created_at || "—"}</td>
          </tr>)}
            {!history.changes.length && <tr><td colSpan={8}>아직 감지된 변경 내역이 없습니다.</td></tr>}
          </tbody></table></div>
        </details>
      </> : <div className="errorBanner">동기화 이력 API 응답 없음. 서버 배포 버전을 확인하세요.</div>}
    </section>
  </>;
}
