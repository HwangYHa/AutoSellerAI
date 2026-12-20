"use client";

import Link from "next/link";
import { useMemo, useState } from "react";

type Chapter = {
  title: string;
  content: string;
  links: ReadonlyArray<readonly [string, string]>;
};

export function HelpSearch({ chapters }: { chapters: ReadonlyArray<Chapter> }) {
  const [search, setSearch] = useState("");
  const visible = useMemo(() => {
    const token = search.trim().toLocaleLowerCase("ko-KR");
    if (!token) return chapters;
    return chapters.filter(chapter =>
      [chapter.title, chapter.content, ...chapter.links.flatMap(link => [link[0], link[1]])]
        .some(value => value.toLocaleLowerCase("ko-KR").includes(token)));
  }, [chapters, search]);
  return <>
    <section className="panel operatorHelpSearch">
      <label htmlFor="operator-help-search"><strong>업무 가이드 검색</strong><small>예: 404, 주문, 매칭, 모바일, HTTPS, DB 백업</small></label>
      <input id="operator-help-search" type="search" value={search}
        onChange={event => setSearch(event.target.value)}
        placeholder="원하는 업무 또는 오류 증상 입력" autoComplete="off" />
      <span role="status" className="muted">관련 항목 {visible.length}개 / 전체 {chapters.length}개</span>
    </section>
    <div className="manualGrid operatorManualGrid">
      {visible.map(chapter => <details className="panel manualChapter" key={chapter.title} open={Boolean(search.trim()) || undefined}>
        <summary><strong>{chapter.title}</strong><span className="muted">업무 절차 보기</span></summary>
        <p>{chapter.content}</p>
        <div className="manualLinks">
          {chapter.links.map(([label, href]) =>
            <Link key={href} href={href} className="ghostButton">{label}</Link>)}
        </div>
      </details>)}
      {!visible.length && <div className="panel"><p>관련된 항목이 없습니다. 검색어를 줄이거나 퀵수집·SKU 매칭 메뉴를 열어주세요.</p>
        <button className="ghostButton" onClick={() => setSearch("")}>검색 초기화</button>
      </div>}
    </div>
  </>;
}
