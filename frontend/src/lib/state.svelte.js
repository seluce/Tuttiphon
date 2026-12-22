// Shared state: who is signed in, the configuration (people, music worlds, vibes, playlists),
// status, library, running tasks – plus saving with undo.
//
// S.config is deeply reactive: pages change the objects directly (p.name = '…', S.config.playlists.push(…))
// and then call changed() – that saves after a short pause. All views update by themselves.
// Careful: an object inserted into S.config becomes a proxy. Afterwards always keep working through S.config
// (e.g. `const p = S.config.playlists.at(-1)`), not through the original object.
//
// Everything else (status, library, pl …) is only replaced as a whole ($state.raw).

import { api } from './api.js'
import { clone, debounce } from './format.js'
import { changesOf, mergeInto } from './sync.js'
import { toast, closeSheet } from './overlay.svelte.js'
import { t, translated } from './i18n.svelte.js'

class Store {
  /** /api/me: { user, name, fullName, role: 'admin'|'user', own: person id or null, notfall (local administrator), … } */
  me = $state(null)
  /** /api/config (filtered by the server for users) */
  config = $state(null)
  status = $state.raw(null)
  /** /api/library + lookup tables artistIdx (name → id), artistCount, genreCount */
  library = $state.raw(null)
  /** /api/playlists: { playlists: [{ id, state, count, covers, navidrome, cover, name … }], handmade, orphans } */
  pl = $state.raw(null)
  history = $state.raw([])
  task = $state.raw(null)
  auto = $state.raw(null)
  running = $state(false)
  logLines = $state.raw([])
  installPrompt = $state.raw(null)
  /** Counts finished runs – pages that load their own data hang an $effect on it and reload. */
  done = $state(0)
  /** Counts successful saves. */
  saved = $state(0)
  /** Tuttiphon itself cannot be reached (network gone, server stopped) – unsaved changes wait for it. */
  offline = $state(false)
  /** The server runs a newer version than the one this page was loaded with (version text) – offer a reload. */
  newVersion = $state(null)
  dirty = false
  since = 0
}
export const S = new Store()

/* ------------------------------------------------------------------ Lookups */
export const findWelt = (id) => S.config.welten.find((w) => w.id === id)
export const findStil = (id) => S.config.stile.find((s) => s.id === id)
export const findPerson = (id) => S.config.personen.find((p) => p.id === id)
/** Separate music worlds that “All” leaves out for this person – on a child profile the children's music belongs to it
 *  (audio plays & audiobooks stay out), as in rules.child_worlds() on the server. */
export const outOfAll = (person) => S.config.welten.filter((w) => w.separate && !(person?.child && w.scene !== 'hoerspiel'))
export const findPl = (id) => S.config.playlists.find((p) => p.id === id)
/** Status of a playlist from /api/playlists (count, cover, state in Navidrome). */
export const plStatus = (id) => S.pl?.playlists.find((x) => x.id === id)
export const artistId = (name) => S.library?.artistIdx?.get(name)
/** Music worlds of a playlist as a list ("*" = all → empty). */
export const weltIds = (p) => (Array.isArray(p.welt) ? p.welt : p.welt && p.welt !== '*' ? [p.welt] : [])
/** Sound filter of a playlist (its own or its vibe's) – sound vibes exist only as mixes. */
export const soundOf = (p) => p?.sound || findStil(p?.stil)?.sound || null
/** How often a mix is put together anew – texts for the interface: [when, how often]. */
export const mixWording = (p) => ({
  day: [t('Today'), t('new every day')],
  week: [t('This week'), t('new every week')],
  month: [t('This month'), t('new every month')],
})[p?.mix?.every || 'day']
/** Moods from the sound analysis: the keys are stored, the values are display labels. */
export const MOODS = translated(() => ({
  ruhig: t('calm & gentle'),
  energie: t('energetic'),
  tanzbar: t('danceable'),
  froh: t('cheerful'),
  melancholisch: t('thoughtful'),
  schlaf: t('for falling asleep'),
  instrumental: t('no vocals'),
  akustisch: t('acoustic'),
}))
/** Key for the password of a Navidrome account in .env – like pass_key() on the server (Unicode-aware). */
export const passKey = (user) => (S.status?.env?.users || []).find((u) => u.name.toLowerCase() === String(user).toLowerCase())?.key
  || 'NAV_PASS_' + String(user).toUpperCase().replace(/[^\p{L}\p{N}_]/gu, '_')

