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
