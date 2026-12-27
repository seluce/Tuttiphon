// Same keys as ../de/without-deezer.js
export default {
  'Stars':
    'Estrelas',
  'Set stars':
    'Atribuir estrelas',
  'Star rating':
    'Classificação por estrelas',
  'Stars & library':
    'Estrelas e biblioteca',
  'Popularity rank':
    'Posição de popularidade',
  'Stars: {found} songs found, {n} set':
    'Estrelas: {found} músicas encontradas, {n} atribuídas',
  'look up new songs and set stars':
    'procurar músicas novas e atribuir estrelas',
  'Looking up songs':
    'A procurar músicas',
  'Almost every song has a popularity rank from 0 to about 1 million – the higher, the more popular. Tuttiphon turns this into stars – and “Only the hits” takes the songs with the most stars.':
    'Quase cada música tem uma posição de popularidade de 0 a cerca de 1 milhão – quanto mais alta, mais popular. O Tuttiphon transforma-a em estrelas – e «Só os êxitos» usa as músicas com mais estrelas.',
  'This is how {n} songs with a known rank are distributed; {missing} were not found.':
    'É assim que se distribuem {n} músicas com posição conhecida; {missing} não foram encontradas.',
  'This is how {n} songs with a known rank are distributed.':
    'É assim que se distribuem {n} músicas com posição conhecida.',
  'All stars are set again from the stored ranks with the new levels. Stars given by hand stay, unless you allow overwriting below.':
    'Todas as estrelas são atribuídas de novo a partir das posições guardadas, com os novos níveis. As estrelas dadas à mão ficam, a não ser que permita substituí-las abaixo.',
  'Rating new songs':
    'Classificar músicas novas',
  'The number of ListenBrainz listeners decides the stars. Only works for files with a MusicBrainz ID, as Lidarr and Picard write them. Stars given so far stay.':
    'O número de ouvintes no ListenBrainz decide as estrelas. Só funciona com ficheiros que têm um ID do MusicBrainz, como os que o Lidarr e o Picard escrevem. As estrelas já atribuídas ficam.',
  'Checks up to {n} songs rated by ListenBrainz again every night in the time window of the night analysis – always the ones unchecked the longest, so the stars stay up to date.':
    'Verifica de novo até {n} músicas classificadas pelo ListenBrainz todas as noites, no intervalo da análise noturna – sempre as que estão há mais tempo por verificar, assim as estrelas mantêm-se atualizadas.',
  'ListenBrainz is turned off':
    'O ListenBrainz está desligado',
  'ListenBrainz knows {lb}':
    'O ListenBrainz conhece {lb}',
  'At night Tuttiphon works through everything still open with no time limit – first the measurement, then the AI. Ends at the latest at the end of the time window and before the daily refresh. New music arriving during this time is processed afterwards. The nightly refresh of the stars and the weekly cover search also run in this window.':
    'À noite, o Tuttiphon trata de tudo o que ainda está pendente, sem limite de tempo – primeiro a medição, depois a IA. Termina, o mais tardar, no fim do intervalo e antes da atualização diária. A música nova que chegar entretanto é processada depois. A atualização noturna das estrelas e a procura semanal de capas também correm neste intervalo.',
  'At night Tuttiphon works through whatever is still open, without a time limit. On a NAS the first pass of a large library takes several nights – after that only new songs are left. The nightly refresh of the stars and the weekly cover search also run in this window.':
    'À noite, o Tuttiphon trata de tudo o que ainda está pendente, sem limite de tempo. Num NAS, a primeira passagem de uma biblioteca grande demora várias noites – depois só restam as músicas novas. A atualização noturna das estrelas e a procura semanal de capas também correm neste intervalo.',
  'For bands without a music world, Tuttiphon works out where they fit – from similar bands on ListenBrainz, tags, genres, the music styles of the AI sound analysis and the scene catalog. With match rate and reasoning.':
    'Para bandas sem mundo musical, o Tuttiphon descobre onde encaixam – a partir de bandas semelhantes no ListenBrainz, etiquetas, géneros, estilos musicais da análise de som com IA e do catálogo de cenas. Com taxa de correspondência e justificação.',
  'Then there are no personal statistics and no stars of your own until you enter it again. You can still sign in.':
    'Deixa de haver estatísticas pessoais e estrelas próprias até a voltar a introduzir. Continua a poder iniciar sessão.',
  'For Tuttiphon to show your statistics and set stars in your account, it needs your Navidrome password once – the same as in your music app. It stays on your NAS.':
    'Para o Tuttiphon mostrar as suas estatísticas e atribuir estrelas na sua conta, precisa uma vez da sua palavra-passe do Navidrome – a mesma da sua app de música. Fica no seu NAS.',
  'No sound vectors yet – the AI sound analysis of the Docker image adds them night by night. Until then the plugin answers with similar bands from ListenBrainz and Last.fm and with the genres.':
    'Ainda sem vetores de som – a análise de som com IA da imagem Docker acrescenta-os noite após noite. Até lá, o plugin responde com bandas semelhantes do ListenBrainz e do Last.fm e com os géneros.',
  'Sees and changes everything: all playlists, music worlds, vibes, people and all settings – including stars, lyrics and conversion.':
    'Vê e altera tudo: todas as playlists, mundos musicais, ambientes, pessoas e todas as definições – incluindo estrelas, letras e conversão.',
  'If you like, Tuttiphon regularly checks whether new music has landed in the music folder, e.g. from Lidarr, and processes it right away: convert, search lyrics, scan Navidrome, set stars.':
    'Se quiser, o Tuttiphon verifica regularmente se chegou música nova à pasta de música, p. ex. do Lidarr, e processa-a de imediato: converter, procurar letras, iniciar a leitura do Navidrome, atribuir estrelas.',
  'Once a day, at the time of the daily refresh, Tuttiphon backs up everything that cannot be restored on its own: settings, people, music worlds and playlists, credentials, song ranks, sound analysis, listening history for the recap and the saved original playlists. Not images and logs.':
    'Uma vez por dia, à hora da atualização diária, o Tuttiphon faz uma cópia de segurança de tudo o que não se pode restaurar sozinho: definições, pessoas, mundos musicais e playlists, credenciais, posições das músicas, análise de som, histórico de audição para o resumo e as playlists originais guardadas. Sem imagens nem registos.',
  'For albums without any picture, Tuttiphon fetches a cover – from the Cover Art Archive via the MusicBrainz ID – and places it as cover.jpg next to the music. Existing pictures stay, and new albums get two days so Lidarr can place its own.':
    'Para álbuns sem imagem, o Tuttiphon vai buscar uma capa – ao Cover Art Archive através do ID do MusicBrainz – e coloca-a como cover.jpg ao lado da música. As imagens existentes ficam, e os álbuns novos têm dois dias para que o Lidarr coloque a sua.',
  'Goes through the most important settings once more: connection, conversion, lyrics, understanding music, stars and what runs by itself. Apart from the connection, nothing changes until you tap “Finish”.':
    'Percorre de novo as definições mais importantes: ligação, conversão, letras, compreender a música, estrelas e o que corre sozinho. Além da ligação, nada muda até tocar em «Concluir».',
  'ListenBrainz knows how many people listen to a song. Tuttiphon turns that into stars in Navidrome: apps like Symfonium then sort the top tracks of every band correctly, and the “Only the hits” playlists know which songs are the hits. No ListenBrainz account needed.':
    'O ListenBrainz sabe quantas pessoas ouvem uma música. O Tuttiphon transforma isso em estrelas no Navidrome: apps como o Symfonium ordenam então corretamente as melhores faixas de cada banda, e as playlists «Só os êxitos» sabem quais são os êxitos. Não é preciso conta ListenBrainz.',
  'Stars someone gave by hand stay – only the other songs are rated.':
    'As estrelas dadas à mão ficam – só as outras músicas são classificadas.',
  'The rating replaces stars given by hand too.':
    'A classificação substitui também as estrelas dadas à mão.',
  '“Playlists” rebuilds the mixes that are due and switches seasons. “Everything” also runs the steps of “Update everything” – conversion, lyrics, covers, understanding music and stars, as far as they are on.':
    '«Playlists» reconstrói os mixes pendentes e muda as épocas. «Tudo» corre também os passos de «Atualizar tudo» – conversão, letras, capas, compreender a música e estrelas, desde que estejam ativos.',
  'With ListenBrainz, Tuttiphon shows bands here that resemble your favorites but are not in the library yet.':
    'Com o ListenBrainz, o Tuttiphon mostra aqui bandas parecidas com as suas favoritas que ainda não estão na biblioteca.',
  'Tags and similar bands for this band come with the next run of “Understand music” – from ListenBrainz (Settings → Intelligence).':
    'As etiquetas e as bandas semelhantes desta banda chegam com a próxima execução de «Compreender a música» – do ListenBrainz (Definições → Inteligência).',
  'Get stars: Home → Update everything':
    'Obter estrelas: Início → Atualizar tudo',
  '<b>“Update everything”</b> runs all steps in order – convert, lyrics, covers, sound analysis, playlists, scan, stars. Which steps take part you set under <a class="link" href="#/einstellungen/ablaeufe">Settings → Automation</a>; the log is under <a class="link" href="#/verlauf">History</a>.':
    '<b>«Atualizar tudo»</b> executa todos os passos por ordem – converter, letras, capas, análise de som, playlists, leitura, estrelas. Os passos incluídos definem-se em <a class="link" href="#/einstellungen/ablaeufe">Definições → Automação</a>; o registo está em <a class="link" href="#/verlauf">Histórico</a>.',
  'For “Only the hits” and the order of top songs in apps like Symfonium, Tuttiphon gives stars by popularity on ListenBrainz – day to day only for new songs.':
    'Para «Só os êxitos» e a ordem das melhores músicas em apps como o Symfonium, o Tuttiphon atribui estrelas segundo a popularidade no ListenBrainz – no dia a dia, só para músicas novas.',
  'Under <a class="link" href="#/einstellungen/deezer">Settings → Stars</a> you set how many stars each popularity rank gets – the chart shows the distribution right away.':
    'Em <a class="link" href="#/einstellungen/deezer">Definições → Estrelas</a> define quantas estrelas recebe cada posição de popularidade – o gráfico mostra logo a distribuição.',
  'The analysis works through what is open at night. The AI’s first pass takes several nights on a NAS; after that only new songs are added. Similar bands and tags come from ListenBrainz, free and without a key. Details are in the <a class="link" href="https://github.com/seluce/tuttiphon/blob/main/docs/06-intelligence.md" target="_blank" rel="noopener">handbook</a>.':
    'À noite, a análise trata do que ainda está pendente. Num NAS, a primeira passagem da IA demora várias noites; depois só se juntam as músicas novas. As bandas semelhantes e as etiquetas vêm do ListenBrainz, de graça e sem chave. Os pormenores estão no <a class="link" href="https://github.com/seluce/tuttiphon/blob/main/docs/06-intelligence.md" target="_blank" rel="noopener">manual</a>.',
  'If you like, Tuttiphon watches the music folder (<a class="link" href="#/einstellungen/ablaeufe">Settings → Automation → Folder watch</a>). New music – e.g. from Lidarr – is then processed on its own: converted, lyrics, scan, sound, stars.':
    'Se quiser, o Tuttiphon vigia a pasta de música (<a class="link" href="#/einstellungen/ablaeufe">Definições → Automação → Vigilância de pastas</a>). A música nova – p. ex. do Lidarr – é então processada sozinha: conversão, letras, leitura, som, estrelas.',
  '<b>Missing covers:</b> for albums without any picture, Tuttiphon fetches one (Cover Art Archive) and saves it as cover.jpg next to the music. Existing pictures stay untouched.':
    '<b>Capas em falta:</b> para álbuns sem imagem, o Tuttiphon vai buscar uma (Cover Art Archive) e guarda-a como cover.jpg ao lado da música. As imagens existentes ficam intactas.',
  'Every day Tuttiphon backs up everything that cannot be restored on its own – settings, playlists, credentials, song ranks, sound analysis and the listening history – as a ZIP file. Under <a class="link" href="#/einstellungen/sicherung">Settings → Backup</a> you back up right away, download backups and set how many are kept.':
    'Todos os dias, o Tuttiphon faz uma cópia de segurança de tudo o que não se pode restaurar sozinho – definições, playlists, credenciais, posições das músicas, análise de som e histórico de audição – como ficheiro ZIP. Em <a class="link" href="#/einstellungen/sicherung">Definições → Cópia de segurança</a> pode fazer já uma cópia, transferir cópias e definir quantas são mantidas.',
  'You say <b>who</b> should play and <b>what</b> kind of mood – from that, Tuttiphon builds playlists that keep themselves up to date: new albums are included automatically, stars by popularity pick out the hits, and what you listen to in your music apps makes the suggestions personal.':
    'Diz <b>quem</b> deve tocar e <b>que</b> estado de espírito procura – a partir daí, o Tuttiphon cria playlists que se mantêm atualizadas sozinhas: os álbuns novos entram automaticamente, as estrelas segundo a popularidade escolhem os êxitos e o que ouvem nas vossas apps de música torna as sugestões pessoais.',
  'Does Tuttiphon overwrite my own stars?':
    'O Tuttiphon substitui as minhas próprias estrelas?',
  'No. Tuttiphon recognizes stars you changed yourselves and leaves them alone – it only fills gaps and updates stars it set itself.':
    'Não. O Tuttiphon reconhece as estrelas alteradas à mão e não lhes toca – só preenche lacunas e atualiza as estrelas que ele próprio atribuiu.',
  'Popularity of a song, from 0 to about 1 million; it is turned into stars.':
    'Popularidade de uma música, de 0 a cerca de 1 milhão; é transformada em estrelas.',
  'Everything can be adjusted: home page, Navidrome server, users & rights, stars, lyrics, Opus conversion and what “Update everything” does.':
    'Tudo pode ser ajustado: página inicial, servidor Navidrome, utilizadores e permissões, estrelas, letras, conversão para Opus e o que faz «Atualizar tudo».',
}
