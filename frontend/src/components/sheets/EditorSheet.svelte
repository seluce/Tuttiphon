<!--
  Playlist editor (side sheet, opened via openEditor() in lib/editor.js): all settings of a playlist
  with a live preview. Works on a copy – only “Save” puts it into S.config.
  SheetHost draws the footer (editorFoot) below the content; it reads its state from `foot`.
-->
<script module>
  import { closeSheet } from '../../lib/overlay.svelte.js'

  // Only one sheet is open at a time – the footer belongs to the editor that is open
  const foot = $state({ label: '', hint: '', disabled: false, save: () => {} })

  export { editorFoot }
</script>

<script>
  import { untrack } from 'svelte'
  import Icon from '../Icon.svelte'
  import Glyph from '../Glyph.svelte'
  import Field from '../Field.svelte'
  import Select from '../Select.svelte'
  import Mosaic from '../Mosaic.svelte'
  import Stack from '../Stack.svelte'
  import ArtistChips from '../ArtistChips.svelte'
  import SongChips from '../SongChips.svelte'
  import TypeField from '../TypeField.svelte'
  import MixFields from '../MixFields.svelte'
  import Switch from '../Switch.svelte'
  import SoundPicker from '../SoundPicker.svelte'
  import { S, findPerson, outOfAll, weltIds, changed, snapshot, findStil, findWelt, soundOf, mixWording,
    creatablePersons, defaultOwner, myPerson, isFamily, isAdmin } from '../../lib/state.svelte.js'
  import { toast, confirmDialog } from '../../lib/overlay.svelte.js'
  import { go } from '../../lib/router.svelte.js'
  import { api } from '../../lib/api.js'
  import { fmt, plural, clone, uid, today, debounce, maxSongs } from '../../lib/format.js'
  import { SORTS, AUSWAHL, stilOptions, openEditor } from '../../lib/editor.js'
  import { ownerOrder, everythingOk, fixTogether } from '../../lib/playlist.js'
  import { withOthers } from '../../lib/sync.js'
  import { t, tn } from '../../lib/i18n.svelte.js'

  let { p0, isNew = false, onSaved = null } = $props()

  /** the bands to add and leave out as lists – without any the fields are missing in S.config */
  function bandLists(q) {
    if (!q.rules) {
      q.addArtists ??= []
      q.excludeArtists ??= []
    }
    return q
  }
  function start(x) {
    const q = clone(x || {})
    q.id ??= uid('playlist')
    // owner: only someone you may create playlists for – otherwise the default owner, or the first one you may
    const may = creatablePersons()
    if (!may.some((o) => o.id === q.person)) q.person = (may.find((o) => o.id === defaultOwner()?.id) || may[0])?.id
    q.welt ??= '*'
    q.stil ??= '*'
    return bandLists(q)
  }
  const p = $state(untrack(() => start(p0)))
  const opened = untrack(() => (isNew ? null : S.config.playlists.find((x) => x.id === p.id)))
  /** the playlist as it was when the editor opened (null: a new one) – p may already carry a change (suggestion, builder) */
  const before = opened ? bandLists(clone(opened)) : null
  /** the copy with what others changed in this playlist while the editor was open */
  function current() {
    const now = before && S.config.playlists.find((x) => x.id === p.id)
    return now ? withOthers($state.snapshot(p), before, clone(now)) : $state.snapshot(p)
  }
  const raw = !!p.rules
  // own sound filter with instruments or themes (from the search): editable here
  const withInstr = !!p.sound?.instruments?.length
  const withThemes = !!p.sound?.themes?.length
  function setSound(key, ids) {
    const next = { ...p.sound, [key]: ids }
    if (!ids.length) delete next[key]
    if (Object.keys(next).length) p.sound = next
    else delete p.sound
  }
  const startName = p.name || ''
  const skipDays = [...new Set([7, 14, 30, p.notPlayedDays || 7])].sort((a, b) => a - b)   // with its own value (“Forgotten favorites”: 90)
  const foldOpen = !raw && !!(p.addArtists.length || p.excludeArtists.length)

  // a mix from examples: sounds like these songs, but not like those – “not like” only next to songs it sounds like.
  // Changed songs drop examples.area (the bands of a part of the sound map): from then on the songs name the mix.
  const like = $state(clone(p.examples?.like || []))
  const unlike = $state(clone(p.examples?.unlike || []))
  const examplesOpen = !!p.examples
  function setExamples() {
    if (like.length) p.examples = { like: $state.snapshot(like), ...(unlike.length ? { unlike: $state.snapshot(unlike) } : {}) }
    else delete p.examples
  }

  let counts = $state.raw(null)
  let prev = $state.raw(null)   // { res } | { invalid } | { error }
  let auto = $state('')         // automatic name from the preview
  let hint = $state('')

  const person = $derived(findPerson(p.person))
  const ids = $derived(weltIds(p))
  const mix = $derived(p.type === 'mix')
  const rv = $derived(p.hits ? 'hits' : p.minRating != null ? String(p.minRating) : '')
  const info = $derived(S.library?.weltInfo || {})
  // Favorite bands, recap and family mix choose on their own – with settings of their own instead of music world or type
  const special = $derived(p.fav ? 'fav' : p.review ? 'review' : p.together ? 'together' : null)
  const isInvalid = () => !everythingOk(p) && weltIds(p).length === 0 && (p.stil || '*') === '*'
  const invalid = $derived(isInvalid())
  // “Everything” as the vibe: with a music world – or where “All × Everything” is allowed (otherwise the list would
  // show the first vibe for a playlist that has none)
  const withEverything = $derived(ids.length > 0 || everythingOk(p))
  // “What everyone likes” belongs to the family – its members are the other people
  const togetherOptions = $derived(S.config.personen.filter((x) => !x.family))
  /** For whom: the people you may create playlists for – “What everyone likes” stays with the family */
  const owners = $derived(ownerOrder(creatablePersons().filter((x) => !p.together || x.family)))
  /** saved only for someone you may create playlists for */
  const ownerOk = $derived(creatablePersons().some((x) => x.id === p.person))
  function toggleTogether(id) {
    const next = p.together.includes(id) ? p.together.filter((x) => x !== id) : [...p.together, id]
    if (next.length >= 2) p.together = next
  }

  // sound vibe chosen or songs it sounds like → only available as a mix
  $effect.pre(() => {
    if ((soundOf(p) || p.examples) && p.type !== 'mix') {
      p.type = 'mix'
      p.mix ??= { size: 40, perArtist: 3, every: 'week' }
    }
  })

  foot.save = doSave
  const fresh = untrack(() => isNew)   // “Create” or “Save” as when it was opened – in the current language
  // a user without a person of their own creates playlists only after the welcome assistant (the server would drop them)
  const needsProfile = $derived(fresh && !isAdmin() && !myPerson())
  $effect.pre(() => {
    foot.label = fresh ? t('Create playlist') : t('Save')
    foot.disabled = invalid || (!ownerOk && !needsProfile)
    foot.hint = ownerOk || needsProfile ? hint : t('There is no person yet. Add one first – every playlist and every profile belongs to a person.')
  })

  const set = (k, v) => {
    if (v === '' || v == null) delete p[k]
    else p[k] = v
  }
  function toggle(id) {
    const next = ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id]
    p.welt = !next.length ? '*' : next.length === 1 ? next[0] : next
  }
  function pickAuswahl(v) {
    delete p.hits
    delete p.minRating
    if (v === 'hits') p.hits = true
    else if (v !== '') p.minRating = Number(v)
  }

  // song counts per vibe – again as soon as the music world or person changes
  let countSeq = 0
  async function loadCounts() {
    const mine = ++countSeq
    let c = null
    try { c = await api('/api/counts', { body: { welt: p.welt, person: p.person, config: S.config } }) } catch { /* without numbers */ }
    if (mine !== countSeq) return   // selection changed in the meantime
    counts = c
  }
  $effect(() => {
    JSON.stringify(p.welt)
    void p.person
    if (!raw) untrack(loadCounts)
  })

  // preview at the top – on every change (slightly delayed)
  let previewSeq = 0
  const refresh = debounce(async () => {
    const mine = ++previewSeq
    const bad = isInvalid()
    hint = bad ? t('Please choose a music world or a vibe.') : ''
    if (bad) { prev = { invalid: true }; return }
    try {
      const res = await api('/api/preview', { body: { ...$state.snapshot(p), config: S.config, sampleSize: 1 } })
      if (mine !== previewSeq) return   // a newer preview is on its way
      auto = res.name
      prev = { res }
    } catch (e) { if (mine === previewSeq) prev = { error: e.message } }
  }, 250)
  $effect(() => {
    JSON.stringify(p)
    untrack(refresh)
  })

  async function convertRaw() {
    const opts = { isNew, onSaved }
    let r
    try {
      r = await api('/api/mapping', { body: { rules: p.rules, name: p.originalName || p.name, person: p.person } })
    } catch (e) {
      toast(e.message, { error: true })
      return
    }
    if (!r.mapping) { toast(t('There is no matching music world for this yet – create it under “Music worlds” first.'), { error: true }); return }
    if (!await confirmDialog(t('Switch to the builder'), t('New: {describe} – {songs}. The playlist stays the same in Navidrome.', { describe: r.mapping.describe, songs: plural(r.mapping.count, 'song', 'songs') }), t('Switch over'))) return
    const q = current()   // the editor opens anew and compares with the playlist as it is then
    delete q.rules; delete q.rulesOp; delete q.sortRaw; delete q.originalName
    Object.assign(q, { welt: r.mapping.welt, stil: r.mapping.stil })
    if (r.mapping.minRating != null) q.minRating = r.mapping.minRating
    openEditor(q, opts)
  }

  let saved = false
  function doSave() {
    if (saved) return   // double click
    if (needsProfile) { closeSheet(); go('#/willkommen'); return }
    if (!ownerOk) return
    if (isInvalid()) { hint = t('Please choose a music world or a vibe.'); return }
    if (p.stil && p.stil !== '*' && !findStil(p.stil)) { hint = t('This vibe no longer exists – please choose another one.'); return }
    if (weltIds(p).some((w) => !findWelt(w))) {
      const ok = weltIds(p).filter((w) => findWelt(w))
      p.welt = ok.length ? ok : '*'
    }
    saved = true
    const then = onSaved   // props can no longer be read after closeSheet()
    const idx = isNew ? -1 : S.config.playlists.findIndex((x) => x.id === p.id)
    const out = fixTogether(current())
    for (const k of ['addArtists', 'excludeArtists']) if (Array.isArray(out[k]) && !out[k].length) delete out[k]
    if (out.type !== 'mix') delete out.mix
    else { delete out.sort; delete out.limit; delete out.notPlayedDays; delete out.weeklyNew }
    snapshot()
    if (idx >= 0) S.config.playlists[idx] = out
    else {
      Object.assign(out, { status: 'aktiv', created: today() })
      out.source ??= 'eigene'
      S.config.playlists.push(out)
    }
    changed()
    closeSheet()
    const name = out.name || auto || t('Playlist')
    toast(S.config.settings.autoApply !== false ? t('“{name}” saved – coming to Navidrome shortly', { name }) : t('“{name}” saved', { name }), { undo: true })
    then?.(out)
  }