/* ------------------------------------------------------------------ Who is signed in? */
export const isAdmin = () => !S.me || S.me.role === 'admin'
/** A run that only applies changes to Navidrome (writing playlists + scan) – told by its steps, its name is translated. */
export const isApplyRun = (task) => !!task?.steps?.length && task.steps.every((s) => s === 'playlists' || s === 'scan')
/** Your own person – one person per Navidrome account (the local administrator and accounts without one: null). */
export const myPerson = () => (S.me?.own && S.config?.personen.find((p) => p.id === S.me.own)) || null
/** The family – an entry with a Navidrome account of its own (or null). */
export const familyPerson = () => S.config?.personen.find((p) => p.family) || null
/** Is this person (object or id) the family? */
export const isFamily = (p) => !!(typeof p === 'string' ? findPerson(p) : p)?.family
/** May you create, change and delete the family's playlists? (settings.familyEdit) */
const familyEditable = () => isAdmin() || (S.config?.settings.familyEdit || 'all') === 'all'
/** May you edit this playlist? Administrators all; users their own and – unless only administrators may – the family's. */
export const canEdit = (p) => isAdmin() || (!!S.me?.own && p?.person === S.me.own) || (isFamily(p?.person) && familyEditable())
/** People you may create playlists for: administrators everyone; users their own person and the family (if allowed). */
export const creatablePersons = () => (isAdmin() ? S.config.personen
  : [myPerson(), familyEditable() ? familyPerson() : null].filter(Boolean))
/** The owner of a new playlist when none is chosen: your own person, otherwise the family, otherwise the first one. */
export const defaultOwner = () => myPerson() || (isAdmin() ? familyPerson() || S.config.personen[0] || null : null)
/** Whose plays the statistics show first: your own person; an administrator without one the person who listens the
 *  most (S.status.listener – the family's account usually plays nothing), otherwise as defaultOwner. */
export const statsOwner = () => myPerson() || (isAdmin() && S.status?.listener ? findPerson(S.status.listener) : null) || defaultOwner()

/* ------------------------------------------------------------------ Saving (with undo) */
let saveTimer
let savePromise = Promise.resolve()
let undoSnapshot = null
let base = null   // the configuration as last exchanged with the server: what differs from it was changed here
let revision = null   // its state on the server – /api/task says when there is a newer one
const SAVE_TIMEOUT = 40000   // an answer that never comes must not hold up every later save

/** Remember the state before changing something – toast(…, { undo: true }) can restore it. */
export function snapshot() {
  undoSnapshot = $state.snapshot(S.config)
}
/** Call after every change to S.config: saves after a short pause. */
export function changed() {
  S.dirty = true
  clearTimeout(saveTimer)
  saveTimer = setTimeout(save, 450)
}
/** Save right away (waits for saves in progress). */
export function save() {
  clearTimeout(saveTimer)
  if (!S.dirty) return savePromise
  S.dirty = false
  // save one after another (never two PUTs at once that could overtake each other)
  savePromise = savePromise
    .then(async () => {
      const now = clone(S.config)
      // only what was changed here – others may have changed something else meanwhile (hidden: the page may be closed next)
      await api('/api/config', { method: 'PUT', body: { changes: changesOf(base, now) }, timeout: SAVE_TIMEOUT, keepalive: document.hidden })
      base = now
    })
    .then(() => { reachable(); S.saved++; refreshSoon(); libraryLater() })
    .catch(async (e) => {
      if (e.offline) {
        // Tuttiphon cannot be reached: keep the change and save it as soon as the server is back
        S.dirty = true
        if (!waitingToast) toast(t('Tuttiphon can’t be reached right now – your change will be saved when it’s back.'))
        waitingToast = true   // once per outage
        unreachable()
        return
      }
      // The server rejected the change -> otherwise all further saves fail with the same error
      toast(t('Saving failed: {error} – the last change was discarded.', { error: e.message }), { error: true })
      closeSheet()   // an open sheet would otherwise keep working on objects that are no longer in S.config
      try { await loadConfig() } catch { /* server gone */ }
    })
  return savePromise
}
/** Get the configuration from the server – everything not saved yet is gone (reloadConfig() saves first). */
export async function loadConfig() {
  const { rev, ...server } = await api('/api/config', { timeout: SAVE_TIMEOUT })
  if (undoSnapshot && base) mergeInto(undoSnapshot, clone(undoSnapshot), base, server)
  base = server
  revision = rev
  S.config = clone(server)
}
/** Take over what others changed meanwhile – another device, another account, the server itself (classified bands, file
 *  names, covers) – into the existing objects, without touching what was changed here and is not saved yet. Never at the
 *  same time as a save. */
