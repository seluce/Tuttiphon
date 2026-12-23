<!-- Bands similar to your favorites that are not in the library yet (band knowledge: ListenBrainz, Deezer, Last.fm) –
     each links to its page at ListenBrainz. -->
<script>
  import Icon from '../../components/Icon.svelte'
  import { isAdmin, defaultOwner } from '../../lib/state.svelte.js'
  import { api } from '../../lib/api.js'
  import { t } from '../../lib/i18n.svelte.js'
  import { bandPage } from '../../lib/artist.js'

  const admin = isAdmin()
  const FIRST = 6   // this many first, the rest on request
  let d = $state.raw(null)
  let error = $state(null)
  let all = $state(false)
  const owner = defaultOwner()?.id   // your own person (administrators without one: the family's)
  function load() {
    error = null
    api(`/api/missing${owner ? `?person=${encodeURIComponent(owner)}` : ''}`).then((r) => (d = r)).catch((e) => (error = e.message))
  }
  load()
</script>

{#if error}
  <!-- not just the heading: it could not be loaded -->
  <div class="card flex items-center gap-3 flex-wrap">
    <span class="muted small flex-1 min-w-[12rem]">{error}</span>
    <button class="btn sm" onclick={load}><Icon name="refresh" size={15} />{t('Try again')}</button>
  </div>
{:else if !d}
  <div class="skel h-[120px]"></div>
{:else if !d.sources}
  <!-- as before: a card that looks like a note -->
  <div class="card note px-3.5 py-3 rounded-small bg-surface-2">
    {t('With ListenBrainz or Deezer, Tuttiphon shows bands here that resemble your favorites but are not in the library yet.')}
    {#if admin}<a class="link" href="#/einstellungen/intel">{t('Turn on →')}</a>{:else}{t('The administrator sets this up.')}{/if}
  </div>
{:else if !d.missing.length}
  <p class="muted small">{t('No data yet – it is created during the next run of “Understand music”.')}</p>
{:else}
  <div class="grid grid-cols-[repeat(auto-fill,minmax(230px,1fr))] gap-2.5">
    {#each all ? d.missing : d.missing.slice(0, FIRST) as m}
      <a class="grid grid-cols-[32px_minmax(0,1fr)_auto] gap-2.5 items-center px-3 py-2.5 rounded-card bg-surface border border-line no-underline hover:border-line-2"
        href={bandPage(m.artist, m.mbid)} target="_blank" rel="noopener">
        <div class="hi"><Icon name="music" size={18} /></div>
        <div class="min-w-0"><b class="ell block">{m.artist}</b><div class="tiny muted ell">{t('similar to {names}', { names: m.because.join(', ') })}</div></div>
        <Icon name="external" size={14} />
      </a>
    {/each}
  </div>
  {#if !all && d.missing.length > FIRST}
    <button type="button" class="btn sm ghost mt-2" onclick={() => (all = true)}><Icon name="down" size={16} />{t('Show all {n}', { n: d.missing.length })}</button>
  {/if}
  <p class="hint mt-2">{admin
    ? t('Tap to listen in on ListenBrainz – or as a wish list for Lidarr.')
    : t('Tap to listen in on ListenBrainz. If you like something, the administrator can add it to the library.')}</p>
{/if}
