<!--
  One setting: label + explanation on the left, input on the right (below it on the phone).
  full: content below the label across the full width (lists, tiles).
  The label also names the control for screen readers: Toggle, NumInput, Select and Seg without a label of their own
  take its id from the context 'row' (a plain <input> needs its own aria-label).
-->
<script>
  import { setContext } from 'svelte'

  let { label, hint = '', full = false, children } = $props()
  const uid = $props.id()
  const id = `${uid}-label`
  setContext('row', id)
</script>

<div class={['set-row grid gap-4 items-center py-3 border-t border-line max-mobile:gap-2',
  full ? 'grid-cols-[minmax(0,1fr)]' : 'grid-cols-[minmax(0,1fr)_auto] max-mobile:grid-cols-[minmax(0,1fr)]']}>
  <div class="grid gap-[3px] min-w-0">
    <b {id}>{label}</b>
    {#if hint}<div class="hint">{hint}</div>{/if}
  </div>
  {#if full}
    {@render children?.()}
  {:else}
    <div class="flex justify-end min-w-0 max-mobile:justify-start">{@render children?.()}</div>
  {/if}
</div>
