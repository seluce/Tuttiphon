// Song sheet: info, listening in, lyrics, “More like this” (kept as a mix from this song on request) and the playlists
// the song appears in.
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

/** Keep “More like this” as a mix from this song: songs that sound like it, new every week – or open the existing one.
 *  For your own person (administrators without one: the family's); without a person of your own, the welcome comes
 *  first – for administrators when there is no person at all: adding one. song: { id, title, artist } */
export function startLike(song, person = defaultOwner()?.id) {
  const have = S.config.playlists.find((p) => p.person === person && p.examples?.like?.length === 1 && p.examples.like[0].id === song.id
    && !p.examples.unlike?.length && (p.welt || '*') === '*' && (p.stil || '*') === '*' && (p.status || 'aktiv') !== 'papierkorb')
  closeSheet()
  if (!person) { go(isAdmin() ? '#/person/neu' : '#/willkommen'); return }   // i18n-ignore: routes
  if (have) { go(`#/playlist/${encodeURIComponent(have.id)}`); return }
  snapshot()
  const id = uid(`like-${song.title}`)
  S.config.playlists.push({ id, person, welt: '*', stil: '*', type: 'mix', examples: { like: [{ id: song.id, title: song.title, artist: song.artist }] },
    mix: { size: 50, perArtist: 3, every: 'week' }, status: 'aktiv', created: today(), source: 'song' })
  changed()
  toast(t('Mix created – songs that sound like “{title}”, new every week', { title: song.title }), { undo: true })
  go(`#/playlist/${encodeURIComponent(id)}`)
}
