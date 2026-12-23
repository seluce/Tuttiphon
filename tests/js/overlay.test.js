// Side sheets, dialogs and notices (frontend/src/lib/overlay.svelte.js): the back button, the focus and “Undo”. node --test tests/js
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { Server, openPage, settle } from './page.js'

const config = () => ({
  version: 2, settings: { limit: 100 }, dismissed: [], ignored: [], stile: [],
  welten: [{ id: 'rock', name: 'Rock', artists: ['A'] }],
  personen: [{ id: 'anna', name: 'Anna', likes: { artists: [] } }], playlists: [],
})

/** A page with an address and a back button: { overlay, state, go(hash), back() }. */
let pages = 900
async function page() {
  const server = new Server(config())
  await openPage(server)
  const entries = [{ state: null, href: '/#/personen' }]
  const heard = []
  const now = () => entries.at(-1)
  globalThis.location = { get href() { return now().href }, get hash() { return now().href.slice(1) } }
  globalThis.history = { get state() { return now().state }, pushState: (state) => entries.push({ ...now(), state }) }
  globalThis.addEventListener = (type, fn) => { if (type === 'popstate') heard.push(fn) }
  const say = () => heard.forEach((fn) => fn())
  const load = (name) => import(`../../frontend/src/lib/${name}?page=${pages}`)
  pages++
  const [overlay, state, tour] = [await load('overlay.svelte.js'), await load('state.svelte.js'), await load('tour.svelte.js')]
  state.S.me = { user: 'niklas', role: 'admin', own: null }
  await state.loadConfig()
  return { overlay, state, tour, server, go: (hash) => { entries.push({ state: null, href: `/${hash}` }) }, arrived: say, back: () => { entries.pop(); say() } }
}

test('the back button closes a dialog whose page is gone – nothing is deleted there', async () => {
  const { overlay, go, back } = await page()
  go('#/person/anna')
  const answer = overlay.confirmDialog('Delete Anna?', '', 'Delete', true)
  back()
  assert.equal(overlay.O.modal, null)
  assert.equal(await answer, false)
})

test('a dialog opened together with going to a page stays', async () => {
  const { overlay, go, arrived } = await page()
  go('#/person/anna')
  overlay.confirmDialog('Delete Anna?', '')
  arrived()   // the browser reports the new address only afterwards
  assert.ok(overlay.O.modal)
})

test('the back button closes a side sheet and the dialog on it, the page stays', async () => {
  const { overlay, back } = await page()
  overlay.openSheet({ title: 'Anna' })
  overlay.confirmDialog('Delete Anna?', '')
  back()
  assert.deepEqual([overlay.O.sheet, overlay.O.modal, location.href], [null, null, '/#/personen'])
})

test('after a side sheet the focus is back on what opened it, once the page can take it', async () => {
  const { overlay } = await page()
  const focused = []
  const button = (name) => ({ isConnected: true, focus() { focused.push(name) } })
  document.activeElement = button('edit')
  overlay.openSheet({ title: 'One' })
  overlay.closeSheet()
  assert.deepEqual(focused, [])   // the page is still inert
  await settle()
  assert.deepEqual(focused.splice(0), ['edit'])

  overlay.openSheet({ title: 'One' })
  document.activeElement = button('in the sheet')
  overlay.openSheet({ title: 'Two' })   // replaces it
  await settle()
  assert.deepEqual(focused, [])
  overlay.closeSheet()
  await settle()
  assert.deepEqual(focused.splice(0), ['edit'])

  overlay.openSheet({ title: 'One' })
  overlay.closeSheet()
  overlay.modal({ title: 'Sure?' })   // has the focus now
  await settle()
  assert.deepEqual(focused, [])
})

