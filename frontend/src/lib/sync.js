// Saving and reloading the configuration while others change it too – another device, another account, the server itself.
// Nobody's change may undo someone else's: only what was changed here is sent (changesOf), and what changed on the
// server is merged into the page without touching what was changed here meanwhile (mergeInto).
//
// `base` is always the configuration as last exchanged with the server. Everything here works on plain objects; only the
// first argument of mergeInto() may be the reactive S.config. Counterpart on the server: apply_changes() in app/config.py.

export const KINDS = ['welten', 'stile', 'personen', 'playlists']   // i18n-ignore: keys of the configuration
const NAMES = ['dismissed', 'ignored']   // lists of keys

const copy = (x) => (x === undefined ? undefined : JSON.parse(JSON.stringify(x)))
/** An object with fields – not a list, not a single value. */
const isGroup = (x) => !!x && typeof x === 'object' && !Array.isArray(x)
const sorted = (_, x) => (isGroup(x) ? Object.fromEntries(Object.keys(x).sort().map((k) => [k, x[k]])) : x)
/** The same content? The order of a list counts, that of an object's fields does not: a field that was removed and set
 *  again – here or on the server – stands at the end, and that is no change. */
export function same(a, b) {
  if (a === b) return true
  const [x, y] = [JSON.stringify(a), JSON.stringify(b)]
  return x === y || (x?.length === y?.length && JSON.stringify(a, sorted) === JSON.stringify(b, sorted))
}
const keysOf = (...objects) => [...new Set(objects.flatMap((o) => Object.keys(o || {})))]
const byId = (list) => new Map((list || []).map((x) => [x.id, x]))
/** A list of different names (bands, albums …) – such lists are compared name by name. */
const isNames = (x) => Array.isArray(x) && x.every((v) => typeof v === 'string') && new Set(x).size === x.length
const without = (list, out) => { const gone = new Set(out); return list.filter((x) => !gone.has(x)) }

/** How `now` came from `before`, if names were only added at the end or removed: { add, remove } – otherwise null. */
function nameChanges(before, now) {
  if (!isNames(before) || !isNames(now)) return null
  const remove = without(before, now)
  const add = without(now, before)
  return same([...without(before, remove), ...add], now) ? { add, remove } : null
}
const applyNames = (list, { add, remove }) => { const kept = without(list, remove); return [...kept, ...without(add, kept)] }

/** Which fields differ: { name: true, artists: { add, remove } } */
function fieldsOf(before, now) {
  const out = {}
  for (const k of keysOf(before, now)) {
    if (!same(before?.[k], now?.[k])) out[k] = nameChanges(before?.[k], now?.[k]) || true
  }
  return out
}

/** What was changed here since `base` – the body of PUT /api/config/changes ({ changes }). */
export function changesOf(base, now) {
  const changes = {}
  for (const kind of KINDS) {
    const old = byId(base[kind])
    const list = now[kind] || []
    const ids = new Set(list.map((x) => x.id))
    const items = []
    list.forEach((item, i) => {
      const before = old.get(item.id)
      if (!before) items.push({ item, after: list[i - 1]?.id ?? null })
      else if (!same(before, item)) items.push({ item, fields: fieldsOf(before, item) })
    })
    const deleted = [...old.keys()].filter((id) => !ids.has(id))
    if (items.length || deleted.length) changes[kind] = { items, deleted }
  }
  const fields = fieldsOf(base.settings, now.settings)
  if (Object.keys(fields).length) {
    changes.settings = { item: Object.fromEntries(Object.keys(fields).filter((k) => now.settings[k] !== undefined).map((k) => [k, now.settings[k]])), fields }
  }
  for (const k of NAMES) {
    const [before, after] = [base[k] || [], now[k] || []]
    if (!same(before, after)) changes[k] = { add: without(after, before), remove: without(before, after) }
  }
  return changes
}

/** Take over the fields of `theirs` (server) that were not changed here (mine compared with before).
 *  groups: field by field also within a group of fields, which stays the same object (settings: an open section holds
 *  on to its group). */
function mergeFields(target, mine, before, theirs, groups = false) {
  for (const k of keysOf(mine, before, theirs)) {
    let value = theirs[k]
    if (groups && isGroup(target[k]) && isGroup(mine[k]) && isGroup(value)) {
      mergeFields(target[k], mine[k], isGroup(before?.[k]) ? before[k] : {}, value, true)
      continue
    }
    if (!same(mine[k], before?.[k])) {   // changed here: stays – lists of names take both changes
      const here = nameChanges(before?.[k], mine[k])
      if (!here || !isNames(value)) continue
      value = applyNames(value, here)   // theirs first, in whatever order: the own change can still be told as names added and removed
    }
    if (same(value, mine[k])) continue
    if (value === undefined) delete target[k]
    else target[k] = copy(value)
  }
}

