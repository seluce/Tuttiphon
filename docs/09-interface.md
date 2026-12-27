# 9 · Interface and tests

This chapter explains how the interface is built, how it talks to the server and how to test it.
The quick reference (components with props, classes, commands) is in
[`frontend/README.md`](../frontend/README.md); this chapter is about how things fit together and how they flow.

## Technology

| | |
|---|---|
| Framework | Svelte 5 with runes (`$state`, `$derived`, `$effect`, `$props`, snippets) – without SvelteKit |
| Build | Vite 8, two entry points: `frontend/index.html` (app) and `frontend/login.html` (sign-in) |
| Styling | Tailwind 4 with custom tokens in `frontend/src/app.css`, Inter font (`@fontsource-variable/inter`) |
| Icons | Lucide (`@lucide/svelte`), three custom drawings in `lib/icons.js` |
| Tests | Playwright against a test server with a copy of the data |

`npm run build` writes to `web/`. Files under `web/assets/` carry a content hash in their name; the server delivers
them with `Cache-Control: immutable`, and `index.html` and `login.html` with `no-cache` (`app/web.py`, `_static()`). So
after a build everything is fresh right away, without the browser holding on to anything old. Text files go out
compressed with gzip: the first start after an update loads about a third (German: ~240 instead of ~730 KB). `web/` is generated and
not in Git; `tuttiphon.sh` builds it when needed, the Docker image in a separate build stage ([Operations](08-operations.md)).

Without a build, the server answers `/` with 503 and the message “the interface has not been built yet”.

## Folders

```
frontend/
  index.html, login.html      entry points; a small script applies the theme (light/dark) before the first paint
  public/                     copied to web/ unchanged: favicon.svg, manifest.webmanifest, sw.js, icons/
  src/
    main.js · App.svelte      app startup and frame (sidebar, header, router, overlays, tour)
    login.js · Login.svelte   sign-in page
    app.css                   design system
    shell/                    parts of the frame: Nav, Search, UserMenu, TaskBar (apply bar), AdminOnly
    lib/                      logic without its own UI (see below)
    components/               reusable components; components/sheets/ for side sheets
    pages/                    one file per page; larger pages have a subfolder (pages/settings/, pages/start/ …)
```

### `lib/` at a glance

