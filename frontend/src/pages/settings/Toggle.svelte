<!-- Switch for obj[key] (if the value is missing, def applies) – saves right away. label: for screen readers, only
     needed outside a Row (inside, the row's label names it). -->
<script>
  import { getContext } from 'svelte'
  import Switch from '../../components/Switch.svelte'
  import { changed } from '../../lib/state.svelte.js'

  let { obj, key, def = true, label = '' } = $props()
  const row = getContext('row')
</script>

<Switch checked={obj[key] ?? def} onchange={(v) => { obj[key] = v; changed() }} {label} hidelabel labelledby={label ? undefined : row} />
