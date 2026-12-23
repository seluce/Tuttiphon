// The player (frontend/src/lib/player.svelte.js) with a stand-in for the browser's audio element. node --test tests/js
import { test } from 'node:test'
import assert from 'node:assert/strict'
import './page.js'

/** Audio element: a new source starts at 0 and knows nothing until ready() – fail() instead: no connection. */
class Sound extends EventTarget {
  constructor() { super(); Object.assign(this, { url: '', paused: true, readyState: 0, at: 0, duration: NaN, loads: 0 }); Sound.last = this }
  get src() { return this.url }
  set src(url) { Object.assign(this, { url, paused: true, readyState: 0, at: 0, loads: this.loads + 1 }); this.say('timeupdate') }
  get currentTime() { return this.at }
  set currentTime(s) { if (this.readyState) { this.at = s; this.say('timeupdate') } }
  say(what) { this.dispatchEvent(new Event(what)) }
  getAttribute() { return this.url || null }
  removeAttribute() { this.url = '' }
  canPlayType() { return 'probably' }
  load() {}
  async play() { this.paused = false; this.say('play') }
  pause() { this.paused = true; this.say('pause') }
  ready() { Object.assign(this, { readyState: 4, duration: 200 }); this.say('durationchange'); this.say('loadedmetadata'); this.say('playing') }
  fail() { this.say('error') }
}
Object.assign(globalThis, { window: globalThis, Audio: Sound })
const keys = {}   // of the lock screen
Object.defineProperty(globalThis, 'navigator', { value: { mediaSession: { setActionHandler: (name, fn) => { keys[name] = fn } } }, configurable: true })
const P = await import('../../frontend/src/lib/player.svelte.js')
const { player } = P

const song = (n) => ({ id: `s${n}`, title: `Song ${n}`, artist: 'Band', duration: 200 })
const list = [song(1), song(2), song(3)]
const fresh = () => { P.stop(); return Sound.last }

test('“Play” of a list whose first song is playing already: it goes on, the others follow', () => {
  const audio = fresh()
  P.playTrack(song(1))
  audio.ready()
  P.seek(30)
  const { loads } = audio
  P.continueWith(list[0], list, 'List')
  assert.equal(player.playing, true)
  assert.equal(audio.loads, loads)   // not from the beginning
  assert.deepEqual([player.queue.map((x) => x.id), player.i, player.from, player.time], [['s1', 's2', 's3'], 0, 'List', 30])
  P.toggle()
  P.continueWith(list[0], list, 'List')   // paused: it goes on
  assert.equal(player.playing, true)
  P.continueWith(undefined, [], 'Nothing')
  assert.equal(player.from, 'List')
})

test('a tap on the row of the playing song pauses it', () => {
  const audio = fresh()
  P.playList(list, 1)
  audio.ready()
  P.playList(list, 1)
  assert.equal(player.playing, false)
})

test('after a lost connection a song goes on where it stopped', () => {
  for (const again of [P.toggle, () => keys.play()]) {
    const audio = fresh()
    P.playList(list, 0)
    audio.ready()
    audio.currentTime = 95
    audio.fail()
    assert.deepEqual([player.error, player.playing, player.time], [true, false, 95])
    again()
    assert.equal(player.error, false)
    audio.ready()
    assert.deepEqual([player.time, audio.currentTime, player.playing], [95, 95, true])
  }
})

test('the position of a song that never loaded does not move on to the next one', () => {
  const audio = fresh()
  P.playAt(song(2), 40)
  audio.fail()
  P.playList(list, 2)
  audio.ready()
  assert.deepEqual([P.current().id, audio.currentTime], ['s3', 0])
})

test('a song that never loaded begins at its position with the next try', () => {
  const audio = fresh()
  P.playAt(song(2), 40)
  audio.fail()
  P.toggle()
  audio.ready()
  assert.equal(audio.currentTime, 40)
})

test('another position while a song is loading or after it failed', () => {
  const audio = fresh()
  P.playAt(song(2), 40)
  P.playAt(song(2), 70)   // another line of the lyrics
  audio.ready()
  assert.equal(audio.currentTime, 70)
  audio.fail()
  P.seek(20)
  assert.equal(player.time, 20)
  P.toggle()
  audio.ready()
  assert.equal(audio.currentTime, 20)
  audio.fail()
  P.prev()   // the first of its list: from the beginning
  P.toggle()
  audio.ready()
  assert.equal(audio.currentTime, 0)
})
