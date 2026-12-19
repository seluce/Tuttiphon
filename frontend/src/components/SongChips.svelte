<!-- Song list as chips (title and band), below it the song search. items is changed directly (reactive array of
     { id, title, artist }), then onchange(); exclude: song ids that are not offered (e.g. those of another list);
     max: at most this many – then the search goes. -->
<script>
  import Avatar from './Avatar.svelte'
  import SongPicker from './SongPicker.svelte'
  import { t } from '../lib/i18n.svelte.js'

  let { items, onchange = () => {}, placeholder, exclude = [], max = 10 } = $props()
</script>

<div class="field">
  <div class="chips min-w-0">
    {#each items as x, i (x.id)}
      <span class="chip has-av min-w-0"><Avatar name={x.artist} size={24} /><span class="ell">{x.title} <span class="n">{x.artist}</span></span><button
        type="button" class="x" title={t('remove')} aria-label={t('Remove “{name}”', { name: x.title })}
        onclick={() => { items.splice(i, 1); onchange() }}>×</button></span>
    {:else}
      <span class="muted small px-1.5 py-1">{t('– no song yet –')}</span>
    {/each}
  </div>
  {#if items.length < max}
    <SongPicker {placeholder} exclude={[...items.map((x) => x.id), ...exclude]}
      onpick={(x) => { items.push({ id: x.id, title: x.title, artist: x.artist }); onchange() }} />
  {/if}
</div>
