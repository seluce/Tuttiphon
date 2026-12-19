// Song sheet: info, listening in, lyrics, “More like this” (kept as a mix from this song on request) and the playlists
// the song appears in. keepExamples(): a mix from example songs – from the song sheet and from the sound map.
import { S, defaultOwner, isAdmin, snapshot, changed } from './state.svelte.js'
import { openSheet, closeSheet, toast } from './overlay.svelte.js'
import { go } from './router.svelte.js'
import { uid, today } from './format.js'
import { t } from './i18n.svelte.js'
import SongSheet from '../components/sheets/SongSheet.svelte'

/** Open the song sheet. track: row from a song list ({ id, title, artist, cover … }) – shown right away,
 *  the rest comes from /api/song. */
export function openSong(track) {
  if (!track?.id) return
  openSheet({ title: track.title || 'Song', component: SongSheet, props: { track } })
}

const sameSongs = (a, b) => a.length === b.length && a.every((x) => b.some((y) => y.id === x.id))

/** Keep songs as a mix from examples: the songs that sound like them, new every week – or open the same mix if it
 *  exists. For your own person (administrators without one: the family's); without a person of your own, the welcome
 *  comes first – for administrators when there is no person at all: adding one. like: [{ id, title, artist }],
 *  area: the biggest bands of the part of the sound map it comes from (they name it), source: where it was made
 *  (stored), message: the toast. */
export function keepExamples(like, { person = defaultOwner()?.id, area = null, source, message }) {
  const have = S.config.playlists.find((p) => p.person === person && sameSongs(p.examples?.like || [], like)
    && !p.examples.unlike?.length && (p.welt || '*') === '*' && (p.stil || '*') === '*' && (p.status || 'aktiv') !== 'papierkorb')
  closeSheet()
  if (!person) { go(isAdmin() ? '#/person/neu' : '#/willkommen'); return }   // i18n-ignore: routes
  if (have) { go(`#/playlist/${encodeURIComponent(have.id)}`); return }
  snapshot()
  const id = uid(`like-${like[0].title}`)
  S.config.playlists.push({ id, person, welt: '*', stil: '*', type: 'mix',
    examples: { like: like.map((x) => ({ id: x.id, title: x.title, artist: x.artist })), ...(area?.length ? { area } : {}) },
    mix: { size: 50, perArtist: 3, every: 'week' }, status: 'aktiv', created: today(), source })
  changed()
  toast(message, { undo: true })
  go(`#/playlist/${encodeURIComponent(id)}`)
}

/** Keep “More like this” as a mix from this song: songs that sound like it, new every week – or open the existing one.
 *  song: { id, title, artist } */
export function startLike(song, person = defaultOwner()?.id) {
  keepExamples([song], { person, source: 'song',
    message: t('Mix created – songs that sound like “{title}”, new every week', { title: song.title }) })
}
