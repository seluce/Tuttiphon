# Playlists: music world × vibe × person

This chapter describes how a playlist definition in `config.json` becomes a smart playlist (`.nsp`) or a mix (`.m3u`)
in Navidrome: the model behind it, the rules, writing and syncing, taking over handmade playlists, suggestions and
combined search, the scene catalog, covers and images. The HTTP endpoints for this are in [API](03-api.md), all
configuration fields in [Data model](02-data-model.md).

Modules involved: `app/rules.py` (build rules and evaluate them locally), `app/playlists.py` (write files, sync with
Navidrome, takeover, “Keep this mix”), `app/mixer.py` (mixes), `app/feedback.py` (mixes that learn),
`app/fresh.py` (new music in mixes and playlists), `app/selfcheck.py` (self-check after the scan), `app/suggest.py` (suggestions, “To review”), `app/web.py`
(combined search), `app/scenes.py` +
`app/scenes.json` (scenes), `app/covers.py`, `app/images.py`, `app/library.py`, `app/navidrome.py`.

```mermaid
flowchart LR
  UI["Interface<br>PUT /api/config/changes"] -->|"Auto-apply, 8 s"| W
  D["Daily refresh<br>Update everything"] --> W
  W["Step playlists<br>playlists.write()"] -->|".nsp / .m3u"| F[("Playlist folder<br>inside the music folder")]
  W --> S["Step scan<br>Navidrome scan"]
  F --> N["Navidrome reads<br>the files"]
  S --> Y["playlists.sync_navidrome()<br>name, comment, public, owner"]
  Y --> C["covers.refresh_auto()"]
  C --> K["selfcheck.run()<br>check song counts"]
  N --> SY["Music apps"]
```

## The model

A playlist is a combination of **music world** (who plays), **vibe** (what is played) and **person**
(for whom). In the code, music worlds are called `welt` and vibes `stil`.

### Music world (`welt`)

A music world is a group of bands, extended by album series and genres.

