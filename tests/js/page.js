// The interface's state (frontend/src/lib/*.svelte.js) without a browser: the runes are compiled as in the build, the
// few things of a browser it needs are stand-ins, and Tuttiphon is a small server in memory. Timers stand still (they run
// with tick()), so nothing here waits. Used by the tests in this folder: const { state } = await openPage(server)
import { readFileSync } from 'node:fs'
import { registerHooks } from 'node:module'
import { mock } from 'node:test'
import { compileModule } from 'svelte/compiler'

const compiled = new Map()
const LIB = new URL('../../frontend/src/lib/', import.meta.url).href

registerHooks({
  // every page has modules of its own (?page=N goes on to what they import) – like a page that was just loaded
  resolve(name, context, next) {
    const found = next(name, { ...context, conditions: [...context.conditions, 'browser'] })
    const page = /\?page=\d+$/.exec(context.parentURL || '')?.[0]
    return page && found.url.includes('/frontend/src/') && !found.url.includes('?') ? { ...found, url: found.url + page } : found
  },
  load(url, context, next) {
    const path = url.split('?')[0]
    if (path.endsWith('.svelte')) return { format: 'module', source: 'export default {}', shortCircuit: true }   // no components here
    if (!path.endsWith('.svelte.js')) return next(url, context)
    if (!compiled.has(path)) compiled.set(path, compileModule(readFileSync(new URL(path), 'utf8'), { generate: 'client', filename: path }).js.code)
    return { format: 'module', source: compiled.get(path), shortCircuit: true }
  },
})

const set = (name, value) => Object.defineProperty(globalThis, name, { value, configurable: true, writable: true })
const clone = (x) => JSON.parse(JSON.stringify(x))
/** Let time pass on the page (ms). */
export const tick = (ms) => mock.timers.tick(ms)
/** Everything that is already on its way (answers of the server, saves) gets done. */
export const settle = async () => { for (let i = 0; i < 20; i++) await new Promise((done) => setImmediate(done)) }

/** Tuttiphon as the page sees it. `config`: the stored configuration. PUT works like config.apply_changes(), refuses a
 *  playlist of an unknown music world as config.validate_config() does. on(path, fn): fn(request) may answer instead –
 *  with a Response, or by throwing (no connection). /api/config also stands for the address of the changes below it. */
export class Server {
  constructor(config) {
    this.config = config
    this.rev = 1
    this.task = { running: false, name: null, steps: [], results: {}, startedAt: null, finishedAt: null, auto: { due: null } }
    this.log = []
    this.lines = []   // the live log: [{ n, t, text }]
    this.build = 1   // of the interface: names the script of the page
    this.special = new Map()
  }
  on(path, fn) { this.special.set(path, fn) }
  off(path) { this.special.delete(path) }
  /** requests since the last call, e.g. ['GET /api/config'] */
  asked() { return this.log.splice(0) }
  /** someone else (another device, the server itself) changes the configuration */
  change(fn) { fn(this.config); this.rev++ }
  put({ changes }) {
    const next = clone(this.config)
    for (const kind of ['welten', 'stile', 'personen', 'playlists']) {
      const { items = [], deleted = [] } = changes[kind] || {}
      next[kind] = next[kind].filter((x) => !deleted.includes(x.id))
      for (const { item, fields } of items) {
        const old = next[kind].find((x) => x.id === item.id)
        if (old && fields) this.take(old, item, fields)
        else if (old) Object.assign(old, item)
        else next[kind].push(item)
      }
    }
    if (changes.settings) this.take(next.settings, changes.settings.item, changes.settings.fields)
    const lost = next.playlists.find((p) => p.welt !== '*' && !next.welten.some((w) => w.id === p.welt))
    if (lost) return Response.json({ error: `config: playlist '${lost.id}' refers to an unknown world/vibe` }, { status: 400 })
    this.change(() => { this.config = next })
    return Response.json({ ok: true })
  }
  take(old, item, fields) {
    for (const [k, how] of Object.entries(fields)) {
      if (how !== true) old[k] = [...(old[k] || []).filter((x) => !how.remove.includes(x)), ...how.add]
      else if (k in item) old[k] = item[k]
      else delete old[k]
    }
  }
  answer(path, method, body, since = 0) {
    if (path === '/api/config') return Response.json({ ...this.config, rev: String(this.rev) })
    if (path === '/api/config/changes') return this.put(body)
    if (path === '/api/task') return Response.json({ ...this.task, config: String(this.rev), lines: this.lines.filter((x) => x.n > since) })
    if (path === '/') return new Response(`<script type="module" src="/assets/index-${this.build}.js"></script>`)
    if (path === '/api/me') return Response.json({ user: 'niklas', role: 'admin', own: null })
    if (path === '/api/status') return Response.json({ version: '1', navidrome: { ok: true, version: '1' } })
    if (path === '/api/library') return Response.json({ artists: [['A', 3, 'a1']], genres: [['Rock', 3]], weltInfo: {} })
    if (path === '/api/playlists') return Response.json({ playlists: [], handmade: [], orphans: [] })
    return Response.json(path === '/api/history' ? [] : { ok: true })
  }
  async fetch(url, { method = 'GET', body, signal } = {}) {
    const path = url.split('?')[0]
    this.log.push(`${method} ${url}`)
    const request = { url, method, body: body && JSON.parse(body), signal }
    await null
    const given = (this.special.get(path) || this.special.get(path.replace(/^(\/api\/config)\/changes$/, '$1')))?.(request)
    const aborted = new Promise((_, stop) => signal?.addEventListener('abort', () => stop(new DOMException('aborted', 'AbortError'))))
    return await Promise.race([given, aborted]) ?? this.answer(path, method, request.body, Number(/since=(\d+)/.exec(url)?.[1] || 0))
  }
}
/** No connection – what fetch() throws then. */
export const gone = () => { throw new TypeError('Failed to fetch') }

let count = 0
/** A page that was just opened: { state, overlay, account } (the modules; lib(name): another one of this page), with the configuration loaded.
 *  location.reloads: how often it loaded itself again. */
export async function openPage(server) {
  mock.timers.reset()
  mock.timers.enable({ apis: ['setTimeout', 'setInterval'] })
  set('window', globalThis)
  const script = `/assets/index-${server.build}.js`
  set('document', Object.assign(new EventTarget(), { hidden: false, documentElement: {}, activeElement: null, querySelector: () => ({ getAttribute: () => script }) }))
  set('location', { hash: '', href: '/', reloads: 0, reload() { this.reloads++ } })
  set('history', { state: null, pushState() {}, replaceState() {}, back() {} })
  set('localStorage', { getItem: (key) => (key === 'tuttiphon-lang' ? 'en' : null), setItem() {}, removeItem() {} })
  set('addEventListener', () => {})
  set('removeEventListener', () => {})
  set('fetch', (url, opts) => server.fetch(url, opts))
  const page = `?page=${++count}`
  const [state, overlay, account] = await Promise.all(['state.svelte.js', 'overlay.svelte.js', 'account.js'].map((name) => import(LIB + name + page)))
  state.S.me = { user: 'niklas', role: 'admin', own: null }
  await state.loadConfig()
  server.asked()
  return { state, overlay, account, lib: (name) => import(LIB + name + page) }
}
/** The page is hidden (another tab, phone locked) or visible again. */
export function hide(hidden) {
  document.hidden = hidden
  document.dispatchEvent(new Event('visibilitychange'))
}
