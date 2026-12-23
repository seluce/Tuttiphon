// Same keys as ../de/setup.js
export default {
  'Set up Tuttiphon':
    'Tuttiphon instellen',
  'Setup assistant':
    'Installatieassistent',
  'A few questions about what Tuttiphon should do – each with a sensible default. Apart from the connection, nothing changes until you tap “Finish”.':
    'Een paar vragen over wat Tuttiphon moet doen – elk met een verstandige standaard. Behalve de verbinding verandert er niets tot je op “Afronden” tikt.',
  'Skip setup':
    'Installatie overslaan',
  'Summary':
    'Overzicht',
  'Finish':
    'Afronden',
  'Finish and start':
    'Afronden en starten',
  'Skip the setup?':
    'Installatie overslaan?',
  'Tuttiphon keeps its current settings. You find everything under Settings – and this assistant under Settings → General.':
    'Tuttiphon houdt zijn huidige instellingen. Je vindt alles onder Instellingen – en deze assistent onder Instellingen → Algemeen.',
  'Everything is under Settings whenever you need it.':
    'Alles staat onder Instellingen wanneer je het nodig hebt.',
  'Setup saved – the first run is starting.':
    'Installatie opgeslagen – de eerste run start.',
  'Setup saved – but the first run could not start. Start it later with “Update everything”.':
    'Installatie opgeslagen – maar de eerste run kon niet starten. Start hem later met “Alles bijwerken”.',
  'Setup saved ✓':
    'Installatie opgeslagen ✓',
  'Connect to Navidrome':
    'Verbinden met Navidrome',
  'Tuttiphon reads your library from Navidrome and writes the playlists back there. For that it needs the address of Navidrome and an admin account – in the background, for scans, playlists and their owners.':
    'Tuttiphon leest je bibliotheek uit Navidrome en schrijft de playlists daar terug. Daarvoor heeft het het adres van Navidrome en een beheerdersaccount nodig – op de achtergrond, voor scans, playlists en hun eigenaren.',
  'Connected – Navidrome {version}':
    'Verbonden – Navidrome {version}',
  'Tuttiphon cannot reach Navidrome yet: {error}':
    'Tuttiphon kan Navidrome nog niet bereiken: {error}',
  'Tuttiphon cannot reach Navidrome yet.':
    'Tuttiphon kan Navidrome nog niet bereiken.',
  '“{user}” is not an administrator in Navidrome – Tuttiphon needs an admin account for scans, playlists and their owners.':
    '“{user}” is geen beheerder in Navidrome – Tuttiphon heeft een beheerdersaccount nodig voor scans, playlists en hun eigenaren.',
  'The connection is set in docker-compose.yaml – it can only be changed there.':
    'De verbinding is ingesteld in docker-compose.yaml – ze kan alleen daar worden gewijzigd.',
  'Change connection':
    'Verbinding wijzigen',
  'Without a working connection Tuttiphon can neither read your library nor write playlists – so the next steps only make sense once it works. Can’t get it to work right now? Skip the setup and connect later under Settings → Navidrome.':
    'Zonder werkende verbinding kan Tuttiphon je bibliotheek niet lezen en geen playlists schrijven – de volgende stappen hebben dus pas zin als het werkt. Lukt het nu niet? Sla de installatie over en verbind later onder Instellingen → Navidrome.',
  'Convert lossless files?':
    'Lossless bestanden converteren?',
  'Lossless files such as FLAC are large. Converted, they sound the same to the ear but take only about a fifth of the space – ideal for phones and for listening offline.':
    'Lossless bestanden zoals FLAC zijn groot. Geconverteerd klinken ze voor het oor hetzelfde, maar nemen ze maar ongeveer een vijfde van de ruimte in – ideaal voor telefoons en om offline te luisteren.',
  'Your files stay exactly as they are.':
    'Je bestanden blijven precies zoals ze zijn.',
  'Smallest files, ideal for Android · {n} kbit/s':
    'Kleinste bestanden, ideaal voor Android · {n} kbit/s',
  'For iPhone, iPad and Mac · {n} kbit/s':
    'Voor iPhone, iPad en Mac · {n} kbit/s',
  'Converted are the lossless files in the music folder – FLAC, more formats under Settings → Conversion. The first run takes everything that is there, after that only new files. Files fresh from Lidarr get a few minutes of rest first.':
    'Geconverteerd worden de lossless bestanden in de muziekmap – FLAC, meer formaten onder Instellingen → Conversie. De eerste run neemt alles wat er is, daarna alleen nieuwe bestanden. Bestanden die net van Lidarr komen, krijgen eerst een paar minuten rust.',
  'Every new file is checked first: only when it is just as long as the original, to the second, does Tuttiphon touch the original. Tags and cover are kept.':
    'Elk nieuw bestand wordt eerst gecontroleerd: pas als het tot op de seconde even lang is als het origineel, raakt Tuttiphon het origineel aan. Tags en cover blijven behouden.',
  'And the original?':
    'En het origineel?',
  'Move to the archive':
    'Naar het archief verplaatsen',
  'The original goes to the archive folder, in the same folder structure. The safest choice – you can always get it back.':
    'Het origineel gaat naar de archiefmap, in dezelfde mapstructuur. De veiligste keuze – je kunt het altijd terughalen.',
  'The original stays next to the new file. Both are then in your library, and it needs the most space. If you delete the originals later, their plays and stars are gone.':
    'Het origineel blijft naast het nieuwe bestand staan. Beide staan dan in je bibliotheek, en het kost de meeste ruimte. Verwijder je de originelen later, dan zijn hun afspeelbeurten en sterren weg.',
  'The original is gone for good. Only if you have a backup of your music.':
    'Het origineel is definitief weg. Alleen als je een back-up van je muziek hebt.',
  'The folder does not exist yet – without it nothing is converted. Create it or choose another one under Settings → Storage locations. In the Docker container you set it as a volume in docker-compose.yaml.':
    'De map bestaat nog niet – zonder deze map wordt er niets geconverteerd. Maak hem aan of kies een andere onder Instellingen → Opslaglocaties. In de Docker-container stel je hem als volume in docker-compose.yaml in.',
  'Tuttiphon may not write to this folder, so the originals cannot be moved there. Fix the permissions or choose another folder under Settings → Storage locations.':
    'Tuttiphon mag niet in deze map schrijven, dus kunnen de originelen daar niet naartoe worden verplaatst. Herstel de rechten of kies een andere map onder Instellingen → Opslaglocaties.',
  'Deleted originals cannot be restored – the backup of Tuttiphon contains only its own data, not your music.':
    'Verwijderde originelen kunnen niet worden hersteld – de back-up van Tuttiphon bevat alleen zijn eigen gegevens, niet je muziek.',
  'Tuttiphon looks up missing lyrics and saves them as files next to the songs: synced lyrics as .lrc, plain text as .txt. Navidrome reads them at the next scan, and many players show them – Symfonium even line by line while the song plays.':
    'Tuttiphon zoekt ontbrekende songteksten op en slaat ze op als bestanden naast de nummers: gesynchroniseerde songteksten als .lrc, gewone tekst als .txt. Navidrome leest ze bij de volgende scan in, en veel spelers tonen ze – Symfonium zelfs regel voor regel terwijl het nummer speelt.',
  'Only adds files next to the songs – the music files stay untouched.':
    'Voegt alleen bestanden toe naast de nummers – de muziekbestanden blijven onaangeroerd.',
  'At least one provider must stay on.':
    'Er moet minstens één bron aan blijven.',
  'Tuttiphon listens to every song – completely locally, without a cloud and without costs. From that come sound vibes such as “Falling asleep”, mixes with smooth transitions and the classification of new bands. It works gently: mostly at night, during the day only a few minutes per run.':
    'Tuttiphon luistert naar elk nummer – volledig lokaal, zonder cloud en zonder kosten. Daaruit ontstaan klanksferen zoals “In slaap vallen”, mixen met vloeiende overgangen en de indeling van nieuwe bands. Het werkt rustig: vooral ’s nachts, overdag maar een paar minuten per run.',
  'Measures tempo, energy, danceability and timbre of every song.':
    'Meet tempo, energie, dansbaarheid en klankkleur van elk nummer.',
  'Also recognizes mood, vocals or instrumental, instruments, themes, key and music style.':
    'Herkent ook stemming, zang of instrumentaal, instrumenten, thema’s, toonsoort en muziekstijl.',
  'The AI sound analysis is not installed here – it is part of the Docker image. The measurement works without it.':
    'De AI-klankanalyse is hier niet geïnstalleerd – ze zit in het Docker-image. De meting werkt zonder.',
  'AI sound analysis: {reason} The measurement works without it.':
    'AI-klankanalyse: {reason} De meting werkt zonder.',
  'Finds the same recording stored twice in the same album or folder – also as another format. About 3 KB per song.':
    'Vindt dezelfde opname die in hetzelfde album of dezelfde map twee keer is opgeslagen – ook als ander formaat. Ongeveer 3 KB per nummer.',
  'At night Tuttiphon works through whatever is still open, without a time limit. On a NAS the first pass of a large library takes several nights – after that only new songs are left. The nightly Deezer refresh and the weekly cover search also run in this window.':
    '’s Nachts werkt Tuttiphon af wat nog openstaat, zonder tijdslimiet. Op een NAS duurt de eerste ronde van een grote bibliotheek meerdere nachten – daarna blijven alleen nieuwe nummers over. De nachtelijke Deezer-verversing en de wekelijkse coverzoektocht vinden ook in dit tijdvenster plaats.',
  'Start and end must not be the same.':
    'Begin en einde mogen niet gelijk zijn.',
  'Star ratings from Deezer':
    'Sterbeoordelingen van Deezer',
  'Deezer knows how popular almost every song is. Tuttiphon turns that into stars in Navidrome: apps like Symfonium then sort the top tracks of every band correctly, and the “Only the hits” playlists know which songs are the hits. No Deezer account needed.':
    'Deezer weet hoe populair bijna elk nummer is. Tuttiphon maakt daar sterren van in Navidrome: apps zoals Symfonium sorteren dan de toptracks van elke band goed, en de “Alleen de hits”-playlists weten welke nummers de hits zijn. Geen Deezer-account nodig.',
  'Set stars from Deezer':
    'Sterren zetten via Deezer',
  'New songs are rated during “Update everything”; in the time window of the night analysis a portion is checked again every night.':
    'Nieuwe nummers worden beoordeeld tijdens “Alles bijwerken”; in het tijdvenster van de nachtanalyse wordt elke nacht een deel opnieuw gecontroleerd.',
  'Songs rated by hand':
    'Handmatig beoordeelde nummers',
  'Keep their stars':
    'Hun sterren behouden',
  'Stars someone gave by hand stay – Deezer only rates the other songs.':
    'Sterren die iemand handmatig heeft gegeven, blijven – Deezer beoordeelt alleen de andere nummers.',
  'Overwrite':
    'Overschrijven',
  'The Deezer rating replaces stars given by hand too.':
    'De Deezer-beoordeling vervangt ook handmatig gegeven sterren.',
  'Stars given by hand are lost with the next rating – they cannot be restored.':
    'Handmatig gegeven sterren gaan bij de volgende beoordeling verloren – ze kunnen niet worden hersteld.',
  'What should run by itself?':
    'Wat moet er vanzelf gebeuren?',
  'Tuttiphon can keep everything up to date by itself every day – and pick up new music as soon as it lands in the music folder. Both run as long as Tuttiphon is running, ideally in the Docker container on the NAS.':
    'Tuttiphon kan alles elke dag zelf up-to-date houden – en nieuwe muziek oppakken zodra die in de muziekmap belandt. Beide werken zolang Tuttiphon draait, het liefst in de Docker-container op de NAS.',
  '“Playlists” rebuilds the mixes that are due and switches seasons. “Everything” also runs the steps of “Update everything” – conversion, lyrics, covers, understanding music and Deezer, as far as they are on.':
    '“Playlists” bouwt de mixen opnieuw op die aan de beurt zijn en wisselt seizoenen. “Alles” voert ook de stappen van “Alles bijwerken” uit – conversie, songteksten, covers, muziek begrijpen en Deezer, voor zover ze aan staan.',
  'Anything missed is caught up at the next start.':
    'Wat is gemist, wordt bij de volgende start ingehaald.',
  'All set?':
    'Alles klaar?',
  'This is what Tuttiphon will do. Everything can be changed later under Settings – and this assistant is under Settings → General.':
    'Dit gaat Tuttiphon doen. Alles is later te wijzigen onder Instellingen – en deze assistent staat onder Instellingen → Algemeen.',
  'Not connected':
    'Niet verbonden',
  'Off – files stay as they are':
    'Uit – bestanden blijven zoals ze zijn',
  'originals to the archive':
    'originelen naar het archief',
  'originals are kept':
    'originelen blijven behouden',
  'originals are deleted':
    'originelen worden verwijderd',
  'search with {providers}':
    'zoeken met {providers}',
  'no search':
    'niet zoeken',
  'also text only':
    'ook alleen tekst',
  '“text only” is replaced by synced lyrics later':
    '“alleen tekst” wordt later vervangen door gesynchroniseerde songteksten',
  'duplicate lyrics files are deleted':
    'dubbele songtekstbestanden worden verwijderd',
  'measurement and AI · {depth}':
    'meting en AI · {depth}',
  'measurement · {depth}':
    'meting · {depth}',
  'no sound analysis':
    'geen klankanalyse',
  'audio fingerprints':
    'audiovingerafdrukken',
  'at night {from}–{to}':
    '’s nachts {from}–{to}',
  'no night analysis':
    'geen nachtanalyse',
  'for {accounts}':
    'voor {accounts}',
  'no accounts yet':
    'nog geen accounts',
  'overwrites stars given by hand':
    'overschrijft handmatig gegeven sterren',
  'stars given by hand stay':
    'handmatig gegeven sterren blijven',
  'no daily refresh':
    'geen dagelijkse verversing',
  'every day at {time}: {what}':
    'elke dag om {time}: {what}',
  'everything':
    'alles',
  'folder watch every {n} min':
    'mapbewaking elke {n} min',
  'no folder watch':
    'geen mapbewaking',
  'Start the first run now':
    'De eerste run nu starten',
  'Runs “Update everything” once after “Finish”: {steps}. With a large library the first run takes a while – you can follow it on the home page and stop it at any time.':
    'Voert na “Afronden” één keer “Alles bijwerken” uit: {steps}. Bij een grote bibliotheek duurt de eerste run even – je kunt hem op de startpagina volgen en altijd stoppen.',
  'Only possible with a working connection to Navidrome.':
    'Alleen mogelijk met een werkende verbinding met Navidrome.',
  'Run the setup assistant again':
    'De installatieassistent opnieuw doorlopen',
  'Goes through the most important settings once more: connection, conversion, lyrics, understanding music, Deezer stars and what runs by itself. Apart from the connection, nothing changes until you tap “Finish”.':
    'Loopt de belangrijkste instellingen nog een keer door: verbinding, conversie, songteksten, muziek begrijpen, Deezer-sterren en wat er vanzelf gebeurt. Behalve de verbinding verandert er niets tot je op “Afronden” tikt.',
}
