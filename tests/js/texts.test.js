// Texts of the interface in every language: counts with one, how the reader is addressed, American spelling, one word
// for one thing. The modules and components run through Vite as in the build – without a server and without a browser.
import { test, before, after } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync, readFileSync, readdirSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createServer } from 'vite'

const ROOT = fileURLToPath(new URL('../..', import.meta.url))
const SRC = join(ROOT, 'frontend/src')
const LANGS = ['de', 'fr', 'nl', 'es', 'it', 'pt', 'pl']

const cache = mkdtempSync(join(tmpdir(), 'tuttiphon-texts-'))
let vite, i18n, render
before(async () => {
  const page = { addEventListener() {} }   // what the modules touch of a browser while they load
  Object.assign(globalThis, { document: { documentElement: {}, ...page }, window: page, location: { hash: '', pathname: '/' }, ...page })
  vite = await createServer({ configFile: join(ROOT, 'vite.config.js'), root: join(ROOT, 'frontend'), cacheDir: cache, appType: 'custom', logLevel: 'error',
    server: { middlewareMode: true, hmr: false, ws: false, watch: null }, optimizeDeps: { noDiscovery: true } })
  i18n = await vite.ssrLoadModule('/src/lib/i18n.svelte.js')
  render = (await vite.ssrLoadModule('svelte/server')).render
})
after(async () => {
  await vite?.close()
  rmSync(cache, { recursive: true, force: true })
})

/** { language: what show() gives in it } – no-break spaces as normal ones */
async function inAll(show) {
  const out = {}
  for (const l of ['en', ...LANGS]) {
    await i18n.setLanguage(l)
    out[l] = show().replace(/\u00a0/g, ' ')
  }
  return out
}
const component = async (path) => (await vite.ssrLoadModule(`/src/${path}`)).default

test('history: what a run did, one of each and several', async () => {
  const { summaryText } = await vite.ssrLoadModule('/src/lib/history.js')
  const run = (n) => () => summaryText({ summary: { flac: { converted: n }, lyrics: { synced: n, deleted: n }, scan: { changed: n, deleted: n } } })
  const one = await inAll(run(1)), five = await inAll(run(5))
  assert.equal(one.en, '1 converted · 1 lyrics found · 1 lyrics tidied up · 1 adjusted in Navidrome · 1 removed from Navidrome')
  assert.equal(one.es, '1 convertido · 1 letra encontrada · 1 letra ordenada · 1 ajustada en Navidrome · 1 eliminada de Navidrome')
  assert.equal(five.es, '5 convertidos · 5 letras encontradas · 5 letras ordenadas · 5 ajustadas en Navidrome · 5 eliminadas de Navidrome')
  assert.equal(one.nl, '1 geconverteerd · 1 songtekst gevonden · 1 songtekst opgeruimd · 1 aangepast in Navidrome · 1 verwijderd uit Navidrome')
  assert.match(one.fr, /^Converti : 1 · .* · Retiré de Navidrome : 1$/)
  assert.match(five.pl, /^Skonwertowano: 5 · Znalezione teksty: 5 · /)
})

test('sentences with two counts: each word fits its count', async () => {
  const rows = await component('pages/stats/ArtistRows.svelte')
  const title = (plays, songs) => () => render(rows, { props: { list: [{ name: 'Anna', plays, songs }], titled: true } }).body.match(/ title="([^"]*)"/)[1]
  assert.deepEqual(await inAll(title(1, 1)), { en: 'Anna: 1 play from 1 song', de: 'Anna: 1 Wiedergabe aus 1 Song', fr: 'Anna : 1 écoute de 1 titre',
    nl: 'Anna: 1 keer gespeeld uit 1 nummer', es: 'Anna: 1 reproducción de 1 canción', it: 'Anna: 1 ascolto da 1 brano', pt: 'Anna: 1 reprodução de 1 música',
    pl: 'Anna – 1 odtworzenie, 1 piosenka' })
  const several = await inAll(title(12, 3))
  assert.equal(several.de, 'Anna: 12 Wiedergaben aus 3 Songs')
  assert.equal(several.pl, 'Anna – 12 odtworzeń, 3 piosenki')

  const takeover = await component('components/TakeoverChoice.svelte')
  const lines = await inAll(() => render(takeover, { props: { choice: {}, info: { originalCount: 1, mapping: { describe: 'X', count: 2 } } } }).body)
  assert.match(lines.en, />1 song · the rules stay/)
  assert.match(lines.fr, />1 titre · les règles[^]*>2 titres · avec des groupes/)
})

const files = readdirSync(SRC, { recursive: true }).filter((f) => /\.(svelte|js)$/.test(f) && !f.startsWith('locales'))

