// Discover, statistics and recap, history, artist/song/cover sheets, mini player, track lists and shared helpers
// (pages/Discover.svelte, pages/discover/, pages/Stats.svelte, pages/stats/, pages/History.svelte, components/sheets/,
// MiniPlayer, TrackList, ArtistChips, ArtistPicker, GlyphButton, Carousel, ChipEditor, HistoryRows, ModalHost,
// SheetHost; lib/discover.js, artist.js, player.svelte.js, push.js, state.svelte.js, overlay.svelte.js, account.js)
export default {
  // pages/Discover.svelte
  'Discover': 'Entdecken',
  'For all of you': 'Für euch',
  'For you': 'Für dich',
  'Ready-made playlists from your library – matching your preferences and the season. One click creates them, ✕ hides a suggestion for six months.': 'Fertige Playlists aus eurer Bibliothek – passend zu euren Vorlieben und zur Jahreszeit. Ein Klick legt sie an, ✕ blendet einen Vorschlag für ein halbes Jahr aus.',
  'Ready-made playlists from your library – matching your taste and the season. “Create” adds them, ✕ hides a suggestion for six months.': 'Fertige Playlists aus eurer Bibliothek – passend zu deinem Geschmack und zur Jahreszeit. „Anlegen“ legt sie für dich an, ✕ blendet einen Vorschlag für ein halbes Jahr aus.',
  'Suggestions could not be computed': 'Vorschläge konnten nicht berechnet werden',
  'Looking for matching playlists in your library …': 'Suche passende Playlists in eurer Bibliothek …',
  'Collapse': 'Einklappen',
  'Expand': 'Aufklappen',
  'Right for the season': 'Passt gerade zur Jahreszeit',
  'New music worlds discovered': 'Neue Musikwelten entdeckt',
  'For {name}': 'Für {name}',
  'Scenes whose typical bands are already on your shelf': 'Szenen, deren typische Bands bei euch schon im Regal stehen',
  'Preferences →': 'Vorlieben →',
  'Change taste →': 'Geschmack ändern →',
  'No new suggestions right now': 'Gerade keine neuen Vorschläge',
  'You already have everything that fits. New music or different preferences bring new ideas.': 'Alles Passende habt ihr schon. Neue Musik oder andere Vorlieben bringen neue Ideen.',
  'You already have everything that fits. More favorite worlds or bands in your profile bring new ideas.': 'Alles Passende hast du schon. Mehr Lieblingswelten oder -bands im Profil bringen neue Ideen.',
  'My profile': 'Mein Profil',
  'Show {n} hidden again': '{n} ausgeblendete wieder zeigen',
  '{n} hidden suggestion comes back by itself after six months.': '{n} ausgeblendeter Vorschlag kommt nach einem halben Jahr von selbst wieder.',
  '{n} hidden suggestions come back by themselves after six months.': '{n} ausgeblendete Vorschläge kommen nach einem halben Jahr von selbst wieder.',
  'Show again now': 'Jetzt wieder zeigen',
  'You might still be missing': 'Fehlt euch vielleicht noch',
  'You might also like – not in your library yet': 'Könnte dir auch gefallen – noch nicht in der Bibliothek',
  'All combinations as a table': 'Alle Kombinationen als Tabelle',
  '· Music world × vibe with song counts': '· Musikwelt × Richtung mit Songzahlen',
  // lib/discover.js
  '“{name}” created – coming to Navidrome shortly': '„{name}“ angelegt – kommt gleich in Navidrome',
  '“{name}” created': '„{name}“ angelegt',
  'View': 'Ansehen',
  'Hidden suggestions are back': 'Ausgeblendete Vorschläge sind wieder da',
  // pages/discover/SuggestionCard.svelte
  'Suggestion hidden': 'Ausgeblendet',
  '{name} created – with a mix playlist': '{name} angelegt – samt Mix-Playlist',
  'for {name}': 'für {name}',
  'hits only': 'nur die Hits',
  '{n} song, changes on the first of the month':
    '{n} Song, wechselt am Monatsersten',
  '{n} songs, changes on the first of the month': '{n} Songs, wechselt am Monatsersten',
  '{n} minutes': '{n} Minuten',
  '{when}: {size} from {n} songs': '{when}: {size} aus {n} Songs',
  '{when}: {size} from {n} songs, max. {max} per band': '{when}: {size} aus {n} Songs, max. {max} pro Band',
  'Not interested': 'Nicht interessiert',
  'Set taste': 'Geschmack festlegen',
  'Create music world': 'Musikwelt anlegen',
  'Mix': 'Mix',
  'Create': 'Anlegen',
  'Customize': 'Anpassen',
  // pages/discover/Missing.svelte
  'With ListenBrainz or Deezer, Tuttiphon shows bands here that resemble your favorites but are not in the library yet.':
    'Mit ListenBrainz oder Deezer zeigt Tuttiphon hier Bands, die euren Lieblingen ähneln, aber noch nicht in der Bibliothek sind.',
  'The administrator sets this up.': 'Das richtet der Administrator ein.',
  'No data yet – it is created during the next run of “Understand music”.': 'Noch keine Daten – sie entstehen beim nächsten Lauf von „Musik verstehen“.',
  'similar to {names}': 'ähnlich wie {names}',
  'Show all {n}': 'Alle {n} zeigen',
  'Tap to listen in on ListenBrainz – or as a wish list for Lidarr.':
    'Antippen zum Reinhören auf ListenBrainz – oder als Wunschliste für Lidarr.',
  'Tap to listen in on ListenBrainz. If you like something, the administrator can add it to the library.':
    'Antippen zum Reinhören auf ListenBrainz. Gefällt dir etwas, kann es der Administrator zur Bibliothek hinzufügen.',
  // pages/discover/Matrix.svelte
  'All': 'Alle',
  'Error': 'Fehler',
  'Computing all combinations …': 'Berechne alle Kombinationen …',
  'Every cell is a possible playlist. Colored = already exists. A click opens it for creating.': 'Jede Zelle ist eine mögliche Playlist. Bunt = gibt es schon. Ein Klick öffnet sie zum Anlegen.',
  'Everything mixed': 'Alles gemischt',
  'now': 'jetzt',
  // pages/Stats.svelte
  'Overall': 'Insgesamt',
  'This week': 'Diese Woche',
  'Week': 'Woche',
  '30 days': '30 Tage',
  'Year {year}': 'Jahr {year}',
  'Statistics': 'Statistik',
  'My statistics': 'Meine Statistik',
  'What really gets played in your home – from the plays your music apps report to Navidrome.':
    'Was bei euch wirklich läuft – aus den Wiedergaben, die eure Musik-Apps an Navidrome melden.',
  'What you really listen to – from the plays your music app reports to Navidrome.':
    'Was du wirklich hörst – aus den Wiedergaben, die deine Musik-App an Navidrome meldet.',
  'Password missing': 'Passwort fehlt',
  'Counting your plays …': 'Zähle eure Wiedergaben …',
  'No statistics for {name}': 'Keine Statistik für {name}',
  'No statistics for this person': 'Keine Statistik für diese Person',
  'Turn on statistics': 'Statistik einschalten',
  'Enter password': 'Passwort eintragen',
  // pages/stats/util.js
  '{n}k': '{n} Tsd.',
  'Jan': 'Jan',
  'Feb': 'Feb',
  'Mar': 'Mär',
  'Apr': 'Apr',
  'May': 'Mai',
  'Jun': 'Jun',
  'Jul': 'Jul',
  'Aug': 'Aug',
  'Sep': 'Sep',
  'Oct': 'Okt',
  'Nov': 'Nov',
  'Dec': 'Dez',
  // pages/stats/ArtistRows.svelte
  '{name}: {plays} plays from {songs} songs': '{name}: {plays} Wiedergaben aus {songs} Songs',
  // pages/stats/Overall.svelte
  'Forgotten favorites': 'Vergessene Lieblinge',
  'The vibe “Favorite songs” is missing': 'Die Richtung „Lieblingssongs“ fehlt',
  '“Forgotten favorites” created': '„Vergessene Lieblinge“ angelegt',
  'No plays counted yet': 'Noch keine Wiedergaben gezählt',
  'Navidrome has not saved any plays for “{user}” yet. The music app has to report plays to the server – often called “Scrobbling”.':
    'Navidrome hat für „{user}“ noch keine Wiedergaben gespeichert. Die Musik-App muss Wiedergaben an den Server melden – oft heißt das „Scrobbling“.',
  'Plays': 'Wiedergaben',
  'from {n} different song':
    'von {n} Song',
  'from {n} different songs': 'von {n} verschiedenen Songs',
  'Listening time': 'Hörzeit',
  '≈ {n} day non-stop':
    '≈ {n} Tag am Stück',
  '≈ {n} days non-stop': '≈ {n} Tage am Stück',
  'Bands played': 'Bands gehört',
  'Favorites': 'Favoriten',
  'marked with ♥': 'mit ♥ markiert',
  'Never played': 'Noch nie gehört',
  '{n} % of the library': '{n} % der Bibliothek',
  'Most played bands': 'Meistgehörte Bands',
  'Most played songs': 'Meistgehörte Songs',
  'Favorite albums': 'Lieblingsalben',
  'Music worlds': 'Musikwelten',
  '{name}: {plays} plays · {never} of {songs} songs never played': '{name}: {plays} Wiedergaben · {never} von {songs} Songs noch nie gehört',
  'Decades': 'Jahrzehnte',
  'Music from the {decade}: {n} plays': 'Musik aus den {decade}: {n} Wiedergaben',
  'Genres': 'Genres',
  '{name}: {n} plays': '{name}: {n} Wiedergaben',
  'Recently played': 'Zuletzt gehört',
  'Favorites and well-liked hits that have not played in over 90 days.': 'Favoriten und gern gehörte Hits, die seit über 90 Tagen nicht mehr liefen.',
  'never': 'nie',
  'Create as playlist': 'Als Playlist anlegen',
  'Note: Navidrome only stores how often and when each song last played – it keeps no history over time.': 'Hinweis: Navidrome speichert pro Song nur, wie oft und wann zuletzt er lief – einen Verlauf über die Zeit gibt es dort nicht.',
  // pages/stats/Rueckblick.svelte
  '“{name}” saved with {n} song – coming to your music app shortly':
    '„{name}“ mit {n} Song gespeichert – kommt gleich in deine Musik-App',
  '“{name}” saved with {n} songs – coming to your music app shortly':
    '„{name}“ mit {n} Songs gespeichert – kommt gleich in deine Musik-App',
  'Nothing counted yet': 'Noch nichts gezählt',
  'Tuttiphon has been keeping track of plays since {date}. As soon as you listen, the most played music shows up here.': 'Tuttiphon merkt sich die Wiedergaben seit {date}. Sobald ihr hört, erscheint hier, was am meisten lief.',
  'From now on Tuttiphon remembers every day what you listened to – Navidrome itself keeps no history.': 'Ab jetzt merkt sich Tuttiphon jeden Tag, was ihr gehört habt – Navidrome selbst speichert keinen Verlauf.',
  '{title} · counted since {date}': '{title} · gezählt seit {date}',
  '{n} of music': '{n} Musik',
  '{n} band': '{n} Band',
  '{n} bands': '{n} Bands',
  '{n} different song':
    '{n} verschiedener Song',
  '{n} different songs': '{n} verschiedene Songs',
  '{n} newly discovered': '{n} neu entdeckt',
  'most music on {n}': 'meiste Musik am {n}',
  'Keep as playlist': 'Als Playlist behalten',
  'Band of the year': 'Band des Jahres',
  'Most played': 'Am meisten gehört',
  '{plays} plays from {songs} songs': '{plays} Wiedergaben aus {songs} Songs',
  'Over the year': 'Über das Jahr',
  'Day by day': 'Tag für Tag',
  'Newly discovered': 'Neu entdeckt',
  '{n} new song':
    '{n} neuer Song',
  '{n} new songs': '{n} neue Songs',
  'For the Navidrome account “{user}”. Tuttiphon records its play counts every day – most recently {when}.': 'Für das Navidrome-Konto „{user}“. Tuttiphon merkt sich dafür jeden Tag die Wiedergabezähler – zuletzt {when}.',
  // components/sheets/ArtistSheet.svelte
  'included': 'drin',
  'automatically included': 'automatisch drin',
  'taken out': 'herausgenommen',
  'not included': 'nicht drin',
  '{artist}: {world} – added': '{artist}: {world} – aufgenommen',
  '{artist}: {world} – automatically included again': '{artist}: {world} – wieder automatisch drin',
  '{artist}: {world} – taken out': '{artist}: {world} – herausgenommen',
  '{artist}: {world} – removed': '{artist}: {world} – entfernt',
  'loading …': 'lade …',
  '{n}× played': '{n}× gehört',
  'Tag from MusicBrainz or Last.fm': 'Tag von MusicBrainz oder Last.fm',
  'Start radio': 'Radio starten',
  'Popular songs': 'Beliebte Songs',
  'read more': 'mehr lesen',
  'less': 'weniger',
  'Albums': 'Alben',
  'Belongs to': 'Gehört zu',
  'In which music worlds?': 'In welchen Musikwelten?',
  'auto': 'auto',
  'out': 'raus',
  'Tapping adds or takes out the band. “auto” = recognized automatically via the scene.': 'Antippen nimmt die Band auf oder heraus. „auto“ = über die Szene automatisch erkannt.',
  'Assign vibes': 'Richtungen zuordnen',
  '· {n} assigned': '· {n} zugeordnet',
  '· only needed without matching genre tags': '· nur nötig ohne passende Genre-Tags',
  'People': 'Personen',
  'Do you like the band?': 'Magst du die Band?',
  'Your profile':
    'Dein Profil',
  'Favorite': 'Liebling',
  '“Favorite”: shows up more often in your mixes. “never”: never gets into your playlists.': '„Liebling“: kommt in deinen Mixen öfter vor. „nie“: kommt nie in deine Playlists.',
  'Sound': 'Klang',
  'Energy': 'Energie',
  'Danceability': 'Tanzbarkeit',
  'Mood': 'Stimmung',
  'Sounds like:': 'Klingt nach:',
  'from the sound analysis of {n} song':
    'aus der Klanganalyse von {n} Song',
  'from the sound analysis of {n} songs': 'aus der Klanganalyse von {n} Songs',
  'In your playlists': 'In euren Playlists',
  'In these playlists': 'In diesen Playlists',
  'Similar bands in your library': 'Ähnliche Bands bei euch',
  'Similar bands you are still missing': 'Ähnliche Bands, die euch noch fehlen',
  'Sounds like these bands': 'Klingt wie diese Bands',
  'By the sound of the songs – recognized by the AI sound analysis.': 'Nach dem Klang der Songs – erkannt von der KI-Klanganalyse.',
  'Tap to listen in on ListenBrainz – or for Lidarr.': 'Antippen zum Reinhören auf ListenBrainz – oder für Lidarr.',
  'Tap to listen in on ListenBrainz.': 'Antippen zum Reinhören auf ListenBrainz.',
  'Tags and similar bands for this band come with the next run of “Understand music” – from ListenBrainz and Deezer (Settings → Intelligence).':
    'Tags und ähnliche Bands zu dieser Band kommen mit dem nächsten Lauf von „Musik verstehen“ – von ListenBrainz und Deezer (Einstellungen → Intelligenz).',
  // components/sheets/CoverSheet.svelte
  'Four album covers with title': 'Vier Album-Cover mit Titel',
  'Its own look for this format, renewed with every new selection': 'Eigener Look für dieses Format, mit jeder neuen Auswahl erneuert',
  'Photo of the main band': 'Foto der wichtigsten Band',
  'Color gradient with round band photos': 'Farbverlauf mit runden Bandfotos',
  'Cover of the main album': 'Cover des wichtigsten Albums',
  'Designing and uploading the cover …': 'Cover wird gestaltet und hochgeladen …',
  'Cover set ✓ – your music app shows it after the next sync':
    'Cover gesetzt ✓ – deine Musik-App zeigt es nach dem nächsten Abgleich',
  'Preparing the image …': 'Bild wird vorbereitet …',
  'Own image set ✓': 'Eigenes Bild gesetzt ✓',
  'Navidrome shows its default image again': 'Navidrome zeigt wieder sein Standardbild',
  'Please choose a JPG, PNG or WebP image': 'Bitte ein JPG-, PNG- oder WebP-Bild wählen',
  'The image cannot be opened': 'Das Bild lässt sich nicht öffnen',
  'The image could not be shrunk': 'Bild konnte nicht verkleinert werden',
  'The playlist is not in Navidrome yet. As soon as it is applied, you can choose a cover here.': 'Die Playlist ist noch nicht in Navidrome. Sobald sie übernommen ist, kannst du hier ein Cover wählen.',
  'The image appears in Navidrome and – after the next sync – in the music apps. Tuttiphon renews designed covers by itself when the playlist changes – so for mixes with every new selection.':
    'Das Bild erscheint in Navidrome und – nach dem nächsten Abgleich – in den Musik-Apps. Gestaltete Cover erneuert Tuttiphon von selbst, wenn sich die Playlist ändert – bei Mixen also mit jeder neuen Auswahl.',
  'not possible here': 'geht hier nicht',
  'active': 'aktiv',
  'Another own image': 'Anderes eigenes Bild',
  'Upload own image': 'Eigenes Bild hochladen',
  'Navidrome default': 'Navidrome-Standard',
  'The image was set in Navidrome – Tuttiphon leaves it as it is.': 'Das Bild wurde in Navidrome gesetzt – Tuttiphon lässt es so.',
  // components/sheets/SongSheet.svelte
  'More like this · {title}': 'Mehr davon · {title}',
  'Pause': 'Pause',
  'Play': 'Abspielen',
  'More like this': 'Mehr davon',
  'Similar songs from your library – they play after this one.': 'Ähnliche Songs aus eurer Bibliothek – sie laufen nach diesem.',
  'Keep as mix': 'Als Mix behalten',
  'Your library has nothing similar to this song.': 'Zu diesem Song gibt es in eurer Bibliothek nichts Ähnliches.',
  'Sound journey': 'Klangreise',
  'To which song? Search …': 'Zu welchem Song? Suchen …',
  'Finding the way …': 'Der Weg wird gesucht …',
  'Sound journey · {start} → {end}': 'Klangreise · {start} → {end}',
  'From “{start}” to “{end}” – each song sounds a little more like the destination.': 'Von „{start}“ zu „{end}“ – jeder Song klingt etwas mehr nach dem Ziel.',
  'From this song step by step to another one – each song sounds a little more like the destination.': 'Von diesem Song Schritt für Schritt zu einem anderen – jeder Song klingt etwas mehr nach dem Ziel.',
  'Appears in': 'Kommt vor in',
  'Song lyrics': 'Liedtext',
  'The lyrics follow along while playing. Tap a line to jump there.': 'Beim Abspielen läuft der Text mit. Ein Tipp auf eine Zeile springt dorthin.',
  'show the whole text': 'ganzen Text zeigen',
  'There are no lyrics for this song.': 'Zu diesem Song gibt es keinen Liedtext.',
  '{bpm} BPM · AI': '{bpm} BPM · KI',
  'Tempo recognized by the AI sound analysis': 'Tempo von der KI-Klanganalyse erkannt',
  '{bpm} BPM · measured': '{bpm} BPM · gemessen',
  'Tempo measured by the sound analysis': 'Tempo von der Klanganalyse gemessen',
  '{key} · {camelot} · uncertain': '{key} · {camelot} · unsicher',
  'Key and its code on the Camelot wheel – neighboring codes blend well in a mix': 'Tonart und ihr Code auf dem Camelot-Rad – benachbarte Codes gehen im Mix gut ineinander über',
  'Instruments:': 'Instrumente:',
  'Themes:': 'Themen:',
  // lib/sound.svelte.js – keys (German: major with a capital letter, minor in lower case; B = H, B♭ = B)
  'C major': 'C-Dur',
  'C minor': 'c-Moll',
  'C♯ major': 'Cis-Dur',
  'C♯ minor': 'cis-Moll',
  'D major': 'D-Dur',
  'D minor': 'd-Moll',
  'E♭ major': 'Es-Dur',
  'E♭ minor': 'es-Moll',
  'E major': 'E-Dur',
  'E minor': 'e-Moll',
  'F major': 'F-Dur',
  'F minor': 'f-Moll',
  'F♯ major': 'Fis-Dur',
  'F♯ minor': 'fis-Moll',
  'G major': 'G-Dur',
  'G minor': 'g-Moll',
  'A♭ major': 'As-Dur',
  'A♭ minor': 'as-Moll',
  'A major': 'A-Dur',
  'A minor': 'a-Moll',
  'B♭ major': 'B-Dur',
  'B♭ minor': 'b-Moll',
  'B major': 'H-Dur',
  'B minor': 'h-Moll',
  // components/MiniPlayer.svelte
  'Playback': 'Wiedergabe',
  'More about the song': 'Mehr zum Song',
  'Previous song': 'Zurück',
  'Next song': 'Nächster Song',
  'Position in the song': 'Position im Song',
  'Stop playback': 'Wiedergabe beenden',
  'This song cannot be played right now.': 'Dieser Song lässt sich gerade nicht abspielen.',
  // components/TrackList.svelte
  'Play {title}': '{title} abspielen',
  'More about {title}': 'Mehr zu {title}',
  // components/ArtistChips.svelte, ArtistPicker.svelte, ChipEditor.svelte, SongPicker.svelte, SongChips.svelte
  'Add band …': 'Band hinzufügen …',
  'remove': 'entfernen',
  '– nobody yet –': '– noch niemand –',
  '– no song yet –': '– noch kein Song –',
  'Search bands …': 'Bands suchen …',
  'Search songs …': 'Songs suchen …',
  'add … with Enter': 'hinzufügen … mit Enter',
  // components/GlyphButton.svelte
  'Choose icon': 'Symbol wählen',
  'Change icon': 'Symbol ändern',
  // components/Carousel.svelte
  'Scroll back': 'zurück',
  'Scroll forward': 'weiter',
  // components/HistoryRows.svelte, pages/History.svelte
  'No runs yet.': 'Noch keine Läufe.',
  '{step}: ok': '{step}: ok',
  '{step}: warning': '{step}: Warnung',
  '{step}: error': '{step}: Fehler',
  '{step}: canceled': '{step}: abgebrochen',
  'History': 'Verlauf',
  'Every run with its result – a click shows the complete log.': 'Jeder Lauf mit Ergebnis – ein Klick zeigt das komplette Protokoll.',
  // lib/artist.js
  'Radio · {name} created – {name} and similar bands, new every week': 'Radio · {name} angelegt – {name} und ähnliche Bands, jede Woche neu',
  // lib/song.js
  'Mix created – songs that sound like “{title}”, new every week': 'Mix angelegt – Songs, die wie „{title}“ klingen, jede Woche neu',
  // lib/push.js
  'Notifications are not allowed for Tuttiphon.': 'Benachrichtigungen sind für Tuttiphon nicht erlaubt.',
  // lib/state.svelte.js
  'Today': 'Heute',
  'new every day': 'jeden Tag neu',
  'new every week': 'jede Woche neu',
  'This month': 'Diesen Monat',
  'new every month': 'jeden Monat neu',
  'calm & gentle': 'ruhig & sanft',
  'energetic': 'energiegeladen',
  'danceable': 'tanzbar',
  'cheerful': 'fröhlich',
  'thoughtful': 'nachdenklich',
  'for falling asleep': 'zum Einschlafen',
  'no vocals': 'ohne Gesang',
  'acoustic': 'akustisch',
  'Saving failed: {error} – the last change was discarded.': 'Speichern fehlgeschlagen: {error} – die letzte Änderung wurde verworfen.',
  'Undone': 'Rückgängig gemacht',
  '{name} – done ✓': '{name} – fertig ✓',
  'Your changes are now in Navidrome ✓ – your music app shows them after the next sync':
    'Deine Änderungen sind jetzt in Navidrome ✓ – deine Musik-App zeigt sie nach dem nächsten Abgleich',
  // lib/overlay.svelte.js
  'Yes': 'Ja',
  // lib/account.js
  'Password for “{user}”': 'Passwort für „{user}“',
  'Saved ✓': 'Gespeichert ✓',
  'To the statistics':
    'Zur Statistik',
  'Nothing has been counted for this year yet.':
    'Für dieses Jahr wurde noch nichts gezählt.',
  'The year in music – counted since {date}':
    'Das Jahr in Musik – gezählt seit {date}',
  'The year in music':
    'Das Jahr in Musik',
  '{n} hour of music':
    '{n} Stunde Musik',
  '{n} hours of music':
    '{n} Stunden Musik',
  '{n} play':
    '{n} Wiedergabe',
  '{n} plays':
    '{n} Wiedergaben',
  'Music on {n} day':
    'Musik an {n} Tag',
  'Music on {n} days':
    'Musik an {n} Tagen',
  'Song of the year':
    'Song des Jahres',
  '{n} new band':
    '{n} neue Band',
  '{n} new bands':
    '{n} neue Bands',
  '{n} song heard for the first time':
    '{n} Song zum ersten Mal gehört',
  '{n} songs heard for the first time':
    '{n} Songs zum ersten Mal gehört',
  'When the music plays':
    'Wann die Musik läuft',
  'Favorite day: {day}':
    'Lieblingstag: {day}',
  'The most music on {date} – {n} play':
    'Die meiste Musik am {date} – {n} Wiedergabe',
  'The most music on {date} – {n} plays':
    'Die meiste Musik am {date} – {n} Wiedergaben',
  'World of the year':
    'Welt des Jahres',
  'World of the year: {name}':
    'Welt des Jahres: {name}',
  'Most played decade: {decade}':
    'Meistgehörtes Jahrzehnt: {decade}',
  'Share as a picture':
    'Als Bild teilen',
  'Watch again':
    'Nochmal ansehen',
  'No person yet – set one up under People first.':
    'Noch keine Person – richte zuerst unter Personen eine ein.',
  'Picture saved':
    'Bild gespeichert',
  'The picture could not be made.':
    'Das Bild ließ sich nicht erstellen.',
  'Our {year}':
    'Unser {year}',
  'My {year}':
    'Mein {year}',
  'Your {year}':
    'Dein {year}',
  'Mostly in the morning':
    'Meistens morgens',
  'Mostly around noon':
    'Meistens mittags',
  'Mostly in the afternoon':
    'Meistens nachmittags',
  'Mostly in the evening':
    'Meistens abends',
  'Mostly at night':
    'Meistens nachts',
  'Band of the year: {name}':
    'Band des Jahres: {name}',
  'Look back':
    'Ansehen',
  'Watch as a story':
    'Als Story ansehen',
}
