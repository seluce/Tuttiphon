// Once Deezer has closed its public interface (S.status.deezer.closed, app/deezerapi.py), the interface no longer names it:
// English text that names Deezer → the text that takes its place. t() swaps them (withoutDeezer() in i18n.svelte.js) – for
// all pages at once and back again should Deezer return. Texts not listed belong to switches and buttons that are left out
// then (tests/js/without-deezer.test.js). The new texts are translated like all others: locales/<lang>/without-deezer.js.
export const WITHOUT_DEEZER = {
  'Deezer':
    'Stars',
  'Deezer stars':
    'Stars',
  'Star ratings from Deezer':
    'Stars',
  'Set Deezer stars':
    'Set stars',
  'Set stars from Deezer':
    'Set stars',
  'Deezer rating':
    'Star rating',
  'Deezer & library':
    'Stars & library',
  'Deezer rank':
    'Popularity rank',
  'Deezer: {found} found, {n} star set':
    'Stars: {found} songs found, {n} set',
  'Deezer: {found} found, {n} stars set':
    'Stars: {found} songs found, {n} set',
  'look up new songs on Deezer and set stars':
    'look up new songs and set stars',
  'Looking up songs on Deezer':
    'Looking up songs',
  'Deezer knows a popularity rank from 0 to about 1 million for almost every song – the higher, the more popular. Tuttiphon turns this into stars – and “Only the hits” takes the songs with the most stars.':
    'Almost every song has a popularity rank from 0 to about 1 million – the higher, the more popular. Tuttiphon turns this into stars – and “Only the hits” takes the songs with the most stars.',
  'This is how {n} songs with a known Deezer rank are distributed; {missing} were not found on Deezer.':
    'This is how {n} songs with a known rank are distributed; {missing} were not found.',
  'This is how {n} songs with a known Deezer rank are distributed.':
    'This is how {n} songs with a known rank are distributed.',
  'All stars are set again from the stored ranks with the new levels – without asking Deezer again. Stars given by hand stay, unless you allow overwriting below.':
    'All stars are set again from the stored ranks with the new levels. Stars given by hand stay, unless you allow overwriting below.',
  'When Deezer does not know a song':
    'Rating new songs',
  'For songs Deezer does not find – and for all songs while Deezer does not answer – the number of ListenBrainz listeners decides the stars. Only works for files with a MusicBrainz ID, as Lidarr and Picard write them. Songs with a Deezer rank keep it.':
    'The number of ListenBrainz listeners decides the stars. Only works for files with a MusicBrainz ID, as Lidarr and Picard write them. Stars given so far stay.',
  'Checks {n} songs on Deezer again every night in the time window of the night analysis – always the ones unchecked the longest, so the stars stay up to date.':
    'Checks up to {n} songs rated by ListenBrainz again every night in the time window of the night analysis – always the ones unchecked the longest, so the stars stay up to date.',
  'ListenBrainz and Deezer are turned off':
    'ListenBrainz is turned off',
  'ListenBrainz knows {lb}, Deezer {dz}':
    'ListenBrainz knows {lb}',
  'At night Tuttiphon works through everything still open with no time limit – first the measurement, then the AI. Ends at the latest at the end of the time window and before the daily refresh. New music arriving during this time is processed afterwards. The nightly Deezer refresh and the weekly cover search also run in this window.':
    'At night Tuttiphon works through everything still open with no time limit – first the measurement, then the AI. Ends at the latest at the end of the time window and before the daily refresh. New music arriving during this time is processed afterwards. The nightly refresh of the stars and the weekly cover search also run in this window.',
  'At night Tuttiphon works through whatever is still open, without a time limit. On a NAS the first pass of a large library takes several nights – after that only new songs are left. The nightly Deezer refresh and the weekly cover search also run in this window.':
    'At night Tuttiphon works through whatever is still open, without a time limit. On a NAS the first pass of a large library takes several nights – after that only new songs are left. The nightly refresh of the stars and the weekly cover search also run in this window.',
  'For bands without a music world, Tuttiphon works out where they fit – from similar bands on ListenBrainz and Deezer, tags, genres, the music styles of the AI sound analysis and the scene catalog. With match rate and reasoning.':
    'For bands without a music world, Tuttiphon works out where they fit – from similar bands on ListenBrainz, tags, genres, the music styles of the AI sound analysis and the scene catalog. With match rate and reasoning.',
  'Then there are no personal statistics and no Deezer stars of your own until you enter it again. You can still sign in.':
    'Then there are no personal statistics and no stars of your own until you enter it again. You can still sign in.',
  'For Tuttiphon to show your statistics and set Deezer stars in your account, it needs your Navidrome password once – the same as in your music app. It stays on your NAS.':
    'For Tuttiphon to show your statistics and set stars in your account, it needs your Navidrome password once – the same as in your music app. It stays on your NAS.',
  'No sound vectors yet – the AI sound analysis of the Docker image adds them night by night. Until then the plugin answers with similar bands from ListenBrainz, Deezer and Last.fm and with the genres.':
    'No sound vectors yet – the AI sound analysis of the Docker image adds them night by night. Until then the plugin answers with similar bands from ListenBrainz and Last.fm and with the genres.',
  'Sees and changes everything: all playlists, music worlds, vibes, people and all settings – including Deezer, lyrics and conversion.':
    'Sees and changes everything: all playlists, music worlds, vibes, people and all settings – including stars, lyrics and conversion.',
  'If you like, Tuttiphon regularly checks whether new music has landed in the music folder, e.g. from Lidarr, and processes it right away: convert, search lyrics, scan Navidrome, rate on Deezer.':
    'If you like, Tuttiphon regularly checks whether new music has landed in the music folder, e.g. from Lidarr, and processes it right away: convert, search lyrics, scan Navidrome, set stars.',
  'Once a day, at the time of the daily refresh, Tuttiphon backs up everything that cannot be restored on its own: settings, people, music worlds and playlists, credentials, Deezer status, sound analysis, listening history for the recap and the saved original playlists. Not images and logs.':
    'Once a day, at the time of the daily refresh, Tuttiphon backs up everything that cannot be restored on its own: settings, people, music worlds and playlists, credentials, song ranks, sound analysis, listening history for the recap and the saved original playlists. Not images and logs.',
  'For albums without any picture, Tuttiphon fetches a cover – from the Cover Art Archive via the MusicBrainz ID, otherwise from Deezer – and places it as cover.jpg next to the music. Existing pictures stay, and new albums get two days so Lidarr can place its own.':
    'For albums without any picture, Tuttiphon fetches a cover – from the Cover Art Archive via the MusicBrainz ID – and places it as cover.jpg next to the music. Existing pictures stay, and new albums get two days so Lidarr can place its own.',
  'Goes through the most important settings once more: connection, conversion, lyrics, understanding music, Deezer stars and what runs by itself. Apart from the connection, nothing changes until you tap “Finish”.':
    'Goes through the most important settings once more: connection, conversion, lyrics, understanding music, stars and what runs by itself. Apart from the connection, nothing changes until you tap “Finish”.',
  'Deezer knows how popular almost every song is. Tuttiphon turns that into stars in Navidrome: apps like Symfonium then sort the top tracks of every band correctly, and the “Only the hits” playlists know which songs are the hits. No Deezer account needed.':
    'ListenBrainz knows how many people listen to a song. Tuttiphon turns that into stars in Navidrome: apps like Symfonium then sort the top tracks of every band correctly, and the “Only the hits” playlists know which songs are the hits. No ListenBrainz account needed.',
  'Stars someone gave by hand stay – Deezer only rates the other songs.':
    'Stars someone gave by hand stay – only the other songs are rated.',
  'The Deezer rating replaces stars given by hand too.':
    'The rating replaces stars given by hand too.',
  '“Playlists” rebuilds the mixes that are due and switches seasons. “Everything” also runs the steps of “Update everything” – conversion, lyrics, covers, understanding music and Deezer, as far as they are on.':
    '“Playlists” rebuilds the mixes that are due and switches seasons. “Everything” also runs the steps of “Update everything” – conversion, lyrics, covers, understanding music and stars, as far as they are on.',
  'With ListenBrainz or Deezer, Tuttiphon shows bands here that resemble your favorites but are not in the library yet.':
    'With ListenBrainz, Tuttiphon shows bands here that resemble your favorites but are not in the library yet.',
  'Tags and similar bands for this band come with the next run of “Understand music” – from ListenBrainz and Deezer (Settings → Intelligence).':
    'Tags and similar bands for this band come with the next run of “Understand music” – from ListenBrainz (Settings → Intelligence).',
  'Get Deezer stars: Home → Update everything':
    'Get stars: Home → Update everything',
  '<b>“Update everything”</b> runs all steps in order – convert, lyrics, covers, sound analysis, playlists, scan, Deezer stars. Which steps take part you set under <a class="link" href="#/einstellungen/ablaeufe">Settings → Automation</a>; the log is under <a class="link" href="#/verlauf">History</a>.':
    '<b>“Update everything”</b> runs all steps in order – convert, lyrics, covers, sound analysis, playlists, scan, stars. Which steps take part you set under <a class="link" href="#/einstellungen/ablaeufe">Settings → Automation</a>; the log is under <a class="link" href="#/verlauf">History</a>.',
  'For “Only the hits” and the order of top songs in apps like Symfonium, Tuttiphon gives stars by popularity on Deezer – day to day only for new songs. A match only counts if band and title fit.':
    'For “Only the hits” and the order of top songs in apps like Symfonium, Tuttiphon gives stars by popularity on ListenBrainz – day to day only for new songs.',
  'Under <a class="link" href="#/einstellungen/deezer">Settings → Deezer stars</a> you set how many stars each popularity rank gets – the chart shows the distribution right away.':
    'Under <a class="link" href="#/einstellungen/deezer">Settings → Stars</a> you set how many stars each popularity rank gets – the chart shows the distribution right away.',
  'The analysis works through what is open at night. The AI’s first pass takes several nights on a NAS; after that only new songs are added. Similar bands and tags come from ListenBrainz and Deezer, free and without a key. Details are in the <a class="link" href="https://github.com/seluce/tuttiphon/blob/main/docs/06-intelligence.md" target="_blank" rel="noopener">handbook</a>.':
    'The analysis works through what is open at night. The AI’s first pass takes several nights on a NAS; after that only new songs are added. Similar bands and tags come from ListenBrainz, free and without a key. Details are in the <a class="link" href="https://github.com/seluce/tuttiphon/blob/main/docs/06-intelligence.md" target="_blank" rel="noopener">handbook</a>.',
  'If you like, Tuttiphon watches the music folder (<a class="link" href="#/einstellungen/ablaeufe">Settings → Automation → Folder watch</a>). New music – e.g. from Lidarr – is then processed on its own: converted, lyrics, scan, sound, Deezer stars.':
    'If you like, Tuttiphon watches the music folder (<a class="link" href="#/einstellungen/ablaeufe">Settings → Automation → Folder watch</a>). New music – e.g. from Lidarr – is then processed on its own: converted, lyrics, scan, sound, stars.',
  '<b>Missing covers:</b> for albums without any picture, Tuttiphon fetches one (Cover Art Archive or Deezer) and saves it as cover.jpg next to the music. Existing pictures stay untouched.':
    '<b>Missing covers:</b> for albums without any picture, Tuttiphon fetches one (Cover Art Archive) and saves it as cover.jpg next to the music. Existing pictures stay untouched.',
  'Every day Tuttiphon backs up everything that cannot be restored on its own – settings, playlists, credentials, Deezer, sound analysis and the listening history – as a ZIP file. Under <a class="link" href="#/einstellungen/sicherung">Settings → Backup</a> you back up right away, download backups and set how many are kept.':
    'Every day Tuttiphon backs up everything that cannot be restored on its own – settings, playlists, credentials, song ranks, sound analysis and the listening history – as a ZIP file. Under <a class="link" href="#/einstellungen/sicherung">Settings → Backup</a> you back up right away, download backups and set how many are kept.',
  'You say <b>who</b> should play and <b>what</b> kind of mood – from that, Tuttiphon builds playlists that keep themselves up to date: new albums are included automatically, stars from Deezer pick out the hits, and what you listen to in your music apps makes the suggestions personal.':
    'You say <b>who</b> should play and <b>what</b> kind of mood – from that, Tuttiphon builds playlists that keep themselves up to date: new albums are included automatically, stars by popularity pick out the hits, and what you listen to in your music apps makes the suggestions personal.',
  'Does Deezer overwrite my own stars?':
    'Does Tuttiphon overwrite my own stars?',
  'No. Tuttiphon recognizes stars you changed yourselves and leaves them alone – Deezer only fills gaps and updates stars it set itself.':
    'No. Tuttiphon recognizes stars you changed yourselves and leaves them alone – it only fills gaps and updates stars it set itself.',
  'Popularity of a song on Deezer, from 0 to about 1 million; it is turned into stars.':
    'Popularity of a song, from 0 to about 1 million; it is turned into stars.',
  'Everything can be adjusted: home page, Navidrome server, users & rights, Deezer stars, lyrics, Opus conversion and what “Update everything” does.':
    'Everything can be adjusted: home page, Navidrome server, users & rights, stars, lyrics, Opus conversion and what “Update everything” does.',
}
