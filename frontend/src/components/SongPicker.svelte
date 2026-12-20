<!-- Song search (the songs of the server's /api/search). onpick(song: { id, title, artist, album, cover });
     exclude: song ids that are not offered. -->
<script>
  import Icon from './Icon.svelte'
  import Avatar from './Avatar.svelte'
  import { api } from '../lib/api.js'
  import { t } from '../lib/i18n.svelte.js'

  let { placeholder, onpick, exclude = [] } = $props()
  let q = $state('')
  let sel = $state(0)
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
      api(`/api/search?q=${encodeURIComponent(s)}`).then((r) => { if (asked === s) found = r.songs || [] }).catch(() => {})
    }, 250)
  })
  const items = $derived(found.filter((x) => !exclude.includes(x.id)))

  function pick(x) {
    q = ''
    open = false
    onpick({ id: x.id, title: x.title, artist: x.artist, album: x.album, cover: x.albumId ? `al-${x.albumId}` : null })
  }
  function keydown(e) {
    if (e.key === 'ArrowDown') { sel = Math.min(sel + 1, items.length - 1); e.preventDefault() }
    else if (e.key === 'ArrowUp') { sel = Math.max(sel - 1, 0); e.preventDefault() }
    else if (e.key === 'Enter' && items[sel]) { e.preventDefault(); pick(items[sel]) }
    else if (e.key === 'Escape') open = false
  }
</script>

<div class="search max-w-none">
  <Icon name="search" size={18} />
  <input placeholder={placeholder ?? t('Search songs …')} autocomplete="off" bind:value={q}
    oninput={() => { sel = 0; open = true }} onkeydown={keydown} onblur={() => setTimeout(() => (open = false), 150)} />
  {#if open && items.length}
    <div class="search-results">
      {#each items as x, i (x.id)}
        <div class={['sr-item', { sel: i === Math.min(sel, items.length - 1) }]} role="option" aria-selected={i === sel} tabindex="-1"
          onmousedown={(e) => { e.preventDefault(); pick(x) }}>
          <Avatar name={x.artist} id={x.artistId} size={34} />
          <div class="ell"><div class="ell">{x.title}</div><div class="tiny muted ell">{x.artist} · {x.album}</div></div>
        </div>
      {/each}
    </div>
  {/if}
</div>
