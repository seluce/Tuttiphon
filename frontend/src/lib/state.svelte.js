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
import { KINDS, arrived, changesOf, mergeInto, same, sendApart } from './sync.js'
import { toast, closeSheet, dropUndo, dropMissing } from './overlay.svelte.js'
import { t, translated, withoutDeezer } from './i18n.svelte.js'
import { plName } from './playlist.js'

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
  /** This device's clock, a new value every hour: date, greeting and the numbers of the week follow it on a page that
   *  stays open (the installed app overnight). */
  now = $state.raw(new Date())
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
let unanswered = null   // the configuration of a save whose answer never came: the server may have it or not
let waited = false   // the changes had to wait for Tuttiphon – they may be many by now
const SAVE_TIMEOUT = 40000   // an answer that never comes must not hold up every later save

/** Remember the state before changing something – toast(…, { undo: true }) can restore it. */
export function snapshot() {
  undoSnapshot = $state.snapshot(S.config)
}
/** Call after every change to S.config (and before its notice): saves after a short pause. A notice that still offers to
 *  undo an earlier change goes – there is only one remembered state, its “Undo” would take back this change too. */
export function changed() {
  dropUndo()
  S.dirty = true
  clearTimeout(saveTimer)
  saveTimer = setTimeout(save, 450)
}
/** Save right away (waits for saves in progress). -> true: the server has the change; false: refused, or it waits for
 *  Tuttiphon – the notice for that was shown */
export function save() {
  clearTimeout(saveTimer)
  if (!S.dirty) return savePromise
  S.dirty = false
  // save one after another (never two PUTs at once that could overtake each other)
  savePromise = savePromise.then(send)
  return savePromise
}
// An address of its own: a page of this version may still be open when the server is back at 2.6.0, which takes a body on
// /api/config for the complete configuration. (hidden: the page may be closed next)
const put = (changes) => api('/api/config/changes', { method: 'PUT', body: { changes }, timeout: SAVE_TIMEOUT, keepalive: document.hidden })

/** Which person belongs to which account – decides who is one's own person (S.me.own). */
const accountsOf = (cfg) => cfg.personen.map((p) => [p.id, p.user || ''])

/** What the server refused, by name: { kind, id, item } of sendApart(). */
function nameOf({ kind, id, item }) {
  if (kind === 'settings') return t('Settings')
  const x = item || base[kind].find((y) => y.id === id)
  return kind === 'playlists' ? plName(x) : x.name || id
}
async function send() {
  let now, changes, error = null, refused = null
  try {
    // did the last save arrive after all? Otherwise what was undone since then would come back
    if (unanswered) await follow().catch((e) => { if (e.offline) throw e })
    now = clone(S.config)
    changes = changesOf(base, now)   // only what was changed here – others may have changed something else meanwhile
    await put(changes).catch(async (e) => {
      if (e.offline || !waited) throw e
      refused = (await sendApart(changes, put)).map(nameOf)
      if (refused.length) throw e
    })
  } catch (e) {
    if (e.offline) {
      // Tuttiphon cannot be reached: keep the change and save it as soon as the server is back
      if (now) unanswered = now
      S.dirty = waited = true
      if (!waitingToast) toast(t('Tuttiphon can’t be reached right now – your change will be saved when it’s back.'))
      waitingToast = true   // once per outage
      unreachable()
      return false
    }
    error = e
  }
  const accounts = !same(accountsOf(base), accountsOf(now))
  base = now
  unanswered = null
  waited = false
  if (error) {
    // The server rejected the change -> otherwise all further saves fail with the same error
    toast(refused ? t('Saving failed: {error} – discarded: {names}', { error: error.message, names: refused.join(', ') })
      : t('Saving failed: {error} – the last change was discarded.', { error: error.message }), { error: true })
    closeSheet()   // an open sheet may still show what is discarded
    revision = null   // the server does not have it: following it takes the change back here (if not now, the next poll does)
    await follow().catch(() => {})
    if (!refused) return false
  } else {
    reachable()
    S.saved++
  }
  if (accounts) S.me = await api('/api/me', { timeout: SAVE_TIMEOUT }).catch(() => S.me)   // one's own person may be new or gone
  if (KINDS.some((k) => changes[k])) unapplied = true
  refreshSoon()
  libraryLater()
  return !error
}
/** The configuration at the start of the page – later only reloadConfig(), which keeps what is not saved yet. */
export async function loadConfig() {
  const { rev, ...server } = await api('/api/config', { timeout: SAVE_TIMEOUT })
  base = server
  revision = rev
  S.config = clone(server)
}
let late = false   // Tuttiphon could not be reached when the page was opened
/** Does the server deliver a newer interface than this page? Told by its script: the name changes with the content. */
async function outdated() {
  const own = document.querySelector('script[src^="/assets/"]')?.getAttribute('src')
  const html = await fetch('/', { signal: AbortSignal.timeout(20000) }).then((r) => (r.ok ? r.text() : '')).catch(() => '')
  return !!own && html.includes('/assets/') && !html.includes(own)
}
/** Start of the page: who is signed in and the configuration. -> false: the page is loading again. Opened while Tuttiphon
 *  was away (e.g. for an update), it is the last loaded interface from the service worker – by now there may be a newer one. */