/** Merge the state of the server into `target` (S.config or the remembered state for "Undo"). now: target as a plain
 *  object. Objects stay the same ones – open pages and sheets hold on to them. */
export function mergeInto(target, now, base, server) {
  for (const kind of KINDS) {
    const before = byId(base[kind])
    const mine = byId(now[kind])
    const theirs = byId(server[kind])
    const list = (target[kind] ??= [])
    for (let i = list.length - 1; i >= 0; i--) {
      const { id } = list[i]
      const there = theirs.get(id)
      if (there) mergeFields(list[i], mine.get(id), before.get(id), there)
      else if (before.has(id) && same(mine.get(id), before.get(id))) list.splice(i, 1)   // deleted elsewhere (a change here wins)
    }
    let previous = null
    for (const there of server[kind] || []) {
      if (!mine.has(there.id) && !before.has(there.id)) {   // new from elsewhere (known before: deleted here)
        const at = previous === null ? 0 : list.findIndex((x) => x.id === previous) + 1 || list.length
        list.splice(at, 0, copy(there))
      }
      previous = there.id
    }
  }
  target.settings ??= {}
  mergeFields(target.settings, now.settings || {}, base.settings, server.settings || {}, true)
  for (const k of NAMES) {
    const [old, there] = [base[k] || [], server[k] || []]
    const merged = applyNames(there, { add: without(now[k] || [], old), remove: without(old, now[k] || []) })
    if (!same(merged, now[k])) target[k] = merged
  }
}

/** An editor worked on a copy (`mine`) of an item that looked like `before` when it was opened: the copy with what others
 *  changed in the item (`now`) meanwhile. */
export function withOthers(mine, before, now) {
  const out = copy(mine)
  mergeFields(out, mine, before, now)
  return out
}

/** The answer to a save never came. Which of its changes (from `base` to `sent`) does the server have?
 *  -> `base` with those: compared with it, a change undone here in the meantime is one again and gets sent. */
export function arrived(base, sent, server) {
  const out = copy(base)
  // a list of names: others may have changed it as well
  const hasNames = (list, how) => !!how && isNames(list) && !without(how.add, list).length && !how.remove.some((x) => list.includes(x))
  const take = (target, before, now, there, keys = keysOf(before, now)) => {
    for (const k of keys) {
      if (same(before?.[k], now?.[k])) continue
      if (!same(there?.[k], now?.[k]) && !hasNames(there?.[k], nameChanges(before?.[k], now?.[k]))) continue
      if (now?.[k] === undefined) delete target[k]
      else target[k] = copy(now[k])
    }
  }
  for (const kind of KINDS) {
    const [before, now, there] = [byId(base[kind]), byId(sent[kind]), byId(server[kind])]
    out[kind] = (out[kind] || []).filter((x) => now.has(x.id) || there.has(x.id))   // deleted
    for (const x of out[kind]) if (now.has(x.id) && there.has(x.id)) take(x, before.get(x.id), now.get(x.id), there.get(x.id))
    for (const [id, x] of now) if (!before.has(id) && there.has(id)) out[kind].push(copy(x))   // new
  }
  take(out.settings ??= {}, base.settings, sent.settings, server.settings)
  take(out, base, sent, server, NAMES)
  return out
}

/** Changes taken apart: hidden suggestions, the settings, every item and every deleted one on their own.
 *  -> [{ kind, id, item, changes }] – changes: as from changesOf(); item: missing for a deleted one and the first two */
function apart(changes) {
  const out = []
  // hidden ones first: a music world the server made by itself only stays deleted once its scene is hidden
  for (const k of [...NAMES, 'settings']) if (changes[k]) out.push({ kind: 'settings', changes: { [k]: changes[k] } })
  for (const kind of KINDS) {
    for (const entry of changes[kind]?.items || []) out.push({ kind, id: entry.item.id, item: entry.item, changes: { [kind]: { items: [entry], deleted: [] } } })
  }
  for (const kind of [...KINDS].reverse()) {   // playlists before what they refer to
    for (const id of changes[kind]?.deleted || []) out.push({ kind, id, changes: { [kind]: { items: [], deleted: [id] } } })
  }
  return out
}

/** The server refuses several changes as a whole: send each on its own, so that one that no longer fits does not take the
 *  others with it. What was refused is tried again after the others – it may need one of them.
 *  send(changes) throws what api() throws; without a connection this does too. -> the refused ones (see apart()) */
export async function sendApart(changes, send) {
  let open = apart(changes)
  for (let count = Infinity; open.length && open.length < count;) {
    count = open.length
    const refused = []
    for (const one of open) {
      try {
        await send(one.changes)
      } catch (e) {
        if (e.offline) throw e
        refused.push(one)
      }
    }
    open = refused
  }
  return open
}
