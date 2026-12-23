<!-- Album as a card: large cover, name, a line below. A click opens the artist. a.fav: by a favorite band. -->
<script>
  import Cover from '../../components/Cover.svelte'
  import Icon from '../../components/Icon.svelte'
  import { openArtist } from '../../lib/artist.js'
  import { t } from '../../lib/i18n.svelte.js'

  let { a, sub, cover = a.cover, size = 190 } = $props()
</script>

<button type="button" class="pcard m-0 text-left" onclick={() => openArtist(a.artist)}>
  <div class="relative">
    <Cover id={cover} {size} class="w-full! h-auto! aspect-square rounded-card" />
    {#if a.fav}<span class="badge-mix inline-flex items-center gap-1 max-w-[calc(100%-16px)] max-mobile:px-1.5"><Icon name="heart" size={12} class="shrink-0 max-mobile:hidden" /><span class="ell">{t('Favorite band')}</span></span>{/if}
  </div>
  <div class="min-w-0">
    <div class="t">{a.name}</div>
    <div class="s ell block">{sub}</div>
  </div>
</button>
