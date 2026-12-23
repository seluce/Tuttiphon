// Requests to the server (frontend/src/lib/api.js): a picture as the body. node --test tests/js
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { Server, openPage } from './page.js'

test('a picture is sent as it is, and its errors are those of every request', async () => {
  await openPage(new Server({ version: 2, settings: {}, dismissed: [], ignored: [], welten: [], stile: [], personen: [], playlists: [] }))
  const { api } = await import('../../frontend/src/lib/api.js?page=980')
  const picture = new Blob(['…'], { type: 'image/png' })
  const sent = []
  let answer = () => Response.json({ ok: true })
  globalThis.fetch = async (url, opts) => { sent.push(opts); return answer() }
  const upload = () => api('/api/cover/upload?id=x', { body: picture })
  assert.deepEqual(await upload(), { ok: true })
  assert.deepEqual([sent[0].method, sent[0].body, sent[0].headers['Content-Type'], sent[0].headers['X-Tuttiphon']], ['POST', picture, 'image/png', '1'])
  answer = () => new Response('<h1>413 Request Entity Too Large</h1>', { status: 413, headers: { 'Content-Type': 'text/html' } })
  await assert.rejects(upload(), { status: 413, message: 'The server reported an error (413).' })
  answer = () => { throw new TypeError('Failed to fetch') }
  await assert.rejects(upload(), { offline: true, message: 'Tuttiphon cannot be reached right now.' })
  answer = () => Response.json({ error: 'login' }, { status: 401 })
  await assert.rejects(upload(), { status: 401 })
  assert.equal(location.href, '/login.html')
  answer = () => Response.json({ ok: true })
  await api('/api/x', { body: { a: 1 } })
  assert.deepEqual([sent.at(-1).body, sent.at(-1).headers['Content-Type']], ['{"a":1}', 'application/json'])
})