function takeOver() {
  savePromise = savePromise.then(async () => {
    const { rev, ...server } = await api('/api/config', { timeout: SAVE_TIMEOUT })
    if (undoSnapshot) mergeInto(undoSnapshot, clone(undoSnapshot), base, server)
    mergeInto(S.config, clone(S.config), base, server)
    const people = JSON.stringify(base.personen) !== JSON.stringify(server.personen)
    base = server
    revision = rev
    if (people) S.me = await api('/api/me', { timeout: SAVE_TIMEOUT })   // the own profile may have been created elsewhere
  }).catch(() => {})   // the next poll tries again
  return savePromise
}

/* ------------------------------------------------------------------ Connection to Tuttiphon */
let retryTimer
let waitingToast = false
/** A request failed because Tuttiphon cannot be reached: ask again regularly until it answers. */
function unreachable() {
  S.offline = true
  clearTimeout(retryTimer)
  retryTimer = setTimeout(() => { loadStatus() }, 5000)
}
/** Tuttiphon answered: save changes that were waiting for it. */
function reachable() {
  clearTimeout(retryTimer)
  if (!S.offline) return
  S.offline = false
  waitingToast = false
  if (S.dirty) save()
}
export async function undo() {
  if (!undoSnapshot) return
  closeSheet()   // open sheets would otherwise keep working on the old objects
  S.config = undoSnapshot
  undoSnapshot = null
  changed()
  await save()
  toast(t('Undone'))
}
const refreshSoon = debounce(async () => {
  try { S.pl = await api('/api/playlists') } catch { /* does not matter */ }
}, 900)
const libraryLater = debounce(() => loadLibrary().catch(() => {}), 1500)

export async function reloadConfig() {
  await save()
  await loadConfig()
}

/* ------------------------------------------------------------------ Loading data */
export async function loadLibrary(refresh = false) {
  const lib = await api('/api/library' + (refresh ? '?refresh=1' : ''))
  lib.artistIdx = new Map(lib.artists.map(([a, , id]) => [a, id]))
  lib.artistCount = new Map(lib.artists.map(([a, n]) => [a, n]))
  lib.genreCount = new Map(lib.genres)
  S.library = lib
}
let pageVersion = null   // version of the server when this page was loaded
export async function loadStatus() {
  try {
    const st = await api('/api/status', { timeout: 60000 })
    reachable()
    pageVersion ??= st.version
    if (st.version && st.version !== pageVersion) S.newVersion = st.version
    S.status = st
  } catch (e) {
    if (e.offline) unreachable()   // Tuttiphon itself is gone – that says nothing about Navidrome
    else S.status = { navidrome: { ok: false, error: e.message } }
  }
}
export async function loadPlaylists() {
  S.pl = await api('/api/playlists')
  return S.pl
}
export async function loadHistory() {
  try { S.history = await api('/api/history') } catch { /* administrators only */ }
}
/** After switching the language: fetch again what the server words in the language of the request (status,
 *  playlists, the library with the names of the scene catalog, the history if it was loaded). */
