// Saving and reloading while others change the configuration too (frontend/src/lib/sync.js). node --test tests/js
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { changesOf, mergeInto } from '../../frontend/src/lib/sync.js'

const clone = (x) => JSON.parse(JSON.stringify(x))
const config = () => ({
  version: 2, settings: { limit: 100, notify: { enabled: false } }, dismissed: ['a'], ignored: [],
  welten: [{ id: 'rock', name: 'Rock', artists: ['A', 'B'] }], stile: [{ id: 'calm', name: 'Calm' }],
  personen: [{ id: 'iris', name: 'Iris', likes: {} }, { id: 'jonas', name: 'Jonas' }],
  playlists: [{ id: 'one', name: 'One', person: 'iris' }, { id: 'two', name: 'Two', person: 'jonas', limit: 5 }],
})
const names = (cfg, kind = 'playlists') => cfg[kind].map((x) => x.id)
/** merge() as the page does it: `mine` changed since base, the server says `theirs` */
const merged = (base, mine, theirs) => { mergeInto(mine, clone(mine), base, theirs); return mine }

test('nothing changed: nothing is sent, nothing is touched', () => {
  assert.deepEqual(changesOf(config(), config()), {})
  const mine = config()
  const before = mine.playlists[0]
  assert.deepEqual(merged(config(), mine, config()), config())
  assert.equal(mine.playlists[0], before)
})

test('only what was changed is sent', () => {
  const now = config()
  now.playlists[1].name = 'Second'
  delete now.playlists[1].limit
  now.playlists.push({ id: 'new', person: 'iris' })
  now.personen.splice(1, 1)
  now.welten[0].artists = ['B', 'C']
  now.settings.limit = 50
  now.dismissed.push('b')
  assert.deepEqual(changesOf(config(), now), {
    playlists: { items: [{ item: now.playlists[1], fields: { name: true, limit: true } }, { item: { id: 'new', person: 'iris' }, after: 'two' }], deleted: [] },
    personen: { items: [], deleted: ['jonas'] },
    welten: { items: [{ item: now.welten[0], fields: { artists: { add: ['C'], remove: ['A'] } } }], deleted: [] },
    settings: { item: { limit: 50 }, fields: { limit: true } },
    dismissed: { add: ['b'], remove: [] },
  })
})

test('names in another order are sent as a whole', () => {
  const now = config()
  now.welten[0].artists = ['B', 'A']
  assert.deepEqual(changesOf(config(), now).welten.items[0].fields, { artists: true })
})

test('what others changed arrives – what was changed here stays', () => {
  const mine = config()
  const [one, two] = mine.playlists
  mine.playlists[0].name = 'Mine'
  mine.welten[0].artists.push('Mine')
  const theirs = config()
  Object.assign(theirs.playlists[0], { name: 'Theirs', file: 'one.nsp' })
  delete theirs.playlists[1].limit
  theirs.playlists.splice(1, 0, { id: 'phone', person: 'iris' })
  theirs.welten[0].artists = ['B', 'Server']
  theirs.settings.limit = 7
  theirs.dismissed = ['c']
  merged(config(), mine, theirs)
  assert.deepEqual(mine.playlists, [{ id: 'one', name: 'Mine', person: 'iris', file: 'one.nsp' }, { id: 'phone', person: 'iris' },
    { id: 'two', name: 'Two', person: 'jonas' }])
  assert.equal(mine.playlists[0], one)   // open sheets hold on to the objects
  assert.equal(mine.playlists[2], two)
  assert.deepEqual(mine.welten[0].artists, ['B', 'Mine', 'Server'])
  assert.equal(mine.settings.limit, 7)
  assert.deepEqual(mine.dismissed, ['c'])
  assert.deepEqual(changesOf(theirs, mine), {   // still to be sent: only the own changes
    playlists: { items: [{ item: mine.playlists[0], fields: { name: true } }], deleted: [] },
    welten: { items: [{ item: mine.welten[0], fields: { artists: true } }], deleted: [] },
  })
})

test('deleted elsewhere goes, unless it was changed here', () => {
  const mine = config()
  mine.playlists[1].name = 'Still needed'
  const theirs = { ...config(), playlists: [] }
  merged(config(), mine, theirs)
  assert.deepEqual(names(mine), ['two'])
  assert.deepEqual(changesOf(theirs, mine).playlists.items, [{ item: mine.playlists[1 - 1], after: null }])
})

test('deleted here stays deleted, new here stays', () => {
  const mine = config()
  mine.playlists.shift()
  mine.playlists.push({ id: 'new' })
  merged(config(), mine, config())
  assert.deepEqual(names(mine), ['two', 'new'])
})

test('undo brings back what was deleted – and leaves what others added meanwhile', () => {
  const before = config()                     // remembered by snapshot()
  const sent = config()
  sent.playlists.shift()                      // deleted and saved: this is the base now
  const server = clone(sent)
  server.playlists.push({ id: 'phone' })      // Iris adds one on the phone
  merged(sent, before, server)
  assert.deepEqual(names(before), ['one', 'two', 'phone'])
  assert.deepEqual(changesOf(server, before), { playlists: { items: [{ item: before.playlists[0], after: null }], deleted: [] } })
})
