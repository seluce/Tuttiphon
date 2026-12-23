<!--
  Statistics: what is really being played? "Overall" from Navidrome's play counters, "This week", "30 days"
  and "Year" as a recap from the counters saved every day. Top right: the person (if there are several) – administrators
  everyone, users their own and the family's.
-->
<script module>
  // The chosen person stays when switching between the periods
  let current = null
  let chosen = false   // chosen by hand – otherwise the page follows statsOwner()
</script>

<script>
  import { untrack } from 'svelte'
  import Icon from '../components/Icon.svelte'
  import Glyph from '../components/Glyph.svelte'
  import PageHead from '../components/PageHead.svelte'
  import Empty from '../components/Empty.svelte'
  import Loading from '../components/Loading.svelte'
  import { showChosen } from '../components/Seg.svelte'
  import Overall from './stats/Overall.svelte'
  import Rueckblick from './stats/Rueckblick.svelte'
  import { S, isAdmin, myPerson, familyPerson, statsOwner, findPerson } from '../lib/state.svelte.js'
  import { ownerOrder } from '../lib/playlist.js'
  import { api } from '../lib/api.js'
  import { passwordModal } from '../lib/account.js'
  import { t } from '../lib/i18n.svelte.js'

  let { kind: wanted = 'gesamt' } = $props()

  // [kind, text, short text for the phone]
  const year = $derived(S.now.getFullYear())
  const KINDS = $derived([['gesamt', t('Overall'), t('Overall')], ['woche', t('This week'), t('Week')], ['monat', t('30 days'), t('30 days')],
    ['jahr', t('Year {year}', { year }), String(year)]])
  const kind = $derived(KINDS.some(([k]) => k === wanted) ? wanted : 'gesamt')
  const admin = isAdmin()

  const choices = () => ownerOrder(admin ? S.config.personen : [myPerson(), familyPerson()].filter(Boolean))
  const persons = $derived(choices())
  if (!chosen || !current || !choices().some((p) => p.id === current)) {   // person may have been deleted or belong to someone else
    chosen = false
    current = statsOwner()?.id
  }
  let personId = $state(current)
  // the status (whose plays count, S.status.listener) may arrive after the page – until a person is chosen, follow it
  const auto = $derived(statsOwner()?.id)
  $effect(() => {
    const want = auto
    if (!chosen && want && want !== untrack(() => personId)) {
      current = personId = want
      load()
    }
  })
  const person = $derived(findPerson(personId))
  const pwOk = (p) => (S.status?.env?.users || []).find((u) => u.name.toLowerCase() === (p.user || '').toLowerCase())?.ok

  let result = $state(null)   // { d } | { error, code } | null (loading)
  let seq = 0
  async function load() {
    const mine = ++seq   // only show the answer for the most recently chosen person
    result = null
    if (!personId) return   // nobody yet – there is nothing to ask for
    try {
      const who = encodeURIComponent(personId)
      const d = await api(kind === 'gesamt' ? `/api/stats?person=${who}` : `/api/rueckblick?kind=${kind}&person=${who}`)
      if (mine === seq) result = { d }
    } catch (e) {
      if (mine === seq) result = { error: e.message, code: e.code }
    }
  }
  load()

  function choose(id) {
    current = personId = id
    chosen = true
    load()
  }
  async function enterPassword() {
    if (await passwordModal(person.user)) load()
  }
</script>

<div class="page">
  <PageHead title={admin ? t('Statistics') : t('My statistics')} sub={admin
    ? t('What really gets played in your home – from the plays your music apps report to Navidrome.')
    : t('What you really listen to – from the plays your music app reports to Navidrome.')}>
    {#snippet actions()}
      {#if persons.length > 1}
        <div class="seg" {@attach showChosen(personId)}>
          {#each persons as p (p.id)}
            <button class={{ on: personId === p.id }} aria-pressed={personId === p.id} onclick={() => choose(p.id)}>
              <Glyph value={p.icon} size={16} />{p.name}
              {#if admin && !pwOk(p)}<span class="inline-flex opacity-70" title={t('Password missing')}><Icon name="lock" size={13} /></span>{/if}
            </button>
          {/each}
        </div>
      {/if}
    {/snippet}
  </PageHead>

  <div class="seg -mt-2 mb-5" {@attach showChosen(kind)}>
    {#each KINDS as [k, label, short] (k)}
      <a class={{ on: k === kind }} aria-current={k === kind ? 'page' : undefined} href="#/statistik{k === 'gesamt' ? '' : '/' + k}"><span class="max-mobile:hidden">{label}</span><span class="hidden max-mobile:inline">{short}</span></a>
    {/each}
  </div>

  {#if !personId}
    {#if admin}
      <Empty icon="users" title={t('First a person')} text={t('There is no person yet. Add one first – every playlist and every profile belongs to a person.')}>
        <a class="btn primary" href="#/person/neu"><Icon name="plus" size={16} />{t('Add person')}</a><!-- i18n-ignore: route -->
      </Empty>
    {:else}
      <Empty icon="user" title={t('First a profile')} text={t('The welcome assistant briefly asks what you like to listen to. After that, suggestions and mixes fit you.')}>
        <a class="btn primary" href="#/willkommen"><Icon name="plus" size={16} />{t('Create profile')}</a>
      </Empty>
    {/if}
  {:else if !result}
    <Loading text={t('Counting your plays …')} />
  {:else if result.error}
    <Empty icon="lock" title={person?.name ? t('No statistics for {name}', { name: person.name }) : t('No statistics for this person')} text={result.error}>
      {#if result.code !== 'no-password'}
        <!-- e.g. Navidrome currently unreachable: no password button -->
      {:else if !admin && personId === myPerson()?.id}
        <a class="btn primary" href="#/einstellungen/konto"><Icon name="key" size={16} />{t('Turn on statistics')}</a>
      {:else if person?.user}
        <button class="btn primary" onclick={enterPassword}>{t('Enter password')}</button>
      {/if}
    </Empty>
  {:else if kind === 'gesamt'}
    <Overall d={result.d} {person} />
  {:else}
    <Rueckblick d={result.d} {kind} />
  {/if}
</div>
