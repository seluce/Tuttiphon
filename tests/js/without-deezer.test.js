// Once Deezer has closed its public interface, the interface no longer names it (frontend/src/lib/without-deezer.js):
// the texts change on every page at once, in every language, and back again should Deezer return.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'
import { Server, openPage } from './page.js'
import { WITHOUT_DEEZER } from '../../frontend/src/lib/without-deezer.js'

const LOCALES = new URL('../../frontend/src/locales/', import.meta.url)
const dictionary = async (lang) => Object.assign({}, ...await Promise.all(readdirSync(new URL(`${lang}/`, LOCALES))
  .filter((f) => f !== 'index.js').map(async (f) => (await import(new URL(`${lang}/${f}`, LOCALES))).default)))

// what may still name Deezer: the note about it, and what is left out of the pages then (“left out” below)
const NOTE = /^Deezer has not answered since /
const LEFT_OUT = [
  /^All (\{n\} )?songs are looked up on Deezer again/,                    // Check everything again
  /^Only for “Check everything again”/,
  /^Deezer allows at most 10/,                                           // Requests per second
  /^Similar bands from Deezer/,                                          // the switch in Settings → Intelligence
]

test('every text that names Deezer has one without it, unless its button or switch is left out', async () => {
  const german = await dictionary('de')
  const open = Object.keys(german).filter((k) => /Deezer/.test(k + german[k]) && !(k in WITHOUT_DEEZER) && !NOTE.test(k) && !LEFT_OUT.some((x) => x.test(k)))
  assert.deepEqual(open, [])
})

test('the new texts do not name Deezer in any language', async () => {
  for (const lang of readdirSync(LOCALES)) {
    const texts = await dictionary(lang)
    for (const text of Object.values(WITHOUT_DEEZER)) {
      assert.ok(texts[text], `${lang}: ${text}`)
      assert.doesNotMatch(text + JSON.stringify(texts[text]), /Deezer/, lang)
    }
  }
})

test('left out of the settings: what only works with Deezer', () => {
  const page = (name) => readFileSync(new URL(`../pages/settings/${name}.svelte`, LOCALES), 'utf8')
  assert.match(page('Deezer'), /\{#if !closed\}<button[^>]*onclick=\{full\}>/)
  assert.match(page('Deezer'), /\{#if !dz\.overwriteManual && !closed\}/)
  assert.match(page('Deezer'), /\{#if !closed\}\s*<details/)
  assert.match(page('Intelligenz'), /\{#if deezer\}\s*<Row label="Deezer"/)
})

test('the texts follow the status of the server – and come back with Deezer', async () => {
  const server = new Server({ version: 2, settings: {}, welten: [], stile: [], personen: [], playlists: [] })
  const { state, lib } = await openPage(server)
  const [{ t, tn }, { STEP_INFO }, { STEP_LABEL }] = await Promise.all(['i18n.svelte.js', 'settings-info.js', 'history.js'].map(lib))
  const names = () => [t('Deezer stars'), STEP_INFO.deezer[1], STEP_LABEL.deezer, tn(1, 'Deezer: {found} found, {n} star set', 'Deezer: {found} found, {n} stars set', { found: 3 })]
  const status = async (closed) => {
    server.on('/api/status', () => Response.json({ version: '1', navidrome: { ok: true }, deezer: { closed } }))
    await state.loadStatus()
  }
  const before = ['Deezer stars', 'Deezer rating', 'Deezer', 'Deezer: 3 found, 1 star set']
  await status(null)
  assert.deepEqual(names(), before)
  await status('03.01.2027 02:10')
  assert.deepEqual(names(), ['Stars', 'Star rating', 'Stars', 'Stars: 3 songs found, 1 set'])
  server.on('/api/status', () => { throw new TypeError('Failed to fetch') })   // an outage of Tuttiphon says nothing about Deezer
  await state.loadStatus()
  assert.equal(t('Deezer stars'), 'Stars')
  await status(null)
  assert.deepEqual(names(), before)
})
