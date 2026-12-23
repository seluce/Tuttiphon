// The state of the page (frontend/src/lib/state.svelte.js, api.js, account.js): what happens to changes, runs and data
// when the server is away, refuses something or answers late. node --test tests/js
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { Server, gone, hide, openPage, settle, tick } from './page.js'

const config = () => ({
  version: 2, settings: { limit: 100, lyrics: { fetch: true, retryDays: 30 } }, dismissed: [], ignored: [],
  welten: [{ id: 'rock', name: 'Rock', artists: ['A'] }, { id: 'jazz', name: 'Jazz', artists: ['B'] }], stile: [],
  personen: [{ id: 'anna', name: 'Anna' }],
  playlists: ['one', 'two', 'three'].map((id) => ({ id, name: id, person: 'anna', welt: 'rock', excludeArtists: ['Z'] })),
})
const stored = (server, id) => server.config.playlists.find((p) => p.id === id)
/** Save what was changed on the page now. */
const saved = async (state) => { state.changed(); await state.save(); await settle() }
const run = (startedAt, more = {}) => ({ running: false, name: 'Update everything', steps: ['analyse', 'playlists'], results: { playlists: 'ok' },
  startedAt, finishedAt: '22.12.2026 01:10', auto: { due: null }, ...more })
const poll = async (state) => { await state.pollTask(); await settle() }

test('an answer that breaks off counts as no connection – nothing disappears', async () => {
  const server = new Server(config())
  const { state } = await openPage(server)
  await poll(state)
  for (const body of ['{"playlists": [{"id"', '<html>Please sign in to the Wi-Fi</html>', '']) {
    server.on('/api/config', () => new Response(body))
    server.change((c) => { c.settings.limit++ })
    await poll(state)
    assert.equal(state.S.config.playlists.length, 3)
    await assert.rejects(state.loadConfig(), { offline: true, status: 0 })
  }
  server.off('/api/config')
  await poll(state)
  assert.equal(state.S.config.settings.limit, 103)
})

test('changes from an outage: only what the server refuses is discarded', async () => {
  const server = new Server(config())
  const { state, overlay } = await openPage(server)
  server.on('/api/config', gone)
  state.findPl('one').name = 'First'
  state.S.config.settings.limit = 50
  state.S.config.playlists.push({ id: 'new', name: 'Jazz mix', person: 'anna', welt: 'jazz' })
  await saved(state)
  assert.equal(state.S.offline, true)
  state.findPl('two').excludeArtists.push('Q')
  server.change((c) => { c.welten.pop() })   // someone deletes the music world of the new playlist
  server.off('/api/config')
  await state.loadStatus()   // back
  await state.save()
  assert.equal(stored(server, 'one').name, 'First')
  assert.deepEqual(stored(server, 'two').excludeArtists, ['Z', 'Q'])
  assert.equal(server.config.settings.limit, 50)
  assert.equal(stored(server, 'new'), undefined)
  assert.deepEqual(JSON.parse(JSON.stringify(state.S.config)), server.config)   // the page shows what is stored
  assert.match(overlay.O.toast.msg, /unknown world\/vibe – discarded: Jazz mix$/)
  server.asked()
  await saved(state)   // nothing is left over
  assert.equal(server.config.playlists.length, 3)
})

test('a refused change goes, one made meanwhile stays', async () => {
  const server = new Server(config())
  const { state, overlay } = await openPage(server)
  const one = state.findPl('one')
  one.welt = 'gone'
  server.on('/api/config', ({ method }) => { if (method === 'PUT') state.findPl('two').name = 'Second' })
  await saved(state)
  server.off('/api/config')
  assert.match(overlay.O.toast.msg, /the last change was discarded/)
  assert.equal(state.findPl('one'), one)   // open pages hold on to it
  assert.equal(one.welt, 'rock')
  await saved(state)
  assert.deepEqual([stored(server, 'one').welt, stored(server, 'two').name], ['rock', 'Second'])
})

