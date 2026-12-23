// The service worker (frontend/public/sw.js): the last loaded interface when the server is away. node --test tests/js
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { runInNewContext } from 'node:vm'

const ORIGIN = 'https://music.example'
/** The worker with a cache of its own; `net` answers its requests. -> open(path, mode): the text the page gets */
function worker(net) {
  const events = {}
  const stored = new Map()
  const pathOf = (x) => new URL(x.url ?? x, ORIGIN).pathname
  const cache = {
    put: async (req, res) => { stored.set(pathOf(req), await res.text()) },
    match: async (req) => (stored.has(pathOf(req)) ? new Response(stored.get(pathOf(req))) : undefined),
    keys: async () => [...stored.keys()].map((p) => ({ url: ORIGIN + p })),
    delete: async (req) => stored.delete(pathOf(req)),
  }
  const self = { addEventListener: (name, fn) => { events[name] = fn }, location: new URL(ORIGIN) }
  runInNewContext(readFileSync(new URL('../../frontend/public/sw.js', import.meta.url), 'utf8'), {
    self, location: self.location, URL, Response, caches: { open: async () => cache, match: cache.match },
    fetch: async (req) => { const res = net(pathOf(req)); Object.defineProperty(res, 'type', { value: 'basic' }); return res },
  })
  return async (path, mode = 'navigate') => {
    let answer
    const waits = []
    events.fetch({ request: { url: ORIGIN + path, method: 'GET', mode }, respondWith: (x) => { answer = x }, waitUntil: (x) => waits.push(x) })
    const text = await (await answer).text()
    await Promise.all(waits)
    return text
  }
}

test('no connection, or a proxy without the server behind it: the last loaded interface', async () => {
  let net = (path) => new Response(`page ${path}`)
  const open = worker((path) => net(path))
  net = () => new Response('Bad Gateway', { status: 502 })
  assert.equal(await open('/'), 'Bad Gateway')   // never loaded before
  net = (path) => new Response(`page ${path}`)
  assert.equal(await open('/'), 'page /')
  assert.equal(await open('/assets/app.js', 'cors'), 'page /assets/app.js')
  for (const away of [() => { throw new TypeError('Failed to fetch') }, ...[502, 503, 504].map((status) => () => new Response('Bad Gateway', { status }))]) {
    net = away
    assert.equal(await open('/'), 'page /')
    assert.equal(await open('/assets/app.js', 'cors'), 'page /assets/app.js')
    assert.equal(await open('/login.html'), 'page /')
  }
  net = () => new Response('not found', { status: 404 })
  assert.equal(await open('/assets/app.js', 'cors'), 'not found')
})
