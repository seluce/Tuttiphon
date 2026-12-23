<!-- Song search (the songs of the server's /api/search). onpick(song: { id, title, artist, album, cover });
     exclude: song ids that are not offered. -->
<script>
  import Icon from './Icon.svelte'
  import Avatar from './Avatar.svelte'
  import { api } from '../lib/api.js'
  import { t } from '../lib/i18n.svelte.js'

  let { placeholder, onpick, exclude = [] } = $props()
  let q = $state('')
  let chosen = $state(null)   // id of the song chosen with the arrow keys – not its position: songs may still arrive
  let open = $state(false)
  let found = $state.raw([])

  // only the server knows the songs – ask shortly after typing
  let timer, asked = ''
  $effect(() => {
    const s = q.trim()
    clearTimeout(timer)
    if (s.length < 2) { asked = ''; found = []; return }
    timer = setTimeout(() => {
      asked = s
      api(`/api/search?q=${encodeURIComponent(s)}`).then((r) => { if (asked === s) found = r.songs || [] })
        .catch(() => { if (asked === s) found = [] })   // the songs of the text before do not match this one
    }, 250)
  })
  const items = $derived(found.filter((x) => !exclude.includes(x.id)))
  const sel = $derived(Math.max(0, items.findIndex((x) => x.id === chosen)))   // (none: the first one)

  function pick(x) {
    q = ''
    open = false
    onpick({ id: x.id, title: x.title, artist: x.artist, album: x.album, cover: x.albumId ? `al-${x.albumId}` : null })
  }
  function keydown(e) {
    if (e.key === 'ArrowDown') { chosen = items[Math.min(sel + 1, items.length - 1)]?.id; e.preventDefault() }
    else if (e.key === 'ArrowUp') { chosen = items[Math.max(sel - 1, 0)]?.id; e.preventDefault() }
    else if (e.key === 'Enter' && items[sel]) { e.preventDefault(); pick(items[sel]) }
    else if (e.key === 'Escape' && open && items.length) { e.preventDefault(); open = false }   // only the list – not the sheet around it
  }
</script>

<div class="search max-w-none">
  <Icon name="search" size={18} />
  <input placeholder={placeholder ?? t('Search songs …')} autocomplete="off" bind:value={q}
    oninput={() => { chosen = null; open = true }} onkeydown={keydown} onblur={() => setTimeout(() => (open = false), 150)} />
  {#if open && items.length}
    <div class="search-results">
      {#each items as x, i (x.id)}
        <div class={['sr-item', { sel: i === sel }]} role="option" aria-selected={i === sel} tabindex="-1"
          onmousedown={(e) => { e.preventDefault(); pick(x) }}>
          <Avatar name={x.artist} id={x.artistId} size={34} />
          <div class="ell"><div class="ell">{x.title}</div><div class="tiny muted ell">{x.artist} · {x.album}</div></div>
        </div>
      {/each}
    </div>
  {/if}
</div>