export async function begin() {
  try {
    S.me = await api('/api/me')
    await loadConfig()
  } catch (e) {
    late ||= !!e.offline
    throw e
  }
  if (!late || !await outdated()) return true
  location.reload()
  return false
}
/** Take over what others changed meanwhile – another device, another account, the server itself (classified bands, file
 *  names, covers) – into the existing objects, without touching what was changed here and is not saved yet. Never at the
 *  same time as a save. Throws what api() throws. */
function takeOver() {
  const done = savePromise.then(follow)
  savePromise = done.catch(() => {})
  return done
}
async function follow() {
  const { rev, ...server } = await api('/api/config', { timeout: SAVE_TIMEOUT })
  // the own profile may have been created elsewhere
  const me = same(base.personen, server.personen) ? S.me : await api('/api/me', { timeout: SAVE_TIMEOUT })
  if (unanswered) base = arrived(base, unanswered, server)
  unanswered = null
  if (undoSnapshot) mergeInto(undoSnapshot, clone(undoSnapshot), base, server)
  mergeInto(S.config, clone(S.config), base, server)
  base = server
  revision = rev
  S.me = me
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
  if (await save()) toast(t('Undone'))   // otherwise the notice of save() stays
}
const refreshSoon = debounce(() => loadPlaylists().catch(() => {}), 900)
const libraryLater = debounce(() => loadLibrary().catch(() => {}), 1500)

/** The server changed the configuration by itself (new language, family, a playlist taken over): save, then take it over. */
export async function reloadConfig() {
  await save()
  await takeOver()
}

/* ------------------------------------------------------------------ Loading data */
const LOAD_TIMEOUT = 120000   // a large library on a slow NAS takes a while
const failed = { library: false, pl: false }   // could not be loaded – loadStatus() asks again once Navidrome answers
export async function loadLibrary(refresh = false) {
  failed.library = false
  const lib = await api('/api/library' + (refresh ? '?refresh=1' : ''), { timeout: LOAD_TIMEOUT }).catch((e) => { failed.library = true; throw e })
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
    withoutDeezer(!!st.deezer?.closed)
    if (st.navidrome?.ok) {
      if (failed.library) loadLibrary().catch(() => {})
      if (failed.pl) loadPlaylists().catch(() => {})
    }
  } catch (e) {
    if (e.offline) unreachable()   // Tuttiphon itself is gone – that says nothing about Navidrome
    else S.status = { navidrome: { ok: false, error: e.message } }
  }
}
export async function loadPlaylists() {
  failed.pl = false
  S.pl = await api('/api/playlists', { timeout: LOAD_TIMEOUT }).catch((e) => { failed.pl = true; throw e })
  return S.pl
}
export async function loadHistory() {
  try { S.history = await api('/api/history', { timeout: LOAD_TIMEOUT }) } catch { /* administrators only */ }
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
    if (isApplyRun({ steps })) saidMissing = false   // started by hand: it gets its answer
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
    saidMissing = false
    S.running = true
    pollTask()
  } catch (e) {
    toast(e.message, { error: true })
  }
}
let unapplied = false   // changed here, or said to be missing in Navidrome – then a user hears when it is there
let saidMissing = false   // … while Tuttiphon keeps trying: once, not after every further try
/** Is a playlist of one's own in one of these states now (or can it not be told)? */
const ownStill = (states) => loadPlaylists().then(() => ownPlaylists(states).length > 0, () => true)
/** Navidrome has read what there is, only some playlists could not be written: a user's own may all be fine. */
const onlySome = (results) => !isAdmin() && results.playlists === 'fehler' && results.scan === 'ok'   // i18n-ignore: results
/** A run is over: say how it went. Users only hear about applying to Navidrome (their changes). */
async function sayResult(run) {
  const results = Object.values(run.results || {})
  let failed = results.includes('fehler')   // i18n-ignore: result of a step
  if (isApplyRun(run)) {
    if (failed && onlySome(run.results)) failed = await ownStill(['neu', 'geändert', 'entfernen', 'fehler'])   // i18n-ignore: states
    const again = failed && !!run.again
    if (again && saidMissing) return
    saidMissing = again
    if (failed) unapplied = true
    if (again) {
      toast(t('Your changes are not in Navidrome yet – Tuttiphon tries again by itself.'), { error: true, missing: true })
      return
    }
  }
  if (isAdmin()) {
    if (failed) toast(t('{name} – not everything worked. The history shows the details.', { name: run.name }), { error: true })
    else if (results.includes('abgebrochen')) toast(t('{step}: canceled', { step: run.name }))   // i18n-ignore: result of a step
    else toast(t('{name} – done ✓', { name: run.name }))
  } else if (isApplyRun(run)) {
    if (failed) toast(t('Your changes are not in Navidrome yet.'), { error: true, missing: true })
    else if (!results.includes('abgebrochen') && unapplied && !S.dirty) {   // i18n-ignore: result of a step
      // a change made while it was running comes with the next run
      unapplied = false
      if (await ownStill(['neu', 'geändert', 'entfernen'])) unapplied = true   // i18n-ignore: states
      else toast(t('Your changes are now in Navidrome ✓ – your music app shows them after the next sync'))
    }
  }
}
/** A run is over (S.pl is new) that sayResult() may not have judged: nobody saw it here, or it did more than applying. If
 *  nothing of one's own is missing in Navidrome any more, the notice about it goes and the next failure is told again. */