test('after a dialog the focus is back on what opened it – also when that was in a menu that closed for it', async () => {
  const { overlay, back } = await page()
  const focused = []
  const button = (name) => ({ isConnected: true, focus() { focused.push(name); document.activeElement = this } })
  document.activeElement = button('delete')
  const answer = overlay.confirmDialog('Delete Anna?', '')
  overlay.closeModal('cancel')
  assert.deepEqual(focused, [])
  await answer
  await settle()
  assert.deepEqual(focused.splice(0), ['delete'])

  document.activeElement = button('more')
  overlay.openSheet({ title: 'Menu' })
  document.activeElement = button('keep')   // in the menu
  overlay.closeSheet()
  overlay.confirmDialog('Keep this mix', '')
  await settle()
  assert.deepEqual(focused, [])   // the dialog has it
  overlay.closeModal('cancel')
  await settle()
  assert.deepEqual(focused.splice(0), ['more'])

  overlay.openSheet({ title: 'Edit' })
  document.activeElement = button('in the sheet')
  overlay.confirmDialog('Sure?', '')
  overlay.closeModal('cancel')
  await settle()
  assert.deepEqual(focused.splice(0), ['in the sheet'])   // the sheet is still open
  overlay.confirmDialog('Sure?', '')
  back()   // closes both
  await settle()
  assert.deepEqual(focused.splice(0), ['more'])
})

test('after a guide the focus is back on what started it, unless a tap gave it to something else', async () => {
  const { overlay, tour } = await page()
  const focused = []
  const button = (name) => ({ isConnected: true, focus() { focused.push(name) } })
  document.activeElement = button('?')
  overlay.openSheet({ title: 'Help' })
  document.activeElement = button('show me')
  tour.startGuide('welt')
  assert.equal(tour.tour.active, true)
  await settle()
  focused.splice(0)
  tour.endTour()
  await settle()
  assert.deepEqual(focused.splice(0), ['?'])
  tour.startGuide('welt')
  tour.endTour(false)
  await settle()
  assert.deepEqual(focused, [])
})

test('Tab stays in what covers the page', async () => {
  const { keepFocus } = await import('../../frontend/src/lib/focus.js')
  const field = (name, rest = {}) => ({ name, tabIndex: 0, getClientRects: () => [1], focus() { document.activeElement = this }, ...rest })
  const [close, start] = [field('close'), field('start')]
  const all = [close, field('off', { disabled: true }), start, field('hidden', { getClientRects: () => [] }), field('arrow', { tabIndex: -1 })]
  const box = { querySelectorAll: () => all, contains: (x) => x === box || all.includes(x) }
  const press = (at, shiftKey = false, key = 'Tab') => {
    let kept = false
    document.activeElement = at
    keepFocus({ key, shiftKey, preventDefault() { kept = true } }, box)
    return kept && document.activeElement.name
  }
  assert.equal(press(start), 'close')   // the arrow is not a stop: nothing comes after “start”
  assert.equal(press(close), false)   // the browser goes on by itself
  assert.equal(press(close, true), 'start')
  assert.equal(press(box, true), 'start')
  assert.equal(press(box), false)
  assert.equal(press(field('body')), 'close')   // what had the focus is gone
  assert.equal(press(start, false, 'a'), false)
})

test('“Undo” of a notice takes back the change it names – with the next change the notice goes', async () => {
  const { overlay, state } = await page()
  const { S } = state
  state.snapshot()
  S.config.welten[0].artists.push('B')
  state.changed()
  overlay.toast('B: Rock – added', { undo: true })
  state.snapshot()
  S.config.personen[0].likes.artists.push('B')   // a change without a notice of its own
  state.changed()
  assert.equal(overlay.O.toast, null)
  overlay.toast('Saved ✓')
  state.changed()
  assert.equal(overlay.O.toast.msg, 'Saved ✓')   // nothing to undo: it stays

  overlay.toast('Vibe added', { undo: true })
  S.config.settings.limit = 50   // not even a remembered state: “Undo” would take this back as well
  state.changed()
  assert.equal(overlay.O.toast, null)

  state.snapshot()
  S.config.personen[0].likes.artists = []
  state.changed()
  overlay.toast('Removed', { undo: true })
  overlay.O.toast.buttons[0].run()
  await settle()
  assert.deepEqual(JSON.parse(JSON.stringify([S.config.welten[0].artists, S.config.personen[0].likes.artists])), [['A', 'B'], ['B']])
})
