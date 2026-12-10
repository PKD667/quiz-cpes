import type { Course, Fiche, Question } from "./types"

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let r: Response
  try {
    r = await fetch(path, init)
  } catch {
    throw new Error("Serveur injoignable.")
  }
  const data = await r.json().catch(() => ({}))
  if (!r.ok) throw new Error((data as { error?: string }).error ?? `Erreur ${r.status}`)
  return data as T
}

export const topics = () => call<{ courses: Course[] }>("/quiz/topics").then((d) => d.courses)
export const fiche = (id: string) => call<Fiche>(`/quiz/topics/${encodeURIComponent(id)}`)
export const questions = (topic: string, seen: string[], n = 5) =>
  call<{ questions: Question[]; pool: number }>("/quiz/questions", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ topic, n, seen }),
  }).then((d) => d.questions)

const post = <T,>(path: string, body: unknown) =>
  call<T>(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })

export type Grade = { ok: boolean; close: boolean; score: number | null; method: "sens" | "texte"; expected: string[] }
// Free-text answers are judged by the server (meaning first, text match as the fallback).
export const grade = (topic: string, id: string, answer: string) => post<Grade>("/quiz/grade", { topic, id, answer })

// A short paragraph on what to study, written from the questions that were missed.
export const verdict = (items: { topic: string; id: string; ok: boolean }[]) =>
  post<{ text: string }>("/quiz/verdict", { items }).then((d) => d.text)