</script>

{#snippet editorFoot()}
  <button class="btn primary" disabled={foot.disabled} onclick={() => foot.save()}>{foot.label}</button>
  <button class="btn ghost" onclick={closeSheet}>{t('Cancel')}</button>
  <span class="muted small">{foot.hint}</span>
{/snippet}

{#snippet auswahl()}
  <label class="f">{mix ? t('Which songs?') : t('Selection')}
    <Select options={AUSWAHL} value={rv} onchange={pickAuswahl} />
  </label>
{/snippet}

<!-- Preview -->
<div class="card flat grid grid-cols-[96px_minmax(0,1fr)] gap-4 items-center">
  {#if prev?.invalid}
    <Mosaic marks="music" />
    <div class="muted">{t('Choose below what goes into the playlist.')}</div>
  {:else if prev?.error}
    <div class="err-t col-span-2">{prev.error}</div>
  {:else if prev?.res}
    {const res = $derived(prev.res)}
    {const bands = $derived(plural(res.artistCount, 'band', 'bands'))}
    <Mosaic covers={res.covers} />
    <div class="grid gap-1.5 min-w-0">
      <h2 class="ell">{p.name || res.name}</h2>
      <div class="muted small">
        {p.album
          ? t('This week: {n} songs, one whole album out of {pool} never played', { n: fmt(res.count), pool: fmt(res.pool) })
          : p.mixtape
          ? t('This week: {n} songs by {bands} bands, around one of {pool} liked songs', { n: fmt(res.count), bands: fmt(res.artistCount), pool: fmt(res.pool) })
          : p.episodes
          ? tn(res.pool, 'Today: the next episode of {n} series', 'Today: the next episode of each of {n} series')
          : res.mix
          ? t('{when}: {n} of {pool} matching songs · {bands} · {renew}', { when: mixWording(p)[0], n: fmt(res.count), pool: fmt(res.pool), bands, renew: mixWording(p)[1] })
          : res.count == null
          ? t('Only Navidrome can evaluate these rules – there is no preview here.')
          : res.limit && res.count > res.limit
            ? t('{n} matching songs by {bands} · Navidrome shuffles {limit} of them on every load', { n: fmt(res.count), bands, limit: res.limit })
            : tn(res.count, '{n} matching song by {bands}', '{n} matching songs by {bands}', { bands })}
      </div>
      {#if res.few}
        <div class="warn-t small">{t('Rather few – maybe a lower selection or more music worlds?')}</div>
      {/if}
      <div class="flex gap-2.5 items-center min-w-0">
        <Stack artists={res.topArtists} n={6} size={30} />
        <span class="tiny muted ell min-w-0">{res.topArtists.slice(0, 3).map((a) => a[0]).join(', ')}</span>
      </div>
    </div>
  {/if}
</div>

<!-- Settings (changes to p trigger the preview by themselves) -->
<div class="grid gap-[18px]">
  <label class="f">{t('Name')}
    <input class="input" value={startName} placeholder={auto || t('automatic')} oninput={(e) => set('name', e.currentTarget.value.trim())} />
  </label>

  {#if owners.length > 1}
    <Field label={t('For whom?')}>
      <div class="seg">
        {#each owners as x (x.id)}
          <button type="button" class={{ on: p.person === x.id }} aria-pressed={p.person === x.id} onclick={() => (p.person = x.id)}>
            <Glyph value={x.icon} size={15} class="mr-1.5" />{x.name}
          </button>
        {/each}
      </div>
      <div class="hint">
        {isFamily(person)
          ? S.config.settings.familyEdit === 'admins'
            ? t('For the whole family – everyone sees it in Navidrome and the music apps. Only administrators may change it.')
            : t('For the whole family – everyone sees it in Navidrome and the music apps. Everyone may change it.')
          : person && person.id === myPerson()?.id
            ? t('Only for you – your stars & favorites count.')
            : t('Only for {name} – their stars & favorites count.', { name: person?.name || '?' })}
      </div>
    </Field>
  {/if}

  {#if special === 'review'}
    <div class="note">{t('This playlist shows the most played songs – from what is played in the music apps. It changes on its own on the first of the month; it always stays one playlist.')}</div>
    <div class="frow">
      <label class="f">{t('Period')}
        <Select options={[['month', t('the last month')], ['year', t('the year so far')]]} value={p.review.period || 'month'}
          onchange={(v) => (p.review = { ...p.review, period: v })} />
      </label>
      <label class="f">{t('Songs')}
        <Select options={[['25', '25'], ['50', '50'], ['100', '100']]} value={String(p.mix?.size || 50)}
          onchange={(v) => (p.mix = { ...p.mix, size: Number(v) })} />
      </label>
    </div>
  {:else if special === 'fav'}
    <div class="note">{t('Takes what is new from the favorite bands – those picked by hand and those played most.')}</div>
    <label class="f">{t('How long does something count as new?')}
      <Select options={[['30', plural(30, 'day', 'days')], ['60', plural(2, 'month', 'months')], ['90', plural(3, 'month', 'months')], ['180', t('half a year')]]} value={String(p.fav.days || 60)}
        onchange={(v) => (p.fav = { ...p.fav, days: Number(v) })} />
    </label>
  {:else if p.album}
    <div class="note">{t('Album of the week: one whole album this account has never played, picked by its taste – favorite bands first – in album order. New every Monday; during the week it stays the same.')}</div>
  {:else if p.mixtape}
    <div class="note">{t('Mixtape of the week: 12 songs of different bands around a song this account likes – they belong together like an album, mostly from the same years, with a strong start and a calm ending. New every Monday; during the week it stays the same.')}</div>
  {:else if p.episodes}
    <div class="note">{t('Next episode: for every audio play series this account listened to in the last 3 months, the episode that comes next – the rest of the one begun, otherwise the next one never heard. New every day; the series heard last come first.')}</div>
  {:else if raw}
    <div class="note">
      {#if isAdmin()}
        {t('This playlist still has its own rules, taken over unchanged. You can change name, person, count and order – or switch it to the builder, then everything can be set.')}
        <div class="mt-2.5"><button class="btn sm" onclick={convertRaw}><Icon name="wand" size={16} />{t('Switch to the builder …')}</button></div>
      {:else}
        {t('This playlist still has its own rules, taken over unchanged. You can change name, person, count and order – an administrator can switch it to the builder, then everything can be set.')}
      {/if}
    </div>
  {:else}
    {#if special === 'together'}
      <Field label={t('What everyone likes – whose taste counts?')}>
        <div class="toggles">
          {#each togetherOptions as x (x.id)}
            <button type="button" class={['toggle', { on: p.together.includes(x.id) }]} aria-pressed={p.together.includes(x.id)}
              disabled={!isAdmin() && x.id !== myPerson()?.id} onclick={() => toggleTogether(x.id)}>
              <Glyph value={x.icon} size={15} class="mr-1.5" />{x.name}
            </button>
          {/each}
        </div>
        <div class="hint">{t('Songs everyone likes come up more often. Everyone’s dislikes count.')}</div>
        {#if !isAdmin()}<div class="hint">{t('Everyone switches only themselves on or off – an administrator can do it for everyone.')}</div>{/if}
      </Field>
    {:else if !p.unheard && !p.daytime}<!-- these two are always a mix, the notes below explain them -->
      <TypeField {p} onchange={() => {}} />
    {/if}
    {#if withInstr}<SoundPicker value={p.sound?.instruments || []} onchange={(ids) => setSound('instruments', ids)} />{/if}
    {#if withThemes}<SoundPicker kind="themes" value={p.sound?.themes || []} onchange={(ids) => setSound('themes', ids)} />{/if}
    <Field label={t('Music world – who plays? You can pick several.')}>
      <div class="toggles">
        <button type="button" class={['toggle', { on: !ids.length }]} aria-pressed={!ids.length} onclick={() => (p.welt = '*')}><Glyph value="globe" size={15} class="mr-1.5" />{t('All')}</button>
        {#each S.config.welten as w (w.id)}
          <button type="button" class={['toggle', { on: ids.includes(w.id) }]} aria-pressed={ids.includes(w.id)} onclick={() => toggle(w.id)}>
            <Glyph value={w.icon} size={15} class="mr-1.5" />{w.name}
            {#if info[w.id]}<span class="n">{fmt(info[w.id].songs)}</span>{/if}
          </button>
        {/each}
      </div>
      {#if !ids.length && (outOfAll(person).length || !person?.child)}
        <div class="hint">{t('“All” = the whole library without {worlds}.', { worlds: outOfAll(person).map((w) => w.name).join(', ') || t('separate worlds') })}</div>
      {/if}
    </Field>
    <label class="f">{t('Vibe – what plays?')}
      <Select options={stilOptions(counts, withEverything)} value={p.stil} onchange={(v) => set('stil', v)} />
    </label>
    {#if mix}
      {#if p.unheard}
        <div class="note">{t('Only songs this account has never played – what sounds like its taste comes much more often. New every week by default, at most one song per album.')}</div>
      {/if}
      {#if p.daytime === 'morning'}
        <div class="note">{t('Made for the mornings: starts calm and gets livelier, and songs that sound like what is played in the morning come more often. The length fits the usual morning round.')}</div>
      {/if}
      <div class="frow">{@render auswahl()}</div>
      <MixFields {p} onchange={() => {}} />
    {:else}
      <div class="frow">
        {@render auswahl()}
        <label class="f">{t('Skip recently played')}
          <Select options={[['', t('no')], ...skipDays.map((n) => [String(n), t('last {n} days', { n })])]} value={p.notPlayedDays || ''}
            onchange={(v) => set('notPlayedDays', v ? Number(v) : null)} />
        </label>
      </div>
    {/if}
  {/if}

  {#if !mix && special !== 'review'}
    <div class="frow">
      <label class="f">{t('Order')}
        {#if p.sortRaw}
          <Select options={[['', t('As taken over')], ...SORTS]} value={p.sort || ''} onchange={(v) => set('sort', v)} />
        {:else}
          <Select options={SORTS} value={p.sort || 'random'} onchange={(v) => set('sort', v === 'random' ? null : v)} />
        {/if}
      </label>
      <label class="f">{t('Max. songs')}
        <input class="input" type="number" min="10" max="5000" step="10" value={p.limit || ''} placeholder={S.config.settings.limit}
          onchange={(e) => set('limit', maxSongs(e.currentTarget))} />
      </label>
    </div>
    {#if prev?.res?.canGrow}
      <div>
        <Switch checked={p.weeklyNew !== false} onchange={(v) => { if (v) delete p.weeklyNew; else p.weeklyNew = false }}
          label={t('Add something new every week')} />
        <div class="hint mt-1.5">{t('Every week songs from a few albums of its bands join in that this account has never played, whatever their stars. Once played, a song leaves again.')}</div>
      </div>
    {/if}
  {/if}

  {#if !raw && findStil(p.stil)?.season && S.config.settings.seasonRest !== false}
    <Switch checked={!!p.yearRound} onchange={(v) => { if (v) p.yearRound = true; else delete p.yearRound }}
      label={t('All year in the music apps, not just in season')} />
  {/if}

  {#if !raw && special !== 'review' && special !== 'fav' && !p.album && !p.mixtape && !p.episodes}
    <details class="fold" open={examplesOpen}>
      <summary><Icon name="sparkles" size={18} />{t('Sounds like particular songs')}</summary>
      <div class="in">
        <Field label={t('Like these songs')}>
          <SongChips items={like} exclude={unlike.map((x) => x.id)} onchange={setExamples} />
          <div class="hint">{t('The mix takes the songs that sound most like these – the closest more often.')}</div>
        </Field>
        {#if like.length}
          <Field label={t('But not like these')}>
            <SongChips items={unlike} exclude={like.map((x) => x.id)} onchange={setExamples} />
            <div class="hint">{t('What sounds about as much like one of these as like the songs above stays out.')}</div>
          </Field>
        {/if}
      </div>
    </details>
  {/if}

  {#if !raw && special !== 'review'}
    <details class="fold" open={foldOpen}>
      <summary><Icon name="users" size={18} />{t('Add or remove individual bands')}</summary>
      <div class="in">
        <Field label={t('Also include')}><ArtistChips items={p.addArtists} onchange={() => {}} /></Field>
        <Field label={t('Never in this playlist')}><ArtistChips items={p.excludeArtists} onchange={() => {}} /></Field>
      </div>
    </details>
  {/if}
</div>
