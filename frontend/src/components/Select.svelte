<!--
  Dropdown list. options: [[value, text], …] or groups { group: 'Title', options: [[value, text], …] }.
  The value delivered is always a string (as with any <select>). In a settings Row without an aria-label of its own,
  the row's label names it.
-->
<script>
  import { getContext } from 'svelte'

  let { options, value = $bindable(), onchange = undefined, ...rest } = $props()
  const row = getContext('row')
  const same = (v) => String(v) === String(value ?? '')
</script>

<select aria-labelledby={rest['aria-label'] ? undefined : row} {...rest} onchange={(e) => { value = e.currentTarget.value; onchange?.(value) }}>
  {#each options as o, i (i)}
    {#if Array.isArray(o)}
      <option value={o[0]} selected={same(o[0])}>{o[1]}</option>
    {:else}
      <optgroup label={o.group}>
        {#each o.options as [v, l] (v)}
          <option value={v} selected={same(v)}>{l}</option>
        {/each}
      </optgroup>
    {/if}
  {/each}
</select>