export async function reloadTexts() {
  await Promise.all([loadStatus(), loadPlaylists().catch(() => {}), loadLibrary().catch(() => {}),
    isAdmin() && S.history?.length ? loadHistory() : null])
}

/* ------------------------------------------------------------------ Tasks (runs) */
export async function runTask(steps, extra = {}) {
  await save()
  try {
    S.task = await api('/api/task', { body: { steps, ...extra } })
    S.running = true
    pollTask()
    return true
  } catch (e) {
    toast(e.message, { error: true })
    return false
  }
}
/** Apply changed playlists to Navidrome right away (instead of waiting for auto-apply). */
export async function applyNow() {
  await save()
  try {
    S.task = await api('/api/apply/now', { body: {} })
    S.running = true
    pollTask()
  } catch (e) {
    toast(e.message, { error: true })
  }
}
let notApplied = false   // said that the changes are not in Navidrome yet – once, not after every further try
/** A run is over: say how it went. Users only hear about applying to Navidrome (their changes). */
function sayResult(run) {
  const results = Object.values(run.results || {})
  const failed = results.includes('fehler')   // i18n-ignore: result of a step
  if (isApplyRun(run)) {
    if (failed) {
      if (!notApplied) toast(t('Your changes are not in Navidrome yet – Tuttiphon tries again by itself.'), { error: true })
      notApplied = true
      return
    }
    notApplied = false
  }
  if (isAdmin()) {
    if (failed) toast(t('{name} – not everything worked. The history shows the details.', { name: run.name }), { error: true })
    else if (results.includes('abgebrochen')) toast(t('{step}: canceled', { step: run.name }))   // i18n-ignore: result of a step
    else toast(t('{name} – done ✓', { name: run.name }))
  } else if (isApplyRun(run) && !results.includes('abgebrochen')) {   // i18n-ignore: result of a step
    toast(t('Your changes are now in Navidrome ✓ – your music app shows them after the next sync'))
  }
}
let pollHandle
let pollGen = 0
export async function pollTask() {
  clearTimeout(pollHandle)
  const gen = ++pollGen   // a new call (e.g. after "Apply") replaces a poll still in progress
  try {
    const st = await api(`/api/task?since=${S.since}`, { timeout: 20000 })
    reachable()
    if (st.lines.length) {
      S.since = st.lines[st.lines.length - 1].n
      S.logLines = [...S.logLines, ...st.lines].slice(-5000)
    }
    const was = S.running
    S.task = st
    S.auto = st.auto
    S.running = st.running
    if (was && !st.running) {
      sayResult(st)
      // first take over what the server changed (e.g. classified bands), then save open changes
      await takeOver()
      await save()
      await Promise.allSettled([loadStatus(), loadLibrary(true), loadPlaylists(), isAdmin() ? loadHistory() : null])
      S.done++
    } else if (st.config !== revision && S.config) {
      await takeOver()
      if (!S.running) refreshSoon()   // a run writes several times – everything is loaded again when it is over
    }
  } catch (e) {
    if (e.offline) unreachable()   // otherwise: briefly gone, the next poll tries again
  }
  // in a hidden tab: pause – it continues as soon as the page is visible again
  if (gen === pollGen && !document.hidden) pollHandle = setTimeout(pollTask, S.running || (S.auto?.due != null && S.auto.due < 15) ? 1000 : 4000)   // due: soon, not another try in an hour
}
let polling = false
export function startPolling() {
  polling = true
  pollTask()
}
if (typeof document !== 'undefined') {
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
      if (S.dirty) save()   // the page may be closed next – do not wait for the pause after the last change
      return
    }
    if (!polling) return
    pollTask()
    loadStatus()   // also notices a new version of the server
  })
}

/** Playlists that are not (like this) in Navidrome yet – for the number at "Playlists" and the apply bar. */
export const pendingCount = () => (S.pl?.playlists || []).filter((p) => ['neu', 'geändert', 'scan', 'entfernen'].includes(p.state)   // i18n-ignore: playlist states from the server
  && (isAdmin() || canEdit(findPl(p.id)))).length + (isAdmin() ? S.pl?.orphans?.length || 0 : 0)   // users: only their own
