import { Component, useEffect, useMemo, useState, type ReactNode } from "react"
import * as api from "./api"
import { Session } from "./Session"
import { Doc } from "./rich"
import { getLast, saveFailed, topicStats, totals, getPrefs, setPrefs, type Prefs } from "./store"
import type { Course, Fiche, TopicInfo } from "./types"

type View = { k: "home" } | { k: "quiz"; topic: string; title: string } | { k: "review" } | { k: "fiche"; id: string }

const PALETTE = ["#2f5d8a", "#1f7a45", "#9a5b13", "#7a3b8f", "#a23b3b", "#2b7a7a"]
// A colored initial instead of an emoji: renders on every device, no font needed.
const hue = (title: string) => PALETTE[[...title].reduce((a, c) => a + c.charCodeAt(0), 0) % PALETTE.length]

class Boundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() { return { failed: true } }
  componentDidCatch(e: unknown) { console.error("render failed", e) }
  render() {
    return this.state.failed ? (
      <div className="error" role="alert">
        <p>Quelque chose s'est mal passé à l'affichage de cette page.</p>
        <button onClick={() => { location.hash = "#/"; this.setState({ failed: false }) }}>Retour à l'accueil</button>
      </div>
    ) : this.props.children
  }
}

function TopicRow({ x, go }: { x: TopicInfo; go: (v: View) => void }) {
  const s = topicStats(x.id)
  const known = Math.max(x.questions, s.seen)
  return (
    <li className="topic">
      <div className="info">
        <h4>{x.title}</h4>
        {x.concepts.length > 0 && <p className="chips">{x.concepts.slice(0, 4).map((k) => <span key={k}>{k}</span>)}</p>}
        <p className="sub">
          {s.seen === 0 ? <span className="badge">Nouveau</span> : <>{s.mastered} maîtrisée{s.mastered > 1 ? "s" : ""} sur {s.seen} vue{s.seen > 1 ? "s" : ""}</>}
          {known > 0 && s.seen > 0 && <span className="meter" aria-hidden="true"><i style={{ width: `${Math.min(100, (s.mastered / Math.max(known, 1)) * 100)}%` }} /></span>}
        </p>
      </div>
      <div className="actions">
        <button className="primary" onClick={() => go({ k: "quiz", topic: x.id, title: x.title })}>{s.seen === 0 ? "Commencer" : "Continuer"}</button>
        <button onClick={() => go({ k: "fiche", id: x.id })}>Fiche</button>
      </div>
    </li>
  )
}

function Home({ go }: { go: (v: View) => void }) {
  const [courses, setCourses] = useState<Course[] | null>(null)
  const [error, setError] = useState("")
  const [q, setQ] = useState("")
  const [prefs, setState] = useState<Prefs>(getPrefs)
  const update = (p: Prefs) => { setState(p); setPrefs(p) }
  useEffect(() => { api.topics().then(setCourses).catch((e: Error) => setError(e.message)) }, [])
  const t = totals()
  const last = getLast()
  const shown = useMemo(() => {
    const needle = q.trim().toLowerCase()
    return (courses ?? []).map((c) => ({
      ...c,
      topics: c.topics.filter((x) => !needle || `${x.title} ${x.concepts.join(" ")} ${c.title}`.toLowerCase().includes(needle)),
    })).filter((c) => c.topics.length)
  }, [courses, q])

  return (
    <>
      <section className="hero">
        <h1>Prêt à réviser ?</h1>
        <p>Choisis un sujet : les questions sont écrites à partir de tes cours, et chaque réponse te montre la phrase du cours qui la justifie.</p>
      </section>

      {saveFailed && <div className="notice" role="alert">Ta progression ne peut pas être enregistrée dans ce navigateur (navigation privée ou stockage plein).</div>}

      {(t.due > 0 || last) && (
        <section className="next" aria-label="Pour continuer">
          {t.due > 0 && (
            <button className="primary big" onClick={() => go({ k: "review" })}>
              Réviser {t.due} question{t.due > 1 ? "s" : ""} <small>prévue{t.due > 1 ? "s" : ""} aujourd'hui</small>
            </button>
          )}
          {last && <button className="big" onClick={() => go({ k: "quiz", topic: last.topic, title: last.title })}>Reprendre : {last.title}</button>}
        </section>
      )}

      {t.seen > 0 && (
        <p className="stats" aria-label="Progression">
          <span><b>{t.seen}</b> questions vues</span><span><b>{t.mastered}</b> maîtrisées</span>
        </p>
      )}

      <fieldset className="prefs">
        <legend>Tes questions</legend>
        <label>Niveau{" "}
          <select value={prefs.level} onChange={(e) => update({ ...prefs, level: e.target.value as Prefs["level"] })}>
            <option value="facile">Facile : définitions</option>
            <option value="moyen">Moyen : comprendre et appliquer</option>
            <option value="difficile">Difficile : relier et raisonner</option>
          </select>
        </label>
        <label>Par série{" "}
          <select value={prefs.n} onChange={(e) => update({ ...prefs, n: Number(e.target.value) })}>
            <option value={3}>3 questions</option>
            <option value={5}>5 questions</option>
            <option value={8}>8 questions</option>
          </select>
        </label>
      </fieldset>

      <input className="search" type="search" placeholder="Chercher un sujet ou une notion…" value={q}
        onChange={(e) => setQ(e.target.value)} aria-label="Chercher un sujet ou une notion" />
      {error && <div className="error" role="alert"><p>{error}</p><button onClick={() => location.reload()}>Recharger</button></div>}
      {!courses && !error && <div className="loading" role="status"><div className="spinner" /><p>Chargement des cours…</p></div>}
      {shown.map((c) => {
        const name = c.title.replace(/^S\d\s+\w+\s+-\s+/, "").replace(/^ouvert aux optant·es\s+-\s+/i, "")
        const started = c.topics.filter((x) => topicStats(x.id).seen > 0).length
        return (
          <details key={c.id} className="course" open={!!q || shown.length === 1}>
            <summary>
              <span className="ico" aria-hidden="true" style={{ background: hue(c.title) }}>{name.charAt(0).toUpperCase()}</span>
              <span className="name">{name}</span>
              <small>{started}/{c.topics.length} commencé{started > 1 ? "s" : ""}</small>
            </summary>
            <ul>{c.topics.map((x) => <TopicRow key={x.id} x={x} go={go} />)}</ul>
          </details>
        )
      })}
      {courses && !shown.length && <p className="empty">{q ? "Aucun sujet ne correspond à ta recherche." : "Aucun sujet disponible pour l'instant."}</p>}
    </>
  )
}

