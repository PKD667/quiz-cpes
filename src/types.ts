export type QType = "single" | "multiple" | "input"

export type Question = {
  id: string
  type: QType
  prompt: string
  options?: string[]
  correct?: number[]
  accept?: string[]
  explanation: string
  evidence: { quote: string; page: number | null }
  context?: string[]
  figure?: string
  checked?: string
  notion?: string
  fiche?: string                  // its title
  topic?: string                  // the fiche a question comes from (set by the server for a whole-course series)
  angle?: "def" | "why" | "app" | "dis" | "lim" | "int"   // how the notion is questioned; absent on old recall questions
}

export type TopicInfo = {
  id: string
  title: string
  concepts: string[]
  pages: [number, number]
  tokens: number
  questions: number
  doc: string
}

export type Course = { id: string; title: string; topics: TopicInfo[] }

export type Fiche = { id: string; title: string; source: string; pages: [number, number]; concepts: string[]; body: string }
