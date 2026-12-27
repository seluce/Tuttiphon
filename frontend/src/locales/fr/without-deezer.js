// Same keys as ../de/without-deezer.js
export default {
  'Stars':
    'Étoiles',
  'Set stars':
    'Attribuer les étoiles',
  'Star rating':
    'Notation par étoiles',
  'Stars & library':
    'Étoiles & bibliothèque',
  'Popularity rank':
    'Rang de popularité',
  'Stars: {found} songs found, {n} set':
    'Étoiles : {found} titres trouvés, {n} attribuées',
  'look up new songs and set stars':
    'chercher les nouveaux titres et attribuer les étoiles',
  'Looking up songs':
    'Recherche des titres',
  'Almost every song has a popularity rank from 0 to about 1 million – the higher, the more popular. Tuttiphon turns this into stars – and “Only the hits” takes the songs with the most stars.':
    'Presque chaque titre a un rang de popularité de 0 à environ 1 million – plus il est élevé, plus le titre est populaire. Tuttiphon le transforme en étoiles – et « Seulement les tubes » prend les titres qui ont le plus d’étoiles.',
  'This is how {n} songs with a known rank are distributed; {missing} were not found.':
    'Voici comment se répartissent {n} titres au rang connu ; {missing} n’ont pas été trouvés.',
  'This is how {n} songs with a known rank are distributed.':
    'Voici comment se répartissent {n} titres au rang connu.',
  'All stars are set again from the stored ranks with the new levels. Stars given by hand stay, unless you allow overwriting below.':
    'Toutes les étoiles sont redéfinies à partir des rangs enregistrés avec les nouveaux paliers. Les étoiles données à la main restent, sauf si vous autorisez l’écrasement ci-dessous.',
  'Rating new songs':
    'Noter les nouveaux titres',
  'The number of ListenBrainz listeners decides the stars. Only works for files with a MusicBrainz ID, as Lidarr and Picard write them. Stars given so far stay.':
    'Le nombre d’auditeurs sur ListenBrainz décide des étoiles. Ne fonctionne qu’avec les fichiers qui ont un identifiant MusicBrainz, comme ceux écrits par Lidarr et Picard. Les étoiles déjà attribuées restent.',
  'Checks up to {n} songs rated by ListenBrainz again every night in the time window of the night analysis – always the ones unchecked the longest, so the stars stay up to date.':
    'Revérifie chaque nuit jusqu’à {n} titres notés par ListenBrainz dans la plage horaire de l’analyse nocturne – toujours ceux qui n’ont pas été vérifiés depuis le plus longtemps, ainsi les étoiles restent à jour.',
  'ListenBrainz is turned off':
    'ListenBrainz est désactivé',
  'ListenBrainz knows {lb}':
    'ListenBrainz en connaît {lb}',
  'At night Tuttiphon works through everything still open with no time limit – first the measurement, then the AI. Ends at the latest at the end of the time window and before the daily refresh. New music arriving during this time is processed afterwards. The nightly refresh of the stars and the weekly cover search also run in this window.':
    'La nuit, Tuttiphon traite tout ce qui reste à faire, sans limite de temps – d’abord la mesure, puis l’IA. S’arrête au plus tard à la fin de la plage horaire et avant l’actualisation quotidienne. La nouvelle musique arrivée pendant ce temps est traitée ensuite. L’actualisation nocturne des étoiles et la recherche hebdomadaire de pochettes ont aussi lieu dans cette plage.',
  'At night Tuttiphon works through whatever is still open, without a time limit. On a NAS the first pass of a large library takes several nights – after that only new songs are left. The nightly refresh of the stars and the weekly cover search also run in this window.':
    'La nuit, Tuttiphon traite tout ce qui reste à faire, sans limite de temps. Sur un NAS, le premier passage d’une grande bibliothèque prend plusieurs nuits – ensuite, il ne reste que les nouveaux titres. L’actualisation nocturne des étoiles et la recherche hebdomadaire de pochettes ont aussi lieu dans cette plage.',
  'For bands without a music world, Tuttiphon works out where they fit – from similar bands on ListenBrainz, tags, genres, the music styles of the AI sound analysis and the scene catalog. With match rate and reasoning.':
    'Pour les groupes sans univers musical, Tuttiphon détermine où ils conviennent – d’après les groupes similaires sur ListenBrainz, les tags, les genres, les styles musicaux de l’analyse sonore par IA et le catalogue de scènes. Avec taux de correspondance et justification.',
  'Then there are no personal statistics and no stars of your own until you enter it again. You can still sign in.':
    'Il n’y aura alors plus de statistiques personnelles ni d’étoiles à vous jusqu’à ce que vous le saisissiez à nouveau. Vous pourrez toujours vous connecter.',
  'For Tuttiphon to show your statistics and set stars in your account, it needs your Navidrome password once – the same as in your music app. It stays on your NAS.':
    'Pour que Tuttiphon affiche vos statistiques et attribue des étoiles dans votre compte, il a besoin une fois de votre mot de passe Navidrome – le même que dans votre appli de musique. Il reste sur votre NAS.',
  'No sound vectors yet – the AI sound analysis of the Docker image adds them night by night. Until then the plugin answers with similar bands from ListenBrainz and Last.fm and with the genres.':
    'Pas encore de vecteurs sonores – l’analyse sonore par IA de l’image Docker les ajoute nuit après nuit. D’ici là, le plugin répond avec des groupes similaires de ListenBrainz et Last.fm et avec les genres.',
  'Sees and changes everything: all playlists, music worlds, vibes, people and all settings – including stars, lyrics and conversion.':
    'Voit et modifie tout : toutes les playlists, univers musicaux, ambiances, personnes et tous les réglages – y compris les étoiles, les paroles et la conversion.',
  'If you like, Tuttiphon regularly checks whether new music has landed in the music folder, e.g. from Lidarr, and processes it right away: convert, search lyrics, scan Navidrome, set stars.':
    'Si vous le souhaitez, Tuttiphon vérifie régulièrement si de la nouvelle musique est arrivée dans le dossier de musique, par ex. depuis Lidarr, et la traite aussitôt : conversion, recherche des paroles, scan Navidrome, attribution des étoiles.',
  'Once a day, at the time of the daily refresh, Tuttiphon backs up everything that cannot be restored on its own: settings, people, music worlds and playlists, credentials, song ranks, sound analysis, listening history for the recap and the saved original playlists. Not images and logs.':
    'Une fois par jour, à l’heure de l’actualisation quotidienne, Tuttiphon sauvegarde tout ce qui ne peut pas se reconstituer tout seul : réglages, personnes, univers musicaux et playlists, identifiants, rangs des titres, analyse sonore, historique d’écoute pour la rétrospective et les playlists originales sauvegardées. Pas les images ni les journaux.',
  'For albums without any picture, Tuttiphon fetches a cover – from the Cover Art Archive via the MusicBrainz ID – and places it as cover.jpg next to the music. Existing pictures stay, and new albums get two days so Lidarr can place its own.':
    'Pour les albums sans aucune image, Tuttiphon récupère une pochette – depuis la Cover Art Archive via l’ID MusicBrainz – et la place en cover.jpg à côté de la musique. Les images existantes restent, et les nouveaux albums ont deux jours pour que Lidarr puisse placer la sienne.',
  'Goes through the most important settings once more: connection, conversion, lyrics, understanding music, stars and what runs by itself. Apart from the connection, nothing changes until you tap “Finish”.':
    'Reparcourt les réglages les plus importants : connexion, conversion, paroles, comprendre la musique, étoiles et ce qui tourne tout seul. À part la connexion, rien ne change tant que vous n’appuyez pas sur « Terminer ».',
  'ListenBrainz knows how many people listen to a song. Tuttiphon turns that into stars in Navidrome: apps like Symfonium then sort the top tracks of every band correctly, and the “Only the hits” playlists know which songs are the hits. No ListenBrainz account needed.':
    'ListenBrainz sait combien de personnes écoutent un titre. Tuttiphon en fait des étoiles dans Navidrome : des apps comme Symfonium trient alors correctement les titres phares de chaque groupe, et les playlists « Seulement les tubes » savent quels titres sont les tubes. Aucun compte ListenBrainz nécessaire.',
  'Stars someone gave by hand stay – only the other songs are rated.':
    'Les étoiles données à la main restent – seuls les autres titres sont notés.',
  'The rating replaces stars given by hand too.':
    'La notation remplace aussi les étoiles données à la main.',
  '“Playlists” rebuilds the mixes that are due and switches seasons. “Everything” also runs the steps of “Update everything” – conversion, lyrics, covers, understanding music and stars, as far as they are on.':
    '« Playlists » reconstruit les mix arrivés à échéance et change de saison. « Tout » exécute aussi les étapes de « Tout mettre à jour » – conversion, paroles, pochettes, compréhension de la musique et étoiles, dans la mesure où elles sont activées.',
  'With ListenBrainz, Tuttiphon shows bands here that resemble your favorites but are not in the library yet.':
    'Avec ListenBrainz, Tuttiphon affiche ici des groupes qui ressemblent à vos favoris mais ne sont pas encore dans la bibliothèque.',
  'Tags and similar bands for this band come with the next run of “Understand music” – from ListenBrainz (Settings → Intelligence).':
    'Les tags et les groupes similaires de ce groupe arrivent avec la prochaine exécution de « Comprendre la musique » – depuis ListenBrainz (Paramètres → Intelligence).',
  'Get stars: Home → Update everything':
    'Obtenir les étoiles : Accueil → Tout mettre à jour',
  '<b>“Update everything”</b> runs all steps in order – convert, lyrics, covers, sound analysis, playlists, scan, stars. Which steps take part you set under <a class="link" href="#/einstellungen/ablaeufe">Settings → Automation</a>; the log is under <a class="link" href="#/verlauf">History</a>.':
    '<b>« Tout mettre à jour »</b> exécute toutes les étapes dans l’ordre – conversion, paroles, pochettes, analyse sonore, playlists, scan, étoiles. Vous choisissez les étapes incluses sous <a class="link" href="#/einstellungen/ablaeufe">Paramètres → Automatisation</a> ; le journal se trouve sous <a class="link" href="#/verlauf">Historique</a>.',
  'For “Only the hits” and the order of top songs in apps like Symfonium, Tuttiphon gives stars by popularity on ListenBrainz – day to day only for new songs.':
    'Pour « Seulement les tubes » et l’ordre des titres phares dans les applis comme Symfonium, Tuttiphon attribue des étoiles selon la popularité sur ListenBrainz – au quotidien seulement pour les nouveaux titres.',
  'Under <a class="link" href="#/einstellungen/deezer">Settings → Stars</a> you set how many stars each popularity rank gets – the chart shows the distribution right away.':
    'Sous <a class="link" href="#/einstellungen/deezer">Paramètres → Étoiles</a>, vous réglez combien d’étoiles reçoit chaque rang de popularité – le graphique montre aussitôt la répartition.',
  'The analysis works through what is open at night. The AI’s first pass takes several nights on a NAS; after that only new songs are added. Similar bands and tags come from ListenBrainz, free and without a key. Details are in the <a class="link" href="https://github.com/seluce/tuttiphon/blob/main/docs/06-intelligence.md" target="_blank" rel="noopener">handbook</a>.':
    'L’analyse traite la nuit ce qui reste à faire. Sur un NAS, le premier passage de l’IA prend plusieurs nuits ; ensuite, seuls les nouveaux titres s’ajoutent. Les groupes similaires et les tags viennent de ListenBrainz, gratuitement et sans clé. Les détails se trouvent dans le <a class="link" href="https://github.com/seluce/tuttiphon/blob/main/docs/06-intelligence.md" target="_blank" rel="noopener">manuel</a>.',
  'If you like, Tuttiphon watches the music folder (<a class="link" href="#/einstellungen/ablaeufe">Settings → Automation → Folder watch</a>). New music – e.g. from Lidarr – is then processed on its own: converted, lyrics, scan, sound, stars.':
    'Si vous le souhaitez, Tuttiphon surveille le dossier de musique (<a class="link" href="#/einstellungen/ablaeufe">Paramètres → Automatisation → Surveillance des dossiers</a>). La nouvelle musique – par ex. venant de Lidarr – est alors traitée toute seule : conversion, paroles, scan, son, étoiles.',
  '<b>Missing covers:</b> for albums without any picture, Tuttiphon fetches one (Cover Art Archive) and saves it as cover.jpg next to the music. Existing pictures stay untouched.':
    '<b>Pochettes manquantes :</b> pour les albums sans aucune image, Tuttiphon en récupère une (Cover Art Archive) et l’enregistre en cover.jpg à côté de la musique. Les images existantes restent intactes.',
  'Every day Tuttiphon backs up everything that cannot be restored on its own – settings, playlists, credentials, song ranks, sound analysis and the listening history – as a ZIP file. Under <a class="link" href="#/einstellungen/sicherung">Settings → Backup</a> you back up right away, download backups and set how many are kept.':
    'Chaque jour, Tuttiphon sauvegarde tout ce qui ne peut pas se reconstituer tout seul – réglages, playlists, identifiants, rangs des titres, analyse sonore et historique d’écoute – dans un fichier ZIP. Sous <a class="link" href="#/einstellungen/sicherung">Paramètres → Sauvegarde</a>, vous sauvegardez tout de suite, téléchargez des sauvegardes et réglez combien sont conservées.',
  'You say <b>who</b> should play and <b>what</b> kind of mood – from that, Tuttiphon builds playlists that keep themselves up to date: new albums are included automatically, stars by popularity pick out the hits, and what you listen to in your music apps makes the suggestions personal.':
    'Vous dites <b>qui</b> doit jouer et <b>quelle</b> humeur – Tuttiphon en fait des playlists qui se tiennent à jour toutes seules : les nouveaux albums sont inclus automatiquement, les étoiles selon la popularité repèrent les tubes, et ce que vous écoutez dans vos applis de musique rend les suggestions personnelles.',
  'Does Tuttiphon overwrite my own stars?':
    'Tuttiphon écrase-t-il mes propres étoiles ?',
  'No. Tuttiphon recognizes stars you changed yourselves and leaves them alone – it only fills gaps and updates stars it set itself.':
    'Non. Tuttiphon reconnaît les étoiles que vous avez modifiées vous-mêmes et n’y touche pas – il ne fait que combler les manques et mettre à jour les étoiles qu’il a lui-même attribuées.',
  'Popularity of a song, from 0 to about 1 million; it is turned into stars.':
    'Popularité d’un titre, de 0 à environ 1 million ; il est converti en étoiles.',
  'Everything can be adjusted: home page, Navidrome server, users & rights, stars, lyrics, Opus conversion and what “Update everything” does.':
    'Tout se règle : page d’accueil, serveur Navidrome, utilisateurs & droits, étoiles, paroles, conversion Opus et ce que fait « Tout mettre à jour ».',
}
