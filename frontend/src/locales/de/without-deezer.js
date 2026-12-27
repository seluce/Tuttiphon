// The texts that take the place of those naming Deezer once it has closed its interface (lib/without-deezer.js)
export default {
  'Stars':
    'Sterne',
  'Set stars':
    'Sterne setzen',
  'Star rating':
    'Sterne-Bewertung',
  'Stars & library':
    'Sterne & Bibliothek',
  'Popularity rank':
    'Beliebtheits-Rang',
  'Stars: {found} songs found, {n} set':
    'Sterne: {found} Songs gefunden, {n} gesetzt',
  'look up new songs and set stars':
    'neue Songs nachschlagen und Sterne setzen',
  'Looking up songs':
    'Songs nachschlagen',
  'Almost every song has a popularity rank from 0 to about 1 million – the higher, the more popular. Tuttiphon turns this into stars – and “Only the hits” takes the songs with the most stars.':
    'Fast jeder Song hat einen Beliebtheits-Rang von 0 bis ca. 1 Mio. – je höher, desto beliebter. Daraus macht Tuttiphon Sterne – und „Nur die Hits“ nimmt die Songs mit den meisten Sternen.',
  'This is how {n} songs with a known rank are distributed; {missing} were not found.':
    'So verteilen sich {n} Songs mit bekanntem Rang; {missing} wurden nicht gefunden.',
  'This is how {n} songs with a known rank are distributed.':
    'So verteilen sich {n} Songs mit bekanntem Rang.',
  'All stars are set again from the stored ranks with the new levels. Stars given by hand stay, unless you allow overwriting below.':
    'Alle Sterne werden aus den gespeicherten Rängen mit den neuen Stufen neu gesetzt. Von Hand vergebene Sterne bleiben, außer du erlaubst unten das Überschreiben.',
  'Rating new songs':
    'Neue Songs bewerten',
  'The number of ListenBrainz listeners decides the stars. Only works for files with a MusicBrainz ID, as Lidarr and Picard write them. Stars given so far stay.':
    'Die Zahl der Hörer bei ListenBrainz entscheidet über die Sterne. Klappt nur bei Dateien mit MusicBrainz-ID, wie Lidarr und Picard sie schreiben. Bisherige Sterne bleiben.',
  'Checks up to {n} songs rated by ListenBrainz again every night in the time window of the night analysis – always the ones unchecked the longest, so the stars stay up to date.':
    'Prüft jede Nacht im Zeitfenster der Nachtanalyse bis zu {n} von ListenBrainz bewertete Songs neu – immer die am längsten nicht geprüften, so bleiben die Sterne aktuell.',
  'ListenBrainz is turned off':
    'ListenBrainz ist ausgeschaltet',
  'ListenBrainz knows {lb}':
    'ListenBrainz kennt {lb}',
  'At night Tuttiphon works through everything still open with no time limit – first the measurement, then the AI. Ends at the latest at the end of the time window and before the daily refresh. New music arriving during this time is processed afterwards. The nightly refresh of the stars and the weekly cover search also run in this window.':
    'Nachts arbeitet Tuttiphon ohne Zeitlimit alles ab, was noch offen ist – erst die Messung, dann die KI. Endet spätestens zum Ende des Zeitfensters und vor der täglichen Auffrischung. Neue Musik wird in dieser Zeit erst danach verarbeitet. In diesem Zeitfenster laufen auch das nächtliche Auffrischen der Sterne und die wöchentliche Cover-Suche.',
  'At night Tuttiphon works through whatever is still open, without a time limit. On a NAS the first pass of a large library takes several nights – after that only new songs are left. The nightly refresh of the stars and the weekly cover search also run in this window.':
    'Nachts arbeitet Tuttiphon ohne Zeitlimit ab, was noch offen ist. Auf einem NAS dauert der erste Durchgang einer großen Bibliothek mehrere Nächte – danach sind nur noch neue Songs dran. In diesem Zeitfenster laufen auch das nächtliche Auffrischen der Sterne und die wöchentliche Cover-Suche.',
  'For bands without a music world, Tuttiphon works out where they fit – from similar bands on ListenBrainz, tags, genres, the music styles of the AI sound analysis and the scene catalog. With match rate and reasoning.':
    'Für Bands ohne Musikwelt rechnet Tuttiphon aus, wohin sie passen – aus ähnlichen Bands von ListenBrainz, Tags, Genres, den Musikstilen der KI-Klanganalyse und dem Szenen-Katalog. Mit Trefferquote und Begründung.',
  'Then there are no personal statistics and no stars of your own until you enter it again. You can still sign in.':
    'Dann gibt es keine persönliche Statistik und keine eigenen Sterne mehr, bis du es wieder einträgst. Anmelden kannst du dich trotzdem.',
  'For Tuttiphon to show your statistics and set stars in your account, it needs your Navidrome password once – the same as in your music app. It stays on your NAS.':
    'Damit Tuttiphon deine Statistik zeigen und Sterne in deinem Konto setzen kann, braucht es einmal dein Navidrome-Passwort – dasselbe wie in deiner Musik-App. Es bleibt auf eurem NAS.',
  'No sound vectors yet – the AI sound analysis of the Docker image adds them night by night. Until then the plugin answers with similar bands from ListenBrainz and Last.fm and with the genres.':
    'Noch keine Klangvektoren – die KI-Klanganalyse des Docker-Images ergänzt sie Nacht für Nacht. Bis dahin antwortet das Plugin mit ähnlichen Bands aus ListenBrainz und Last.fm und mit den Genres.',
  'Sees and changes everything: all playlists, music worlds, vibes, people and all settings – including stars, lyrics and conversion.':
    'Sieht und ändert alles: alle Playlists, Musikwelten, Richtungen, Personen und alle Einstellungen – auch Sterne, Lyrics und Umwandlung.',
  'If you like, Tuttiphon regularly checks whether new music has landed in the music folder, e.g. from Lidarr, and processes it right away: convert, search lyrics, scan Navidrome, set stars.':
    'Auf Wunsch schaut Tuttiphon regelmäßig, ob neue Musik im Musikordner gelandet ist, z. B. von Lidarr, und verarbeitet sie gleich: umwandeln, Lyrics suchen, Navidrome scannen, Sterne setzen.',
  'Once a day, at the time of the daily refresh, Tuttiphon backs up everything that cannot be restored on its own: settings, people, music worlds and playlists, credentials, song ranks, sound analysis, listening history for the recap and the saved original playlists. Not images and logs.':
    'Tuttiphon sichert einmal am Tag zur Uhrzeit der täglichen Auffrischung alles, was sich nicht von selbst wiederherstellen lässt: Einstellungen, Personen, Musikwelten und Playlists, Zugangsdaten, Ränge der Songs, Klanganalyse, Hörverlauf für den Rückblick und die gesicherten Original-Playlists. Bilder und Protokolle nicht.',
  'For albums without any picture, Tuttiphon fetches a cover – from the Cover Art Archive via the MusicBrainz ID – and places it as cover.jpg next to the music. Existing pictures stay, and new albums get two days so Lidarr can place its own.':
    'Für Alben ganz ohne Bild holt Tuttiphon ein Cover – vom Cover Art Archive über die MusicBrainz-ID – und legt es als cover.jpg neben die Musik. Vorhandene Bilder bleiben, und neue Alben bekommen zwei Tage Zeit, damit Lidarr sein eigenes ablegen kann.',
  'Goes through the most important settings once more: connection, conversion, lyrics, understanding music, stars and what runs by itself. Apart from the connection, nothing changes until you tap “Finish”.':
    'Geht die wichtigsten Einstellungen noch einmal durch: Verbindung, Umwandlung, Lyrics, Musik verstehen, Sterne und was von selbst läuft. Außer der Verbindung ändert sich nichts, bis du auf „Fertig“ tippst.',
  'ListenBrainz knows how many people listen to a song. Tuttiphon turns that into stars in Navidrome: apps like Symfonium then sort the top tracks of every band correctly, and the “Only the hits” playlists know which songs are the hits. No ListenBrainz account needed.':
    'ListenBrainz weiß, wie viele Menschen einen Song hören. Daraus macht Tuttiphon Sterne in Navidrome: Apps wie Symfonium sortieren dann die Top-Titel jeder Band richtig, und die „Nur die Hits“-Playlists wissen, welche Songs die Hits sind. Ein ListenBrainz-Konto brauchst du nicht.',
  'Stars someone gave by hand stay – only the other songs are rated.':
    'Sterne, die jemand von Hand vergeben hat, bleiben – bewertet werden nur die übrigen Songs.',
  'The rating replaces stars given by hand too.':
    'Die Bewertung ersetzt auch von Hand vergebene Sterne.',
  '“Playlists” rebuilds the mixes that are due and switches seasons. “Everything” also runs the steps of “Update everything” – conversion, lyrics, covers, understanding music and stars, as far as they are on.':
    '„Playlists“ baut fällige Mixe neu und wechselt die Saisons. „Alles“ führt zusätzlich die Schritte von „Alles aktualisieren“ aus – Umwandlung, Lyrics, Cover, Musik verstehen und Sterne, soweit eingeschaltet.',
  'With ListenBrainz, Tuttiphon shows bands here that resemble your favorites but are not in the library yet.':
    'Mit ListenBrainz zeigt Tuttiphon hier Bands, die euren Lieblingen ähneln, aber noch nicht in der Bibliothek sind.',
  'Tags and similar bands for this band come with the next run of “Understand music” – from ListenBrainz (Settings → Intelligence).':
    'Tags und ähnliche Bands zu dieser Band kommen mit dem nächsten Lauf von „Musik verstehen“ – von ListenBrainz (Einstellungen → Intelligenz).',
  'Get stars: Home → Update everything':
    'Sterne holen: Startseite → Alles aktualisieren',
  '<b>“Update everything”</b> runs all steps in order – convert, lyrics, covers, sound analysis, playlists, scan, stars. Which steps take part you set under <a class="link" href="#/einstellungen/ablaeufe">Settings → Automation</a>; the log is under <a class="link" href="#/verlauf">History</a>.':
    '<b>„Alles aktualisieren“</b> erledigt alle Schritte der Reihe nach – umwandeln, Lyrics, Cover, Klanganalyse, Playlists, Scan, Sterne. Welche Schritte dabei sind, legst du unter <a class="link" href="#/einstellungen/ablaeufe">Einstellungen → Abläufe</a> fest; das Protokoll steht unter <a class="link" href="#/verlauf">Verlauf</a>.',
  'For “Only the hits” and the order of top songs in apps like Symfonium, Tuttiphon gives stars by popularity on ListenBrainz – day to day only for new songs.':
    'Für „Nur die Hits“ und die Reihenfolge der Top-Titel in Apps wie Symfonium vergibt Tuttiphon Sterne nach der Beliebtheit bei ListenBrainz – im Alltag nur für neue Songs.',
  'Under <a class="link" href="#/einstellungen/deezer">Settings → Stars</a> you set how many stars each popularity rank gets – the chart shows the distribution right away.':
    'Unter <a class="link" href="#/einstellungen/deezer">Einstellungen → Sterne</a> legst du fest, wie viele Sterne welcher Beliebtheits-Rang bekommt – die Grafik zeigt die Verteilung sofort.',
  'The analysis works through what is open at night. The AI’s first pass takes several nights on a NAS; after that only new songs are added. Similar bands and tags come from ListenBrainz, free and without a key. Details are in the <a class="link" href="https://github.com/seluce/tuttiphon/blob/main/docs/06-intelligence.md" target="_blank" rel="noopener">handbook</a>.':
    'Die Analyse arbeitet nachts ab, was offen ist. Der erste Durchgang der KI dauert auf dem NAS mehrere Nächte, danach kommen nur neue Songs dazu. Ähnliche Bands und Tags kommen von ListenBrainz, kostenlos und ohne Schlüssel. Einzelheiten stehen im <a class="link" href="https://github.com/seluce/tuttiphon/blob/main/docs/06-intelligence.md" target="_blank" rel="noopener">Handbuch</a>.',
  'If you like, Tuttiphon watches the music folder (<a class="link" href="#/einstellungen/ablaeufe">Settings → Automation → Folder watch</a>). New music – e.g. from Lidarr – is then processed on its own: converted, lyrics, scan, sound, stars.':
    'Auf Wunsch überwacht Tuttiphon den Musikordner (<a class="link" href="#/einstellungen/ablaeufe">Einstellungen → Abläufe → Ordner-Überwachung</a>). Neue Musik – etwa von Lidarr – wird dann von selbst verarbeitet: umgewandelt, Lyrics, Scan, Klang, Sterne.',
  '<b>Missing covers:</b> for albums without any picture, Tuttiphon fetches one (Cover Art Archive) and saves it as cover.jpg next to the music. Existing pictures stay untouched.':
    '<b>Fehlende Cover:</b> Für Alben ganz ohne Bild holt Tuttiphon eins (Cover Art Archive) und legt es als cover.jpg neben die Musik. Vorhandene Bilder bleiben unangetastet.',
  'Every day Tuttiphon backs up everything that cannot be restored on its own – settings, playlists, credentials, song ranks, sound analysis and the listening history – as a ZIP file. Under <a class="link" href="#/einstellungen/sicherung">Settings → Backup</a> you back up right away, download backups and set how many are kept.':
    'Jeden Tag sichert Tuttiphon alles, was sich nicht von selbst wiederherstellen lässt – Einstellungen, Playlists, Zugangsdaten, Ränge der Songs, Klanganalyse und den Hörverlauf – als ZIP-Datei. Unter <a class="link" href="#/einstellungen/sicherung">Einstellungen → Sicherung</a> sicherst du sofort, lädst Sicherungen herunter und legst fest, wie viele bleiben.',
  'You say <b>who</b> should play and <b>what</b> kind of mood – from that, Tuttiphon builds playlists that keep themselves up to date: new albums are included automatically, stars by popularity pick out the hits, and what you listen to in your music apps makes the suggestions personal.':
    'Ihr sagt, <b>wer</b> spielen soll und <b>was</b> für eine Stimmung – Tuttiphon baut daraus Playlists, die sich selbst aktuell halten: Neue Alben sind automatisch dabei, Sterne nach Beliebtheit sortieren die Hits heraus, und was ihr in euren Musik-Apps hört, macht die Vorschläge persönlich.',
  'Does Tuttiphon overwrite my own stars?':
    'Überschreibt Tuttiphon meine eigenen Sterne?',
  'No. Tuttiphon recognizes stars you changed yourselves and leaves them alone – it only fills gaps and updates stars it set itself.':
    'Nein. Sterne, die ihr selbst geändert habt, erkennt Tuttiphon und lässt sie stehen – es füllt nur Lücken und aktualisiert Sterne, die es selbst gesetzt hat.',
  'Popularity of a song, from 0 to about 1 million; it is turned into stars.':
    'Beliebtheit eines Songs, von 0 bis ca. 1 Mio.; daraus werden Sterne.',
  'Everything can be adjusted: home page, Navidrome server, users & rights, stars, lyrics, Opus conversion and what “Update everything” does.':
    'Alles anpassbar: Startseite, Navidrome-Server, Benutzer & Rechte, Sterne, Lyrics, Opus-Umwandlung und was „Alles aktualisieren“ tut.',
}
