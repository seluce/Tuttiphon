// Same keys as ../de/without-deezer.js
export default {
  'Stars':
    'Stelle',
  'Set stars':
    'Assegna le stelle',
  'Star rating':
    'Valutazione a stelle',
  'Stars & library':
    'Stelle e libreria',
  'Popularity rank':
    'Rank di popolarità',
  'Stars: {found} songs found, {n} set':
    'Stelle: {found} brani trovati, {n} assegnate',
  'look up new songs and set stars':
    'cerca i nuovi brani e assegna le stelle',
  'Looking up songs':
    'Ricerca dei brani',
  'Almost every song has a popularity rank from 0 to about 1 million – the higher, the more popular. Tuttiphon turns this into stars – and “Only the hits” takes the songs with the most stars.':
    'Quasi ogni brano ha un rank di popolarità da 0 a circa 1 milione – più è alto, più è popolare. Tuttiphon lo trasforma in stelle – e «Solo le hit» prende i brani con più stelle.',
  'This is how {n} songs with a known rank are distributed; {missing} were not found.':
    'Ecco come si distribuiscono {n} brani con rank noto; {missing} non sono stati trovati.',
  'This is how {n} songs with a known rank are distributed.':
    'Ecco come si distribuiscono {n} brani con rank noto.',
  'All stars are set again from the stored ranks with the new levels. Stars given by hand stay, unless you allow overwriting below.':
    'Tutte le stelle vengono reimpostate dai rank salvati con i nuovi livelli. Le stelle date a mano restano, a meno che qui sotto tu non consenta di sovrascriverle.',
  'Rating new songs':
    'Valutare i nuovi brani',
  'The number of ListenBrainz listeners decides the stars. Only works for files with a MusicBrainz ID, as Lidarr and Picard write them. Stars given so far stay.':
    'Il numero di ascoltatori su ListenBrainz decide le stelle. Funziona solo con file che hanno un ID MusicBrainz, come quelli scritti da Lidarr e Picard. Le stelle già assegnate restano.',
  'Checks up to {n} songs rated by ListenBrainz again every night in the time window of the night analysis – always the ones unchecked the longest, so the stars stay up to date.':
    'Ogni notte, nella fascia oraria dell\'analisi notturna, ricontrolla fino a {n} brani valutati da ListenBrainz – sempre quelli non controllati da più tempo, così le stelle restano aggiornate.',
  'ListenBrainz is turned off':
    'ListenBrainz è disattivato',
  'ListenBrainz knows {lb}':
    'ListenBrainz ne conosce {lb}',
  'At night Tuttiphon works through everything still open with no time limit – first the measurement, then the AI. Ends at the latest at the end of the time window and before the daily refresh. New music arriving during this time is processed afterwards. The nightly refresh of the stars and the weekly cover search also run in this window.':
    'Di notte Tuttiphon elabora senza limite di tempo tutto ciò che resta da fare – prima la misurazione, poi l\'IA. Termina al più tardi alla fine della fascia oraria e prima dell\'aggiornamento giornaliero. La nuova musica che arriva in questo periodo viene elaborata dopo. In questa fascia oraria si svolgono anche l\'aggiornamento notturno delle stelle e la ricerca settimanale delle copertine.',
  'At night Tuttiphon works through whatever is still open, without a time limit. On a NAS the first pass of a large library takes several nights – after that only new songs are left. The nightly refresh of the stars and the weekly cover search also run in this window.':
    'Di notte Tuttiphon elabora, senza limite di tempo, ciò che resta da fare. Su un NAS il primo passaggio di una grande libreria richiede diverse notti – poi restano solo i nuovi brani. In questa fascia oraria si svolgono anche l\'aggiornamento notturno delle stelle e la ricerca settimanale delle copertine.',
  'For bands without a music world, Tuttiphon works out where they fit – from similar bands on ListenBrainz, tags, genres, the music styles of the AI sound analysis and the scene catalog. With match rate and reasoning.':
    'Per le band senza mondo musicale, Tuttiphon calcola dove si adattano – da band simili su ListenBrainz, tag, generi, stili musicali dell\'analisi del suono con IA e dal catalogo delle scene. Con percentuale di corrispondenza e motivazione.',
  'Then there are no personal statistics and no stars of your own until you enter it again. You can still sign in.':
    'Così non ci saranno più statistiche personali né stelle tue finché non la inserisci di nuovo. Potrai comunque accedere.',
  'For Tuttiphon to show your statistics and set stars in your account, it needs your Navidrome password once – the same as in your music app. It stays on your NAS.':
    'Perché Tuttiphon possa mostrare le tue statistiche e assegnare stelle nel tuo account, ha bisogno una volta della tua password di Navidrome – la stessa della tua app musicale. Resta sul NAS di casa.',
  'No sound vectors yet – the AI sound analysis of the Docker image adds them night by night. Until then the plugin answers with similar bands from ListenBrainz and Last.fm and with the genres.':
    'Ancora nessun vettore sonoro – l\'analisi del suono con IA dell\'immagine Docker li aggiunge notte dopo notte. Fino ad allora il plugin risponde con band simili da ListenBrainz e Last.fm e dai generi.',
  'Sees and changes everything: all playlists, music worlds, vibes, people and all settings – including stars, lyrics and conversion.':
    'Vede e modifica tutto: tutte le playlist, i mondi musicali, le atmosfere, le persone e tutte le impostazioni – comprese stelle, testi e conversione.',
  'If you like, Tuttiphon regularly checks whether new music has landed in the music folder, e.g. from Lidarr, and processes it right away: convert, search lyrics, scan Navidrome, set stars.':
    'Se vuoi, Tuttiphon controlla regolarmente se è arrivata nuova musica nella cartella della musica, ad es. da Lidarr, e la elabora subito: conversione, ricerca dei testi, scansione di Navidrome, assegnazione delle stelle.',
  'Once a day, at the time of the daily refresh, Tuttiphon backs up everything that cannot be restored on its own: settings, people, music worlds and playlists, credentials, song ranks, sound analysis, listening history for the recap and the saved original playlists. Not images and logs.':
    'Una volta al giorno, all\'ora dell\'aggiornamento giornaliero, Tuttiphon fa il backup di tutto ciò che non si può ripristinare da solo: impostazioni, persone, mondi musicali e playlist, credenziali, rank dei brani, analisi del suono, cronologia degli ascolti per il riepilogo e le playlist originali salvate. Non le immagini e i registri.',
  'For albums without any picture, Tuttiphon fetches a cover – from the Cover Art Archive via the MusicBrainz ID – and places it as cover.jpg next to the music. Existing pictures stay, and new albums get two days so Lidarr can place its own.':
    'Per gli album senza alcuna immagine, Tuttiphon recupera una copertina – dal Cover Art Archive tramite l\'ID MusicBrainz – e la mette come cover.jpg accanto alla musica. Le immagini esistenti restano, e i nuovi album hanno due giorni di tempo perché Lidarr possa mettere la sua.',
  'Goes through the most important settings once more: connection, conversion, lyrics, understanding music, stars and what runs by itself. Apart from the connection, nothing changes until you tap “Finish”.':
    'Ripercorre le impostazioni più importanti: connessione, conversione, testi, capire la musica, stelle e cosa funziona da solo. A parte la connessione, non cambia nulla finché non tocchi «Fine».',
  'ListenBrainz knows how many people listen to a song. Tuttiphon turns that into stars in Navidrome: apps like Symfonium then sort the top tracks of every band correctly, and the “Only the hits” playlists know which songs are the hits. No ListenBrainz account needed.':
    'ListenBrainz sa quante persone ascoltano un brano. Tuttiphon lo trasforma in stelle in Navidrome: app come Symfonium ordinano così correttamente i brani top di ogni band, e le playlist «Solo le hit» sanno quali brani sono le hit. Non serve un account ListenBrainz.',
  'Stars someone gave by hand stay – only the other songs are rated.':
    'Le stelle date a mano da qualcuno restano – vengono valutati solo gli altri brani.',
  'The rating replaces stars given by hand too.':
    'La valutazione sostituisce anche le stelle date a mano.',
  '“Playlists” rebuilds the mixes that are due and switches seasons. “Everything” also runs the steps of “Update everything” – conversion, lyrics, covers, understanding music and stars, as far as they are on.':
    '«Playlist» ricompone i mix in scadenza e cambia le stagioni. «Tutto» esegue anche i passaggi di «Aggiorna tutto» – conversione, testi, copertine, capire la musica e stelle, per quanto attivi.',
  'With ListenBrainz, Tuttiphon shows bands here that resemble your favorites but are not in the library yet.':
    'Con ListenBrainz, Tuttiphon mostra qui band simili alle tue preferite che non sono ancora nella libreria.',
  'Tags and similar bands for this band come with the next run of “Understand music” – from ListenBrainz (Settings → Intelligence).':
    'Tag e band simili per questa band arrivano con la prossima esecuzione di «Capire la musica» – da ListenBrainz (Impostazioni → Intelligenza).',
  'Get stars: Home → Update everything':
    'Ottieni le stelle: Home → Aggiorna tutto',
  '<b>“Update everything”</b> runs all steps in order – convert, lyrics, covers, sound analysis, playlists, scan, stars. Which steps take part you set under <a class="link" href="#/einstellungen/ablaeufe">Settings → Automation</a>; the log is under <a class="link" href="#/verlauf">History</a>.':
    '<b>«Aggiorna tutto»</b> esegue tutti i passaggi in ordine – conversione, testi, copertine, analisi del suono, playlist, scansione, stelle. Quali passaggi partecipano lo imposti in <a class="link" href="#/einstellungen/ablaeufe">Impostazioni → Automazione</a>; il registro è in <a class="link" href="#/verlauf">Cronologia</a>.',
  'For “Only the hits” and the order of top songs in apps like Symfonium, Tuttiphon gives stars by popularity on ListenBrainz – day to day only for new songs.':
    'Per «Solo le hit» e l\'ordine dei brani top in app come Symfonium, Tuttiphon assegna stelle in base alla popolarità su ListenBrainz – nell\'uso quotidiano solo per i nuovi brani.',
  'Under <a class="link" href="#/einstellungen/deezer">Settings → Stars</a> you set how many stars each popularity rank gets – the chart shows the distribution right away.':
    'In <a class="link" href="#/einstellungen/deezer">Impostazioni → Stelle</a> imposti quante stelle riceve ogni livello di popolarità – il grafico mostra subito la distribuzione.',
  'The analysis works through what is open at night. The AI’s first pass takes several nights on a NAS; after that only new songs are added. Similar bands and tags come from ListenBrainz, free and without a key. Details are in the <a class="link" href="https://github.com/seluce/tuttiphon/blob/main/docs/06-intelligence.md" target="_blank" rel="noopener">handbook</a>.':
    'L\'analisi elabora di notte ciò che è ancora in sospeso. Il primo passaggio dell\'IA richiede diverse notti su un NAS; dopo si aggiungono solo i brani nuovi. Band simili e tag arrivano da ListenBrainz, gratis e senza chiave. I dettagli sono nel <a class="link" href="https://github.com/seluce/tuttiphon/blob/main/docs/06-intelligence.md" target="_blank" rel="noopener">manuale</a>.',
  'If you like, Tuttiphon watches the music folder (<a class="link" href="#/einstellungen/ablaeufe">Settings → Automation → Folder watch</a>). New music – e.g. from Lidarr – is then processed on its own: converted, lyrics, scan, sound, stars.':
    'Se vuoi, Tuttiphon tiene d\'occhio la cartella della musica (<a class="link" href="#/einstellungen/ablaeufe">Impostazioni → Automazione → Monitoraggio cartelle</a>). La nuova musica – ad es. da Lidarr – viene poi elaborata da sola: conversione, testi, scansione, suono, stelle.',
  '<b>Missing covers:</b> for albums without any picture, Tuttiphon fetches one (Cover Art Archive) and saves it as cover.jpg next to the music. Existing pictures stay untouched.':
    '<b>Copertine mancanti:</b> per gli album senza alcuna immagine, Tuttiphon ne recupera una (Cover Art Archive) e la salva come cover.jpg accanto alla musica. Le immagini esistenti restano intatte.',
  'Every day Tuttiphon backs up everything that cannot be restored on its own – settings, playlists, credentials, song ranks, sound analysis and the listening history – as a ZIP file. Under <a class="link" href="#/einstellungen/sicherung">Settings → Backup</a> you back up right away, download backups and set how many are kept.':
    'Ogni giorno Tuttiphon fa il backup di tutto ciò che non si può ripristinare da solo – impostazioni, playlist, credenziali, rank dei brani, analisi del suono e cronologia degli ascolti – come file ZIP. In <a class="link" href="#/einstellungen/sicherung">Impostazioni → Backup</a> fai subito un backup, scarichi i backup e imposti quanti conservarne.',
  'You say <b>who</b> should play and <b>what</b> kind of mood – from that, Tuttiphon builds playlists that keep themselves up to date: new albums are included automatically, stars by popularity pick out the hits, and what you listen to in your music apps makes the suggestions personal.':
    'Tu dici <b>chi</b> deve suonare e <b>che</b> mood vuoi – da qui Tuttiphon crea playlist che si aggiornano da sole: i nuovi album entrano in automatico, le stelle in base alla popolarità selezionano le hit e ciò che ascoltate nelle vostre app musicali rende i suggerimenti personali.',
  'Does Tuttiphon overwrite my own stars?':
    'Tuttiphon sovrascrive le mie stelle?',
  'No. Tuttiphon recognizes stars you changed yourselves and leaves them alone – it only fills gaps and updates stars it set itself.':
    'No. Tuttiphon riconosce le stelle che hai cambiato tu e le lascia stare – riempie solo i vuoti e aggiorna le stelle che ha assegnato lui.',
  'Popularity of a song, from 0 to about 1 million; it is turned into stars.':
    'Popolarità di un brano, da 0 a circa 1 milione; viene trasformata in stelle.',
  'Everything can be adjusted: home page, Navidrome server, users & rights, stars, lyrics, Opus conversion and what “Update everything” does.':
    'Tutto è personalizzabile: pagina iniziale, server Navidrome, utenti e permessi, stelle, testi, conversione in Opus e cosa fa «Aggiorna tutto».',
}
