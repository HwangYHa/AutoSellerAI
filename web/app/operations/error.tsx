"use client";
import Link from "next/link";
export default function OperationsError({ reset }: { error: Error; reset: () => void }) {
  return (
    <section className="panel" role="alert" style={{ margin: 24 }}>
      <h2>운영 화면 일시 오류</h2>
      <p>작업 조회 장애가 발생했지만 원장 데이터를 삭제하지 않습니다. 재시도 후에도 지속되면 API 로그를 확인하세요.</p>
      <div className="rowActionLinks">
        <button className="ghostButton" type="button" onClick={() => reset()}>다시 불러오기</button>
        <Link href="/">홈</Link><Link href="/settings/integrations">API 연결 설정</Link>
      </div>
    </section>
  );
}
