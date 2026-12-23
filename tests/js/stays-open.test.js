// A page that stays open for days (frontend/src/lib/state.svelte.js): the clock and runs it did not see. node --test tests/js
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { Server, openPage, hide, settle, tick } from './page.js'

const config = () => ({ version: 2, settings: {}, dismissed: [], ignored: [], welten: [], stile: [], personen: [], playlists: [] })

test('shown again the next morning: the day and the hour are those of now', async () => {
  const { state } = await openPage(new Server(config()))
  const { S } = state
  state.startPolling()
  await settle()
  const now = S.now
  tick(4000)
  await settle()
  if (new Date().getHours() === now.getHours()) assert.equal(S.now, now)   // the same hour: nothing is derived anew
  hide(true)
  S.now = new Date(2020, 0, 1, now.getHours())   // put away long ago, at the same hour
  hide(false)
  assert.equal(S.now.toDateString(), new Date().toDateString())
  await settle()
  const other = new Date()
  other.setHours((other.getHours() + 12) % 24)   // the same day at another hour, the page stayed visible
  S.now = other
  tick(4000)
  assert.equal(S.now.getHours(), new Date().getHours())
})

test('a run that came and went while the page was hidden: what it changed is loaded, its result is no news', async () => {
  const server = new Server(config())
  const { state, overlay } = await openPage(server)
  const { S } = state
  server.task = { ...server.task, startedAt: 100, finishedAt: '03.03.2027 02:10' }
  state.startPolling()
  await settle()
  assert.equal(S.done, 0)   // the run before the page was opened
  hide(true)
  tick(60000)
  await settle()
  server.asked()
  server.task = { ...server.task, name: 'Update', steps: ['playlists'], results: { playlists: 'ok' }, startedAt: 200, finishedAt: '04.03.2027 02:10' }
  hide(false)
  await settle()
  assert.equal(S.done, 1)
  assert.ok(server.asked().includes('GET /api/playlists'))
  assert.equal(overlay.O.toast, null)
  tick(4000)
  await settle()
  assert.equal(S.done, 1)   // once
  // Tuttiphon was started anew: a run in between would be unknown – loaded once more, without a message
  server.task = { ...server.task, startedAt: null, finishedAt: null, steps: [], results: {} }
  for (let n = 0; n < 2; n++) {
    tick(4000)
    await settle()
    assert.equal(S.done, 2)
  }
  assert.equal(overlay.O.toast, null)
})