function clearMissing() {
  const { results = {} } = S.task
  // another try is planned (or a newer change waits), or this one failed or was canceled: still missing
  const open = S.auto?.due != null || [results.playlists, results.scan].some((r) => r === 'fehler' || r === 'abgebrochen')   // i18n-ignore: results
  if ((open && !onlySome(results)) || S.running || S.dirty || S.pl.navidromeError) return
  if (ownPlaylists(['neu', 'geändert', 'scan', 'entfernen', 'fehler']).length) return   // i18n-ignore: states
  unapplied = saidMissing = false
  dropMissing()
}
function lookAtClock() {
  const now = new Date()
  if (now.getHours() !== S.now.getHours() || now.toDateString() !== S.now.toDateString()) S.now = now
}
let pollHandle
let pollGen = 0
let logId   // which log S.since counts in
let lastRun   // startedAt of the run the last poll told about (null: none since Tuttiphon started)
export async function pollTask() {
  clearTimeout(pollHandle)
  lookAtClock()
  const gen = ++pollGen   // a new call (e.g. after "Apply") replaces a poll still in progress
  try {
    const st = await api(`/api/task?since=${S.since}`, { timeout: 20000 })
    reachable()
    if (gen !== pollGen) return   // the newer one tells more
    if (S.since && st.logId !== logId) {   // Tuttiphon was restarted: its lines count from 1 again – the next poll gets them all
      S.since = 0
      S.logLines = []
    } else if (st.lines.length) {
      S.since = st.lines[st.lines.length - 1].n
      S.logLines = [...S.logLines, ...st.lines].slice(-5000)
    }
    logId = st.logId
    const was = S.running
    // a run is over – also one that came and went between two polls or while the page was hidden
    const over = !st.running && (was || (lastRun !== undefined && st.startedAt !== lastRun))
    lastRun = st.startedAt
    S.task = st
    S.auto = st.auto
    S.running = st.running
    if (over) {
      const saved = S.saved
      if (was && st.startedAt) sayResult(st)   // (none: Tuttiphon restarted in the middle of it)
      // first take over what the server changed (e.g. classified bands), then save open changes
      await takeOver().catch(() => {})   // the next poll tries again
      await save()
      const playlists = loadPlaylists().then(() => { if (S.saved === saved) clearMissing() })   // a change saved since comes with the next run
      // not awaited: a slow answer must not hold up the next poll. A run nobody watched here: the server has the new list already
      Promise.allSettled([loadStatus(), loadLibrary(was), playlists, isAdmin() ? loadHistory() : null]).then(() => S.done++)
    } else if (st.config !== revision && S.config) {
      await takeOver().catch(() => {})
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

/** Playlists in one of these states (from the server) – users: only their own. */
const ownPlaylists = (states) => (S.pl?.playlists || []).filter((p) => states.includes(p.state) && canEdit(findPl(p.id)))
/** Playlists that are not (like this) in Navidrome yet – for the number at "Playlists" and the apply bar. */
export const pendingCount = () => ownPlaylists(['neu', 'geändert', 'scan', 'entfernen']).length   // i18n-ignore: playlist states from the server
  + (isAdmin() ? S.pl?.orphans?.length || 0 : 0)
