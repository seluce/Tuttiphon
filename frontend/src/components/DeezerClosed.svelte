<!--
  Note on the card with the state of the stars (start page): Deezer has closed its public interface (app/deezerapi.py) –
  what happens to the stars now. The only place that still names Deezer then. Nothing as long as Deezer answers.
-->
<script>
  import Icon from './Icon.svelte'
  import { S } from '../lib/state.svelte.js'
  import { serverDate } from '../lib/format.js'
  import { t } from '../lib/i18n.svelte.js'

  const closed = $derived(S.status?.deezer?.closed)
  const second = $derived(S.config?.settings?.deezer?.listenbrainz !== false)
</script>

{#if closed}
  <div class="hint flex gap-1.5 items-start my-3">
    <Icon name="alert" size={14} class="shrink-0 mt-0.5" />
    <span>{second
      ? t('Deezer has not answered since {when}. All stars stay, new songs are rated by ListenBrainz.', { when: serverDate(closed) })
      : t('Deezer has not answered since {when}. All stars stay, new songs get none.', { when: serverDate(closed) })}</span>
  </div>
{/if}
