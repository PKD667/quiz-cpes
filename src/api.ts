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
// One question per line (NDJSON), handed over as soon as the server has it.
export async function questions(
  req: { topic?: string; course?: string; seen: string[]; n: number; difficulty: string; revisit?: string[] },
  onQuestion: (q: Question) => void,
  signal?: AbortSignal,
) {
  let r: Response
  try {
    r = await fetch("/quiz/questions", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(req), signal })
  } catch (e) {
    if (signal?.aborted) return
    console.warn("questions request failed", e)
    throw new Error("Serveur injoignable.")
  }
  if (!r.ok || !r.body) {
    const data = (await r.json().catch(() => ({}))) as { error?: string }
    throw new Error(data.error ?? `Erreur ${r.status}`)
  }
  const reader = r.body.pipeThrough(new TextDecoderStream()).getReader()
  let buf = ""
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    const lines = (buf + value).split("\n")
    buf = lines.pop() ?? ""
    for (const line of lines) {
      const msg = JSON.parse(line) as { question?: Question; error?: string }
      if (msg.error) throw new Error(msg.error)
      if (msg.question) onQuestion(msg.question)
    }
  }
}

const post = <T,>(path: string, body: unknown) =>
  call<T>(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })

export type Grade = { ok: boolean; close: boolean; score: number | null; method: "sens" | "texte"; expected: string[] }
// Free-text answers are judged by the server (meaning first, text match as the fallback).
export const grade = (topic: string, id: string, answer: string) => post<Grade>("/quiz/grade", { topic, id, answer })

// A short paragraph on what to study, written from the questions that were missed.
export const verdict = (items: { topic: string; id: string; ok: boolean }[]) =>
  post<{ text: string }>("/quiz/verdict", { items }).then((d) => d.text)

// A series with free-text questions is starting: the grader's model unloads when idle, so wake it now (best effort).
export const warm = () => { void fetch("/quiz/warm", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }).catch(() => undefined) }
