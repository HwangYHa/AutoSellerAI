import Link from "next/link";

import { PageShell } from "@/components/page-shell";
import { sellerV3Get, type BodyProfileCatalog, type ImageGenerationList, type ImageStudioCatalog, type ImageStudioHealth } from "@/lib/api";
import { koStatus } from "@/lib/ko-labels";
import { queueImageGeneration } from "./actions";

function textParam(value: string | string[] | undefined) {
  return String(Array.isArray(value) ? value[0] ?? "" : value ?? "").trim();
}

function options(catalog: ImageStudioCatalog, key: string) {
  return catalog.options[key] ?? [];
}

export default async function ImageStudioPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const params = await searchParams;
  const notice = textParam(params.notice);
  const error = textParam(params.error);
  const [health, catalog, profiles, generations] = await Promise.all([
    sellerV3Get<ImageStudioHealth>("/image-studio/health"),
    sellerV3Get<ImageStudioCatalog>("/image-studio/catalog"),
    sellerV3Get<BodyProfileCatalog>("/image-studio/body-profiles"),
    sellerV3Get<ImageGenerationList>("/image-studio/generations?limit=24"),
  ]);

  return (
    <PageShell
      eyebrow="AI 콘텐츠 · 이미지 생성"
      title="AI 이미지 스튜디오"
      description="8501의 Stable Diffusion 인물 이미지 도구를 3000에서 운영합니다. WebUI와 image-worker가 모두 준비된 경우에만 생성 작업을 큐에 등록합니다."
    >
      {notice ? <div className="noticeBanner">{notice}</div> : null}
      {error ? <div className="errorBanner">{error}</div> : null}

      <section className="metricGrid">
        <article className="metricCard"><span>생성 환경</span><strong>{health.ready ? "준비됨" : "확인 필요"}</strong><small>{health.webui.model || health.webui.error || "WebUI 상태 확인"}</small></article>
        <article className="metricCard"><span>이미지 워커</span><strong>{health.queue.workers ?? 0}개</strong><small>대기 {health.queue.queued ?? 0} · 실행 {health.queue.started ?? 0}</small></article>
        <article className="metricCard"><span>최근 작업</span><strong>{generations.count}</strong><small>최대 24건 표시</small></article>
        <article className="metricCard"><span>ADetailer</span><strong>{health.webui.adetailer_available ? "사용 가능" : "미감지"}</strong><small>얼굴 보정 기능</small></article>
      </section>

      {!health.ready ? (
        <section className="panel warningPanel">
          <span className="eyebrow">생성 전 확인</span>
          <h2>Stable Diffusion WebUI 또는 image-worker 연결이 필요합니다</h2>
          <p>{health.webui.error || health.queue.error || "WebUI API와 이미지 워커 상태를 확인하세요."}</p>
          <Link className="ghostButton" href="/operations">운영 상태 확인</Link>
        </section>
      ) : null}

      <section className="twoCol imageStudioLayout">
        <article className="panel">
          <div className="panelHead"><div><span className="eyebrow">빠른 시작</span><h2>인물 이미지 생성 설정</h2></div><Link className="ghostButton" href="/growth">성장 허브</Link></div>
          <form className="workflowForm" action={queueImageGeneration}>
            <div className="formGrid">
              <label><span>목적 프리셋</span><select name="preset" defaultValue="실사 인플루언서">{Object.keys(catalog.presets).map((x) => <option key={x}>{x}</option>)}</select></label>
              <label><span>성별</span><select name="gender" defaultValue="여성">{options(catalog, "gender").map((x) => <option key={x}>{x}</option>)}</select></label>
              <label><span>연령대</span><select name="age" defaultValue="20대 후반">{options(catalog, "age").map((x) => <option key={x}>{x}</option>)}</select></label>
              <label><span>체형 프리셋</span><select name="body_profile" defaultValue=""><option value="">자동/기본 체형</option>{profiles.profiles.map((x) => <option key={x}>{x}</option>)}</select></label>
              <label><span>의상</span><select name="outfit" defaultValue="데일리 캐주얼">{options(catalog, "outfit").map((x) => <option key={x}>{x}</option>)}</select></label>
              <label><span>분위기</span><select name="mood" defaultValue="자연스러움">{options(catalog, "mood").map((x) => <option key={x}>{x}</option>)}</select></label>
              <label><span>포즈</span><select name="pose" defaultValue="카메라 바라보기">{options(catalog, "pose").map((x) => <option key={x}>{x}</option>)}</select></label>
              <label><span>구도</span><select name="shot" defaultValue="상반신">{options(catalog, "shot").map((x) => <option key={x}>{x}</option>)}</select></label>
              <label><span>배경</span><select name="background" defaultValue="감성 카페">{options(catalog, "background").map((x) => <option key={x}>{x}</option>)}</select></label>
              <label><span>조명</span><select name="lighting" defaultValue="창가 자연광">{options(catalog, "lighting").map((x) => <option key={x}>{x}</option>)}</select></label>
              <label><span>생성 장수</span><select name="batch_size" defaultValue="1"><option value="1">1장</option><option value="2">2장</option><option value="3">3장</option><option value="4">4장</option></select></label>
              <label><span>시드</span><input name="seed" type="number" defaultValue="-1" /><small>-1은 랜덤</small></label>
            </div>
            <button className="primaryButton" type="submit" disabled={!health.ready}>이미지 생성 큐 등록</button>
          </form>
          <div className="noticeBanner">성인용 상업·라이프스타일 이미지 프리셋을 사용하며, 생성은 image-worker에서 비동기로 처리됩니다.</div>
        </article>

        <article className="panel">
          <span className="eyebrow">체형 프리셋</span>
          <h2>8501 체형 설정 재사용</h2>
          <p className="muted">키·체중·BMI 등은 참고 메타데이터이며 실제 생성 목표 수치가 아닙니다. 프롬프트에는 인상·실루엣·근육·의상 핏 중심 표현만 사용됩니다.</p>
          <div className="profileChipGrid">{profiles.profiles.map((name) => <span className="channelPill" key={name}>{name}</span>)}</div>
          <div className="drawerList compact">{profiles.notes.map((note) => <article key={note}><small>{note}</small></article>)}</div>
        </article>
      </section>

      <section className="panel">
        <div className="panelHead"><div><span className="eyebrow">최근 생성 이력</span><h2>이미지 작업</h2></div><span className="muted">{generations.items.length}건</span></div>
        <div className="generationGrid">
          {generations.items.map((row) => (
            <article className="generationCard" key={row.id}>
              <div className="generationCardHead"><strong>작업 #{row.id}</strong><span className={row.status === "failed" ? "riskPill" : "statePill"}>{koStatus(row.status)}</span></div>
              <small>{String(row.preset || "기본 프리셋")} · {String(row.gender || "")} {String(row.age || "")}</small>
              {row.image_count > 0 ? <div className="generationThumbs">{Array.from({ length: Math.min(row.image_count, 4) }).map((_, index) => <img key={index} src={`/api/image-studio/${row.id}/${index}`} alt={`생성 이미지 ${index + 1}`} />)}</div> : <div className="emptyPreview">이미지 {row.image_count}장 · 처리 상태를 확인하세요.</div>}
              {row.actual_seed !== null && row.actual_seed !== undefined ? <small className="mono">seed {row.actual_seed}</small> : null}
              {row.error ? <small className="dangerText">{row.error}</small> : null}
            </article>
          ))}
          {!generations.items.length ? <p className="muted">아직 생성 작업이 없습니다.</p> : null}
        </div>
      </section>
    </PageShell>
  );
}