test('no t() with a count before bands, plays, stars, suggestions or tips – those need tn() or plural()', () => {
  // always several: the mixtape is made of different bands; bands of a world before and after a rebuild
  const several = ['This week: {n} songs by {bands} bands, around one of {pool} liked songs', '{before} → {after} bands']
  const found = files.flatMap((f) => [...readFileSync(join(SRC, f), 'utf8').matchAll(/(?<![\w.])t\('((?:[^'\\]|\\.)*\{(?!name)\w+\} (?:bands|plays|stars|suggestions|tips)\b(?:[^'\\]|\\.)*)'/g)]
    .map((m) => m[1]).filter((s) => !several.includes(s)).map((s) => `${f}: ${s}`))
  assert.deepEqual(found, [])
})

/** [[where, English, translation]] of a language – interface and server, every form of a count */
async function entries(l) {
  const out = []
  const put = (file, dict) => { for (const [en, v] of Object.entries(dict)) for (const x of typeof v === 'string' ? [v] : Object.values(v)) out.push([file, en, x]) }
  for (const f of readdirSync(join(SRC, 'locales', l))) if (f !== 'index.js') put(f, (await import(join(SRC, 'locales', l, f))).default)
  for (const f of readdirSync(join(ROOT, 'app/locales', l))) put(f, JSON.parse(readFileSync(join(ROOT, 'app/locales', l, f), 'utf8')))
  return out
}
const word = (...list) => new RegExp(`(?<!\\p{L})(?:${list.join('|')})(?!\\p{L})`, 'iu')

test('the reader is addressed the same way everywhere, German without gender forms', async () => {
  const wrong = { fr: word('tu', 'te', 'toi', 'ton', 'ta', 'tes', 't’\\p{L}+'), pt: word('tu', 'te', 'ti', 'teus?', 'tuas?', 'contigo'),
    de: /\p{L}:in(?!\p{L})|:innen|jede:r|(?:Administrator|Benutzer)in/u }
  for (const [l, rx] of Object.entries(wrong)) {
    assert.deepEqual((await entries(l)).filter(([, , x]) => rx.test(x)), [], l)
  }
})

test('English texts use American spelling', async () => {
  const british = /colour|favourite|behaviour|neighbour|catalogue|(?:cancell|labell)(?:ed|ing)|(?<!\p{L})(?:analys(?:ed?|ing)|centre[ds]?|grey)(?!\p{L})|(?:organ|recogn|real|normal|optim|synchron|summar|custom|personal)is(?:e|ing|ation)/iu
  assert.deepEqual([...new Set((await entries('de')).map(([, en]) => en).filter((en) => british.test(en)))], [])
})

test('one word for one thing in a language', async () => {
  const wrong = { es: [/\bbands?\b(?<!group.*)/i, word('grupos?')], pt: [/recap/i, word('retrospetivas?')], pl: [/mix/i, word('miks(?!uj)\\p{L}*')],
    nl: [/cover|music app/i, word('hoes', 'hoezen', 'muziekapps?')] }
  for (const [l, [english, rx]] of Object.entries(wrong)) {
    assert.deepEqual((await entries(l)).filter(([, en, x]) => english.test(en) && rx.test(x)), [], l)
  }
})

test('German texts quote the buttons and titles of the interface as they are', async () => {
  const all = (await entries('de')).filter(([file]) => file.endsWith('.js'))
  const label = Object.fromEntries(all.map(([, en, x]) => [en, x]))
  const plain = (s) => s.replace(/<[^>]+>/g, '').replace(/\u00ad/g, '')
  const other = ['Discovered for you']   // the name of the weekly mix – not the section of the home page
  const found = all.flatMap(([file, en, x]) => [...en.matchAll(/“([^”]+)”/g)].map((m) => m[1])
    .filter((q) => label[q] && !other.includes(q) && !plain(x).toLowerCase().includes(plain(label[q]).toLowerCase())).map((q) => `${file}: “${label[q]}” in ${x}`))
  assert.deepEqual(found, [])
})

test('without Deezer: the texts that take its place stay when the language changes', async () => {
  const shown = () => i18n.t('Deezer stars') + ' · ' + i18n.tn(2, 'Deezer: {found} found, {n} star set', 'Deezer: {found} found, {n} stars set', { found: 3 })
  i18n.withoutDeezer(true)
  const closed = await inAll(shown)
  i18n.withoutDeezer(false)
  assert.equal(closed.de, 'Sterne · Sterne: 3 Songs gefunden, 2 gesetzt')
  for (const [l, text] of Object.entries(closed)) assert.doesNotMatch(text, /Deezer/, l)
  for (const [l, text] of Object.entries(await inAll(shown))) assert.match(text, /Deezer.*Deezer/, l)
})