| Field | Effect |
|---|---|
| `artists` | bands added by hand; rule per band `is artist` **or** `is albumartist` |
| `scene`, `autoScene` | link to a scene from `app/scenes.json`; with `autoScene: true`, its typical bands belong to the world, plus all bands that `autowelten.py` assigns to this scene (genres, tags, AI style, language, decade) – including ones added later |
| `auto` | created by Tuttiphon itself (date) – see [Intelligence](06-intelligence.md#automatic-music-worlds-appautoweltenpy) |
| `excludedArtists` | bands taken out of the scene (affect only the automatically recognized ones) |
| `albums` | album series: `contains album` (the album name contains the text) |
| `genres` | `contains genre` – every song with this genre belongs to the world |
| `excludeTitles`, `excludeAlbums` | hidden in playlists of this world (`notContains title/album`) |
| `minRating` | minimum rating of the world (0 = none) |
| `minDuration` | minimum length in seconds; `null` = the setting `settings.minDuration` |
| `separate` | “separate world”: stays out of all *All* playlists |

`welt_artists()` returns the bands of a world: first `artists`, then the scene bands (`scene_members()` →
`autowelten.members()`: typical and recognized) without `excludedArtists`. Scene bands can only be determined with the
library (`BuildContext.lib`); without the library only the typical or manual bands count. `auto_artists()` returns the
scene bands that are not already included manually (for the “automatic” display), `scene_artists()` all of them.

The `welt` field of a playlist is either `"*"` (**All**), an ID or a **list** of IDs (several worlds whose rules are
merged into one shared OR block). *All* means: the whole library without the worlds with `separate: true` – for each
such world, its bands are added as `isNot artist`/`isNot albumartist`, its albums as `notContains album` and its genres
as `notContains genre` (`welt_negation()`). Because Navidrome has no “does not start with”, the world block also
includes albums via `contains` – so exactly what the separate world includes drops out of *All*. Bands from the
playlist's `addArtists` get no `isNot` rules (`welt_negation(keep=…)`); the album and genre exclusions still apply to
them.

**Child profile.** For a person with `child: true` (set only by the administrator, never on the family) the children's music belongs to *All*:
`rules.child_worlds()` names the separate worlds that are not negated for them – every separate world except audio
plays & audiobooks (`scene: "hoerspiel"`, `SPOKEN_SCENE`), which do not belong in a music mix. So discovered, album of
the week, own sound, good morning, rediscover and every “All × vibe” playlist of a child include children's songs;
`summary()` names only the worlds still left out. `mixer.settings_key()` adds `{"child": true}` (only when set, so
existing mixes keep their fingerprint), so mixes are picked anew right away. Everyone else's *All* stays as it is.

### Vibe (`stil`)

A vibe describes *what* is played. All criteria are in one OR block (`stil_block()`), filters are added as AND
rules. Keywords (here, of music worlds, `excludeElsewhere`, excluded titles and albums, disliked genres) that contain
letters outside A–Z become one rule per spelling (`spellings()`: as written, lower case, capitals, capital first letter of the keyword or of
every word – “Noël” and “NOËL”), because Navidrome ignores upper and lower case only for A–Z.

| Field | Effect |
|---|---|
| `group` | group in the interface and in suggestions: `Genre`, `Thema`, `Jahreszeit`, `Zeitreise`, `Spezial`, `Klang` (shown as Genre, Topic, Season, Time travel, Special, Sound) |
| `kind` | `normal` or `season` (the aggregate vibe “Right for the season”) |
| `genres` | `contains genre` |
| `artists` | `is artist` (track artists only) – e.g. artists without genre tags that were assigned under vibes |
| `albums`, `titles` | keywords: `contains album` / `contains title` |
| `filters` | AND filters, see below |
| `season` | `["MM-DD", "MM-DD"]` – the period in which the vibe “fits right now”; may span the turn of the year |
| `excludeElsewhere` | `albums`/`titles`/`genres` that are hidden in **all other** playlists – plus the titles that belong to the vibe without a keyword (`vibe_titles()`, see [Structure of an `.nsp`](#structure-of-an-nsp)) |
| `sound` | sound filter (sound vibes only), see [Mixes](#sound-filter) |

| Filter (`filters`) | Rule |
|---|---|
| `years: [from, to]` (only “to” entered: from 1900, for a year before that from 1) | `inTheRange year` |
| `loved: true` | `is loved` |
| `addedDays: n` | `inTheLast dateadded n` |
| `notPlayedDays: n` | `notInTheLast lastplayed n` |
| `neverPlayed: true` | `is playcount 0` (cannot be set in the interface) |
| `minRating: n` | raises the minimum rating (see [Rating](#rating-and-only-the-hits)) |

The groups of the bundled vibes (`app/default_config.json`): **Genre** (genre lists), **Thema** (“Topic”: keywords in
album/title, e.g. dancing, sleep, summer), **Jahreszeit** (“Season”: spring, autumn, Halloween, winter, Christmas with
`season` and `excludeElsewhere`; plus “Right for the season”), **Zeitreise** (“Time travel”: decades via `years`),
**Spezial** (“Special”: Top hits `minRating: 4`, Favorite songs `loved`, Newly added `addedDays: 60`, Not heard in a
while `notPlayedDays: 90` + `minRating: 3`) and **Klang** (“Sound”: Falling asleep, Good morning, Calm & gentle, Good
mood, Danceable, Running wild, Full power, In the background, For listening closely – only with `sound`).

**Season dates.** `season_active()` compares `MM-DD` as text: if `start <= end`, the range is inclusive,
otherwise (e.g. `["11-25", "01-06"]`) “from start or until end”. February 29 counts as February 28, as a day and as a
border – otherwise a winter “until `02-28`” would end a day too early in leap years. `season_soon()` checks today, in 10 and in 21 days
(for suggestions). `active_season_stile()` returns all vibes with an active season except the aggregate vibe itself.

**Right for the season** (`kind: "season"`) builds its OR block from the `stil_block()`s of all currently active
season vibes; their `filters` are not carried over. If no season is active, the placeholder rule
`{"is": {"title": "– no season active –"}}` is used – the playlist is then empty instead of “everything”. The comment
gets “(currently: …)” appended. Because the rules change with the date, the daily refresh rewrites the file as soon as
a season begins or ends.

### Person

Every playlist belongs to a person (`person`, required – `config._validate_owners()`), and every person to a Navidrome
account of its own (one person per account, [Data model](02-data-model.md#personen)). The family is an optional person
of its own with `family: true` and an account Tuttiphon created for it.

| Field | Contribution |
|---|---|
| `user` | Navidrome account that **owns** the playlist. Navidrome evaluates `rating`/`loved` with that account's stars and favorites; mixes pick from that account's point of view (see [Mixes](#person-and-view)) |
| `family` | the family's playlists are **for everyone** (`rules.for_everyone()`): `public: true` in the `.nsp` and in Navidrome, and every account sees them in Tuttiphon. A person's playlists are **private**: only their account in Navidrome, in Tuttiphon that account and the administrators (`rules.build_nsp()`, `auth.visible_playlist()`, see [Security](07-security.md)). Who may change the family's playlists: `settings.familyEdit` |
| `prefix` | prepended to the built name, e.g. `"Kind · "` (the family has none) |
| `likes` | `welten`, `stile`, `artists` – the basis of the [suggestions](#suggestions) |
| `dislikes` | dislikes: `artists` (`isNot artist`/`albumartist`) and `genres` (`notContains genre`) in **every** playlist of the person |

`person_of()` finds the playlist's person (`playlist["person"]`). A definition without `person` – the neutral
view of a page, e.g. the song counts of a music world or of the matrix, a new music world's suggestion or the
recognized rules of a handmade playlist – gets `None`: no one's
dislikes, no child's worlds, no kid-safe mode. `is_family()` tells the family entry; `together_of()` returns the
members of “What everyone likes” – only on the family's playlists and never the family itself.

### Playlist entry

The most important fields of an entry in `config.json → playlists` (complete list in [Data model](02-data-model.md)):

| Field | Meaning |
|---|---|
| `welt`, `stil`, `person` | the model; `"*"` = All or Everything |
| `hits` | “Only the hits” |
| `minRating` | minimum rating; overrides world and vibe |
| `sort`, `limit`, `notPlayedDays` | sort order, maximum number, “not played for” (smart playlists only) |
| `heard` | only songs already played or marked as favorite – “Forgotten favorites” from the [statistics](06-intelligence.md#statistics) page |
| `minDuration` | minimum length; overrides world and setting |
| `addArtists`, `excludeArtists` | single bands added or never included |
| `type: "mix"`, `mix` | mix instead of smart playlist, with [options](#options) |
| `radio` | `{"seed": [Bands], "bands": 25}` – [Radio](#radio) |
| `examples` | `{"like": [songs], "unlike": [songs]}` – [Mix from examples](#mix-from-examples) |
| `sound` | its own sound filter (otherwise the vibe's) |
| `name` | custom name; replaces the built name completely (without prefix) |
| `status` | `aktiv`, `pausiert`, `papierkorb` (active, paused, trash; plus `deletedAt`) |
| `file`, `takeover`, `cover` | maintained only by the server (see below) |
| `rules`, `rulesOp`, `sortRaw`, `limit`, `rulesExtra`, `originalName` | handmade rules taken over unchanged |
| `created`, `source` | creation date, origin (e.g. `handgemacht`, `radio`, `statistik`) |

### Names and description

`playlist_name()` in this order:

1. `name` set → exactly this name.
2. rules taken over (`rules`) → `originalName`.
3. otherwise the person's prefix +
   - radio: `Radio · A & B …` (at most two seed bands, then “…”),
   - mix from examples: `Sounds like “A” & “B” …` (at most two titles, then “…”; German “Klingt wie „A“ & „B“ …”) –
     made from an area of the sound map (`examples.area`, without “but not like”) `Sound map · A & B …` after its
     biggest bands (German “Klangkarte · …”); the worlds and the vibe after it with “ · ”,
   - mix: `Daily Mix · <worlds> · <vibe>` (or Weekly/Monthly; without world and vibe “Everything”),
   - otherwise `base_name()`: without a vibe `<worlds> · All Sorts` (German “Querbeet” – “Mix” is only for real
     mixes) or `<worlds> · The Hits`; without a world only the vibe name; otherwise `settings.namePattern`
     (default `{welt} · {stil}`), for hits with “ (Hits)” after the vibe name. Several worlds are joined with “ + ”.

`describe()` returns the short description `<worlds or settings.allName> × <vibe or Everything>` (radio:
“A and similar bands”; from examples: “songs like “A”, “B” & “C” …, not like “D””, from the sound map: “songs like the
area of the sound map around A, B & C”; mix: “Daily Mix – …, max. 3 per band, renewed daily”). It follows the marker
`Tuttiphon: ` in the comment of every generated playlist. This marker (`config.MARKER`) is how
Tuttiphon recognizes its own files and Navidrome playlists.

`summary()` describes the rules in plain language for the detail page. It derives two lines from the actual
rules:

- **“Without …”** is built from `settings.excludeTitles` plus the `excludeTitles` of the selected worlds
  (`_title_filters_text()`): keywords containing “live” become “live recordings”, “unplugged”, “instrumental” and
  “karaoke”/“playback” become “unplugged, instrumental and karaoke versions”; other keywords appear as
  “titles with “…”” (at most three, then “…”). Without title exclusions the line is missing.
- **“Hidden:”** names all other vibes with `excludeElsewhere` (`albums`, `titles` or `genres`); for
  “Right for the season”, the currently active seasons do not count – as in `build_nsp()`.

In addition:

- **“From ★★★ (or marked as favorite)”** names the effective minimum rating (`_min_rating()`, as in `build_nsp()`):
  the playlist's own, otherwise the one inherited from the music world or `settings.allMinRating` and the vibe's filter
  (see [Rating](#rating-and-only-the-hits)). With “Only the hits”, the hits line appears instead; without a
  minimum rating the line is missing. Where it does not count because hardly any song has stars, the line says “With and
  without stars – hardly any song has stars yet”.
- **“Learns as you listen: …”** appears for mixes as long as `settings.mixLearn` is on ([Mixes that learn](#mixes-that-learn-appfeedbackpy)).

## Rules (`app/rules.py`)

### Structure of an `.nsp`

`build_nsp(cfg, playlist, ctx)` creates the JSON that Navidrome reads as a smart playlist. `ctx` is a
`BuildContext` with the library (for scene bands, radio and the hits threshold) and the date (for seasons).
At the top are `name`, `comment` (`Tuttiphon: …`) and `public` (`true` only for the family's playlists), then an `all` block (all rules must match)
in this order:

| # | Block | Content |
|---|---|---|
| 1 | **Who** | radio: `any` over seed bands + similar bands. Worlds: `any` over all `welt_block()`s. *All*: exclusion of the `separate` worlds. `addArtists` go into the `any` block; with *All* there is none, so `welt_negation()` exempts them from the band exclusion |
| 2 | **What** | `any` over `stil_block()` (for “Right for the season” over the active seasons; with the vibe's learned titles as `is title`) + `filter_rules()` |
| 3 | **Hide topics** | `excludeElsewhere` of every other vibe as `notContains album/title/genre`, its learned titles as `isNot title` |
| 4 | **Dislikes** | the person's `dislikes` and the playlist's `excludeArtists` |
| 5 | **Tidy up** | `settings.excludeTitles` + `excludeTitles` of all selected worlds (`notContains title`), the worlds' `excludeAlbums`, minimum length `gt duration` |
| 6 | **Rating** | `any: [gt rating (n−1), is loved true]` – plus, for smart playlists, the albums of the week with songs the owner never played ([New music](#new-music-in-mixes-and-playlists-appfreshpy)) |
| 7 | **not played** | `notInTheLast lastplayed` from `playlist.notPlayedDays`; with `playlist.heard` also `any: [gt playcount 0, is loved true]` |
| 8 | **present** | `{"is": {"missing": false}}` – always (see below) |

Then `sort` and `limit` (`playlist.limit` › `settings.limit` › 100). `_dedupe()` removes duplicate rules.

**Topics that are hidden everywhere else.** For every vibe except the playlist's own (and except the currently active
seasons in “Right for the season”), its `excludeElsewhere` keywords are added to the playlist as exclusions.
That way Christmas, lantern or lullaby songs appear all year only in their own vibe or in the
season collection – also in mixes and radios.

Songs the keywords miss are learned from the library (`rules.vibe_titles()`, cached per song list and keywords): a
title (compared without case, accents, additions in brackets and “ - Remastered …”) that is on at least two albums of
the vibe (`LEARN_ALBUMS` – albums its `excludeElsewhere` album or genre keywords find) and on at least twice as many of
them as on other albums belongs to the vibe – “Silent Night” on Christmas albums, so also the “Silent Night” on a
Celtic album, in every language without a word list. Its songs elsewhere join the vibe (`is title` in its block) and
are hidden in all other playlists (`isNot title`), with the title exactly as in the file (`rules.in_files()`), as
kid-safe mode does it.
“Hallelujah”, which is on other albums just as often, stays everywhere. A song that another hidden vibe's keywords
find stays there (a lantern song on Christmas compilations remains a lantern song). The queue keeps such songs
together as well (`sonic._vibe_songs()`). The AI's Christmas theme is not used for this: it finds only one Christmas
song in five and takes calm Celtic and orchestral songs for Christmas ([Themes](06-intelligence.md#themes)).

**Live, instrumental & co.** `settings.excludeTitles` (the default includes “(Live”, “Live at”, “Unplugged”,
“Instrumental”, “Karaoke”, “Playback”) applies in every playlist. With several worlds, the `excludeTitles` and
`excludeAlbums` of *all* selected worlds apply to all songs of the playlist.

**Subtitles and album versions.** In the song list, Navidrome appends the tag `subtitle` to the title and `albumversion` to
the album name in brackets (“Song (Live in Paris)”, “Album (Deluxe)”), but its rules compare title and album name alone. For
keywords that are in such an addition, `containing()` therefore also names the tag with its whole text –
`{"isNot": {"subtitle": "Live in Paris"}}`, for a world or vibe `{"is": {"albumversion": …}}` –, at most 200 texts per keyword list
(`APPENDED_MAX`), the most frequent first. Which texts there are comes from `library.added_texts()`; without such tags the
`.nsp` has nothing of it. Locally, such a rule finds the songs whose title or album name ends with the addition.

**Minimum length.** `playlist.minDuration`, otherwise with exactly one world its `minDuration` (or
`settings.minDuration`), with several worlds the minimum over the worlds (each the world value or the setting),
without a world `settings.minDuration`. 0 or empty = no rule.

### Example

Music world “kinder” (two bands, genre “Children”, `separate`, `minDuration: 45`, `minRating: 0`, one title and one
album exclusion) × vibe “Tanzen & Toben” (keywords) for the family “familie” (dislike “Band X”; hence `public: true`); another
vibe “Weihnachten” has `excludeElsewhere`; `settings.excludeTitles` is shortened to three entries here.
Output of `build_nsp()` (example data from a German-language installation; formatted compactly for readability only,
content unchanged):

```json
{
  "name": "Kinder · Tanzen & Toben",
  "comment": "Tuttiphon: Kinder × Tanzen & Toben",
  "public": true,
  "all": [
    {"any": [
      {"is": {"artist": "Band A"}},
      {"is": {"albumartist": "Band A"}},
      {"is": {"artist": "Band B"}},
      {"is": {"albumartist": "Band B"}},
      {"contains": {"genre": "Children"}}
    ]},
    {"any": [
      {"contains": {"album": "Tanz"}},
      {"contains": {"album": "Party"}},
      {"contains": {"title": "Tanz"}}
    ]},
    {"notContains": {"album": "Weihnacht"}},
    {"notContains": {"title": "Jingle Bell"}},
    {"notContains": {"genre": "Christmas"}},
    {"isNot": {"artist": "Band X"}},
    {"isNot": {"albumartist": "Band X"}},
    {"notContains": {"title": "(Live"}},
    {"notContains": {"title": "Instrumental"}},
    {"notContains": {"title": "Karaoke"}},
    {"notContains": {"title": "(Kapitel"}},
    {"notContains": {"album": "Hörspiel"}},
    {"gt": {"duration": 45}},
    {"is": {"missing": false}}
  ],
  "sort": "random",
  "limit": 100
}
```

The same configuration as *All* × “80er” (filter `years`) with “Only the hits” and sort order `beliebt` (most popular):
instead of the world block there is the exclusion of the separate world “kinder”, the minimum length comes from
`settings.minDuration`, and the rating comes at the end. Without the library, the hits threshold is 4 stars because
`settings.allMinRating` is 3:

```json
{
  "name": "80er (Hits)",
  "comment": "Tuttiphon: Alle × 80er",
  "public": true,
  "all": [
    {"isNot": {"artist": "Band A"}},
    {"isNot": {"albumartist": "Band A"}},
    {"isNot": {"artist": "Band B"}},
    {"isNot": {"albumartist": "Band B"}},
    {"notContains": {"genre": "Children"}},
    {"inTheRange": {"year": [1980, 1989]}},
    {"notContains": {"album": "Weihnacht"}},
    {"notContains": {"title": "Jingle Bell"}},
    {"notContains": {"genre": "Christmas"}},
    {"isNot": {"artist": "Band X"}},
    {"isNot": {"albumartist": "Band X"}},
    {"notContains": {"title": "(Live"}},
    {"notContains": {"title": "Instrumental"}},
    {"notContains": {"title": "Karaoke"}},
    {"gt": {"duration": 120}},
    {"any": [{"gt": {"rating": 3}}, {"is": {"loved": true}}]},
    {"is": {"missing": false}}
  ],
  "sort": "-rating",
  "limit": 100
}
```

The last rule `{"is": {"missing": false}}` is in every `.nsp` that `build_nsp()` builds itself (not for
rules taken over unchanged, see below): Navidrome keeps files that no
longer exist (e.g. the old FLAC after the conversion to Opus) as “missing” and counts them in the evaluation
– the music apps leave them out, so the playlist there would be shorter than its limit. Locally (`Library`), `missing` is
always `false` because the song list from Navidrome contains only existing files.

### Rating and “Only the hits”

The minimum rating is `playlist.minRating` if set. Otherwise the minimum of the `minRating` of all selected worlds
(for *All*: `settings.allMinRating`), but at least the vibe's `filters.minRating`. The rule is always
“rating ≥ n **or** favorite” (`any: [gt rating n−1, is loved true]`). Navidrome decides whose stars count:
those of the playlist owner. Where the stars come from (Deezer rating) is described in [Maintenance](05-maintenance.md).

**Without stars to go by** (`rules.no_stars()`) the minimum rating of the worlds and `settings.allMinRating` does not
count – it would leave nothing over but the favorites. That is so when the step `deezer` is not part of
`settings.pipeline` (Deezer gives no stars, `rules.deezer_off()`) or the playlist's account is not to get any (`rules.without_stars()`:
switched off under “Who gets stars?”), and hardly any song reaches the minimum rating
(`Library.few_stars()`): fewer than 15 songs – in a library of more than 1,500 songs fewer than 1 %, in one of less than
150 fewer than every tenth. The stars of the playlist's account count, as in Navidrome (`mixer.owner_lib()`; without a
stored password the stars Tuttiphon once gave it, or if nobody ever got any the average of all accounts). A few stars given by hand, or songs turned down with 1 star, thus do not
empty the playlists again. While Deezer is on, the stars are only not there yet, and the rule stays. The playlist's own `minRating`, the vibe's `filters.minRating` (“Top hits”) and
“Only the hits” are about stars and always count.

**Only the hits** (`hits: true`) replaces the minimum rating with a calculated threshold (`hits_threshold()`),
roughly the most popular third of what would be in the playlist without a rating rule:

1. Base set: all songs that match rules 1–5 (evaluated locally).
2. `at_least(t)` counts songs with a rating ≥ t − 0.25 or favorite; the base count is `at_least(minimum rating)`
   (without a minimum rating: all).
3. Target: `max(min(25, base count), settings.hitsShare × base count)` (default `hitsShare` 0.3).
4. The highest threshold from 5 down to minimum rating + 1 that reaches the target is chosen; otherwise
   minimum rating + 1 – even if only a few songs remain then: “The hits” are never simply all songs. Only if the
   base count is 0 does the minimum rating stay.

Without the library (e.g. when building without Navidrome), `max(minimum rating + 1, 3)` applies. The threshold is
recalculated on every write and stored in the file as a fixed value.

### Sorting

| `sort` | in the `.nsp` | Meaning |
|---|---|---|
| `random` (default) | `random` | Navidrome shuffles anew on every request |
| `neu` | `-dateadded` | newest first |
| `beliebt` | `-rating` | most popular first |
| `vergessen` | `lastplayed` | longest unplayed first |

Mixes have no sort order; their order is set by the [mixer](#selection).

### Rules taken over unchanged

If a playlist has `rules` (takeover “unchanged”), `build_nsp()` builds nothing itself: header (name = `name`, otherwise
`originalName`; comment `Tuttiphon: custom rules (taken over unchanged)`, `public` as for every playlist of the person – `true` for the family) + `rulesOp`
(`all`/`any`) with the original rules + `sortRaw` + `limit` + all other original keys from `rulesExtra`
(e.g. `order`). An order chosen in the editor (`sort`) replaces `sortRaw` and `order`; “As taken over” removes it again. Only [kid-safe mode](#playlists-from-listening) adds something: `{"all": [{<rulesOp>: original rules}, isNot title …]}`.
If only Navidrome can evaluate the original rules, all explicit titles of the library are excluded.

### Local evaluation (`Library`)

Navidrome evaluates the `.nsp` itself. For preview, song counts, matrix, suggestions and mixes, Tuttiphon recomputes
the same rules locally against the song list (`Library.ids()`, `Library.match()`). The class replicates the SQL logic
of Navidrome 0.64 (`persistence/criteria_sql.go`):

| Topic | Behavior |
|---|---|
| multi-valued fields | `artist`, `albumartist`, `genre` are lists (tags/roles); a rule matches if one value matches |
| negations | for multi-valued fields like `NOT EXISTS` (a song without a genre passes `notContains genre`); for columns like `NOT LIKE` (missing value = no match) |
| text | `contains`/`startsWith`/`endsWith` ignore upper and lower case of A–Z only, as SQLite's `LIKE` does (`rules.fold()`): “NOËL” does not contain “Noël”; `is` exact |
| rating | missing = 0 |
| `gt duration` | Navidrome stores seconds with decimals, the API returns them truncated – hence `v + 0.999 > value` |
| date | `inTheLast`/`notInTheLast` compare the date (first 10 characters) with today − n days. As in Navidrome (timestamp > `'YYYY-MM-DD'`), the boundary day belongs to `inTheLast` (date ≥ boundary); the date counts as Navidrome writes it, in its own time zone (checked with 0.65 and 0.66); `notInTheLast` matches songs without a date or with a date before the boundary |
| `filepath` | as in Navidrome, the real file path (`Library._load_paths()` → `library.real_paths()`, native `GET /api/song`); Subsonic only returns a path built from tags. If Navidrome cannot be reached for this, that built path serves as an approximation – for this loaded library. Several libraries in Navidrome each name their paths relative to their own folder: `library._in_music_folder()` finds out with a sample where in the music folder each one lies; songs of a library outside it have no path (and take no part in mixes, lyrics and sound analysis), said once in the server log |

Supported fields: `artist`, `albumartist`, `genre`, `album`, `title`, `filepath`, `year`, `duration`, `rating`,
`loved`, `playcount`, `lastplayed`, `dateadded`. Operators: `contains`, `notContains`, `startsWith`, `endsWith`,
`is`, `isNot`, `gt`, `lt`, `inTheRange`, `inTheLast`, `notInTheLast`. Anything else raises `ValueError` (“is not
supported in the preview”); `is`/`isNot` on `subtitle` and `albumversion` only with the texts Tuttiphon wrote itself (see
[Structure of an `.nsp`](#structure-of-an-nsp)). Rules taken over unchanged are the exception (`rules.matches()`): only Navidrome evaluates
them then, so the takeover, the cards and the playlist page show no song count and no sample, “To review” leaves the
playlist out and the self-check skips it; it is written and compared like any other. Results are cached
per rule (as a JSON key, a bit mask) in the `Library` object; `all` intersects, `any` unites. A rule part is not
tested song by song but looked up in an index of the field's distinct values (value → songs, lowercased text →
songs), built once per field – a band rule takes microseconds, so music worlds with hundreds of bands cost little.
Account lists with the same songs in the same order as the shared list share these caches for the fields that do not
depend on the account (bands, genres, album, title, year, length, date added – not `filepath`, not “in the last n
days”) – see [Statistics](06-intelligence.md#statistics).

**Accuracy.** The shared song list is neutral (see [Library cache](#library-cache-applibrarypy)): read via the admin
account with the average rating as an approximation (`ratings_exact: false`), without anyone's favorites and plays. Preview
and song counts of smart playlists compute on it – Navidrome uses the owner's stars and favorites. Where that would be
plainly wrong – rules on plays or favorites, `needs_account()` –, the owner's own list decides (`mixer.owner_lib()`):
`owner_matches()` for the preview with sample, bands and cover, the counts, the suggestions, “Appears in” of the song window and
the playlists of the band window (the rows shown still come from the shared list, with everyone's average stars), as well as the
fixed copy and the notes about few songs and about playlists nobody listens to. While it is not known (no password), the preview
of a rule on plays counts as if nothing had been played, for one that needs plays or favorites there is none (`count: null`); the fixed copy and the
notes do nothing. Both notes also look at the owner's list before the average stars alone bring them up. Mixes compute from their person's point of view (`mixer.person_lib()`: the song list
of the person's account when its password is stored, `ratings_exact: true`).

**Functions built on this:**

| Function | Purpose |
|---|---|
| `preview()` | name, song count, limit, `nsp`, top artists, cover, main color, sample (with tempo/mood from the sound analysis) and `summary()`. For mixes exactly the current selection (`mixer.pick()`), plus `pool` = size of the pool |
| `count()` | song count of a playlist (incl. sound filter) |
| `too_few()` | are that many songs (< 15) worth a note (“To review”, playlist page, editor, assistant)? Not for formats that may be small (recap, episodes, album of the week, mixtape), playlists whose songs come and go by themselves (`moving()`), a resting playlist or “Right for the season” between the seasons |
| `moving()` | do songs leave a playlist by themselves – once they are played or some time after they were added? New from the favorite bands, `notPlayedDays` on the playlist, `notPlayedDays`, `neverPlayed` or `addedDays` of its vibe, rules taken over with `inTheLast`/`notInTheLast` or on `lastplayed`/`playcount` |
| `matrix()` | song count for every combination world × vibe (incl. *All*/*Everything*, without *All* × *Everything*), without a person (neutral: no one's dislikes; vibes on favorites: `null`, not known); plus the active seasons |
| `similar_artists()` | bands without a world that fit a world by genre (TF-IDF cosine: rare genres count more; ≥ 5 songs; threshold 0.35; a world genre found in the name of a band genre counts at least 0.9) |
| `untagged_artists()` | bands with ≥ 5 songs of which ≥ 80 % have no genre |
| `library_index()` | artists, genres, albums, songs, formats, MP3 albums |

## Writing and sync (`app/playlists.py`)

### Playlist folder

`playlist_dir()` returns the playlist folder from the storage locations (`config.paths()`, see
[Operations](08-operations.md)) – but only if it is **inside the music folder**, because Navidrome only reads playlists there.
Otherwise `<music folder>/00_SmartPlaylists` applies. If the folder is missing, `write()` creates it (provided the music
folder exists).

**Another playlist folder** (setting or `PLAYLIST_DIR`): the next run writes every playlist there and removes its own files from
the folder before; the sync then deletes their Navidrome playlists. For Navidrome these are new playlists with new IDs –
music apps download offline copies again. `managed_playlists.json` remembers the folder, seen from the music folder: if only
the mount point of the music changes, it stays the same. It also remembers the music folder: if that
setting moves up or down while the playlist folder is still the same one on the disk (`Music/00_SmartPlaylists` in `/nas` is
`00_SmartPlaylists` in `/nas/Music`), nothing moves and every playlist keeps its ID (`_seen_from()`). Handmade files stay where they are, and so does the old copy of a
playlist that could not be written yet. While another Tuttiphon reports from the old folder (`.tuttiphon/`, at most 3 minutes old),
nothing is removed there – the next run does it.

On the NAS share, writing happens exclusively with `write_atomic()` (temporary file, permissions explicitly 664,
then rename) and reading with retries (`read_text()`); the rename changes the folder time, so
Navidrome's quick scan sees the change.

### Stable file names

Navidrome identifies playlists by their file path. That is why every playlist keeps its file (field `file`), even when
its name, rules or person change – in Navidrome and the music apps it stays the same playlist (same ID).

`plan()` goes through all active playlists and assigns missing file names:

1. If the extension no longer matches the type (`.nsp` ↔ `.m3u`, e.g. a smart playlist became a mix), `file` is removed
   – a new file is created, and `write()` cleans up the old one (also the handmade original of a takeover it had not
   written yet, after backing it up).
2. If the playlist already had a file before (according to `managed_playlists.json`), it is reused.
3. Otherwise: `settings.filePrefix` (default `Auto – `) + sanitized name + extension, e.g.
   `Auto – Kinder · Tanzen & Toben.nsp`. Invalid characters become `-`, the name is shortened to 180 bytes.
   On a collision with assigned, handmade or foreign files, ` (2)`, ` (3)` … is appended; an existing
   file with the Tuttiphon marker that belongs to no playlist (e.g. after an aborted run) is
   reused.
4. If two playlists name the same file, the one written last (`managed_playlists.json`) keeps it, the other one gets a new one.

The file name is set on the first write and carried into the configuration by the run
(`tasks._step_playlists`) – unless another playlist there has it by now (a deleted one brought back during the run): then the
next run assigns a new one. After that, only the server maintains `file` (see [Fields owned by the server](#fields-owned-by-the-server)).

### `state/managed_playlists.json`

```json
{
  "current": {"Auto – Kinder · Tanzen & Toben.nsp": "kinder-tanzen", "Auto – Daily Mix · Kinder.m3u": "mix-kinder"},
  "ever": ["Auto – Daily Mix · Kinder.m3u", "Auto – Kinder · Tanzen & Toben.nsp"],
  "folder": "00_SmartPlaylists",
  "music": "/music",
  "old": {}
}
```

`current`: file → playlist ID for everything Tuttiphon manages after the last run. `ever`: all files
Tuttiphon has ever written. `folder`: the [playlist folder](#playlist-folder) they are in, relative to the music folder; `music`: that music
folder; `old`: folder before → its files that still have to go. `owned_files()` =
`current` ∪ `ever` ∪ all `file` fields of the configuration. `load_managed()` sets a damaged file aside
(`managed_playlists.defekt-<time>.json`, line in the server log) and coerces wrong types; a file that is briefly not
readable stops the run – an empty list would make the own files look foreign
([Data model](02-data-model.md#managed_playlistsjson)).

**What Tuttiphon may touch** (`_is_ours()`): files in `current`, files with the Tuttiphon marker (`.nsp`: the comment
starts with `Tuttiphon`; `.m3u`: `# Tuttiphon` in the first 400 characters) and taken-over files whose original
is already backed up. Everything else is considered foreign.

### `write()`

1. `plan()` – active playlists with file name and built `.nsp`.
2. For each playlist, generate the content (`render()`: `.nsp` as JSON with indentation 2, mix as `.m3u`). An `.nsp`
   above 90 KB is written without indentation: Navidrome reads only the first 100 KB of one (`NSP_MAX`) and otherwise
   keeps the previous rules. If it is still longer, this playlist counts as an error and its old file stays.
   For mixes, the selection is remembered in `state/mixes.json` and in the mix history (`state/mix_history.json`).
3. Same content as on disk → *unchanged*. Otherwise write – back up first if
   - it is a takeover without a backup (first takeover: original to `backup/`, name in `takeover.backup`), or
   - the existing file is foreign (a foreign file with the same name is never overwritten without a backup).
   Backups are named `backup/YYYY-MM-DD_HHMMSS_<file>`.
4. An error in one playlist does not stop the others (*with errors*). Those left out because an account cannot be read
   right now ([Person and view](#person-and-view)) and those whose file could not be written or removed (folder
   read-only, disk full) make the step end with an error once everything else is written, so the run gets
   [another try](05-maintenance.md#another-try-by-itself). One that cannot be built does not: no further try would
   change that.
   Were playlists written before, and now neither they nor anything else is in the music folder, it is not mounted right now:
   `write()` ends with an error before it writes anything – the files would lie hidden under the mounted folder later.
5. Files from `current` or the configuration that no longer belong to an active playlist and belong to Tuttiphon
   are deleted (“removed from Navidrome”). Foreign files are left alone. If the file belongs to a taken-over
   playlist that Tuttiphon has never written (`takeover.backup` empty), `write()` first backs up the original
   to `backup/` and records the backup in `takeover.backup` – so the file counts as its own and is removed.
   The old file of a playlist whose new one could not be written in this run stays until it is.
6. `managed_playlists.json` is saved even after an error – otherwise the next run would create duplicates.
7. If the playlist folder has changed, the own files (with the marker) in the one before are deleted (`_clear_old_folders()`), except
   those of playlists that could not be written in this run. Never on a test server (`TUTTIPHON_SANDBOX`).

Return value: `written`, `unchanged`, `removed`, `failed` (names), `unread` (how many of the failed ones wait for an
account) and `unsaved` (how many of them the folder refused). If none of the playlists can be built, `write()` raises an
error.
`dry_run` (dry run) writes, backs up and deletes nothing and remembers no mix selection. New file names and
`takeover.backup` are then carried into the current configuration by `tasks._step_playlists()` via `update_config()`.

### When files are written

Playlist files are created only in the `playlists` step of a run (runs: [Maintenance](05-maintenance.md)):

| Trigger | Steps |
|---|---|
| **Auto-apply** after saving the configuration or a takeover | `playlists`, `scan` (“Applied automatically”) |
| “Apply now” (`/api/apply/now`) | `playlists`, `scan` |
| daily refresh, `settings.dailyMode = "playlists"` | `playlists`, `scan` |
| daily refresh, `dailyMode = "alles"` / “Update everything” | all configured steps (`settings.pipeline`), provided `playlists` is one of them |
| folder watch, if classification may assign new bands by itself (`analysis.classify` = `auto`, or `suggest` with `analysis.autoNew`) | `playlists`, `scan` after `analyse` – newly classified bands thus go straight into the playlists of their music world |

Without this classification, the folder watch starts no `playlists` step, but it does start `scan` – and with it the sync
([Maintenance](05-maintenance.md#folder-watch)). If the daily refresh cannot start (something is already running,
or another instance is working), the schedule tries again in the next minute.

**Auto-apply** (`web.AutoApply`, switch `settings.autoApply`, default on): every save of
the configuration and every takeover schedules a run in **8 seconds**; saving again postpones the time.
When it fires: if no run is in progress, the last one did not fail and `pending_count()` says there is nothing to do (no
playlist in the state *neu*, *geändert*, *scan* or *entfernen*, no orphaned files) → nothing. If a run is in progress, something is pending and
the run has only pausable steps left (`flac`, `lyrics`, `cover`, `analyse`, `deezer` – e.g. the night analysis),
`RUNNER.pause_for()` pauses it briefly: first “Applied automatically” runs, then the rest as “… (continued)”
([Maintenance](05-maintenance.md#short-pause-for-an-apply-pause_for)). If the current run still writes playlists itself
(or nothing is pending during the run) → again in 30 s. If the lock against other instances prevents a start → again in 20 s. If Navidrome is
unreachable → again in 60 s. If the run itself fails, it is tried again after 2, 5, 15 and 60 minutes
([Maintenance](05-maintenance.md#auto-apply)). Starting a run manually cancels the scheduled time only if it writes the playlists
and scans itself, and “Apply now” does so, each once its run has actually started or the pause is registered (if the start
fails, the scheduled time remains); “Apply now” also pauses a pausable run. The remaining seconds are in `/api/task` under `auto.due`,
waiting for a running run as `auto.waiting`.

### Sync with Navidrome (`sync_navidrome()`)

Runs in the `scan` step after the Navidrome scan, via Navidrome's own REST API (`NativeApi`, admin access). In a
dry run (`dry_run`), scan and sync are skipped entirely.

1. `navidrome_index()`: Navidrome playlists whose file is in the playlist folder (the name of the
   parent folder is compared; what is left in a folder used before does not count, even one of the same name), as file
   name → playlist.
2. For each active playlist, the target values `name`, `comment`, `public` (`true` only for the family's) and – if the
   person's account exists in Navidrome – `ownerId`. Only differing fields are set via `PUT /api/playlist/{id}`. If
   the account does not exist, a warning appears in the log (“User '…' does not exist in Navidrome”) and the
   playlist stays with its current owner. If setting the values fails for a playlist (`NavidromeError`), the log reports “⚠ …: not
   updated in Navidrome”, and the sync continues with the others.
3. If a playlist is missing in Navidrome (e.g. deleted there by hand), its file gets a new modification time
   (`os.utime`) so the next scan reads it in again. The step then starts a second, quick scan
   and syncs again; it only counts as successful if nothing is missing afterwards.
4. Navidrome playlists from the folder that belong to no active playlist, belong to Tuttiphon (file in
   `owned_files()` or comment with the marker) and whose file no longer exists are deleted in Navidrome.
   If that fails, “⚠ …: not removed from Navidrome” appears in the log, and it continues with the next one. The same goes for
   those of a playlist folder used before (`_drop_old_playlists()`); what could not be deleted there stays noted under `old`.
5. Then `covers.refresh_auto()` renews designed covers (see [Covers](#covers-appcoverspy)).
6. Finally, the self-check (`selfcheck.run()`) checks whether Navidrome shows as many songs for each playlist as
   Tuttiphon expects – deviations appear under “To review” ([Maintenance](05-maintenance.md#self-check)).

**Why the owner must be set.** Navidrome creates a playlist file it reads in – including one that is read in again
after deletion – as a playlist of the first administrator, not of the account it is meant for.
But Navidrome evaluates rules on `rating` and `loved` with the owner's stars and favorites. On later
scans, Navidrome no longer takes name, comment,
visibility and owner from the file but keeps the values from its database. That is why
Tuttiphon sets these four fields via the API after every scan; the file only provides the initial value.

### States

`status()` returns a state (`state`) for each playlist for the interface. The Navidrome data in it is
at most 20 seconds old (`api_playlists()` is cached accordingly). It only picks mixes if they are active
and not resting – once; the selection also serves the file comparison (`file_state(…, order=…)`); for paused,
resting or deleted mixes the pool size counts (at most `mix.size`).

| State | Meaning |
|---|---|
| `aktuell` (up to date) | file matches (for `.nsp` compared without `name`/`comment`/`public`), playlist is in Navidrome, name, visibility and owner match |
| `neu` (new) | no file yet |
| `geändert` (changed) | file content differs (for mixes: today's selection is a different one), file unreadable, takeover still without a backup, or name/visibility/owner differ in Navidrome |
| `scan` | file matches, but Navidrome does not know the playlist yet |
| `entfernen` (remove) | paused, in the trash or out of season, but still in Navidrome, or its own file still exists |
| `ruht` (resting) | its season is over: not in Navidrome until it begins again – from when on is in `back` ([Seasonal playlists](#seasonal-playlists-rest)) |
| `pausiert`, `papierkorb` (paused, trash) | removed from Navidrome, the definition stays in the tool |
| `fehler` (error) | rules cannot be built (e.g. world or vibe deleted); message in `error` |

If Navidrome is unreachable or does not answer within 15 s (after that not asked again for a minute,
`playlists.quick_api()`, `navidrome.silent()`), the Navidrome checks are skipped (the message is then in
`navidromeError`; `GET /api/playlists` gives users only `true`/`false` there, never the message). In addition,
`status()` returns `orphans`: files from `current` that belong to no active playlist but still exist.

**Files that belong to nobody** (`strays()`): files with the Tuttiphon marker that neither `current` nor a playlist of
the configuration knows – playlists made after the backup that was restored (or written by another Tuttiphon with the
same folder, so nothing removes them by itself). They stay in Navidrome without being updated and do not count as
pending. “To review” names them; “Remove” (`POST /api/strays/remove` → `drop_strays()`) enters them in `current`: from
then on they are orphaned files, which the next run removes. A new playlist with the same name and kind goes on with
such a file (`plan()`).

### Rename, pause, delete, duplicate

These actions only change the configuration (interface → `PUT /api/config/changes`); the next run does the rest.

| Action | What happens |
|---|---|
| **Rename** | `name` changes → new content in the **same** file → the sync sets the name via the API |
| **Pause** | `status: "pausiert"` → `write()` deletes its own file (a takeover that was never written only after backing up the original) → the sync deletes the Navidrome playlist. The definition stays; “Reactivate” writes the same file again, and Navidrome creates the playlist with a new ID |
| **Trash** | like pausing, plus `deletedAt`; “Restore” removes `deletedAt` again |
| **Delete permanently** | the entry disappears from the configuration; a file that still exists is in `current` and is removed on the next run |
| **Pause from “To review”** | `pause`/`pauseAll`: playlists from which no song has played on any account for 90 days (`suggest.unused_playlists()` – only once the recap has been counting the account of its person that long, up to the last 14 days (`COUNTED_DAYS`; the family's playlists: every person's account – `rueckblick.counted()`, also plays from the Navidrome plugin), only for playlists that old, judged by the songs their owner gets, never for seasonal playlists, “Right for the season” and those that lose their songs by themselves, `rules.moving()`), with “Undo”; duplicate playlists of the same person with exactly the same selection are reported by `duplicate_playlists()` – all fields that select or order are compared (`suggest.CONTENT_FIELDS`, lists regardless of order) |
| **Empty trash** | on the Playlists page: like “Delete permanently” for all playlists the trash currently shows (with filter by person and search; users only their own), after a confirmation and with “Undo” (`purgeAll()`) |
| **Duplicate** | only in the interface (“What everyone likes” only for administrators): copy without `file`, `takeover`, `cover`, `deletedAt`, with a new ID and the name “… (copy)”, for your own person (`myPerson()`; administrators without one: `defaultOwner()` – the family, otherwise the first person) – gets its own file |
| **Undo** | restores the previous state including `file`; the playlist ends up in its old file again. The `cover` comes from the server, which remembers a deleted playlist for ten minutes (`config.recently_deleted()`, in memory) – and so do, when a user brings one back, the rules of a taken-over playlist and the people of “What everyone likes” ([Security](07-security.md#writing-merge_user_changes)). Refused by the server, “Undo” says so instead of “Undone” |

### Fields owned by the server

`config.merge_server_fields()` protects the fields `file`, `takeover` and `cover` when saving from the interface:
for existing playlists, the server's state always applies; `cover` from the interface is discarded (a playlist brought back
by “Undo” within ten minutes gets the one it had, if it still belongs to the same person). Only for
new playlists (or playlists brought back via undo) is `file` taken from the interface – only a plain
file name that no other playlist uses and that is not a handmade file in the playlist folder
([Security](07-security.md#playlist-file-names)). `file` and
`takeover.backup` are written back by the `playlists` step; `cover` is set only by the cover endpoints and the sync.

### Taking over handmade playlists (`takeover`)

`handmade()` lists `.nsp` files in the playlist folder that are not in `owned_files()` and carry no Tuttiphon marker
(broken files appear with empty content). As in Navidrome a file may contain comments (`//` up to the end of the line,
`/* … */`; `read_nsp()`). They appear under “To review”; they are only touched
after a takeover. Handmade `.m3u` files are not recognized.

Without readable rules (neither `all` nor `any` holds one, the file is damaged or cannot be read right now) preview and
takeover are refused, file and configuration stay as they are.

`takeover_preview()` shows the song count of the original rules (local; `null` if they cannot be recomputed) and
a guessed mapping. `takeover(cfg, file, mode, person=…)` creates a playlist entry (ID from the name, `person` = the one
in the request (`POST /api/takeover`, body `person`) – the interface sends none, then the signed-in administrator's
own person, otherwise the family, otherwise the first person (`web._default_person()`); without any person `400` “Please add a person first –
every playlist belongs to one.” –, `file` = the existing file, `source: "handgemacht"`, `takeover: {original, date,
backup: null}`). In Navidrome the next sync gives it the owner and visibility of that person (the family's: public):

| Mode | Result |
|---|---|
| `unveraendert` (“Take over unchanged”, default) | `welt`/`stil` = `*`, original rules in `rules`/`rulesOp`, `sortRaw`, `limit`, `originalName`, other keys in `rulesExtra` |
| `baukasten` (builder) | `guess_mapping()` maps world × vibe (+ `minRating`, `limit`); if that fails, it is silently taken over as `unveraendert` |

`guess_mapping()`: if the rules contain `is artist`, the world is the one with the largest share of these bands in its
manual `artists` (at least 50 %, otherwise no mapping); without such rules *All*. Vibe = the first one
(except the aggregate vibe and sound vibes, which only exist as mixes) whose name occurs in the playlist name or whose album keywords (only for vibes
with `excludeElsewhere.albums`) are in the `contains album` rules; otherwise the one with the largest genre overlap
(≥ 50 %). If world and vibe both remain `*`, there is no mapping. `minRating` = largest `gt rating` value + 1 (at most 5).
Handmade rules may hold anything: a number instead of text counts as text, what cannot be used (`null`, an object) is
left out – one odd file must not stop the suggestions, which ask for the mapping of every handmade playlist.
The same function serves “Switch to the builder” in the editor (`/api/mapping`).

The file and the Navidrome playlist stay the same. On the first write, `write()` backs up the original to
`backup/` (until then the state is `geändert`), after that the file carries the Tuttiphon marker. If the playlist
is paused or moved to the trash before Tuttiphon has ever written it, `write()` likewise backs up the original
before removing the file. Only the server creates takeovers: `auth.merge_user_changes()` never accepts the fields
`rules`, `rulesExtra`, `sortRaw`, `takeover` and `originalName` from users – existing playlists
keep the server's state, new ones lose them. Only a copy (“Duplicate”, “Copy for me”) keeps its rules: a playlist the
user sees has exactly the same ones (`auth.keep_known_rules()`; the preview does the same).

### “Keep this mix” (`snapshot()`)

Saves the current selection as a normal, fixed Navidrome playlist – without a file, without an entry in the configuration.
On the playlist page it is in the “…” sheet: “Keep this mix” for a mix, “Save as fixed playlist” for a smart
playlist ([Interface](09-interface.md#playlist-page-and-playlist-cards)).

- Mix: the current mix selection. Smart playlist: all matching songs (local, on the song list of the owner's account),
  with sorting by `dateadded`/`rating`/`lastplayed` in that order, otherwise random; at most `limit`. Without the
  account's list (no password) the shared one serves – except for rules on plays or favorites: then the copy is refused.
- Name `<name> – <month> <year>`, e.g. “Kinder · Tanzen & Toben – Oct 2026”.
- Created via Subsonic `createPlaylist` (admin, POST with all song IDs), then comment
  (“Saved mix from …”), `public` (as the person's playlists: `true` only for the family) and owner (the person's
  account) are set via the native API.

The comment does not start with the marker, and the playlist has no file in the playlist folder – Tuttiphon never
touches it again.

## Mixes (`app/mixer.py`)

A mix (`type: "mix"`) is a fixed selection that Tuttiphon compiles itself and writes as `.m3u`.
Between renewals the list stays the same – good for offline playlists in the music apps. The rules
(world, vibe, person, dislikes etc.) are the same as for smart playlists: `build_nsp()` determines the pool, the
mixer picks from it.

### Options

`options()` = `DEFAULTS` overridden by `playlist.mix`:

| Key | Default | Meaning |
|---|---|---|
| `size` | 50 | number of songs (at least 5) |
| `perArtist` | 3 | at most this many songs per band; 0 = no limit |
| `perAlbum` | 2 | at most this many per album; 0 = no limit |
| `flavor` | `ausgewogen` | `ausgewogen` (balanced), `hits` (mostly the hits), `entdecken` (mostly unknown songs), `geschmack` (“Your sound”: the person's taste decides – weight factor cubed; the only mix allowed to be “All × Everything”) |
| `avoidRecent` | 7 | songs played recently (in the last n days) only rarely, and the length of the break below; 0 = off |
| `every` | `day` | `day`, `week`, `month` (missing/`null` = `day`) |
| `minutes` | – | fixed length in minutes instead of `size`: `select()` takes songs until the total length is reached (at most 500) |
| `salt` | – | random addition from “Reshuffle” |

**Taste:** if the person's account has a stored password and `settings.mixLearn` is on,
`pick()` multiplies the weight of every song by `taste.factor(similarity)` = 0.6 … 1.4 – songs that sound like what the
person likes to hear (sound, the band's AI style) come up more often ([Intelligence](06-intelligence.md#taste-per-account-apptastepy));
with the AI's sound vectors half of it is the [sound taste](06-intelligence.md#sound-taste-appsoundtastepy) of the
account, in “Your sound” 70%.

### Mix day and period

`mix_day()`: the mix day changes at the time of the daily refresh (`settings.dailyAt`, default 05:30), not
at midnight – otherwise all mixes would be “changed” at night. With `dailyMode = "aus"` (off) it changes at midnight.
It never goes back: if the time is set to later in the day (or the refresh is turned on before it), the day stays today as
soon as `state/mixes.json` holds an edition of today – otherwise yesterday's selection would return to Navidrome.
`period_start()` turns it into the first day of the period: the mix day, the Monday of the week or the first of the month.

### Selection

`select()` returns the song indices in playback order:

1. **Remembered selection.** If `state/mixes.json` contains the same period and the same
   fingerprint (`settings_key()`) for this playlist, exactly that selection is used (`mixer.kept()`, before anything is
   weighed) – for the whole period: what was
   played from it since (“Discovered”), a star Deezer set anew or a sound measured since do not change it; only a song
   no longer in the library, rated 1 star by hand since (`_never()`) or taken out by kid-safe mode (`rules.rude()`, when
   `rules.kid_safe()`) leaves it (`select(…, keep=…)`). So the file in Navidrome and the state on the page stay
   “current” until the next edition. Only when more than half of its songs are no longer in the library (deleted, new
   IDs), a new selection is made at once (`_still_there()`, also for album, mixtape and next episode) – otherwise a
   monthly mix would consist of a handful of songs for weeks. If the library now gives fewer songs than the mix had, the
   new selection is written but not remembered: when the songs come back (a disk connected again), so does the old one.
   And the very first stars of a library let every mix be [chosen anew](05-maintenance.md#accounts-for-the-stars).
   That way the mix stays stable over the period, and preview and Navidrome show the same thing. Only writing
   remembers a selection (`pick(…, keep=True)`): what the page, the preview or the editor look at stays in memory
   (`mixer._looks`, as long as the song list and the settings are the same) – trying something in the editor without
   saving changes nothing in the written mix.
2. **Randomness with a fixed seed.** Seed `<period start>|<playlist ID>|<salt>`; every song gets its
   own random value from `sha1(seed|song ID)`. So a new album does not shift the whole selection.
3. **Weighted order** following Efraimidis–Spirakis: key `log(u) / weight`, sorted in descending order.
4. **Songs new to the account** ([New music](#new-music-in-mixes-and-playlists-appfreshpy)): first a share of the
   selection (`fresh.share()`, usually 30 %) from them – at most 2 per band (`NEW_PER_ARTIST`) and 1 per album; with
   `minutes`, the same share of the time, and no new song longer than that share or a quarter of the length (a long
   live recording would otherwise fill the mix alone). Then the rest from the pool; if the pool is too small for the
   size, more of the new ones fill it up.
5. **Limits.** Take songs in order as long as the band (`_main_artist()`: album artist, for compilations the
   track artist) and the album have not reached their limit, until `size` is reached. Every recording once: a song of
   the same title and band with about the same length (± 4 s, `sonic._Seen`) – on a best-of, remastered – is skipped.
6. **Order.** With `settings.smoothTransitions` (default on) and without an arc (see below), `smooth()` orders the
   new selection so that one song leads into the next – similar sound, close tempo, compatible key, similar energy
   ([Intelligence](06-intelligence.md#smooth-transitions-in-mixes)); never the same band twice in a row. If fewer
   than half of the songs have a sound vector or a key from the AI (or the setting is off), **spread** (`spread()`)
   orders as before: greedily always the band with the most remaining songs, but never the same as the previous
   one; within a band the weighted order is kept. The songs new to the account come evenly spread between the others
   (`mixer._ordered()`: the k-th song is a new one as soon as k × new ÷ size is due), after a familiar first song – who
   only hears the first dozen gets to know some of them too. A remembered selection (step 1) keeps its order –
   switching the setting applies from the next period.

**Weights** (`weight()`, r = own rating, otherwise the average; favorite = marked in Navidrome):

| Flavor | Weight |
|---|---|
| `ausgewogen` | 1 + 0.6·r + 2 (favorite) |
| `hits` | 0.15 + 0.5·r² + 3 (favorite) |
| `entdecken` | 1 + 2 (never played) + 0.8 (r ≤ 2) − 0.5 (r ≥ 4) + 0.5 (favorite) |

With `avoidRecent`, the weight is multiplied by 0.08 if the song was played in the n days before the start of the period (first mix day at the
time of the refresh), and what was in one of the account's mixes lately takes a break, heard or not (`fresh.rested()`,
see below). Plays **after** that start (UTC comparison with Navidrome's `played`)
do not count yet – otherwise just listening would change today's selection. Minimum weight 0.01. If
`settings.mixLearn` is on, `pick()` first removes the songs rated 1 star by hand from the pool, and `select()`
multiplies the weight by the song's learned factor (see [Mixes that learn](#mixes-that-learn-appfeedbackpy)).

`settings_key()` is a fingerprint of everything that determines the selection: `welt`, `stil`, `person`, `hits`,
`minRating`, `addArtists`, `excludeArtists`, `mix`, `type`, `rules`, `rulesOp`, the definitions of the selected worlds
and the vibe – without `name`, `icon`, `color`, `description` and `group`, so renaming or a new icon does not
reshuffle the mixes –, the person's account and dislikes, the settings `minDuration`, `allMinRating`, `excludeTitles`,
`hitsShare` and – only if set on the playlist – the playlist's `radio`, `examples`, `sound`, `minDuration`, `notPlayedDays` and `heard`
(so the fingerprint of mixes without these fields does not change). Also only when it is so: that Deezer gives no stars
([the minimum rating may not count then](#rating-and-only-the-hits)). If any of this changes, a new selection is made
immediately. `state/mixes.json` contains, per playlist ID,
`{"day", "key", "ids"}` – for “Album of the week”, “Mixtape of the week” and “Next episode” also `albums`, the number
of candidates, so a remembered selection reports the right pool, for the mixtape also `seed` – and is trimmed to
existing playlists on writing.

**Reshuffle** sets a new `mix.salt` in the interface – this changes seed and fingerprint, and
the next run writes a different selection.

### Person and view

`person_lib()`: the shared song list of the library cache is neutral (average ratings, nobody's favorites and plays), so the mixer loads
the song list from the point of view of the mix's person's account (`stats.songs_for()`: its stars, favorites, plays;
read again only when something happened in the account) – the family's too, with the password stored when it was set up. Without a stored password for
the account, or with one Navidrome refuses, it uses the shared list. If the account cannot be read right now (timeout,
an error), the list still in memory serves; without one, a run chooses nothing new (`mixer.unread()`, asked before
writing): a mix without a selection for this period (or with most of its songs gone), a recap, a smart playlist due for its [new albums](#new-music-in-mixes-and-playlists-appfreshpy)
and “New from the favorite bands” keep their file, nothing is remembered. The selection is then mapped back to the indices of the shared list.

### Mixes that learn (`app/feedback.py`)

Mixes learn locally from listening, per Navidrome account of the person. Switch: `settings.mixLearn` (default on;
Settings → Playlists, card “Mixes that learn”). If it is off, none of this has any effect – the history is still
kept.

| Signal | Source | Effect |
|---|---|---|
| skipped | mix history + the account's daily play increments (recap, `state/plays/<account>/`) – or, with the Navidrome plugin, live: a song left within 30 s for another one | weight drops, recovers over time |
| played | the same – live: every scrobble | partly offsets skipping |
| 1 star by hand | the account's star in Navidrome (e.g. given in a music app) that was not set by the Deezer rating (rules below) | the song no longer appears in this person's mixes |

**Remembering.** `mixer.remember()` calls `feedback.record()` when writing the `.m3u`: start of the period, `every`, account
and song IDs go to `state/mix_history.json` – per mix the last 12 periods (`KEEP_PERIODS`); of the family's mixes
also every period of the last 120 days (`listen.KEEP_DAYS`), so that they are recognized in the live plays (below).

**Evaluating.** Before writing, the `playlists` step calls `feedback.learn()` and `forget_removed()` (not in a
dry run; an error there does not stop the writing, it appears in the log as “⚠ Learning from mixes: …”). `learn()`
takes every period not yet evaluated whose last day is before today:

1. The account needs recap counter snapshots that started before the beginning of the period (`since`). If they are missing,
   the entry waits – up to 14 days after the end of the period, then it is discarded (e.g. no password for the account).
2. Only once a counter snapshot from 04:00 on the following day exists (`at`) are the plays of the last day final;
   until then the entry waits. Counter snapshots are taken daily from `dailyAt`, at server start and when viewing the
   recap ([Intelligence](06-intelligence.md#recap)).
3. Played = songs of the mix with plays in the period (`rueckblick.plays_between()`; whether from the mix or elsewhere,
   Navidrome cannot tell). If fewer than 3 were played (`MIN_HEARD`), the period says nothing and is only marked as
   done.
4. **Played in order?** Of the positions up to the last played song, at least half must have played
   (`SEQUENTIAL` = 0.5). Otherwise listening was shuffled or limited to single songs (e.g. from albums) – skipping
   cannot be detected then, and the period is only marked as done (without `s` and without `p`).
5. Otherwise every song **before the last played one** that did not play counts as skipped: the last day of the period
   goes into its list `s` (at most 10 entries) – at most one mark per song and week: if the last mark
   is less than 7 days old, no new one is added (daily mixes repeat songs). Every played song gets
   `p + 1`.

The result is stored per account in `state/feedback/<account>.json`; the log reports “Mixes learn: n periods
evaluated – k× skipped, m× played.”

**Live plays** (the Navidrome plugin as scrobbler, `app/listen.py`): Navidrome hands every start (“now playing”),
every play (scrobble, with the time it started or, depending on the player, ended) and the players' reports (state,
position, player) to the plugin, which passes them to `POST /api/sonic/listen` ([API](03-api.md#navidrome-plugin)) – only for accounts with a person in
Tuttiphon that are not blocked. `listen.skips()`: per player from its reports – a song that gave way to another one
before 30 s (`SKIP_SECONDS`; the furthest position reported or the time until the next song, whichever is more) and
was not scrobbled counts as skipped on that day. Not a skip: a moment of another song between two parts of the same
song (under 5 s, `SHORT_PIECE` – a cross-fade, a report arriving late), going back to the song before (“previous”),
the first song on a player after a pause of 30 minutes (`IDLE_SECONDS` – a resumed queue), a short track left less
than 5 s before its end (the limit is then its length − 5 s, at least 3 s). Without reports from the starts of the
account near the beginning of a song (position up to 15 s, `START_SECONDS`; two devices playing at once on one account
can look like a skip there). `factors()` adds
these skips like the marks of the mix history (half-life 60 days) for every song, not only mix songs, and every live
play makes up for half a skip (`_live_effect()`, cached per account, day and state of the live files). A mix period
with live plays of the account is only marked as done in `learn()` – no guess from the mix history, nothing counts
twice.

**The family's mixes on a person's own account** (`listen._runs()`): Navidrome does not say from which playlist a song
comes, so Tuttiphon recognizes it by the order – at least 3 songs in a row (`RUN`) in the order of an edition of one of
the family's mixes (its song IDs in the mix history, editions of that day and the day before; the next song at most 3
places on, `RUN_GAP`, e.g. after songs skipped before they started), per player from its reports, otherwise from the
starts. Such a stretch belongs to the family: its skips and plays go into the family's `factors()`
(`listen.family_summary()` – the family's own account plus the stretches on the people's accounts, cached with
`listen.stamp_all()` and `listen.family_key()`), not into the person's (`listen.summary()` leaves them out). The same
for the taste (`taste.recent_plays()`: the person's recent plays and play counts minus them, the family's plus them –
`listen.family_shift()`), the listening clock (`listen.moments()` without them, the family's with
`listen.family_moments()`), “Next episode” of the family (`listen.family_events()`) and how much the family's mixes are
listened to (`usage()`). The recap and the statistics keep everything – the person did listen. Shuffled, or
something of one's own (an album, a band, a playlist of one's own): the person's as before. Smart playlists are not
recognized – Navidrome chooses their order, and an album of the same music would look the same.

**How much a mix is listened to** (`feedback.usage()`, read only, also with `mixLearn` off): the same finished and
counted periods of the mix history (rules 1–2 above, without waiting or discarding) – per mix the number of editions
(`periods`), those with at least `MIN_HEARD` = 3 of their songs played in their period (`heard`), songs and played
songs over all of them (`songs`, `played`), the days covered and the first day of the last edition heard (`last`).
Songs played elsewhere in the period count too. Shown on the playlist page (“Is it listened to?”, `GET /api/playlist` →
`usage`, only for own playlists and administrators); a mix whose finished editions cover at least 12 days
(`UNHEARD_MIX_DAYS`) without a single played song gets the hint “Nobody listens to …” with “Pause” under “To review”
(`suggest.playlist_tidy_items()`, key `unheard-mix|<id>`, not for seasonal vibes and not if the 90-day hint already
names it). Everyone can play the family's mixes on their own account, but only live plays tell that a song came from
one: without them a mix of the family gets the hint only if every person's account was counted in that time and none of
them played one of its songs (`suggest._maybe_heard()`).

**Applying.** `factors(account)` computes per song (cached until the file or the day changes):

```text
effective = Σ 0.5^(age of the skip in days / 60)  −  0.5 × p
factor    = 0.55^min(effective, 4)      only if effective > 0.05, otherwise 1
```

A fresh skip lowers the weight to 0.55; after 60 days it only counts half (`HALF_LIFE`). Devaluation never goes
below 0.55⁴ ≈ 0.09 – a song should only disappear completely with 1 star.

`manual_dislikes()` returns the songs the account rated 1 star **by hand**. An own star of 1 counts as
by hand if

- the Deezer rating never rated the song (no entry in `state/deezer.json`), or
- it set something other than 1 for this account or did not rate this account at all (field `u` of the entry).

Entries without accounts in `u` do not say who got which star; there the star counts as
automatic – otherwise machine-assigned 1 stars would drop out of the mixes for good. This only works if the song list
contains exactly this account's stars (`person_lib()` with a stored password); the shared list (average ratings)
excludes nothing.

Because the selection of a period stays remembered (`state/mixes.json`), what was learned – and also switching
`mixLearn` – only takes effect in the next newly compiled mix. For mixes, `summary()` shows “Learns as you listen: skipped songs
come up less often, songs rated 1 star by hand not at all”.

### New music in mixes and playlists (`app/fresh.py`)

Mixes and smart playlists take the better known songs of their music worlds (minimum rating, `allMinRating` or the
world's `minRating`). A world of a dozen bands has played all of those after a few weeks, while most of its songs never
get a turn – measured on a library of 23,000 songs: a world of 15 bands had 182 songs from 3 stars and 1,837 in all; a
daily mix of it held 78 % of the songs of the week before, and after two months hardly anything new.

**What is new to the account** (`fresh.heard()`): the songs it played by Tuttiphon's count and live
(`sonic._played()`), with the account's own song list also Navidrome's counters; for the family also its mixes heard on
the people's accounts (`listen.family_summary()`), for “What everyone likes” also what the members played. With fewer
than 20 known songs (`KNOWN_MIN`) nothing counts as new – a new account first gets the known songs. Every recording
counts once: a song the account knows under another name (“(Remastered)”, the same title and band on a compilation,
± 4 s – `sonic._Seen`) is not new (`fresh.unknown()`).

**Mixes.** `fresh.share()` = 30 % (`SHARE`) of the selection, 60 % for “mostly lesser-known songs” (`entdecken`).
None for “Only the hits”, “mostly the hits”, “Your sound” (it takes from the whole library and prefers songs never
played anyway), sound filters with `schlaf`/`ruhig`, vibes with the filter `minRating`, `loved` or `notPlayedDays`,
`notPlayedDays` or `heard` on the playlist, rules taken over unchanged and playlists without a person. The candidates
(`fresh.candidates()`): the mix's own rules without its inherited minimum rating (a `minRating` set on the mix itself
stays), plus the songs by up to 25 similar bands (`NEAR`) outside its worlds – `classify.radio_artists()` of up to 30 of
its bands (`SEEDS`), the most played by the account first; not for separate worlds (children's music keeps to itself),
not for radios and mixes from examples, never bands of `excludedArtists` and always with the rules of *All* (separate worlds, dislikes, hidden
topics, kid-safe mode). Weight: (0.5 + 0.25 × stars) × 1.5 for a band the account never heard (`NEW_BAND`) × the taste
cubed (as “Your sound”). The person's “New songs in the queue” (`newEvery`) is only for the plugin's answers.

**How many** (`fresh.learned()`, only with `settings.mixLearn`): the songs of the account's mixes that started in the
last 56 days (live plays, `listen.judged()`, against the editions of the mix history with their `new` list) and the
songs the smart queue brought (`nextsong.received()`) – are those new to the account skipped more often than the
others? `nextsong._effect()` with at least 100 songs and 15 skips, only what is clearly more than chance: the share is
multiplied by 0.5 … 2 and stays between 15 and 50 % (`LEAST`, `MOST`). Worked out once per account and day.

**A break** (`fresh.rested()`, only with `avoidRecent`): every song in an edition of one of the account's mixes that
started before this one gets the weight factor 0.08 (`PAUSE`), back to 1 over 12 days for a daily mix, 56 for a weekly
and 180 for a monthly one (`PAUSE_DAYS`) – with `avoidRecent` 7 (`PAUSE_FOR`, the default); the span grows and shrinks
with it: × 2 for 14 days, × 30/7 for 30, × 3/7 for the 3 days of “Good morning” and “Good night”. Counted from the end of
that edition; editions of the same day do not count,
so the order of writing does not matter. A weekly “Discovered” and a daily mix thus do not offer the same songs in the
same week.

**“Discovered for you”** (`unheard`) takes the whole library: without a `minRating` of its own the inherited minimum
rating does not apply (`rules._min_rating()`, only a vibe's filter would), every recording once, and bands the account
never heard come 4 times as often (`DISCOVER_BAND`).

**Smart playlists** (`fresh.albums()`, `fresh.grows()`): with an inherited minimum rating (above 0,
`rules.inherited_min_rating()`), random order (`sort: random`), a person and without “Only the hits”, radio or the
filters above (`fresh.can_grow()`), and unless the editor's switch “Add something new every week” is off
(`weeklyNew: false`), the rating block gets a third option:

```json
{"any": [{"gt": {"rating": 2}}, {"is": {"loved": true}},
         {"all": [{"is": {"playcount": 0}}, {"any": [{"is": {"album": "…"}}, {"is": {"album": "…"}}]}]}]}
```

An album with a version (“Album (Deluxe)”) is written with both spellings: `{"any": [{"is": {"album": "Album (Deluxe)"}},
{"all": [{"is": {"album": "Album"}}, {"is": {"albumversion": "Deluxe"}}]}]}` (`rules.is_album()`) – Navidrome's rules know the
album name without its version. For the same reason “Album” leaves out the versions the library has of it:
`{"all": [{"is": {"album": "Album"}}, {"isNot": {"albumversion": "Deluxe"}}]}`.

Navidrome evaluates `playcount` with the owner's account – a song drops out once it was played (checked against
Navidrome 0.64.2). The albums: those with songs of the playlist (without its rating) below the rating that the account
never played, without albums with a song rated 1 star by hand (`mixer._never()` – Navidrome cannot tell those from the
automatic stars) and without songs Navidrome leaves out anyway (missing files, kid-safe mode), by weighted random choice (fixed for week and playlist; weight = never played songs,
at most 10, × taste cubed) until they bring about half as many songs as the playlist has above the rating – so about
every third song – at most 60 albums (`ALBUMS_MAX`); albums of the 8 weeks before (`PAST_WEEKS`) only when nothing else
is left. The choice changes with the mix week (Monday, at the time of the daily refresh) and stays for the week:
writing remembers it in `state/mixes.json` (`fresh.remember()` from `playlists.render(…, keep=True)`), until then
`BuildContext.fresh` holds it. Measured on the library above: 181 → 278 songs in a world of 15 bands, 35 % new, no
album twice in four weeks.

`summary()` says it: “Always with songs this account has never played, lesser-known ones too” (mixes) and “Every week
songs this account has never played join in, lesser-known ones too” (smart playlists) – both only once 20 songs of the
account are known (`fresh.knows()`, with the song list of the detail view also Navidrome's counters).

A damaged entry in `state/mixes.json` (not an object, a list that is not one of names) or in the mix history (no valid
day, no `ids`) counts as none: the mix or playlist is chosen anew, nothing is left out (`mixer._load_state()`,
`fresh._names()`, `fresh._account()`).

Measured with a simulation over 90 days (15 songs a day on 5 of 7 days, the real song list, without taste): of a daily
mix of 50 songs, the share that was in it in the week before fell from 78/71/40 % to 49/37/11 % (worlds of 15, 11 and
26 bands), the share of songs new to the listener among those heard rose from 1/1/23 % to 29/48/52 %; picking a mix
takes about 60 ms instead of 7 ms, “All × Everything” 120 ms.

### Sound filter

Vibes of the group Klang (“Sound”) (or a playlist with its own `sound`) filter by features from the sound analysis
(`sound_of()`, `apply_sound()` with `audio.matches()`; meaning of the values in [Intelligence](06-intelligence.md)).
Navidrome does not know these features – the filter only works locally: in the preview, song counts and the mix selection.
That is why sound vibes exist only as mixes: the interface (assistant, editor) and the suggestions switch such
playlists to `type: "mix"`, and the server enforces it on saving: `config.normalize_playlists()` turns every
playlist with its own or inherited sound filter (except those taken over unchanged) into a mix, fills in missing
mix options with `{"size": 40, "perArtist": 3, "every": "week"}`, and `validate_config()` rejects a sound filter
without `type: "mix"`. Songs without analysis never match.

Filtering uses the merged features (`classify.song_features()`: own measurement, refined by the
AI sound analysis and the band's tags). The moods `instrumental` (“no vocals”) and `akustisch` (acoustic) are only assigned by the AI –
so a filter on them only finds songs the AI has already analyzed. None of the bundled vibes uses them;
custom sound vibes can select them. The same goes for `instruments`: a list of instrument IDs of the AI
(`ml.INSTRUMENTS`, e.g. `["piano"]`, `["violin", "cello"]`) – a song matches if at least one of them is clearly in it
(strength ≥ `audio.INSTRUMENT_PRESENT` = 0.2); `validate_config()` only accepts known IDs. And for `themes`: a list of
theme IDs of the AI (`ml.THEMES`: `christmas`, `film`, `epic`, `dark`, `love`, `romantic`, `ballad`, `summer`,
`space`) – a song matches if the AI hears at least one of them (each theme from its own threshold,
`ml.THEME_PRESENT`; which themes and why: [Intelligence](06-intelligence.md#themes)). A filter with the theme
`christmas` may contain the songs that the vibe “Christmas” otherwise hides from all other playlists
(`rules.shown_vibes()`, `ml.THEME_VIBES`); the preview's summary then does not list that vibe under “Hidden”.

Two more ranges come from the AI only (since its version 3): `approachable` – how easy a song is to listen to (high =
mainstream, easy to get into; low = demanding, experimental) – and `engaging` – how much it asks for close listening
(low = background music). Two bundled vibes use them: **“In the background”** (`klang-hintergrund`: approachable 0.6–1,
engaging 0–0.6, liveliness 0–0.55) and **“For listening closely”** (`klang-zuhoeren`: engaging 0.75–1, danceability
0–0.55 – in our library dance-floor songs score the highest engagement, so they are left out). A song the AI has not
analyzed again yet has no value and does not match; after the update the vibes fill up night after night
([Intelligence](06-intelligence.md#approachability-and-engagement)). In the editor the two ranges appear as “Easy to
listen to” and “For close listening” (any / low / high) once the AI has analyzed songs.

If the filter contains the mood `schlaf` (sleep) or `ruhig` (calm), `calm_down()` sorts the finished selection by
liveliness in descending order – the mix gets calmer and calmer towards the end. The same band never comes twice in a row:
if the next song is by the previous band, `calm_down()` takes the next one by another band from the whole remaining
list; only if there is no other band left does the same band follow.

### Seasonal playlists rest

A playlist whose vibe has a season (`season`, e.g. Christmas `11-25`–`01-06`; not “Right for the
season”) is not in Navidrome outside that time: `rules.resting()` then returns the day from which it is due
again, `plan()` leaves it out – `write()` removes its file as for a paused playlist, and on the next write during
the season it is created again (in Navidrome with a new ID). `status()` shows `ruht` (resting) (or `entfernen` as long as
it is still in Navidrome) and `back` = date. Exceptions: `yearRound: true` on the playlist (“All year in the music apps”) or
`settings.seasonRest: false`. A custom cover comes back with it (see [Covers](#covers-appcoverspy)).

### Falling asleep and “Good night”

If the sound filter requires `schlaf` or `ruhig`, `calm_down()` orders the mix by liveliness in descending order – never
the same band twice in a row. If the mix has a fixed length (`minutes`), up to three songs without
vocals (AI feature `inst` ≥ 0.8) are additionally placed at the end (`quiet_end`) so it fades out without a voice. The suggestion “Good night ·
<world>” (with the person's prefix: “Anna · Good night · <world>”) is such a mix: vibe `klang-schlaf`, 30 minutes, at most 2 per band, new every day.

### Good morning

The sound vibe `klang-morgen` (“Good morning”, mood cheerful, liveliness 0.25–0.7) has `arc: "rise"`:
`calm_down(rise=True)` orders ascending – start calm, then livelier, never the same band twice in a row.
Suggestion “Good morning · <world>” (with the person's prefix: “Anna · Good morning · <world>”): 30 minutes, new every day – only for people without listening data (no stored
password); for the others “Good morning” comes from the listening clock (`daytime: "morning"`, see
[Playlists from listening](#playlists-from-listening)). The **Car ride** suggestion – only with a family, for the
family – takes the favorite and played worlds of the family and of every person with enough listening (with
children's songs), the sound filter liveliness ≥ 0.35 (nothing for falling asleep), 60 minutes, new every day – and
with `together` (those people as members) as soon as two of them have listened enough.

### Radio

`radio: {"seed": ["Band A"], "bands": 25}` replaces the world block: the rules include the seed bands and similar
bands from the library (`classify.radio_artists()`): seed bands count 10, similar bands of the band knowledge
(ListenBrainz, Deezer, Last.fm – [Intelligence](06-intelligence.md#similar-bands-and-tags)) with a match ≥ 0.12 count their value, and – with the AI's sound vectors – bands that sound like a seed band (centroid
cosine ≥ 0.4) count 0.8 × their similarity in addition; if there are no similar bands, genre similarity counts too
(cosine > 0.45). The best `bands` (default 25) go into the `any` block. Without the library, only the seed bands. In the
mix, `mixer.radio_sound()` multiplies each song's weight by 0.6 … 1.4 depending on how much it sounds like the
closest seed band (songs without a sound vector stay as they are). The interface creates radios as a
weekly mix (`size` 50, `perArtist` 3, `every` week).

### Mix from examples

`examples: {"like": [songs], "unlike": [songs]}` – a mix that sounds like these songs, but not like those (song =
`{id, title, artist}`). The rules stay those of the playlist's worlds and vibe (with *All* × *Everything* the whole
library); `rules.apply_sound()` then keeps only the songs that sound like the examples (`sonic.examples()`, with the
AI's sound vectors – [Intelligence](06-intelligence.md#sound-similarity-appsimilarpy)):

- **Every example brings its own songs:** the songs of the playlist closest to it – 300 (`EXAMPLE_SONGS`), in a small
  selection a quarter of its songs, at least 50. So a close-knit example (one band's sound) does not crowd out a broad
  one, and two examples bring about the same number of songs.
- **The closest more often:** in the mix, `mixer.example_sound()` multiplies each song's weight by 1.4 (the closest to
  an example) … 0.6 (the last of its songs, `EXAMPLE_WEIGHT`) – the best of its examples counts.
- **But not like these:** a song that sounds about as much like one of the `unlike` songs as like its nearest example
  (cosine to it > cosine to the example − 0.1, `EXAMPLE_MARGIN`) stays out, and so do the `unlike` songs themselves.
- **Songs found again:** an example whose id is gone ([when that happens](05-maintenance.md#song-ids)) is found by band
  and title (`sonic.example_song()`) – the very same title before another version of the song (live, remix); one gone for
  good no longer counts.
- **Without any sound** (neither the song nor its album or band analyzed): the songs of its band and of up to 10
  similar bands (`classify.radio_artists()`).

It is renewed like any mix; settings and selection as in [Mixes](#mixes-appmixerpy). The editor offers it for every
playlist except the recap, favorite bands, album, mixtape and next episode; songs chosen there make it a mix. “More like
this” in the song window keeps a song as such a mix (“All × Everything”, `size` 50, `perArtist` 3, `every` week,
`source: "song"`), and so does “Keep as mix” on the sound map for a marked area – its examples are the most typical
song of each part of it, its biggest bands (`examples.area`) name it (`source: "karte"`,
[Intelligence](06-intelligence.md#sound-map-appsoundmappy)). Changing its songs in the editor drops `area` – from
then on the songs name it.

## Playlists from listening

These kinds pick their songs from what is listened to and liked – without music world and vibe (“All × Everything” is
allowed for them). They are offered as suggestions (`suggest.suggestions()`); with “Customize” they can be adjusted in the
editor.

| Kind | Field | How | Suggestion |
|---|---|---|---|
| New from the favorite bands | `fav: {days}` | smart playlist: `build_nsp()` replaces the world block with the person's favorite bands (`rules.favorite_artists()`: those chosen by hand, plus the most played from `taste.profile()` with at least a 1 % share, without dislikes, at most 30) and requires `inTheLast dateadded days`. Without favorite bands it stays empty. Newest first, `minRating` 0 (new songs have no stars yet) | “New from our favorite bands” (the family) or “Mia · New from favorite bands”, from 5 songs |
| What everyone likes | `together: [people]` | a mix of the family – `together` exists only on the family's playlists (`config._validate_owners()`), its members are people other than the family; a user only adds or removes themselves ([Security](07-security.md#writing-merge_user_changes)). Dislikes and kid-safe mode of the family and every member in the rules, 1-star songs of all their accounts drop out (`mixer._never()`). Taste: the family's account and every member's (`rules.together_of()`) count equally – weight × (product of the `taste.factor()`)^(3/count) | only with a family (`suggest.family_mix()`), as soon as two people other than the family have listened enough – they become the members; worlds = favorite worlds and played worlds of the family and everyone; weekly, 50 songs, 2 per band |
| Good night | `mix.minutes` | see [Falling asleep](#falling-asleep-and-good-night) | per favorite world (children's worlds preferred) |
| Album of the week | `album: true` | one whole album instead of a selection (`mixer.album_order()`): candidates (`album_candidates()`) are albums with at least 6 songs (`ALBUM_MIN_TRACKS`), at most 3 bands (`ALBUM_MAX_ARTISTS`, no compilations), at least half of them in the playlist's selection (music world, filters, dislikes) and not a single song played on the account; weight = `taste.factor()` of the mean taste similarity of its songs (sound as for “Your sound”)³ × 2 for a favorite band × (0.5 + 0.25 × mean stars). One album per period by weighted random choice with a value fixed for (period, playlist, `salt`), in album order (disc, track), without the songs kid-safe mode takes out; remembered in `state/mixes.json`, so it stays all week even once played | one per account with a listening profile and at least 5 candidates (`MIN_ALBUMS`); weekly; the card counts the candidate albums and shows the 12 best fitting; name “Our album of the week” (the family) or “Anna · Album of the week”, score 2.5, core set |
| Mixtape of the week | `mixtape: true` | 12 songs of 12 bands that belong together like an album, around a song the account likes (`mixer.mixtape_order()`). **Seed:** each period one song by weighted random choice (value fixed for period, playlist, `salt`) among the liked songs (`mixtape_seeds()`: `taste.song_scores()` > 0 – plays, favorites, stars by hand; without an account the favorites and the songs from 4 stars) of the playlist's selection with a sound vector; never a song of the mixtape's earlier weeks (its mix history), one played in the last 14 days only with weight × 0.2. **Songs** (`mixtape_songs()`): from the 300 pool songs closest to the seed (`similar.Index.neighbors`), always the one that brings the mean similarity of all songs taken closest to 0.5 (`MIXTAPE_COHESION` – as alike as the songs of a real album, [Intelligence](06-intelligence.md#cohesion-how-alike-a-list-sounds)); one closer than 0.1 to a song taken (`MIXTAPE_FLOOR`) only when nothing else is left; between songs that fit about the same the taste (`taste.matcher`, sound as for “Your sound”, × `fresh.rested()`) and a little chance decide. One song per band (`MIXTAPE_PER_BAND`) and per album, every recording once; while at least 36 candidates remain also 100–600 s long, from 15 years around the seed and at most 2 songs of the other kind (with or without vocals, AI value `voice`). **Order** (`mixtape_sequence()`): liveliness = ranks within the mixtape of 60 % mood (party + aggressive + danceable − relaxed − sad, centred per song), 30 % energy, 10 % tempo folded into 70–140 BPM; places 2 and 3 for the two strongest songs (lively + typical = mean similarity to the others), the next one as the opener, the calmest, longest and least typical one at the end; in between a local search (moves and swaps) for getting calmer, no band twice in a row, no two calm songs (lowest quarter) next to each other, smooth transitions (`transition_cost()`). Remembered in `state/mixes.json` with the seed, so it stays all week | one per account with a listening profile, sound vectors and at least 20 songs to build it around (`MIN_SEEDS`); weekly; the card counts those songs and shows the 40 most liked; name “Our mixtape of the week” (the family) or “Anna · Mixtape of the week”, score 2.45, core set |
| Next episode | `episodes: true` | the audio plays (the worlds of the scene `hoerspiel`, `rules.SPOKEN_SCENE`): for every series (album artist) the account listened to in the last 90 days (`mixer.EPISODE_DAYS`) its next episode (`mixer.episode_order()`): episodes are the albums of the series in the playlist's selection, ordered by the episode number in the album name (`episode_number()`: “Folge 12”, “012/…”, “Episode 3”, “Vol. 4”, “… - 125 - …”, “#7”, the words for episode, part, chapter and book in the languages of the interface, accents ignored; if no album of the series has one, the number at the end of the name – “TKKG 5” –, where most have one, except a year), without one by year and name (2 before 10). When the account last began a song and which songs it played to the end (`_listened()`): the live plays, the recap's counts (`rueckblick.played_ever()`) and, with a stored password, Navidrome's counters and `played`. The rest of the episode heard last while it is not finished (its tracks not played to the end), otherwise the first episode after it that was never begun – after the last one the first never begun; a series heard to the end drops out. The tracks in album order (disc, track), the series heard last first, at most 12 (`EPISODE_SERIES`); remembered in `state/mixes.json`, so it stays the same for the day | one per person (= per account; the family's from the plays on its account) whose plays go on in an audio play series – also without a stored password and without favorites (the live plays); daily; the card counts the series; name “Next episode” (the family) or “Anna · Next episode”, score 2.6, core set |
| Discovered for you | `unheard: true` | mix of the whole library (whatever the stars – unless the playlist sets `minRating` itself) restricted to the songs the person's account has **never played** (`mixer.unheard()`: `playCount` 0 in its song list; every recording once, `fresh.unknown()`); bands never heard come 4 times as often; the taste counts as with “Your sound” (sound share `FLAVOR_SOUND`, power 3) – like Spotify's Discover Weekly, but inside the own library | one per person (= per account, the family included) with a listening profile and at least 60 such songs (`MIN_UNHEARD`); 30 songs, 2 per band, 1 per album, weekly (new on Monday); name “Discovered for us” (the family) or “Anna · Discovered”, score 2.6 |
| Good morning | `daytime: "morning"` | mix in the order calm → livelier (`calm_down(rise=True)`, without a sound vibe); `mixer.morning_sound()` multiplies the weight of every song with a sound vector by `taste.factor()` of its closeness to the **sound of the mornings** (`listenclock.morning_taste()`: sound prototypes of the account's morning plays, `soundtaste.compute()`) to the power of 3 – without sound vectors only the order | only from the [listening clock](06-intelligence.md#listening-clock-applistenclockpy): one per person (= per account, the family included) when the account listens in the morning; length = its usual morning round, worlds = those with ≥ 20 % of the morning plays (at most three, otherwise the whole library), daily, 2 per band, recently played (3 days) rarely; name “Good morning” (the family) or “Anna · Good morning” |
| Recap | `review: {period}` | mix without randomness: `mixer.review_order()` takes the most played songs of the period from `rueckblick.plays_between()` (most first, `size` songs) – without dislike bands (also as one of several artists) and genres, without songs rated 1 star and, with kid-safe mode, without explicit songs. `month` = last full month, `year` = year up to the end of last month (in January the whole previous year), each counted from the mix day (`rules.review_period()`). Name “<prefix>Your October 2026”, for the family “Our October 2026” (`rules.review_name()`) – it moves along, Navidrome keeps the playlist | “Your October 2026” (the family: “Our …”) from 20 played songs, “Your year 2026”; for every person |

A **recap playlist** changes by itself on the first of the month; there is always just one. Anyone who wants to keep a
period saves it in the statistics with “Keep as playlist” (`POST /api/rueckblick/keep`) or on the
playlist page with “Keep this mix” as a fixed playlist.

**Kid-safe mode** (`person.clean`): `build_nsp()` appends, for every affected person (also with `together`),
`{"isNot": {"title": …}}` for every title whose song in the pool is recognized as explicit (`liedtext.derb()`, without
`settings.kinderschutz.allow`) or is marked as “explicit” in the file (`clean_rules()`). By title, because
Navidrome evaluates smart playlists itself and does not know the lyrics detection – another song with exactly
the same title in the same pool drops out too. For a song with a subtitle, the song list says “Title (Subtitle)” or “Title
[Subtitle]”, but Navidrome's rules compare the title alone: `rules.in_files()` excludes both (the title alone from
`library.real_paths()`; while Navidrome cannot be asked, the title without its last brackets). Such songs are excluded even
when the rules seem to leave them out already – “(Live” in a subtitle counts in Navidrome only while the rules name that
subtitle ([Structure of an `.nsp`](#structure-of-an-nsp)). More than 400 title rules are split into nested groups
of 400 at the end (`rules._grouped()`, also for learned titles), because Navidrome's database takes at most 1000 conditions
in a row – otherwise the playlist would stay empty. Mixes get the same rules. The formats that take whole albums or keep
their selection for the period (“Album of the week”, “Mixtape of the week”, “Next episode”) check every song once more
(`mixer._kid_safe()`): explicit songs of the album stay out, and what was written before the mode was turned on loses them
with the next run – if nothing is left of it, a new edition is chosen. The pool is built without
account-dependent rules (`rules._account_free()`: stars, favorites, plays) – Navidrome evaluates those with
the person's account, but Tuttiphon only has one account's song list; that way a child's explicit favorite song
drops out too. An OR block with such rules is dropped completely; this only makes the selection larger, never smaller.

### `.m3u` and real paths

For mixes, `render()` writes an extended M3U (`m3u()`). The third line names the kind of mix
(`mixer.label()`: `Daily Mix`, `Weekly Mix` or `Monthly Mix`); `playlists._has_marker()` recognizes its own files by
the `# Tuttiphon` at its start:

```text
#EXTM3U
#PLAYLIST:Weekly Mix · Kinder
# Tuttiphon Weekly Mix – created automatically, please make changes in Tuttiphon
#EXTINF:187,Band A - Erster Song
../Band A/Album/01 Erster Song.opus
```

The paths are relative to the playlist folder (`music_root_rel()`, with `Music/00_SmartPlaylists` that is `..`). Both
folders are resolved for this (`resolve()`) – otherwise a symlink could create a path out of the library. Navidrome
needs the **real** file path; the Subsonic API, however, only returns one built from tags. That is why
`Library.real_path()` loads all paths once via the native API on first use (`library.real_paths()`,
`GET /api/song`, without songs marked as missing). If that fails, it is tried again next time. Songs
without a path are left out; if no path is found for any song, writing this mix is aborted instead of writing an
empty list. When reading it in, Navidrome keeps the playlist's ID, name and owner as with `.nsp`; the
sync sets them as above.

## Suggestions and “To review” (`app/suggest.py`)

### Suggestions

`suggestions()` returns ready-made playlist ideas for “Discover” and the “New person” assistant. Every idea is a
complete playlist entry that can be applied with one click.

**What is not suggested.** Key `key_of()` = `person|world|vibe|hits[|mix][|radio:…]` plus a mark for each special
format (`|fav`, `|review:<period>`, `|together`, `|sound`, `|daytime:<when>`, `|unheard`, `|album`, `|episodes`,
`|mixtape`, `|examples:<song ids>`) and the
mix's `|flavor:<flavor>` – so the Daily Mix (`ausgewogen`) and the Discoveries (`entdecken`) over the same worlds are
two ideas. Formats there is one of per person ignore their worlds, which follow the listening: good morning
(`daytime`), “What everyone likes” (`together`) and the car ride (a mix with a `sound` filter) count with world `*`; a
list of two or more worlds counts as `favorites` (the playlists across all favorite worlds), a single one by its id.
So an existing playlist of such a format still counts as taken after its worlds changed. Ideas are left out
if they already exist (playlists except the trash and except taken-over rules), if the person already has a playlist
of the same name outside the trash (`_taken_names()`, case ignored – an older form of a format such as a “What
everyone likes” from before `together` has another key, but would be a second playlist of that name), were dismissed
(`cfg.dismissed` – they come back after 180 days, see [Data model](02-data-model.md#dismissed-and-ignored)), have fewer than 25 songs or are essentially just one band (fewer than 2 bands, or one
band with over 80 % among fewer than 4 bands). Content that already exists for everyone – as a playlist of the family
(`_shared_content()`) – or as a handmade playlist is not suggested a second time – except for a person other than the
family who has dislikes. In `only_person` mode they appear anyway, marked with `shared` and ranked lower. This
comparison (`_content_key()`) leaves out the person – except for formats made from the account's own listening
(`suggest.PERSONAL`: `unheard`, `album`, `episodes`, `mixtape`, `daytime`, `fav`, `review`, and mixes with `flavor: "geschmack"`):
those keep the person, so the family's “Discovered for us” or “Our sound” never hides a person's own.

**Ideas per person** (based on `likes` and – for people with enough listening – the taste profile
`taste.profile()`, see [Intelligence](06-intelligence.md#taste-per-account-apptastepy)). Favorite worlds are the
`likes.welten` plus up to three worlds with at least 8 % of what was played – never a world the person keeps out of
their taste (`tasteExclude`, e.g. the children's music a parent plays for the kids): that one stays the family's (car
ride, “What everyone likes”) but brings the person no suggestion, not even for the season. In the profile, choosing
a world as a favorite takes it out of `tasteExclude` and keeping it out takes it off the favorites. Every person gets the ideas of its own
account – the family too, from the plays on the family's account; the family comes first. Without favorite worlds
and vibes, people other than the family only get the card “What does … like to listen to?”.

**Names of the formats** (`suggest.names()`): the person's prefix in front of the format name, like every other
playlist of theirs – “Anna · Good morning”, “Anna · Album of the week”, “Anna · Mixtape of the week”, “Anna · Next
episode”, “Anna · Discovered”,
“Anna · Discoveries”, “Anna · Daily Mix”, “Anna · Sound”, “Anna · All Sorts” (German „Anna · Querbeet“),
“Anna · Newly added”, “Anna · New from favorite bands”, “Anna · Good night · <world>”, “Anna · Good morning ·
<world>”; a person without a prefix gets just the format name. The family keeps its own wording: “Our album of the
week”, “Our mixtape of the week”, “Discovered for us”, “Our sound”, “New from our favorite bands”, “Good morning”, “Next episode”, “What everyone
likes”, “Car ride”. The name goes to Navidrome in the server language, the card title in the language of the page –
also the recap's (“Your October 2026”), built by `rules.review_name()` under `i18n.speaking(i18n.current())`.

| Idea | Condition |
|---|---|
| World × Everything (`<world> · All Sorts`, smart playlist) | per favorite world; for a world recognized from listening with `because: "Played often"` |
| World – The Hits | if the hits are ≤ 75 % of the world playlist |
| World × vibe | vibes except Zeitreise/Spezial (time travel/special); season vibes only if the season begins within ≤ 21 days or is running; ≥ 25 songs; not almost the same as the world mix (share ≤ 60 %, for `separate` worlds ≤ 85 %; does not apply to seasons); for normal worlds coherence ≥ 50 % (`coherence()`: share of songs by bands that lie at least half in this vibe) |
| All × vibe | for the family or the favorite vibes; without the aggregate vibe, without topics with `excludeElsewhere.albums` (except seasons), “Not heard in a while” only from 100 played songs, “Favorite songs” from 15 marked songs (both counted on the account’s song list, not without its password) |
| Daily Mix per favorite world | 50 songs, 3 per band |
| “<prefix>Daily Mix”, “<prefix>Discoveries” | from two favorite worlds on, not for the family |
| Radio | up to three favorite bands (without dislikes), otherwise the three most played bands from the profile (`because: "Played often"`), otherwise the two largest bands of the first favorite world; weekly |
| “Your sound” (“<prefix>Sound”, for the family “Our sound”) | with a taste profile: mix `flavor: geschmack` across the whole library, 50 songs, 2 per band, daily, `avoidRecent` 14, `minRating` 0; `because: "From listening"` |
| All × Not heard in a while | with a taste profile, if the vibe `wiederentdecken` exists; `because: "From listening"` |
| Sound mixes | Falling asleep, Running wild, Good mood for the first two favorite worlds; weekly |
| “<prefix>All Sorts” (smart playlist from ★★★, German „<prefix>Querbeet“), “<prefix>Newly added” | from two favorite worlds on, not for the family; “Newly added” only if the vibe `neu` exists and is not already one of the person's favorite vibes |

**Ideas for the family** (`family_mix()`, only if there is a family and not in `only_person` mode): “Car ride” (see
[Good morning](#good-morning)) and “What everyone likes” (from two people other than the family with a listening
profile – they become the members, [Playlists from listening](#playlists-from-listening)). Without a family these
family-wide ideas are not offered. With members only administrators get them: a user cannot add other people
([Security](07-security.md#writing-merge_user_changes)).

**New music worlds** (not in `only_person` mode): every scene of the catalog that is not linked to a world and
not dismissed, of which at least 4 bands are in the library and which yields at least 25 songs as a trial world (`minRating` 3).
If the scene's bands together make up at least 3 % of what was played in a taste profile,
it moves up and gets `because: "Played often: <up to three bands>"`.

`because` is a short label for why an idea is suggested; `null` without a reason. The suggestion cards
(Discover, “For you”) show it as a small tag ([Interface](09-interface.md#for-you-and-the-home-page)).

**Core set.** A few formats with a fixed rhythm carry `core: true` – the ones that work at the big streaming
services too: “Discovered for you”, “Album of the week”, “Mixtape of the week”, “Your sound”, “New from the favorite bands”, “Rediscover”,
“Your October” (not “Your year”), “Good morning” from the listening clock, “What everyone likes” and the Daily Mixes
of the person's two most played worlds (`core_worlds`: worlds by their share of what was played, then the liked ones),
plus the request “What does … like to listen to?”. They come first and don't count against the limit; the other
ideas (worlds × vibes, “The Hits”, radio, sound mixes …) follow by score – per group at most `per_person`
(10), in the groups `saison` and `welten` at most 12. Discover shows them folded under “n more ideas”. Every idea
names its `person` (a new music world: `null`); `group` is the person's id, `saison` for seasonal ideas and `welten`
for new music worlds. Users only get ideas they can take – for their own person and for the family unless
`settings.familyEdit` is `admins` (`auth.editable_persons()`) –, no new music worlds and nothing with members (filter in
`web.api_suggestions()`).

### “To review” (`inbox()`)

| Entry | When | Action |
|---|---|---|
| a problem (`alert\|<problem>\|<since>`) | something stopped working without a run failing: the nightly backup, a stored password, the Navidrome plugin ([Operations](08-operations.md#silent-failures)). First in the list, added by `web._to_review()` | “View” (settings page), for a password “Enter” |
| Passwords missing | an account from `rating_users` without a password | “Enter” (settings) |
| new songs without a rating | according to the Deezer state; not when they get their stars by themselves (`deezer.rates_new()`) | “Rate now” (starts the Deezer step) |
| handmade playlist | per file from `handmade()` | “Take over …” |
| no longer in Tuttiphon (`stray\|<n>`) | files with the marker that belong to no playlist (`playlists.strays()`); one entry that names them all. Not while a run writes the playlists or another installation reports in – then the files may be theirs. Added by `web.api_inbox()` | “Remove” (`removeStrays`, after a confirmation) |
| New: band (`new\|<band>`) | added in the last 45 days, ≥ 3 songs, in no world (not even taken out) | `fits <scene> (new world)` if the band is in an unlinked scene; otherwise, if classification finds a world, `→ <world> (<match rate> %)` to add it directly (the text then names the reason); always “Assign music world …” (`do: "artist"`: opens the band window, where the world is chosen) |
| `“<band>” is now in <world>` (`auto\|<band>`) | classification assigned the band by itself (`state/auto_assigned.json`, mode `auto` or `suggest` with `autoNew`): timestamp within the last 14 days, the band is still in the world's `artists`. The text names the match rate | “Undo” (`undoAssign`): the interface takes the band out of `artists`, adds it to the world's `excludedArtists` and saves (with “Undo” in the notice); the entry disappears immediately |
| `“<band>” fits <world> (xx %)` (`class\|<band>`) | bands without a world that do not already appear as “New”, with a classification match rate ≥ 0.6; at most five | `Add to <world>` |
| music worlds discovered | unlinked, not dismissed scenes with ≥ 4 bands | “View” |
| “<playlist>”: Navidrome shows n instead of m songs (`check\|<id>\|<n>`, warning) | the last [self-check](05-maintenance.md#self-check) reported a deviation (`state/selfcheck.json`, `problems`). Text for mixes: the paths in the mix file are wrong; for smart playlists: Tuttiphon evaluates the rules differently from Navidrome | “View” (edit playlist) |
| playlist has only n songs | active playlist with < 15 songs (`rules.too_few()`; rules on plays or favorites: counted on the owner's list, no note while that is not known) | “Edit” |
| bands without genre tags | `untagged_artists()` that are not assigned to any vibe | “Assign” (vibes) |
| “<world>” counts for <name>’s taste (`taste-world\|<person>\|<world>`) | `taste_hints()`: a separate world makes up at least 20 % of what the person's account plays and the person keeps it in their taste ([Intelligence](06-intelligence.md#taste-per-person)) | “Set it” (profile); for children's music also “Child profile” |
| Is <name> a child? (`child\|<person>`) | children's music makes up at least half of what the account plays (each song once, without audio plays) | “Child profile” (`childProfile`: sets `child` and `clean`, with “Undo”), “Keep it out” (profile) |
| an offer (`offer\|<what>`) – at most one at a time, the first of `offers()` that is not in `cfg.ignored` | something that is off but would help now, in this order: `backup` (nightly backup switched off), `watch` (folder watch off and at least 2 albums whose first song came within 14 days), `notify` (no ntfy and no device for push notifications, `webpush.any_device()`), `loudness` (evening out loudness off), `opus` (conversion off and at least `OFFER_LOSSLESS` = 20 songs in one of its lossless formats) | `backup`, `watch`: “Turn on” (`switchOn` with `setting` from `SWITCH_ON` – the interface accepts only those, sets it, saves, “Undo” in the notice); the others open their settings page (“Set up”, “View”) – they write into the music files or need the phone |

Classification comes from `classify.suggestions()` (tags, similar bands, genres, scenes; per band the world with
the highest match rate, from 0.3). If `settings.analysis.classify` is `off`, it is skipped: no
world action for “New”, no `class|…` entries. The `auto|…` entries do not depend on it; a classified band
is in a world and therefore no longer appears as “New”. Because a band that was taken back is then in `excludedArtists` and
stays in `state/auto_assigned.json`, classification never assigns it by itself again. Titles and texts name music worlds and scenes only by name, without
an icon. Entries whose key is in `cfg.ignored` are dropped, those with a count in the key as long as there is not more of it than when it was hidden (`suggest.is_hidden()`). Bands of a world that
are no longer in the library are no note: they stay in its list and count again when they come back. `web.api_inbox()` prepends a warning
if an instance of another installation reports in ([Operations](08-operations.md#multiple-instances)). Users get `web.user_inbox()` instead (profile – while their account
has no person –, preferences, first playlist, password, tidying up and the taste hints of their own person – never
the child question). The taste hints and the child question are never about the family or a child profile. How classification calculates is described in [Intelligence](06-intelligence.md).

### Combined search

The search in the header suggests a mix right away for inputs such as “ruhige Kinderlieder”, “tanzbare 90er” or “Weihnachten Kinder”
(`web._search_combos()`, part `combos` of `GET /api/search`):

1. **Words** (`web._search_words()`): the input is lowercased, two-word terms become one word (`web.SEARCH_PHRASES`: “ohne
   gesang” → “instrumental”, “fall asleep” → “asleep” …), then it is split at everything except letters (of every language)
   and digits. Words that say nothing about which music is meant are left out (`web.FILLER_WORDS`, whole words of all
   interface languages): the ones for music and songs („Musik“, “songs”, “música” …) and articles and prepositions
   (“for”, “the”, „für“, “per”, “dla” …) – otherwise “calm piano music” would find the world “Kids' music” and “calm songs”
   the vibe “Favorite songs”. “chansons” stays: it finds “French chanson & pop”. Words of up to two letters do not count.
2. **Mood first:** a word is a mood if it starts with a key from `web.MOOD_WORDS` (e.g.
   “ruhige” → `ruhig`, “tanzbare” → `tanzbar`, “fröhlicher” → `froh`, “traurig” → `melancholisch`, “unplugged” →
   `akustisch`) or is at least 5 characters long and a key starts with it. Every word counts only once: “ruhige”
   is a mood, not the vibe “Ruhig & Chill”.
3. **Music world:** the remaining words are compared with the words (from 3 characters) of the name or ID of every music world
   – if both are at least 5 characters long, matching first 5 letters suffice (“kinder” ~ “Kinderlieder”),
   otherwise the word must be equal. The children's music – of the catalog (`scene: "kinder"`) or with a word for children
   in its name – also takes the words for children of every interface language (`web.KIDS_WORDS`: “children”, “enfants”,
   “niños”, “dzieci” …).
4. **Vibe:** the words still free are compared in the same way with the names of the vibes, except sound vibes (with
   `sound`) and “Right for the season” (`kind: season`).
   **Listening words** (`web.LISTEN_WORDS`, checked right after the moods): „Hintergrundmusik“, „nebenbei“,
   „Berieselung“, “background music”, “easy listening” → the vibe “In the background”; „zum Zuhören“, „hinhören“,
   “listening closely”, “close listening” → “For listening closely” (two-word terms merged first,
   `web.LISTEN_PHRASES`; a started word counts from 6 letters). The word stands for the bundled sound vibe – as long
   as it exists (a deleted vibe is not offered) and no vibe was recognized by name; the combination then keeps the
   vibe's filter, and a mood or instrument from the input is added to a copy of it (`sound` of the playlist replaces
   that of the vibe). The search also lists the vibe on its own under “Mood” with the number of matching songs
   (`web._listen_vibes()`, also when its name is typed).
5. **Instrument:** of the words no world or vibe has taken, the first one that starts with a search word from
   `ml.INSTRUMENT_WORDS` (all interface languages: „Klavier“, „Gitarre“, „Streicher“, „Geige“, “piano”, “strings” …; the
   longest match wins, so „Akustikgitarre“ is the acoustic guitar, not every guitar) – “ruhige Klaviermusik”. Two-word
   terms such as „E-Gitarre“ or “acoustic guitar” are merged first (`ml.INSTRUMENT_PHRASES`) and only count as the
   instrument – not as the mood or vibe “Acoustic”.
6. **Theme:** likewise with `ml.THEME_WORDS` – „episch“, „Filmmusik“, „düster“, „Liebeslieder“, “dark” … (two-word
   terms such as “film music” or “love song” merged first, `ml.THEME_PHRASES`) – “düstere Mittelalter” = world
   Mittelalter + theme dark. Only the first theme counts. Because worlds and vibes come first, „Kinder“ stays the music
   world and „Weihnachten“ the vibe “Christmas”; the delivered vibe linked to a theme (`ml.THEME_VIBES`: `christmas` →
   `weihnachten`) takes its place even under another name (an English installation's “Christmas” for
   „Weihnachtsmusik“) – its keywords find Christmas songs far more precisely than the AI. Only without that vibe does
   “ruhige Weihnachtsmusik” become calm + the theme Christmas.
7. At least **two** of the five kinds must be recognized; the search finds single moods, instruments and themes anyway, and
   a world whose name contains the whole input. With a word for music or children in the input – “rock songs”, “songs from
   the 80s”, „Kinderlieder“ – one world is enough, if every other word is in its name (“metallica songs” is not “Metal”).

From this, playlist entries `{person, welt, stil, type: "mix", mix: {size: 40, perArtist: 3, every: "week"}}` are created,
with a mood additionally `sound: {moods: [<first mood>]}`, with an instrument `sound.instruments` (all IDs of the
search word, e.g. all guitars), with a theme `sound.themes`; if world or vibe is missing, `*` is used there – with an
instrument or theme even both (“ruhige Klaviermusik” = the whole library, calm, with piano: `validate_config()` allows
“All × Everything” when the playlist's own sound filter requires instruments or themes). The first two
recognized worlds are combined with the first two vibes; if there are world, vibe **and** mood, instrument or theme,
the variant without vibe is added per world. If there are vibes and the first world has already produced suggestions, it stays
with that world. Every entry is counted with `rules.count()` and only taken from **15 songs** on; title “world · vibe ·
mood · instrument · theme” (only the recognized parts, no duplicate titles), at most **three** suggestions. The person is the
signed-in account's own person; for administrators without one the family, otherwise the first person
(`web._default_person()`); for a user without a person yet none (neutral counts).

The interface shows the suggestions as the group “Create as mix” at the very top; a tap opens the last step of the
assistant with the preview – person, world, vibe and mood as URL parameters, the title as the suggested name – and
nothing is created until “Create playlist” there ([Interface](09-interface.md#search)). If the vibe is a sound vibe
(“For listening closely” + „ruhige“), the assistant starts the playlist's own filter from a copy of the vibe's and
adds mood, instruments and themes to it.

`MOOD_WORDS` holds search words of all interface languages (the start of a word is enough: „ruhige“, „tanzbare“, “calm”,
“sleep”, “danc…”). Two-word phrases are merged first: „gute laune“ / “good mood” → cheerful, „ohne gesang“ /
“without vocals” / “no vocals” → `instrumental`.

**A single mood** (part `moods` of `GET /api/search`): the moods whose label or ID contains the input, and the one the
input names with nothing else but filler words (`web._single_mood()`) – „traurig“, „ruhige Musik“, “to fall asleep”,
“without vocals”, “relaxing music”. Here search words of three letters only count as the whole word and those of four with an
ending of at most two letters (or with a word for music: „Tanzmusik“) – “sad” is not in „Sade“ –, and the name of a band of
the library is no mood („Powerwolf“). An instrument is found the same way (“guitar songs”).

The examples in the help, the guide and the tour are tested in every language
(`tests/python/test_search_examples.py`): new ones go into its list.

## Scene catalog (`app/scenes.py`, `app/scenes.json`)

The catalog knows the typical bands for 46 kinds of music. A music world with `scene` and `autoScene: true`
includes all catalog bands that occur in the library.

```json
{
  "id": "kinder",
  "name": "Kids' music",
  "icon": "i:teddy",
  "description": "Children's songs, kids' rock and rap, sing-along songs",
  "genres": ["Children"],
  "bands": ["Band A", "Band B"]
}
```

| Field | Use |
|---|---|
| `id` | key for `welt.scene`; also the ID of a world created from it |
| `name`, `icon`, `description` | display (catalog, “New music world” suggestion, artist panel); name and description are English, `catalog()`/`scene()` return them translated (`app/locales/de/scenes.json`) – in the request language, otherwise the server language |
| `bands` | the typical bands |
| `keys`, `lang`, `era`, `decade`, `broad`, `separate`, `niche` | how bands that are not in the catalog are recognized, and how the world behaves: [Automatic music worlds](06-intelligence.md#automatic-music-worlds-appautoweltenpy) |
| `genres` | currently not evaluated by the code |

**Name matching.** `norm()` makes names comparable: Unicode NFKC, case (casefold), apostrophe and
hyphen variants unified, a leading “The ” removed, punctuation to spaces.
`members(scene_id, artist_index)` looks up every catalog band in the library's artist index (normalized name →
exact names from Navidrome, track and album artists) and returns the **exact** Navidrome names – the rules
(`is artist`) need the exact spelling. `scenes_for_artist()` returns all scenes of a band.

**Extending.** Append an entry with a new `id` or add bands; thanks to `norm()`, the spelling is
not critical. The catalog is loaded once per process (`lru_cache`) – restart Tuttiphon after a change.
In the Docker image, the file is part of the program (rebuild the image).

## Covers (`app/covers.py`)

Designed playlist covers (600 × 600 JPEG) are rendered with Pillow and uploaded to Navidrome as the playlist image
via the native API.

| Style | Content | needs Pillow |
|---|---|---|
| `format` | only for the formats (`format_kind()`): its own gradient per format (`FORMAT_COLORS`), the wordmark, three fanned album covers (album of the week: the album itself, as big as fits above the text), the format's name large (`format_title()`: “Discovered”, “Album of the week”, “Good morning” …, own sound and “your month” keep their name), above it for whom (“for <name>”; nothing for the family; album of the week: band – album), below it the rhythm (“new every Monday”, “25 minutes every morning”) | yes |
| `mosaik` | 2 × 2 album covers (from 4 covers on, otherwise the first one large, otherwise a gradient), darkening at the bottom, title | yes |
| `band` | photo of the largest band with a real image (otherwise a gradient), tinted 22 % in the main color, title | yes |
| `farbe` | gradient from the main color with a light spot, up to four round band photos, title at the top | yes |
| `album` | the cover of the most represented album, unchanged | no |
| `eigenes` | uploaded image (JPEG, PNG or WebP, detected by its first bytes; up to 10 MB) | no |

Material comes from `rules.preview()`: covers of the most represented albums, top artists, main color (Navidrome's
`dominantColor` of the most represented album with cover and color). Title = playlist name without the person prefix and without
“Daily Mix · ”, subtitle = mix kind and the three largest bands (`_fit_parts()` shortens until it fits). A long title gets
smaller until it fits (`_fit()`: three lines, on a format cover first two, then three smaller ones); only what is too long even for the smallest size
breaks inside a word and ends with “…”. Font (`_font_file()`): DejaVu Sans Bold; for a line with characters it does not have, one of
`OTHER_FONTS` (Chinese, Japanese, Korean, Thai); without any, Pillow's default font. Emojis and characters the font does
not have are left out (`_readable()`) – if nothing of the name remains, the subtitle takes its place, on a format cover
“Daily Mix” etc. Without Pillow, `available_styles()` returns only
`album`; `available_styles(playlist)` (`/api/cover/styles?id=`) offers `format` only for a format.

**Formats.** `format_kind()`: `album` (album of the week), `mixtape` (mixtape of the week, brown → amber), `episodes` (next episode), `unheard` (discovered), `daytime: "morning"`, `review`,
`together`, `fav`, mixes with `flavor: "geschmack"` (own sound) and the vibe `wiederentdecken` – `together`, `fav` and
`wiederentdecken` only over the whole library (per world, e.g. the car ride, they keep the ordinary styles, so several
of them stay apart) – every other playlist is none. They look the same every week, so they are recognizable in the app; the format cover is their default
(`default_style()`).

**Flow.** `/cover?id=&style=` returns a preview. Apply (`/api/cover/apply`): render, upload
(`POST /api/playlist/{id}/image`), save `cover = {style, sig, nid, at, rev, hash}` in the configuration (`hash`: the
first 16 hex digits of the SHA-256 of the uploaded image, `covers.digest()`). Own image
(`/api/cover/upload`): `cover = {style: "eigenes", at, rev}`. Remove (`/api/cover/remove`): delete the image in Navidrome,
remove `cover` – for a format `cover = {style: "none"}` instead, so that it does not get its format cover again
(`status()` treats `none` like no cover; the sheet offers “Navidrome default” for a format even before its cover first
came). All of them require the playlist to be in Navidrome already. After applying, the image name Navidrome reports
for the playlist (`uploadedImage`, `covers.image_name()`) is kept as `cover.img`, and the checksum of the image as
Navidrome serves it as `cover.hash` (`served_digest()`).

**Automatic renewal.** `refresh_auto()` runs after every sync: for every active playlist with a designed
style (not `eigenes`) that is in Navidrome, the signature (`signature()`: hash of covers, the four largest
bands, name and color) is recalculated. If it differs from `cover.sig` or Navidrome has created the playlist anew
(`cover.nid` ≠ ID), it is rendered and uploaded again – for a smart playlist on favorites or plays only while its owner's
list can be read. That way a new Daily Mix gets its matching cover every day. Errors with one cover
do not stop the run.

**Formats get their cover by themselves.** A format without `cover` gets the style of `default_style()` in the same
pass – but only if Navidrome reports no image of its own for it (`uploadedImage` empty, so an image set in Navidrome
stays) and not after it was removed (`none`). It is noted as `cover = {style: "format", auto: true, at, sig, nid, img}`.
For the format style the signature also covers its texts (format, title, the person's name, whether it is the family, minutes,
rhythm, server language), so a renamed person or another language gets a new cover. A playlist that is no longer a
format (e.g. rediscover moved to one world) loses its format cover again: the image in Navidrome is deleted and
`cover` removed. The checklist (“Give a playlist a cover”) does not count `auto` covers.

**Images set in Navidrome itself stay.** After every upload `refresh_auto()` reads once which image Navidrome now
reports (`uploadedImage`) and keeps it as `cover.img`, and the checksum of the image as Navidrome serves it right after
the upload as `cover.hash` (`served_digest()`; that of the uploaded data if it cannot be fetched). If
Navidrome later reports another name for the same playlist (`nid` unchanged), it was set there by hand: `cover =
{style: "navidrome", at, rev, nid}` – never renewed, shown as the playlist's image in Tuttiphon, the sheet says so. If
it reports none any more, it was removed there: `none`. The name alone is not enough: Navidrome names the file after
the playlist (`<id>_<name>.<type>`), so an image of the same type set by hand keeps it. Therefore, before every
renewal, `set_by_hand()` fetches the image Navidrome serves (`getCoverArt` of `pl-<id>` without a size – the uploaded
file byte for byte, `NativeApi.playlist_image()`) and compares its checksum with `cover.hash`: another image, the
same name – set by hand, it stays. Without `hash` or when the image cannot be fetched – an
answer that is not an image (`navidrome.cover_art()` checks the content type) counts as that –, only the name
counts, and the cover is renewed. Without the field `uploadedImage` (older Navidrome) nothing is
compared. If Navidrome creates such a playlist anew (`cover.nid` ≠ ID), the image set there is gone with it: `cover`
is removed, and a format gets its own cover again in the same pass.

**Writing back.** `tasks._refresh_covers()` keeps a copy of every `cover` before the pass and writes its results into
the fresh configuration only where `cover` is still exactly as before – a choice made during the run wins. So that Navidrome
has its image too, the run and `/api/cover/*` take turns (`covers.CHANGING`, held for the upload and the entry in the
configuration), and the run uploads or deletes nothing if `cover` is no longer the one it started with (`_unchanged()`).

**Own images stay.** `/api/cover/upload` stores a copy under `state/eigene-cover/<playlist-id>.img` (an id
with other characters than letters a–z, digits, `-` and `_`: `h-<checksum>.img`) and
remembers the Navidrome ID in `cover.nid`. If Navidrome has created the playlist anew (season over and back again, pause,
trash and back), `refresh_auto()` uploads the copy again (`_restore_own()`). Older own covers without a
copy only take over the new ID. `refresh_auto()` cleans up copies of playlists without their own cover (nothing
younger than an hour and nothing “Undo” can still bring back); `/api/cover/remove` deletes the copy along with it.

**The `cover` field belongs to the server** (see [above](#fields-owned-by-the-server)): the interface cannot
set it; it reads the version `v` (`rev` + `sig` or `at`) from it in `status()` for the image URL.

## Images (`app/images.py`)

The interface loads images only through Tuttiphon; the Navidrome credentials stay in the server.

| Path | Source | Cache |
|---|---|---|
| `/img/<id>?s=<size>` | Subsonic `getCoverArt` (admin) for album (`al-…`) and artist images (`ar-…`) | disk: `state/cache/img/<2 chars>/<sha1>.<webp\|jpeg\|png>`; after 14 days the next request fetches the image again (see below); browser 7 days, “no image” (404) 1 hour |
| `/live/pl-<id>?s=<size>&v=<version>` | playlist image from Navidrome (changes) | in memory only, key (ID, size, version), cleared from 200 entries on; browser 1 day |
| `/cover?id=&style=` | rendered preview | none |

IDs must match `^[A-Za-z0-9_:.\-]{3,120}$`, `/live/` only accepts `pl-…`. The size is rounded to 64, 150, 300 or
600. The version `v` for `/live/` comes from the playlist's state; a new cover results in a new URL.

**Image cache on disk** (`get_image()`): if the file is younger than 14 days (`MAX_AGE`, modification time), it comes
straight from disk. Otherwise – also with a time in the future, the clock was wrong then – Tuttiphon asks Navidrome again,
so a cover changed in Navidrome appears by itself.
If Navidrome is unreachable, the old image applies; if Navidrome no longer returns an image, the file is deleted.
`tasks.tidy()` deletes images once a day that have not been renewed for 60 days ([Data model](02-data-model.md#tidying-up--taskstidy)).

**Placeholders.** For artists without their own image, Navidrome returns a placeholder (star) instead of an error.
That is why the library cache asks the native API which artists and albums have a real image
(`imageHash`). By default, `Library.artist_ids()` only returns artists with a real image, `Library.covers()` only
albums with a cover; where no ID comes back, the interface shows its own placeholder (record or initials).

`artist_info()` fetches the biography (without links), Last.fm address and similar artists via Subsonic `getArtistInfo2`
and keeps them for a week in `state/cache/artist_info.json` (a date in the future does not count: the clock was wrong
then); if the request fails, the old data applies. The band window
waits for it at most 15 s (`navidrome.QUICK`), then opens without a biography, and none is asked for during the next 20 s
– nor while Navidrome does not answer other questions. A slow biography does not hold up the images: Navidrome may be
waiting for Last.fm itself.

## Library cache (`app/library.py`)

`CACHE` (`LibraryCache`) holds the song list as `rules.Library` for preview, matrix, suggestions and writing.

- **Loading:** Subsonic `search3` with an empty query in pages of 500 (`Navidrome.all_songs()`) – always with the admin
  access and the average rating as an approximation (`ratings_exact: false`, `user` and `source` `None`): the shared
  list is neutral, `_load()` removes the stars, favorites and plays of the admin access (its stars stay only if Navidrome names no
  average at all). A person's own view is the song list of their account
  (`stats.songs_for()`, laid over this list; `mixer.person_lib()` for mixes) when its password is stored.
- **Additional data** via the native API: `album_meta()` (album → has cover, `dominantColor`) and `artist_meta()`
  (artist → has image); if they fail, all count as “with image”. `added_texts()`: the texts of the tags `subtitle` and
  `albumversion`; if that fails, those of the previous list stay. Real file paths, embedded lyrics and the titles of
  songs with a subtitle are loaded by `real_paths()` only when needed (`path_loader`).
- **Validity:** until Navidrome scans. After 15 minutes (`MAX_AGE`) a request asks for it in the background
  (`scan_stamp()`: time, number of songs and folders of the last scan); without a new scan the list stays, at most 6 hours (`FULL_AGE`).
  `get(force=True)` and `invalidate()` force a reload (after every scan, after set stars, after
  changing the credentials or one's own password). One request loads, parallel ones wait for it – pages at most 20 s and
  only as long as Navidrome is there: otherwise they keep the previous list (runs do not, `get(old_ok=False)`). The file paths stay for the next list if there was no scan in between.
- `loaded_at` goes into the cache keys of `web._memoized()`; together with the modification time of
  `config.json`, the date and `stats.revision()` (stars, favorites and plays of the accounts), it determines when
  expensive responses (playlists, suggestions, matrix …) are recalculated.

## Navidrome calls in this chapter

`app/navidrome.py` encapsulates both APIs (structure: [Architecture](01-architecture.md)). The Subsonic API authenticates on every
call with a token (MD5 of password and salt); the native API (`NativeApi`) signs in once, renews its
token with every response, signs in again once on HTTP 401 and waits on HTTP 429 (sign-in limit). Sessions
are reused per account (`native_session()`; `account_session()` for the small requests on a person's account does not
wait for the sign-in limit).

| Call | API | Used for |
|---|---|---|
| `search3` | Subsonic | song list for the library cache |
| `getCoverArt` | Subsonic | images, cover material |
| `getArtistInfo2` | Subsonic | biography, similar artists |
| `createPlaylist` | Subsonic | “Keep this mix” |
| `GET /api/playlist` | native | Navidrome playlists with path, owner, `public` |
| `PUT /api/playlist/{id}` | native | name, comment, `public`, `ownerId` (only the fields sent) |
| `getPlaylist` (signed in as the owner) | Subsonic | self-check for smart playlists: Navidrome evaluates a smart playlist freshly only for its owner; the returned entries are counted, without missing files (`selfcheck.owner_count()`) |
| `GET /api/playlist/{id}/tracks` (`_end=1`), then `GET /api/playlist/{id}` | native | self-check for mixes: `songCount` (`NativeApi.playlist_count()`) |
| `DELETE /api/playlist/{id}` | native | delete removed playlists |
| `POST`/`DELETE /api/playlist/{id}/image` | native | upload or remove covers |
| `GET /api/user` | native | accounts → IDs for `ownerId`; the same list determines roles (`auth.navidrome_users()`, [Security](07-security.md#roles)) |
| `POST /api/user` | native | the family's account when it is set up (`NativeApi.create_user()`, `POST /api/family` – [API](03-api.md#settings--credentials)) |
| `GET /api/album`, `/api/artist`, `/api/song` | native | image info, main color, real file paths |
| `GET /api/tag?tag_name=…` | native | the texts of `subtitle` and `albumversion` (`library.added_texts()`) |