test('the own person counts as soon as it is saved – also after its account changed', async () => {
  const server = new Server(config())
  const { state } = await openPage(server)
  server.on('/api/me', () => Response.json({ user: 'niklas', role: 'admin', own: server.config.personen.find((p) => p.user === 'niklas')?.id ?? null }))
  state.S.config.personen.push({ id: 'nik', name: 'Niklas', user: 'niklas' })   // “New person” for the account signed in
  await saved(state)
  assert.equal(state.myPerson()?.id, 'nik')
  assert.equal(state.defaultOwner().id, 'nik')
  server.asked()
  state.findPerson('nik').name = 'Nik'
  await saved(state)
  assert.ok(!server.asked().includes('GET /api/me'))   // only when it can have changed
  state.findPerson('nik').user = 'carl'
  await saved(state)
  assert.equal(state.myPerson(), null)
})

test('changes go to an address an older server does not have – back at 2.6.0 nothing is lost', async () => {
  const server = new Server(config())
  const { state, overlay } = await openPage(server)
  server.asked()
  state.findPl('one').status = 'pausiert'
  await saved(state)
  assert.deepEqual(server.asked().filter((x) => x.startsWith('PUT')), ['PUT /api/config/changes'])
  assert.equal(stored(server, 'one').status, 'pausiert')
  server.on('/api/config/changes', () => Response.json({ error: 'not found' }, { status: 404 }))   // the older one
  state.findPl('two').status = 'pausiert'
  await saved(state)
  assert.deepEqual(server.asked().filter((x) => x.startsWith('PUT')), ['PUT /api/config/changes'])
  assert.match(overlay.O.toast.msg, /not found/)
  assert.deepEqual(state.S.config.playlists.map((p) => p.status), ['pausiert', undefined, undefined])   // as stored
})

test('undone after a save whose answer got lost: it does not come back', async () => {
  const server = new Server(config())
  const { state } = await openPage(server)
  state.snapshot()
  state.S.config.playlists.push({ id: 'mistake', name: 'By mistake', person: 'anna', welt: 'rock' })
  state.findPl('two').name = 'Wrong'
  server.on('/api/config', ({ method, body }) => { if (method === 'PUT') server.put(body); return gone() })
  await saved(state)
  assert.equal(stored(server, 'two').name, 'Wrong')   // it did arrive
  await state.undo()
  server.off('/api/config')
  await state.loadStatus()
  await state.save()
  await poll(state)
  for (const cfg of [server.config, state.S.config]) {
    assert.deepEqual(cfg.playlists.map((p) => p.name), ['one', 'two', 'three'])
  }
})

test('a run that ended while the page was hidden: everything is loaded again, without a message', async () => {
  const server = new Server(config())
  const { state, overlay } = await openPage(server)
  server.task = run(1000.5)
  state.startPolling()
  await settle()
  hide(true)
  hide(false)
  await settle()
  assert.equal(state.S.done, 0)   // nothing happened
  hide(true)
  server.task = run(2000.5)   // the same minute as before
  server.asked()
  hide(false)
  await settle()
  const asked = server.asked()
  for (const path of ['/api/library', '/api/playlists', '/api/history']) assert.ok(asked.includes(`GET ${path}`), path)   // (no refresh=1)
  assert.equal(state.S.done, 1)
  assert.equal(overlay.O.toast, null)
})

test('a run seen to its end says how it went – not after a restart in the middle of it', async () => {
  const server = new Server(config())
  const { state, overlay } = await openPage(server)
  const watch = async (end) => {
    server.task = run(3000.5, { running: true, results: {} })
    await poll(state)
    server.task = end
    await poll(state)
    return overlay.O.toast?.msg
  }
  assert.equal(await watch(new Server(config()).task), undefined)
  assert.equal(state.S.done, 1)
  assert.equal(await watch(run(3000.5)), 'Update everything – done ✓')
  assert.equal(state.S.done, 2)
})

