<!-- Icon picker (for music worlds, vibes, people). onpick receives "i:name". -->
<script>
  import Icon from './Icon.svelte'
  import { MOTIFS, hasIcon, glyphName } from '../lib/icons.js'
  import { t } from '../lib/i18n.svelte.js'

  let { value = '', onpick } = $props()
  let picked = $state(null)
  const current = $derived(picked ?? glyphName(value))
  // what each of the MOTIFS shows – tooltip and name for screen readers
  const NAMES = $derived({
    teddy: t('Teddy bear'), baby: t('Baby'), swords: t('Swords'), tree: t('Trees'), clover: t('Clover'),
    skull: t('Skull'), ghost: t('Ghost'), disco: t('Disco ball'), party: t('Confetti'), tent: t('Tent'),
    flag: t('Flag'), headphones: t('Headphones'), guitar: t('Guitar'), piano: t('Piano'),
    notes: t('Sixteenth notes'), music: t('Eighth notes'), mic: t('Microphone'), waves: t('Sound waves'),
    radio: t('Radio'), cassette: t('Cassette'), disc: t('Disc'), player: t('MP3 player'),
    smartphone: t('Smartphone'), gamepad: t('Game controller'), zap: t('Lightning'), palm: t('Palm tree'),
    campfire: t('Campfire'), footprints: t('Footprints'), bed: t('Bed'), moon: t('Moon'), sun: t('Sun'),
    flower: t('Flower'), leaf: t('Leaf'), snowflake: t('Snowflake'), xmas: t('Christmas tree'),
    calendar: t('Calendar'), star: t('Star'), heart: t('Heart'), new: t('Plus sign'), repeat: t('Repeat arrows'),
    home: t('House'), user: t('Person'), users: t('People'), smile: t('Smiley'), cat: t('Cat'), crown: t('Crown'),
    rocket: t('Rocket'), sparkles: t('Sparkles'), globe: t('Globe'), compass: t('Compass'), trophy: t('Trophy'),
    flame: t('Flame'),
  })
</script>

<div class="grid gap-1.5 grid-cols-[repeat(auto-fill,minmax(40px,1fr))]">
  {#each MOTIFS.filter(hasIcon) as m (m)}
    <button type="button" title={NAMES[m]} aria-label={NAMES[m]} aria-pressed={current === m}
      class="grid place-items-center h-10 rounded-[10px] border transition-colors
        {current === m ? 'bg-accent border-accent text-white' : 'bg-surface border-line text-text-2 hover:border-line-2 hover:text-text'}"
      onclick={() => { picked = m; onpick?.(`i:${m}`) }}>
      <Icon name={m} size={20} />
    </button>
  {/each}
</div>
