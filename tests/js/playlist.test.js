// Playlists when a music world, a vibe or a person goes (frontend/src/lib/playlist.js) and which of them play “All ×
// Everything” – the same ones as on the server (app/config.py). node --test tests/js
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { Server, openPage } from './page.js'

const config = () => ({
  version: 2, settings: { limit: 100 }, dismissed: [], ignored: [],
  welten: [{ id: 'rock', name: 'Rock' }, { id: 'folk', name: 'Folk' }], stile: [{ id: 'party', name: 'Party' }, { id: 'calm', name: 'Calm' }],
  personen: ['anna', 'niklas', 'mia'].map((id) => ({ id, name: id })).concat({ id: 'home', name: 'Family', family: true }), playlists: [],
})
let pages = 930
/** The page with these playlists ({ id: fields }): { S, get(id), …lib/playlist.js } */
async function page(playlists) {
  const server = new Server({ ...config(), playlists: Object.entries(playlists).map(([id, more]) => ({ id, person: 'anna', status: 'aktiv', welt: '*', stil: '*', ...more })) })
  await openPage(server)
  const at = `?page=${++pages}`
  const [{ S, loadConfig }, lib] = [await import(`../../frontend/src/lib/state.svelte.js${at}`), await import(`../../frontend/src/lib/playlist.js${at}`)]
  await loadConfig()
  return { S, ...lib, get: (id) => S.config.playlists.find((p) => p.id === id) }
}
const mix = (more) => ({ type: 'mix', mix: { size: 30, ...more } })
/** every kind the server takes with “All × Everything” */
const FREE = {
  rules: { rules: [{ gt: { rating: 3 } }] }, fav: { fav: { days: 60 } }, review: { ...mix(), review: { period: 'month' } }, together: { person: 'home', together: ['anna', 'mia'] },
  radio: { ...mix(), radio: { seed: ['A'] } }, morning: { ...mix(), daytime: 'morning' }, unheard: { ...mix(), unheard: true }, heard: { heard: true },
  album: { ...mix(), album: true }, mixtape: { ...mix(), mixtape: true }, episodes: { ...mix(), episodes: true },
  examples: { ...mix(), examples: { like: [{ id: 's1' }] } }, instruments: { ...mix(), sound: { instruments: ['piano'] } },
  themes: { ...mix(), sound: { themes: ['film'] } }, taste: mix({ flavor: 'geschmack' }),
}

test('“All × Everything” is right for playlists that choose on their own', async () => {
  const { everythingOk } = await page({})
  for (const [kind, p] of Object.entries(FREE)) assert.equal(everythingOk(p), true, kind)
  for (const p of [{}, mix(), mix({ flavor: 'hits' }), { mix: { flavor: 'geschmack' } }, { hits: true }, { ...mix(), sound: { moods: ['calm'] } }]) assert.equal(everythingOk(p), false, JSON.stringify(p))
})

test('a deleted music world: special mixes stay what they are, only playlists without another world go', async () => {
  const kinds = Object.fromEntries(Object.entries(FREE).filter(([k]) => k !== 'rules').map(([k, p]) => [k, { ...p, welt: 'folk' }]))
  const { S, get, onlyInWelt, dropWelt } = await page({
    ...kinds, plain: { welt: 'folk' }, vibe: { welt: ['folk'], stil: 'calm' }, two: { welt: ['folk', 'rock'] }, paused: { welt: 'folk', status: 'pausiert' },
    gone: { welt: 'folk', status: 'papierkorb' }, other: { welt: 'rock' }, all: { ...FREE.taste },
  })
  const going = onlyInWelt('folk').map((p) => p.id)
  assert.deepEqual(going, [...Object.keys(kinds), 'plain', 'vibe', 'paused'])   // what the question before deleting says
  S.config.playlists.forEach((p) => dropWelt(p, 'folk'))
  assert.deepEqual(S.config.playlists.filter((p) => p.status === 'papierkorb' && p.id !== 'gone').map((p) => p.id), going)
  for (const k of Object.keys(kinds)) assert.deepEqual([get(k).welt, get(k).stil], ['*', '*'], k)
  assert.deepEqual(['plain', 'vibe', 'paused', 'gone'].map((id) => get(id).stil), ['party', 'calm', 'party', 'party'])
  assert.deepEqual([get('two').welt, get('two').status, get('other').welt, get('all').status], ['rock', 'aktiv', 'rock', 'aktiv'])
  S.config.stile = []   // every vibe deleted: nothing to give it, the server says what is wrong
  dropWelt(get('other'), 'rock')
  assert.deepEqual([get('other').status, get('other').stil], ['papierkorb', '*'])
})

test('a deleted vibe: special mixes get no music world', async () => {
  const { S, get, dropStil } = await page({ morning: { ...FREE.morning, stil: 'calm' }, taste: { ...FREE.taste, stil: 'calm' }, plain: { stil: 'calm' }, folk: { stil: 'calm', welt: 'folk' }, other: { stil: 'party' } })
  S.config.playlists.forEach((p) => dropStil(p, 'calm'))
  assert.deepEqual(['morning', 'taste', 'plain', 'folk', 'other'].map((id) => [get(id).status, get(id).welt, get(id).stil].join(' ')),
    ['papierkorb * *', 'papierkorb * *', 'papierkorb rock *', 'papierkorb folk *', 'aktiv * party'])
})

test('“What everyone likes” with one person left becomes a mix by taste – unless it chooses on its own', async () => {
  const { S, get, fixTogether } = await page({
    all: { person: 'home', together: ['anna', 'mia'] }, morning: { ...FREE.morning, person: 'home', together: ['anna', 'mia'] },
    folk: { person: 'home', welt: 'folk', together: ['anna', 'mia'] }, three: { person: 'home', together: ['anna', 'mia', 'niklas'] },
  })
  S.config.personen = S.config.personen.filter((x) => x.id !== 'mia')
  S.config.playlists.forEach((p) => fixTogether(p))
  assert.deepEqual([get('all').type, get('all').mix.flavor, get('all').together], ['mix', 'geschmack', undefined])
  assert.deepEqual([get('morning').mix.flavor, get('folk').mix, get('folk').together], [undefined, undefined, undefined])
  assert.deepEqual([...get('three').together], ['anna', 'niklas'])
})