test('an older answer about the run does not count after a newer one', async () => {
  const server = new Server(config())
  const { state, overlay } = await openPage(server)
  server.task = run(1000.5)
  await poll(state)
  let late
  server.on('/api/task', ({ url }) => (url.startsWith('/api/task?') && !late ? new Promise((done) => { late = () => done(server.answer('/api/task')) }) : null))
  state.pollTask()
  await settle()
  const old = server.task
  server.task = run(2000.5, { running: true, results: {} })
  await poll(state)
  assert.equal(state.S.running, true)
  server.task = old
  late()
  await settle()
  assert.equal(state.S.running, true)
  assert.equal(overlay.O.toast, null)
})

test('an answer that never comes after a run does not hold up polling', async () => {
  const server = new Server(config())
  const { state } = await openPage(server)
  server.task = run(1000.5, { running: true })
  await poll(state)
  server.on('/api/library', () => new Promise(() => {}))
  server.task = run(1000.5)
  state.pollTask()
  await settle()
  server.asked()
  server.task = run(2000.5, { running: true })
  tick(4000)
  await settle()
  assert.ok(server.asked().includes('GET /api/task?since=0'))
  assert.equal(state.S.running, true)
  assert.equal(state.S.done, 0)
  tick(120000)   // given up: the pages reload their data all the same
  await settle()
  assert.equal(state.S.done, 1)
})

test('library and playlists that could not be loaded are asked for again once Navidrome answers', async () => {
  const server = new Server(config())
  const { state } = await openPage(server)
  let ok = false
  const away = () => (ok ? null : Response.json({ error: 'Navidrome cannot be reached' }, { status: 502 }))
  server.on('/api/library', away)
  server.on('/api/playlists', away)
  server.on('/api/status', () => Response.json({ version: '1', navidrome: { ok } }))
  await Promise.allSettled([state.loadLibrary(), state.loadPlaylists()])
  await state.loadStatus()
  await settle()
  server.asked()
  ok = true
  await state.loadStatus()
  await settle()
  assert.deepEqual(server.asked().sort(), ['GET /api/library', 'GET /api/playlists', 'GET /api/status'])
  assert.equal(state.S.library.artistCount.get('A'), 3)
  await state.loadStatus()
  await settle()
  assert.deepEqual(server.asked(), ['GET /api/status'])   // once is enough
})

test('after a restart the live log starts over, however many lines it has by then', async () => {
  const server = new Server(config())
  const { state } = await openPage(server)
  const lines = (n, text) => Array.from({ length: n }, (_, i) => ({ n: i + 1, t: '01:00:00', text }))
  const shown = () => [...new Set(state.S.logLines.map((x) => x.text))].concat(state.S.logLines.length)
  let last = 0
  for (const count of [5, 3, 8]) {
    last++
    server.task = run(null, { startedAt: null, logId: last })
    server.lines = lines(count, `start ${last}`)
    await poll(state)
    if (last > 1) await poll(state)
    assert.deepEqual(shown(), [`start ${last}`, count])
  }
  server.lines.push({ n: 9, t: '01:00:01', text: 'start 3' })
  await poll(state)
  assert.deepEqual(shown(), ['start 3', 9])
})

test('a change made while the configuration is loaded again stays, on the page and on the server', async () => {
  const server = new Server(config())
  const { state } = await openPage(server)
  const settings = state.S.config.settings
  let answer
  server.on('/api/config', ({ method }) => (method === 'GET' && !answer ? new Promise((done) => { answer = () => done(server.answer('/api/config', 'GET')) }) : null))
  settings.language = 'fr'
  state.changed()
  const reloaded = state.reloadConfig()
  await settle()
  assert.equal(server.config.settings.language, 'fr')   // saved first
  server.change((c) => { c.welten[0].name = 'Roche' })   // the server renames something for it
  settings.limit = 77
  state.changed()
  tick(450)
  await settle()
  answer()
  await reloaded
  await settle()
  for (const cfg of [server.config, state.S.config]) assert.deepEqual([cfg.settings.limit, cfg.welten[0].name], [77, 'Roche'])
  assert.equal(state.S.config.settings, settings)
  server.on('/api/config', gone)
  await assert.rejects(state.reloadConfig(), { offline: true })   // the page that asked for it says so
  server.off('/api/config')
  settings.limit = 78
  await saved(state)   // and saving goes on
  assert.equal(server.config.settings.limit, 78)
})

