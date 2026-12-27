// Same keys as ../de/without-deezer.js
export default {
  'Stars':
    'Estrellas',
  'Set stars':
    'Poner estrellas',
  'Star rating':
    'Valoración con estrellas',
  'Stars & library':
    'Estrellas y biblioteca',
  'Popularity rank':
    'Posición de popularidad',
  'Stars: {found} songs found, {n} set':
    'Estrellas: {found} canciones encontradas, {n} puestas',
  'look up new songs and set stars':
    'buscar canciones nuevas y poner estrellas',
  'Looking up songs':
    'Buscando canciones',
  'Almost every song has a popularity rank from 0 to about 1 million – the higher, the more popular. Tuttiphon turns this into stars – and “Only the hits” takes the songs with the most stars.':
    'Casi cada canción tiene una posición de popularidad de 0 a cerca de 1 millón – cuanto más alta, más popular. Tuttiphon la convierte en estrellas – y «Solo los éxitos» toma las canciones con más estrellas.',
  'This is how {n} songs with a known rank are distributed; {missing} were not found.':
    'Así se reparten {n} canciones con posición conocida; {missing} no se encontraron.',
  'This is how {n} songs with a known rank are distributed.':
    'Así se reparten {n} canciones con posición conocida.',
  'All stars are set again from the stored ranks with the new levels. Stars given by hand stay, unless you allow overwriting below.':
    'Todas las estrellas se vuelven a poner a partir de las posiciones guardadas con los nuevos niveles. Las estrellas puestas a mano se quedan, salvo que permitas sobrescribirlas abajo.',
  'Rating new songs':
    'Valorar canciones nuevas',
  'The number of ListenBrainz listeners decides the stars. Only works for files with a MusicBrainz ID, as Lidarr and Picard write them. Stars given so far stay.':
    'El número de oyentes en ListenBrainz decide las estrellas. Solo funciona con archivos que tienen un ID de MusicBrainz, como los que escriben Lidarr y Picard. Las estrellas ya puestas se quedan.',
  'Checks up to {n} songs rated by ListenBrainz again every night in the time window of the night analysis – always the ones unchecked the longest, so the stars stay up to date.':
    'Cada noche, en la franja del análisis nocturno, vuelve a comprobar hasta {n} canciones valoradas por ListenBrainz – siempre las que llevan más tiempo sin comprobar, así las estrellas se mantienen al día.',
  'ListenBrainz is turned off':
    'ListenBrainz está desactivado',
  'ListenBrainz knows {lb}':
    'ListenBrainz conoce {lb}',
  'At night Tuttiphon works through everything still open with no time limit – first the measurement, then the AI. Ends at the latest at the end of the time window and before the daily refresh. New music arriving during this time is processed afterwards. The nightly refresh of the stars and the weekly cover search also run in this window.':
    'De noche, Tuttiphon procesa todo lo pendiente sin límite de tiempo – primero la medición, luego la IA. Termina como muy tarde al final de la franja y antes de la actualización diaria. La música nueva que llegue en ese tiempo se procesa después. En esta franja también se ejecutan la actualización nocturna de las estrellas y la búsqueda semanal de portadas.',
  'At night Tuttiphon works through whatever is still open, without a time limit. On a NAS the first pass of a large library takes several nights – after that only new songs are left. The nightly refresh of the stars and the weekly cover search also run in this window.':
    'De noche, Tuttiphon procesa lo pendiente sin límite de tiempo. En un NAS, la primera pasada de una biblioteca grande lleva varias noches – después solo quedan las canciones nuevas. En esta franja también se ejecutan la actualización nocturna de las estrellas y la búsqueda semanal de portadas.',
  'For bands without a music world, Tuttiphon works out where they fit – from similar bands on ListenBrainz, tags, genres, the music styles of the AI sound analysis and the scene catalog. With match rate and reasoning.':
    'Para las bandas sin mundo musical, Tuttiphon calcula dónde encajan – a partir de bandas parecidas en ListenBrainz, etiquetas, géneros, los estilos musicales del análisis de sonido con IA y el catálogo de escenas. Con porcentaje de coincidencia y justificación.',
  'Then there are no personal statistics and no stars of your own until you enter it again. You can still sign in.':
    'Entonces no habrá estadísticas personales ni estrellas propias hasta que la vuelvas a introducir. Podrás seguir iniciando sesión.',
  'For Tuttiphon to show your statistics and set stars in your account, it needs your Navidrome password once – the same as in your music app. It stays on your NAS.':
    'Para que Tuttiphon muestre tus estadísticas y ponga estrellas en tu cuenta, necesita una vez tu contraseña de Navidrome – la misma que en tu app de música. Se queda en tu NAS.',
  'No sound vectors yet – the AI sound analysis of the Docker image adds them night by night. Until then the plugin answers with similar bands from ListenBrainz and Last.fm and with the genres.':
    'Aún no hay vectores de sonido – el análisis de sonido con IA de la imagen Docker los añade noche a noche. Mientras tanto, el plugin responde con bandas parecidas de ListenBrainz y Last.fm y con los géneros.',
  'Sees and changes everything: all playlists, music worlds, vibes, people and all settings – including stars, lyrics and conversion.':
    'Lo ve y lo cambia todo: todas las playlists, mundos musicales, ambientes, personas y todos los ajustes – incluidas estrellas, letras y conversión.',
  'If you like, Tuttiphon regularly checks whether new music has landed in the music folder, e.g. from Lidarr, and processes it right away: convert, search lyrics, scan Navidrome, set stars.':
    'Si quieres, Tuttiphon comprueba con regularidad si ha llegado música nueva a la carpeta de música, p. ej. de Lidarr, y la procesa enseguida: convertir, buscar letras, escanear Navidrome, poner estrellas.',
  'Once a day, at the time of the daily refresh, Tuttiphon backs up everything that cannot be restored on its own: settings, people, music worlds and playlists, credentials, song ranks, sound analysis, listening history for the recap and the saved original playlists. Not images and logs.':
    'Una vez al día, a la hora de la actualización diaria, Tuttiphon hace una copia de seguridad de todo lo que no se puede recuperar por sí solo: ajustes, personas, mundos musicales y playlists, datos de acceso, posiciones de las canciones, análisis de sonido, historial de escucha para el resumen y las playlists originales guardadas. No incluye imágenes ni registros.',
  'For albums without any picture, Tuttiphon fetches a cover – from the Cover Art Archive via the MusicBrainz ID – and places it as cover.jpg next to the music. Existing pictures stay, and new albums get two days so Lidarr can place its own.':
    'Para los álbumes sin ninguna imagen, Tuttiphon busca una portada – en el Cover Art Archive mediante el ID de MusicBrainz – y la guarda como cover.jpg junto a la música. Las imágenes existentes se quedan, y los álbumes nuevos tienen dos días para que Lidarr ponga la suya.',
  'Goes through the most important settings once more: connection, conversion, lyrics, understanding music, stars and what runs by itself. Apart from the connection, nothing changes until you tap “Finish”.':
    'Repasa de nuevo los ajustes más importantes: conexión, conversión, letras, entender la música, estrellas y lo que funciona automáticamente. Aparte de la conexión, nada cambia hasta que toques «Finalizar».',
  'ListenBrainz knows how many people listen to a song. Tuttiphon turns that into stars in Navidrome: apps like Symfonium then sort the top tracks of every band correctly, and the “Only the hits” playlists know which songs are the hits. No ListenBrainz account needed.':
    'ListenBrainz sabe cuántas personas escuchan una canción. Tuttiphon lo convierte en estrellas en Navidrome: así, apps como Symfonium ordenan bien las canciones top de cada banda, y las playlists «Solo los éxitos» saben qué canciones son los éxitos. No necesitas cuenta de ListenBrainz.',
  'Stars someone gave by hand stay – only the other songs are rated.':
    'Las estrellas puestas a mano se quedan – solo se valoran las demás canciones.',
  'The rating replaces stars given by hand too.':
    'La valoración también sustituye las estrellas puestas a mano.',
  '“Playlists” rebuilds the mixes that are due and switches seasons. “Everything” also runs the steps of “Update everything” – conversion, lyrics, covers, understanding music and stars, as far as they are on.':
    '«Playlists» rehace los mixes pendientes y cambia de temporada. «Todo» ejecuta además los pasos de «Actualizar todo» – conversión, letras, portadas, entender la música y estrellas, si están activados.',
  'With ListenBrainz, Tuttiphon shows bands here that resemble your favorites but are not in the library yet.':
    'Con ListenBrainz, Tuttiphon muestra aquí bandas que se parecen a tus favoritas pero que aún no están en la biblioteca.',
  'Tags and similar bands for this band come with the next run of “Understand music” – from ListenBrainz (Settings → Intelligence).':
    'Las etiquetas y las bandas parecidas de esta banda llegan con la próxima ejecución de «Entender la música» – desde ListenBrainz (Ajustes → Inteligencia).',
  'Get stars: Home → Update everything':
    'Obtener estrellas: Inicio → Actualizar todo',
  '<b>“Update everything”</b> runs all steps in order – convert, lyrics, covers, sound analysis, playlists, scan, stars. Which steps take part you set under <a class="link" href="#/einstellungen/ablaeufe">Settings → Automation</a>; the log is under <a class="link" href="#/verlauf">History</a>.':
    '<b>«Actualizar todo»</b> ejecuta todos los pasos en orden – conversión, letras, portadas, análisis de sonido, playlists, escaneo, estrellas. Qué pasos participan lo defines en <a class="link" href="#/einstellungen/ablaeufe">Ajustes → Automatización</a>; el registro está en <a class="link" href="#/verlauf">Historial</a>.',
  'For “Only the hits” and the order of top songs in apps like Symfonium, Tuttiphon gives stars by popularity on ListenBrainz – day to day only for new songs.':
    'Para «Solo los éxitos» y el orden de las canciones top en apps como Symfonium, Tuttiphon pone estrellas según la popularidad en ListenBrainz – en el día a día, solo para canciones nuevas.',
  'Under <a class="link" href="#/einstellungen/deezer">Settings → Stars</a> you set how many stars each popularity rank gets – the chart shows the distribution right away.':
    'En <a class="link" href="#/einstellungen/deezer">Ajustes → Estrellas</a> defines cuántas estrellas recibe cada posición de popularidad – el gráfico muestra el reparto al instante.',
  'The analysis works through what is open at night. The AI’s first pass takes several nights on a NAS; after that only new songs are added. Similar bands and tags come from ListenBrainz, free and without a key. Details are in the <a class="link" href="https://github.com/seluce/tuttiphon/blob/main/docs/06-intelligence.md" target="_blank" rel="noopener">handbook</a>.':
    'De noche, el análisis procesa lo pendiente. En un NAS, la primera pasada de la IA lleva varias noches; después solo se añaden las canciones nuevas. Las bandas parecidas y las etiquetas vienen de ListenBrainz, gratis y sin clave. Los detalles están en el <a class="link" href="https://github.com/seluce/tuttiphon/blob/main/docs/06-intelligence.md" target="_blank" rel="noopener">manual</a>.',
  'If you like, Tuttiphon watches the music folder (<a class="link" href="#/einstellungen/ablaeufe">Settings → Automation → Folder watch</a>). New music – e.g. from Lidarr – is then processed on its own: converted, lyrics, scan, sound, stars.':
    'Si quieres, Tuttiphon vigila la carpeta de música (<a class="link" href="#/einstellungen/ablaeufe">Ajustes → Automatización → Vigilancia de carpetas</a>). La música nueva – p. ej. de Lidarr – se procesa entonces automáticamente: conversión, letras, escaneo, sonido, estrellas.',
  '<b>Missing covers:</b> for albums without any picture, Tuttiphon fetches one (Cover Art Archive) and saves it as cover.jpg next to the music. Existing pictures stay untouched.':
    '<b>Portadas que faltan:</b> para los álbumes sin ninguna imagen, Tuttiphon busca una (Cover Art Archive) y la guarda como cover.jpg junto a la música. Las imágenes existentes no se tocan.',
  'Every day Tuttiphon backs up everything that cannot be restored on its own – settings, playlists, credentials, song ranks, sound analysis and the listening history – as a ZIP file. Under <a class="link" href="#/einstellungen/sicherung">Settings → Backup</a> you back up right away, download backups and set how many are kept.':
    'Cada día, Tuttiphon hace una copia de seguridad de todo lo que no se puede recuperar por sí solo – ajustes, playlists, datos de acceso, posiciones de las canciones, análisis de sonido y el historial de escucha – como archivo ZIP. En <a class="link" href="#/einstellungen/sicherung">Ajustes → Copia de seguridad</a> haces una copia al instante, descargas copias y defines cuántas se conservan.',
  'You say <b>who</b> should play and <b>what</b> kind of mood – from that, Tuttiphon builds playlists that keep themselves up to date: new albums are included automatically, stars by popularity pick out the hits, and what you listen to in your music apps makes the suggestions personal.':
    'Tú dices <b>quién</b> debe sonar y <b>qué</b> estado de ánimo – con eso, Tuttiphon crea playlists que se mantienen al día por sí solas: los álbumes nuevos entran automáticamente, las estrellas según la popularidad destacan los éxitos y lo que escucháis en vuestras apps de música hace que las sugerencias sean personales.',
  'Does Tuttiphon overwrite my own stars?':
    '¿Tuttiphon sobrescribe mis propias estrellas?',
  'No. Tuttiphon recognizes stars you changed yourselves and leaves them alone – it only fills gaps and updates stars it set itself.':
    'No. Tuttiphon reconoce las estrellas que cambiaste tú y no las toca – solo rellena huecos y actualiza las estrellas que puso él mismo.',
  'Popularity of a song, from 0 to about 1 million; it is turned into stars.':
    'Popularidad de una canción, de 0 a cerca de 1 millón; se convierte en estrellas.',
  'Everything can be adjusted: home page, Navidrome server, users & rights, stars, lyrics, Opus conversion and what “Update everything” does.':
    'Todo se puede ajustar: página de inicio, servidor de Navidrome, usuarios y permisos, estrellas, letras, conversión a Opus y lo que hace «Actualizar todo».',
}
