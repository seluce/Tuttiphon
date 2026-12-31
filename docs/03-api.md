# 03 – API (HTTP)

This chapter describes all HTTP endpoints of the Tuttiphon server (`app/web.py`, class `Handler`): who may call them,
which parameters they expect and what they return. The interface uses this API exclusively.
How sign-in, roles and the filters for users work in detail is described in
[07 – Security](07-security.md); the formats of the stored files are in [02 – Data model](02-data-model.md).

## General rules

### Server and methods

- `ThreadingHTTPServer` from the standard library, each request in its own thread. There is no access log
  (`log_message()` is empty); only sign-ins and unexpected errors (`500`) go into the server log, see
  [08 – Server log](08-operations.md#server-log). Hanging connections are closed after 30 s
  (`Handler.timeout`). Answers go out in pieces of 64 KB (`CHUNK`) and the limit applies to each: a slow download gets
  everything, only a client that stands still is dropped.
- `GET`, `POST` and `PUT` are supported, `HEAD` like `GET` without the content (e.g. for uptime checks). Other methods
  (`OPTIONS`, `DELETE` …) are answered by `http.server` itself with `501` and an HTML error page – so there are no CORS
  preflight requests either.
- Every answer carries `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
  `Content-Security-Policy: frame-ancestors 'none'` and `Referrer-Policy: same-origin`; `Server: Tuttiphon` without
  the Python version ([07](07-security.md#further-safeguards)).
- JSON bodies: `NaN`, `Infinity` and numbers beyond the float range (`1e999`) are refused with `400 "invalid request"`.
- Routes live in three tables of the `Handler` class: `GET_ROUTES`, `POST_ROUTES`, `PUT_ROUTES`. In addition there are
  special paths that `_handle()` intercepts first: `/api/login`, `/api/setup`, `/api/logout`, `/img/…`, `/live/…`,
  `/cover`, `/api/admin-password`, `/api/cover/upload` and the static files.
- Query parameters become a simple dictionary (`parse_qsl`); with duplicate names the last one wins, all values
  are strings.

### Requests with a body (POST/PUT)

| Rule | Value |
|---|---|
| Required header | `X-Tuttiphon: 1` – otherwise `403 {"error": "forbidden"}`. This includes `POST /api/login` and `POST /api/setup`; the only exception is `POST /api/logout`. |
| Language | `X-Lang: en`, `de`, `fr`, `nl`, `es`, `it`, `pt` or `pl` (the interface sends it with every request): error messages and texts in the response come in this language, otherwise in the server's language (`settings.language`). Cached responses (`_memoized`) are kept per language. |
| Body | a JSON **object** in UTF-8; an empty body counts as `{}`. The `Content-Type` is not evaluated. |
| Size | at most 2,000,000 bytes (`MAX_BODY`), 10 MiB for a cover upload. Above that: `413`, and the connection is closed. |
| invalid | not JSON, not an object or a broken `Content-Length` → `400 {"error": "invalid request"}` or `"invalid length"` |

`GET` requests don't need the header. They don't change the configuration; some do fill caches or
state files, though (e.g. `/api/rueckblick` records the current play counts, `/img/…` stores images in the image cache, `/api/status` and `/api/inbox` create the shared folder
`.tuttiphon/` if needed, a changed account list from Navidrome ends up in `state/navidrome_users.json`).

### Responses

- JSON responses: `Content-Type: application/json; charset=utf-8`, `Cache-Control: no-store`, non-ASCII characters
  unescaped (`ensure_ascii=False`).
- Compression (`Handler._send()`): text answers from 1 KB on (`text/…`, JSON, JavaScript, web manifest, SVG) go out
  with `Content-Encoding: gzip` when the request's `Accept-Encoding` allows gzip (`gzip;q=0` doesn't), and always carry
  `Vary: Accept-Encoding`. JSON is compressed per answer (level 6), files of the build folder once per version
  (`_packed()`, level 9). Smaller answers, images, ZIP files, downloads of the plugin and the audio of `/api/stream`
  stay as they are. `Content-Length` is the length that is sent, also for `HEAD`.
- Some endpoints report errors **with status 200** in the body (the interface shows them as a result):
  `/api/env/test` and `/api/lastfm/test` (`{"ok": false, "error": …}`), `/api/opus/info` (key `error`) and
  `/api/status` (`navidrome.ok = false`).
- `_memoized()` caches expensive results: the keys are name, modification time of `config.json`, load time of the
  library, date and optional extra values. This way `/api/playlists` shows Navidrome data at most 20 s old. What gets
  cached is always the admin view; filtering happens afterwards (see [07](07-security.md#what-the-server-filters-for-users)).

### Errors

All errors from routes come as `{"error": "<text>"}` – with a `code` next to it where a page reacts to the error (only
[Statistics](#statistics)); `_handle()` does the mapping:

| Status | Trigger |
|---|---|
| `400` | `ValueError`, `KeyError`, `RuntimeError`, `NavidromeError`, `StopIteration` – domain errors (“Playlist not found”, “A task is already running.”, “Another Tuttiphon instance … is working right now …”), missing required fields (with `KeyError` the key is in the text, e.g. `"'id'"`), errors from Navidrome – users only read “Navidrome cannot be reached right now – please try again later.” instead of addresses and error numbers |
| `401` | no valid session for `/api/…`, `/img/…`, `/live/…`, `/cover` → `{"error": "login"}` (also after signing out, for an account with role `none` and in setup mode); wrong credentials at `/api/login`; wrong setup code or weak password at `/api/setup` |
| `302` | no valid session for all other non-public paths → `Location: /login.html` |
| `403` | path in `ADMIN_ONLY` without the admin role (`"Only administrators may do this."`), `PermissionError` without an error number (someone else's person/playlist), missing `X-Tuttiphon` header (`"forbidden"`, also at `/api/login` and `/api/setup`) |
| `404` | unknown API path or missing static file (`{"error": "not found"}`); image not available (empty body) |
| `413` | body too large (`"Request too large"`) |
| `409` | `POST /api/setup` outside setup mode (`"Tuttiphon is already set up – sign in as local administrator."`) |
| `421` | called via a foreign host name without an administrator password and not bound to a network address (`"Access only via 127.0.0.1 – or set an administrator password (Settings → Users & permissions)."`) |
| `429` | sign-in lockout after too many failed attempts (per account and address, per address, per account; setup code; current password at `/api/admin-password`) |
| `500` | any other exception – the answer only says `"Something went wrong – the details are in the server log."`; the server log shows “⚠ Error at <method> <path>: <type>: <text>” |
| `503` | `PermissionError` from the file system (`"A file was not accessible just now – please try again in a moment."`); `index.html` is missing, i.e. the interface hasn't been built (plain text instead of JSON) |

`PermissionError` is also the class the file system raises for missing permissions (e.g. briefly on the
NFS share). `_handle()` tells the two cases apart by `errno`: if an error number is set, the error comes from the
file system → `503`; the server's permission checks raise `PermissionError` with a text only → `403`. Aborted
connections (`BrokenPipeError`, `ConnectionResetError`, `TimeoutError`) are silently discarded.

### Static files

All `GET` paths except `/api/…` (which includes `/api/stream`, audio instead of JSON), `/img/…`, `/live/…` and `/cover` are served by `_static()` from the build folder
`web/` (`WEB_DIR`, switchable for tests via `TUTTIPHON_WEB`). `/` is `index.html`. The resolved path must lie inside
`WEB_DIR`, otherwise `404`.

| File | `Cache-Control` | Reason |
|---|---|---|
| `/assets/…` | `public, max-age=31536000, immutable` | Vite build with a content hash in the file name |
| everything else (`index.html`, `login.html`, `sw.js` …) | `no-cache` | new references take effect immediately after an update |

Text files go out compressed with gzip (see [Responses](#responses)); built files are compressed once and kept in
memory until their modification time or size changes. MIME types come from `mimetypes`; `.js` is always `text/javascript`, `.webmanifest` `application/manifest+json`,
text types get `; charset=utf-8`. Only `/login.html`, `/favicon.svg`, `/manifest.webmanifest`, `/sw.js`, `/icons/…`
and `/assets/…` are reachable without a session. The check uses the normalized path
(`posixpath.normpath()` after `unquote()`) – so `/assets/../index.html` or `/assets/%2e%2e/…` are not public.

### Legend “Access”

| Abbreviation | Meaning |
|---|---|
| public | reachable without a session |
| signed in | any valid session (role `admin` or `user`). Without an administrator password and bound to loopback, every access via localhost is a local admin; on the network that is setup mode, where only the public paths work until the setup ([07](07-security.md#setup-mode)). |
| Admin | path is in `Handler.ADMIN_ONLY` → otherwise `403` |
| Admin (function) | path is open to everyone, the function calls `auth.require_admin()` |
| own | signed in, but only for one's own person – for reading also the family, for creating and saving the family's playlists unless `settings.familyEdit` is `admins` – or for the playlists one may change (`_own_person()`, `_own_playlist_id()`) – otherwise `403` |

The “Users” column in the tables below lists what the server leaves out for the role `user`.

## Overview

| Method | Path | Access | Section |
|---|---|---|---|
| GET | `/api/login` | public | [Session](#session) |
| POST | `/api/login` | public | [Session](#session) |
| POST | `/api/setup` | public (only in setup mode) | [Session](#session) |
| POST | `/api/logout` | public | [Session](#session) |
| GET | `/api/me` | signed in | [Session](#session) |
| POST | `/api/me/password` | signed in | [Session](#session) |
| POST | `/api/seen` | signed in (own account only) | [Session](#session) |
| GET | `/api/config` | signed in (filtered) | [Configuration](#configuration) |
| PUT | `/api/config`, `/api/config/changes` | signed in (filtered) | [Configuration](#configuration) |
| GET | `/api/status` | signed in (filtered) | [Library & status](#library--status) |
| GET | `/api/home` | signed in | [Library & status](#library--status) |
| GET | `/api/library` | signed in | [Library & status](#library--status) |
| GET | `/api/welt` | signed in (filtered) | [Library & status](#library--status) |
| GET | `/api/artist` | signed in (filtered) | [Library & status](#library--status) |
| GET | `/api/welt/neu` | Admin | [Library & status](#library--status) |
| GET | `/api/song` | signed in (filtered) | [Songs & listening in](#songs--listening-in) |
| GET | `/api/song/more` | signed in | [Songs & listening in](#songs--listening-in) |
| GET | `/api/song/journey` | signed in | [Songs & listening in](#songs--listening-in) |
| POST | `/api/song/journey/keep` | own | [Songs & listening in](#songs--listening-in) |
| GET | `/api/sound/catalog` | signed in | [Songs & listening in](#songs--listening-in) |
| GET | `/api/soundmap` | signed in (filtered) | [Songs & listening in](#songs--listening-in) |
| GET | `/api/soundmap/heard` | signed in | [Songs & listening in](#songs--listening-in) |
| POST | `/api/soundmap/area` | signed in (filtered) | [Songs & listening in](#songs--listening-in) |
| GET | `/api/stream` | signed in | [Songs & listening in](#songs--listening-in) |
| GET | `/api/playlists` | signed in (filtered) | [Playlists](#playlists) |
| GET | `/api/playlist` | signed in (filtered) | [Playlists](#playlists) |
| POST | `/api/preview` | signed in | [Playlists](#playlists) |
| POST | `/api/counts` | signed in | [Playlists](#playlists) |
| POST | `/api/snapshot` | own | [Playlists](#playlists) |
| POST | `/api/takeover/preview` | Admin | [Playlists](#playlists) |
| POST | `/api/takeover` | Admin | [Playlists](#playlists) |
| POST | `/api/strays/remove` | Admin | [Playlists](#playlists) |
| POST | `/api/mapping` | Admin | [Playlists](#playlists) |
| GET | `/api/suggestions` | signed in (filtered) | [Suggestions](#suggestions) |
| GET | `/api/taste` | signed in | [Suggestions](#suggestions) |
| GET | `/api/search` | signed in | [Suggestions](#suggestions) |
| GET | `/api/changelog` | signed in | [Suggestions](#suggestions) |
| GET | `/api/inbox` | signed in (filtered) | [Suggestions](#suggestions) |
| GET | `/api/matrix` | signed in | [Suggestions](#suggestions) |
| GET | `/api/missing` | own | [Suggestions](#suggestions) |
| GET | `/api/task` | signed in (filtered) | [Runs](#runs) |
| POST | `/api/task` | Admin (function) | [Runs](#runs) |
| POST | `/api/task/cancel` | Admin | [Runs](#runs) |
| POST | `/api/apply/now` | signed in | [Runs](#runs) |
| GET | `/api/history` | Admin | [Runs](#runs) |
| GET | `/api/log` | Admin | [Runs](#runs) |
| GET | `/api/stats` | own | [Statistics](#statistics) |
| GET | `/api/rueckblick` | own | [Statistics](#statistics) |
| POST | `/api/rueckblick/keep` | own | [Statistics](#statistics) |
| PUT | `/api/env` | Admin | [Settings & credentials](#settings--credentials) |
| POST | `/api/env/test` | Admin | [Settings & credentials](#settings--credentials) |
| POST | `/api/paths/check` | Admin | [Settings & credentials](#settings--credentials) |
| POST | `/api/lastfm/test` | Admin | [Settings & credentials](#settings--credentials) |
| GET | `/api/users` | Admin | [Settings & credentials](#settings--credentials) |
| GET | `/api/accounts` | Admin | [Settings & credentials](#settings--credentials) |
| PUT | `/api/accounts` | Admin | [Settings & credentials](#settings--credentials) |
| POST | `/api/family` | Admin | [Settings & credentials](#settings--credentials) |
| POST | `/api/admin-password` | Admin | [Settings & credentials](#settings--credentials) |
| GET | `/api/intel` | Admin | [Settings & credentials](#settings--credentials) |
| GET | `/api/opus/info` | Admin | [Settings & credentials](#settings--credentials) |
| GET | `/api/lyrics/stats` | Admin | [Settings & credentials](#settings--credentials) |
| GET | `/api/deezer/ranks` | Admin | [Settings & credentials](#settings--credentials) |
| GET | `/api/backups` | Admin | [Settings & credentials](#settings--credentials) |
| POST | `/api/backups/now` | Admin | [Settings & credentials](#settings--credentials) |
| GET | `/api/backups/file` | Admin | [Settings & credentials](#settings--credentials) |
| GET | `/api/kinderschutz` | Admin | [Settings & credentials](#settings--credentials) |
| POST | `/api/liedtexte/update` | Admin | [Settings & credentials](#settings--credentials) |
| GET | `/api/pflege` | Admin | [Settings & credentials](#settings--credentials) |
| POST | `/api/notify/test` | Admin or own | [Settings & credentials](#settings--credentials) |
| GET | `/api/push/key` | signed in | [Notifications through the app](#notifications-through-the-app) |
| POST | `/api/push/subscribe` | signed in | [Notifications through the app](#notifications-through-the-app) |
| POST | `/api/push/unsubscribe` | signed in | [Notifications through the app](#notifications-through-the-app) |
| POST | `/api/push/status` | signed in | [Notifications through the app](#notifications-through-the-app) |
| POST | `/api/push/test` | signed in | [Notifications through the app](#notifications-through-the-app) |
| GET | `/img/<id>` | signed in | [Images & covers](#images--covers) |
| GET | `/live/<id>` | signed in | [Images & covers](#images--covers) |
| GET | `/cover` | own | [Images & covers](#images--covers) |
| GET | `/api/cover/styles` | signed in (with `id`: own) | [Images & covers](#images--covers) |
| POST | `/api/cover/apply` | own | [Images & covers](#images--covers) |
| POST | `/api/cover/remove` | own | [Images & covers](#images--covers) |
| POST | `/api/cover/upload` | own | [Images & covers](#images--covers) |
| GET | `/api/sonic/similar`, `/artist`, `/album`, `/artists`, `/path` | the plugin's key | [Navidrome plugin](#navidrome-plugin) |
| POST | `/api/sonic/listen` | the plugin's key | [Navidrome plugin](#navidrome-plugin) |
| GET | `/api/plugin` | admin | [Navidrome plugin](#navidrome-plugin) |
| POST | `/api/plugin/key`, `/api/plugin/key/remove` | admin | [Navidrome plugin](#navidrome-plugin) |
| GET | `/plugin/tuttiphon.ndp` | admin | [Navidrome plugin](#navidrome-plugin) |
| GET | all other paths | public or signed in | [Static files](#static-files) |

## Session

| Endpoint | Access | Parameters | Response |
|---|---|---|---|
| `GET /api/login` | public | – | `{"setup": bool, "navidrome": bool}` (`api_login_info()`) – `setup`: setup mode, no administrator password yet on the network; the sign-in page then shows only the setup form, and the request writes the code to the server log once more (at most every 2 minutes, `localadmin.remind()`). `navidrome`: whether people can sign in with their Navidrome account yet (`NAV_URL` and the admin access are set); with `false` the sign-in page offers only the local administrator |
| `POST /api/login` | public, header `X-Tuttiphon: 1` required (otherwise `403`) | Body `{"username", "password", "remember"}` – `remember` defaults to `true`; an empty user name or `notfall` = [local administrator](07-security.md#local-administrator) | `{"ok": true, "user": "<name>"}` and `Set-Cookie: tuttiphon=…` (new session in `state/sessions.json`; `Secure` via https through a trusted reverse proxy); errors `401 {"error": <message>}`, `429` when locked out |
| `POST /api/setup` | public, header `X-Tuttiphon: 1` required (otherwise `403`); only in [setup mode](07-security.md#setup-mode) (bound to a network address, no administrator password), otherwise `409` | Body `{"code", "password"}` – the setup code from the server log or `setup-code.txt` (case and `-` don't matter) and the new password of the local administrator | `{"ok": true, "user": "@notfall"}` and `Set-Cookie: tuttiphon=…` (`Secure` via https through a trusted reverse proxy); the hash goes to `state/admin_password.json`, `setup-code.txt` is deleted. On a new installation (setup not finished, no playlists yet) the language of the request (`X-Lang`) becomes the server language – not after a reset of the password. Errors `401` (wrong code – counts toward the lockout –, weak password), `409`, `429` |
| `POST /api/logout` | public, no `X-Tuttiphon` needed | Cookie `tuttiphon` | ends the session of this token on the server (`auth.end_session()`) – afterwards the token is no longer valid, not even as a copy; response `{"ok": true}` and a cookie `tuttiphon=` with `Max-Age=0` |
| `GET /api/me` | signed in | – | `{"user", "name", "fullName", "role", "local", "persons", "own", "notfall", "passwordStored", "passwordRejected", "tourSeen", "welcomeSeen"}` – `passwordRejected`: a password is stored, but Navidrome no longer accepts it ([07](07-security.md#turn-on-statistics--stars)); without sign-in (local): `{"user": null, "name": "", "role": "admin", "local": true, "persons", "own", "tourSeen", "welcomeSeen": true}` |
| `POST /api/me/password` | signed in with a Navidrome account (not the local administrator, not local) | Body `{"password": "…"}` stores it, `{"password": null}` (or no field) forgets it | `{"ok": true}` |
| `POST /api/seen` | signed in, affects only one's own account | Body `{"what": "tour"}` or `{"what": "welcome"}` | `{"ok": true}`; any other value → `400 "Unknown"` |

- `own` is the account's person – one person per Navidrome account: its id or `null` (none yet;
  `auth.own_person()`, never the family entry). `persons`: administrators all people, users `[own]` or `[]`. The
  local administrator and the local access without sign-in have `own: null` and `persons` = all.
- `POST /api/login` refuses the family's account (the account of the entry with `family: true`,
  `auth.family_account()`) with `401` “This is the family's account – it plays the family playlists on shared
  devices. Please sign in with your own account.” – after the password check, without counting toward the lockout;
  `auth.role_of()` gives the account the role `none`, so an existing session no longer works either.
- `tourSeen` / `welcomeSeen`: has the account already completed the tour or the welcome assistant? Stored on the
  server in `state/seen.json` (`auth.mark_seen()`), so it applies on all devices and under every address; without
  sign-in the account is `""`, and `welcomeSeen` is then always `true`. `POST /api/seen` records the **signed-in** account
  (`auth.current()["user"]`) – an account can't set it for others this way. The interface calls it at the end of the
  tour (also when skipping) or at the end of the assistant or on “Later – look around first”
  ([09](09-interface.md#tour-and-welcome)).
- `/api/me/password` first checks the password with a ping to Navidrome (`401 "The password is wrong."` – it counts for
  the sign-in lockout, so a stolen session cannot try passwords here), stores it as `NAV_PASS_<NAME>` in `.env` and clears the library cache. Flow and messages of
  `/api/login`: [07 – Sign-in](07-security.md#sign-in).
- Sign-in lockout: in 10 minutes at most 10 failed attempts per account (user name in lowercase, empty = local
  administrator) from the same address, 30 per address and 50 per account from all addresses together, then `429`.
  “Navidrome is not reachable right now” and an empty password don't count. The address is the direct peer – behind a
  reverse proxy listed in `TUTTIPHON_TRUSTED_PROXIES` the one from `X-Forwarded-For`. A wrong setup code at
  `/api/setup` counts separately: 10 per address and 50 from all addresses together. Details:
  [07 – Sign-in lockout](07-security.md#sign-in-lockout).
- `/api/login` writes “Signed in: <account>” to the server log, for counting failed attempts “Sign-in
  failed: <entered name, lowercase>” and for a lockout “Sign-in blocked (too many
  failed attempts): …”; the local administrator appears there as “Local administrator” (`web._who()`). Passwords never
  appear. `/api/setup` writes “Setup: the password of the local administrator is set.”, a wrong code “Sign-in failed:
  setup code”.
- `/api/setup` (`Handler._setup()`): wrong code → `401` “The setup code is wrong – look for the line “Setup code:” in
  the container log, or open setup-code.txt in the data folder.”, a weak password (`config.weak_password()`) → `401` “The administrator password
  needs at least 8 characters.” (doesn't count toward the lockout). Of two requests at the same moment only the first
  sets the password (`_setup_lock`); the second gets `401` “Tuttiphon is already set up …”. Afterwards the server is
  no longer in setup mode, and the setup assistant follows as usual ([07 – Setup mode](07-security.md#setup-mode)).

## Configuration

| Endpoint | Access | Parameters | Response |
|---|---|---|---|
| `GET /api/config` | signed in | – | the configuration as in `config.json` ([02](02-data-model.md)), prepared by `auth.view_config()`, plus `rev`: its revision, which changes with every change of the file (also in `GET /api/task` as `config` – so a page notices what others changed) |
| `PUT /api/config/changes` | signed in | Body: `{"changes": {…}}` – only what was changed. The interface saves here: version 2.6.0 does not know the address and answers `404`, while on `/api/config` it takes any body for the complete configuration | `{"ok": true}` |
| `PUT /api/config` | signed in | Body: the **complete** configuration (`{"changes": {…}}` works here too) | `{"ok": true}` |

On `GET`, users get (`auth.view_config()`):

| Part | Content |
|---|---|
| `playlists` | visible ones only: their own person's and the family's (`auth.visible_playlist()`) |
| `personen` | all people – their own person in full, every other person (the family, the members of “What everyone likes”) only with `id`, `name`, `icon`, `color`, `prefix`, `family` (`auth.PUBLIC_PERSON_FIELDS` – without likes, dislikes, kid-safe mode and account) |
| `settings` | only `autoApply`, `namePattern`, `allName`, `limit`, `minDuration`, `allMinRating`, `seasonRest`, `familyEdit` (`auth.USER_SETTINGS`), plus from `notify` only `enabled` and `server` |
| `accounts` | missing |
| `dismissed`, `ignored` | their own lists from `accounts.<account>` |
| `dismissedAt` | missing (the dates of the administrator's hidden suggestions) |
| other keys | unchanged (e.g. `welten`, `stile`, `version`) |

**Only the changes.** The interface sends what was changed on this page (`changesOf()` in `frontend/src/lib/sync.js`), and
`config.apply_changes()` applies it to the current state, under the lock. A page that has been open for a while thus never
undoes what another person, another device or the server changed meanwhile:

| Key | Content |
|---|---|
| `welten`, `stile`, `personen`, `playlists` | `{"items": […], "deleted": [ids]}`. An entry of `items`: `{"item": complete, "fields": {name: how}}` for a changed one – only these fields are taken –, `{"item": complete, "after": id}` for a new one (`null`: at the beginning) |
| `settings` | `{"item": {…}, "fields": {name: how}}` – per top-level key |
| `dismissed`, `ignored` | `{"add": […], "remove": […]}` – for users their own lists |

`how` is `true` (the value in `item`; missing there: the field is removed) or `{"add", "remove"}` for a list of names
(bands, albums …); with empty `fields` nothing changes. If such a list is a single value by now (the music worlds of a
playlist, reduced to one elsewhere), the value in `item` replaces it. Sending the same changes twice gives the same result
(the answer to the first attempt got lost). A changed item that was deleted elsewhere meanwhile comes back, at the end: a
change wins over a deletion.
Anything else → `400`. A complete configuration (without `changes`: scripts, a page from before an update) replaces the
current one.

After that the rules are the same for both:

- **Admin:** everything via `save_from_ui()`. In doing so, `merge_server_fields()` resets the fields that only the
  server maintains to the current state: `accounts` entirely, and `file`, `takeover` and `cover` of each existing playlist.
- **Users:** only their own things: `save_from_ui()` applies `auth.merge_user_changes()` under the lock to
  the current server state (details in [07](07-security.md#writing-merge_user_changes)). Anything they didn't
  receive (other people, the remaining settings) therefore stays unchanged. More than 200 playlists for one account
  (counting the ones they may edit) → `400` (“You can have at most …”), likewise more than 2,000,000 characters
  altogether (“Request too large”).

In both cases `normalize_playlists()` then turns every playlist with a sound filter into a mix
([02](02-data-model.md#playlists)) and drops lists sent as `null` (`normalize_persons()` a person's `prefix`, `likes` and `dislikes`). Then `validate_config()` checks the result (`400` with `"config: …"` or
`"Settings: …"`). After saving, `AutoApply.schedule()` schedules the auto-apply in 8 s (only if
`settings.autoApply` is on), and `schedule_warm()` precomputes the expensive pages in the background. Changes that
don't come through a save (a run, a refresh of the song list, midnight) are noticed by the warm-up watcher
(`warm_loop()`, [Architecture](01-architecture.md)) within 30 s.

## Library & status

| Endpoint | Access | Parameters | Response | Users |
|---|---|---|---|---|
| `GET /api/status` | signed in | – | `env` (`url`, `webUrl`, `admin`, `adminOk`, `users[{name, ok, key, rejected, stars}]`, `auth`, `publicUrl`, `lastfm`, `ntfyToken`, `locked`), `deezer` (with `closed`: since when Deezer [has closed its interface](05-maintenance.md#when-deezer-closes-its-interface), otherwise `null`), `steps`, `allSteps`, `daily`, `watch`, `paths`, `instance{docker, others[{host, docker, running}]}`, `version` (Tuttiphon's), `navidrome{ok, version, scan, admin}` or `{ok: false, error}` – `admin`, for administrators only: whether the stored admin access is an administrator in Navidrome (`null` = no telling right now; `_admin_known()`, asked once an hour) –, `plugin` (bool: the Navidrome plugin has a key and is in use – a request or a play since the start, or live plays of the last 30 days), `names` (`all`, `hits`, `everything`: the names the server language gives generated playlists – the interface names new ones the same way); for an administrator without a person of their own (the local administrator) also `listener` – the person whose account played the most in the last 30 days (`web._listener()`, `null` if nobody), whom statistics and “Played this week” show first | only `navidrome{ok, version, scan}`, `env{users (own accounts only), auth, webUrl, lastfm}`, `daily`, `instance{docker, others: []}`, `version`, `plugin`, `names`; `steps`/`allSteps` empty |
| `GET /api/home` | signed in | – | `{"newAlbums", "favNew", "songs", "albums", "artists", "playlists", "personen"}` (numbers, `playlists` = active playlists of all people). Each album carries `fav`: by a favorite band of the signed-in account's person (administrators without one: the family's, otherwise the first person's – `web._default_person()`, `rules.favorite_artists()`); those from the last 45 days come first, `favNew` counts them | `fav` from one's own person |
| `GET /api/library` | signed in | `refresh=1` reloads the library from Navidrome | Index: `artists[[name, songs, id]]`, `genres`, `albums`, `songs`, `suffix`, `mp3Albums`, `similar`, `untagged`, `autoArtists`, `weltInfo`, `scenes`, `ratingsExact`, `ratingSource`, `deezer` | unfiltered |
| `GET /api/welt` | signed in | `id` of the music world | `members`, `songs`, `covers`, `artists`, `memberList[{name, id, songs, auto, inScene}]`, `similar`, `playlists`, `excluded[{name, id, inScene}]`, `scene`, `forMe` | `playlists` visible ones only; `forMe` always from one's own account |
| `GET /api/welt/neu` | Admin | `id` of the music world | Preview for “Rebuild”: `name`, `icon` (from the scene), `before`, `after` (bands), `dropped`, `added`, `renamed[[old, new]]` – changes nothing; without a scene `400` | – |
| `GET /api/artist` | signed in | `name` | `name`, `id`, `songs`, `albums`, `genres`, `welten[{id, state, inScene}]`, `stile`, `likedBy`, `dislikedBy`, `playlists`, `bio`, `similar`, `plays`, `tags`, `missing` (`[name, value, MusicBrainz ID or ""]`), `sound`, `soundsLike`, `known` (a source of the band knowledge was asked for this band), `scenes`, `rating`, `top` (the five most played songs as song rows, see [below](#songs--listening-in)) | `playlists` only visible active ones; `likedBy`/`dislikedBy` only one's own person; `plays` and the order of `top` from the signed-in account's own song list – without a stored password `plays` is `0` and the average rating decides; `rating` = average stars; `top` without songs hidden by kid-safe mode |

- `env.users` in `/api/status` lists every person's account plus the accounts Deezer sets stars for
  (`web.accounts_ok()`, each name once, case-insensitive); `ok` means “password stored”, `rejected` “stored, but
  Navidrome no longer accepts it” (checked in the background, at most every 6 hours; unknown counts as `false`), `key`
  is the `.env` key, `stars` “Deezer sets stars for it” (`rating_users()`). `locked` lists the keys the interface could otherwise set (`config.EDITABLE_ENV`,
  see [below](#settings--credentials)) that are set non-empty in the environment – they take precedence over `.env`
  and can't be changed in the interface. Other variables (`TUTTIPHON_DATA`, `TUTTIPHON_BASE` …) don't appear.
  Passwords themselves are in no response. `auth`: the local administrator has a password, so sign-in is on
  (`localadmin.configured()`: a hash in `state/admin_password.json`) – Settings → Users & permissions shows the
  matching form.
- `instance.others` are the other instances that have checked in within the last 180 s – only other installations
  (`instances.others(foreign_only=True)`: announcements with the own installation ID from `state/install_id` don't
  count); `running` = a run is in progress there ([02](02-data-model.md#shared-folder-tuttiphon),
  [08](08-operations.md#multiple-instances)).
- `forMe` in `/api/welt`: `{bands: [{name, id}], share}` from the taste profile of the **signed-in** account
  (`taste.profile()`) – up to 8 of the most played bands that belong to this world (in profile order), and the
  world's share of what was played (0–1). `null` without sign-in, for the local administrator, without the account's password,
  with too little listening (`enough: false`) or if the profile can't be computed. The music world page for
  users shows “Your favorites here” from it ([09](09-interface.md#music-world-for-users)).
- `welten[].state` in `/api/artist`: `manuell` (assigned by hand), `herausgenommen` (taken out), `automatisch`
  (automatic) or `null`.
- `inScene` in `/api/welt` and `/api/artist`: the scene brings this band into the world by itself
  (`rules.scene_artists()`) – also if it was added by hand or taken out; always `false` without a scene or `autoScene`.
  The interface needs it to take a band out or back in for real ([09](09-interface.md#music-worlds-sorted-by-listening)).
- `sound` in `/api/artist` (`classify.artist_profile()`, `null` without analyzed songs): `{songs, bpm, energy, dance,
  valence, moods, styles}` – medians over the band's songs (merged features; songs without the value don't
  count), the up to three most frequent
  moods and up to four music styles from the AI sound analysis (strength ≥ 0.4) in the models' spelling (e.g.
  “Alternative Rock”, `ml.style_label()`); the artist panel shows them as “Sounds like: …”.
- `soundsLike` in `/api/artist`: `[{name, id, score}]` – up to 8 bands of the library whose mean sound (AI sound
  vectors, `similar.Index.similar_artists()`) is closest to the band's, `score` = cosine 0–1 (only from 0.35,
  `classify.SOUNDS_LIKE_MIN`), best first; `id` = Navidrome artist ID or `null`. Empty without sound vectors or with
  fewer than 2 analyzed songs of the band ([06](06-intelligence.md#sound-similarity-appsimilarpy)).
- Errors: `/api/welt` → `400 "Music world not found"`, `/api/artist` → `400` “… is not in the library”.

## Playlists

| Endpoint | Access | Parameters | Response | Users |
|---|---|---|---|---|
| `GET /api/playlists` | signed in | – | `playlists[{id, name, status, state, count, limit, describe, mix, topArtists, covers, navidrome, cover}]`, `navidromeError`, `orphans`, `handmade[{file, name}]`, `webUrl` | visible playlists only; `handmade` and `orphans` empty; `navidromeError` only `true`/`false` |
| `GET /api/playlist` | signed in | `id` | preview (see below, 25 sample songs) plus `own`, `state`, `navidrome`, `webUrl`; for mixes, own playlists and administrators also `usage` (`feedback.usage()`: `every`, `periods`, `heard`, `songs`, `played`, `days`, `last` – or `null` without a finished, counted edition) | another person's playlist → `400 "Playlist not found"` (visible: their own person's and the family's); for every playlist that is not their own person's – the family's too –, `nsp` and the private lines in `summary` (“Never included: …”, “New from the favorite bands …”, “Prefers what …”, `web.PRIVATE_SUMMARY`) are missing (dislikes, favorite bands and the members of the family mix stay private) |
| `POST /api/preview` | signed in | Body: a playlist definition (fields as in `config.json`), plus optionally `config` (the whole configuration instead of the stored one), `date` (`YYYY-MM-DD`, reference date), `sampleSize` (default 15) | preview; for a smart playlist also `canGrow` – whether albums can join it every week (`fresh.can_grow()`), so the editor offers “Add something new every week” | computed with the server state; from `config` only one's own person counts, the family as stored, other people without `likes`/`dislikes`/`push` (`_preview_config()`); only for their own person and the family's when they may change its playlists (`_guard_preview()`); `together` only as saved for that playlist `id`, otherwise removed |
| `POST /api/counts` | signed in | Body: `welt`, `person`, `hits`, `minRating`, optional `config` | `{"*": n, "<style-id>": n, …}` – song count per vibe | like `/api/preview` (their own person or the family); only `welt`, `person`, `hits`, `minRating` count, never `together` |
| `POST /api/snapshot` | own | Body `{"id"}` | `{"name", "count"}` | own playlists only |
| `POST /api/takeover/preview` | Admin | Body `{"file"}` (handmade `.nsp`), optional `person` as for `/api/takeover` | `{"file", "name", "originalCount", "limit", "mapping", "kidSafe"}` – `kidSafe`: explicit songs will stay out, because this person has kid-safe mode on | – |
| `POST /api/takeover` | Admin | Body `{"file", "mode", "person"}`, `mode` = `unveraendert` (default, keeps the original rules) or `baukasten` (maps them to music world × vibe); `person` = the owner – without it the signed-in administrator's own person, otherwise the family, otherwise the first person (`web._default_person()`) | `{"ok": true, "playlist": {…}}` | – |
| `POST /api/strays/remove` | Admin | Body `{"files"}`: own files that belong to no playlist any more ([04](04-playlists.md#states)); others are left out | `{"ok": true, "count"}` – the next run removes them; `400` while a run writes the playlists | – |
| `POST /api/mapping` | Admin | Body `{"rules", "name", "person"}` | `{"mapping": null}` or `{"mapping": {…, "count", "describe"}}` | – |

- **Preview** (`rules.preview()`): `name`, `count`, `limit`, `nsp`, `topArtists`, `artistCount`, `covers`, `color`,
  `sample`, `summary`; for mixes additionally `pool` and `mix: true`. `few`: so few songs that the page advises to loosen the
  selection; `ownerCount` (smart playlists): the count behind it, for rules on plays or favorites from the owner's own
  song list, `null` if that is not known – with fewer than 15 songs from there for all others too. `count` is `null` (and `sample` empty) for rules taken
  over unchanged that only Navidrome can evaluate, likewise in `GET /api/playlists`.
- `config` in `/api/preview` and `/api/counts` (`_preview_config()`): admins compute with the configuration sent
  along, i.e. including changes that haven't been saved yet. Users compute with the stored state;
  from their `config` the server takes only their own person (the fields of `auth.PERSON_FIELDS`, a stored kid-safe
  mode stays on), the family enters as stored, every other person without `likes`, `dislikes` and `push` – so song
  counts reveal no preferences or dislikes of others. `_guard_preview()` keeps `together` only as saved for the
  playlist `id` the request names: a user can't put other people into a family mix to query their taste.
- `state` per playlist: `neu` (new), `aktuell` (up to date), `geändert` (changed), `scan`, `entfernen` (remove),
  `ruht` (resting until its season), `fehler` (error) – or, for playlists that aren't active, the status itself.
  `navidrome` is `{id, owner, public, songCount}` or `null`, `cover` `{style, v}` or `null`. Meaning of the states: [04 – Playlists](04-playlists.md).
- `/api/snapshot` creates a new, fixed playlist in Navidrome with the current selection (via the admin account,
  owner = the person's account; private, the family's public). Empty playlist → `400`.
- `/api/takeover` changes `config.json` and schedules the auto-apply. Errors: `400` “… is not a handmade playlist
  (any more)”, “The rules of … cannot be read” (damaged, without rules or not readable right now), and without any person `400` “Please add a person first – every playlist belongs to one.”

## Suggestions

| Endpoint | Access | Parameters | Response | Users |
|---|---|---|---|---|
| `GET /api/suggestions` | signed in | optional `person` | list of suggestions (`key`, `kind`, `person`, `group`, `score`, `title`, `name`, `count`, `core` – part of the core set, listed first …) | without `person`: only suggestions they can take – for their own person and, unless only administrators may change the family's playlists (`settings.familyEdit`), for the family (`auth.editable_persons()`); no new music worlds (`kind: scene`) and nothing with other people as members (`playlist.together`), without the ones they hid; with `person`: their own person or the family (otherwise `403`), their own hide list |
| `GET /api/inbox` | signed in | – | “To review”: list `{key, level, title, text, actions[]}` ([04](04-playlists.md#to-review-inbox)); if another installation's instance has checked in, an `instance` entry comes first | their own, simple list from `user_inbox()` (create profile, preferences, first playlist, store password) without the items they ignored |
| `GET /api/matrix` | signed in | optional `date` (`YYYY-MM-DD`) | `{"counts": {"<world>\|<style>": n}, "activeSeason": [...]}`; `null` = depends on the person (favorites) | unfiltered |
| `GET /api/missing` | own | optional `person` (default: the account's person; administrators without one: the family, otherwise the first person) | `{"seeds", "missing[{artist, score, because, mbid}]", "sources"}` (`mbid`: the band's MusicBrainz ID for the link to ListenBrainz, may be empty; `sources`: ListenBrainz or Deezer turned on, or a Last.fm key) | own person or the family |
| `GET /api/taste` | signed in | `person` or `me=1` | `{available, enough, basis, artists, welten, moods, styles, disliked, sound, hasAccount}` – taste from plays, favorites and stars set by hand ([Intelligence](06-intelligence.md#taste-per-account-apptastepy)); `sound`: the [sound taste](06-intelligence.md#sound-taste-appsoundtastepy) is active | own person, the family or own account only |
| `GET /api/search` | signed in | `q` (at least 2 characters, otherwise everything is empty) | `{songs, styles, moods, instruments, themes, combos, lyrics}` – songs by title, AI music styles with bands, moods with song count and matching sound vibe, AI instruments and themes with song count, combo suggestions as a mix, matches in the lyrics | `combos` with one's own person |
| `GET /api/changelog` | signed in | – | sections from `CHANGELOG.md`: `[{version, unreleased, items, levels}]`, newest first; file missing → `[]` | unfiltered (the interface shows them to administrators only) |

`level` is `info` or `warn`; `actions` describes buttons for the interface (`do`: `goto`, `edit`, `addToWelt`,
`undoAssign`, `artist` (opens the band window of `artist`) …). The entries `auto|<band>` (“‘Band’ is now in World”, action `undoAssign` with `welt` and `artist`)
name bands that the classification assigned to a music world on its own within the last 14 days
([04](04-playlists.md#to-review-inbox)).

**`/api/search` in detail** (`api_search()`; the interface searches bands, playlists, music worlds and people itself).
Titles and labels are compared as one types them on any keyboard (`scenes.searchable()`, in the interface `searchable()` in
`lib/format.js`): without capitals, accents and typographic signs – “don't” finds “Don’t”, “deja vu” finds “Déjà vu”.

| Part | Content |
|---|---|
| `songs` | up to 8 songs whose title contains `q`; titles starting with `q` first, then by the account's own plays (only if its song list is in memory, `stats.in_memory()`), then by average rating. Per song `{id, title, artist, album, albumId, artistId}` |
| `styles` | up to 4 AI music styles whose ID contains `q`, with up to 8 bands in which the style has a strength of at least 0.4: `{style, bands: [{name, id}]}` |
| `moods` | moods from `audio.MOODS` whose label or key contains `q` or that `q` names on its own (“ruhige Musik”, “without vocals”, [04](04-playlists.md#combined-search)): `{id, label, count, stil, stilName}` – `stil` is a sound vibe whose sound filter requires exactly this one mood, otherwise `null` |
| `instruments` | from 3 characters: up to 4 instruments of the AI whose search word (`ml.INSTRUMENT_WORDS`, in all interface languages, e.g. “Klavier”, “Gitarre”, “strings”), label or ID fits `q`: `{id, label, ids, count}` – `ids` = the instruments searched for together (e.g. all guitars), `count` = songs that clearly contain one of them (strength ≥ 0.2); instruments without songs are left out (`ml.search_instruments()`) |
| `themes` | from 3 characters: up to 4 themes of the AI whose search word (`ml.THEME_WORDS`, in all interface languages, e.g. „Weihnachten“, „Filmmusik“, „episch“, “dark”), label or ID fits `q`: `{id, label, ids, count}` – `count` = songs in which the AI hears the theme (`ml.THEME_PRESENT`); themes without songs are left out (`ml.search_themes()`). Empty when a music world's name contains `q` (the world wins). If a vibe stands for the theme (the delivered one linked by `ml.THEME_VIBES` or one whose name fits the search word: „Weihnachten“, „Sommer“), also `stil`, `stilName` and as `count` the songs of a mix of that vibe over the whole library (`web._search_themes()`) |
| `combos` | up to 3 mix suggestions from a recognized mood, music world, vibe, instrument and theme: `{title, playlist, count}` – with an instrument, `playlist.sound.instruments` holds its `ids`, with a theme `playlist.sound.themes` (`_search_combos()`, see [04](04-playlists.md#combined-search)) |
| `lyrics` | up to 5 songs whose lyrics contain all the words (the last one also as a prefix), literal matches first, the same song on several albums only once: `{id, title, artist, album, artistId, line}` – `line` is the matching line (`liedtext.search()`). Only from two words on, or one word with at least five letters. If there is no index yet, the first search starts reading the lyrics in the background and `lyrics` stays empty |

**`/api/changelog`** (`api_changelog()`) reads `CHANGELOG.md` from the program folder (`config.ROOT`, `/app` in the
container): each heading `## <version>` (`## Unreleased` with `"unreleased": true`, shown as “Not released yet”)
starts a section, each line
`- …` is an item (level 0), an indented `  - …` is an item of its own with level 1 (it belongs to the item above it),
other indented lines are appended to the previous item. `levels` runs parallel to `items`.


## Runs

| Endpoint | Access | Parameters | Response | Users |
|---|---|---|---|---|
| `GET /api/task` | signed in | `since` = last known line number | `{"running", "name", "steps", "step", "pos", "durations", "elapsed", "progress", "results", "again", "startedAt", "finishedAt", "logId", "lines[{n, t, text}]", "auto": {"due", "waiting"}, "config"}` – `config`: the revision of the [configuration](#configuration); `startedAt` (Unix time) tells one run from the next; `again`: the run failed and another try follows by itself; `logId` changes with every start of Tuttiphon – the line numbers then count from 1 again; `pos` the index of the step at work (a step can come twice), `durations` seconds per step (`null`: not run yet), `elapsed` seconds since the start, `progress` the part at work `{part, done, total, elapsed, left, until}` (see below) – all three `null` without a run | `lines` empty |
| `POST /api/task` | Admin (function) | Body: `steps` (default: the steps of “Update everything”), optional `deezer_mode` (`new`, `missing`, `full`, `recalc`, `refresh`), `dry_run`, `full_scan`, `overwrite_manual`, `lyrics_all`, `lyrics_full`, `analyse_full` | run status like `GET /api/task` | `403` |
| `POST /api/task/cancel` | Admin | – | `{"ok": true}` | – |
| `POST /api/apply/now` | signed in (deliberately open to everyone: this is how users apply their own changes) | – | run status | `lines` empty |
| `GET /api/history` | Admin | – | up to 60 runs `{start, end, name, steps, results, summary, log, dryRun}` | – |
| `GET /api/log` | Admin | `file` = name of a log file from the history | `{"file", "text"}` (the last 400,000 characters) | – |

- `POST /api/task` cancels a scheduled auto-apply once a run with `playlists` and `scan` has started (not a dry run); any
  other run and a refused start leave it alone. `/api/apply/now` starts the steps
  `playlists` + `scan` (“Apply playlists in Navidrome”). If a run is in progress whose remaining steps can all be
  paused (`flac`, `lyrics`, `cover`, `analyse`, `deezer`), it briefly halts that run with `RUNNER.pause_for()`: the response is
  then the status of the still running, now pausing run; the apply starts right after it, and then
  the paused run continues as “… (continued)” ([05](05-maintenance.md#short-pause-for-an-apply-pause_for)).
  It cancels the auto-apply only once the run has actually started or the pause is queued – if the
  start fails (run can't be paused, another instance), the auto-apply stays scheduled. `/api/task/cancel` stops the current run including
  its subprocesses, drops the rest of a run paused for an apply and cancels the auto-apply; a night analysis does not start again this night, not even after a restart.
- `progress` (`app/progress.py`): `part` is an id the interface names – `maintenance`, `flac`, `lyrics`, `cover`,
  `bands`, `lastfm`, `audio`, `ml`, `loudness`, `classify`, `fingerprints`, `learn`, `playlists`, `scan`, `sync`,
  `lyricsindex`, `selfcheck`, `deezer`; `done` and `total` items (`total` `null` where it is not known, e.g. the scan:
  `done` = files read so far); `left` seconds still to go at the pace so far – only after 20 s and 3 items, at most
  until `until` (Unix time by which the part stops at the latest: time limit or night window), otherwise `null`.
- `deezer_mode` `missing` rates only songs that weren't found so far; without `deezer_mode` the setting
  `settings.deezer.pipelineMode` applies (where `missing` is called “new + not found”). `refresh` is the nightly batch
  ([modes](05-maintenance.md#modes)); the interface has no button for it.
- Errors: unknown steps or Deezer mode, no step chosen for “Update everything” → `400`; something is already running → `400 "A task is already running."`;
  another instance (PC or Docker) is working right now → `400` “Another Tuttiphon instance (PC or Docker) is working
  right now – please try again later.” – then nothing has started and there is no history entry;
  `/api/log` with a name outside the log folder → `400 "Log not found"`.
- `auto.due` = seconds until the scheduled auto-apply, or `null`. `auto.waiting: true` (only present then): an
  auto-apply is scheduled, but a run is in progress – it follows afterwards, or pauses the run when its time comes
  (`due` is then `null`). Steps and runs: [05 – Maintenance](05-maintenance.md#auto-apply).

## Statistics

| Endpoint | Access | Parameters | Response |
|---|---|---|---|
| `GET /api/stats` | own | optional `person` | `user`, `totals`, `topArtists`, `topSongs`, `topAlbums`, `recent`, `welten`, `decades`, `genres`, `forgotten`, `neverPlayed`, plus `person` |
| `GET /api/rueckblick` | own | optional `person`, `kind` = `woche` (week, default), `monat` (month), `jahr` (year); `year` for `jahr` | `kind`, `title`, `from`, `to`, `user`, `since`, `lastSnapshot`, `totals`, `topArtists`, `topSongs`, `topAlbums`, `series`, `busiest`, `weekdays`, `discoveries`, `welten`, `decades`, `person`; for `jahr` also `hours` |

- Without `person`, the account's own person counts; administrators without one get the family, otherwise the first
  person (`web._default_person()`). Users may ask for their own person and the family (`_own_person()`, otherwise
  `403`). A user without a person yet and without `person` → `400` (“Unknown person”).
- Both need the Navidrome password of the person's account (the family's is stored when it is set up); otherwise
  `400` “No password is stored for ‘…’ …” with `"code": "no-password"` (the pages then offer to store one). If
  Navidrome refuses the stored one, users read “The password stored for ‘…’ no longer works …”, administrators
  Navidrome's error. Unknown person or period → `400`.
- `/api/rueckblick` first records the current play counts if the last snapshot is older than 30 minutes (`lastSnapshot`:
  with the offset of the server's time zone). Background: [06 – Intelligence](06-intelligence.md). `weekdays`: plays per weekday, Monday first (listening days). For `jahr`
  `hours`: plays per hour of the day 0–23 in the year (`listenclock.year_hours()` – the hours kept per day plus the
  moments of the days not kept yet; without a stored password only the plugin's plays) – the year story `#/jahr`
  shows both.
- `POST /api/rueckblick/keep` (body `person`, `kind` = `woche`, `monat` or `jahr`, optional `year`) saves up
  to 50 of the most played songs of the period as a fixed playlist in Navidrome, in the person's account – private,
  for the family public (`playlists.save_fixed()`); users for their own person and the family's when they may change
  its playlists (`_own_person(…, write=True)`): “<prefix>Recap 09/14–10/13/2026” or “<prefix>Recap 2026” →
  `{name, count}`. Nothing played → `400 "Nothing has been played in this period yet."` With kid-safe mode on for the
  person, explicit songs stay out, whoever keeps it (`rules.rude()`); nothing left → `400 "Kid-safe mode leaves out all
  songs played in this period."` That account already has a playlist of
  this name → `400 "“…” already exists in Navidrome."` (`save_fixed(…, once=True)`, one at a time). If handing it over to the
  account fails, the playlist just created is deleted again.

## Settings & credentials

All endpoints in this section are admin-only – except `POST /api/notify/test` with one's own person (see below).

| Endpoint | Parameters | Response |
|---|---|---|
| `PUT /api/env` | Body `{"<KEY>": "value" \| null}` | `{"ok": true}` |
| `POST /api/env/test` | Body optional `url`, `user`, `password`, `admin` (if missing: the stored values; a stored password only together with the stored `NAV_URL`) | `{"ok": true, "version"}` or `{"ok": false, "error"}` |
| `POST /api/paths/check` | Body `{"music", "playlists", "archive"}` (proposed locations) | per folder `{path, source, exists, writable}`, for `playlists` and `archive` additionally `insideMusic`; an archive that is the music folder or inside it → 400 with `error` |
| `POST /api/lastfm/test` | Body optional `key` (otherwise the stored key) | `{"ok": true, "tags"}` or `{"ok": false, "error"}` |
| `GET /api/users` | – | `[{name, admin, fullName}]` of the Navidrome accounts; Navidrome unreachable or without an answer for 15 s → `400 {"error"}` |
| `GET /api/accounts` | – | `[{name, fullName, navidromeAdmin, role, override, lastLogin, person, family, passwordStored, passwordRejected}]` – `person`: the id of the account's person or `null` (`auth.own_person()`), `family`: it is the family's account (its role is always `none`); `lastLogin`: with the offset of the server's time zone; without an answer from Navidrome within 15 s the accounts last known |
| `POST /api/family` | Body `{"name"?, "account"?}` – or `{"name"?, "account", "existing": true, "password"?}` for an account Navidrome already has | `{"person", "account", "password"}` – sets up the family (see below); with `existing` without `"password"` |
| `PUT /api/accounts` | Body `{"user", "role"}`, `role` = `admin`, `user`, `none` or `null` (remove the override) | `{"ok": true}` |
| `POST /api/admin-password` | Body `{"current", "password"}` – `current` only needed once a password is set | `{"ok": true}`, for the local administrator itself (and on the PC without sign-in) with `Set-Cookie: tuttiphon=…` – see below |
| `GET /api/intel` | – | `{"bands", "lastfm", "audio", "ml", "classify", "stile", "moods", "fingerprints"}` – status of the similar bands and tags, Last.fm, sound analysis, AI sound analysis, classification and audio fingerprints (see below) |
| `GET /api/opus/info` | `refresh=1` searches anew instead of using the cache | `{"ffmpeg", "aac", "musicDir", "archiveDir", "pending", "sample", "loudness"}` – `aac`: whether mutagen is available (needed for AAC); `loudness` `{available, why, songs, measured, written, external}`: whether evening out loudness is possible (otherwise the reason `why`) and how many songs are measured, carry Tuttiphon's values or already had values of their own. If the music folder cannot be read or is missing, `error` instead of `pending` and `sample` |
| `GET /api/lyrics/stats` | – | summary of the last lyrics run plus `lastRun`, `backlog` |
| `GET /api/deezer/ranks` | – | `{"bucket", "counts", "notFound", "total", "perNight", "listenbrainz", "defaults"}` – rank distribution for the star levels (`deezer.rank_histogram()`: songs per 10,000 ranks, not found on Deezer, all checked songs, songs the nightly refresh checks again, songs with a rank from ListenBrainz) |
| `GET /api/backups` | – | `{"enabled", "keep", "dir", "path", "exists", "writable", "items": [{name, size, time}], "last"}` – built-in backup; `time` with the offset of the server's time zone; `last` (= the first item) also has `skipped`, the names of what could not be read for it |
| `POST /api/backups/now` | – | `{"name", "size", "files", "skipped"}` – back up now |
| `GET /api/backups/file` | `name` (only `tuttiphon-sicherung-…zip` from the backup folder) | the ZIP file as a download (`Content-Disposition: attachment`); unknown name → `400` |
| `GET /api/kinderschutz` | `status` (`1`: only `index`, while lyrics are being read in) | `{"index": {songs, running, error}, "songs": [{id, title, artist, album, artistId, allowed, words}], "persons": [names with kid-safe mode]}` – all songs detected as explicit, including allowed ones; `words` = the words found `[[word, count], …]` (most frequent first, at most 3, `liedtext.rude_words()`) |
| `POST /api/liedtexte/update` | – | `{"ok": true}` – read lyrics in the background (`liedtext.update_soon()`) |
| `GET /api/pflege` | – | `{"songs", "albums", "checks": [{id, title, text, count, items: [{artist, artistId, album, albumId, title, detail}]}], "fingerprints"}` – check the library (`pflege.report()`), up to 60 entries per check. The check `aufnahme` (same recording twice, only after a comparison) also has `level: "info"`, `progress: {done, total}` and per item `similarity` and `copies: [{id, title, artist, album, albumId, format, bitRate, duration, path}]` ([06](06-intelligence.md#check-library-apppflegepy)); `fingerprints` = `fingerprint.stats()` as in `/api/intel` |
| `POST /api/notify/test` | Body optional `topic`; with `person` for that person's topic | `{"ok": true}` or `{"ok": false, "error"}` – test message via ntfy |

- `PUT /api/env` writes only the keys the interface may set via `save_env()` (`config.EDITABLE_ENV`: `NAV_URL`,
  `NAV_PUBLIC_URL`, `NAV_ADMIN_USER`, `NAV_ADMIN_PASS`, `NAV_PASS_*`, `LASTFM_API_KEY`, `NTFY_TOKEN`). Empty string = unchanged, `null` = delete. Errors: `400 "Unknown key: …"`, `400` for line
  breaks/control characters.
  Beforehand, `api_env_save()` checks: `NAV_URL` and `NAV_PUBLIC_URL` must start with `http://` or `https://` (`400`
  “Please enter the address with http:// or https:// …”; `null` deletes it). After that the library is reloaded.
  This endpoint doesn't check passwords for `NAV_PASS_*` – the interface does that beforehand with `/api/env/test`.
- `POST /api/admin-password` (`Handler._admin_password()`, in `ADMIN_ONLY`, header `X-Tuttiphon` as for every
  `POST`) sets or changes the password of the [local administrator](07-security.md#local-administrator); only its hash
  is stored. Once a password is set (`env.auth`), `current` must match, otherwise `400` “The current password is
  wrong.” (`400` rather than `401`, so the interface doesn't jump to the sign-in; it counts under the lockout keys of
  the local administrator, `u:@notfall|<address>`, `ip:<address>` and `u:@notfall`, then `429`). Without a password
  (on the PC without network binding, where there is no sign-in yet – or in setup mode for an administrator signed in
  with a Navidrome account) no current password is needed, and from now on sign-in is required. A weak new password →
  `400` “The administrator password needs at least 8 characters.” On success the server log says “The password of the
  local administrator was changed.”, all sessions of the local administrator end (`auth._notfall_mark()`), and if the
  caller is the local administrator or the PC without sign-in, the answer carries a new session cookie for `@notfall`
  – this browser stays signed in.
- `POST /api/env/test`: the address must start with `http://` or `https://`. If it differs from the
  stored `NAV_URL` and `password` is missing, the server responds `{"ok": false, "error": "For a new address, please
  enter the password as well."}` – stored passwords are only sent to the configured address. Without `user`,
  `NAV_ADMIN_USER` applies. With `url` (the connection form) it also signs in to Navidrome's own API: an address that
  redirects (`error` names the target) or a proxy that lets only `/rest` through is no working connection. With
  `admin: true` (also the connection form) the account has to be an administrator in Navidrome – everyone may ping, but
  scans, the accounts and the owners of playlists need one: `error` “The account “…” is not an administrator in
  Navidrome.” Without both (people's passwords) only the Subsonic `ping` – it does not count towards Navidrome's sign-in limit.
- `PUT /api/accounts`: for one's own account the server refuses with `400` to set the role to `user`/`none` and –
  if the account is not an administrator in Navidrome – to remove the override (`role: null`); both would cost the
  account its own admin role. Unknown role → `400`. The role `none` additionally ends all sessions of the account
  (`auth.end_sessions_of()`).
- `POST /api/family` (`api_family()`, in `ADMIN_ONLY`) sets up the family – an entry with a Navidrome account of its
  own ([02](02-data-model.md#personen)). One setup at a time: `api_family()` runs `_family()` under `_family_lock`, so a
  double click never creates two accounts. `400` “There already is a family.” if there is one. `name`: spaces
  collapsed, at most 60 characters, default “Family” in the server language (`config.FAMILY_NAME`). `account`:
  default the slug of the name (`config.slug()`); it must be 2–40 letters, digits, `.`, `-`, `_` (`FAMILY_ACCOUNT`) –
  otherwise `400` “Please choose an account name of 2 to 40 letters …” –, and no person may use it – or the same key for
  the stored password (`config.pass_key()`) – yet (`400` ““…” already belongs to a person – please choose another
  name.”). If that key comes from the environment, it would win over the new password: `400` “NAV_PASS_… is set in
  docker-compose.yaml or as an environment variable – please choose another account name.” Before creating anything, the server reads Navidrome's
  accounts (`NativeApi.users()`) and refuses (`400` “Navidrome already has an account “…” – please choose another
  name.”) a name Navidrome already has (case-insensitive) and a name whose key is the same as an existing account's
  (“anna.lena” and “anna-lena” would share `NAV_PASS_ANNA_LENA`); if the list can't be read, `400` “Navidrome could
  not create the account: …”. A password left in `.env` by an account that is gone, e.g. an earlier family's, is
  replaced. Tuttiphon then creates the account as the Navidrome administrator
  (`NativeApi.create_user()`: `POST /api/user` with `userName`, `name`, a random `password` from
  `secrets.token_urlsafe(18)`, `isAdmin: false`); errors `400` “Navidrome could not create the account: …”. The
  password goes to `.env` as `NAV_PASS_<ACCOUNT>` (so its stars, plays and recap work like any account's) before that: if
  only Navidrome's answer gets lost, the account is found in its list with this password and the setup carries on
  (`_created_anyway()`); if it is not there, the key is removed again; if there is no telling, it stays, so that taking the
  account over (`existing`, below) works without the password. The account list is reloaded, and the entry is added
  inside `update_config()`, which checks once more that there is no family yet (set up in another tab in between → `400`
  “There already is a family.”): id `familie` (`familie-2` … if taken),
  `user` = the account, `family: true`, `prefix: ""`, `icon: "i:home"`, `clean: true`, empty likes and dislikes; a
  list in `settings.deezer.users` gets the account. The server log says “Family set up: Navidrome account …”. Its stars
  follow by themselves ([Maintenance](05-maintenance.md#accounts-for-the-stars)). Only this answer carries the password – shown once, for shared devices; nobody signs in
  to Tuttiphon with it.
  With `"existing": true` the family takes an account Navidrome already has (`_family_existing()`, e.g. the one in the
  car) instead: no `FAMILY_ACCOUNT` check and no `create_user()`. The account must be in `NativeApi.users()` (`400`
  “Navidrome has no account “…”.”; list unreadable → `400` “Could not load the accounts from Navidrome: …”) and is
  stored as Navidrome spells it. Refused with `400`: an account a person uses (““…” already belongs to a person –
  please choose another account.”), a Navidrome administrator, an account with the role `admin` in Tuttiphon
  (`accounts.<name>.role`), `NAV_ADMIN_USER` and the account signed in (““…” is an
  administrator account – the family needs an account of its own.” – shared devices would get its rights, and nobody
  signs in to Tuttiphon with the family's account), and an account whose `pass_key()` another Navidrome account
  shares (““…” cannot get a stored password – please create a new account instead.”). `password` (or, without it, the
  one already stored – `user_password()`; neither → `400` “Please enter the password.”) must work in a ping
  (`400` “The password does not work: …”); it goes to `NAV_PASS_<ACCOUNT>` and counts as working
  (`auth.note_password()`). The account itself stays as it is. Entry, Deezer list and Deezer run as above; the answer
  has no `password`.
- `POST /api/notify/test` is the only endpoint in this section that is also open to users – but only with
  `person` set to their own person (otherwise `403`) and only to that person's topic (`topic`
  or the stored one): the administrator's topic or one another person uses → `403`, no topic → `400 "No topic
  entered."` (no fallback to the administrator's); without `person` only for admins. If notifications are off, it
  responds `400 "Notifications are turned off."` At most one attempt per 30 seconds and account (`400` “Please wait a
  moment – a test message has just gone out.”); the time is noted before the other checks, so a refused attempt
  counts too.
- `source` in `/api/paths/check`: `docker` (environment variable), `einstellung` (setting) or `standard` (default). Format of the entries in
  [`.env`](02-data-model.md#env--credentials) and [`accounts`](02-data-model.md#accounts).
- `/api/intel`: `audio` = `audio.stats()` over the **merged** features (`classify.song_features()`: own
  measurement + AI + band tags) – so `audio.moods` also counts “no vocals” and “acoustic” –, plus `total` (songs in the
  library). `ml` = `ml.stats()`: `{available, reason, analysed, errors, lastRun, open, current, vectors, styles,
  instruments, themes}`; `reason` says why the AI is not available (Essentia missing, models missing), `current` = songs
  analyzed with the current version (the rest still lack instruments, key, tempo and sound vector), `vectors` = songs
  with a sound vector, `styles` the up to 8 most frequent strongest styles per song as `[name, songs]`, `instruments`
  the up to 8 most frequent instruments (strength ≥ 0.2) as `[label, songs]`, `themes` the same for the offered
  themes (from their threshold). `moods` = `audio.MOODS` (ID → label). The response is cached via `_memoized()`; it is
  additionally recomputed as soon as `state/audio.json`, `state/ml.json`, `state/bands.json` or `state/lastfm.json`
  change. Calculation: [06 – Intelligence](06-intelligence.md). `bands` = `bandinfo.stats()`: `{artists, withTags,
  withSimilar, listenbrainz, deezer, lastRun}` – bands with data from any source, with tags, with similar bands, found
  by ListenBrainz (MusicBrainz ID) and by Deezer; `lastfm` = `lastfm.stats()`: `{artists, withTags, lastRun, key,
  rejected}` (`rejected`: Last.fm refused the stored key). Both are read with every request, outside the cache. `fingerprints` = `fingerprint.stats()`, read fresh with every request
  (not cached): `{available, why, enabled, songs, total, errors, open, lastRun, comparedAt, groups, extra}` – `songs` =
  songs with a fingerprint, `total` = songs in the library, `groups`/`extra` = recordings that are there more than
  once / files beyond the first copy ([06](06-intelligence.md#same-recording-twice-appfingerprintpy)).

## Notifications through the app

Each device registers itself (`lib/push.js`); the signed-in account always applies, never one sent along.

| Endpoint | Parameters | Response |
|---|---|---|
| `GET /api/push/key` | – | `{"available", "why", "key", "enabled"}` – whether the server supports it (package `cryptography`), its public key (base64url) for `pushManager.subscribe()` and whether notifications are turned on |
| `POST /api/push/subscribe` | Body `{"subscription": {endpoint, keys: {p256dh, auth}}, "origin", "replaces"}` (`replaces`: the previous push address, when the browser renewed it by itself) | `{"ok": true, "devices": n}` – remember the device for one's own account; the devices of administrators also get the notifications meant for them (the role when sending counts). `origin` (only `https://…`) is the target when the notification is tapped. The language of the request (`X-Lang`) is kept with the device: its notifications speak it. Push address of an unknown service or invalid keys → `400` |
| `POST /api/push/unsubscribe` | Body `{"endpoint"}` | `{"ok": true}` – only from one's own account |
| `POST /api/push/status` | Body `{"endpoint"}` | `{"known", "devices", "key"}` – whether this device is registered with one's own account, how many devices there are and the current public key (a device subscribed with another one gets nothing any more); a known device takes on the language of the request (`X-Lang`) – the interface asks after every change of language |
| `POST /api/push/test` | – | `{"ok": true}` or `{"ok": false, "error"}` – test message to one's own devices; at most one per 30 seconds, only when notifications are on |

## Songs & listening in

| Endpoint | Access | Parameters | Response |
|---|---|---|---|
| `GET /api/song` | signed in | `id` (song ID) | song row with `track`, `suffix`, `albumId`, `lyrics` (text or `null`), `playlists[{id, name, mix}]` and – with the AI sound analysis – `key`, `camelot`, `keyStrength`, `bpmSource`, `instruments`, `themes` |
| `GET /api/song/more` | signed in | `id` | `{"artist", "songs": [song row …]}` – up to 20 similar songs |
| `GET /api/song/journey` | signed in | `from`, `to` (song IDs) | `{"songs": [song row …]}` – the sound journey from one song to the other, both included |
| `POST /api/song/journey/keep` | own | body `from`, `to` | `{name, count}` – the same journey as a fixed playlist in Navidrome |
| `GET /api/sound/catalog` | signed in | – | `{"available", "instruments": [{id, label, songs}], "themesAvailable", "themes": [{id, label, songs}]}` – the 40 instruments of the AI with label in the page's language and the number of songs of the library that clearly contain them, the same for the nine offered themes (songs in which the AI hears the theme); `available` / `themesAvailable` = the AI has recognized instruments / themes at all (`ml.sound_catalog()`) |
| `GET /api/soundmap` | signed in (filtered) | – | the sound map: `{"state": "ready", "scale", "points": {id, x, y, band, title, world}, "bands", "worlds": [{id, name, icon}], "building"}` – otherwise `{"state": "preparing" \| "none" \| "few", "analysed", "needed"}` |
| `GET /api/soundmap/heard` | signed in | – | `{"ids": [song ID …]}` – the songs the account's person has played; `null` without a person of one's own. When the plays can't be read (Navidrome away, no stored password) → `400` with the reason |
| `POST /api/soundmap/area` | signed in (filtered) | body `ids` (the marked songs) | `{"like": [{id, title, artist}], "area": [band …], "songs", "bands"}` – the examples of a mix from this area and its biggest bands |
| `GET /api/stream` | signed in | `id`, `f=mp3` for browsers without Opus | audio from Navidrome (`stream`), otherwise `400` |

- **Song row** (`Library.describe()` + `rules._with_sound()`, also in `sample` of `/api/playlist`/`/api/preview` and
  `top` of `/api/artist`): `id`, `title`, `artist`, `artistId`, `album`, `year`, `cover`, `duration`, `genres`,
  `rating` (the account's own stars when the row comes from its own song list, the average stars from the shared one) and – if
  analyzed – `bpm`, `energy`, `moods`.
- `/api/song`: `synced` are the lines of synced lyrics `[[ms, text], …]` (from 3 lines on) from Navidrome's
  `getLyricsBySongId` – from the `.lrc` next to the file or embedded –, otherwise `null`; without a lyrics index,
  `lyrics` comes from there.
- `/api/song`: `playlists` are the active playlists visible to the account that aren't currently resting and that contain the
  song – for smart playlists in the pool of the rules, for mixes in the selection just written
  (`state/mixes.json`). `lyrics` comes from the lyrics index (`liedtext.text_of()`, without timestamps).
- `/api/song`, AI fields (`classify.song_details()`, each missing if unknown): `key` = key in Essentia's spelling
  (`"A minor"`, `"C# major"`), `camelot` = its code on the Camelot wheel (`"8A"`; A = minor, B = major, neighbours
  blend well), `keyStrength` = confidence 0–1; `bpmSource` = where `bpm` of the song row comes from: `"ai"` (the AI's
  tempo, its analysis windows agree) or `"measured"` (our own measurement); `instruments` = `[{id, label, strength}]`,
  the up to 5 strongest instruments (strength ≥ 0.1, strongest first; from about 0.2 an instrument is clearly there);
  `themes` = `[{id, label, strength}]`, the offered themes the AI hears in the song (from their threshold, strongest
  first).
- `/api/song/more` (“More like this”): pool of a radio starting from the song's band (the band's similar bands and –
  with sound vectors – bands that sound alike), with one's own person (`_default_person()` – the account's person, administrators without one the family's, otherwise the first person's: dislikes, kid-safe mode),
  without a minimum rating; ordered by `classify.rank_like()`: with sound vectors mainly by sound similarity to the
  song (songs without a vector after those that sound alike), plus arousal, mood and tempo, some randomness; at most
  3 songs by the band itself and 2 per other band, then shuffled. No playlist is created; “Keep as mix” in the
  interface creates a mix from this example song ([Interface](09-interface.md)).
- `/api/song/journey` (“Sound journey”): `JOURNEY_SONGS` = 25 songs from `from` to `to` – the plugin's path
  (`sonic.path()`, see [Intelligence](06-intelligence.md#for-navidrome-the-plugin-appsonicpy)), but in the view of
  one's own person (`_default_person()`, `who`): their dislikes, kid-safe mode only as their own profile says
  (`sonic._view(…, own=True)`; the plugin plays it safe for the whole family as soon as there is a child profile).
  A start or end hidden by kid-safe mode → `403`, an unknown song → `400`. Only for listening in.
- `POST /api/song/journey/keep` works the journey out again (it is the same as long as the library and the sound
  vectors are) and saves it as a fixed playlist in Navidrome, in the account's person's name – private, for the
  family public (`playlists.save_fixed()`, `_own_person(…, write=True)` as with the recap):
  “<prefix>Sound journey: <start> → <end>”, comment “From “…” by … to “…” by …, step by step in sound (Tuttiphon)”.
  A playlist of that name in this account already → `400`; an account without a person → `400 "Unknown person"`.
- `/api/soundmap` ([Intelligence](06-intelligence.md#sound-map-appsoundmappy)): columns instead of one object per song
  – `points.band` is an index into `bands` (the main artist), `points.world` into `worlds` (the first music world in
  their order that holds the band, `-1` none). Coordinates 0 … `scale`. It starts building a map if none is there or
  one is due (`soundmap.prepare()`) and answers `"preparing"` until the first is done (the page asks again);
  `"none"`: no songs analyzed by the AI, `"few"`: fewer than `needed`. Songs kid-safe mode hides from the account's
  person are left out.
- `POST /api/soundmap/area` (“Keep as mix” on the sound map): splits the marked songs (at most 100,000, unknown ids
  and songs kid-safe mode hides left out) into areas by sound – one per 25 songs (`MAP_PER_EXAMPLE`), 1 …
  `EXAMPLES_MAX` – and returns the song closest to each area's centre, a band only once while another one is at hand,
  and in `area` the 3 bands with the most songs in it (`AREA_BANDS`, then by name) – they name the mix.
  No playlist is created; the interface saves the mix like any other change. Nothing marked → `400 "Mark an area of
  the map first."`.
- `/api/stream`: fetches the audio via the admin account (`Navidrome.stream()`) and passes it through in chunks – the
  credentials stay on the server. The default is the original file (`format=raw`) with `Range` passed through
  (response `206` with `Content-Range`, seeking works); with `f=mp3` Navidrome transcodes to MP3 at 192 kbit/s (no seeking).
  The browser cannot fetch the rest of that form later, so a paused song may stand still for 15 minutes (`PAUSE`).
  Navidrome doesn't count this as a play – statistics, recap and taste stay untouched.
- Song IDs must match `^[A-Za-z0-9_-]{1,64}$` and be in the song list, otherwise `400 "This song no longer
  exists."`. **Kid-safe mode:** if the account's person has it on, all three respond with `403` for songs with
  explicit lyrics or songs tagged “explicit” (`web._child_blocked()`); administrators are exempt.

## Images & covers

| Endpoint | Access | Parameters | Response |
|---|---|---|---|
| `GET /img/<id>` | signed in | `<id>` = cover ID from Navidrome (album, `ar-…` for artists, `pl-…`), `s` = size | image (`image/webp`, `image/jpeg` or `image/png`), `Cache-Control: max-age=604800` |
| `GET /live/<id>` | signed in | `<id>` must start with `pl-`, `s` = size, `v` = version | playlist image, `Cache-Control: max-age=86400` |
| `GET /cover` | own | `id` (playlist), `style` (default `mosaik`) | designed cover as `image/jpeg`, `Cache-Control: no-store` |
| `GET /api/cover/styles` | signed in; with `id` own | `id` (playlist, optional) | `{"<style>": "<label>"}` – without Pillow only `album`; with `id` the styles for this playlist (`format` only for a format, [Covers](04-playlists.md#covers-appcoverspy)), someone else's playlist → `403` |
| `POST /api/cover/apply` | own | Body `{"id", "style"}` | `{"ok": true}` |
| `POST /api/cover/remove` | own | Body `{"id"}` | `{"ok": true}` |
| `POST /api/cover/upload` | own | Query `id`; body = raw image data (not JSON), at most 10 MiB | `{"ok": true}` |

- `/img/` fetches the image from Navidrome via the admin account (`getCoverArt`) and stores it in the cache under
  `state/cache/img/`; if the file there is older than 14 days, it is fetched again (if Navidrome is unreachable: the
  old image). `/live/` is for images that change: memory only (at most 200 entries),
  `v` is part of the key. Sizes are rounded to 64, 150, 300 or 600 (default 300). IDs must match
  `^[A-Za-z0-9_:.\-]{3,120}$`, otherwise `400 "invalid image ID"`. No image → `404` with an empty body.
  Both check only the sign-in, not whether the playlist or the album is visible to the account.
- `/cover` and `/api/cover/apply` render the image with `covers.render()`. `apply` uploads it via Navidrome's own API
  and records `cover = {style, sig, nid, at, rev, img}` in the playlist (`format` only for a format); `remove` deletes
  the image in Navidrome and the entry – for a format it leaves `{style: "none"}`, so its cover does not come back. `upload` detects the format from the first bytes (`covers.sniff()`: only JPEG, PNG, WebP; the
  `Content-Type` sent doesn't count) and stores `cover = {style: "eigenes", at, rev}`.
- Errors: unknown style → `400` (`/cover`: “Unknown cover style”, `/api/cover/apply`: “This style is not available
  here”; allowed are the styles from `covers.available_styles()`); playlist not in Navidrome yet → `400` “The
  playlist is not in Navidrome yet – apply first, then set the cover.”; no usable image → `400`.
  When covers are renewed automatically: [04 – Playlists](04-playlists.md).

## Navidrome plugin

The Tuttiphon plugin for Navidrome (`navidrome-plugin/`, [Operations](08-operations.md#navidrome-plugin)) asks these
endpoints. They do not use a session: the plugin sends its own key as `Authorization: Bearer tp_…` – checked before
the sign-in, also in setup mode (after the host check); a wrong key counts toward a lockout like a password (30 per
address in 10 minutes, `429` then) – the right key always passes. Without a key or with a wrong one: `401` “The key of the Navidrome plugin is wrong …”.
Song ids are Navidrome's; what may come and how it is chosen: [Intelligence](06-intelligence.md#for-navidrome-the-plugin-appsonicpy).

| Endpoint | Parameters | Response |
|---|---|---|
| `GET /api/sonic/similar` | `id` (song), `count` (1–500, default 50), `user`? | `{"songs": [{"id", "title", "artist", "album", "durationMs", "similarity"}], "ms"}` – songs that sound like it (Instant Mix, song radio, `getSonicSimilarTracks`) |
| `GET /api/sonic/artist` | `id` (artist) or `name`, `count`, `user`? | `{"songs": …}` – artist radio |
| `GET /api/sonic/album` | `id` (album) or `name` + `artist`, `count`, `user`? | `{"songs": …}` – songs like the album, not from it |
| `GET /api/sonic/artists` | `id` or `name`, `count` (1–200, default 20) | `{"artists": [{"id", "name"}], "ms"}` – similar bands, never the band itself |
| `GET /api/sonic/path` | `from`, `to` (songs), `count` (2–200, default 25) | `{"songs": …}` – both ends included (`findSonicPath`); without any sound for one of the two songs the first half comes from the similar songs of the start, the second from those of the end; empty only when one of the two songs is unknown |

`user`: the account asking (Navidrome says it from 0.65 on, not with its `sonicSimilarity` questions) – the answer is then
for its person, or for the family if no person has the account or it is blocked. Without it Tuttiphon recognizes the one
listening from the plays. Unknown song or band: an empty list. Another `<what>`: `400`.

`POST /api/sonic/listen` (the plugin as Navidrome's scrobbler, no `X-Tuttiphon` header needed – the key is the
protection): body `{"event": "start" | "play" | "report", "user", "id", "time"?, "position"?, "state"?, "player"?,
"duration"?}` – `time` (Unix seconds) only for `play` (when the song started or, depending on the player, ended; older
than 120 days or more than an hour ahead: `{"ok": false}`), otherwise the time of arrival; `position` and `duration` (the song's length) in seconds
(0–86,400), `state` one of `starting`, `playing`, `paused`, `stopped`, `expired`. `{"ok": true}` – the same play once
more (Navidrome retrying) is kept once; `{"ok": false}` and nothing kept for an account without a person in Tuttiphon
or blocked by an administrator (`accounts.<account>.role: "none"`, `listen.allowed()` – the family's account, which can
never sign in, is kept like any other) and for a `start` further than 15 s into the song (the same play going on); an unknown event,
an empty, unprintable or longer than 100 characters user, an empty song: `400`; another
`POST /api/sonic/<what>`: `404`. What happens with it: [Playlists](04-playlists.md#mixes-that-learn-appfeedbackpy).

| Endpoint | Access | Parameters | Response |
|---|---|---|---|
| `GET /api/plugin` | admin | – | `{"key": bool, "keyAt", "lastCall", "calls", "lastFor", "lastForAt", "lastGuess", "vectors", "live": {"lastEvent", "events", "accounts"}, "queue": [{"name", "songs", "heard"}], "file": bool, "version"}` – `lastCall`/`calls` and `live` since Tuttiphon started (memory only; times with time zone), `lastFor`: the name of the person the last answer with similar songs was for – the family's name when it was unclear who asks, `null` when it was unclear and there is no family (an answer for everyone), `lastForAt`: when (other requests – covers, biographies – are for nobody), `lastGuess`: that person was a guess from the plays, `queue`: per person with at least 100 songs from the smart queue in the last eight weeks the share not skipped (0–1; worked out in the background, at first empty), `file`: the plugin file is part of this installation |
| `POST /api/plugin/key` | admin | `{}` | `{"key": "tp_…"}` – a new key, shown once (only its SHA-256 is stored in `state/plugin_key.json`); the old one stops working |
| `POST /api/plugin/key/remove` | admin | `{}` | `{"ok": true}` |
| `GET /plugin/tuttiphon.ndp` | admin | – | the plugin as a download (`application/octet-stream` – with `application/zip` browsers save it as `tuttiphon.ndp.zip`; it is a zip inside all the same, as every `.ndp`); `404` if this installation has none |
