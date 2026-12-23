// Numbers and times as text and from fields (frontend/src/lib/format.js) and scrolling (lib/motion.js). node --test tests/js
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readdirSync, readFileSync } from 'node:fs'
import { Server, openPage } from './page.js'

const load = async () => {
  await openPage(new Server({ version: 2, settings: {}, dismissed: [], ignored: [], welten: [], stile: [], personen: [], playlists: [] }))
  return import('../../frontend/src/lib/format.js?page=990')
}

test('a length never shows 60 seconds', async () => {
  const { mmss } = await load()
  assert.deepEqual([59.4, 59.6, 119.7, 239.55, 3599.9, 125, 5].map(mmss), ['0:59', '1:00', '2:00', '4:00', '60:00', '2:05', '0:05'])
  assert.deepEqual([0, null, undefined, NaN, 0.3].map(mmss), ['', '', '', '', '0:00'])
})

test('“Max. songs” is a whole number the server takes, and the field shows it', async () => {
  const { maxSongs } = await load()
  const field = (value) => { const el = { value }; return [maxSongs(el), String(el.value)] }
  assert.deepEqual(['-5', '0', '0.4', '1.5', '80', '200000', '1e9'].map(field), [[1, '1'], [1, '1'], [1, '1'], [2, '2'], [80, '80'], [100000, '100000'], [100000, '100000']])
  assert.deepEqual(field(''), [null, ''])
})

test('a number field never keeps a negative, broken or endless number', async () => {
  const { wholeNumber } = await load()
  const field = (value) => { const el = { value }; return [wholeNumber(el, 0, 3600), String(el.value)] }
  assert.deepEqual(['-5', '0', '12.4', '90', '1e12'].map(field), [[0, '0'], [0, '0'], [12, '12'], [90, '90'], [3600, '3600']])
  assert.deepEqual(field(''), [null, ''])
})

test('the prefix of a new person fits what the server takes (config.TEXT_MAX)', async () => {
  const { prefixOf } = await load()
  assert.equal(prefixOf(' Anna '), 'Anna · ')
  assert.equal([...prefixOf('😀'.repeat(60))].length, 40)   // the server counts characters
})

test('the greeting is that of the time it gets', async () => {
  const { greeting } = await load()
  assert.deepEqual([3, 8, 13, 19, 23].map((h) => greeting(new Date(2026, 2, 3, h))), ['Good night', 'Good morning', 'Hello', 'Good evening', 'Good night'])
})

test('a search compares text as it is typed on any keyboard – like scenes.searchable() on the server', async () => {
  const { searchable } = await load()
  const same = [['Don’t Stop', "don't stop"], ['DON´T', "don't"], ['Élodie', 'elodie'], ['Déjà vu', 'deja vu'], ['Für Elise'.normalize('NFD'), 'fur elise'],
    ['Große Straße', 'grosse strasse'], ['Zażółć gęślą', 'zazolc gesla'], ['Sigur Rós', 'sigur ros'], ['Mø', 'mo'], ['Song – Live', 'song - live'],
    ['„Quoted“', '"quoted"'], ['!!!', '!!!'], ['日本', '日本'], ['Мумий Тролль', 'мумии тролль']]
  assert.deepEqual(same.map(([text]) => searchable(text)), same.map(([, typed]) => typed))
  assert.deepEqual([undefined, null, '', '\u0301'].map(searchable), ['', '', '', ''])
})

test('the prefix of a new person fits what the server takes (config.TEXT_MAX)', async () => {
  const { prefixOf } = await load()
  assert.equal(prefixOf(' Anna '), 'Anna · ')
  assert.equal([...prefixOf('😀'.repeat(60))].length, 40)
})

test('scrolling follows “reduce motion” everywhere', async () => {
  const { smooth } = await import('../../frontend/src/lib/motion.js')
  globalThis.matchMedia = () => ({ matches: true })
  assert.equal(smooth(), 'auto')
  globalThis.matchMedia = () => ({ matches: false })
  assert.equal(smooth(), 'smooth')
  delete globalThis.matchMedia
  const src = new URL('../../frontend/src/', import.meta.url)
  const files = readdirSync(src, { recursive: true }).filter((f) => /\.(svelte|js)$/.test(f) && !/^(locales|lib.motion)/.test(f))
  assert.ok(files.length > 100)
  assert.deepEqual(files.filter((f) => /behavior: *['"`]smooth/.test(readFileSync(new URL(f, src), 'utf8'))), [])
})
