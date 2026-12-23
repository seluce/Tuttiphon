// Data of the home pages (“Home” and “For you”) and the suggestions (also on “Discover”) that should be back right away
// when returning – the page shows the last state and reloads in the background. Plus the switches that apply until the
// next reload.
import { api } from '../../lib/api.js'
import { save } from '../../lib/state.svelte.js'

class StartCache {
  /** /api/home: { songs, albums, artists, newAlbums } */
  home = $state.raw(null)
  /** /api/inbox: notices (“To review” or “Next steps”) */
  inbox = $state.raw(null)
  /** /api/suggestions: suggestions – loadSuggestions(), dropSuggestion() */
  sg = $state.raw(null)
  /** error text when loading failed and nothing is there yet: { home, inbox } */
  failed = $state.raw({})
  /** “To review”: all instead of the first five */
  todoAll = $state(false)
  /** “Update everything”: dry run / full scan */
  dryRun = $state(false)
  fullScan = $state(false)
}

export const cache = new StartCache()

const fetchInto = (key, path) => api(path)
  .then((d) => { cache[key] = d; cache.failed = { ...cache.failed, [key]: null } })
  .catch((e) => { cache.failed = { ...cache.failed, [key]: e.message } })

/** Numbers and new albums (/api/home) */
export const loadHome = () => fetchInto('home', '/api/home')
/** Notices (/api/inbox) */
export const loadInbox = () => fetchInto('inbox', '/api/inbox')

/** The week card ({ d, who } or { error, noPw }) after a failed request: the week that is there stays – unless it is another
 *  person's or their password is missing now. */
export const weekAfterError = (week, who, e) => (week?.d && week.who === who && e.code !== 'no-password' ? week
  : { error: e.message, noPw: e.code === 'no-password' })

let asked = 0
const accepted = []   // keys of the suggestions accepted on this page, in this order
/** Suggestions (/api/suggestions). Computing them takes a while: only the newest answer counts, and what is accepted in
 *  the meantime does not come back with it. Throws what api() throws. */
export async function loadSuggestions() {
  const mine = ++asked
  const before = accepted.length
  await save()   // otherwise the server still has the state before the last change
  const list = await api('/api/suggestions')
  if (mine === asked) cache.sg = list.filter((s) => !accepted.includes(s.key, before))
}
/** An accepted suggestion leaves the list. */
export function dropSuggestion(s) {
  accepted.push(s.key)
  cache.sg = (cache.sg || []).filter((x) => x.key !== s.key)
}