function FicheView({ id, home, quiz }: { id: string; home: () => void; quiz: (f: Fiche) => void }) {
  const [f, setF] = useState<Fiche | null>(null)
  const [error, setError] = useState("")
  useEffect(() => { api.fiche(id).then(setF).catch((e: Error) => setError(e.message)) }, [id])
  return (
    <section className="fiche">
      <header className="session-head">
        <button className="ghost" onClick={home}>← Sujets</button>
        <h2>{f?.title ?? "Fiche de cours"}</h2>
        {f && <button className="primary" onClick={() => quiz(f)}>S'entraîner</button>}
      </header>
      {error && <div className="error" role="alert"><p>{error}</p></div>}
      {!f && !error && <div className="loading" role="status"><div className="spinner" /></div>}
      {f && <><p className="sub">{f.source.split("/").slice(-2).join(" › ")} · pages {f.pages[0]} à {f.pages[1]}</p><Doc md={f.body} /></>}
    </section>
  )
}

const dec = (s: string) => { try { return decodeURIComponent(s) } catch { return null } }

const parse = (h: string): View => {
  const parts = h.replace(/^#/, "").split("/") // ["", "t", id, title]
  const k = parts[1], a = dec(parts[2] ?? ""), title = dec(parts[3] ?? "")
  if (k === "t" && a) return { k: "quiz", topic: a, title: title ?? "Entraînement" }
  if (k === "review") return { k: "review" }
  if (k === "fiche" && a) return { k: "fiche", id: a }
  return { k: "home" }
}
const hash = (v: View) =>
  v.k === "quiz" ? `#/t/${encodeURIComponent(v.topic)}/${encodeURIComponent(v.title)}`
  : v.k === "review" ? "#/review" : v.k === "fiche" ? `#/fiche/${encodeURIComponent(v.id)}` : "#/"

export default function App() {
  const [view, setView] = useState<View>(() => parse(location.hash))
  useEffect(() => {
    const on = () => { setView(parse(location.hash)); window.scrollTo(0, 0) }
    window.addEventListener("hashchange", on)
    return () => window.removeEventListener("hashchange", on)
  }, [])
  const go = (v: View) => { location.hash = hash(v) }
  const home = () => go({ k: "home" })
  return (
    <div className="app">
      <header className="top"><a href="#/" className="brand">CPES Quiz</a><span className="tag-line">Révise tes cours, question après question</span></header>
      <main>
        <Boundary key={hash(view)}>
          {view.k === "home" && <Home go={go} />}
          {view.k === "quiz" && <Session key={view.topic} mode={{ topic: view.topic, title: view.title }} onExit={home} onFiche={(id) => go({ k: "fiche", id })} />}
          {view.k === "review" && <Session mode="review" onExit={home} onFiche={(id) => go({ k: "fiche", id })} />}
          {view.k === "fiche" && <FicheView id={view.id} home={home} quiz={(f) => go({ k: "quiz", topic: f.id, title: f.title })} />}
        </Boundary>
      </main>
    </div>
  )
}