| File | Contents |
|---|---|
| `api.js` | `api(path, { method, body })` – JSON, header `X-Tuttiphon`, 401 → sign-in page, errors as `Error` with the server's text |
| `state.svelte.js` | shared state `S`, saving/undo, loading, runs (see below) |
| `overlay.svelte.js` | side sheet, dialog, toast (`openSheet`, `modal`, `confirmDialog`, `toast`) |
| `router.svelte.js` | hash router: `route`, `go()`, `rerender()`, `params()`, `syncRoute()` |
| `icons.js` | icon names → Lucide; motifs for music worlds/vibes/people; `glyphName()` (`i:<name>` or an icon name → icon) |
| `playlist.js` | `plName()`, `plEmoji()`, `plDescribe()`, states `STATE` |
| `format.js` | numbers, times, `uid()`, `slug()`, `searchable()` (text as a search compares it), gradients for placeholders |
| `focus.js` | `keepFocus()` – Tab stays in what covers the page (side sheet, year story) |
| `theme.js` | theme light/dark/system (`localStorage` `tuttiphon-theme`) |
| `editor.js` | option lists and `openEditor()` (edit sheet of a playlist) |
| `artist.js` | `openArtist()` (band window), `startRadio()` |
| `player.svelte.js` | listening: state `player` (list, current track, time), `playList()`, `playTrack()`, `continueWith()`, `toggle()`, `next()`, `prev()`, `seek()`, `stop()` – see [Listening](#listening-and-the-song-window) |
| `song.js` | `openSong(track)` – song window, `keepExamples(like, {person, source, message})` – a weekly mix from examples, `startLike(song)` – one from this song |
| `soundmap.js` | helpers of the sound map: colors per music world `palette()`, `lightTheme()`, the grid `buckets()`/`nearest()` for finding a dot, `inside()` for the drawn line |
| `sound.svelte.js` | results of the AI sound analysis: `keyName()` (key in the page's language), the catalog of instruments and themes `loadCatalog()`/`soundCatalog()`/`instrumentLabel()`/`themeLabel()` (`GET /api/sound/catalog`, loaded once per language), `narrowsLibrary(sound)` (instruments or themes allow “All × Everything”) |
| `discover.js` | `accept()` – create a suggestion as a playlist |
| `takeover.js` | `openTakeover()` – take over a handmade playlist |
| `welten.js`, `richtungen.js` | `addWelt()`, `takeOut()`, `putIn()`; summary, groups and season helpers for vibes |
| `account.js` | `logout()`, `passwordModal()` |
| `history.js` | summary of a run, `openLog()` |
| `settings-info.js` | texts for home page sections and run steps |
| `tour.svelte.js` | tour and guides (state, tour steps per role, `startTour()`, `startGuide(id)`, `endTour()` – “seen” only for the tour, in the browser and on the server) |
| `guides.js` | “Show me” guides: `GUIDES` with three short steps, search words, role, condition `show(admin)` and `steps(ctx)`; `guidesFor(admin)`, `guideById()`, `guideSteps()` |

## Languages

The interface speaks English, German, French, Dutch, Spanish, Italian, Portuguese and Polish. English is in the code
and goes through `t()` from `lib/i18n.svelte.js`; the other languages come from dictionaries `{ 'English text':
'translation' }` in `src/locales/<lang>/*.js` (one file per area, the same names in every language). The language:
the choice on this device (Settings → General → Language, a list), otherwise the browser's, otherwise English. Every
dictionary is a separate file in the build and is only loaded for its language (`await import()` in
`i18n.svelte.js`). `api()` sends the language along as `X-Lang` (`lang()`). Counts follow the plural rules of the
language (`Intl.PluralRules`; Polish entries hold `{few, many}`) – details in `frontend/README.md`. The server language
(Settings → General, administrators) is the same list; a new installation takes it from the browser of the first
administrator (`POST /api/setup` with `X-Lang`).

**Switching without a reload.** The language is reactive state (`$state.raw`): `t()` and `tn()` in a template or a
`$derived` follow a switch at once; `lang()` and `locale()` are functions for the same reason. Texts outside the
template are `$derived` in components and `translated(() => …)` at module level (a Proxy that is rebuilt per
language). `setLanguage()` returns whether the language changed; Settings → General then calls `reloadTexts()`
(`lib/state.svelte.js`), which fetches status, playlists and (administrators, if loaded) the history again with the
new `X-Lang`. Pages fetch their own data in the new language the next time they load. `tools/i18n-check.mjs` reports a
`t()` that runs only once – at module level or while a component is set up – as `static`. Rules, fixed terms and
check tools (`tools/i18n-check.mjs`, `tools/compile-check.mjs`):
[`frontend/README.md`, “Texts and languages”](../frontend/README.md#texts-and-languages).

## Pages and routes

The router reads `location.hash`; `App.svelte` picks the page and rebuilds it for every new route
(`{#key}` over path, query and `route.key`). When the page changes, an open side sheet closes and the page scrolls to
the top; `go()` to the current route only rebuilds and keeps the position. Help and settings are the exception
(`SAME_PAGE`): the part after `#/hilfe/` or `#/einstellungen/` only picks the target on the same page – the page stays
and scrolls by itself.

**Loaded when opened.** Only the pages opened most often (`Start`, `Home`, `Playlists`, `Playlist`) are part of the app
file; all others are files of their own (`PAGES` in `App.svelte`, drawn through `components/Lazy.svelte`). Shortly after
the start they are loaded in the background (`preload()`, for users without the admin pages), so opening them later
needs no server. If a file cannot be loaded – usually Tuttiphon was updated while the page was open and the old files
are gone – `main.js` reloads the page once (`vite:preloadError`, at most once a minute, never for the background
loading); otherwise `Lazy` shows “This page could not be loaded” with “Reload”. A newer server version is also noticed
directly: `loadStatus()` compares the `version` of `/api/status` with the one at the start (every 30 s and whenever the
page becomes visible again) and `App.svelte` then offers “Reload” (`S.newVersion`).

**Back button.** Redirects replace the address instead of adding a history entry (`replace()` in
`lib/router.svelte.js`): unknown addresses → `#/`, the welcome and setup assistants at the start, users on
`#/person/neu` → `#/willkommen` – so “back” never leads into a redirect again. An open side sheet has a history entry
of its own (same address, `history.state.ntSheet`): the back button – on Android, in the browser – closes the sheet
instead of leaving the page. Closing it otherwise removes the entry again; going somewhere from the sheet (`go()` or a
link) replaces it, so “back” afterwards leads to the page before. The steps of the assistants have no history entries
(“back” leaves the assistant).

| Route | Page | Who |
|---|---|---|
| `#/` | `Start.svelte` (administrator) or `Home.svelte` (“For you”) | everyone |
| `#/willkommen` | `Welcome.svelte` – assistant that creates the person of an account without one | everyone with a Navidrome account; the local administrator (no Navidrome account) is sent on to `#/personen` |
| `#/einrichtung` | `Setup.svelte` – setup assistant, see [Setup assistant](#setup-assistant) | administrator |
| `#/playlists`, `#/playlist/<id>` | overview, detail page | everyone (users: their own + the family's) |
| `#/neu?person=…&welt=…&stil=…&type=…&step=…` (from the search also `mood=…`, `instr=…`, `theme=…`, `name=…`, `every=day\|week\|month`) | `Wizard.svelte` – see [Assistant](#assistant-new-playlist) | everyone |
| `#/entdecken` | suggestions, missing bands, music world × vibe table | everyone |
| `#/karte` | `SoundMap.svelte` – the sound map, linked from Discover (the navigation marks Discover) | everyone |
| `#/welten`, `#/welt/<id>` | music worlds (users: view, “Like”) | everyone |
| `#/richtungen` | vibes | administrator |
| `#/personen`, `#/person/<id>`, `#/person/neu` | people (with the family and its setup), profile, assistant for a new person | profile: own; rest: administrator |
| `#/profil` | “My profile”: straight to the own person (`myPerson()`), without one to `#/willkommen`; the local administrator → people | everyone |
| `#/statistik/<gesamt\|woche\|monat\|jahr>` | statistics and recap | everyone (users: their own person and the family) |
| `#/jahr[/<person>[/<year>]]` | the year as a story | everyone (users: their own person and the family) |
| `#/einstellungen`, `#/einstellungen/<section>` | `Settings.svelte` – fifteen sections in five groups (`allgemein`, `konto` · `benutzer`, `start`, `benachrichtigungen` · `navidrome`, `speicher` · `playlists`, `deezer`, `lyrics`, `opus`, `intel`, `bibliothek` · `ablaeufe`, `sicherung`); without a section the list on the phone, the first section on the computer – see [Settings](#settings) | everyone (users only `allgemein` and `konto`) |
| `#/verlauf` | history of all runs | administrator |
| `#/hilfe/<topic>` | help (one version per role), expands the topic and jumps to it | everyone |

Admin pages show users a friendly notice (`shell/AdminOnly.svelte`). That is only a convenience – the actual
boundary is drawn by the server, which doesn't send admin data to users in the first place
([Security](07-security.md)).

## App startup

`App.svelte`, function `init()`:

1. Apply the theme (`theme.js`).
2. Load `/api/me` and `/api/config`. If that fails, the page shows the error with “Try again” – “Server unreachable”
   when Tuttiphon cannot be reached at all; then it also tries again by itself every 10 s. Opened without a connection,
   the page is the last loaded interface: once Tuttiphon answers, `begin()` compares its script with the one the server
   delivers now and loads the page again if an update came in between.
3. Anyone signed in with a Navidrome account (users and administrators, not the local administrator) is sent to
   `#/willkommen` (`needsWelcome()`) while the account has no person (`!myPerson()`) – administrators only until they
   finished or left the assistant once (`S.me.welcomeSeen` from the server or `localStorage`
   `tuttiphon-welcome:<account>`). Users with a person also while it has no favorite worlds, no favorite bands and no
   playlists of its own and they haven't finished the assistant yet. Not if the route is already `#/willkommen` or
   `#/hilfe…`.
   Administrators go to `#/einrichtung` (`needsSetup()`) while `settings.setup.done` is `false` – a new
   installation that nobody has set up yet. Only once per browser session (`sessionStorage` `tuttiphon-setup`), not from
   `#/hilfe…`; never for users.
4. Load status and library; pages that can show little without the library (music world, assistant, person,
   vibes) wait for it. If the library or the playlist status (5.) cannot be loaded, `loadStatus()` asks for them again as soon
   as Navidrome answers.
5. Show the page, then load the playlist status, start polling for runs, refetch the status every 30 s. In a hidden
   tab both pause; when the page becomes visible again they continue at once (and a pending change is saved when it
   gets hidden).
6. Register the service worker (only over https or localhost), load the other pages in the background. The
   “Install as app” prompt (`S.installPrompt`) is kept from the very beginning (`listenInstall()` in `main.js`) – the
   browser may offer it before the app has started.
7. After 1.5 s start the tour – only for administrators and users with a profile, not on
   `#/willkommen` and `#/einrichtung` (the setup assistant starts it when it is done), and only if the account hasn't finished it yet (`S.me.tourSeen` from the server, otherwise
   `localStorage` `tuttiphon-tour:<account>`); see [Tour and welcome](#tour-and-welcome).

## State and saving

`lib/state.svelte.js` holds one state `S` for the whole app.

| Field | Source | Kind |
|---|---|---|
| `S.me` | `/api/me` | who is signed in, role, own person (`own`: its id or `null`) |
| `S.config` | `/api/config` | **deeply reactive** – pages change objects directly |
| `S.status`, `S.library`, `S.pl`, `S.history` | `/api/status`, `/api/library`, `/api/playlists`, `/api/history` | only ever replaced as a whole |
| `S.task`, `S.auto`, `S.running`, `S.logLines` | `/api/task` | current run, auto-apply, live log |
| `S.done`, `S.saved` | counters | go up after every finished run or every save |
| `S.now` | the clock of the device | replaced with every new hour (looked at with every poll and when the page is shown again) – date and greeting follow it |
| `S.offline`, `S.newVersion` | requests, `/api/status` | Tuttiphon cannot be reached (unsaved changes wait); the server runs a newer version (offer “Reload”) |

**Saving.** A page changes e.g. `p.name = 'Neu'` and calls `changed()`. After 450 ms without another change, `save()`
sends via `PUT /api/config/changes` what was changed – the difference to `base`, the configuration as last exchanged with the server
(`changesOf()` in `lib/sync.js`, [API](03-api.md#configuration)). Saves run one after another, never two at once; one
without an answer ends after 40 s (`SAVE_TIMEOUT`) and counts as “not reachable”, so it cannot hold up the later ones. When
the page is hidden, an open change is saved right away and arrives even if the page is closed (`keepalive`, up to 60 KB).
Afterwards the playlist status and the library are refetched after a short delay. If the server rejects it, a toast
appears, an open side sheet closes (it may still show what is discarded) and the page follows the server's configuration
(the last change is then discarded; what was changed meanwhile stays). If Tuttiphon cannot be reached (no answer at all or
one that breaks off, a `200` without JSON, or a reverse proxy answers 502–504 – `api()` marks such errors with `offline`),
the change stays: `S.offline` shows a notice at the top of the page, the status is asked again every 5 s, and as soon as
the server answers the changes are saved. Before that the page fetches the configuration to see whether the last save arrived
after all (`arrived()`) – otherwise something undone in the meantime would come back. If the server rejects what was
collected during such an outage, every change is sent on its own (`sendApart()`): only the rejected ones are discarded, and
the toast names them.
`api()` errors carry `status`; without an error text from the server they say “The server reported an error (status)”.
A 401 leads to the sign-in page with the address within the app (`/login.html#/…`), and after signing in back there.
The sign-in page (`Login.svelte`) asks `GET /api/login` first. In setup mode (`{"setup": true}`: a new installation on
the network without an administrator password, [Security](07-security.md#setup-mode)) it shows only the setup form:
“Setup code” (`XXXX-XXXX`) with “Where is the code?”: the log line “Setup code:” (Docker app of the NAS or
`docker logs tuttiphon`; opening the page writes it there again) and `setup-code.txt` in the folder `config`, “New administrator
password” and “Repeat password”, button “Set password and sign in” (`POST /api/setup`); it checks beforehand that the
code isn't empty, the password has at least 8 characters and both are the same; there is no switch to the normal
sign-in. If the password was set meanwhile (`409`: another tab, a lost answer), the form becomes the sign-in of the local
administrator. As long as Navidrome is not connected (`{"navidrome": false}`), it opens straight as the local administrator
with a hint and without the switch to the normal sign-in. In both cases the setup assistant takes over after signing
in. In the mode of the local administrator, “Forgot the password?” (a `<details>`) explains the reset: delete
`config/state/admin_password.json`, then reload the page – it then asks for a new password with a new setup code from
the container log; everything else stays. The help has the same answer in the
administrators' questions (`help/texts.js`).

**Undo.** Before a change `snapshot()`, afterwards `toast('…', { undo: true })`. The button restores the previous state,
closes open overlays (which would otherwise keep working on old objects) and saves; it says “Undone” only when the server took
that (`save()` returns whether it did), otherwise the notice about the failed save stays. There is one remembered state: with the
next change (`changed()`) a toast that still offers “Undo” goes – its button would take back the newer change too. The
toast disappears by itself (with a button after 6.5 s, otherwise after 2.6 s); errors stay until they are closed (×) and
are announced right away by screen readers (`role="alert"`). Swiped aside – with a finger on the phone, with the mouse on the
computer, from 60 px – it goes immediately (`ToastHost.svelte`); buttons in it stay tappable.

**Ranked lists** (`.arow` in `app.css`: band, bar, number – “Who’s in it?”, statistics, assistant): on the phone the
bar sits below the name so that the name stays readable; picture and number span both lines.

**Proxy trap.** Whatever you insert into `S.config` becomes a reactive proxy there; the original object is then no
longer reactive. So after `S.config.playlists.push(p)` continue with `S.config.playlists.at(-1)`. Likewise write
`obj.genres ??= []` as its own statement and pass `obj.genres` afterwards – the value of the expression
`obj.genres ??= []` is the raw array.

**What others change** – another device, another account, the server itself (`file`, `takeover`, `cover` of a playlist,
bands that the step “Understand music” assigns): `GET /api/task` names the revision of the configuration. If it is a new
one – or the page asked the server for something that changes it (`reloadConfig()`: language of the server, family, a playlist
taken over) –, `takeOver()` fetches the configuration and `mergeInto()` (`lib/sync.js`) merges it into the existing objects, field by
field: what was changed here and is not saved yet stays, everything else follows the server; lists of names take the changes of
both sides. The order of an object's fields is no change (`same()`). New items appear, deleted ones go – unless they were
changed here. `S.config` is never replaced, and the groups of the settings (`settings.lyrics` …) are merged field by field as
well, so open edit sheets and sections keep their references. The playlist editor works on a copy; saving it takes over what
others changed in that playlist since it was opened (`withOthers()`). The state remembered for “Undo” gets the same, so
undoing takes back only the own change. When a save or others changed which person belongs to which account, `GET /api/me`
is asked again: who is one's own person (`S.me.own`). `tests/js/` and `tests/e2e/together.spec.js` check it.

**A page's own data** (e.g. `/api/playlist`, `/api/home`, `/api/stats`) is loaded by the page itself and reloaded after
a run: `$effect(() => { S.done; untrack(load) })`. The home pages also load again on a new day (`S.now`): the installed
app often stays open overnight.

## Runs and auto-apply in the interface

`pollTask()` polls `/api/task?since=<n>` – every second while a run is in progress or an auto-apply is due within 15 s,
otherwise every 4 s. New log lines go to `S.logLines` (at most 5,000), which starts over after a restart of Tuttiphon
(`logId`). When a run ends, the app first takes over the server's changes (`takeOver()`), then saves its own pending
changes, reloads status, library, playlists and (administrator) the history, and increments `S.done`; polling does not wait
for these reloads. The same happens for a run the page did not see – it ended while the page was hidden or between two polls
(another `startedAt`) –, but without a message. The message at the end says how it went (`sayResult()`, from the `results` of
the steps): “done ✓” or “now in Navidrome ✓” only when it worked; if applying failed, once that Tuttiphon tries again by
itself – not after every further try, but after every one started by hand, and only if one follows (`again`); otherwise
administrators read that not everything worked, users that their changes are not in Navidrome yet. That notice goes by itself
as soon as a run has brought the changes, also one the page did not see or one with more steps (`clearMissing()`): none of
one's own playlists waits any more and no further try is planned. The next failure is then told again. If only some
playlists could not be written, users read that about their own. Users read “now in Navidrome ✓” only after a change on
this page (or after reading that it is missing), and only when none of their playlists still waits: a change made during
the run comes with the next one. After a restart in the middle of a run there is no message.

`shell/TaskBar.svelte` shows a small indicator at the top of the header while something is running, and a floating bar
at the bottom (notice bar). Users only see apply runs (all steps are `playlists` or `scan`, `isApplyRun()`),
no analysis or maintenance runs. With auto-apply on (`settings.autoApply`, the default) applying gets no bar – no
countdown, not the short apply run itself; the change was confirmed already, it reaches Navidrome seconds later by
itself; only the indicator in the header shows it while it runs. The number of changes not yet in Navidrome on
“Playlists” in the navigation (`Nav.svelte`, `pendingCount()`) appears only with auto-apply off. The bar of a running task can be put away – with ✕ or swiped aside (it follows the
finger; 90 px to the side or 40 px down) – until that run ends (`startedAt` of `GET /api/task`: a later run brings it
back, even if the interface never saw a moment without a run); the indicator in the header stays and takes the
keyboard focus. The bar shows the first thing that applies:

| State | Bar |
|---|---|
| a (visible) run is in progress | “<name> …” – for administrators the part at work below it (“Sound analysis · 24 %”, `progress` of `GET /api/task`) and “Progress” |
| auto-apply off, playlists pending | “N change(s) not yet in Navidrome” with “Apply” (`applyNow()`) |

**Progress** (`shell/RunProgress.svelte`, a sheet; also the indicator in the header for administrators): “Step n of m”
with the time since the start and a bar over the whole run (finished steps plus the share of the part at work), then
every step of the run with its state (✓, warning, error, at work, number for the ones still open) and the duration of
the finished ones. After the end it reads “Done”, “<name>: error” or “<name>: canceled” – then the bar stays at the share
that was finished. The step at work shows its part with `components/RunPart.svelte`: name, percent, a bar (without a
total it only moves), “1,234 of 5,000 songs”, “about 1 h 10 min left” and “until 05:00 at the latest” (durations
via `Intl.NumberFormat` units in the interface language). Below: “Stop” (`POST /api/task/cancel`) and the live log,
folded. The same part shows under the running step in “What happens?” on the home page (`StartHero`).

`applyNow()` first saves open changes and then calls `POST /api/apply/now` – if an analysis or similar is running,
the server pauses it briefly for this ([Maintenance](05-maintenance.md#short-pause-for-an-apply-pause_for)). On the
computer the bar is a pill centered above the content; on the phone (up to 900 px) it spans the full width (12 px margin),
sits above the bottom navigation, the text wraps to at most two lines, and in the playlist assistant
(`.wiz-foot`) it is hidden. What happens on the server is described in [Playlists](04-playlists.md) and
[Maintenance](05-maintenance.md).

## Overlays

`lib/overlay.svelte.js` manages one side sheet, one dialog and one toast; they are drawn by
`SheetHost`, `ModalHost` and `ToastHost` in `App.svelte`. The content is either a snippet (defined in the calling
component with `{#snippet}` and used as a value in the script) or a component with props:

```js
openSheet({ title: name, component: ArtistSheet, props: { name } })
const ok = await confirmDialog(t('Delete playlist?'), t('It disappears from Navidrome.'), t('Delete'), true)
const picked = await modal({ title: t('Take over “{name}”', { name }), component: TakeoverChoice, props: { info, choice },
  buttons: [{ label: t('Cancel'), value: 'cancel' }, { label: t('Apply'), value: 'ok', primary: true }] })
```

While a side sheet is open, the page behind it does not scroll (`html.sheet-open`), Tab stays inside the sheet, the
sidebar and the page are `inert`, and the back button closes the sheet ([Pages and routes](#pages-and-routes)). When it
closes, the focus returns to what opened it (`giveBack()`) – also when another sheet replaced it in between. The same after
a dialog – one opened from the “…” menu gives it back to “…” – and after a guide that ends where it started. Esc in a band
or song search closes its list first, only then the sheet (a handled Esc is `defaultPrevented`).
The dialog uses `<dialog>` with `showModal()`: Enter triggers the default button, Esc closes it, and so does the back
button (as “Cancel”) when it leads to another page or closes the sheet below. Dangerous buttons are
never the default. Values from a dialog are kept in `$state` of the content component or in an object passed in – not
in the DOM.

## Attachments

Whatever has to touch an element directly is a Svelte 5 attachment (`{@attach fn}`, no `use:` actions): the function
gets the element when it is mounted, runs again when state it reads changes, and a function it returns cleans up.

| Where | Attachment | Does |
|---|---|---|
| `components/SheetHost.svelte` | `focusPanel` | a new side sheet gets the focus itself – not its first field, otherwise the keyboard pops up on the phone |
| `components/ModalHost.svelte` | `show` | opens the `<dialog>` with `showModal()` |
| `pages/start/LiveLog.svelte` | `follow` | the live log scrolls to the end whenever lines arrive (it reads `lines`) – unless it was scrolled up to read |
| `components/sheets/SongSheet.svelte` | `follow` | synced lyrics: keeps the current line in the upper third of the box while the song plays |
| `pages/welten/WeltEdit.svelte` | `focusSearch` | “Add band” puts the cursor into the band search |
| `components/Seg.svelte` | `showChosen(value)` (exported) | a row that scrolls sideways brings the chosen option (`.on`) into view – only sideways, the page never moves. Used by every `Seg`, the step bars of the assistants (`Wizard`, `NewPerson`, `Setup`) and the person and period rows of the statistics |

## Pages for everyone: For you, Discover, search, music world, profile

### “For you” and the home page

Both home pages start with a **compact header** (`.hero.grad.compact` from `app.css`: less padding,
smaller heading, even smaller on the phone) – the space belongs to the mixes and suggestions. The administrators'
home page (`pages/Start.svelte`, header `pages/start/StartHero.svelte` with “Update everything”) orders its
sections by `settings.start.sections` ([Data model](02-data-model.md#home-page)).

“For you” (`pages/Home.svelte`, users) has a fixed order:

| Section | Contents |
|---|---|
| Header | date, greeting with first name, number of own playlists and mixes, songs in the library; “New playlist”, “Discover”. Without own playlists, a sentence about what will appear here |
| The year | in December and January: the year story card (`YearCard`) right below the header – only with plays this year |
| Next steps | only if there are any: entries from `GET /api/inbox` (profile, preferences – only as long as Tuttiphon doesn't already know the taste from listening, `taste.profile()` with `enough` –, first playlist, password); “hide” adds them to `ignored`. Without an own playlist, “Your first playlist” is left out – “Let’s go” covers that |
| Let’s go | only without an own playlist, instead of “Your mixes” and “Your own playlists”: a sentence about mixes and up to three mix suggestions to tap – no buttons of its own, “New playlist” and “Discover” are in the header |
| Your mixes | as soon as there are own playlists: the active mixes of your own person only – not the family's, those are under “Family playlists” (`TodayRow`); without a mix, a row with mix suggestions and “Create your own mix” |
| Discovered for you | the 3 best suggestions for your own person (the rest under “See all →”) (`GET /api/suggestions`, without hidden and shared ones) as `pages/home/IdeaCard.svelte`; without suggestions the section is left out |
| Your week | recap of the week for the own person (`GET /api/rueckblick`). Left out without an own person and without a password as long as “Next steps” shows “Turn on statistics & stars”; otherwise “Turn on stats” there |
| Your playlists | the active playlists of your own person – only if there are any |
| Family playlists | the family's active playlists – only if there are any: “For the whole family – everyone hears them in their music app”, and either “you can change them here too” (`canEdit()`) or “With “Copy for me” you get your own version” (`settings.familyEdit: "admins"`) |
| New in your library | new albums (`GET /api/home`); albums by favorite bands from the last 45 days first, with the “Favorite band” badge (`AlbumCard`, field `fav`) – the same on the administrators' home page |
| How it works | tip cards, only as long as there is no own playlist – your taste, your music app, and “Who sees what”: your playlists are just for you, the family playlists are for everyone |

The mix suggestions in “Let’s go” and “Your mixes” (`mixIdeas`, up to three, for your own person) leave out the ones
“Discovered for you” already shows as a card – no suggestion appears twice. Links to whole lists read “See all →” (“Discovered for you” →
`#/entdecken`, “Your playlists” → `#/playlists`).

**The administrators' home page** (`Start.svelte`): “Today for you” shows the mixes (`TodayRow`); without a mix, one
card with a sentence about mixes and a single row of up to three mix suggestions as chips plus “Create a mix”
(`#/neu?type=mix`) – more suggestions are under Discover. “See all →” leads to the playlists (“Today for you”,
“All playlists”) and to the history; “Full recap →” to the week – that of `statsOwner()` (your own person,
otherwise the person who listens the most, `S.status.listener` – the week is loaded again once the status arrives –,
otherwise the family, otherwise the first; the year card the same). A failed reload leaves what is there on both home pages
(`weekAfterError()` for the week), and they load again as soon as Tuttiphon is back. “To review” (`TodoList`) lists the notes from
`GET /api/inbox` with their actions; “Assign music world …” (`do: "artist"`) opens the band window, where the world is
chosen, and asks for the list again once the window closes. An offer (`offer|…`) with “Turn on” (`do: "switchOn"`)
sets the named setting – only `backup.enabled` and `watch.enabled` (`SWITCH_ON`, as on the server) – and saves with
“Undo”. The card **Deezer rating** (`pages/start/DeezerCard.svelte`,
section `karten` next to `LibraryCard`) shows rated / not found / waiting and offers “Rate new songs”, “Retry songs
not found” and “Check everything again” (or “Continue full check · done/total”). It has no switch for stars given by
hand – that is under [Settings → Deezer stars](#settings--deezer-stars). “Rate new songs” is left out while “To review” is on the page
and already offers “Rate now” for the new songs (note `deezer-…`); it is only highlighted (`primary`) while songs are
waiting. Once Deezer [has closed its interface](05-maintenance.md#when-deezer-closes-its-interface)
(`S.status.deezer.closed`), the card says since when and what happens to the stars (`components/DeezerClosed.svelte`), and
“Check everything again” is left out.

The suggestions of both home pages and of Discover are one list (`cache.sg` in `pages/start/cache.svelte.js`): the last one
shows at once, `loadSuggestions()` saves open changes and asks again. Only the newest answer counts, and what was accepted
while the server was still computing (`dropSuggestion()`) does not come back with it.

### Discover

`pages/Discover.svelte` (`#/entdecken`): ready-made suggestions per person, new music worlds, “You might also like –
not in your library yet” (administrators: “You might still be missing”, `discover/Missing.svelte` – each band links to
its page at ListenBrainz, `bandPage()` in `lib/artist.js`: by its MusicBrainz ID, otherwise a search for the name; with
ListenBrainz and Deezer turned off and without a Last.fm key, `sources: false`, a note instead; if it cannot be loaded, the
error with “Try again”) and, folded, the
table of all music world × vibe combinations (`discover/Matrix.svelte`, computed only when first unfolded; a tap on a
cell opens the editor for a new playlist of `defaultOwner()` – a user without a person of their own goes to the
welcome assistant instead).

**Person filter** (administrators, as soon as there is more than one person): a row All | you | the family | the
other people (`ownerOrder()` in `lib/playlist.js`). It starts on `defaultOwner()` – your own person, otherwise the
family, otherwise the first – and is kept when coming back to the page (until the app is reloaded); suggestions for
the season and new music worlds count as the family's, without a family as `defaultOwner()`'s.

**Order and collapsing.** The suggestions for your own person come first (“For you”), then “Right for the season”,
then the family (“For the family”), the other people (administrators: “For {name}”) and “New music worlds
discovered”. Users see their own person and the family – the family only as far as they may create its playlists
(`settings.familyEdit`, the server filters). Each area collapses and expands via its heading, showing the
number of suggestions when collapsed; the device remembers this (`localStorage` `tuttiphon-discover-folded`).
Within a person's area the **core set** (`core: true`, [04](04-playlists.md#suggestions)) comes first; the other
ideas wait behind “n more ideas” (until the page is left). An album of the week reads “one whole album a week, from
n never played” on its card and, on the playlist page, “One whole album, in album order – next Monday there is a new
one …”; the editor shows a note instead of the mix settings. A mixtape of the week (`mixtape`) the same way: “12 songs a
week, around one of n liked songs” on its card, “This week’s mixtape” on the playlist page (songs and bands in the
header, the seed song in the summary). “Next episode” (`episodes`) the same way: its card reads
“the next episode of n series, new every day”, the playlist page “Today’s episodes” (series and tracks in the header,
no “Reshuffle” – the list stays the same for the day), the editor a note.

**Hidden suggestions.** ✕ (“Not interested”, at the top right of every card – on a new music world on its picture)
hides a suggestion for half a year. Below the suggestions it says
how many are hidden, with “Show again now”; if nothing is left, the empty page offers “Show N hidden
again” (`lib/discover.js`: `hiddenCount()`, `showHidden()` – deleted music worlds stay hidden).

Suggestion cards (`IdeaCard`, in Discover `pages/discover/SuggestionCard.svelte`) show the suggestions' `because`
field as a small label with a sparkle icon, e.g. “Played often”, “From listening” or “Played often: Band A, Band B”
([Playlists](04-playlists.md#suggestions)). Below the reason `IdeaCard` shows how often a mix is new and its size
(“new every week, 30 songs”; the mixtape of the week: 12 songs); the album of the week and the next episode, which
have no size of their own, read as on their Discover card (“one whole album a week, from n never played”, “the next
episode of n series, new every day”).

### Sound map

`pages/SoundMap.svelte` (`#/karte`, the button “Sound map” in the header of Discover) shows every song with a sound
vector as a dot – what sounds alike lies close together ([Intelligence](06-intelligence.md#sound-map-appsoundmappy)),
the color is its music world (`palette()` in `lib/soundmap.js`, golden-angle hues, lighter in the dark theme; a
legend below the map, “No music world” gray). `GET /api/soundmap` delivers columns (id, x, y, band, title, world); the
page keeps the last map until it is left and loaded again (module cache), and while the first map is being drawn it
asks again every 5 s. Without analyzed songs or with too few: a notice instead of the map.

`pages/soundmap/MapView.svelte` draws on a canvas (`devicePixelRatio`, `ResizeObserver`; squares when zoomed out, round
dots when zoomed in; dots grouped by color): move by dragging, zoom with the wheel, two fingers or the buttons (+, −,
whole map – that fits the box to the dots). A tap without moving (less than 6 px) opens the song window of the nearest
dot within 10 px (mouse) or 18 px (touch) – `nearest()` over a 128 × 128 grid; the mouse shows title and band. Which dots
are bright, the others faint: the marked area, otherwise the search, otherwise “What I listen to”.

- **Search** (in the page, over the map's bands and titles): a band lights up its songs and zooms onto them, a song
  zooms onto it with a ring; a chip names it (a tap on a song's name opens it), × clears it.
- **What I listen to** (only with a person of your own): `GET /api/soundmap/heard`, kept for 5 minutes – the songs your
  person has played light up, with their number. If the plays cannot be read, a notice says why and the next tap asks again.
- **Mark an area**: the drawn line marks the songs inside it (`inside()`, map units – the line stays when zooming);
  a bar names songs, bands and the biggest bands, “Keep as mix” sends them to `POST /api/soundmap/area` and keeps the
  examples it returns with `keepExamples()` (`examples.area` = the biggest bands, they name it; `source: "karte"`, a
  weekly mix of 50 songs, 3 per band, for `defaultOwner()`, with “Undo”), “Discard” removes the line. The editor
  drops `area` as soon as the songs of a mix from examples change.

### Search

`shell/Search.svelte` in the header (the `/` key jumps into it, arrow keys, Enter, Esc). The interface searches
bands, playlists, music worlds and people (administrators all, users their own) itself – like every search of the interface
without looking at capitals, accents and typographic signs (`searchable()`); from 2 characters on it additionally asks `GET /api/search`
250 ms after the last keystroke. An entry chosen with the arrow keys stays chosen when these results arrive; if the request
fails, only what the interface finds itself is listed. Groups in this order:

| Group | Source | Tap |
|---|---|---|
| Create as mix | `combos` ([combined search](04-playlists.md#combined-search)), subtitle “Mix · N matching songs, new every week” | `openCombo()`: the assistant's last step with the preview (`#/neu?type=mix&step=3&name=<title>` plus `person`, `welt`, `stil`, `mood`, `instr`, `theme`) – nothing is created until “Create playlist”; users without an own person go to `#/willkommen` first |
| Bands | `S.library.artists`, up to 6 | band window |
| Playlists | `S.config.playlists` without the trash, up to 5 | playlist page |
| Music worlds | up to 4 | music world page |
| People | administrators: all people, users: their own person; up to 3 | profile |
| Mood | `moods` – also the listening vibes “In the background” / “For listening closely” for words such as „Hintergrundmusik“ or „zum Zuhören“ | assistant with the matching sound vibe as a mix (`#/neu?stil=…&type=mix&step=1`), without a vibe `#/neu` |
| Instruments | `instruments` (AI, from 3 characters): label with a capital first letter, “N songs · create as mix”, piano icon | `openCombo()` with the instrument as the playlist's own sound filter (`instr=<ids>`, name = the label) – a mix of the whole library |
| Themes | `themes` (AI, from 3 characters; none when a music world's name contains the input): label with a capital first letter – or the name of the vibe that stands for the theme (`stilName`, „Weihnachten“) –, “N songs · create as mix”, an icon per theme (Christmas tree, record, crown, moon, heart, flower, microphone, palm, rocket) | with `stil`: the assistant with that vibe as a mix (`#/neu?stil=…&type=mix&step=1`), otherwise `openCombo()` with the theme as the playlist's own sound filter (`theme=<ids>`) – a mix of the whole library |
| Sounds like | `styles` (AI music styles) | band window of the first band |
| Songs | `songs` | song window |
| In the lyrics | `lyrics`: title, band and the matching line in quotation marks | song window |

Without a hit the list says “Nothing found – try a band, a song or a mood like “calm”.”

### Listening and the song window

Songs can be played wherever they appear as a list: the sample or a mix's selection on the
playlist page, the preview in the assistant, “Popular songs” in the band window and “More like this” in the song
window. The component for this is `components/TrackList.svelte` (`tracks`, `from` = name of the list, `fold`, `compact`):

- **Tapping** a row plays the song and then the rest of the list; the current one is highlighted (title in
  accent color, wave icon instead of the number, on the phone on the cover). The band name opens the band window,
  “…” the song window.
- `fold`: on the phone only this many rows at first, then “Show all N” (playlist page: 10). `compact`: only cover,
  title/band, length – for the window and the assistant.
- On the playlist page, “Play” in the header of the sample plays the whole list; while it plays, it becomes “Pause”. If its
  first song is playing already, that goes on and the others follow (`continueWith()`) – the same with “Play” of a sound
  journey.

`components/MiniPlayer.svelte` (in `App.svelte`) appears as soon as something plays: on the computer as a bar at the
bottom next to the sidebar (title, previous, pause/resume, next, position for seeking, close), on the phone as a card
above the navigation (without “Previous song” and times, the position as a thin line). Tapping the title or cover
opens the song window. It sets `--player` to its height (`--player-h`: 72 px, 64 px on the phone) so that the apply bar,
toasts, the end of the page and the assistant's footer stay above it. On the phone they all also stay above the
navigation: `shell/Nav.svelte` measures its bar (labels on two lines, the safe area included) and sets `--nav-h`. `lib/player.svelte.js` plays `/api/stream` with a
single `Audio` element – as the original file, in browsers without Opus (`canPlayType`) as MP3 – and reports title,
band and cover to the Media Session (lock screen and headphone buttons on the phone). After an error – the connection was
gone – “Play” loads the song again and goes on where it stopped.

The **song window** (`components/sheets/SongSheet.svelte`, `openSong(track)`) shows the row from the list right away
and loads the rest from `GET /api/song`: cover, title, band (opens the band window), album, year, length; “Play”
or “Pause”; “More like this” (`GET /api/song/more`) – similar songs play after this one (`continueWith()`), the list
is shown in the window, “Keep as mix” creates a mix that sounds like this song (`startLike()` → `keepExamples()` in
`lib/song.js`: `examples.like` = this song, “All × Everything”, weekly, 50 songs, 3 per band; for `defaultOwner()`, or opens the
existing one with only this song; without anyone to create it for, users go to the welcome assistant and an
administrator – when there is no person at all – to “Add person”, `#/person/neu`); “Sound journey” opens a song search
(`components/SongPicker.svelte`, the songs of `/api/search`, never the song itself) – the song picked is the destination,
`GET /api/song/journey` brings the 25 songs from this song to it, each a little more like the destination, as a list to
listen to with “Play” and – for whoever may create playlists for `defaultOwner()` – “Keep as playlist” (`POST
/api/song/journey/keep`, a fixed playlist in Navidrome; the same message as when keeping a recap); tempo with its source (`bpmSource`: “96 BPM · AI” or
“· measured”, the tooltip says more), key with its Camelot code (`keyName()`: “A minor · 8A”, German “a-Moll · 8A”; with
a `keyStrength` below 0.5 – mixes ignore such keys – “· uncertain”), moods, genres and, in a line of their own,
“Instruments: …” and “Themes: …” with the labels from the server – each only if the song has it;
“Appears in” with links to the playlists; the lyrics, shortened from 15 lines on with “show the whole text”. If they
have timestamps (`synced`), they follow along while this song plays: the current line is bold, sung lines are gray,
the box scrolls along; tapping a line jumps there (`playAt()` – if the song isn't playing yet, it starts at
that point). Songs that
kid-safe mode hides don't open ([API](03-api.md#songs--listening-in)).

The **band window** (`components/sheets/ArtistSheet.svelte`, `openArtist(name)`) shows, after “Similar bands in your
library” (band knowledge), “Sounds like these bands”: `soundsLike` from `GET /api/artist` (AI sound vectors) as round pictures
that open that band's window – without the bands already listed above; missing without sound vectors. Then “Similar
bands you are still missing” – links to the bands' pages at ListenBrainz (`bandPage()`).

### Music world for users

`pages/Welt.svelte` shows administrators `pages/welten/WeltEdit.svelte`, everyone else
`pages/welten/WeltView.svelte`. It loads its data again after every save. If that fails, the loaded page stays – the same on
the playlist page – and a message says why. While Tuttiphon cannot be reached, both load again by themselves as soon as it is
back. Only a page that could not be loaded at all shows the error with “Try again”. The cards of the settings keep what they show
in the same way. The view for users:

- **“Daily Mix”** in the header: creates a mix of this world for your own person (`myPerson()`) –
  `{welt, stil: "*", type: "mix", mix: {size: 50, perArtist: 3, every: "day"}, source: "welt"}`, with
  “Undo” – and opens it. If this person already has a mix from this world (no radio, not in the
  trash), the button is called “Your mix” and opens that one. Without a person of your own, this button and “Like”
  lead to the welcome assistant.
- **“Your favorites here”**: only if `forMe` from `GET /api/welt` contains bands – the world's share of your own
  listening (“N% of what you listen to …”, at least 1%) and up to 8 most-played bands of the world; tapping opens the
  band window. After that come all bands of the world.

### Music worlds sorted by listening

`lib/taste.svelte.js` loads `GET /api/taste?me=1` once per session. The music worlds page and the “New
playlist” assistant show the worlds in this order (`byRelevance()`): favorite worlds of your own person, then by
share of own listening, otherwise as saved; the welcome assistant by listening. For users, worlds from 5% carry
“you listen to it often”; for administrators, worlds created by Tuttiphon carry “created by Tuttiphon”. On the
phone the overview is a list: each world a row with a small collage (96 px, without its overlay), name, bands · songs
and the pills; the band names are left out. Deleting a world first says how many playlists move to the trash: those that
play no other one, paused ones too (`onlyInWelt()`); the others go on with the rest of their worlds (`dropWelt()`, for a
deleted vibe `dropStil()`). In the trash a playlist gets the first vibe (or music world) only where “All × Everything” is
not allowed for it (`everythingOk()`) – a mix by taste or “Good morning” stays what it is. Deleting or
unlinking a world with a scene adds `scene|<id>` to `dismissed` (`forgetScene()` in `WeltEdit`). Under
Settings → Intelligence, “Create music worlds automatically” switches `settings.welten.auto`.

**Bands in and out** (× and “Taken out” in `WeltEdit`, the music worlds in the band window): `takeOut()` removes a band from
`artists` and adds it to `excludedArtists` only if the scene would bring it in again (`inScene` from the server) – a band
in that list is no longer suggested for any world. `putIn()` leaves a band to the scene or, if the scene does not bring it
or someone picks it as a new one (“Add band”, “Might fit too”), adds it to `artists` – once, also after a double tap.

**Rebuild** (`WeltEdit`, only for worlds with a scene that were changed by hand or are named differently than in the
catalog): `GET /api/welt/neu` delivers the preview – bands before and after, what drops out and what is added, playlists
without their own name that will be named differently afterwards. Once confirmed, the interface empties `artists`,
`excludedArtists`, `albums` and `genres`, sets `autoScene` and takes over the scene's name and icon – with “Undo”.
Filters (excluded titles and albums, stars, minimum length, own world) stay, as does the ID, so that playlists and
favorite worlds stay attached. Bands that became free are checked for a new world by the warm-up right after saving
(`web._sync_welten()` also watches the bands of each world).

### People and the family (administrators)

One person per Navidrome account; the family is an optional person with an account of its own
([Data model](02-data-model.md#personen)). `pages/Personen.svelte` (`#/personen`):

- **The family card first** – `familyPerson()` with the pill “Family”, its account and “for everyone”. Without a family
  a dashed card **“Set up the family”** explains that Tuttiphon creates a Navidrome account for the family or takes
  one that already exists, that its playlists are for everyone and that shared devices (car, kitchen tablet) can play
  them in their music app.
- Then **one card per person** (account, number of active playlists, password stored or missing, favorite worlds) and
  the dashed card “Add person”.

**Set up the family** (`pages/personen/FamilySetup.svelte`, a sheet): name (prefilled with the translated “Family”)
and account name (follows the name – letters without accents, digits, `.`, `_`, `-` – until it is edited). Has
Navidrome free accounts (`GET /api/accounts` without a person or the family, no administrator in Navidrome or
Tuttiphon, not the own one), a segmented control offers **“New account”** / **“Existing account”**; one whose name
or full name looks like a family account (“famil…”, “famig…”, “gezin”, “rodzin…”) and that nobody signs in to
Tuttiphon with (`lastLogin`) chooses “Existing account” with it right away. There: a select of the free accounts, a
note for an account somebody signs in to Tuttiphon with (“Someone already signs in to Tuttiphon with “…” – as the
family’s account, that no longer works.”), the password (or “✓ A password is already stored for this account.” –
`passwordStored`, e.g. from an earlier family; the field appears if it does not work) and the hint that Tuttiphon
checks and stores it and the account stays as it is. “Set up the family” saves open changes first, then
`POST /api/family` with `{name, account}` (or `{name, account, existing: true, password}`); errors from the server
(name taken in Navidrome or by a person, a wrong password …) appear in the sheet. After that the sheet shows the
password of a new account **once** with “Copy” – for shared devices; nobody signs in to Tuttiphon with
it – and reloads the configuration, the status and the account list.

**Add person** (`pages/personen/NewPerson.svelte`, `#/person/neu`): Who? (name, icon, color) → Navidrome (only accounts
without a person – never the family's; “Every Navidrome account already has a person.” otherwise, with a link to
Navidrome; optional password with “Test”; name prefix) → favorite worlds → vibes → matching playlists. The prefix follows
the name (`prefixOf()`, cut to the 40 characters a prefix may have) until someone types one; an emptied field means none.
If the server refuses the person, the assistant stays on its step. Users on `#/person/neu` go to the welcome assistant
instead.

### Profile

`pages/personen/Profile.svelte` (`#/person/<id>`, for users also `#/profil`), from top to bottom:

1. **Header**: picture, name (eyebrow “My profile”, “Family” or “Person”), Navidrome account, who gets the playlists
   (“Playlists only for you”, for others “Playlists private”, for the family “Playlists for everyone”), the pill “Child
   profile”, for the own profile “Statistics on” or “Turn on statistics” (→ Settings → My account), for others
   “Password stored” or “Password missing – enter it”; “New playlist” and “Suggestions”.
2. **From your listening** (`TasteCard`, see below).
3. **What you like to hear** (in the administrator's view of a person: “Preferences”): favorite music worlds as compact toggles like the vibes
   (`LikedWelten` with `compact`), favorite vibes (`StilToggles`), favorite bands (`ArtistChips`); while the plugin
   is in use (`status.plugin`) also “New songs in the queue” (`Seg`: Never / Now and
   then / Often = `newEvery` 0 / 5 / 3, missing counts as 5).
4. **Dislikes**: bands and “Genre contains”.
5. **Kid-safe mode** and **To your phone** side by side (see below).
6. **Profile** (prefix for playlist names; administrators: “Navidrome user” – only accounts without a person plus the
   current one –, for the family its account with a hint instead (for everyone, shared devices, nobody signs in to
   Tuttiphon with it); “Delete person” / “Delete family”: the confirmation says how many playlists are deleted too –
   for the family also that its Navidrome account stays and can be removed in Navidrome –; the playlists go, members
   of “What everyone likes” lose the person, a list in `deezer.users` loses the account (`dropStars()`), “Undo” in the
   toast) next to the folded **Appearance** (name, icon, color
   – rarely changed).
7. The person's playlists.

### Profile: “From your listening”

`components/TasteCard.svelte` is in the profile (`pages/personen/Profile.svelte`) of every person and loads `GET /api/taste?person=…` (prop `me`: `?me=1`). With enough listening: music worlds with bars and
share – per world “+ Remember” (as a favorite world; afterwards “✓ Favorite world”) –, the most-played bands as chips
(“+” adds one as a favorite band, tapping the name opens the band window), moods and styles. “Add all” next to the
heading (on the phone below the text) adds worlds from 8% and the five most-played bands to `likes`; it is only shown
while something of that is still missing. For the own person addressed as “you” (“From your listening”), for others
“From <name>’s listening”. With a [sound taste](06-intelligence.md#sound-taste-appsoundtastepy) (`sound: true`) the
explanation below the heading ends with “Also learns from the sound of what you play.” (others: “… of what <name>
plays.”). With too little listening a hint; without a stored password a hint as well (own profile:
“Turn on →” to Settings → My account); with `me` and no account (`hasAccount: false`, the local administrator)
nothing.

Below it, for every person except the family, the card **“Not part of your taste”**
(`pages/personen/TasteExclude.svelte`, others: “Not part of <name>’s taste”): toggles for the separate music worlds
(children's music, audio plays …) and the ones already excluded, plus “Leave out another music world” (a list of the
others; a world picked there stays visible after switching it off, until the page is left). It changes
`person.tasteExclude` directly ([Intelligence](06-intelligence.md#taste-per-person)). Not on a child profile.

### Profile: kid-safe mode and “To your phone”

Under “Dislikes” there are two cards: **Kid-safe mode** turns on `person.clean` (“Leave out songs with explicit
lyrics”) – everyone turns it on and off in their own profile; in a child profile the switch is locked, and for the
child the text says the administrator can turn it off (`cleanLocked`), as the server keeps it on anyway –, **To your phone** – only if `settings.notify.enabled`, not for the family (nobody signs in with its account) – shows `components/PushDevice.svelte` in your own profile
(turn this device on and off, “Send test”) and below it, collapsed, “Or via the ntfy app”: your own
ntfy topic `person.push` with “Send test” (`POST /api/notify/test` with `person`). Another person's profile shows
only the ntfy topic, because everyone registers their devices themselves. Administrators find a second switch in
the kid-safe card of every person except the family: **Child profile** (`person.child`, [Playlists](04-playlists.md#music-world-welt));
turning it on also turns on kid-safe mode, which then cannot be switched off while it is a child profile. The header
of a child profile shows the pill “Child profile”. “To review” can set it too (action `childProfile` in
`pages/start/TodoList.svelte`, with undo; if the person no longer exists: an error notice, the entry goes). Both always set the value
(`false` or `""`) instead of deleting the field – `merge_user_changes()` only takes over fields that are sent along.

### Playlist page and playlist cards

The header of the playlist page (`pages/playlist/PlaylistHero.svelte`, actions in `pages/playlist/actions.js`) shows
picture, kind and person (eyebrow “for {name}”, for the family “Family playlist · for everyone”), the state as a pill (`StatePill`), the numbers (bands for every kind of playlist) and the
actions by status and rights – so that they don't wrap into several rows on the phone, only the most frequent ones
are buttons:

| Playlist | Buttons | In the “…” sheet |
|---|---|---|
| one you may change (`canEdit()`), active | “Edit”, for mixes (not recaps and “Next episode”) “Reshuffle” | Cover, Pause playlist, “Keep this mix” (mix) or “Save as fixed playlist” (smart playlist) – both `snapshotMix()` → `POST /api/snapshot` ([Playlists](04-playlists.md#keep-this-mix-snapshot)) –, Duplicate (“What everyone likes” only for administrators: a user's copy would have no members), Open in Navidrome, Move to trash |
| one you may change, paused | “Reactivate”, “Edit”, trash icon | – |
| in the trash | “Restore”, “Delete permanently” | – |
| the family's while only administrators may change it (`settings.familyEdit: "admins"`) | “Copy for me” (`duplicate()`: the copy belongs to `defaultOwner()`; a user without a person of their own goes to the welcome assistant first), “Open in Navidrome”; a note: “Only administrators change the family’s playlists – with “Copy for me” you get your own version.” | – |

For mixes with `usage` (playlists you may change, administrators) the page shows the card **“Is it listened to?”** next to “How
it is made”: “Listened to on 5 of the last 12 days – 18 % of their songs played.” (weeks, months accordingly), the last
edition heard, or – highlighted – “Nothing played from the last 12 editions.”; a hint explains what counts.

**Cover** (`components/sheets/CoverSheet.svelte`, from the “…” sheet or by tapping the picture): previews of the
styles from `GET /api/cover/styles?id=` – for formats (discovered, album of the week, good morning …) “Cover of the
format” first, which they get by themselves ([Covers](04-playlists.md#covers-appcoverspy)) –, own image, “Navidrome
default”. The latter also stops the format cover from coming back – for a format it is offered even before its cover
first came; the sheet treats `cover.style: "none"` as no cover. With `navidrome` (an image set in Navidrome itself) a
note says that Tuttiphon leaves it as it is.

For a child profile, “All” includes the children's music: the editor's hint (“All” = the whole library without …) and
the assistant's “The whole library” name only the worlds still left out (`outOfAll()` in `lib/state.svelte.js`, as
`rules.child_worlds()`).

Playlist cards (`PlaylistCard`) show a **state dot** (`StateDot`) only for administrators and only for states other
than `aktuell` (“in Navidrome”) – new, changed, scan, error …; users see none (a dot with a tooltip says nothing on a
phone).

**Playlists** (`pages/Playlists.svelte`, users: “My playlists”): one group per person, in the order yours – the
family's – the others (`ownerOrder()`; users only get their own and the family's). Under each name how many and who
sees them: “only for you”, “private for {user}”, for the family “visible to everyone” – or, when you may not change
them, “to listen to in your music app, can be copied and adjusted”. An empty group stays only if you may create playlists
for that person (`creatablePersons()`). The filter row: administrators All | the people by name, users All | Yours |
Family. Paused playlists and the trash list only those you may change (`canEdit()`).

### Assistant: “New playlist”

`pages/Wizard.svelte` (`#/neu`): a user without a person of their own is sent on to the welcome assistant right away
(`replace('#/willkommen')`; “Create playlist” would lead there too) – the server keeps no playlists without one. Then:
for whom (only when `creatablePersons()` offers more than one – administrators everyone,
users their own person and the family unless `settings.familyEdit` is `admins`; the header then says “four steps”
instead of “three”; without a choice the owner is `defaultOwner()`) → music world → vibe → finishing touches with the
preview (`pages/wizard/StepFinish.svelte`); “Create playlist” saves it with `source: "assistent"` and
opens the playlist page. URL parameters: `person`, `welt` (comma-separated), `stil`, `type=mix`, `step`; from the
search also `mood=<key>,…` (only keys of `MOODS`: sets `sound: {moods}` and makes it a mix – 40 songs, 3 per band,
weekly; with a sound vibe as `stil` the playlist's own filter starts from a copy of the vibe's, because it replaces
it), `instr=<id>,…` (instruments of the AI: sets `sound.instruments` and makes it a mix; ids the catalog of
`GET /api/sound/catalog` doesn't know are dropped as soon as it is loaded; an instrument alone is enough – “All ×
Everything” is then allowed), `theme=<id>,…` (themes of the AI, the same way: `sound.themes`) and `name=…` (suggested name, at most 120 characters). Values that no longer exist are dropped; `step=3`
without a music world or vibe starts at the music world. On the phone the music worlds are compact cards in two
columns (small picture with the icon, name and song count below it), and the step bar scrolls sideways
(`showChosen`). The type field (`components/TypeField.svelte`) turns a playlist that picks by sound into a mix; its
note tells a sound vibe apart from the playlist's own sound filter, e.g. a mood from the search.
The last step shows the mood toggles and the instrument or theme picker (`components/SoundPicker.svelte`, `kind`
`instruments` or `themes`) only when the draft came with a mood, instrument or theme from the search; the edit sheet
shows the picker for a playlist whose own sound filter has instruments or themes.

**Sound editor** (`components/SoundEditor.svelte`, in the vibe sheet under “Sound”): moods, instruments, themes,
energy, tempo, danceability (any / very danceable / not for dancing) and – once the AI has analyzed songs (`available`
of the sound catalog) or the filter already has them – “Easy to listen to” (`approachable`: low 0–0.45, high 0.6–1) and
“For close listening” (`engaging`: low 0–0.6, high 0.75–1), the ranges of the bundled vibes “In the background” and
“For listening closely”. The picker (`SoundPicker`) shows the instruments – or, as “Themes – one of them is enough”, the themes – of
`GET /api/sound/catalog` that occur in songs, most songs first, with the count, the first 12 and “Show all N”; a song
fits if at least one of the chosen ones is clearly in it. Without AI results (`available` / `themesAvailable` false or
no songs) it is hidden, unless some are already chosen. The vibes page names them in the short description
(`richtungen.js` `summary()`: “by sound: calm & gentle · piano · epic”, “by sound: easy to listen to · for the
background · relaxed”).

### Listening-based playlist types in the editor

`EditorSheet` recognizes `fav`, `review` and `together` (`special`) and then allows “All × Everything” (also with
`daytime: "morning"` or `unheard: true`, where a note explains “Good morning” from the listening clock or “Discovered
for you”, with `heard: true`, with
`mix.flavor: "geschmack"` and with an own sound filter that requires instruments or themes, `sound.instruments`,
`sound.themes`) – `everythingOk()` in `lib/playlist.js`, the same list as `config._validate_config()`: for `review` only
period and song count, for `fav` only “How long does something count as
new?” instead of music world and vibe, for `together` instead of the type the choice of whose taste counts (“What
everyone likes – whose taste counts?”: the people other than the family, at least two – only on a playlist of the
family; users switch only themselves, the others are locked, with a hint – as the server saves it). “Good morning” and
“Discovered for you” have no choice of the type: they only exist as a mix. A playlist with rules taken over unchanged has a
note instead of these fields, for administrators with “Switch to the builder …”.

**Sounds like particular songs** (a fold above “Add or remove individual bands”, open when the playlist has examples;
not for recap, favorite bands, album, mixtape and next episode): “Like these songs” and – once there is one – “But not
like these”, each a list of song chips with the song search (`components/SongChips.svelte`, at most 10, a song in only
one of the two lists). Songs there set `examples` and make the playlist a mix (`TypeField` shows the note for mixes by
sound) and allow “All × Everything”; without a song under “Like these songs” `examples` goes, the other list waits
in the sheet ([Mix from examples](04-playlists.md#mix-from-examples)).

“Max. songs” (also in the assistant) becomes a whole number from 1 to 100,000 as soon as the field is left (`maxSongs()`),
the days and years of a vibe and the minimum length of a music world one from 0 on (`wholeNumber()`). An emptied name of a
music world, a vibe or a person stays the old one.

Smart playlists: below “Order” and “Max. songs” the switch “Add something new every week” (`weeklyNew`, on by default,
saved only as `false`) with a hint – only where `/api/preview` reports `canGrow` (inherited minimum rating, random order,
a person, no hits; [New music](04-playlists.md#new-music-in-mixes-and-playlists-appfreshpy)).

A user without a person of their own who opens the editor for a new playlist (e.g. from the music world × vibe table)
gets “Create playlist” all the same; it closes the sheet and leads to the welcome assistant – the server would drop the
playlist (`needsProfile`).

**For whom?** (`EditorSheet`, only when `creatablePersons()` offers more than one person): the owner, with a hint –
the family: “For the whole family – everyone sees it in Navidrome and the music apps” plus who may change it
(`settings.familyEdit`); a person: “Only for you – your stars & favorites count.” / “Only for {name} – their stars &
favorites count.” “What everyone likes” is offered only while the owner is the family. `MixFields` has “Length” (by song count or 20 minutes to 1½ hours,
`mix.minutes`); “Blend” additionally offers “By taste”. On the playlist page, recap playlists have no “Reshuffle”,
and the header says “Recap · changes on the first of the month”. Suggestion cards state the minutes for a fixed length.

### Tidying up and seasons

“To review” (home page, `TodoList`) knows the actions `pause` and `pauseAll` (with “Undo”); users see
the same hints for their own playlists under “Next steps” as a link. `removeStrays` (playlists that are no longer in
Tuttiphon) asks first; afterwards the apply bar counts them until the next run has removed them. Resting seasonal playlists show “resting until its
season” (`STATE.ruht`) and, in the header of the playlist page, from when they will be back in the music apps (`back`).
Settings → Playlists: “Seasonal playlists only in season” (`seasonRest`); in the edit sheet for seasonal vibes “All year
in the music apps, not just in season” (`yearRound`). Settings → Check library: card “Missing covers” with a switch and
“Fetch now” (steps `cover` + `scan`).

### Statistics

`pages/Stats.svelte` (`#/statistik/<gesamt|woche|monat|jahr>`): with more than one person to choose a row of people at
the top – administrators all people (the family included), users their own person and the family; you first, then the
family (`ownerOrder()`), lock icon if the password is missing; chosen at first is `statsOwner()` – for the local
administrator without a person the one who listens the most (`S.status.listener`; the page switches to them when the
status arrives later, until a person is chosen by hand) – then the period row Overall · This week · 30 days · Year <year> – on the
phone with short labels (Overall · Week · 30 days · <year>). Both rows scroll sideways when they don't fit
(`showChosen`). In the bars of the overview and the recap, the music worlds get a wider name column (`Bars` with
`wide`: up to 46 %, long names wrap to two lines instead of being cut off). The recap (week, 30 days, year;
`pages/stats/Rueckblick.svelte`) has “Keep as playlist” below the numbers → `POST /api/rueckblick/keep`; the year
also “Watch as a story” → `#/jahr/<person>/<year>`. Without any person the page only offers “Add person”, to a user without a
profile “Create profile” (`#/willkommen`).

### The year as a story

`pages/Jahr.svelte` (`#/jahr[/<person>[/<year>]]`, lazy): the year of a person or the family slide by slide, full
screen above the shell (`z-index` 55 – below sheets and toasts), from `GET /api/rueckblick?kind=jahr`. Person: the
one in the address if one may see it (administrators everyone, users their own and the family), otherwise
`defaultOwner()`; year: the one in the address, otherwise `recapYear()` (`pages/jahr/year.js`: in January the year
just ended, otherwise the current one). Heading `yearTitle()`: “Your 2026” (own person), “Our 2026” (the family),
otherwise “Anna · 2026”. Slides, each only with something to show: intro (avatar, heading, “counted since …” when
counting started during the year, “Let’s go”) · listening time (hours counting up, plays, songs, days, “≈ n days
non-stop” from 48 h) · band of the year · the 5 most played bands · song of the year with places 2–5 · newly
discovered (new bands, songs heard for the first time, up to 6 faces) · when the music plays (a 24-hour clock from
`hours`, the part of the day with the most plays – `partOfDay()` morning 5–10, around noon 10–14, afternoon 14–18,
evening 18–22, night 22–5 –, the favorite weekday from `weekdays`, the day with the most music) · world of the year
(top 5 worlds, the most played decade) · the end: summary, “Share as a picture”, “Keep as playlist” (`canKeep` as in
the statistics), from the own year to the family's (“Our 2026”, in place) and back, “Watch again”. Progress bars at
the top; tapping the left third goes back, the rest on; ←/→/space, Esc and × close – back to where it was opened
from (`previous()` in `lib/router.svelte.js`), opened directly (a notification) to the start page. The tour does not
start over it. The story has the keyboard focus, Tab stays inside it. Counting up and the entrances keep still with `prefers-reduced-motion`. Without plays: “Nothing has
been counted for this year yet.”

“Share as a picture” (`pages/jahr/share.js`): a 1080 × 1920 PNG drawn on a canvas in the interface language –
“My 2026”/“Our 2026”, hours, plays and bands, band of the year with its picture (`/img/ar-<id>`, same origin, so the
canvas stays readable; without one its initials), the 5 most played bands and songs, world and decade of the year.
Where the browser can share files (`navigator.canShare`), the share menu opens; otherwise the picture is saved as
`tuttiphon-<year>.png` (“Picture saved”).

In December and January a card (`pages/start/YearCard.svelte`) under the header of both home pages opens the story –
for the own person (on the administrators' home page `statsOwner()`), only when something was counted this year, with
the band of the year, the hours and “Look back” (hidden below 520 px, the whole card is the link).

### Settings

`pages/Settings.svelte` holds fifteen sections in five groups – administrators see all of them, users only General
and My account (one group, so without a heading):

| Group | Sections (`#/einstellungen/<id>`) |
|---|---|
| Account | General (`allgemein`), My account (`konto`) |
| Family | Users & permissions (`benutzer`), Home page (`start`), Notifications (`benachrichtigungen`) |
| Connection | Navidrome (`navidrome`), Storage locations (`speicher`) |
| Music | Playlists (`playlists`), Deezer stars (`deezer`), Lyrics (`lyrics`), Conversion (`opus`), Intelligence (`intel`), Check library (`bibliothek`) |
| Operation | Automation (`ablaeufe`), Backup (`sicherung`) |

Every entry has an icon and a short description (Conversion: “FLAC → Opus” or “FLAC → AAC”, after the codec).

- **Computer:** the list on the left with the group headings, sticky; if it is taller than the window it scrolls by
  itself and keeps the active section in view. The section is on the right; `#/einstellungen` without a section shows
  the first one.
- **Phone** (up to 900 px): `#/einstellungen` shows only the grouped list (each group a card with rows and ›); every
  section opens as its own page at the top, with “‹ Settings” back to the list, which is back at the position it was
  left.
- A section is rebuilt when “Undo” replaces the whole configuration (`{#key S.config}`).
- What the server says about a value just changed is asked for once it is saved (`await save()`), never after a fixed time:
  the backup folder (`pages/settings/Sicherung.svelte` – “✓ writable” shows only for the folder in the settings) and the
  storage locations (`pages/settings/Speicherorte.svelte`). “Back up now” waits for the save, too, and does nothing when
  the folder is refused.
- **Backup:** if the list of backups cannot be loaded, the error with “Try again” is above it; “Back up now” and a list
  that was loaded before stay.
- Technical values that rarely need changing sit in a collapsed “Advanced” (`details.fold`) at the end of their card:
  Lyrics (time limit, retry after days, simultaneous requests), Deezer stars (requests per second), Conversion
  (waiting time, simultaneous conversions, owner of new files), Intelligence (time limits of the sound analysis and
  the AI, simultaneous measurements, cores).

### Settings → My account

`pages/settings/Konto.svelte`:

- **Signed in**: picture, name, “Navidrome account “<user>” · <role>” and “Sign out” with the logout icon; below it a
  hint that the password is changed in Navidrome. Without an answer of the server the page stays and says so (only the
  server can end the session). For the local administrator the role line reads “Local administrator
  with all rights” and the hint says that its password is changed under Settings → Users & permissions.
  With sign-in turned off, a card “Sign-in” explains instead that it turns on once the local administrator has a
  password, with a link to Settings → Users & permissions.
- **Statistics & stars**: without a stored password, a password field and “Turn on” (`POST /api/me/password`, verified
  with Navidrome); with one, “Turned on” and “Turn off” – after the question “Forget password?” the same call with
  `password: null`. For the local administrator only the hint that it has no Navidrome account of its own.
- **Your profile** (not for the local administrator): the own person – one per account –, or “Create profile”
  (`#/willkommen`).
- **Introduction**: “Start tour” and “show again” for hidden suggestions and tips.

### Settings → Users & permissions

`pages/settings/Benutzer.svelte`: the card “Who may do what?” with the roles of the accounts (`PUT /api/accounts`) –
per account “Profile: {name}” or “no profile yet”; the family's account (`family` from `/api/accounts`) is shown as
such, without a role to choose (nobody signs in with it). The role texts: users have their own “For you” page, their
own playlists and profile and listen to the family playlists – and change them unless only administrators may. Below
it **“Family playlists – who may change them?”**: `Seg` “Everyone” / “Administrators only” →
`settings.familyEdit`, then `changed()`. Then the card “Local administrator” – with sign-in on, how to sign in as local administrator; without, that sign-in
starts once it has a password. Below it `pages/settings/AdminPassword.svelte`, by `env.auth`:

| State | Shows |
|---|---|
| set (`env.auth` true) | “Current password”, “New password”, “Repeat password”, button “Change password”; a hint that only a fingerprint is kept and how to reset a forgotten one (delete `admin_password.json`, then the setup code) |
| not set (e.g. the PC without sign-in) | “Password of the local administrator”, “Repeat password”, button “Set password”; the hint that everyone then signs in |
| status not loaded yet (or it failed) | the fields and the button disabled – until `S.status.env` is there it is unknown whether a password is set, so the card never offers “Set password” where one exists |

The form checks beforehand (current password entered, at least 8 characters, both the same), then sends
`POST /api/admin-password`. After a change a toast “Password changed ✓” appears and the status is reloaded; after
setting the first password the page reloads – sign-in is on from then on, and the answer has already signed this
browser in as local administrator.

### Settings → Deezer stars

`pages/settings/Deezer.svelte`. “From popularity to stars”: the five rank levels and, from `GET /api/deezer/ranks`, how
the songs with a known Deezer rank spread over the star counts with these levels (with how many of them ListenBrainz
rated, `listenbrainz`); while no song has a rank yet, only “No numbers yet – they appear with the first run.”, without
bars. “When Deezer does not know a song”: the switch “Ask ListenBrainz” (`deezer.listenbrainz`, on by default).
“Who gets stars?” has one switch per account from
`starAccounts()` (`pages/personen/shared.js`): every person's account – the family's too – plus accounts still in
`deezer.users` without a person, so a switched-off one can be switched on again; an account without a stored password
(`S.status.env.users[].ok`) shows a lock. Switching one (`toggleStars()`) turns `deezer.users` into a list; deleting a
person removes their account from such a list (`dropStars()` in `Profile.svelte`). The setup step uses the same switches.

Whether stars given by hand are overwritten is set only here: permanently with “Overwrite stars given by hand” (card
“Who gets stars?”, `deezer.overwriteManual`) or – while that is off – once with the switch “also overwrite stars given
by hand” below “Check everything again” (card “In the full run”), which sends `overwrite_manual: true` with
`deezer_mode: "full"` for this one run. The home page's Deezer card has no such switch.

#### Without Deezer

Once Deezer [has closed its interface](05-maintenance.md#when-deezer-closes-its-interface) (`S.status.deezer.closed`), the
interface no longer names it – except in the note on the home page's card. `loadStatus()` hands that over to `withoutDeezer()`
(`lib/i18n.svelte.js`), and `t()`/`tn()` then show the text that `lib/without-deezer.js` has instead: “Deezer stars” → “Stars”.
It works like a change of language, for all pages at once and without a reload, and back again should Deezer return. The browser
remembers it (`tuttiphon-without-deezer`), so a page that is just opening has the right texts at once. What only works with
Deezer is left out: “Check everything again” with its switch and “Requests per second” here, the switch for Deezer's similar
bands in Settings → Intelligence.

### Settings → Navidrome: connection

`pages/settings/Connection.svelte` (also in the setup assistant): “Test connection” and “Save” put the stored value back into
an emptied server address or admin user, so the result always belongs to what the fields show. Without a stored value
nothing is tested or saved; the line next to the buttons asks for both.

### Settings → Navidrome: “Navidrome plugin”

The last card of Settings → Navidrome (`pages/settings/NavidromePlugin.svelte`, [Operations](08-operations.md#navidrome-plugin)):
what the plugin does (Navidrome 0.64 or later); songs with a sound vector (`GET /api/plugin` → `vectors`, with a hint
while there are none); the key – “Create key” / “New key” (asks first: the old one stops working) and “Remove” (asks
first, reminds to turn the plugin off in Navidrome) –; a new key appears once in a field with “Copy”; “Plays from
Navidrome” (the last play received and the accounts, `live` from `GET /api/plugin`; while there is none a hint what to
check); “Last request from Navidrome” (relative time, count since the start); “Last answer with similar songs” (when and for
whom – “for {name}” (a person, or the family when it was unclear), “probably for {name}” when it was a guess, or “for
everyone” when it was unclear and there is no family: `lastForAt`, `lastFor`, `lastGuess`); “Songs of the queue heard” (per person the share not skipped in the last eight weeks, from 100 songs on: `queue`); all reloaded every 30 seconds while the
card is open. The setup steps: “Download the plugin” (only if the installation has the file, otherwise the GitHub
release; not to unpack, keep the name), the agents lines for `navidrome.toml` and for docker-compose as read-only
fields with “Copy” (Tuttiphon in front of Navidrome's defaults; the label above the field on the phone), the address as
this browser reaches Tuttiphon, that music apps asking for similar songs get them from Tuttiphon, and the Symfonium
settings (“Use similar tracks for Radio Mix” and “Sonic Analysis” for the smart queue); below a note for whom the answers are (the one listening, otherwise the family). “Copy” uses the
browser's clipboard with https or on localhost, otherwise a hidden text field (not read-only and 16 px, so Safari on
the iPhone selects it); its label names what it copies.

### Settings → Playlists and Intelligence

- **Playlists**, card “Mixes that learn”: besides “Learn from listening” (`mixLearn`) the switch “Smooth transitions in
  mixes” (`smoothTransitions`, default on).
- **Intelligence**, stage 2 “AI” of the card “Sound analysis” (only while the AI is available): below the progress the
  songs analyzed with the current AI version – key, tempo, instruments, how easy to listen to (`ml.current`) of all songs, the songs with a sound vector (`ml.vectors`), the
  most common instruments (`ml.instruments`) and themes (`ml.themes`) and – as long as not all analyzed songs have the current version – the
  note that the AI listens to the library once more over the next nights. Card “Same recording twice”: without
  `fpcalc` “fpcalc is not installed …”, otherwise the progress of the fingerprints (`songs` of `total`), what is open,
  not readable and the last run, after a comparison the groups found (“N recordings are there more than once”, extra
  files, when compared) with a button to Check library; the switch “Make audio fingerprints”
  (`analysis.fingerprints`, independent of the AI). Card “Similar bands and tags”: how many bands are known
  (`bands.artists` of `GET /api/intel`), how many ListenBrainz and Deezer found and the last run, the switches
  “ListenBrainz” (`analysis.listenbrainz`) and “Deezer” (`analysis.deezerSimilar`), the time limit per run and source
  (`analysis.bandBudget`) and, folded, “Last.fm (optional)” – open when a key is there: key state (“Last.fm no longer
  accepts the key” with `lastfm.rejected`), the key with “Test”, “Save” and “Remove”.

### Settings: Lyrics, Check library, Notifications

- **Lyrics** additionally shows the card “Lyrics search & kid-safe mode” (`pages/settings/Kinderschutz.svelte`): number
  of lyrics read in with “Read in now” (locked while lyrics are being read in – the card then asks every 4 seconds how
  far that is and loads the songs again at the end), for whom kid-safe mode is on, and the songs detected as explicit
  grouped by band: bands with the most songs first, collapsed, 15 at first, then 30 more at a time; per band the
  most frequent words and “allow all” (with undo), expanded per song the words found with their count and
  “allow” → `settings.kinderschutz.allow`. Above that, a search by band, song, album or word (with up to 40
  hits everything is expanded) and the filter All/Blocked/Allowed; the count line then shows the hits. The page always
  reads the allowed songs fresh from `S.config` – “Undo” replaces `S.config` as a whole.
- **Check library** (`pages/settings/Bibliothek.svelte`): per check from `GET /api/pflege` an expandable row
  with explanation and number (“all good” at 0), containing up to 60 entries; tapping the band opens the band window.
  Long names are cut off (the list has a `minmax(0,1fr)` column) instead of widening the page. “Same recording twice”
  (`aufnahme`, fingerprint icon): while not all songs have a fingerprint (`progress`) the row says “So far N of M songs
  compared …” and shows “none so far” instead of “all good”; below each group its copies – title (opens the song
  window to listen in), format, bit rate, length, album and the path in the music folder – and at the end a hint to
  remove the extra copies by hand. Before the first comparison (fingerprints available and on) a note says when the
  check appears.
- **Notifications** (`pages/settings/Benachrichtigungen.svelte`): on/off and “This device” (`PushDevice`);
  a separate card “Via ntfy” with server, own topic and “Send test”, Tuttiphon's address, who has their own
  topic, a note on `NTFY_TOKEN`; a third card with one switch per event (among them “Something stopped working”, “Something new to review” and “New for you this week”).

### Setup assistant

`pages/Setup.svelte` (`#/einrichtung`, administrators only) asks on the first start of a new installation what
Tuttiphon should do. Seven steps with the stepper and the footer (`.wiz-foot`) of the other assistants; every step is
one card (`pages/settings/Card.svelte`) with a short explanation and the rows of the settings (`Row`, `Switch`,
`Seg`); options with an explanation are cards with a radio button (`pages/setup/Choice.svelte`, class `.choice`).

| Step | Contents | Settings |
|---|---|---|
| Navidrome (`setup/StepNavidrome.svelte`) | status (“Connected – Navidrome 0.64.2” or the error with “Check again”); the form of Settings → Navidrome (`pages/settings/Connection.svelte`, shared with the settings page) – folded as “Change connection” when connected, a note instead when address, account and password all come from `docker-compose.yaml`. If the account is not an administrator in Navidrome (`navidrome.admin` in the status), a warning says so and the form is open; Settings → Navidrome shows it, too. Without a connection “Next” and the later steps stay locked; the text says why and points to “Skip setup” | `.env` via `PUT /api/env` (saved right away) |
| Conversion (`setup/StepConvert.svelte`) | Off / Opus (“smallest files, ideal for Android”, with `bitrate`) / AAC (“for iPhone, iPad and Mac”, with `aacBitrate`); when on: what is converted (the lossless files in the music folder – the first run everything, then new ones) and the check of equal length, files waiting (`GET /api/opus/info` – or that the music folder is missing), the original: to the archive (with path and state of the archive folder from `S.status.paths.archive`: reachable, read-only, missing – with a hint what to do, since the archive folder itself is never created), keep, delete (asks first and shows a warning) | `opus.enabled`, `codec`, `original` |
| Lyrics (`setup/StepLyrics.svelte`) | search on/off; with search: also plain text, LRCLIB and NetEase (at least one stays on), replace plain text later; delete duplicate `.txt` | `lyrics.fetch`, `savePlain`, `providers`, `upgradePlain`, `cleanup` |
| Understand music (`setup/StepMusic.svelte`) | sound analysis on/off; AI only when `GET /api/intel` reports it as available, otherwise one note – the server's reason (`ml.reason`, e.g. Essentia or the models missing) or “not installed here – part of the Docker image”; the depth tiles with their time estimate (`pages/settings/Depth.svelte` with its own `onchange`); audio fingerprints (with a note without `fpcalc`); night analysis with its time window (start ≠ end; the nightly Deezer refresh and the weekly cover search run in it too) | `analysis.enabled`, `ml`, `depth`, `fingerprints`, `night` |
| Deezer stars (`setup/StepDeezer.svelte`) | why (top tracks in apps like Symfonium, “Only the hits”), on/off, “Who gets stars?” (every person's account, `starAccounts()` as in Settings → Deezer stars; a lock for one without a password from `S.status.env.users`), stars given by hand: keep (default) or overwrite (with a warning) | step `deezer` in `pipeline`, `deezer.users`, `deezer.overwriteManual`; only when the switch was changed also `deezer.refresh` and `watch.deezer` |
| Automation (`setup/StepAutomation.svelte`) | daily refresh off / playlists / everything with its time, folder watch with its interval | `dailyMode`, `dailyAt`, `watch.enabled`, `watch.interval` |
| Summary (`setup/StepSummary.svelte`) | one row per step with “Change”, the switch “Start the first run now” (only with a connection; lists the steps that will run) | – |

Every step starts with the current values – on a new installation the defaults. The steps change only a **draft**
(`pages/setup/draft.js`: `draftFrom()` copies the settings when the page opens, `applyDraft()` writes them back);
`S.config` changes only with **“Finish”**: `applyDraft()`, `settings.setup = {done: true, at: "YYYY-MM-DD"}`, save,
`loadStatus()` (the home page's “Update everything” uses the new steps). With “Start the first run now” “Finish”
also calls `runTask()` with the steps of `pipeline` – the same as “Update everything”; nothing else starts a run. If that run
cannot start (something else is running), the notice says that the setup is saved all the same.
**“Skip setup”** (next to the title, asks first) only sets `settings.setup` and points to Settings. Both lead to
`#/`, where the tour follows if the account hasn't seen it yet. If the server rejects the save, the assistant stays
open (the error comes from `save()`).

During the assistant there is no tour; the (?) next to the title opens the help topic “Setup assistant”, and the
notice “Navidrome cannot be reached” above the page is left out – the first step says it itself. On the phone the
apply bar is hidden like in the other assistants (`.wiz-foot`). Settings → General has the card “Setup assistant”
with “Run the setup assistant again” (administrators only), which opens `#/einrichtung` with the current values.

### Settings → General: “About Tuttiphon”

The card shows everyone the version (`S.status.version` from `GET /api/status`). Administrators also see whether
Tuttiphon runs in the container or on the computer, other active instances, whether sign-in is turned on, and under
“What’s new?” (collapsed) the last five sections from `GET /api/changelog` (sub-points indented, `levels`) ([Operations](08-operations.md#updates)).
Above it, administrators find the card “Setup assistant” ([Setup assistant](#setup-assistant)).

## Design

- **Colors** are CSS variables in `app.css` (`--bg`, `--surface`, `--accent` …), dark by default, light via
  `data-theme="light"` or the system setting. `@theme inline` turns them into Tailwind classes (`bg-surface`,
  `text-muted`, `border-line` …) that change with the theme. The status colors `--ok`, `--warn`, `--err` are darker in
  the light theme and `--accent-text` is the accent as text on `--accent-soft` (`.pill.acc`) – text and pills stay at a
  contrast of at least 4.5:1 in both themes. Marks on pictures are white on dark in both (`.badge-mix`, `.acard .tag`).
- **Less motion**: with the system setting “reduce motion” there are no animations, transitions or smooth scrolling
  (`app.css`; JavaScript scrolls with `smooth()` from `lib/motion.js`).
- **Installed app on the iPhone** (`viewport-fit=cover`, status bar over the page): the top bar, the sidebar, the side
  sheets, toasts, the bottom navigation, the apply bar and the assistant's footer keep clear of the status bar, the
  notch and the home indicator (`env(safe-area-inset-*)`).
- **Accessibility**: the navigation marks the current page (`aria-current`), the search is a combobox with a list
  of options, `Field` names its content as a group, the label of a settings `Row` names the `Toggle`, `NumInput`,
  `Select` or `Seg` in it (a plain `<input>` there needs an `aria-label`), a button that shows a choice with the class
  `on` says so with `aria-pressed` (steps and links: `aria-current`), the song rows are a play button with the band
  and “…” as buttons of their own above it, the × and + in chips have a touch area of 32 px and a name with the value.
- **Components** that appear on many pages are classes in `@layer components` (`btn`, `card`, `pill`, `pcard`,
  `trk`, `kpi`, page header `hero` with `grad` and `compact` …). Page-specific styling is written as Tailwind classes in the component; pseudo-elements, counters and animations go in
  a `<style>` block of the component.
- **Phone** is everything up to 900 px (`max-mobile:`): no sidebar, navigation at the bottom (four entries + “More”),
  side sheets from the bottom, the apply notice bar across the full width. Segmented controls (`Seg`, `.seg`) and step
  bars (`.stepper`) that don't fit scroll sideways instead of wrapping; `showChosen` keeps the chosen option in view
  ([Attachments](#attachments)).
- **Icons** via `<Icon name>`; music worlds, vibes and people store their icon as `"i:name"` in
  `config.json` – `<Glyph value>` shows it (`i:<name>` or an icon name; anything else as text). If a name is missing, it is added as a Lucide import
  in `lib/icons.js`; new motifs also go into `MOTIFS` and get a name in `GlyphPicker`.

## App, tour, help

- **As an app**: `manifest.webmanifest` and icons in `public/`. `sw.js` always loads fresh from the server first and only
  falls back to the last loaded interface without a network or when a reverse proxy answers 502–504; `/api`, `/img`, `/live`,
  `/cover` never go through the cache.
  When the app page refers to other files than last time (a new version), the files of older versions are removed from
  the cache (`/__build` in the cache remembers the list).
  `lib/install.svelte.js` remembers the browser's install prompt (`beforeinstallprompt`, only over https or
  localhost) and counts every opening (`localStorage` `tuttiphon-visits`). **Hint** `components/InstallHint.svelte` below the
  header of “For you” and the home page: only on a phone or tablet (`pointer: coarse`), not as an installed app
  (`display-mode: standalone`), from the second opening on, until it is dismissed or Tuttiphon is installed (`tuttiphon-install-hint`,
  per device). With a prompt “Install” and “Not now”, otherwise the instructions for iPhone (Share → “Add to
  Home Screen”) or Android (menu ⋮ → “Add to Home screen”) and “Got it”. The same is always available
  under Settings → General → “Install as app”.
- **Notifications via the app**: `lib/push.js` – `supported()` (secure address, service worker, `PushManager`,
  `Notification`), `state()` asks `POST /api/push/status` with this device's push address, `enable()` gets the
  permission, subscribes with the push service using the key from `GET /api/push/key` (again if the key has
  changed) and sends the subscription together with `location.origin` to `POST /api/push/subscribe`; `disable()` unsubscribes;
  `renew()` runs at every start: if the device was turned on for this account (`tuttiphon-push` in the browser's storage) but
  the server does not know it, the browser has lost its subscription or the sender key has changed, it registers again by
  itself. Signing out unsubscribes the device – whoever uses it next gets nothing of this account – and signing in again with
  the same account turns it on again. `sw.js` reports an address the browser renewed by itself (`pushsubscriptionchange`);
  `syncLanguage()` (after a change of language in Settings → General) lets the server know the device's new language.
  `components/PushDevice.svelte` shows from this: not possible (with a reason: https missing, on iPhone first add it to the
  Home Screen, the browser can't do it, its service worker did not start within 10 s – e.g. a certificate it does not trust –,
  something is missing on the server), blocked, on (“Send test”, “Turn off”) or
  “Turn on for this device”. `sw.js` shows incoming messages (`push`: title, text, icon, `tag`) and
  on tap (`notificationclick`) opens the page sent along – in an open Tuttiphon window, otherwise in a new one.
- **Tour**: `lib/tour.svelte.js` + `components/Tour.svelte`. The steps point to fixed anchors in the frame
  (`data-tour="nav|bottomnav|more|new|search"`) – anyone rebuilding the navigation or search must keep these anchors. When it
  appears: [Tour and welcome](#tour-and-welcome).
- **“Show me” guides**: `lib/guides.js`, shown by the same `Tour.svelte`. Instead of screenshots they lead
  through the real interface – on the phone as on the PC. A step can switch the page first (`go`), waits for its
  target (`sel`; up to 8 s while a `<Loading>` with `data-loading` is visible, otherwise 1.5 s), scrolls it into view
  between the header and the bottom bar (fixed targets not) and places the hint to the right of it, below,
  above or, on the phone, at the bottom edge. `reset: true` rebuilds the step's page even when it is already open (the
  assistant then starts from scratch instead of in a half-filled draft). `optional: true` skips a step without a
  target; a required target that doesn't appear shows the hint centered. A tap on the highlighted target ends the guide and triggers the target.
  Guides don't count as a seen tour. A guide that needs a profile (taste, likes, dislikes …) has, without one, a
  single step instead (`noProfile()`): users without a person of their own to the welcome assistant (“First a
  profile”), an administrator – when there is no person at all; otherwise `defaultOwner()` stands in – to “Add person”
  (“First a person”). The targets carry `data-guide="…"` (`taste`, `likes`, `dislikes`,
  `sichtbar`, `pl-actions`, `anlegen`, `vorschlag`, `update`, `welt-neu`, `person-neu`, `familie`, in the settings via
  `<Card guide>`: `rechte`, `passwoerter`, `schritte`, `watch`, `statistik`, `einfuehrung`, `notify`, `kinderschutz-liste`;
  in the profile `kinderschutz`, `push`) or existing classes
  (`.stepper`, `.pick`, `.wiz-foot`, `.g-pl .pcard`, `.g-welt .wcard`). Anyone rebuilding these places keeps the anchors.
- **Help**: `pages/Help.svelte` with the contents in `pages/help/` (one version each for administrators and users),
  across the full page width like the other pages: search, “What would you like to do?” (`GuideCard` per guide in
  columns – `auto-fill`, each at least 340 px –: three short steps, “Show me”, “Jump right in” – `href`, or
  `href(admin)` when it depends on the role), Getting started, the reference with expandable topics (`Topic`, with the
  matching guides as buttons; two columns from 1300 px), Questions & answers, Terms – answers and terms at most 100
  characters wide (`max-w-[100ch]`). The search reads the text of the topics from the page after rendering
  (`data-topic`); all words must occur. Interface buttons appear in the text as `<Ui icon>` – so you recognize them on
  every device, without screenshots. Topics name their guides in `guides`. The users' topic “Listening
  in your music app” explains radio and smart queue by sound and the two Symfonium settings for the plugin (radio
  mix with similar tracks, smart queue by sonic analysis) only when the plugin is set up (`S.status.plugin`).
- **(?) next to the page title** (`components/HelpLink.svelte`, mapping route → topic is there): opens the topic as a
  sheet (`pages/help/HelpSheet.svelte`) with the matching guides at the top; without a matching topic for the role – or
  if the help file cannot be loaded, e.g. after an update – it leads to the help.

### Tour and welcome

Both appear only once per account – on all devices and under every address. This is remembered twice: in the browser
(`localStorage` `tuttiphon-tour:<account>` or `tuttiphon-welcome:<account>`) and on the server (`POST /api/seen`, `state/seen.json`;
`/api/me` delivers `tourSeen`/`welcomeSeen`). If the call fails, it only counts on this device.

| | Tour | Welcome assistant |
|---|---|---|
| Code | `lib/tour.svelte.js`, `components/Tour.svelte` | `pages/Welcome.svelte` (`#/willkommen`), tip cards in `pages/welcome/TipCards.svelte` |
| for whom | administrators (`ADMIN_STEPS`) and users with a profile (`USER_STEPS`) | anyone signed in with a Navidrome account whose account has no person yet (administrators only until they finished or left it once), and users whose person has no preferences and no playlists of its own (`needsWelcome()` in `App.svelte`) |
| starts | 1.5 s after the app starts, not on `#/willkommen` (`startTour()`) | when the app starts, via redirect, not from `#/hilfe…`; also when a user without a person of their own wants to create a playlist – the assistant (`#/neu`), the editor, “Copy for me”, the music world × vibe table, “Create as mix” in the search, “Daily Mix” and “Like” of a music world, the artist radio; never for the local administrator (`Welcome.svelte` sends it on to `#/personen`) |
| skipped if | `S.me.tourSeen` or `tuttiphon-tour:<account>` | `S.me.welcomeSeen` or `tuttiphon-welcome:<account>` – without a profile it comes anyway |
| finished by | the end or “Skip” (`endTour()` → `{what: "tour"}`) | “Create N playlists” or “Continue without playlists” in the Playlists step (`finish()`) or – only with an existing profile – “Later – look around first” on the first page; both call `remember()` → `{what: "welcome"}` |
| again | Settings → My account (`startTour(true)`, jumps to `#/` first) | via `#/willkommen` (e.g. “Create profile” in the profile and under Settings → My account, as long as there is no profile) |

The assistant leads through Hello, Profile, Music worlds, Favorite bands, Dislikes, Playlists, Done – there is no step
about who sees the playlists (a person's playlists are their own, the family's are for everyone). The profile – the one
person of the own account (`user` = `S.me.user`) – is only created with “Save profile & show suggestions” at the end of
the Dislikes step; until then it only collects locally. The server accepts it only while the account has no person
(never for the family's account, which cannot sign in). If it has one by then – made on another device or by an
administrator –, that person gets the answers; if the server does not take the profile, the next try makes a new ID and prefix
from the name (`prefixOf()`: at most 40 characters). Right when it opens, it asks `GET /api/taste?me=1`; if there is enough listening, the music
worlds from 8% of what was played and the five most-played bands are preselected (only if nothing is chosen there yet),
and in the Favorite bands step the up to 12 most-played bands come first. In the Playlists step it shows suggestions from
`GET /api/suggestions?person=…`; the first three non-shared ones are preselected.

## Testing

| Tool | Purpose |
|---|---|
| `npm run test:py` | Python tests for `app/` (`tests/python/`, `unittest` from the standard library): rules and local evaluation, mixes, configuration and `.env`, sign-in and permissions, backup, run lock and instances, lyrics/folder watch, conversion to Opus and AAC with real files generated in the test, mix learning, self-check, AI sound analysis (without Essentia, with a simulated analysis process), and whether the lists in this handbook fit the code (`test_handbook.py`). They run in a fresh temp folder (`tests/python/env.py`, import it before any `app.*`), without network and without the NAS; tests marked with `@unittest.expectedFailure` describe known deviations |
| `npm run test:js` | tests of the interface's logic with Node, without a browser (`tests/js/`, set up by `page.js`): saving and merging while others change the configuration too (`lib/sync.js`), the state of the page with a server that is away, refuses something or answers late (`lib/state.svelte.js`), the player, side sheets and dialogs with the back button, the focus and “Undo”, suggestions that arrive late, a page that stays open overnight, notifications and the service worker, and texts in every language (`texts.test.js`: counts with one, how the reader is addressed, one word for one thing). Needs Node.js 22.15 or newer |
| `npm run build` | must complete without warnings (Svelte reports, among other things, accessibility issues and misused runes) |
| `tools/testserver.sh <port> <folder> [--auth] [--web <build>] [--family] [--samples]` | test server with a **copy** of `data/` (or of `TUTTIPHON_TEST_DATA`), auto-apply and folder watch off, no schedules; `--family` adds a family entry to the copy's configuration, `--samples` a playlist of the first music world and one in the trash for the user account (both e2e). `--auth` turns on sign-in (gives the copy a random administrator password with `localadmin.set_password()` if it has none yet) and prints session cookies for the local administrator and a user account (`--user <account>`) |
| `node tools/screens.mjs --base … --out … [--cookie tuttiphon=…] [--mobile \| --mobile-small] [--light] [--text] [--fresh] [--lang en] '#/…'` | screenshots and console errors per page (`--mobile-small`: a small phone, 360 × 740 – narrow layouts break there first). Without `--fresh` the script sets the browser markers `tuttiphon-tour:<account>`/`tuttiphon-welcome:<account>` so that tour and welcome don't get in the way; with `--fresh` it leaves them out – but both only appear if the account is also not listed in `state/seen.json` of the data copy |
| `npm run test:e2e` | Playwright: every page as administrator and as a user, computer and phone (Pixel 7), without JavaScript or console errors; sign-in page; redirect without a session (`pages.spec.js`); help: guides with page changes, Esc, the sheet behind the (?), search, jumping to a topic (`help.spec.js`); what the AI sound analysis adds – key, tempo source, instruments and themes in the song window, bands that sound alike, instruments and themes in the search, the assistant and the sound editor, a vibe that stands for a theme, smooth transitions, fingerprints and “Same recording twice” – with the server's answers extended in the browser (`page.route`), because the test copy usually has no AI results (`ai-sound.spec.js`); the setup assistant – redirect of a new installation only for administrators and once per session, all steps without saving before “Finish”, “Skip setup”, locked without a connection, the entry under Settings → General – with a new installation played in the browser and every write answered there (`setup-assistant.spec.js`); two pages changing things at the same time (`together.spec.js`); devices for notifications that renew themselves, with a played push service (`push-renewal.spec.js`) |

The browser tests start their own test server on port 8790 (`tests/e2e/setup.js`), warm it up (library,
playlists, “To review”, suggestions – otherwise the first pages would all wait for the NAS at the same time) and delete the
data copy at the end (`teardown.js`). If something already runs on that port, they stop before the first test and leave
it alone. They never trigger anything that writes to Navidrome or the NAS.

Test servers get their own folder for instance registration and the run lock via `TUTTIPHON_SHARED_DIR` – otherwise
they would register as another Tuttiphon instance in the real playlist folder (`.tuttiphon/`). Their playlists go into
their own folder (`TUTTIPHON_SANDBOX`), and they only read Navidrome – applying there cannot reach the real
Navidrome – and send no notifications. In a
Git worktree without `data/`, `tools/testserver.sh` copies the data of the main folder.

**When testing by hand** the same applies: saving in the test copy is harmless, but don't start runs and don't
trigger credentials, accounts, covers or takeovers – that would go to the real Navidrome or the real music.

## Extending

**New page**
1. Create `pages/Name.svelte` (props for route parts), with `<div class="page">` and `<PageHead>` at the top.
2. Add a loader to `PAGES` and the route to the `switch` in `App.svelte` (`lazy('name', props)`); admin pages with
   `admin ? lazy('name') : { C: AdminOnly }` and their name in `ADMIN_PAGES`.
3. Navigation in `shell/Nav.svelte` (both lists, possibly the “More” menu), help topic in `HelpLink.svelte`.
4. Add the route to `tests/e2e/pages.spec.js`.

**New setting**
1. Default value in `app/default_config.json` – `load_config()` adds it to existing configurations. A change that
   existing configurations can't take as they are means raising `CONFIG_VERSION`, and that needs a conversion in
   `config._read()` – there is none ([Data model](02-data-model.md#version-and-damaged-files)).
2. Input in the matching section under `pages/settings/` with `Row`, `Toggle`, `NumInput` …; change, then `changed()`.

**New endpoint**: create it in the server and secure it ([Security](07-security.md), [API](03-api.md)),
call it in the interface via `api()`.
