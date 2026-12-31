<!--
  Sound map (#/karte, linked from Discover): every song of the library by sound – what sounds alike lies close
  together, the colors are the music worlds (soundmap.py on the server). A dot opens the song sheet; the search
  zooms onto a band or a song; “What I listen to” lights up the songs your own person played; “Mark an area” draws
  a line around songs and keeps them as a mix from examples (/api/soundmap/area → lib/song.js keepExamples).
-->
<script module>
  // the map of the last visit – shown at once, the fresh one replaces it
  let cache = null
  let heardCache = null   // { person, ids: Set, at: when it was asked for }
</script>

<script>
  import { onMount } from 'svelte'
  import Icon from '../components/Icon.svelte'
  import Glyph from '../components/Glyph.svelte'
  import PageHead from '../components/PageHead.svelte'
  import Empty from '../components/Empty.svelte'
  import Loading from '../components/Loading.svelte'
  import MapView from './soundmap/MapView.svelte'
  import { myPerson } from '../lib/state.svelte.js'
  import { api } from '../lib/api.js'
  import { toast } from '../lib/overlay.svelte.js'
  import { openSong, keepExamples } from '../lib/song.js'
  import { palette, lightTheme } from '../lib/soundmap.js'
  import { searchable } from '../lib/format.js'
  import { t, tn } from '../lib/i18n.svelte.js'

  const POLL = 5000   // while the first map is being drawn: ask again after this long
  const HEARD_FOR = 5 * 60000   // what was played is asked for again after this long

  let data = $state.raw(cache)
  let error = $state(null)
  let view = $state()
  let q = $state('')
  let searchOpen = $state(false)
  let sel = $state(0)
  let focus = $state.raw(null)   // { kind: 'band'|'song', i, flags, name, count }
  let heardOn = $state(false)
  let heard = $state.raw(null)   // Uint8Array per dot
  let heardLoading = $state(false)
  let lasso = $state(false)
  let line = $state(null)
  let marked = $state.raw(null)   // [indices] inside the line
  let keeping = $state(false)
  const light = lightTheme()

  let timer
  function load() {
    api('/api/soundmap')
      .then((d) => {
        data = d
        error = null
        if (d.state === 'ready') cache = d
        else if (d.state === 'preparing') timer = setTimeout(load, POLL)
      })
      .catch((e) => {
        if (!data) error = e.message
        else if (data.state === 'preparing') timer = setTimeout(load, POLL)   // away for a moment: keep asking
      })
  }
  onMount(() => {
    load()
    return () => clearTimeout(timer)
  })

  const ready = $derived(data?.state === 'ready' ? data : null)
  const colors = $derived(ready ? palette(ready.worlds.length, light) : [])
  const none = light ? '#a3a3b5' : '#56566a'
  // the music worlds that have dots, with their number of songs – for the legend
  const legend = $derived.by(() => {
    if (!ready) return []
    const count = new Map()
    for (const g of ready.points.world) count.set(g, (count.get(g) || 0) + 1)
    const out = ready.worlds.map((w, g) => ({ ...w, g, n: count.get(g) || 0 })).filter((w) => w.n)
    if (count.get(-1)) out.push({ id: '', name: t('No music world'), g: -1, n: count.get(-1) })
    return out
  })

  // ------------------------------------------------------------------ search: bands and songs on the map
  const names = $derived(ready ? { bands: ready.bands.map(searchable), titles: ready.points.title.map(searchable) } : null)   // as the search compares them
  const bandSongs = $derived.by(() => {
    if (!ready) return []
    const out = ready.bands.map(() => [])
    ready.points.band.forEach((b, i) => out[b].push(i))
    return out
  })
  const found = $derived.by(() => {
    const s = searchable(q.trim())
    if (!ready || s.length < 2) return []
    const bands = []
    ready.bands.forEach((name, b) => { if (names.bands[b].includes(s)) bands.push({ kind: 'band', b, name, n: bandSongs[b].length }) })
    bands.sort((a, c) => (names.bands[a.b].startsWith(s) ? 0 : 1) - (names.bands[c.b].startsWith(s) ? 0 : 1) || c.n - a.n)
    const songs = []
    const titles = ready.points.title
    for (let i = 0; i < titles.length && songs.length < 6; i++) {
      if (names.titles[i].includes(s)) songs.push({ kind: 'song', i, name: titles[i], band: ready.bands[ready.points.band[i]] })
    }
    return [...bands.slice(0, 4), ...songs]
  })

  function choose(x) {
    q = ''
    searchOpen = false
    const P = ready.points
    if (x.kind === 'band') {
      const list = bandSongs[x.b]
      const flags = new Uint8Array(P.id.length)
      let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity
      for (const i of list) {
        flags[i] = 1
        x0 = Math.min(x0, P.x[i]); y0 = Math.min(y0, P.y[i]); x1 = Math.max(x1, P.x[i]); y1 = Math.max(y1, P.y[i])
      }
      focus = { kind: 'band', flags, name: x.name, n: list.length }
      view?.fit(x0, y0, x1, y1)
    } else {
      const flags = new Uint8Array(P.id.length)
      flags[x.i] = 1
      focus = { kind: 'song', i: x.i, flags, name: x.name, band: x.band }
      const r = ready.scale * 0.05
      view?.fit(P.x[x.i] - r, P.y[x.i] - r, P.x[x.i] + r, P.y[x.i] + r)
    }
  }
  function keydown(e) {
    if (e.key === 'ArrowDown') { sel = Math.min(sel + 1, found.length - 1); e.preventDefault() }
    else if (e.key === 'ArrowUp') { sel = Math.max(sel - 1, 0); e.preventDefault() }
    else if (e.key === 'Enter' && found[sel]) { e.preventDefault(); choose(found[sel]) }
    else if (e.key === 'Escape') searchOpen = false
  }

  // ------------------------------------------------------------------ what I listen to
  const mine = $derived(myPerson())
  async function toggleHeard() {
    if (heardOn) { heardOn = false; return }
    const P = ready.points
    if (!heardCache || heardCache.person !== mine?.id || Date.now() - heardCache.at > HEARD_FOR) {
      heardLoading = true
      try {
        const r = await api('/api/soundmap/heard')
        heardCache = { person: mine?.id, ids: new Set(r.ids || []), at: Date.now() }
      } catch (e) {
        toast(e.message, { error: true })
        return
      } finally {
        heardLoading = false
      }
    }
    heard = Uint8Array.from(P.id, (id) => (heardCache.ids.has(id) ? 1 : 0))
    heardOn = true
  }
  const heardCount = $derived(heardOn && heard ? heard.reduce((a, b) => a + b, 0) : 0)

  // ------------------------------------------------------------------ a part of the map as a mix
  function toggleLasso() {
    lasso = !lasso
    if (!lasso) { line = null; marked = null }
  }
  function onlasso(list) {
    marked = list.length ? list : null
    if (!list.length) line = null
  }
  const markedFlags = $derived.by(() => {
    if (!marked || !ready) return null
    const flags = new Uint8Array(ready.points.id.length)
    for (const i of marked) flags[i] = 1
    return flags
  })
  const markedBands = $derived.by(() => {
    if (!marked || !ready) return []
    const count = new Map()
    for (const i of marked) count.set(ready.points.band[i], (count.get(ready.points.band[i]) || 0) + 1)
    return [...count.entries()].sort((a, b) => b[1] - a[1]).map(([b]) => ready.bands[b])
  })
  async function keep() {
    keeping = true
    try {
      const r = await api('/api/soundmap/area', { body: { ids: marked.map((i) => ready.points.id[i]) } })
      keepExamples(r.like, { area: r.area, source: 'karte', message: t('Mix created – songs like this area of the sound map, new every week') })   // i18n-ignore: source
    } catch (e) {
      toast(e.message, { error: true })
    } finally {
      keeping = false
    }
  }

  // which dots are bright: the marked part, else the search, else what I listen to
  const bright = $derived(markedFlags || focus?.flags || (heardOn ? heard : null))

  function pick(i) {
    const P = ready.points
    openSong({ id: P.id[i], title: P.title[i], artist: ready.bands[P.band[i]] })
  }
</script>

<div class="page">
  <PageHead title={t('Sound map')} eyebrow={t('Discover')}
    sub={t('Every song of the library by sound – what sounds alike lies close together, the colors are the music worlds. Tap a dot to listen.')} />

  {#if error}
    <Empty icon="alert" title={t('The sound map could not be loaded')} text={error} />
  {:else if !data}
    <Loading text={t('Loading the sound map …')} />
  {:else if data.state === 'none'}
    <Empty icon="waves" title={t('No sound map yet')} text={t('The sound map comes from the AI sound analysis – it appears as soon as songs are analyzed.')} />
  {:else if data.state === 'few'}
    <Empty icon="waves" title={t('No sound map yet')}
      text={t('The sound map appears once {needed} songs are analyzed – {count} so far.', { needed: data.needed, count: data.analysed })} />
  {:else if data.state === 'preparing'}
    <Loading text={t('The sound map is being drawn – the first time takes about a minute.')} />
  {:else if ready}
    <div class="flex flex-wrap items-center gap-2.5 mb-3">
      <div class="search min-w-[220px]">
        <Icon name="search" size={18} />
        <input placeholder={t('Find a band or song …')} autocomplete="off" bind:value={q}
          oninput={() => { sel = 0; searchOpen = true }} onkeydown={keydown} onblur={() => setTimeout(() => (searchOpen = false), 150)} />
        {#if searchOpen && found.length}
          <div class="search-results">
            {#each found as x, k (x.kind + (x.b ?? x.i))}
              <div class={['sr-item', { sel: k === Math.min(sel, found.length - 1) }]} role="option" aria-selected={k === sel} tabindex="-1"
                onmousedown={(e) => { e.preventDefault(); choose(x) }}>
                <Icon name={x.kind === 'band' ? 'users' : 'music'} size={17} class="muted shrink-0" />
                <div class="ell">
                  <div class="ell">{x.name}</div>
                  <div class="tiny muted ell">{x.kind === 'band' ? tn(x.n, '{n} song', '{n} songs') : x.band}</div>
                </div>
              </div>
            {/each}
          </div>
        {/if}
      </div>
      {#if mine}
        <button type="button" class={['toggle', { on: heardOn }]} aria-pressed={heardOn} disabled={heardLoading} onclick={toggleHeard}>
          <Icon name={heardLoading ? 'loader' : 'headphones'} size={16} class={heardLoading ? 'animate-spin' : ''} />{t('What I listen to')}
        </button>
      {/if}
      <button type="button" class={['toggle', { on: lasso }]} aria-pressed={lasso} onclick={toggleLasso}>
        <Icon name="lasso" size={16} />{t('Mark an area')}
      </button>
    </div>

    {#if focus}
      <div class="flex flex-wrap items-center gap-2 mb-3">
        <span class="chip">
          {#if focus.kind === 'song'}
            <button type="button" class="link ell" onclick={() => pick(focus.i)}>{focus.name}</button><span class="n">{focus.band}</span>
          {:else}
            <span class="ell">{focus.name}</span><span class="n">{tn(focus.n, '{n} song', '{n} songs')}</span>
          {/if}
          <button type="button" class="x" title={t('remove')} aria-label={t('Remove “{name}”', { name: focus.name })} onclick={() => (focus = null)}>×</button>
        </span>
      </div>
    {:else if heardOn}
      <p class="hint mb-3">{heardCount ? tn(heardCount, '{n} song you have played is lit up.', '{n} songs you have played are lit up.') : t('You have not played any song of the map yet.')}</p>
    {/if}
    {#if marked}
      <div class="marked">
        <div class="min-w-0 grid">
          <b>{tn(marked.length, '{n} song', '{n} songs')} · {tn(markedBands.length, '{n} band', '{n} bands')}</b>
          <span class="muted small ell">{markedBands.slice(0, 4).join(', ')}{markedBands.length > 4 ? ' …' : ''}</span>
        </div>
        <div class="btns">
          <button type="button" class="btn primary sm" disabled={keeping} onclick={keep}><Icon name="pin" size={15} />{t('Keep as mix')}</button>
          <button type="button" class="btn ghost sm" onclick={() => { marked = null; line = null }}>{t('Discard')}</button>
        </div>
      </div>
    {:else if lasso}
      <p class="hint mb-3">{t('Draw a line around the songs your mix should sound like.')}</p>
    {/if}

    <MapView bind:this={view} bind:line points={ready.points} bands={ready.bands} scale={ready.scale} {colors} {none} {bright}
      ring={focus?.kind === 'song' ? focus.i : -1} {lasso} onpick={pick} {onlasso} />

    <div class="legend">
      {#each legend as w (w.g)}
        <span><i style:background={w.g < 0 ? none : colors[w.g]}></i>{#if w.icon}<Glyph value={w.icon} size={14} />{/if}{w.name}</span>
      {/each}
    </div>
  {/if}
</div>

<style>
  .marked { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px 14px; margin-bottom: 12px; padding: 10px 14px; border-radius: var(--radius-card); background: var(--surface-2); border: 1px solid var(--accent); }
  .legend { display: flex; flex-wrap: wrap; gap: 6px 16px; margin-top: 14px; font-size: .84rem; color: var(--text-2); }
  .legend span { display: inline-flex; align-items: center; gap: 6px; }
  .legend i { width: 10px; height: 10px; border-radius: 50%; flex-shrink: 0; }
</style>
