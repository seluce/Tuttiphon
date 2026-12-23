<!-- "To review" (start page): notes from /api/inbox with their actions, can be hidden. -->
<script>
  import { untrack } from 'svelte'
  import Icon from '../../components/Icon.svelte'
  import { S, changed, snapshot, runTask, findWelt, findPerson, save, loadPlaylists } from '../../lib/state.svelte.js'
  import { O, toast, confirmDialog } from '../../lib/overlay.svelte.js'
  import { go } from '../../lib/router.svelte.js'
  import { api } from '../../lib/api.js'
  import { openArtist } from '../../lib/artist.js'
  import { openTakeover } from '../../lib/takeover.js'
  import { openEnvModal } from '../../lib/settings-info.js'
  import { cache } from './cache.svelte.js'
  import { t, tn } from '../../lib/i18n.svelte.js'

  const ICONS = { cred: 'lock', deezer: 'star', hand: 'folder', new: 'sparkles', auto: 'check', scenes: 'globe', low: 'alert', gone: 'trash', untagged: 'sliders',
    unused: 'pause', dup: 'copy', autowelt: 'globe', autowelten: 'globe', taste: 'sliders', child: 'baby', offer: 'settings', stray: 'alert' }
  // settings an offer may turn on right here – the same list as suggest.SWITCH_ON on the server
  const SWITCH_ON = ['backup.enabled', 'watch.enabled']
  const kind = (k) => k.split(/[|-]/)[0]
  const items = $derived((cache.inbox || []).filter((x) => !S.config.ignored.includes(x.key)))   // (an answer still on its way may have it)
  const list = $derived(items.slice(0, cache.todoAll ? 99 : 5))

  function hide(it) {
    S.config.ignored.push(it.key)
    changed()
  }

  // After the band's window ("Assign music world …") closes: ask again – a band put into a world is no longer "new"
  let refresh = false
  $effect(() => {
    if (O.sheet || !refresh) return
    refresh = false
    untrack(() => save().then(() => api('/api/inbox')).then((d) => (cache.inbox = d)).catch(() => {}))
  })

  // Playlists that no longer belong to Tuttiphon: the next run takes them out of Navidrome (they show up in the apply bar)
  async function removeStrays(a) {
    const n = a.files.length
    if (!await confirmDialog(t('Remove from the music apps?'), tn(n, '{n} playlist is removed from the music apps. Its rules are then gone.', '{n} playlists are removed from the music apps. Their rules are then gone.'), t('Remove'), true)) return
    try {
      await api('/api/strays/remove', { body: { files: a.files } })
      cache.inbox = (cache.inbox || []).filter((x) => !(x.actions || []).includes(a))
      await loadPlaylists()
    } catch (e) {
      toast(e.message, { error: true })
    }
  }

  function act(a) {
    if (a.do === 'settings') return openEnvModal()
    if (a.do === 'artist') {
      openArtist(a.artist)
      refresh = true
      return
    }
    if (a.do === 'task') return runTask(a.steps)
    if (a.do === 'takeover') return openTakeover(a.file)
    if (a.do === 'removeStrays') return removeStrays(a)
    if (a.do === 'goto') return go(a.href || { vorschlaege: '#/entdecken', welten: '#/welten', richtungen: '#/richtungen' }[a.tab] || '#/')
    if (a.do === 'edit') return go(`#/playlist/${encodeURIComponent(a.id)}`)
    if (a.do === 'pause' || a.do === 'pauseAll') {   // take unused playlists out of Symfonium – they stay here
      const ids = new Set(a.ids || [a.id])
      const list = S.config.playlists.filter((p) => ids.has(p.id) && (p.status || 'aktiv') === 'aktiv')
      if (!list.length) return
      snapshot()
      for (const p of list) p.status = 'pausiert'
      changed()
      toast(tn(list.length, 'Paused', '{n} playlists paused'), { undo: true })
      cache.inbox = (cache.inbox || []).filter((x) => !(x.actions || []).includes(a))
    }
    if (a.do === 'addToWelt') {
      const w = findWelt(a.welt)
      if (!w) { toast(t('This music world no longer exists'), { error: true }); return }
      snapshot()
      w.artists ??= []
      if (!w.artists.includes(a.artist)) w.artists.push(a.artist)
      changed()
      toast(`${a.artist} → ${w.name}`, { undo: true })
      cache.inbox = (cache.inbox || []).filter((x) => x.key !== `new|${a.artist}`)
    }
    if (a.do === 'undoAssign') {   // take an automatically classified band out again – and keep it out
      const w = findWelt(a.welt)
      if (w) {
        snapshot()
        w.artists = (w.artists || []).filter((x) => x !== a.artist)
        w.excludedArtists ??= []
        if (!w.excludedArtists.includes(a.artist)) w.excludedArtists.push(a.artist)
        changed()
        toast(t('{artist} is no longer in {world}', { artist: a.artist, world: w.name }), { undo: true })
      }
      cache.inbox = (cache.inbox || []).filter((x) => x.key !== `auto|${a.artist}`)
    }
    if (a.do === 'childProfile') {   // children's music belongs to "all" for this person, kid-safe mode on
      const p = findPerson(a.person)
      cache.inbox = (cache.inbox || []).filter((x) => !(x.actions || []).includes(a))
      if (!p) { toast(t('This person does not exist'), { error: true }); return }
      snapshot()
      p.child = true
      p.clean = true
      changed()
      toast(t('{name} is a child profile now', { name: p.name }), { undo: true })
    }
    if (a.do === 'switchOn' && SWITCH_ON.includes(a.setting)) {   // an offer: turn something on that was off
      const [group, key] = a.setting.split('.')
      snapshot()
      S.config.settings[group] ??= {}
      S.config.settings[group][key] = true
      changed()
      toast(t('Turned on'), { undo: true })
      cache.inbox = (cache.inbox || []).filter((x) => !(x.actions || []).includes(a))
    }
    if (a.do === 'removeGone') {
      const w = findWelt(a.welt)
      if (w) {
        snapshot()
        w.artists = (w.artists || []).filter((x) => !a.artists.includes(x))
        changed()
        toast(t('Cleaned up'), { undo: true })
      }
      cache.inbox = (cache.inbox || []).filter((x) => !(x.actions || []).includes(a))
    }
  }
</script>

{#if !cache.inbox}
  <div class="skel h-[76px]"></div>
{:else}
  <div class="todo">
    {#each list as it (it)}
      <div class="todo-item {it.level}">
        <div class="ic"><Icon name={ICONS[kind(it.key)] || 'inbox'} size={18} /></div>
        <div class="min-w-0">
          <b>{it.title}</b>
          <div class="t">{it.text}</div>
          <div class="btns">
            {#each it.actions as a, i (i)}
              <button class="btn sm" onclick={() => act(a)}>{a.label}</button>
            {/each}
            <button class="btn sm ghost ml-auto" title={t('Don’t show again')} onclick={() => hide(it)}>{t('hide')}</button>
          </div>
        </div>
      </div>
    {:else}
      <div class="todo-item">
        <div class="ic bg-[rgba(34,197,94,.15)] text-ok"><Icon name="check" size={18} /></div>
        <div><b>{t('All good')}</b><div class="t">{t('Nothing to do right now.')}</div></div>
      </div>
    {/each}
    {#if items.length > 5}
      <button class="link" onclick={() => (cache.todoAll = !cache.todoAll)}>{cache.todoAll ? t('show less') : tn(items.length - 5, 'show {n} more', 'show {n} more')}</button>
    {/if}
  </div>
{/if}