test('a failed run promises another try only when one follows', async () => {
  const server = new Server(config())
  const { state, overlay } = await openPage(server)
  let at = 1000.5
  const said = async (steps, more) => {
    overlay.hideToast()
    server.task = run(++at, { steps, running: true, results: {} })
    await poll(state)
    server.task = run(at, { steps, name: 'Applying', results: Object.fromEntries(steps.map((s) => [s, 'fehler'])), ...more })
    await poll(state)
    return overlay.O.toast?.msg
  }
  const apply = ['playlists', 'scan']
  for (const [role, over] of [['admin', 'Applying – not everything worked. The history shows the details.'], ['user', 'Your changes are not in Navidrome yet.']]) {
    state.S.me = { user: 'niklas', role, own: null }
    assert.equal(await said(['scan'], { again: false }), over)
    assert.equal(await said(apply, { again: true }), 'Your changes are not in Navidrome yet – Tuttiphon tries again by itself.')
    assert.equal(await said(apply, { again: true }), undefined)   // once is enough
    assert.equal(await said(apply, { again: false }), over)   // the last try
    assert.match(await said(apply, { again: true }), /tries again by itself/)   // another day
    assert.match(await said(apply, { results: { playlists: 'ok', scan: 'ok' } }), role === 'admin' ? /^Applying – done/ : /now in Navidrome/)
  }
  assert.equal(await said(['analyse'], { again: false }), undefined)   // users only hear about their changes
})

test('the notice that changes are missing goes with the run that brings them, also one nobody saw or a longer one', async () => {
  const apply = ['playlists', 'scan']
  const ok = { playlists: 'ok', scan: 'ok' }
  const failed = { playlists: 'ok', scan: 'fehler' }
  const missing = /tries again by itself/
  for (const role of ['admin', 'user']) {
    const server = new Server(config())
    const { state, overlay } = await openPage(server)
    state.S.me = { user: 'anna', role, own: 'anna' }
    const now = () => overlay.O.toast?.msg ?? ''
    let at = 1000.5
    let list = {}
    server.on('/api/playlists', () => Response.json({ playlists: [{ id: 'one', state: 'aktuell' }], handmade: [], orphans: [], ...list }))
    const over = async (steps, results, { seen = true, due = null } = {}) => {
      at++
      if (seen) {
        server.task = run(at, { steps, running: true, results: {} })
        await poll(state)
      }
      server.task = run(at, { steps, results, again: due != null, auto: { due } })
      await poll(state)
    }
    const fails = async () => {
      overlay.hideToast()
      await over(apply, failed, { due: 120 })
      assert.match(now(), missing)   // also after an earlier outage
    }
    await poll(state)
    for (const [steps, results] of [[apply, ok], [['analyse', ...apply], { analyse: 'ok', ...ok }], [['lyrics'], { lyrics: 'ok' }]]) {   // the last: the rest of a paused run
      await fails()
      await over(steps, results, { seen: false })
      assert.equal(now(), '')
      if (role === 'admin') continue   // reads how every run went
      await fails()
      await over(steps, results)
      assert.doesNotMatch(now(), missing)
    }
    // still missing
    await fails()
    await over(['lyrics'], { lyrics: 'ok' }, { seen: false, due: 60 })   // the next try is still to come
    assert.match(now(), missing)
    await over(['analyse', ...apply], failed, { seen: false })
    assert.match(now(), missing)
    await over(apply, { playlists: 'ok', scan: 'abgebrochen' }, { seen: false })
    assert.match(now(), missing)
    for (list of [{ playlists: [{ id: 'one', state: 'geändert' }] }, { navidromeError: 'away' }]) {
      await over(apply, ok, { seen: false })
      assert.match(now(), missing)
    }
    list = {}
    await over(apply, { playlists: 'fehler', scan: 'ok' }, { seen: false, due: 120 })   // a playlist of someone else
    assert.equal(now() === '', role === 'user')
    overlay.toast('Not found', { error: true })
    await over(apply, ok, { seen: false })
    assert.equal(now(), 'Not found')   // another notice stays
  }
})

