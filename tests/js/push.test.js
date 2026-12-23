// Notifications on this device (frontend/src/lib/push.js) in a browser without a service worker. node --test tests/js
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { Server, openPage, settle, tick } from './page.js'

test('a service worker that cannot be registered: “not possible” with a reason instead of waiting forever', async () => {
  const server = new Server({ version: 2, settings: {}, dismissed: [], ignored: [], welten: [], stile: [], personen: [], playlists: [] })
  server.on('/api/push/key', () => Response.json({ available: true, key: 'AAAA', enabled: true }))
  server.on('/api/push/status', () => Response.json({ known: true, devices: 1, key: 'AAAA' }))
  await openPage(server)
  const worker = { ready: new Promise(() => {}) }
  Object.defineProperty(globalThis, 'navigator', { value: { language: 'en', userAgent: '', serviceWorker: worker }, configurable: true })
  Object.assign(globalThis, { isSecureContext: true, PushManager: class {}, Notification: { permission: 'granted' } })
  const push = await import('../../frontend/src/lib/push.js?page=950')
  let ended = null
  const ask = () => { ended = null; push.state().then((s) => (ended = s), (e) => (ended = e)) }
  ask()
  await settle()
  tick(9000)
  await settle()
  assert.equal(ended, null)   // it may still be on its way
  tick(1000)
  await settle()
  assert.match(ended.message, /certificate/)
  worker.ready = Promise.resolve({ pushManager: { getSubscription: async () => ({ endpoint: 'https://push.example/1' }) } })
  ask()
  await settle()
  assert.deepEqual([ended.supported, ended.on, ended.devices], [true, true, 1])
})
