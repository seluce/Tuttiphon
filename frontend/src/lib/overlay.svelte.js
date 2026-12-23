// Sheet, dialog (modal) and notice (toast) – one of each at a time, drawn in App.svelte.
//
// Content comes either as a snippet (defined in a component with {#snippet name()} … {/snippet} and
// simply passed as a value in <script>) or as a component with props:
//
//   openSheet({ title: t('Edit'), body: editorBody, foot: editorFoot, wide: true })
//   openSheet({ title: name, component: ArtistSheet, props: { name } })
//   const ok = await confirmDialog(t('Delete?'), t('This cannot be undone.'), t('Delete'), true)
//   const v = await modal({ title: t('Apply'), body: choiceSnippet, buttons: [{ label: t('Cancel'), value: 'cancel' }, { label: 'OK', value: 'ok', primary: true }] })
//
import { tick } from 'svelte'
import { undo as undoLast } from './state.svelte.js'
import { dropTransient, isLeaving, afterLeaving } from './router.svelte.js'
import { t } from './i18n.svelte.js'

// $state.raw: components, snippets and props are not wrapped in proxies (props from S.config stay
// what they are – reactive objects).

class Overlay {
  sheet = $state.raw(null)
  modal = $state.raw(null)
  toast = $state.raw(null)
}
export const O = new Overlay()

/* ------------------------------------------------------------------ Focus: back to what opened something */
let returning = null   // gets the focus back right now: what opened a sheet or dialog that is just closing
/** What opens something: the element with the focus – unless that is about to go with a closing sheet or dialog, then
 *  what opened that one. */
export const openedBy = () => returning ?? document.activeElement
/** Give the focus back – the page can take it only once it is no longer inert (App.svelte) – unless something newer is
 *  open. sheet: the one below a dialog. */
export function giveBack(el, sheet = null) {
  returning = el
  tick().then(() => {
    if (returning === el) returning = null
    if (!O.modal && O.sheet === sheet && el?.isConnected) el.focus?.({ preventScroll: true })
  })
}

/**
 * Sheet on the right (on the phone from the bottom).
 * @param {{ title?: string, head?: Function, body?: Function, foot?: Function, component?: any, props?: object,
 *           wide?: boolean, onClose?: Function }} opts
 *   head: snippet instead of the title text · body/foot: snippets · component+props: component as content
 */
export function openSheet(opts) {
  hideSheet()
  O.sheet = { ...opts, opener: openedBy(), id: Math.random() }
  // own history entry (same address): the back button – e.g. on Android – closes the sheet instead of leaving the page.
  // A sheet that replaces another one keeps its entry.
  afterLeaving(() => {
    if (O.sheet && !history.state?.ntSheet) history.pushState({ ...history.state, ntSheet: true }, '')
  })
}
export function closeSheet() {
  if (!hideSheet()) return
  // remove the sheet's entry again – unless something navigated or opened a new sheet right after (same click)
  setTimeout(() => { if (!O.sheet) dropTransient() })
}
function hideSheet() {
  const s = O.sheet
  if (!s) return null
  O.sheet = null
  s.onClose?.()
  giveBack(s.opener)
  return s
}
export const sheetOpen = () => !!O.sheet

// Back button: an open sheet closes (its history entry is already gone), a dialog too – and also when the page behind it
// changed (not when it was opened together with going to that page)
addEventListener('popstate', () => {
  if (isLeaving()) return
  const back = O.sheet && !history.state?.ntSheet
  if (O.modal && (back || O.modal.page !== location.href)) closeModal('cancel')
  if (back) hideSheet()
})

/**
 * Dialog in the middle. Returns the value of the pressed button ('cancel' for ✕/Esc).
 * The button with primary: true is the default (Enter in an input field triggers it).
 * @param {{ title: string, text?: string, body?: Function, component?: any, props?: object,
 *           buttons?: {label: string, value: string, primary?: boolean, danger?: boolean}[], wide?: boolean }} opts
 */
export function modal(opts) {
  const opener = O.modal?.opener ?? openedBy()
  if (O.modal) O.modal.resolve('cancel')
  return new Promise((resolve) => {
    O.modal = { buttons: [{ label: 'OK', value: 'ok', primary: true }], ...opts, resolve, page: location.href, opener, sheet: O.sheet }
  })
}
export function closeModal(value = 'cancel') {
  const m = O.modal
  if (!m) return
  O.modal = null
  giveBack(m.opener, m.sheet)
  m.resolve(value)
}
export const modalOpen = () => !!O.modal

export const confirmDialog = async (title, text, yes = t('Yes'), danger = false) =>
  // never make something dangerous the default button – Enter must not delete anything
  (await modal({ title, text, buttons: [{ label: t('Cancel'), value: 'cancel' }, { label: yes, value: 'yes', primary: !danger, danger }] })) === 'yes'

let toastTimer
/**
 * Short notice at the bottom. Errors stay until they are closed.
 * @param {string} msg
 * @param {{ error?: boolean, action?: {label: string, run: Function}, undo?: boolean, missing?: boolean }} [opts]
 *   undo: "Undo" button (restores the state before the last snapshot())
 *   missing: says that changes are not in Navidrome yet – goes by itself once they are (dropMissing())
 */
export function toast(msg, { error = false, action = null, undo = false, missing = false } = {}) {
  clearTimeout(toastTimer)
  const buttons = []
  if (undo) buttons.push({ label: t('Undo'), run: undoLast })
  if (action) buttons.push(action)
  O.toast = { msg, error, buttons, undo, missing, id: Math.random() }
  // errors stay until they are closed (or replaced by the next notice) – they must not slip by unread
  if (!error) toastTimer = setTimeout(hideToast, buttons.length ? 6500 : 2600)
}
export function hideToast() {
  clearTimeout(toastTimer)
  O.toast = null
}
/** A notice with “Undo” goes: something else was changed since (state.svelte.js → changed()). */
export function dropUndo() {
  if (O.toast?.undo) hideToast()
}
/** The notice that changes are missing in Navidrome goes: they have arrived (state.svelte.js → clearMissing()). */
export function dropMissing() {
  if (O.toast?.missing) hideToast()
}
