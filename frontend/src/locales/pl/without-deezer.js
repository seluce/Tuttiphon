// Same keys as ../de/without-deezer.js
export default {
  'Stars':
    'Gwiazdki',
  'Set stars':
    'Ustaw gwiazdki',
  'Star rating':
    'Ocena gwiazdkowa',
  'Stars & library':
    'Gwiazdki i biblioteka',
  'Popularity rank':
    'Ranking popularności',
  'Stars: {found} songs found, {n} set':
    'Gwiazdki: znalezione piosenki: {found}, ustawione: {n}',
  'look up new songs and set stars':
    'wyszukaj nowe piosenki i ustaw gwiazdki',
  'Looking up songs':
    'Wyszukiwanie piosenek',
  'Almost every song has a popularity rank from 0 to about 1 million – the higher, the more popular. Tuttiphon turns this into stars – and “Only the hits” takes the songs with the most stars.':
    'Niemal każda piosenka ma ranking popularności od 0 do ok. 1 miliona – im wyższy, tym piosenka popularniejsza. Tuttiphon zamienia go na gwiazdki – a „Tylko hity” bierze piosenki z największą liczbą gwiazdek.',
  'This is how {n} songs with a known rank are distributed; {missing} were not found.':
    'Tak rozkładają się piosenki ze znanym rankingiem ({n}); nie znaleziono: {missing}.',
  'This is how {n} songs with a known rank are distributed.':
    'Tak rozkładają się piosenki ze znanym rankingiem ({n}).',
  'All stars are set again from the stored ranks with the new levels. Stars given by hand stay, unless you allow overwriting below.':
    'Wszystkie gwiazdki zostaną ustawione ponownie z zapisanych rankingów według nowych poziomów. Gwiazdki nadane ręcznie zostają, chyba że niżej zezwolisz na nadpisywanie.',
  'Rating new songs':
    'Ocenianie nowych piosenek',
  'The number of ListenBrainz listeners decides the stars. Only works for files with a MusicBrainz ID, as Lidarr and Picard write them. Stars given so far stay.':
    'O gwiazdkach decyduje liczba słuchaczy w ListenBrainz. Działa tylko dla plików z identyfikatorem MusicBrainz, takim jak zapisują Lidarr i Picard. Dotychczasowe gwiazdki zostają.',
  'Checks up to {n} songs rated by ListenBrainz again every night in the time window of the night analysis – always the ones unchecked the longest, so the stars stay up to date.':
    'Co noc w oknie czasowym analizy nocnej ponownie sprawdza kolejne piosenki ocenione przez ListenBrainz (do {n}) – zawsze te najdłużej niesprawdzane, tak gwiazdki pozostają aktualne.',
  'ListenBrainz is turned off':
    'ListenBrainz jest wyłączony',
  'ListenBrainz knows {lb}':
    'ListenBrainz zna {lb}',
  'At night Tuttiphon works through everything still open with no time limit – first the measurement, then the AI. Ends at the latest at the end of the time window and before the daily refresh. New music arriving during this time is processed afterwards. The nightly refresh of the stars and the weekly cover search also run in this window.':
    'Nocą Tuttiphon przerabia bez limitu czasu wszystko, co jeszcze czeka – najpierw pomiar, potem AI. Kończy najpóźniej z końcem okna czasowego i przed codziennym odświeżeniem. Nowa muzyka, która pojawi się w tym czasie, zostanie przetworzona później. W tym oknie działają też nocne odświeżanie gwiazdek i cotygodniowe wyszukiwanie okładek.',
  'At night Tuttiphon works through whatever is still open, without a time limit. On a NAS the first pass of a large library takes several nights – after that only new songs are left. The nightly refresh of the stars and the weekly cover search also run in this window.':
    'Nocą Tuttiphon przerabia bez limitu czasu wszystko, co jeszcze czeka. Na NAS pierwszy przebieg dużej biblioteki trwa kilka nocy – potem zostają tylko nowe piosenki. W tym oknie działają też nocne odświeżanie gwiazdek i cotygodniowe wyszukiwanie okładek.',
  'For bands without a music world, Tuttiphon works out where they fit – from similar bands on ListenBrainz, tags, genres, the music styles of the AI sound analysis and the scene catalog. With match rate and reasoning.':
    'Dla zespołów bez świata muzycznego Tuttiphon ustala, gdzie pasują – na podstawie podobnych zespołów w ListenBrainz, tagów, gatunków, stylów muzycznych z analizy brzmienia AI i katalogu scen. Z poziomem dopasowania i uzasadnieniem.',
  'Then there are no personal statistics and no stars of your own until you enter it again. You can still sign in.':
    'Wtedy nie będzie osobistych statystyk ani własnych gwiazdek, dopóki nie wpiszesz go ponownie. Nadal możesz się logować.',
  'For Tuttiphon to show your statistics and set stars in your account, it needs your Navidrome password once – the same as in your music app. It stays on your NAS.':
    'Aby Tuttiphon mógł pokazywać twoje statystyki i ustawiać gwiazdki na twoim koncie, potrzebuje raz twojego hasła Navidrome – tego samego co w aplikacji muzycznej. Zostaje ono na twoim NAS.',
  'No sound vectors yet – the AI sound analysis of the Docker image adds them night by night. Until then the plugin answers with similar bands from ListenBrainz and Last.fm and with the genres.':
    'Jeszcze brak wektorów brzmienia – analiza brzmienia AI w obrazie Docker dodaje je noc po nocy. Do tego czasu wtyczka odpowiada podobnymi zespołami z ListenBrainz i Last.fm oraz gatunkami.',
  'Sees and changes everything: all playlists, music worlds, vibes, people and all settings – including stars, lyrics and conversion.':
    'Widzi i zmienia wszystko: wszystkie playlisty, światy muzyczne, klimaty, osoby i wszystkie ustawienia – w tym gwiazdki, teksty i konwersję.',
  'If you like, Tuttiphon regularly checks whether new music has landed in the music folder, e.g. from Lidarr, and processes it right away: convert, search lyrics, scan Navidrome, set stars.':
    'Jeśli chcesz, Tuttiphon regularnie sprawdza, czy w folderze muzyki pojawiła się nowa muzyka, np. z Lidarr, i od razu ją przetwarza: konwertuje, szuka tekstów, skanuje Navidrome, ustawia gwiazdki.',
  'Once a day, at the time of the daily refresh, Tuttiphon backs up everything that cannot be restored on its own: settings, people, music worlds and playlists, credentials, song ranks, sound analysis, listening history for the recap and the saved original playlists. Not images and logs.':
    'Raz dziennie, o godzinie codziennego odświeżania, Tuttiphon zabezpiecza wszystko, czego nie da się samemu odtworzyć: ustawienia, osoby, światy muzyczne i playlisty, dane logowania, rankingi piosenek, analizę brzmienia, historię słuchania do podsumowań i zapisane oryginalne playlisty. Bez obrazów i dzienników.',
  'For albums without any picture, Tuttiphon fetches a cover – from the Cover Art Archive via the MusicBrainz ID – and places it as cover.jpg next to the music. Existing pictures stay, and new albums get two days so Lidarr can place its own.':
    'Dla albumów bez żadnego obrazu Tuttiphon pobiera okładkę – z Cover Art Archive przez ID MusicBrainz – i zapisuje ją jako cover.jpg obok muzyki. Istniejące obrazy zostają, a nowe albumy dostają dwa dni, żeby Lidarr mógł zapisać własną.',
  'Goes through the most important settings once more: connection, conversion, lyrics, understanding music, stars and what runs by itself. Apart from the connection, nothing changes until you tap “Finish”.':
    'Przechodzi jeszcze raz przez najważniejsze ustawienia: połączenie, konwersję, teksty, zrozumienie muzyki, gwiazdki i to, co działa samo. Poza połączeniem nic się nie zmieni, dopóki nie dotkniesz „Zakończ”.',
  'ListenBrainz knows how many people listen to a song. Tuttiphon turns that into stars in Navidrome: apps like Symfonium then sort the top tracks of every band correctly, and the “Only the hits” playlists know which songs are the hits. No ListenBrainz account needed.':
    'ListenBrainz wie, ile osób słucha danej piosenki. Tuttiphon zamienia to na gwiazdki w Navidrome: aplikacje takie jak Symfonium poprawnie sortują wtedy najlepsze utwory każdego zespołu, a playlisty „Tylko hity” wiedzą, które piosenki są hitami. Konto ListenBrainz nie jest potrzebne.',
  'Stars someone gave by hand stay – only the other songs are rated.':
    'Gwiazdki nadane przez kogoś ręcznie zostają – oceniane są tylko pozostałe piosenki.',
  'The rating replaces stars given by hand too.':
    'Ocena zastępuje także gwiazdki nadane ręcznie.',
  '“Playlists” rebuilds the mixes that are due and switches seasons. “Everything” also runs the steps of “Update everything” – conversion, lyrics, covers, understanding music and stars, as far as they are on.':
    '„Playlisty” przebudowuje należne mixy i przełącza sezony. „Wszystko” uruchamia też kroki „Zaktualizuj wszystko” – konwersję, teksty, okładki, zrozumienie muzyki i gwiazdki, o ile są włączone.',
  'With ListenBrainz, Tuttiphon shows bands here that resemble your favorites but are not in the library yet.':
    'Dzięki ListenBrainz Tuttiphon pokazuje tutaj zespoły podobne do waszych ulubionych, których jeszcze nie ma w bibliotece.',
  'Tags and similar bands for this band come with the next run of “Understand music” – from ListenBrainz (Settings → Intelligence).':
    'Tagi i podobne zespoły dla tego zespołu pojawią się przy następnym przebiegu „Zrozum muzykę” – z ListenBrainz (Ustawienia → Inteligencja).',
  'Get stars: Home → Update everything':
    'Zdobądź gwiazdki: Start → Zaktualizuj wszystko',
  '<b>“Update everything”</b> runs all steps in order – convert, lyrics, covers, sound analysis, playlists, scan, stars. Which steps take part you set under <a class="link" href="#/einstellungen/ablaeufe">Settings → Automation</a>; the log is under <a class="link" href="#/verlauf">History</a>.':
    '<b>„Zaktualizuj wszystko”</b> uruchamia wszystkie kroki po kolei – konwersję, teksty, okładki, analizę brzmienia, playlisty, skan, gwiazdki. Które kroki biorą udział, ustawiasz w <a class="link" href="#/einstellungen/ablaeufe">Ustawienia → Automatyzacja</a>; dziennik jest w <a class="link" href="#/verlauf">Historia</a>.',
  'For “Only the hits” and the order of top songs in apps like Symfonium, Tuttiphon gives stars by popularity on ListenBrainz – day to day only for new songs.':
    'Dla „Tylko hity” i kolejności najlepszych piosenek w aplikacjach takich jak Symfonium Tuttiphon nadaje gwiazdki według popularności w ListenBrainz – na co dzień tylko nowym piosenkom.',
  'Under <a class="link" href="#/einstellungen/deezer">Settings → Stars</a> you set how many stars each popularity rank gets – the chart shows the distribution right away.':
    'W <a class="link" href="#/einstellungen/deezer">Ustawienia → Gwiazdki</a> ustawiasz, ile gwiazdek dostaje każdy ranking popularności – wykres od razu pokazuje rozkład.',
  'The analysis works through what is open at night. The AI’s first pass takes several nights on a NAS; after that only new songs are added. Similar bands and tags come from ListenBrainz, free and without a key. Details are in the <a class="link" href="https://github.com/seluce/tuttiphon/blob/main/docs/06-intelligence.md" target="_blank" rel="noopener">handbook</a>.':
    'Analiza przerabia nocą to, co jeszcze czeka. Pierwszy przebieg AI zajmuje na NAS kilka nocy; potem dochodzą już tylko nowe piosenki. Podobne zespoły i tagi pochodzą z ListenBrainz, za darmo i bez klucza. Szczegóły są w <a class="link" href="https://github.com/seluce/tuttiphon/blob/main/docs/06-intelligence.md" target="_blank" rel="noopener">podręczniku</a>.',
  'If you like, Tuttiphon watches the music folder (<a class="link" href="#/einstellungen/ablaeufe">Settings → Automation → Folder watch</a>). New music – e.g. from Lidarr – is then processed on its own: converted, lyrics, scan, sound, stars.':
    'Jeśli chcesz, Tuttiphon obserwuje folder muzyki (<a class="link" href="#/einstellungen/ablaeufe">Ustawienia → Automatyzacja → Obserwowanie folderu</a>). Nowa muzyka – np. z Lidarr – jest wtedy przetwarzana automatycznie: konwersja, teksty, skan, brzmienie, gwiazdki.',
  '<b>Missing covers:</b> for albums without any picture, Tuttiphon fetches one (Cover Art Archive) and saves it as cover.jpg next to the music. Existing pictures stay untouched.':
    '<b>Brakujące okładki:</b> dla albumów bez żadnego obrazu Tuttiphon pobiera okładkę (Cover Art Archive) i zapisuje ją jako cover.jpg obok muzyki. Istniejące obrazy pozostają nietknięte.',
  'Every day Tuttiphon backs up everything that cannot be restored on its own – settings, playlists, credentials, song ranks, sound analysis and the listening history – as a ZIP file. Under <a class="link" href="#/einstellungen/sicherung">Settings → Backup</a> you back up right away, download backups and set how many are kept.':
    'Codziennie Tuttiphon zabezpiecza wszystko, czego nie da się samemu odtworzyć – ustawienia, playlisty, dane logowania, rankingi piosenek, analizę brzmienia i historię słuchania – jako plik ZIP. W <a class="link" href="#/einstellungen/sicherung">Ustawienia → Kopia zapasowa</a> tworzysz kopię od razu, pobierasz kopie i ustawiasz, ile ich jest przechowywanych.',
  'You say <b>who</b> should play and <b>what</b> kind of mood – from that, Tuttiphon builds playlists that keep themselves up to date: new albums are included automatically, stars by popularity pick out the hits, and what you listen to in your music apps makes the suggestions personal.':
    'Mówisz, <b>kto</b> ma grać i <b>jaki</b> ma być nastrój – na tej podstawie Tuttiphon tworzy playlisty, które same dbają o aktualność: nowe albumy są uwzględniane automatycznie, gwiazdki według popularności wybierają hity, a to, czego słuchacie w swoich aplikacjach muzycznych, czyni propozycje osobistymi.',
  'Does Tuttiphon overwrite my own stars?':
    'Czy Tuttiphon nadpisuje moje własne gwiazdki?',
  'No. Tuttiphon recognizes stars you changed yourselves and leaves them alone – it only fills gaps and updates stars it set itself.':
    'Nie. Tuttiphon rozpoznaje gwiazdki zmienione przez was samych i ich nie rusza – tylko uzupełnia luki i aktualizuje gwiazdki, które sam ustawił.',
  'Popularity of a song, from 0 to about 1 million; it is turned into stars.':
    'Popularność piosenki, od 0 do ok. 1 miliona; zamieniana jest na gwiazdki.',
  'Everything can be adjusted: home page, Navidrome server, users & rights, stars, lyrics, Opus conversion and what “Update everything” does.':
    'Wszystko można dostosować: stronę główną, serwer Navidrome, użytkowników i uprawnienia, gwiazdki, teksty, konwersję do Opus i to, co robi „Zaktualizuj wszystko”.',
}
