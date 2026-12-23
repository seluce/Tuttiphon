// Access to the JSON interface of the Python server (app/web.py).
// Errors arrive as an Error with readable text – callers show it directly. Extra fields on the error:
//   status   HTTP status (0: no answer at all)
//   offline  true if Tuttiphon could not be reached (network gone, server stopped, proxy without a server behind it,
//            no answer within opts.timeout, one that broke off)
//   code     marker of the server for errors a page reacts to (only "no-password": personal statistics need one)
import { untrack } from 'svelte'
import { lang, t } from './i18n.svelte.js'

/** The address within the app (#/playlist/…) – carried through the sign-in so it opens there afterwards. */
export const appHash = () => (/^#\/[^\s<>"']*$/.test(location.hash) ? location.hash : '')

function failure(text, status, offline = false) {
  return Object.assign(new Error(text), { status, offline })
}

const KEEPALIVE_MAX = 60000   // bytes – browsers refuse more (64 KB)

/** opts: method, body (an object: sent as JSON; a Blob, e.g. an image: sent as it is), timeout (ms – how long to wait for
 *  the answer), keepalive (arrives even if the page is closed) */
export async function api(path, opts = {}) {
  let res, late
  const file = opts.body instanceof Blob
  const body = file ? opts.body : opts.body ? JSON.stringify(opts.body) : undefined
  const stop = opts.timeout ? new AbortController() : null
  try {
    if (stop) late = setTimeout(() => stop.abort(), opts.timeout)
    res = await fetch(path, {
      method: opts.method || (opts.body ? 'POST' : 'GET'),
      // X-Tuttiphon: protection against other websites sending requests to localhost (the server requires it for POST/PUT).
      // X-Lang: language of the messages the server returns (untracked: an $effect calling api() must not rerun on a
      // language switch – reloadTexts() fetches again what depends on it)
      headers: { 'X-Tuttiphon': '1', 'X-Lang': untrack(lang), 'Content-Type': file ? opts.body.type : 'application/json' },
      body,
      signal: stop?.signal,
      keepalive: !!opts.keepalive && !!body && new Blob([body]).size < KEEPALIVE_MAX,
    })
  } catch {
    // fetch itself failed (TypeError): no connection to Tuttiphon – or no answer in time
    clearTimeout(late)
    throw failure(t('Tuttiphon cannot be reached right now.'), 0, true)
  }
  if (res.status === 401) {
    location.href = '/login.html' + appHash()
    throw failure(t('Please sign in'), 401)
  }
  if (res.status === 403) {
    const d = await res.json().catch(() => ({}))
    throw failure(d.error || t('Only an administrator account may do this.'), 403)
  }
  const BAD = {}
  const data = await res.json().catch(() => BAD)   // no JSON (broken off, page of a proxy)
  clearTimeout(late)
  if (stop?.signal.aborted) throw failure(t('Tuttiphon cannot be reached right now.'), 0, true)
  if (!res.ok) {
    if (data?.error) throw Object.assign(failure(data.error, res.status), { code: data.code })
    // no answer of Tuttiphon itself: a reverse proxy without the server behind it
    if ([502, 503, 504].includes(res.status)) throw failure(t('Tuttiphon cannot be reached right now.'), res.status, true)
    // (the status text is empty over HTTP/2 – and English otherwise)
    throw failure(t('The server reported an error ({status}).', { status: res.status }), res.status)
  }
  // Tuttiphon always answers with JSON: the answer broke off on the way, or something else answered (page of a proxy, sign-in of a Wi-Fi)
  if (data === BAD) throw failure(t('Tuttiphon cannot be reached right now.'), 0, true)
  return data
}
