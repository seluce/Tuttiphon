<!--
  One music world: bands, scene and fine-tuning (administrators), or view, like and make a playlist
  from it (users). The data comes from /api/welt and is fetched again after every save.
-->
<script>
  import { untrack } from 'svelte'
  import Icon from '../components/Icon.svelte'
  import Empty from '../components/Empty.svelte'
  import Loading from '../components/Loading.svelte'
  import WeltEdit from './welten/WeltEdit.svelte'
  import WeltView from './welten/WeltView.svelte'
  import { S, findWelt, isAdmin, save } from '../lib/state.svelte.js'
  import { api } from '../lib/api.js'
  import { toast } from '../lib/overlay.svelte.js'
  import { debounce } from '../lib/format.js'
  import { t } from '../lib/i18n.svelte.js'

  let { id } = $props()

  const admin = isAdmin()
  // derived: after “Undo”, S.config is a new object
  const w = $derived(findWelt(id))
  let d = $state.raw(null)
  let error = $state(null)
  /** Counts reloads – editing (e.g. “Add band”) starts over afterwards */
  let loads = $state(0)
  let missed = $state(0)   // tries in a row that did not reach Tuttiphon

  let seq = 0
  let alive = true
  $effect(() => () => { alive = false })
  async function reload() {
    const mine = ++seq
    try {
      await save()   // save first – otherwise the server does not know a world that was just created
      const r = await api(`/api/welt?id=${encodeURIComponent(id)}`)
      if (mine !== seq || !alive) return
      d = r
      error = null
      missed = 0
      loads++
    } catch (e) {
      if (mine !== seq || !alive) return
      if (e.offline) missed++
      // a page that is there stays
      if (!d) error = e.message
      else if (!e.offline) toast(e.message, { error: true })
    }
  }
  const soon = debounce(reload, 700)
  untrack(() => { if (findWelt(id)) reload() })

  // reload after every save (the server computes bands, numbers and suggestions)
  let seen = S.saved
  $effect(() => {
    if (S.saved !== seen) {
      seen = S.saved
      soon()
    }
  })
  // Tuttiphon was away: load again as soon as it is back
  $effect(() => {
    if (!missed || S.offline) return
    const again = setTimeout(reload, 2000 * missed)
    return () => clearTimeout(again)
  })
</script>

{#if !w}
  <div class="page">
    <Empty icon="globe" title={t('This music world doesn’t exist')}><a class="btn" href="#/welten">{t('Go to music worlds')}</a></Empty>
  </div>
{:else}
  <div class="page">
    {#if error}
      <Empty icon="alert" title={t('Error')} text={error}>
        <button class="btn" onclick={() => { error = null; reload() }}><Icon name="refresh" size={16} />{t('Try again')}</button>
      </Empty>
    {:else if !d}
      <Loading />
    {:else if admin}
      {#key w}<WeltEdit {w} {d} {loads} />{/key}
    {:else}
      <WeltView {w} {d} />
    {/if}
  </div>
{/if}
