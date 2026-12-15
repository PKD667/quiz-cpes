import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import * as api from "./api"
import { amend, due, getPrefs, missedIds, missedIdsOf, record, seenIds, seenIdsOf, setLast } from "./store"
import { Figure, Rich } from "./rich"
import type { Question } from "./types"

const ANGLE_LABEL: Record<NonNullable<Question["angle"]>, string> = {
  def: "Définir", why: "Comprendre", app: "Appliquer", dis: "Distinguer", lim: "Limites", int: "Interpréter",
}

const norm = (s: string) =>
  s.toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/[^\p{L}\p{N}\s]/gu, " ").replace(/\s+/g, " ").trim()

// Short answers: right when it equals an accepted form, or contains one as whole words.
function inputRight(q: Question, answer: string) {
  const a = ` ${norm(answer)} `
  return (q.accept ?? []).some((x) => a.includes(` ${norm(x)} `))
}

type Verdict = { ok: boolean; missed: number; wrong: number; close?: boolean; by?: "sens" | "texte"; unavailable?: boolean }

function judge(q: Question, picked: number[], text: string): Verdict {
  if (q.type === "input") return { ok: inputRight(q, text), missed: 0, wrong: 0 }
  const c = q.correct ?? []
  const missed = c.filter((i) => !picked.includes(i)).length
  const wrong = picked.filter((i) => !c.includes(i)).length
  return { ok: missed === 0 && wrong === 0, missed, wrong }
}

function feedback(q: Question, v: Verdict) {
  if (v.ok) return "Réponse correcte"
  if (v.unavailable) return "Correction automatique indisponible"
  if (q.type === "input" && v.close) return "Réponse partielle"
  if (q.type === "multiple" && v.wrong === 0) return v.missed === 1 ? "1 réponse correcte manquante" : `${v.missed} réponses correctes manquantes`
  if (q.type === "multiple" && v.missed + v.wrong === 1) return "1 proposition à revoir"
  return "Réponse incorrecte"
}

type Props = { mode: { topic: string; title: string } | { course: string; title: string } | "review"; onExit: () => void; onFiche: (id: string) => void }
type Answered = { q: Question; ok: boolean }

