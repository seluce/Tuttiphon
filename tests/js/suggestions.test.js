// Suggestions of the start page and “Discover” (frontend/src/pages/start/cache.svelte.js) while the server is still
// computing them, the week card and one's own taste (lib/taste.svelte.js) after a failed request. node --test tests/js
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { Server, gone, openPage, settle } from './page.js'

const config = () => ({ version: 2, settings: { autoApply: true }, dismissed: [], ignored: [], welten: [], stile: [], personen: [{ id: 'anna', name: 'Anna' }], playlists: [] })
let pages = 960
/** { cache, S, accept(key), shown(), answer(): the oldest open request gets the list as it was when it was asked } */
async function page() {
  const server = new Server(config())
  await openPage(server)
  const open = []
  server.on('/api/suggestions', () => {
    const have = server.config.playlists.map((p) => p.name)
    const list = ['One', 'Two', 'Three'].filter((x) => !have.includes(x)).map((name) => ({ key: `k|${name}`, name, playlist: { name, person: 'anna', welt: '*' } }))
    return new Promise((done) => open.push(() => done(Response.json(list))))
  })
  const load = (path) => import(`../../frontend/src/${path}?page=${pages}`)
  pages++
  const [data, { S, loadConfig, undo }, { accept }] = [await load('pages/start/cache.svelte.js'), await load('lib/state.svelte.js'), await load('lib/discover.js')]
  S.me = { user: 'niklas', role: 'admin', own: null }
  await loadConfig()
  return {
    ...data, S, undo, open, server, shown: () => data.cache.sg?.map((x) => x.name),
    take: (name) => { const s = data.cache.sg.find((x) => x.name === name); accept(s); data.dropSuggestion(s) },
    answer: async (i = 0) => { open.splice(i, 1)[0](); await settle() },
  }
}

test('an accepted suggestion does not come back with an answer that was already on its way', async () => {
  const p = await page()
  p.loadSuggestions()
  await settle()
  await p.answer()
  assert.deepEqual(p.shown(), ['One', 'Two', 'Three'])
  p.loadSuggestions()   // back on the page
  await settle()
  p.take('One')
  assert.deepEqual(p.shown(), ['Two', 'Three'])
  await p.answer()
  assert.deepEqual(p.shown(), ['Two', 'Three'])
})

test('asked right after accepting: the server knows about it first', async () => {
  const p = await page()
  p.loadSuggestions()
  await settle()
  await p.answer()
  p.take('One')
  p.loadSuggestions()   // the next page
  await settle()
  assert.deepEqual(p.server.config.playlists.map((x) => x.name), ['One'])
  await p.answer()
  assert.deepEqual(p.shown(), ['Two', 'Three'])
})

test('after “Undo” it is there again – an older answer that comes last changes nothing', async () => {
  const p = await page()
  p.loadSuggestions()
  await settle()
  await p.answer()
  p.loadSuggestions()
  await settle()
  p.take('One')
  await p.undo()
  p.loadSuggestions()
  await settle()
  await p.answer(1)
  assert.deepEqual(p.shown(), ['One', 'Two', 'Three'])
  await p.answer()
  assert.deepEqual(p.shown(), ['One', 'Two', 'Three'])
})

test('no answer: the page hears of it, the suggestions from before stay', async () => {
  const p = await page()
  p.loadSuggestions()
  await settle()
  await p.answer()
  p.server.on('/api/suggestions', gone)
  await assert.rejects(p.loadSuggestions(), { offline: true })
  assert.deepEqual(p.shown(), ['One', 'Two', 'Three'])
})

test('own taste: after a failed request the next page asks again, after an answer not', async () => {
  const server = new Server(config())
  await openPage(server)
  const { T, loadMyTaste } = await import('../../frontend/src/lib/taste.svelte.js?page=990')
  server.on('/api/taste', gone)
  loadMyTaste()
  await settle()
  server.on('/api/taste', () => Response.json({ enough: true, welten: [{ id: 'rock', share: 0.5 }] }))
  loadMyTaste()
  await settle()
  assert.equal(T.me?.welten[0].share, 0.5)
  server.asked()
  loadMyTaste()
  assert.deepEqual(server.asked(), [])
})

test('the week card keeps its week when a reload fails', async () => {
  const { weekAfterError } = await page()
  const week = { d: { totals: { plays: 12 } }, who: 'anna' }
  const away = Object.assign(new Error('away'), { status: 0, offline: true })
  assert.equal(weekAfterError(week, 'anna', away), week)
  assert.deepEqual(weekAfterError(null, 'anna', away), { error: 'away', noPw: false })            // nothing there yet
  assert.deepEqual(weekAfterError({ error: 'before' }, 'anna', away), { error: 'away', noPw: false })
  assert.deepEqual(weekAfterError(week, 'niklas', away), { error: 'away', noPw: false })          // not the week of someone else
  const locked = Object.assign(new Error('password'), { status: 400, code: 'no-password' })
  assert.deepEqual(weekAfterError(week, 'anna', locked), { error: 'password', noPw: true })
})