test('whoever applies by hand while Navidrome is away gets an answer every time', async () => {
  const server = new Server(config())
  const { state, overlay } = await openPage(server)
  const steps = ['playlists', 'scan']
  let at = 1000.5
  for (const press of [() => state.runTask(steps), () => state.runTask(steps), state.applyNow, state.applyNow]) {
    overlay.hideToast()
    server.task = run(++at, { steps, running: true, results: {} })
    await press()
    await settle()
    server.task = run(at, { steps, results: { playlists: 'ok', scan: 'fehler' }, again: true, auto: { due: 120 } })
    await poll(state)
    assert.match(overlay.O.toast?.msg ?? '', /tries again by itself/)
  }
})

test('one playlist cannot be written: only those it belongs to hear that their changes are missing', async () => {
  const server = new Server(config())
  server.config.playlists[1].person = 'ben'
  const { state, overlay } = await openPage(server)
  let at = 1000.5
  const said = async (who, states, results = { playlists: 'fehler', scan: 'ok' }) => {
    state.S.me = { user: who, role: 'user', own: who }
    server.on('/api/playlists', () => Response.json({ playlists: states.map((s, k) => ({ id: ['one', 'two', 'three'][k], state: s })), handmade: [], orphans: [] }))
    overlay.hideToast()
    server.task = run(++at, { steps: ['playlists', 'scan'], running: true, results: {} })
    await poll(state)
    server.task = run(at, { steps: ['playlists', 'scan'], results, again: Object.values(results).includes('fehler') })
    await poll(state)
    return overlay.O.toast?.msg
  }
  const states = ['aktuell', 'geändert', 'aktuell']
  assert.equal(await said('anna', states), undefined)   // nothing changed here
  state.findPl('one').name = 'First'
  await saved(state)
  assert.match(await said('anna', states), /now in Navidrome/)
  assert.equal(await said('anna', states), undefined)   // not again after every further try
  assert.match(await said('anna', ['geändert', 'geändert', 'aktuell']), /tries again by itself/)
  assert.match(await said('anna', states, { playlists: 'ok', scan: 'ok' }), /now in Navidrome/)
  assert.match(await said('ben', states), /tries again by itself/)
  assert.match(await said('ben', ['aktuell', 'fehler', 'aktuell'], { playlists: 'ok', scan: 'ok' }), /now in Navidrome/)
  assert.match(await said('ben', ['aktuell', 'fehler', 'aktuell']), /tries again by itself/)   // waits for an account
  await said('anna', states, { playlists: 'ok', scan: 'ok' })
  assert.match(await said('anna', states, { playlists: 'fehler', scan: 'fehler' }), /tries again by itself/)   // nothing has arrived
})

test('a user hears that the changes are in Navidrome from the run that brings them there', async () => {
  const server = new Server(config())
  const { state, overlay } = await openPage(server)
  state.S.me = { user: 'anna', role: 'user', own: 'anna' }
  let at = 1000.5
  const said = async (own, meanwhile = () => {}) => {
    server.on('/api/playlists', () => Response.json({ playlists: [{ id: 'one', state: own }], handmade: [], orphans: [] }))
    server.task = run(++at, { steps: ['playlists', 'scan'], running: true, results: {} })
    await poll(state)
    await meanwhile()
    overlay.hideToast()
    server.task = run(at, { steps: ['playlists', 'scan'], results: { playlists: 'ok', scan: 'ok' } })
    await poll(state)
    return overlay.O.toast?.msg
  }
  const change = (name) => { state.findPl('one').name = name; return saved(state) }
  assert.equal(await said('aktuell'), undefined)   // of someone else, or the daily refresh
  state.S.config.dismissed.push('tip')
  await saved(state)
  assert.equal(await said('aktuell'), undefined)   // nothing for Navidrome
  assert.equal(await said('geändert', () => change('Too late')), undefined)   // the playlists were written before
  assert.match(await said('aktuell'), /now in Navidrome/)
  assert.equal(await said('aktuell'), undefined)   // once
  const last = () => { state.findPl('one').name = 'Just now'; state.changed() }   // not even saved yet
  await change('Second')
  assert.equal(await said('aktuell', last), undefined)
  assert.match(await said('aktuell'), /now in Navidrome/)
  await change('Third')
  server.task = run(++at)   // brought by a run nobody saw here
  await poll(state)
  assert.equal(await said('aktuell'), undefined)   // … so this one is about someone else's
  await change('Fourth')
  const list = server.special.get('/api/playlists')
  let answer
  server.on('/api/playlists', () => new Promise((done) => { answer ??= () => done(list()) }))
  server.task = run(++at)
  await poll(state)
  server.off('/api/playlists')
  await change('Fifth')   // saved while the page still loads the list after that run
  answer()
  await settle()
  assert.match(await said('aktuell'), /now in Navidrome/)
})

