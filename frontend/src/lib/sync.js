// Saving and reloading the configuration while others change it too – another device, another account, the server itself.
// Nobody's change may undo someone else's: only what was changed here is sent (changesOf), and what changed on the
// server is merged into the page without touching what was changed here meanwhile (mergeInto).
//
// `base` is always the configuration as last exchanged with the server. Everything here works on plain objects; only the
// first argument of mergeInto() may be the reactive S.config. Counterpart on the server: apply_changes() in app/config.py.

export const KINDS = ['welten', 'stile', 'personen', 'playlists']   // i18n-ignore: keys of the configuration
const NAMES = ['dismissed', 'ignored']   // lists of keys

const copy = (x) => (x === undefined ? undefined : JSON.parse(JSON.stringify(x)))
const same = (a, b) => a === b || JSON.stringify(a) === JSON.stringify(b)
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

/** What was changed here since `base` – the body of PUT /api/config ({ changes }). */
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

/** Take over the fields of `theirs` (server) that were not changed here (mine compared with before). */
function mergeFields(target, mine, before, theirs) {
  for (const k of keysOf(mine, before, theirs)) {
    let value = theirs[k]
    if (!same(mine[k], before?.[k])) {   // changed here: stays – lists of names take both changes
      const [here, there] = [nameChanges(before?.[k], mine[k]), nameChanges(before?.[k], theirs[k])]
      if (!here || !there) continue
      value = applyNames(mine[k], there)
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
  mergeFields(target.settings, now.settings || {}, base.settings, server.settings || {})
  for (const k of NAMES) {
    const [old, there] = [base[k] || [], server[k] || []]
    const merged = applyNames(now[k] || [], { add: without(there, old), remove: without(old, there) })
    if (!same(merged, now[k])) target[k] = merged
  }
}
