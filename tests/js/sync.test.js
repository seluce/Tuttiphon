// Saving and reloading while others change the configuration too (frontend/src/lib/sync.js). node --test tests/js
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { arrived, changesOf, mergeInto, sendApart, withOthers } from '../../frontend/src/lib/sync.js'

const clone = (x) => JSON.parse(JSON.stringify(x))
const config = () => ({
  version: 2, settings: { limit: 100, notify: { enabled: false } }, dismissed: ['a'], ignored: [],
  welten: [{ id: 'rock', name: 'Rock', artists: ['A', 'B'] }], stile: [{ id: 'calm', name: 'Calm' }],
  personen: [{ id: 'anna', name: 'Anna', likes: {} }, { id: 'jonas', name: 'Jonas' }],
  playlists: [{ id: 'one', name: 'One', person: 'anna' }, { id: 'two', name: 'Two', person: 'jonas', limit: 5 }],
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
  now.playlists.push({ id: 'new', person: 'anna' })
  now.personen.splice(1, 1)
  now.welten[0].artists = ['B', 'C']
  now.settings.limit = 50
  now.dismissed.push('b')
  assert.deepEqual(changesOf(config(), now), {
    playlists: { items: [{ item: now.playlists[1], fields: { name: true, limit: true } }, { item: { id: 'new', person: 'anna' }, after: 'two' }], deleted: [] },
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
  theirs.playlists.splice(1, 0, { id: 'phone', person: 'anna' })
  theirs.welten[0].artists = ['B', 'Server']
  theirs.settings.limit = 7
  theirs.dismissed = ['c']
  merged(config(), mine, theirs)
  assert.deepEqual(mine.playlists, [{ id: 'one', name: 'Mine', person: 'anna', file: 'one.nsp' }, { id: 'phone', person: 'anna' },
    { id: 'two', name: 'Two', person: 'jonas' }])
  assert.equal(mine.playlists[0], one)   // open sheets hold on to the objects
  assert.equal(mine.playlists[2], two)
  assert.deepEqual(mine.welten[0].artists, ['B', 'Server', 'Mine'])
  assert.equal(mine.settings.limit, 7)
  assert.deepEqual(mine.dismissed, ['c'])
  assert.deepEqual(changesOf(theirs, mine), {   // still to be sent: only the own changes
    playlists: { items: [{ item: mine.playlists[0], fields: { name: true } }], deleted: [] },
    welten: { items: [{ item: mine.welten[0], fields: { artists: { add: ['Mine'], remove: [] } } }], deleted: [] },
  })
})

test('names added on both sides stay, in whatever order the server has them', () => {
  const [base, mine, theirs] = [config(), config(), config()]   // base: as after a save of "Mine", …
  for (const c of [base, mine]) c.welten[0].artists = ['A', 'B', 'Mine']
  theirs.welten[0].artists = ['A', 'B', 'Theirs', 'Mine']   // … before which someone else had added a name
  mine.welten[0].artists = ['B', 'Mine', 'Next']
  merged(base, mine, theirs)
  assert.deepEqual(mine.welten[0].artists, ['B', 'Theirs', 'Mine', 'Next'])
  assert.deepEqual(changesOf(theirs, mine).welten.items[0].fields, { artists: { add: ['Next'], remove: ['A'] } })
})

test('the order of the fields is no change, that of a list is one', () => {
  const base = config()
  base.playlists[1].mix = { size: 40, every: 'day' }
  const mine = clone(base)
  const { limit, mix, ...rest } = mine.playlists[1]
  mine.playlists[1] = { ...rest, mix: { every: mix.every, size: mix.size }, limit }   // as after setting the limit anew
  assert.deepEqual(changesOf(base, mine), {})
  const theirs = clone(base)
  theirs.playlists[1].name = 'Theirs'
  merged(base, mine, theirs)
  assert.equal(mine.playlists[1].name, 'Theirs')
  merged(theirs, mine, { ...theirs, playlists: [theirs.playlists[0]] })   // deleted elsewhere for good
  assert.deepEqual(names(mine), ['one'])
})

test('an open section of the settings keeps its object', () => {
  const base = config()
  base.settings.notify = { enabled: false, topic: 'x', times: { from: 8, to: 20 } }
  const mine = clone(base)
  const { notify } = mine.settings
  const { times } = notify
  delete notify.topic   // emptied: the server fills in the default
  notify.enabled = true
  const theirs = clone(base)
  Object.assign(theirs.settings.notify, { topic: 'default', times: { from: 9, to: 20 } })
  merged(clone({ ...base, settings: { ...base.settings, notify: { ...base.settings.notify, topic: undefined } } }), mine, theirs)
  assert.equal(mine.settings.notify, notify)
  assert.equal(notify.times, times)
  assert.deepEqual(notify, { enabled: true, topic: 'default', times: { from: 9, to: 20 } })
  assert.deepEqual(Object.keys(changesOf(theirs, mine).settings.fields), ['notify'])
})

test('an editor with a copy of a playlist changes only what was changed in it', () => {
  const before = { id: 'one', name: 'One', person: 'anna', mix: { size: 40 }, excludeArtists: ['A'], sort: 'neu' }
  const copy = { ...clone(before), mix: { size: 30 }, excludeArtists: ['A', 'Mine'] }
  delete copy.sort
  const now = { ...clone(before), name: 'Renamed', status: 'pausiert', minRating: 4, excludeArtists: ['Theirs'] }
  assert.deepEqual(withOthers(copy, before, now), { id: 'one', name: 'Renamed', person: 'anna', mix: { size: 30 },
    excludeArtists: ['Theirs', 'Mine'], status: 'pausiert', minRating: 4 })
  assert.deepEqual(copy.excludeArtists, ['A', 'Mine'])
})

test('switched to the builder while others change the playlist: only the own fields are sent', () => {
  const base = config()
  base.playlists[1].rules = [{ is: { genre: 'Rock' } }]
  const mine = clone(base)
  const [opened, copy] = [clone(mine.playlists[1]), clone(mine.playlists[1])]
  const server = clone(base)
  server.playlists[1].status = 'pausiert'
  merged(base, mine, server)   // the page takes it over while the editor is open
  const q = withOthers(copy, opened, mine.playlists[1])   // the editor opens anew with this one
  delete q.rules
  q.welt = 'rock'
  const reopened = clone(mine.playlists[1])
  const then = clone(server)
  then.playlists[1].limit = 9
  merged(server, mine, then)
  mine.playlists[1] = withOthers(q, reopened, mine.playlists[1])
  assert.deepEqual(changesOf(then, mine).playlists.items[0].fields, { rules: true, welt: true })
})

test('a save without an answer: what the server took over counts as sent', () => {
  const base = config()
  const sent = config()
  sent.playlists.push({ id: 'new', person: 'anna' })
  sent.playlists.shift()
  sent.playlists[0].name = 'Second'
  delete sent.playlists[0].limit
  sent.welten[0].artists = ['A', 'C']
  sent.settings.limit = 50
  sent.dismissed = ['b']
  assert.deepEqual(changesOf(arrived(base, sent, config()), config()), {})   // it did not arrive
  const server = clone(sent)   // it did – and someone else added something since
  server.playlists.push({ id: 'phone' })
  server.welten[0].artists.push('D')
  server.dismissed.push('d')
  const undone = config()
  const known = arrived(base, sent, server)
  mergeInto(undone, clone(undone), known, server)
  assert.deepEqual(names(undone), ['one', 'two', 'phone'])
  assert.deepEqual(undone.welten[0].artists, ['A', 'D', 'B'])
  assert.deepEqual(undone.dismissed, ['d', 'a'])
  const changes = changesOf(server, undone)
  assert.deepEqual(changes.playlists, { items: [{ item: undone.playlists[0], after: null }, { item: undone.playlists[1], fields: { name: true, limit: true } }], deleted: ['new'] })
  assert.deepEqual([changes.settings.item, changes.dismissed], [{ limit: 100 }, { add: ['a'], remove: ['b'] }])
})

test('sent apart: what is refused is left, what needs another one gets a second try', async () => {
  const now = config()
  now.personen[1].name = 'New'
  now.welten.push({ id: 'jazz' })
  now.playlists[0].welt = 'gone'
  now.playlists.pop()
  now.settings.limit = 50
  now.dismissed = []
  const sent = []
  const refused = await sendApart(changesOf(config(), now), async (changes) => {
    const [kind] = Object.keys(changes)
    if (kind === 'playlists' && changes.playlists.items.length) throw new Error('unknown world')
    if (kind === 'personen' && !sent.includes('playlists')) throw new Error('still has a playlist')
    sent.push(kind)
  })
  assert.deepEqual(refused.map((x) => [x.kind, x.id]), [['playlists', 'one']])
  assert.deepEqual(sent, ['dismissed', 'settings', 'welten', 'playlists', 'personen'])   // hidden before deleted (config.merge_server_fields)
  await assert.rejects(sendApart(changesOf(config(), now), async () => { throw Object.assign(new Error('gone'), { offline: true }) }), { offline: true })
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
  server.playlists.push({ id: 'phone' })      // Anna adds one on the phone
  merged(sent, before, server)
  assert.deepEqual(names(before), ['one', 'two', 'phone'])
  assert.deepEqual(changesOf(server, before), { playlists: { items: [{ item: before.playlists[0], after: null }], deleted: [] } })
})