test('“Undone” only when the server took it back, too', async () => {
  const server = new Server(config())
  const { state, overlay } = await openPage(server)
  const remove = async () => {
    state.snapshot()
    state.S.config.playlists.splice(0, 1)
    await saved(state)
    overlay.hideToast()
  }
  await remove()
  await state.undo()
  assert.equal(overlay.O.toast.msg, 'Undone')
  assert.ok(stored(server, 'one'))
  await remove()
  server.on('/api/config', ({ method }) => (method === 'PUT' ? Response.json({ error: 'not a useful playlist' }, { status: 400 }) : null))
  await state.undo()
  await settle()
  assert.match(overlay.O.toast.msg, /^Saving failed: not a useful playlist/)
  assert.equal(overlay.O.toast.error, true)
  assert.equal(state.findPl('one'), undefined)
  server.off('/api/config')
  await remove()   // “two”
  server.on('/api/config', gone)
  await state.undo()
  assert.match(overlay.O.toast.msg, /will be saved when it’s back/)
  assert.ok(state.findPl('two'))
  server.off('/api/config')
  await state.loadStatus()
  await state.save()
  assert.ok(stored(server, 'two'))
})

test('opened while Tuttiphon was away: an old interface loads the new one, the current one just goes on', async () => {
  const server = new Server(config())
  for (const path of ['/api/me', '/api/config']) {
    const { state } = await openPage(server)
    const late = async () => {
      server.on(path, gone)
      await assert.rejects(state.begin(), { offline: true })
      server.off(path)
    }
    await late()
    assert.equal(await state.begin(), true)   // only the connection was gone
    await late()
    server.on('/', gone)
    assert.equal(await state.begin(), true)   // cannot be told: better the old one than none
    server.off('/')
    server.build++   // an update
    assert.equal(location.reloads, 0)
    assert.equal(await state.begin(), false)
    assert.equal(location.reloads, 1)
  }
  const { state } = await openPage(server)
  assert.equal(await state.begin(), true)
  assert.deepEqual(server.asked(), ['GET /api/me', 'GET /api/config'])   // nothing more at a normal start
})

test('an error at the start is no outage: the page goes on once it is gone', async () => {
  const server = new Server(config())
  const { state } = await openPage(server)
  server.on('/api/config', () => Response.json({ error: 'broken' }, { status: 500 }))
  await assert.rejects(state.begin(), { status: 500 })
  server.off('/api/config')
  assert.equal(await state.begin(), true)
  assert.equal(location.reloads, 0)
})

test('signing out: without an answer of the server the page stays and says so', async () => {
  const server = new Server(config())
  const { account, overlay } = await openPage(server)
  for (const answer of [gone, () => new Response('Bad Gateway', { status: 502 }), () => Response.json({ error: 'broken' }, { status: 500 })]) {
    overlay.hideToast()
    server.on('/api/logout', answer)
    await account.logout()
    assert.equal(location.href, '/')
    assert.equal(overlay.O.toast.error, true)
  }
  server.off('/api/logout')
  await account.logout()
  assert.equal(location.href, '/login.html')
})