export function Session({ mode, onExit, onFiche }: Props) {
  const topic = mode !== "review" && "topic" in mode ? mode.topic : null
  const course = mode !== "review" && "course" in mode ? mode.course : null
  const [queue, setQueue] = useState<Question[]>([])
  const [i, setI] = useState(0)
  const [picked, setPicked] = useState<number[]>([])
  const [text, setText] = useState("")
  const [verdict, setVerdict] = useState<null | Verdict>(null)
  const [log, setLog] = useState<Answered[]>([])
  const [loading, setLoading] = useState(true)
  const [more, setMore] = useState(false) // further questions are still being written
  const [planned, setPlanned] = useState(0)
  const stream = useRef<AbortController | null>(null)
  const [error, setError] = useState("")
  const [batchEnd, setBatchEnd] = useState(false)
  const [checking, setChecking] = useState(false)
  const [bilan, setBilan] = useState<"loading" | "failed" | string>("loading")
  const inputRef = useRef<HTMLInputElement>(null)
  const promptRef = useRef<HTMLHeadingElement>(null)
  const resultRef = useRef<HTMLDivElement>(null)
  const topicOf = useRef<Record<string, string>>({})

  const load = useCallback(async () => {
    stream.current?.abort()
    const ctl = (stream.current = new AbortController())
    setLoading(true); setError(""); setBatchEnd(false); setMore(false)
    setQueue([]); setI(0); setPicked([]); setText(""); setVerdict(null); setLog([])
    let got = 0
    try {
      if (topic) {
        const { n, level } = getPrefs()
        setPlanned(n); setMore(true)
        await api.questions({ topic, seen: seenIds(topic), n, difficulty: level, revisit: missedIds(topic) }, (q) => {
          if (ctl.signal.aborted) return
          got += 1
          topicOf.current[q.id] = topic
          if (q.type === "input" && got === 1) api.warm()
          setQueue((old) => [...old, q])
          setLoading(false) // the first one is enough to start
        }, ctl.signal)
      } else if (course) {
        // a whole class: the server draws from the questions it already holds, one fiche after another
        const { n, level } = getPrefs()
        setPlanned(n); setMore(true)
        const ids = ((await api.topics()).find((c) => c.id === course)?.topics ?? []).map((x) => x.id)
        await api.questions({ course, seen: seenIdsOf(ids), n, difficulty: level, revisit: missedIdsOf(ids) }, (q) => {
          if (ctl.signal.aborted) return
          got += 1
          topicOf.current[q.id] = q.topic ?? ""
          if (q.type === "input" && got === 1) api.warm()
          setQueue((old) => [...old, q])
          setLoading(false)
        }, ctl.signal)
      } else {
        const cs = due().slice(0, 15)
        cs.forEach((c) => (topicOf.current[c.q.id] = c.topic))
        if (!cs.length) throw new Error("Aucune révision prévue.")
        setQueue(cs.map((c) => c.q))
        if (cs.some((c) => c.q.type === "input")) api.warm()
      }
    } catch (e) {
      // with questions already on screen a late failure only ends the series earlier
      if (!ctl.signal.aborted && !got) setError((e as Error).message)
      else console.warn("the series stopped early", e)
    } finally {
      if (!ctl.signal.aborted) { setLoading(false); setMore(false) }
    }
  }, [topic, course])

  useEffect(() => { void load(); return () => stream.current?.abort() }, [load])
  // the student answered everything that had arrived, and nothing else is coming: show the score
  useEffect(() => { if (!more && !loading && queue.length > 0 && i >= queue.length) setBatchEnd(true) }, [more, loading, queue.length, i])
  useEffect(() => { if (mode !== "review" && "topic" in mode) setLast(mode.topic, mode.title) }, [mode])

  const q = queue[i] as Question | undefined
  const multi = q?.type === "multiple"
  const canCheck = q ? (q.type === "input" ? text.trim().length > 0 : picked.length > 0) && !checking : false
  const correctSet = useMemo(() => new Set(q?.correct ?? []), [q])

  const check = useCallback(async () => {
    if (!q || verdict !== null || !canCheck) return
    let v: Verdict
    if (q.type === "input") {
      setChecking(true)
      try {
        const g = await api.grade(topicOf.current[q.id] ?? "", q.id, text)
        v = { ok: g.ok, close: g.close, by: g.method, missed: 0, wrong: 0 }
      } catch {
        const normalize = (s: string) => s.normalize('NFC').trim().toLowerCase().replace(/\s+/gu, ' ')
        const ok = (q.accept ?? []).some((a) => normalize(a) === normalize(text))
        v = { ok, missed: 0, wrong: 0, unavailable: !ok }
      } finally {
        setChecking(false)
      }
    } else v = judge(q, picked, text)
    setVerdict(v)
    setLog((l) => [...l, { q, ok: v.ok }])
    record(q, topicOf.current[q.id] ?? "", v.ok)
  }, [q, verdict, canCheck, picked, text])

  // End of a series: ask for the short "what to study" paragraph, keep a plain one if the model is unavailable.
  useEffect(() => {
    if (!batchEnd || !log.length) return
    let live = true
    setBilan("loading")
    api.verdict(log.map((a) => ({ topic: topicOf.current[a.q.id] ?? "", id: a.q.id, ok: a.ok })))
      .then((t) => live && setBilan(t))
      .catch(() => live && setBilan("failed"))
    return () => { live = false }
  }, [batchEnd, log])

  const overrideRight = () => {
    if (!q || !verdict || verdict.ok) return
    setVerdict({ ok: true, missed: 0, wrong: 0 })
    setLog((l) => l.map((a, k) => (k === l.length - 1 ? { ...a, ok: true } : a)))
    amend(q, topicOf.current[q.id] ?? "")
  }

  const next = useCallback(() => {
    if (i + 1 < queue.length || more) { setI(i + 1); setPicked([]); setText(""); setVerdict(null) }
    else setBatchEnd(true)
  }, [i, queue.length, more])

  const toggle = useCallback((k: number) => {
    if (verdict !== null || !q) return
    setPicked((p) => (q.type === "single" ? [k] : p.includes(k) ? p.filter((x) => x !== k) : [...p, k]))
  }, [verdict, q])

  // Focus follows the flow: new question -> its prompt, answer checked -> the result.
  useEffect(() => {
    if (!loading && q && verdict === null) (q.type === "input" ? inputRef : promptRef).current?.focus()
  }, [q, loading, verdict])
  useEffect(() => { if (verdict) { resultRef.current?.focus(); resultRef.current?.scrollIntoView({ block: "nearest", behavior: "smooth" }) } }, [verdict])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.repeat || e.ctrlKey || e.metaKey || e.altKey) return
      const el = e.target as HTMLElement
      const typingInQuiz = el === inputRef.current
      if (e.key === "Enter") {
        // a focused button/link keeps its own Enter; the global shortcut is for the rest of the page
        if (!typingInQuiz && el.closest("button, a, summary, input, textarea")) return
        if (batchEnd || loading || error) return
        e.preventDefault()
        if (verdict === null) void check(); else next()
      } else if (!typingInQuiz && !el.closest("input, textarea") && /^[1-6]$/.test(e.key) && q?.options) {
        if (+e.key <= q.options.length) toggle(+e.key - 1)
      } else if (e.key === "Escape" && !el.closest("input, textarea")) onExit()
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [check, next, toggle, verdict, batchEnd, loading, error, q, onExit])

  const title = mode === "review" ? "Révision du jour" : mode.title
  const right = log.filter((a) => a.ok).length
  const total = more ? Math.max(planned, queue.length) : queue.length

  return (
    <section className="session">
      <header className="session-head">
        <button className="ghost" onClick={onExit}>← Sujets</button>
        <h2>{title}</h2>
      </header>

      {loading && (
        <div className="loading" role="status">
          <div className="spinner" />
          <p>{topic ? "Génération des questions…" : course ? "Tirage des questions…" : "Chargement…"}</p>
        </div>
      )}

      {!loading && error && (
        <div className="error" role="alert">
          <p>{error}</p>
          <div className="row">
            {(topic || course) && <button onClick={() => void load()}>Réessayer</button>}
            <button className="ghost" onClick={onExit}>Retour aux sujets</button>
          </div>
        </div>
      )}

      {!loading && !error && batchEnd && (
        <div className="done">
          <h3>Résultat</h3>
          <p className="big">{right} / {log.length}</p>
          <div className="bilan" aria-live="polite">
            <h4>Bilan</h4>
            {bilan === "loading" && <p className="muted">Synthèse en cours…</p>}
            {bilan === "failed" && <p>Synthèse indisponible.</p>}
            {bilan !== "loading" && bilan !== "failed" && <p>{bilan}</p>}
          </div>
          {log.some((a) => !a.ok) && (
            <div className="missed">
              <h4>À revoir</h4>
              <ul>{log.filter((a) => !a.ok).map((a) => <li key={a.q.id}><Rich text={a.q.prompt} /></li>)}</ul>
            </div>
          )}
          <div className="row">
            {(topic || course) && <button className="primary" onClick={() => void load()}>{getPrefs().n} nouvelles questions</button>}
            {topic && <button onClick={() => onFiche(topic)}>Relire la fiche</button>}
            <button className="ghost" onClick={onExit}>Retour aux sujets</button>
          </div>
        </div>
      )}

      {!loading && !error && !batchEnd && !q && more && (
        <div className="loading" role="status"><div className="spinner" /><p>Génération de la question suivante…</p></div>
      )}

      {!loading && !error && !batchEnd && q && (
        <article className="card">
          <div className="progress" role="progressbar" aria-valuemin={1} aria-valuemax={total} aria-valuenow={i + 1}
            aria-label={`Question ${i + 1} sur ${total}`}>
            <div className="bar"><span style={{ width: `${((i + (verdict ? 1 : 0)) / total) * 100}%` }} /></div>
            <span className="count">Question {i + 1} sur {total}{log.length > 0 && <> · {right} bonne{right > 1 ? "s" : ""} réponse{right > 1 ? "s" : ""}</>}</span>
          </div>
          {q.type !== "single" && <p className="hint">{multi ? "Plusieurs réponses possibles" : "Réponse courte"}</p>}
          {q.context && q.context.length > 0 && (
            <blockquote className="material" aria-label="Document">
              <span className="from">Document</span>
              {q.context.map((x, k) => <p key={k}><Rich text={x} /></p>)}
            </blockquote>
          )}
          {(q.angle || q.fiche) && <p className="angle">{[q.angle ? ANGLE_LABEL[q.angle] : "", q.notion ?? "", q.fiche ?? ""].filter(Boolean).join(" · ")}</p>}
          <h3 className="prompt" id="prompt" tabIndex={-1} ref={promptRef}><Rich text={q.prompt} /></h3>
          {q.figure && <Figure svg={q.figure} />}

          {q.options && (
            <div className="options" role="group" aria-labelledby="prompt">
              {q.options.map((o, k) => {
                const sel = picked.includes(k)
                const good = verdict !== null && correctSet.has(k)
                const bad = verdict !== null && sel && !correctSet.has(k)
                const cls = ["option", multi ? "multi" : "single", sel && "sel", good && "good", bad && "bad", verdict !== null && "locked"].filter(Boolean).join(" ")
                return (
                  <button key={k} className={cls} onClick={() => toggle(k)} aria-pressed={sel} aria-disabled={verdict !== null}>
                    <span className="mark" aria-hidden="true">{good ? "✓" : bad ? "✗" : sel ? (multi ? "✓" : "●") : ""}</span>
                    <span className="label"><Rich text={o} /></span>
                    <kbd aria-hidden="true">{k + 1}</kbd>
                    {verdict !== null && <span className="sr-only">{good ? (sel ? "Réponse correcte sélectionnée." : "Réponse correcte non sélectionnée.") : bad ? "Réponse incorrecte sélectionnée." : ""}</span>}
                  </button>
                )
              })}
            </div>
          )}

          {q.type === "input" && (
            <input ref={inputRef} className="text-input" value={text} onChange={(e) => setText(e.target.value)}
              placeholder="Réponse" aria-label="Réponse" readOnly={verdict !== null} autoComplete="off" />
          )}

          {verdict === null ? (
            <div className="row">
              <button className="primary" onClick={() => void check()} disabled={!canCheck}>{checking ? "Correction…" : "Valider"}</button>
            </div>
          ) : (
            <div className={`result ${verdict.ok ? "ok" : "ko"}`} ref={resultRef} tabIndex={-1} role="status">
              <strong>{feedback(q, verdict)}</strong>
              {q.type === "input" && !verdict.ok && <p>Réponse attendue : <b><Rich text={(q.accept ?? []).join(" / ")} /></b></p>}
              {q.type === "input" && verdict.by === "sens" && <p className="hint">Correction par comparaison du sens.</p>}
              <p className="expl"><Rich text={q.explanation} /></p>
              <blockquote className="evidence">
                <span className="from">Extrait de la fiche</span>
                « <Rich text={q.evidence.quote} /> »
                <footer>
                  {q.evidence.page != null && <>p.{q.evidence.page}{" · "}</>}
                  {topicOf.current[q.id] && <button className="link" onClick={() => onFiche(topicOf.current[q.id])}>relire la fiche</button>}
                </footer>
              </blockquote>
              <div className="row">
                <button className="primary" onClick={next}>{i + 1 < queue.length || more ? "Question suivante" : "Voir le résultat"}</button>
                {q.type === "input" && !verdict.ok && <button onClick={overrideRight}>Marquer comme correcte</button>}
              </div>
            </div>
          )}
          <p className="keys" aria-hidden="true"><kbd>1</kbd>–<kbd>6</kbd> Sélection · <kbd>↵</kbd> Validation · <kbd>Échap</kbd> Retour</p>
        </article>
      )}
    </section>
  )
}
