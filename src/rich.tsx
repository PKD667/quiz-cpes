import { Fragment, type ReactNode } from "react"
import katex from "katex"
import "katex/dist/katex.min.css"

// Markdown-lite (bold, italic, code, line breaks) plus LaTeX ($..$ inline, $$..$$ display).
// KaTeX runs with trust:false; a broken formula shows as red source text, never as a crash.
const MATH = /(\$\$[\s\S]+?\$\$|\$[^$\n]+?\$)/g

function math(src: string, display: boolean, key: number) {
  let html: string
  try {
    html = katex.renderToString(src, { displayMode: display, throwOnError: false, trust: false, strict: "ignore" })
  } catch {
    // KaTeX can still throw on internal errors: show the source as plain text, keep the page alive
    return <code key={key} className="katex-error">{src}</code>
  }
  return <span key={key} className={display ? "math-display" : "math"} dangerouslySetInnerHTML={{ __html: html }} />
}

function inline(text: string, base: number): ReactNode[] {
  const out: ReactNode[] = []
  const re = /(\*\*[^*]+\*\*|\*[^*\s][^*]*\*|`[^`]+`)/g
  let last = 0
  for (const m of text.matchAll(re)) {
    const i = m.index ?? 0
    if (i > last) out.push(...lines(text.slice(last, i), base + last))
    const t = m[0]
    const k = base + i
    if (t.startsWith("**")) out.push(<strong key={k}>{t.slice(2, -2)}</strong>)
    else if (t.startsWith("`")) out.push(<code key={k}>{t.slice(1, -1)}</code>)
    else out.push(<em key={k}>{t.slice(1, -1)}</em>)
    last = i + t.length
  }
  if (last < text.length) out.push(...lines(text.slice(last), base + last))
  return out
}

const lines = (t: string, base: number): ReactNode[] =>
  t.split("\n").flatMap((l, i) => (i ? [<br key={`${base}b${i}`} />, l] : [l]))

export function Rich({ text }: { text: string }) {
  const parts = text.split(MATH)
  return (
    <>
      {parts.map((p, i) => {
        if (i % 2 === 0) return <Fragment key={i}>{inline(p, i * 1000)}</Fragment>
        return p.startsWith("$$") ? math(p.slice(2, -2), true, i) : math(p.slice(1, -1), false, i)
      })}
    </>
  )
}

// Block renderer for the study file: ## headings, - bullets, paragraphs.
export function Doc({ md }: { md: string }) {
  const blocks: ReactNode[] = []
  let bullets: string[] = []
  const flush = () => {
    if (bullets.length)
      blocks.push(
        <ul key={blocks.length}>
          {bullets.map((b, i) => (
            <li key={i}>
              <Rich text={b} />
            </li>
          ))}
        </ul>,
      )
    bullets = []
  }
  for (const raw of md.split("\n")) {
    const l = raw.trimEnd()
    if (/^\s*[-*] /.test(l)) bullets.push(l.replace(/^\s*[-*] /, ""))
    else {
      flush()
      if (l.startsWith("## ")) blocks.push(<h3 key={blocks.length}>{l.slice(3)}</h3>)
      else if (l.startsWith("# ")) continue
      else if (l.trim()) blocks.push(<p key={blocks.length}><Rich text={l} /></p>)
    }
  }
  flush()
  return <div className="doc">{blocks}</div>
}

export function Figure({ svg }: { svg: string }) {
  // The server only emits whitelisted SVG (no script, style, links); CSP is the second wall.
  // The text labels inside the figure are what a screen reader gets: the SVG's own <text> nodes stay readable.
  return <div className="figure" aria-label="Figure de la question" dangerouslySetInnerHTML={{ __html: svg }} />
}
