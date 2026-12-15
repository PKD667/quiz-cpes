import type { Question } from "./types"

// Spaced repetition (Leitner), kept in the browser: no accounts.
// Wrong answer -> box 1, due now. Right -> next box, due after BOX_DAYS[box].
export type Card = {
  q: Question; topic: string; box: number; due: number; seen: number; right: number
  prev?: { box: number; due: number; seen: number; right: number } // state before the last answer, for amend()
}
const KEY = "quiz-cpes/v1"
const DAY = 86_400_000
const BOX_DAYS = [0, 0, 1, 3, 7, 21]
const MASTERED_BOX = 4

type State = Record<string, Card>

function load(): State {
  try {
    return JSON.parse(localStorage.getItem(KEY) ?? "{}") as State
  } catch {
    console.warn("progress in localStorage is unreadable, starting empty")
    return {}
  }
}
export let saveFailed = false
const save = (s: State) => {
  try {
    localStorage.setItem(KEY, JSON.stringify(s))
    saveFailed = false
  } catch (e) {
    saveFailed = true // quota or private mode: the session still works, progress is not kept
    console.warn("progress could not be saved", e)
  }
}

export function record(q: Question, topic: string, correct: boolean, now = Date.now()) {
  const s = load()
  const c = s[q.id] ?? { q, topic, box: 1, due: now, seen: 0, right: 0 }
  c.prev = { box: c.box, due: c.due, seen: c.seen, right: c.right }
  c.q = q
  c.seen += 1
  if (correct) {
    c.right += 1
    c.box = Math.min(c.box + 1, 5)
  } else c.box = 1
  c.due = now + BOX_DAYS[c.box] * DAY
  s[q.id] = c
  save(s)
}

// The student says "I was right" after a wrong verdict: replace that answer, do not add a second one.
export function amend(q: Question, topic: string, now = Date.now()) {
  const s = load()
  const c = s[q.id]
  if (c?.prev) {
    c.box = c.prev.box; c.due = c.prev.due; c.seen = c.prev.seen; c.right = c.prev.right
    save(s)
  }
  record(q, topic, true, now)
}

export const cards = () => Object.values(load())
export const seenIds = (topic: string) => cards().filter((c) => c.topic === topic).map((c) => c.q.id)
export const seenIdsOf = (topics: string[]) => cards().filter((c) => topics.includes(c.topic)).map((c) => c.q.id).slice(-4000)
export const missedIdsOf = (topics: string[]) => cards().filter((c) => topics.includes(c.topic) && c.box === 1 && c.seen > 0).map((c) => c.q.id).slice(0, 10)
// Saved cards are replayed only if they passed the server's current checks (its PROMPT_VERSION).
const CHECKS = "8"
export const due = (now = Date.now()) => cards().filter((c) => c.q.checked === CHECKS && c.due <= now).sort((a, b) => a.due - b.due)
// Questions of this fiche the student last got wrong: the server brings their notions back under another angle.
export const missedIds = (topic: string) => cards().filter((c) => c.topic === topic && c.box === 1 && c.seen > 0).map((c) => c.q.id).slice(0, 10)
export const topicStats = (topic: string) => {
  const cs = cards().filter((c) => c.topic === topic)
  return { seen: cs.length, mastered: cs.filter((c) => c.box >= MASTERED_BOX).length }
}
export const totals = () => {
  const cs = cards()
  return { seen: cs.length, mastered: cs.filter((c) => c.box >= MASTERED_BOX).length, due: due().length }
}
export const reset = () => localStorage.removeItem(KEY)

// Where the student left off: the home page offers to resume it.
const LAST = "quiz-cpes/last"
export const setLast = (topic: string, title: string) => localStorage.setItem(LAST, JSON.stringify({ topic, title }))
export const getLast = (): { topic: string; title: string } | null => {
  try {
    const v = JSON.parse(localStorage.getItem(LAST) ?? "null") as { topic?: unknown; title?: unknown } | null
    return v && typeof v.topic === "string" && typeof v.title === "string" ? { topic: v.topic, title: v.title } : null
  } catch {
    return null
  }
}

// What the student asks for: how many questions per series, and how hard.
export type Level = "facile" | "moyen" | "difficile"
export type Prefs = { n: number; level: Level }
const PREFS = "quiz-cpes/prefs"
export const getPrefs = (): Prefs => {
  try {
    const v = JSON.parse(localStorage.getItem(PREFS) ?? "{}") as Partial<Prefs>
    return {
      n: [3, 5, 8].includes(v.n as number) ? (v.n as number) : 5,
      level: v.level === "facile" || v.level === "difficile" ? v.level : "moyen",
    }
  } catch {
    return { n: 5, level: "moyen" }
  }
}
export const setPrefs = (p: Prefs) => {
  try {
    localStorage.setItem(PREFS, JSON.stringify(p))
  } catch (e) {
    console.warn("preferences could not be saved", e)
  }
}
