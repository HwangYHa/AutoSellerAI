"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { OperatorIcon, type OperatorIconName } from "@/components/operator-icons";

const destinations: Array<{href:string;label:string;icon:OperatorIconName}> = [
  {href:"/",label:"홈",icon:"home"},
  {href:"/orders",label:"주문 관리",icon:"orders"},
  {href:"/fulfillment",label:"발주·배송",icon:"inventory"},
  {href:"/products",label:"상품 관리",icon:"products"},
  {href:"/sku-matching",label:"SKU 매칭",icon:"link"},
  {href:"/products/mapping",label:"공급처 매핑",icon:"link"},
  {href:"/inventory",label:"재고 관리",icon:"inventory"},
  {href:"/settlement",label:"정산 관리",icon:"settlement"},
  {href:"/quick-collect",label:"퀵수집",icon:"sync"},
  {href:"/operations",label:"작업 관리",icon:"tasks"},
  {href:"/automation",label:"스케줄러",icon:"calendar"},
  {href:"/settings/integrations",label:"API 연결 설정",icon:"link"},
  {href:"/settings",label:"환경설정",icon:"settings"},
  {href:"/help",label:"사용자 매뉴얼",icon:"help"},
  {href:"/mobile",label:"모바일 운영",icon:"mobile"},
];
type Tab={href:string;label:string};
const memoryKey="mercantos-workbench-tabs-v1";
function getLabel(pathname:string){
  const item=[...destinations].sort((a,b)=>b.href.length-a.href.length)
    .find(x=>x.href==="/"?pathname==="/":pathname===x.href||pathname.startsWith(x.href+"/"));
  if(item)return item.label;
  return pathname.split("/").filter(Boolean).slice(-1)[0]?.replaceAll("-"," ")||"홈";
}
function isSafeTab(tab:unknown):tab is Tab {
  if(!tab||typeof tab!=="object")return false;
  const t=tab as Partial<Tab>;
  return typeof t.href==="string"&&t.href.startsWith("/")&&!t.href.startsWith("//")&&
    !/[?#]/.test(t.href)&&t.href.length<=120&&typeof t.label==="string"&&t.label.length<=40;
}
export function TopWorkbenchBar(){
  const pathname=usePathname();
  const router=useRouter();
  const [tabs,setTabs]=useState<Tab[]>([{href:"/",label:"홈"}]);
  const [target,setTarget]=useState("products");
  const [keyword,setKeyword]=useState("");
  const [showQuick,setShowQuick]=useState(false);
  useEffect(()=>{
    let restored:Tab[]=[];
    try {const parsed:unknown=JSON.parse(sessionStorage.getItem(memoryKey)||"[]");
      if(Array.isArray(parsed))restored=parsed.filter(isSafeTab).slice(-7);}catch{}
    const current={href:pathname,label:getLabel(pathname)};
    const next=[{href:"/",label:"홈"},...restored.filter(x=>x.href!=="/"&&x.href!==pathname),...(pathname!=="/"?[current]:[])].slice(-8);
    setTabs(next);
    try{sessionStorage.setItem(memoryKey,JSON.stringify(next));}catch{}
  },[pathname]);
  function closeTab(href:string){
    if(href==="/")return;
    const next=tabs.filter(tab=>tab.href!==href);
    setTabs(next);
    try{sessionStorage.setItem(memoryKey,JSON.stringify(next));}catch{}
    if(pathname===href)router.push(next[next.length-1]?.href??"/");
  }
  function search(event:FormEvent<HTMLFormElement>){
    event.preventDefault();
    const q=keyword.trim();
    if(!q)return;
    const path=target==="orders"?"/orders":target==="settlement"?"/settlement":"/products";
    router.push(path+"?keyword="+encodeURIComponent(q));
  }
  return <header className="topWorkbenchBar operatorTop">
    <div className="topBrandRow operatorTopBar">
      <Link className="sellerCenterBadge" href="/"><span className="operatorBadgeMark">M</span> MercantOS <b>판매자센터</b></Link>
      <div className="operatorTopLinks">
        <Link href="/operations"><OperatorIcon name="tasks" size={15}/> 작업</Link>
        <Link href="/quick-collect"><OperatorIcon name="sync" size={15}/> 수집</Link>
        <Link href="/sku-matching"><OperatorIcon name="link" size={15}/> SKU 매칭</Link>
      </div>
      <span className="topAnnouncement">MercantOS · AI Commerce Operations</span>
      <div className="topUtilities">
        <Link href="/automation" title="스케줄러" aria-label="스케줄러"><OperatorIcon name="calendar" size={17}/></Link>
        <Link href="/operations" title="작업 알림" aria-label="작업 알림"><OperatorIcon name="bell" size={17}/></Link>
        <Link href="/help" title="사용 가이드" aria-label="사용 가이드"><OperatorIcon name="help" size={17}/></Link>
        <Link href="/account" title="내 계정" aria-label="내 계정"><OperatorIcon name="user" size={17}/></Link>
      </div>
    </div>
    <div className="workbenchTabRow operatorTabToolbar">
      <nav className="workspaceTabs" aria-label="열린 업무 화면">
        {tabs.map(tab=><div className={pathname===tab.href?"operatorTabShell operatorTabShellActive":"operatorTabShell"} key={tab.href}>
          <Link className="workspaceTab" href={tab.href} title={tab.label}>
            <OperatorIcon name={destinations.find(d=>d.href===tab.href)?.icon??"tasks"} size={13}/>
            <span>{tab.label}</span>
          </Link>
          {tab.href!=="/"?<button type="button" className="operatorTabClose" aria-label={tab.label+" 탭 닫기"}
            onClick={()=>closeTab(tab.href)}><OperatorIcon name="close" size={12}/></button>:null}
        </div>)}
      </nav>
      <form className="globalWorkbenchSearch" onSubmit={search}>
        <select value={target} onChange={event=>setTarget(event.target.value)} aria-label="검색할 자료">
          <option value="products">상품</option><option value="orders">주문</option><option value="settlement">정산</option>
        </select>
        <input value={keyword} onChange={event=>setKeyword(event.target.value)} placeholder="상품명·SKU·주문번호 통합 검색" aria-label="검색어"/>
        <button aria-label="검색" type="submit"><OperatorIcon name="search" size={17}/></button>
      </form>
      <div className="quickActionBar quickPopover">
        <details className="quickPopover operatorRegisterPopover">
          <summary className="quickButton quickRegister"><OperatorIcon name="plus" size={15}/> 퀵등록</summary>
          <div className="quickPopoverPanel operatorRegisterPanel">
            <strong>빠른 상품 등록</strong>
            <p>공급처 상품을 조회하고 기존 통합 상품 원장에 연결한 후 채널 등록을 준비합니다.</p>
            <Link href="/sourcing">① 공급처 상품 소싱</Link>
            <Link href="/products">② 통합 상품 관리</Link>
            <Link href="/sku-matching">③ SKU·옵션 매칭</Link>
            <Link href="/settings/integrations">④ 쇼핑몰 API 계정 관리</Link>
            <small>판매채널 실제 등록은 기존 승인 절차를 따릅니다.</small>
          </div>
        </details>
        <Link href="/quick-collect" className="quickButton quickCollect"><OperatorIcon name="sync" size={15}/> 퀵수집</Link>
        <button type="button" className="quickSettings" onClick={()=>setShowQuick(!showQuick)}
          aria-expanded={showQuick} aria-controls="operator-quick-links" title="업무 바로가기" aria-label="업무 바로가기">
          <OperatorIcon name="menu" size={17}/>
        </button>
      </div>
      {showQuick?<nav id="operator-quick-links" className="operatorQuickMenu" aria-label="빠른 메뉴">
        {destinations.filter(d=>["/orders","/products","/inventory","/settlement","/operations",
          "/sku-matching","/settings/integrations","/help"].includes(d.href)).map(d=>
          <Link onClick={()=>setShowQuick(false)} href={d.href} key={d.href}>
            <OperatorIcon name={d.icon} size={15}/>{d.label}</Link>)}
      </nav>:null}
    </div>
  </header>;
}
