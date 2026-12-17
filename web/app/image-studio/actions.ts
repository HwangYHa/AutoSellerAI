"use server";

import { redirect } from "next/navigation";
import { sellerV3Write, type ImageGeneration } from "@/lib/api";

export async function queueImageGeneration(formData: FormData) {
  const body = {
    preset: String(formData.get("preset") ?? "실사 인플루언서"),
    gender: String(formData.get("gender") ?? "여성"),
    age: String(formData.get("age") ?? "20대 후반"),
    body_profile: String(formData.get("body_profile") ?? ""),
    outfit: String(formData.get("outfit") ?? "데일리 캐주얼"),
    mood: String(formData.get("mood") ?? "자연스러움"),
    pose: String(formData.get("pose") ?? "카메라 바라보기"),
    shot: String(formData.get("shot") ?? "상반신"),
    background: String(formData.get("background") ?? "감성 카페"),
    lighting: String(formData.get("lighting") ?? "창가 자연광"),
    batch_size: Math.max(1, Math.min(4, Number(formData.get("batch_size") ?? 1))),
    seed: Number(formData.get("seed") ?? -1),
  };
  let notice = "";
  let error = "";
  try {
    const result = await sellerV3Write<{ accepted: boolean; generation: ImageGeneration }>("/image-studio/generations", body);
    notice = `이미지 생성 작업 #${result.generation.id}을 큐에 등록했습니다.`;
  } catch (exc) {
    error = exc instanceof Error ? exc.message : "이미지 생성 작업 등록 실패";
  }
  const query = new URLSearchParams();
  if (notice) query.set("notice", notice);
  if (error) query.set("error", error);
  redirect(`/image-studio?${query.toString()}`);
}