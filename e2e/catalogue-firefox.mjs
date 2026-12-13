// Exercise the real catalogue in Firefox over WebDriver BiDi; save one screenshot.
// node e2e/catalogue-firefox.mjs BASE_URL OUTPUT_PNG [FIREFOX_BINARY]
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { mkdtemp, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import assert from 'node:assert/strict'

const [, , url, output, executable = 'firefox'] = process.argv
assert(url && output, 'base URL and output PNG required')
const profile = await mkdtemp(join(tmpdir(), 'quiz-firefox-'))
const firefox = spawn(executable, ['--headless', '--no-remote', '--width', '1100', '--height', '920',
  '--profile', profile, '--remote-debugging-port', '0'])
let socket
let timer
try {
  const endpoint = await Promise.race([
    new Promise((resolve, reject) => {
      let buffer = ''
      const reader = (data) => {
        buffer += data.toString()
        const address = buffer.match(/WebDriver BiDi listening on (ws:\/\/[^\s]+)/)?.[1]
        if (address) resolve(address)
      }
      firefox.stdout.on('data', reader)
      firefox.stderr.on('data', reader)
      firefox.once('error', reject)
      firefox.once('exit', (code) => reject(new Error(`Firefox exited ${code}`)))
    }),
    new Promise((_, reject) => { timer = setTimeout(() => reject(new Error('Firefox BiDi unavailable')), 15000) }),
  ])
  clearTimeout(timer)
  socket = new WebSocket(`${endpoint}/session`)
  await once(socket, 'open')
  let id = 0
  async function rpc(method, params = {}) {
    const requestId = ++id
    return new Promise((resolve, reject) => {
      const timeout = setTimeout(() => {
        socket.removeEventListener('message', onMessage)
        reject(new Error(`${method} timed out`))
      }, 15000)
      function onMessage(event) {
        const reply = JSON.parse(event.data)
        if (reply.id !== requestId) return
        clearTimeout(timeout)
        socket.removeEventListener('message', onMessage)
        if (reply.type === 'error') reject(new Error(`${method}: ${reply.error}: ${reply.message}`))
        else resolve(reply.result)
      }
      socket.addEventListener('message', onMessage)
      socket.send(JSON.stringify({ id: requestId, method, params }))
    })
  }
  await rpc('session.new', { capabilities: { alwaysMatch: {} } })
  const { contexts: [{ context }] } = await rpc('browsingContext.getTree')
  await rpc('browsingContext.navigate', { context, url, wait: 'complete' })
  const { result } = await rpc('script.evaluate', {
    target: { context }, awaitPromise: true,
    expression: `new Promise(resolve => {
      const ready = () => document.querySelectorAll('.course').length > 0;
      const snapshot = () => JSON.stringify({
        title: document.querySelector('h1')?.textContent,
        courses: document.querySelectorAll('.course').length,
        oldCopy: document.querySelectorAll('.tag-line, .hero').length,
        controls: !!document.querySelector('.prefs select') && !!document.querySelector('input[type=search]')
      });
      if (ready()) return resolve(snapshot());
      const observer = new MutationObserver(() => {
        if (ready()) { observer.disconnect(); clearTimeout(deadline); resolve(snapshot()); }
      });
      const deadline = setTimeout(() => { observer.disconnect(); resolve(snapshot()); }, 8000);
      observer.observe(document.documentElement, {subtree:true, childList:true});
    })`,
  })
  const snapshot = JSON.parse(result.value)
  assert.equal(snapshot.title, 'Cours')
  assert.equal(snapshot.oldCopy, 0)
  assert(snapshot.controls && snapshot.courses > 0, 'catalogue and controls did not load')
  const { data } = await rpc('browsingContext.captureScreenshot', { context, origin: 'viewport' })
  await writeFile(output, Buffer.from(data, 'base64'))
  console.log(JSON.stringify(snapshot))
} finally {
  clearTimeout(timer)
  socket?.close()
  if (firefox.exitCode === null && firefox.signalCode === null && firefox.pid) {
    const stopped = once(firefox, 'exit')
    firefox.kill('SIGTERM')
    await stopped
  }
  await rm(profile, { force: true, recursive: true })
}
