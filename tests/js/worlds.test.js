// Music worlds (frontend/src/lib/welten.js): taking bands out and back in, a new one needs a name. node --test tests/js
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { Server, openPage, settle } from './page.js'

let pages = 950
async function page() {
  const server = new Server({ version: 2, settings: {}, dismissed: [], ignored: [], welten: [], stile: [], personen: [], playlists: [] })
  await openPage(server)
  const at = `?page=${++pages}`
  const [{ S, loadConfig }, overlay, lib] = await Promise.all(['state.svelte.js', 'overlay.svelte.js', 'welten.js'].map((f) => import(`../../frontend/src/lib/${f}${at}`)))
  await loadConfig()
  return { server, S, ...overlay, ...lib }
}

test('a band that is taken out is out, also when it was added by hand and the scene has it as well', async () => {
  const { takeOut, putIn } = await page()
  const w = { artists: ['Mine', 'Both'], excludedArtists: [] }
  takeOut(w, 'Both', true)
  takeOut(w, 'Auto', true)
  takeOut(w, 'Auto', true)   // tapped twice
  assert.deepEqual(w, { artists: ['Mine'], excludedArtists: ['Both', 'Auto'] })
  takeOut(w, 'Mine', false)   // no scene brings it: it stays free for other worlds
  assert.deepEqual(w, { artists: [], excludedArtists: ['Both', 'Auto'] })

  putIn(w, 'Auto', true)   // the scene brings it in again
  putIn(w, 'Both', false)   // the scene no longer does
  putIn(w, 'New', false)
  putIn(w, 'New', false)   // tapped twice
  assert.deepEqual(w, { artists: ['Both', 'New'], excludedArtists: [] })

  const bare = {}
  takeOut(bare, 'Mine', false)
  putIn(bare, 'Mine', false)
  assert.deepEqual(bare, { artists: ['Mine'], excludedArtists: [] })
})

test('an empty music world needs a name – spaces are none, a long one is fine', async () => {
  const long = 'Songs for a very long evening '.repeat(4).trim()
  for (const [typed, names] of [['   ', []], ['', []], [null, []], [' Sea songs ', ['Sea songs']], [long, [long]]]) {
    const { server, S, addWelt, closeModal } = await page()
    globalThis.prompt = () => typed
    const added = addWelt()
    await settle()
    closeModal('empty')
    await added
    await settle()
    assert.deepEqual(S.config.welten.map((w) => w.name), names)
    assert.ok(S.config.welten.every((w) => w.id.length <= 100))   // the server takes no longer one
    assert.deepEqual(server.config.welten.map((w) => w.name), names)
  }
  delete globalThis.prompt
})
