// Same keys as ../de/without-deezer.js
export default {
  'Stars':
    'Sterren',
  'Set stars':
    'Sterren zetten',
  'Star rating':
    'Sterbeoordeling',
  'Stars & library':
    'Sterren & bibliotheek',
  'Popularity rank':
    'Populariteitsrang',
  'Stars: {found} songs found, {n} set':
    'Sterren: {found} nummers gevonden, {n} gezet',
  'look up new songs and set stars':
    'nieuwe nummers opzoeken en sterren zetten',
  'Looking up songs':
    'Nummers opzoeken',
  'Almost every song has a popularity rank from 0 to about 1 million – the higher, the more popular. Tuttiphon turns this into stars – and “Only the hits” takes the songs with the most stars.':
    'Bijna elk nummer heeft een populariteitsrang van 0 tot ongeveer 1 miljoen – hoe hoger, hoe populairder. Tuttiphon maakt daar sterren van – en “Alleen de hits” neemt de nummers met de meeste sterren.',
  'This is how {n} songs with a known rank are distributed; {missing} were not found.':
    'Zo zijn {n} nummers met een bekende rang verdeeld; {missing} zijn niet gevonden.',
  'This is how {n} songs with a known rank are distributed.':
    'Zo zijn {n} nummers met een bekende rang verdeeld.',
  'All stars are set again from the stored ranks with the new levels. Stars given by hand stay, unless you allow overwriting below.':
    'Alle sterren worden opnieuw gezet op basis van de opgeslagen rangen met de nieuwe niveaus. Handmatig gegeven sterren blijven, tenzij je hieronder overschrijven toestaat.',
  'Rating new songs':
    'Nieuwe nummers beoordelen',
  'The number of ListenBrainz listeners decides the stars. Only works for files with a MusicBrainz ID, as Lidarr and Picard write them. Stars given so far stay.':
    'Het aantal luisteraars op ListenBrainz bepaalt de sterren. Werkt alleen bij bestanden met een MusicBrainz-ID, zoals Lidarr en Picard die schrijven. Bestaande sterren blijven.',
  'Checks up to {n} songs rated by ListenBrainz again every night in the time window of the night analysis – always the ones unchecked the longest, so the stars stay up to date.':
    'Controleert elke nacht tot {n} door ListenBrainz beoordeelde nummers opnieuw in het tijdvenster van de nachtanalyse – steeds de nummers die het langst niet zijn gecontroleerd, zo blijven de sterren up-to-date.',
  'ListenBrainz is turned off':
    'ListenBrainz staat uit',
  'ListenBrainz knows {lb}':
    'ListenBrainz kent er {lb}',
  'At night Tuttiphon works through everything still open with no time limit – first the measurement, then the AI. Ends at the latest at the end of the time window and before the daily refresh. New music arriving during this time is processed afterwards. The nightly refresh of the stars and the weekly cover search also run in this window.':
    '’s Nachts werkt Tuttiphon alles af wat nog openstaat, zonder tijdslimiet – eerst de meting, dan de AI. Stopt uiterlijk aan het einde van het tijdvenster en voor de dagelijkse verversing. Nieuwe muziek die in die tijd binnenkomt, wordt daarna verwerkt. De nachtelijke verversing van de sterren en de wekelijkse coverzoektocht vinden ook in dit tijdvenster plaats.',
  'At night Tuttiphon works through whatever is still open, without a time limit. On a NAS the first pass of a large library takes several nights – after that only new songs are left. The nightly refresh of the stars and the weekly cover search also run in this window.':
    '’s Nachts werkt Tuttiphon af wat nog openstaat, zonder tijdslimiet. Op een NAS duurt de eerste ronde van een grote bibliotheek meerdere nachten – daarna blijven alleen nieuwe nummers over. De nachtelijke verversing van de sterren en de wekelijkse coverzoektocht vinden ook in dit tijdvenster plaats.',
  'For bands without a music world, Tuttiphon works out where they fit – from similar bands on ListenBrainz, tags, genres, the music styles of the AI sound analysis and the scene catalog. With match rate and reasoning.':
    'Voor bands zonder muziekwereld zoekt Tuttiphon uit waar ze passen – op basis van vergelijkbare bands op ListenBrainz, tags, genres, de muziekstijlen van de AI-klankanalyse en de scenecatalogus. Met trefzekerheid en onderbouwing.',
  'Then there are no personal statistics and no stars of your own until you enter it again. You can still sign in.':
    'Dan zijn er geen persoonlijke statistieken en geen eigen sterren meer tot je het opnieuw invoert. Inloggen kan nog steeds.',
  'For Tuttiphon to show your statistics and set stars in your account, it needs your Navidrome password once – the same as in your music app. It stays on your NAS.':
    'Om je statistieken te tonen en sterren in je account te zetten, heeft Tuttiphon één keer je Navidrome-wachtwoord nodig – hetzelfde als in je muziek-app. Het blijft op je NAS.',
  'No sound vectors yet – the AI sound analysis of the Docker image adds them night by night. Until then the plugin answers with similar bands from ListenBrainz and Last.fm and with the genres.':
    'Nog geen klankvectoren – de AI-klankanalyse van het Docker-image voegt ze nacht na nacht toe. Tot dan antwoordt de plugin met vergelijkbare bands van ListenBrainz en Last.fm en met de genres.',
  'Sees and changes everything: all playlists, music worlds, vibes, people and all settings – including stars, lyrics and conversion.':
    'Ziet en wijzigt alles: alle playlists, muziekwerelden, sferen, personen en alle instellingen – ook sterren, songteksten en conversie.',
  'If you like, Tuttiphon regularly checks whether new music has landed in the music folder, e.g. from Lidarr, and processes it right away: convert, search lyrics, scan Navidrome, set stars.':
    'Als je wilt, controleert Tuttiphon regelmatig of er nieuwe muziek in de muziekmap is beland, bijv. van Lidarr, en verwerkt die meteen: converteren, songteksten zoeken, Navidrome scannen, sterren zetten.',
  'Once a day, at the time of the daily refresh, Tuttiphon backs up everything that cannot be restored on its own: settings, people, music worlds and playlists, credentials, song ranks, sound analysis, listening history for the recap and the saved original playlists. Not images and logs.':
    'Eén keer per dag, op het tijdstip van de dagelijkse verversing, maakt Tuttiphon een back-up van alles wat niet vanzelf kan worden hersteld: instellingen, personen, muziekwerelden en playlists, inloggegevens, rangen van de nummers, klankanalyse, luistergeschiedenis voor de terugblik en de bewaarde originele playlists. Geen afbeeldingen en logboeken.',
  'For albums without any picture, Tuttiphon fetches a cover – from the Cover Art Archive via the MusicBrainz ID – and places it as cover.jpg next to the music. Existing pictures stay, and new albums get two days so Lidarr can place its own.':
    'Voor albums zonder afbeelding haalt Tuttiphon een cover op – uit het Cover Art Archive via de MusicBrainz-ID – en zet die als cover.jpg naast de muziek. Bestaande afbeeldingen blijven, en nieuwe albums krijgen twee dagen, zodat Lidarr er zelf een kan plaatsen.',
  'Goes through the most important settings once more: connection, conversion, lyrics, understanding music, stars and what runs by itself. Apart from the connection, nothing changes until you tap “Finish”.':
    'Loopt de belangrijkste instellingen nog een keer door: verbinding, conversie, songteksten, muziek begrijpen, sterren en wat er vanzelf gebeurt. Behalve de verbinding verandert er niets tot je op “Afronden” tikt.',
  'ListenBrainz knows how many people listen to a song. Tuttiphon turns that into stars in Navidrome: apps like Symfonium then sort the top tracks of every band correctly, and the “Only the hits” playlists know which songs are the hits. No ListenBrainz account needed.':
    'ListenBrainz weet hoeveel mensen naar een nummer luisteren. Tuttiphon maakt daar sterren van in Navidrome: apps zoals Symfonium sorteren dan de toptracks van elke band goed, en de “Alleen de hits”-playlists weten welke nummers de hits zijn. Geen ListenBrainz-account nodig.',
  'Stars someone gave by hand stay – only the other songs are rated.':
    'Sterren die iemand handmatig heeft gegeven, blijven – alleen de andere nummers worden beoordeeld.',
  'The rating replaces stars given by hand too.':
    'De beoordeling vervangt ook handmatig gegeven sterren.',
  '“Playlists” rebuilds the mixes that are due and switches seasons. “Everything” also runs the steps of “Update everything” – conversion, lyrics, covers, understanding music and stars, as far as they are on.':
    '“Playlists” bouwt de mixen opnieuw op die aan de beurt zijn en wisselt seizoenen. “Alles” voert ook de stappen van “Alles bijwerken” uit – conversie, songteksten, covers, muziek begrijpen en sterren, voor zover ze aan staan.',
  'With ListenBrainz, Tuttiphon shows bands here that resemble your favorites but are not in the library yet.':
    'Met ListenBrainz toont Tuttiphon hier bands die op je favorieten lijken maar nog niet in de bibliotheek staan.',
  'Tags and similar bands for this band come with the next run of “Understand music” – from ListenBrainz (Settings → Intelligence).':
    'Tags en vergelijkbare bands voor deze band komen met de volgende ronde van “Muziek begrijpen” – van ListenBrainz (Instellingen → Intelligentie).',
  'Get stars: Home → Update everything':
    'Sterren ophalen: Start → Alles bijwerken',
  '<b>“Update everything”</b> runs all steps in order – convert, lyrics, covers, sound analysis, playlists, scan, stars. Which steps take part you set under <a class="link" href="#/einstellungen/ablaeufe">Settings → Automation</a>; the log is under <a class="link" href="#/verlauf">History</a>.':
    '<b>“Alles bijwerken”</b> voert alle stappen op volgorde uit – converteren, songteksten, covers, klankanalyse, playlists, scan, sterren. Welke stappen meedoen, stel je in onder <a class="link" href="#/einstellungen/ablaeufe">Instellingen → Automatisering</a>; het logboek staat onder <a class="link" href="#/verlauf">Geschiedenis</a>.',
  'For “Only the hits” and the order of top songs in apps like Symfonium, Tuttiphon gives stars by popularity on ListenBrainz – day to day only for new songs.':
    'Voor “Alleen de hits” en de volgorde van topnummers in apps zoals Symfonium geeft Tuttiphon sterren op basis van populariteit op ListenBrainz – van dag tot dag alleen voor nieuwe nummers.',
  'Under <a class="link" href="#/einstellungen/deezer">Settings → Stars</a> you set how many stars each popularity rank gets – the chart shows the distribution right away.':
    'Onder <a class="link" href="#/einstellungen/deezer">Instellingen → Sterren</a> stel je in hoeveel sterren elke populariteitsrang krijgt – de grafiek toont de verdeling meteen.',
  'The analysis works through what is open at night. The AI’s first pass takes several nights on a NAS; after that only new songs are added. Similar bands and tags come from ListenBrainz, free and without a key. Details are in the <a class="link" href="https://github.com/seluce/tuttiphon/blob/main/docs/06-intelligence.md" target="_blank" rel="noopener">handbook</a>.':
    '’s Nachts werkt de analyse af wat nog openstaat. De eerste ronde van de AI duurt op een NAS meerdere nachten; daarna komen er alleen nieuwe nummers bij. Vergelijkbare bands en tags komen van ListenBrainz, gratis en zonder sleutel. Details staan in het <a class="link" href="https://github.com/seluce/tuttiphon/blob/main/docs/06-intelligence.md" target="_blank" rel="noopener">handboek</a>.',
  'If you like, Tuttiphon watches the music folder (<a class="link" href="#/einstellungen/ablaeufe">Settings → Automation → Folder watch</a>). New music – e.g. from Lidarr – is then processed on its own: converted, lyrics, scan, sound, stars.':
    'Als je wilt, houdt Tuttiphon de muziekmap in de gaten (<a class="link" href="#/einstellungen/ablaeufe">Instellingen → Automatisering → Mapbewaking</a>). Nieuwe muziek – bijv. van Lidarr – wordt dan vanzelf verwerkt: geconverteerd, songteksten, scan, klank, sterren.',
  '<b>Missing covers:</b> for albums without any picture, Tuttiphon fetches one (Cover Art Archive) and saves it as cover.jpg next to the music. Existing pictures stay untouched.':
    '<b>Ontbrekende covers:</b> voor albums zonder afbeelding haalt Tuttiphon er een op (Cover Art Archive) en slaat die op als cover.jpg naast de muziek. Bestaande afbeeldingen blijven onaangeroerd.',
  'Every day Tuttiphon backs up everything that cannot be restored on its own – settings, playlists, credentials, song ranks, sound analysis and the listening history – as a ZIP file. Under <a class="link" href="#/einstellungen/sicherung">Settings → Backup</a> you back up right away, download backups and set how many are kept.':
    'Elke dag maakt Tuttiphon een back-up van alles wat niet vanzelf kan worden hersteld – instellingen, playlists, inloggegevens, rangen van de nummers, klankanalyse en de luistergeschiedenis – als ZIP-bestand. Onder <a class="link" href="#/einstellungen/sicherung">Instellingen → Back-up</a> maak je meteen een back-up, download je back-ups en stel je in hoeveel er worden bewaard.',
  'You say <b>who</b> should play and <b>what</b> kind of mood – from that, Tuttiphon builds playlists that keep themselves up to date: new albums are included automatically, stars by popularity pick out the hits, and what you listen to in your music apps makes the suggestions personal.':
    'Jij zegt <b>wie</b> er moet spelen en <b>welke</b> stemming – daaruit bouwt Tuttiphon playlists die zichzelf up-to-date houden: nieuwe albums komen er automatisch bij, sterren op basis van populariteit pikken de hits eruit, en waar je in je muziek-apps naar luistert, maakt de suggesties persoonlijk.',
  'Does Tuttiphon overwrite my own stars?':
    'Overschrijft Tuttiphon mijn eigen sterren?',
  'No. Tuttiphon recognizes stars you changed yourselves and leaves them alone – it only fills gaps and updates stars it set itself.':
    'Nee. Tuttiphon herkent sterren die je zelf hebt gewijzigd en laat ze met rust – het vult alleen gaten op en werkt sterren bij die het zelf heeft gezet.',
  'Popularity of a song, from 0 to about 1 million; it is turned into stars.':
    'Populariteit van een nummer, van 0 tot ongeveer 1 miljoen; daar worden sterren van gemaakt.',
  'Everything can be adjusted: home page, Navidrome server, users & rights, stars, lyrics, Opus conversion and what “Update everything” does.':
    'Alles is aan te passen: startpagina, Navidrome-server, gebruikers & rechten, sterren, songteksten, Opus-conversie en wat “Alles bijwerken” doet.',
}
