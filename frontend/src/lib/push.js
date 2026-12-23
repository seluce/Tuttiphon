// Notifications through the app (web push): subscribe and unsubscribe this device. Server: app/webpush.py.
// Works only over https (or localhost) and with a service worker; on the iPhone only when Tuttiphon is on the home screen.
import { api } from './api.js'
import { t } from './i18n.svelte.js'

export const ios = () => /iphone|ipad|ipod/i.test(navigator.userAgent)
export const supported = () => window.isSecureContext && 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window

const toKey = (b64) => {
  const s = atob(b64.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - (b64.length % 4)) % 4))
  return Uint8Array.from(s, (c) => c.charCodeAt(0))
}

const READY_TIMEOUT = 10000   // without a registered service worker `ready` never answers
async function current() {
  let timer
  const never = new Promise((_, fail) => {
    timer = setTimeout(() => fail(new Error(t('The browser could not start the background service for this. Often it does not trust the certificate of the https address.'))), READY_TIMEOUT)
  })
  const reg = await Promise.race([navigator.serviceWorker.ready, never]).finally(() => clearTimeout(timer))
  return { reg, sub: await reg.pushManager.getSubscription() }
}

// The account this device gets notifications for (this browser only). As long as it is noted here, the device registers
// itself again when the server or the browser has lost the subscription (renew()).
const NOTE = 'tuttiphon-push'
const noted = () => { try { return localStorage.getItem(NOTE) } catch { return null } }   // private mode: nothing noted
const note = (account) => {
  try { account ? localStorage.setItem(NOTE, account.toLowerCase()) : localStorage.removeItem(NOTE) } catch { /* private mode */ }
}
/** Did the browser subscribe with this sender key? (The server gets a new one when its file was lost.) */
const sameKey = (sub, key) => {
  const [mine, now] = [sub.options?.applicationServerKey, toKey(key)]
  return !mine || new Uint8Array(mine).every((x, i) => x === now[i])
}

/** State on this device: { supported, why, permission, on, devices, enabled } (why: a code, not a text) */
export async function state() {
  if (!supported()) {
    return { supported: false, why: !window.isSecureContext ? 'https' : ios() ? 'homescreen' : 'browser' }
  }
  const info = await api('/api/push/key')
  if (!info.available) return { supported: false, why: 'server' }
  const { sub } = await current()
  const st = await api('/api/push/status', { body: { endpoint: sub?.endpoint || '' } })
  return { supported: true, permission: Notification.permission, on: !!sub && st.known, devices: st.devices, enabled: info.enabled }
}

/** Register this device with the server – with a new subscription if there is none or it belongs to another sender key. */
async function register() {
  const { key } = await api('/api/push/key')
  const { reg, sub: old } = await current()
  let sub
  try {
    sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: toKey(key) })
  } catch (e) {   // old subscription with a different key: unsubscribe first, then again
    if (!old) throw e
    await old.unsubscribe()
    sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: toKey(key) })
  }
  await api('/api/push/subscribe', { body: { subscription: sub.toJSON(), origin: location.origin } })
}

/** Subscribe this device: asks for permission, registers the subscription with the server. */
export async function enable(account) {
  const perm = await Notification.requestPermission()
  if (perm !== 'granted') throw new Error(t('Notifications are not allowed for Tuttiphon.'))
  await register()
  note(account)
}

/** At every start: a device that gets notifications for this account still does – otherwise it registers again by
 *  itself (subscription renewed by the browser, the server's list or key lost, signed out in between). */
export async function renew(account) {
  if (!account || !supported() || Notification.permission !== 'granted') return
  const { sub } = await current()
  const st = await api('/api/push/status', { body: { endpoint: sub?.endpoint || '' } })
  if (sub && st.known) note(account)
  if (noted() !== account.toLowerCase() || !st.key) return
  if (!sub || !st.known || !sameKey(sub, st.key)) await register()
}

/** The interface speaks another language now: the notifications of this device follow (the server keeps the language
 *  with the device – api() sends it along). Nothing to do without notifications on this device. */
export async function syncLanguage() {
  if (!supported()) return
  const { sub } = await current()
  if (sub) await api('/api/push/status', { body: { endpoint: sub.endpoint } })
}

/** Unsubscribe this device. forGood: false when signing out – it registers again when the same account signs in. */
export async function disable({ forGood = true } = {}) {
  if (forGood) note(null)
  const { sub } = await current()
  if (!sub) return
  await api('/api/push/unsubscribe', { body: { endpoint: sub.endpoint } })
  await sub.unsubscribe()
}

export const test = () => api('/api/push/test', { body: {} })
