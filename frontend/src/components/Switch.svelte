<!-- On/off switch. <Switch bind:checked={obj.on} onchange={changed} label="…" /> or checked={…} onchange={(v) => …}
     hidelabel: the label only for screen readers (the text stands next to it anyway).
     labelledby: id of a text on the page that names the switch (instead of label). -->
<script>
  let { checked = $bindable(false), onchange = undefined, label = '', hidelabel = false, labelledby = undefined, disabled = false, title = undefined } = $props()
</script>

<label class="switch" {title}>
  <input type="checkbox" {checked} {disabled} aria-labelledby={labelledby}
    onchange={(e) => { checked = e.currentTarget.checked; onchange?.(checked) }} />
  {#if label}<span class={{ 'sr-only': hidelabel }}>{label}</span>{/if}
</label>
