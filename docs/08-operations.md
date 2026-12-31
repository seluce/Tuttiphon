# 08 – Operations

This chapter describes how Tuttiphon runs on the PC and in the Docker container, where it stores its files, and how to
update it (version, changelog, release) and back it up. It also explains what happens when two instances are running,
and how to find errors (history, logs, server log).
The internal structure of the process is described in [Architecture](01-architecture.md), the content of the data files
in [Data model](02-data-model.md).

## Requirements

| Component | used for | on the PC | in the Docker image |
|---|---|---|---|
| Python 3 | server and runs (standard library only) | system package | `python:3.12-slim` |
| `ffmpeg`, `ffprobe` | Opus conversion, sound analysis, reading tags of new files | install | included |
| Pillow | designed playlist covers; without Pillow there are only “Album cover” and your own pictures | optional (`python3-pil`) | `pillow==13.0.0` |
| mutagen | conversion to AAC, tags with several values and the embedded cover in Opus files, evening out loudness; without it conversion to Opus still works | optional (`python3-mutagen`) | `mutagen==1.48.1` |
| cryptography | notifications through the app; without it only ntfy | optional (`python3-cryptography`) | `cryptography==51.0.1` |
| DejaVu Sans Bold | font on designed covers; if it is missing, Pillow uses its default font | optional | `fonts-dejavu-core` |
| WenQuanYi Micro Hei (or Noto Sans CJK), Loma | the same for Chinese, Japanese, Korean and Thai names; if they are missing, these characters are left out | optional | `fonts-wqy-microhei`, `fonts-tlwg-loma-ttf` (about 6 MB) |
| Essentia (`essentia-tensorflow`, NumPy) and the AI models | AI sound analysis; without them the AI stays off, everything else works | usually not installed (models: `python3 app/ml_worker.py --download models`) | `essentia-tensorflow==2.1b6.dev1389`, `numpy==2.5.5`, models in `/app/models` |
| `fpcalc` (Chromaprint) | audio fingerprints for “Same recording twice” in Check library; without it the check stays off (“not installed”) | optional (package `libchromaprint-tools`, or `TUTTIPHON_FPCALC` = path of the program) | `libchromaprint-tools` |
| Node.js ≥ 22.15 with npm | building the interface (`npm run build`) | only for building | only in the build stage |
| `curl`, `xdg-open` | `tuttiphon.sh`: is a server already running? open the browser | for `tuttiphon.sh` | `curl` for the health check |
| music folder, Navidrome | reading and writing files, API | mount of the NAS share, e.g. via NFS (`TUTTIPHON_BASE`) | volumes, network |

## Running on the PC

### Starting with `tuttiphon.sh`

`./tuttiphon.sh` without arguments:

1. changes to the project folder, reads the optional file `dev.local.env` there (not in Git; e.g.
   `TUTTIPHON_BASE=/path/to/navidrome-folder`, `TUTTIPHON_TEST_USER=<account>`) and sets
   `TUTTIPHON_DATA=<project>/data` (only if it is not set yet). Without `TUTTIPHON_BASE`, the folder above the project
   folder counts as the Navidrome folder,
2. queries `http://127.0.0.1:8765/api/config`. If a server already answers there, the script only opens the browser
   and exits,
3. builds the interface if needed (see below),
4. starts `python3 tuttiphon.py serve --port 8765`. The server binds to `127.0.0.1` and opens the browser after
   0.8 s.

Without an administrator password there is no sign-in on the PC: whoever opens `http://127.0.0.1:8765` is
administrator. Once one is set under Settings → Users & permissions, sign-in is turned on on the PC as well – see
[Security](07-security.md).

The script passes all other calls on to `tuttiphon.py` (`./tuttiphon.sh run …`). Options and exit codes:
[Command line](01-architecture.md#command-line).

### Building the interface

`tuttiphon.sh` builds the interface only when started without arguments, as follows:

- If `web/index.html` exists and nothing in `frontend/`, `package.json`, `package-lock.json` or
  `vite.config.js` is newer, it builds nothing.
- Without `npm`, an existing build stays in use. If there is none, the script aborts with “Tuttiphon: the interface
  needs Node.js (npm run build).”
- If `node_modules/` is missing or `package-lock.json` is newer than `node_modules/.package-lock.json`,
  `npm ci --no-audit --no-fund` runs first.
- Then `npm run build` (Vite builds `frontend/` into `web/`).

By hand: `npm ci` once, then `npm run build` or `npm run watch`. If the build is missing, the server answers `/`
with HTTP 503 and a note to build the interface. Structure of the frontend: [Interface](09-interface.md).

### Menu entry

`./tuttiphon.sh install-launcher` creates `~/.local/share/applications/tuttiphon.desktop`. Name “Tuttiphon”, icon
`multimedia-player`, `Exec` runs `tuttiphon.sh` in the project folder with `bash`, `Terminal=false`. A server started
this way has no visible terminal; its output cannot be seen (the logs of the runs are still written to `logs/`).

### Directly with `python3`

`python3 tuttiphon.py …` without `tuttiphon.sh` works as well. The data folder is then also `data/` in the project
folder (created if it is missing – never the project folder itself). `dev.local.env` is not read, so `TUTTIPHON_BASE` falls back to the folder **above the project folder**
unless it is set in the environment. The default music
folder then points nowhere (unless the storage locations are set with absolute paths in the settings; relative paths
are also resolved relative to `TUTTIPHON_BASE`). So set it beforehand:

```bash
TUTTIPHON_BASE=/path/to/navidrome-folder python3 tuttiphon.py run playlists --dry-run
```

### Scheduled runs without the interface

`tuttiphon.py run` is meant for cron or a systemd timer, for example:

```bash
# crontab -e: update everything every morning at 04:00
0 4 * * * /path/to/Tuttiphon/tuttiphon.sh run >/dev/null 2>&1
```

If a server or another instance is currently working on a run, `run` does not start: it prints “✕ Another Tuttiphon
instance (PC or Docker) is working right now – please try again later.” and exits with code 1 (see
[Multiple instances](#multiple-instances)). A running server does the daily refresh on its own anyway
([Schedule](01-architecture.md#the-schedule-daily_loop)).

### Stopping

In the terminal with Ctrl+C. `SIGTERM` (e.g. `kill <pid>` or `docker stop`) has the same effect: if a run is in
progress, `tuttiphon.py` cancels it (“Canceling the running task “<name>”, saving its progress …”) and waits up to
20 s for it to save its progress; then the process ends with “Shut down.” in the server log, also when Navidrome still
owes an answer. `tuttiphon.py run` (cron, systemd) stops the same way, with exit code 1. Otherwise, look up the
process ID via the port and stop exactly that process:

```bash
ss -ltnp | grep :8765      # shows users:(("python3",pid=12345,…))
kill 12345
```

Do not use `pkill -f`/`pgrep -f` with a pattern like `tuttiphon`: it also hits your own shell if its command line
contains the pattern.

## Docker

### The image (`Dockerfile`)

The ready-made image `ghcr.io/seluce/tuttiphon` is built by GitHub Actions (`.github/workflows/docker.yaml`) when a
release is published on GitHub – tags: the version number (e.g. `1.0.0`) and `latest`, for `linux/amd64` only.
`latest` moves only when the tag is GitHub's newest release (`gh api repos/…/releases/latest` – never a pre-release or
a draft); a pre-release, or an older version built again by hand, gets only its version tag. The workflow only builds
from a version tag that matches `VERSION` in `app/version.py` (with or without a leading `v`); a manual run (“Run
workflow”) must also be started from such a tag, otherwise it stops with an error. The version reaches the shell steps
via `env:` (not inserted into the script text), and the `concurrency` group `docker-image` lets only one build run at
a time (a running one is not canceled). It builds with `MODELS_REQUIRED=1`, so a published image never lacks the AI
models. Building it yourself uses the same `Dockerfile` (see [Updates](#updates)).

**Publishing the first time:** GitHub creates the package `tuttiphon` as **private** with the first push. Set it to
public once (package settings on GitHub → “Change visibility”), otherwise `docker compose pull` asks for a sign-in. And
run the workflow “AI models copy” once (Actions → “Run workflow”), while essentia.upf.edu answers: only then is there a
copy the build can fall back on. As long as it is missing, every image build on GitHub warns about it.

The image is built in two stages:

1. **Build stage `ui`** (`node:26-slim`): copies `package.json`, `package-lock.json`, `vite.config.js`, runs
   `npm ci`, copies `frontend/` (including `svelte.config.js`, which compiles every component with runes) and runs
   `npm run build`. Result: `/src/web`, with `third-party-licenses.md` – the licenses of the bundled packages, which
   the minified files no longer carry (`build.license` in `vite.config.js`).
2. **Runtime** (`python:3.12-slim`): installs `ffmpeg`, `curl`, `tzdata`, `fonts-dejavu-core`, `fonts-wqy-microhei`,
   `fonts-tlwg-loma-ttf`, `libchromaprint-tools`
   (`fpcalc` for the audio fingerprints), Pillow 13.0.0, mutagen 1.48.1, cryptography 51.0.1, NumPy 2.5.5 and
   `essentia-tensorflow` (AI sound analysis, about 700 MB extra in the image). In a layer of its own, only
   `app/ml_worker.py` goes into the image first and downloads the AI models (`python3 app/ml_worker.py --download
   /app/models`, about 30 MB, with checksums) – so they are not downloaded again on updates. Each file gets three
   attempts with pauses of 10 and 30 s (`WAITS`); if essentia.upf.edu does not answer even then, the remaining files
   come from the copy in the pre-release `ai-models-v1` of the repository (`MIRROR`, one zip, the same checksums;
   made once by hand with the workflow “AI models copy”, `.github/workflows/models.yaml`; `TUTTIPHON_MODELS_MIRROR`
   overrides the address, empty = no copy). If the download fails,
   a build of your own still finishes (note “⚠ AI models not loaded …” in the build log); the AI sound analysis then
   reports “AI models missing”. With the build argument `MODELS_REQUIRED=1` (the published image) the build stops
   instead. After that the build copies `tuttiphon.py`, `CHANGELOG.md` (for `GET /api/changelog` and “What’s new?”),
   `LICENSE`, `THIRD-PARTY-NOTICES.md`, `app/`, the built folder `web/` and – if it was built – the
   [plugin](#navidrome-plugin) to `/app` and makes everything there readable for everyone (`chmod -R a+rX /app`). Node,
   `frontend/` and `node_modules/` are not in the finished image.

| Entry | Value |
|---|---|
| Environment | `TUTTIPHON_DOCKER=1`, `TUTTIPHON_DATA=/config`, `TUTTIPHON_BASE=/nas`, `TUTTIPHON_MODELS=/app/models`, `TZ=Etc/UTC`, `HOME=/tmp`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONUNBUFFERED=1` |
| Folders | `/config`, `/music`, `/archive` and `/backup` are created; `/config` is writable for everyone in the image (`chmod 777`); `/app/models` with the AI models |
| `USER` | `1000:1000` – the image doesn't run as root by default; `user:` in `docker-compose.yaml` overrides it |
| `VOLUME` | `/config` (music folder, archive and backups are mounted via `docker-compose.yaml`) |
| `EXPOSE` | `8765` |
| `HEALTHCHECK` | every 60 s `curl -fs -o /dev/null http://127.0.0.1:8765/login.html`, timeout 5 s, start period 60 s |
| `CMD` | `python3 tuttiphon.py serve --host 0.0.0.0 --port 8765 --no-browser` |

`.dockerignore` lets only `Dockerfile`, `tuttiphon.py`, `CHANGELOG.md`, `LICENSE`, `THIRD-PARTY-NOTICES.md`, `app/`,
`frontend/`, `package.json`, `package-lock.json`, `vite.config.js` and `navidrome-plugin/dist` into the build context,
without `__pycache__` and `node_modules`. Data, credentials and a build from the PC thus never get into the image.

### `docker-compose.yaml`

| Key | Value in the template | Meaning |
|---|---|---|
| `image` | `ghcr.io/seluce/tuttiphon:latest` | the ready-made image; a version number instead of `latest` stays on that version. Building it yourself: `build: .` with `image: tuttiphon:local` instead (noted in the template; `release/` from `npm run release` has it switched already, with `pull_policy: build`) |
| `container_name` | `tuttiphon` | |
| `restart` | `unless-stopped` | restart after a crash and after a NAS reboot |
| `init` | `true` | an init process as PID 1 (clean shutdown, subprocesses such as `ffmpeg` are cleaned up) |
| `stop_grace_period` | `30s` | how long `docker stop` waits after `SIGTERM` before killing the container – time for Tuttiphon to cancel a running run and save its progress (up to 20 s, see [Stopping](#stopping)) |
| `hostname` | `tuttiphon` | fixed identifier of the instance (`docker:tuttiphon`, see [Multiple instances](#multiple-instances)); without it, every newly created container – e.g. after an update – would get a new identifier (the notice “Tuttiphon is running twice” still recognizes it by the installation ID) |
| `user` | `"1000:1000"` | UID:GID that Tuttiphon runs as – the owner of the music files (`ls -n` in the music folder shows the numbers); overrides the image's default `USER 1000:1000` |
| `ports` | `8765:8765` | interface at `http://<NAS-IP>:8765` |
| `logging` | `json-file`, `max-size 10m`, `max-file 3` | container output at most 30 MB (Tuttiphon has its own logs in `config/logs/`) |
| `mem_limit` | `2g` | upper limit; with 25,000 songs in operation about 450–700 MB, during the night analysis with the AI up to about 1.8 GB. Raise it for a larger library, e.g. `3g` from about 50,000 songs, `4g` for 100,000 (see [Memory and CPU](#memory-and-cpu)) |
| `volumes` | see below | |
| `environment` | `TZ`, `NAV_URL` (example `http://192.168.1.10:4533`), `MUSIC_DIR=/music`, `ARCHIVE_DIR=/archive`, `BACKUP_DIR=/backup` – no password: it is set in the browser at the first start ([below](#first-start-administrator-password)); optional (listed in [Installation → Configuration](installation.md#configuration)): `NAV_ADMIN_USER`, `NAV_ADMIN_PASS`, `NAV_PUBLIC_URL`, `LASTFM_API_KEY`, `TUTTIPHON_TRUSTED_PROXIES` (example `172.16.0.0/12`, see [Reverse proxy](#reverse-proxy-https)) | all variables: [Environment variables](01-architecture.md#environment-variables) |

Values set in `environment` take precedence over `/config/.env`, and the interface cannot change them (the fields are
locked). Empty values such as `NAV_ADMIN_PASS: ""` do not count; then the `.env` applies.

### Volumes

| In the container | Content | Template | Note |
|---|---|---|---|
| `/config` | data folder: `config.json`, `.env`, `state/`, `logs/`, `backup/`, `sicherungen/` | `./config` (next to `docker-compose.yaml`) | must be writable for `user:` |
| `/music` | the music folder Navidrome reads (`MUSIC_DIR`), containing the playlist folder `00_SmartPlaylists/` | `/path/to/music` (to change) | Navidrome scans it. Tuttiphon writes playlists, lyrics, Opus and cover files there, and the instance status and run lock in the hidden folder `00_SmartPlaylists/.tuttiphon/`. Enter the admin access under Settings → Navidrome after the first start |
| `/archive` | archive of the originals after conversion to Opus/AAC (`ARCHIVE_DIR`) | `/path/to/music-archive` (to change) | an existing folder, writable for `user:`, **outside the music folder**. Tuttiphon never creates it: if it is missing (not mounted) or not writable, the conversion with “original to the archive” converts nothing and says why. It may be on a different volume from the music: `opus.copy_to_archive` copies as `.…part`, checks the size, has the copy written to the disk and renames it; only then the new file takes the place of the original. When it is full, no further songs are converted |
| `/backup` | daily backups (`BACKUP_DIR`) | `./backups` (next to `docker-compose.yaml`) | create beforehand, writable for `user:`; better a folder on a different disk |

The image also sets `TUTTIPHON_BASE=/nas`. It only matters for defaults and relative paths: without `MUSIC_DIR` the
music folder is `/nas/Music` (without `ARCHIVE_DIR` the archive `/nas/Archiv`), and relative paths for the music
folder and the backup folder refer to `/nas`. The template sets all three folders with absolute paths, so `/nas` plays
no role there.
Installations that mount the whole Navidrome folder at `/nas` (e.g. with `MUSIC_DIR=/nas/Music`) work as well.
If the music is on another device, an NFS volume works (example in [Installation](installation.md#music-on-another-device)).

Navidrome must see the playlist folder as part of its library. The folder name must be the same for Tuttiphon and
Navidrome ([Architecture](01-architecture.md#what-tuttiphon-creates-and-changes-in-navidrome)).

### Users and permissions

- Tuttiphon runs as the `user:` from the compose file (without `user:` as `1000:1000` from the image, never as root).
  New files belong to this user. Find the UID/GID on the NAS with `id <user>` or `ls -n` in the music folder.
- A mounted folder keeps the NAS permissions; `chmod 777` from the image has no effect there. So create the folder for
  `/config` beforehand and give `user:` write access. Otherwise the start ends with “The data folder /config is not
  writable …” (code 2), and `restart: unless-stopped` restarts the container over and over. The same goes for the files
  in it: “… cannot be read …” after they were copied or unpacked as another user.
- `user:` needs read and write access to the music folder (`/music`), the archive (`/archive`) and the backup folder
  (`/backup`).
- Tuttiphon creates the shared folder `<playlist-folder>/.tuttiphon/` with permissions `0777`, the files in it with
  `0666`. That way the PC (via NFS) and the container can both write to it even when they run as different users.
  Because everyone may write there, Tuttiphon never follows links in it
  ([Shared folder](#shared-folder-of-the-instances)).
- New Opus/AAC files and archive folders belong to the user Tuttiphon runs as (`user:`). If the setting `opus.owner`
  is set (`UID:GID`; default empty), Tuttiphon applies it via `chown` –
  this only works with sufficient permissions; otherwise the owner silently stays as it is.

### Memory and CPU

| Part | Memory | CPU |
|---|---|---|
| Server at rest | about 450–700 MB with 25,000 songs, AI results and four accounts; less without AI data (the results take about 75 MB in memory, the sound vectors come on top) and with fewer accounts in use (about 10–20 MB per song list, released after 6 hours without use). About 1.5–2 GB with 100,000 songs. For a moment up to about 100 MB more, e.g. when the AI results are read again after a save of the run (once, even with parallel requests) | low at rest. Opening the playlists the first time after a start or a new song list takes a few seconds (on a small NAS longer; the rules and bands of all music worlds are evaluated once per song list and shared with the account lists); the sound analysis uses `analysis.workers` simultaneous ffmpeg calls with `nice 10` (0 = half the number of cores) |
| AI sound analysis | about 850 MB extra, only while the analysis process runs (TensorFlow and models; freed again afterwards) | separate process with `nice 10`, bound to at most `analysis.mlThreads` cores (default 2) |
| Audio fingerprints | while the `analyse` step works on them, about 2–3 × the size of `state/fingerprints.json` extra (about 70 MB for 22,000 songs: the file, the comparison, saving) – given back afterwards | `analysis.workers` simultaneous `fpcalc` calls with `nice 19`; comparing 22,000 songs takes about 10 s |
| Night analysis (worst case) | server as above plus the AI process and the fingerprint comparison – with 25,000 songs about 1.5–1.8 GB of the 2 GB of the template | |

The template limits the container with `mem_limit: 2g`. That is enough for about 25,000 songs; with 100,000 the first
preparation after a start alone can exceed it, and the kernel then ends the server (exit code 137). For a larger library
raise it, e.g. to `3g` from about 50,000 songs and `4g` for 100,000. If memory runs out and the analysis process crashes,
Tuttiphon restarts it; after four crashes in a row the AI stops for this run (“… keeps crashing (not enough
memory?) …”) – the server itself is not affected, because it never loads TensorFlow and the analysis process offers itself to
the system first when memory runs out. The big first pass is done by the
night analysis (default 01:00–05:00), so that Navidrome stays smooth during the day
([Maintenance](05-maintenance.md#night-analysis)). One song takes a few seconds on the NAS; the first pass over the
whole library spans several nights.

### First start: administrator password

The container starts with `--host 0.0.0.0`, so it never runs without sign-in. The password of the
[local administrator](07-security.md#local-administrator) – Tuttiphon's own administrator account, the way in when
Navidrome cannot be reached – is set in the browser at the first start; the template `docker-compose.yaml` contains
none:

1. Without any administrator password the server starts in [setup mode](07-security.md#setup-mode) and writes a
   one-time setup code to the container log (`docker logs tuttiphon`, or the log of the container in the Docker app of
   the NAS): “No administrator password yet – open Tuttiphon in the browser and set it with the setup code.” and on a
   line of its own “Setup code: XXXX-XXXX  (also in setup-code.txt in the data folder)” – search the log for
   “Setup code:”. The same code is in `/config/setup-code.txt` (`./config/setup-code.txt` next to
   `docker-compose.yaml`); it stays the same across restarts and is written to the log again at every start and
   whenever the setup page is opened (at most every 2 minutes, `localadmin.remind()`), so it is near the end of the log.
   The setup page explains both places.
2. `http://<NAS-IP>:8765` shows the setup form: setup code, new password (at least 8 characters) twice. Afterwards the
   browser is signed in as local administrator, only a hash of the password is kept (`/config/state/admin_password.json`),
   and `setup-code.txt` is gone. The code proves that whoever sets the password has access to the server – otherwise
   the first stranger to open the page would become administrator.
3. Changing it later: Settings → Users & permissions, card “Local administrator” (current password, new one twice).
   Forgotten: delete `config/state/admin_password.json` – within about 10 s Tuttiphon waits for the setup again and
   logs a new code. User-facing description: [Installation](installation.md#installation).

The password is only ever set in the browser; nothing in `environment` or `/config/.env` sets it. In setup mode the
health check stays green: `/login.html` is public.

### Setup

1. Create a project folder on the NAS (e.g. `/volume1/docker/tuttiphon`) and put the template `docker-compose.yaml`
   into it. To build the image yourself instead, the files from `.dockerignore` go there as well (or the contents of
   `release/`, see [Updates](#updates)); Node on the NAS is not needed.
2. In `docker-compose.yaml`, adjust the lines marked `CHANGE`: `user:`, the music folder and the archive, `TZ` and
   `NAV_URL`. A password doesn't go there (step 5).
3. Create the folders for `/config` (`./config`), `/backup` (`./backups`) and the archive beforehand and give `user:`
   write access – a folder that Docker creates for a missing bind mount belongs to `root:root`, and the container
   then ends with code 2 and restarts over and over. In the project folder, with the numbers from `user:`:
   `mkdir -p config backups /path/to/music-archive && chown 1000:1000 config backups /path/to/music-archive`.
4. Start the project: `docker compose up -d` (pulls the image; building it yourself: `docker compose up -d --build`).
   UGREEN: Docker → Project → Create; Synology: Container Manager → Project → Create.
5. Open `http://<NAS-IP>:8765`: the sign-in page asks for the **setup code** and the new password of the local
   administrator ([above](#first-start-administrator-password)); the code is in the container log and in
   `config/setup-code.txt`. On a new installation the **setup assistant** opens next: it checks the connection to
   Navidrome (enter the admin access there if it is not in the compose file) and asks step by step what Tuttiphon
   should do – conversion (off until you choose it), lyrics, the sound analysis, Deezer stars, what runs by itself.
   Nothing but the connection is saved before “Finish”, and nothing runs by itself until then or until the first person is
   there; a first run only starts if you ask for it. Skipped or closed, it is under Settings → General
   ([Interface](09-interface.md#setup-assistant)). An update doesn't bring it back – the settings stay as they are.

### Reverse proxy (https)

For https, put a reverse proxy in front (e.g. pointing to `http://<NAS-IP>:8765`) – notifications through the app need
it. Then also set `TUTTIPHON_TRUSTED_PROXIES` in `environment` (or in `/config/.env`): the address from which the
proxy connects to Tuttiphon, comma-separated for several, e.g. `192.168.1.10` – as narrow as possible ([Security](07-security.md#behind-a-reverse-proxy)).

- Only then does the sign-in lockout count each person's own address (from `X-Forwarded-For`). Without it, every
  request seems to come from the proxy: failed attempts of strangers then also block sign-in for everyone at home.
- Sign-ins via https (`X-Forwarded-Proto: https`) get a session cookie with `Secure` – the browser never sends it
  unencrypted.
- The proxy must append the client address to `X-Forwarded-For` and set `X-Forwarded-Proto`. Name it as narrowly as
  possible: whoever connects from a listed address can claim any address.
- Compression needs no setting in the proxy: Tuttiphon sends pages, scripts and JSON compressed with gzip itself
  (with `Vary: Accept-Encoding`); the proxy passes them on as they are.

Details: [Security](07-security.md#behind-a-reverse-proxy).

## Storage locations

### Data folder

`TUTTIPHON_DATA`, otherwise always `data/` in the project folder – never the project folder itself (otherwise backups
with credentials could end up in Git). On the PC `tuttiphon.sh` sets `<project>/data`, in the container it is
`/config`. At startup, `config.ensure_dirs()` creates the folder with `state/`, `logs/` and `backup/`, checks with `.schreibtest` whether the folder and `state/` are writable, and sets `.env`,
`state/secret`, `state/admin_password.json` and `state/sessions.json` to permissions `0600` (if that fails, e.g. because
of a different owner, Tuttiphon runs anyway). If `config.json` or one of
these four cannot be read, the start ends with a message (code 2); other files and folders it has no access to are named
in the server log (`config.locked_files()`).

### Music, playlists, archive – `config.paths()`

For each of the three folders: **environment > settings > default**.

| Folder | 1. Environment | 2. Setting | 3. Default | a relative path refers to |
|---|---|---|---|---|
| Music | `MUSIC_DIR` | `settings.paths.music` | `<TUTTIPHON_BASE>/Music` | the Navidrome folder `TUTTIPHON_BASE` |
| Playlists | `PLAYLIST_DIR` | `settings.paths.playlists` | `<music>/00_SmartPlaylists` (`config.DEFAULT_PLAYLIST_DIR`) | the music folder |
| Archive | `ARCHIVE_DIR` | `settings.paths.archive` | `Archiv` | the folder above the music folder |

```json
"paths": { "music": "/volume1/music", "playlists": "00_SmartPlaylists", "archive": "music-archive" }
```

Empty values (`""`) mean “not set”. The settings validation rejects relative paths containing `..`.

In addition: the playlist folder is always **inside the music folder**. If the setting points elsewhere,
`playlists.playlist_dir()` writes to `<music>/00_SmartPlaylists`, because that is the only place where Navidrome
reads the playlists. If another playlist folder is set, the next run creates all playlists anew there and removes the old ones, in
Navidrome too ([Playlists](04-playlists.md#playlist-folder)) – offline copies in the music apps are downloaded again. The archive, on the contrary, must lie **outside the music folder** (neither the music folder
itself nor a folder inside it – the originals there would be converted again): the settings validation refuses it
(`config.archive_in_music()`), and if the environment sets such an archive, the conversion does not run.

Under Settings → Storage locations, the interface shows for each folder its path, its source (`docker` = from the
environment, `einstellung` = from the settings, `standard` = default) and whether it exists and is writable
(`config.paths_info()`). `POST /api/paths/check` checks new values before saving, including whether the playlist
folder is inside the music folder (`insideMusic`) and the archive is not (`archive.insideMusic`; such an archive is
answered with an error).

### Shared folder of the instances

Instance status files and the run lock are not in the data folder, but in a folder that all instances can see
(`instances.shared_dir()`):

1. `TUTTIPHON_SHARED_DIR`, if set (`tools/testserver.sh` sets `<work-dir>/shared`; also useful when the disks of the NAS should
   sleep: the status file is written every minute – with a folder on an SSD they stay quiet),
2. otherwise `<playlist-folder>/.tuttiphon/` (the playlist folder as determined by `playlists.playlist_dir()`),
3. if this folder cannot be created or is not writable (or the settings cannot be read):
   `state/` in the data folder.

The folder is created when needed (permissions `0777`) and determined anew at most once a minute. Navidrome does not
read hidden folders as music or playlists.

Everyone may write into this folder, so Tuttiphon never follows a link there: if `.tuttiphon/` itself is a symlink,
it falls back to `state/`; the permissions are set through the opened folder and the opened files (`fchmod`), never
via the path; `task.lock` is opened with `O_NOFOLLOW`, a link in its place is removed first; status files are
written with `write_atomic()` (`O_EXCL | O_NOFOLLOW`). Status files that are broken (e.g. `ts` not a number) are
skipped.

## Updates

**On the PC:**

1. Stop the running Tuttiphon. Otherwise `tuttiphon.sh` only opens the browser to the old version that is still running.
2. Replace the files (e.g. `git pull`).
3. Start `./tuttiphon.sh`. The script rebuilds the interface if the sources are newer, and runs `npm ci` if
   `package-lock.json` has changed.

**Version and changes:** The program version is in `app/version.py` (`VERSION`). Between releases it is the last
released version with `+dev`, and new items are collected in `CHANGELOG.md` under `## Unreleased` (`npm run release`
then marks the folder as not released; the image workflow never builds such a version). For a release the version is
set and the section becomes `## <version>` – without a date – with items `- …`; if `docker-compose.yaml` has to be replaced during the update, this is stated there explicitly. The version
appears in the first line of the [server log](#server-log), in `GET /api/status` (`version`, also for users)
and under Settings → General → “About Tuttiphon”; there, “What’s new?” shows administrators the last five
sections (`GET /api/changelog`). It has nothing to do with the version of the configuration (`CONFIG_VERSION`, below).

**Docker with the ready-made image:** in the project folder `docker compose pull && docker compose up -d` (or, in the
Docker app of the NAS, pull the image and recreate the project). `/config` is kept. A version number instead of
`latest` in `image:` stays on that version.

**Docker, building it yourself:** `npm run release` builds `release/` with exactly the files for the server
(`tools/release.sh`: fixed list – `frontend/` goes in as a whole without `node_modules`, like `COPY frontend` in the
`Dockerfile`, so `svelte.config.js` is never missing –, the built plugin `navidrome-plugin/dist/tuttiphon.ndp`, `LICENSE` and
`THIRD-PARTY-NOTICES.md`, `docker-compose.example.yaml`
from the template switched to `build: .` with `image: tuttiphon:local` and `pull_policy: build`, and a `README.txt`
with date, Git state, the lines marked `CHANGE` including `user:` and `TZ`, the folders to create for `user:` before
the first start, and the section of the current version from `CHANGELOG.md`). Beforehand, the script
checks the following and aborts on any error: `VERSION` from `app/version.py` present, `CHANGELOG.md` has a section
`## <VERSION> …`, `py_compile` for `app/*.py` and `tuttiphon.py`, translations complete, interface and
Python tests green, interface builds without errors and without warnings – the build log must contain neither “warn” nor
Svelte's own warnings, which don't say “warn” (lines with `vite-plugin-svelte`, `a11y` or `(!)`) –, the
[plugin](#navidrome-plugin) builds (only a warning without Go and TinyGo: the release then has no plugin file). The logs
of these checks go into a private temporary folder
(`mktemp -d`, `tuttiphon-release.XXXXXX` under `$TMPDIR` or `/tmp`); an error message names the log file. Copy the content except `first-install/` into the project folder (your own `docker-compose.yaml` or `.yml`
stays – the release names its template `docker-compose.example.yaml` on purpose: Docker Compose prefers a
`docker-compose.yaml` over a `docker-compose.yml` in the same folder) and recreate the project (or `docker compose up -d --build`). `/config`
is kept. Only for moving an existing installation (e.g. from a PC), `npm run release:with-data` additionally creates
`release/first-install/config/` from `data/` – the same selection as a backup, without `state/secret`; that is why `release/` is in `.gitignore`. Docker only rebuilds the layers with the packages and the
AI models when `Dockerfile` or `app/ml_worker.py` has changed.

**Going back to an older version (downgrade):** before the update, “Back up now” under Settings → Backup is the safe
point to return to. To go back: stop the container and set `image:` to the older version number (e.g.
`ghcr.io/seluce/tuttiphon:<version>`; building it yourself: the `release/` folder of that version). An older version
only works with a `config.json` of its own version – e.g. the one from the `tuttiphon-sicherung-*.zip` made before
the update ([Built-in backup](#built-in-backup-appbackuppy)); settings changed since the update are lost. Then start
the container again and reload every page and app that is still open: until then they are the newer version, and the older
server does not take their changes.

**Configuration:** An update keeps the data folder. `load_config()` adds settings the new version knows from
`app/default_config.json` (in memory; on disk with the next save) and converts nothing: a `config.json` from a version
before Tuttiphon 2.0 (`version` below `CONFIG_VERSION`) is refused – Tuttiphon does not start, names the file in the
log and leaves it as it was ([Data model](02-data-model.md#version-and-damaged-files)); moving it away starts with a
new setup. Read the changelog before an update: if a version asks for something to be done first, it says so there.

**Browser:** The server delivers `index.html` and `login.html` with `Cache-Control: no-cache`, and files under
`/assets/` (content hash in the name) as `immutable` for one year; text files compressed with gzip, about a third of
their size ([API](03-api.md#responses)). The service worker (`sw.js`) loads from the server
first and falls back to the last loaded interface only when offline or when the reverse proxy has no Tuttiphon behind it
(502–504, e.g. during an update) – that one starts by itself as soon as the server is back. So after an update, reloading is
enough.

## Notifications

Tuttiphon sends short messages to your phone (`app/notify.py`) – through the app itself and, if you like, additionally
through [ntfy](https://ntfy.sh). Both are turned on under Settings → Notifications; there is also a switch per event
there.

| Event | to | when |
|---|---|---|
| `failed` | administrators' devices, the administrator's topic | a step of a run ends with an error (`notify.after_run()`) and no further try does it again by itself ([Maintenance](05-maintenance.md#another-try-by-itself)) |
| `trouble` | administrators' devices, the administrator's topic | something stopped working without a run failing ([Silent failures](#silent-failures)) – and once more when it works again |
| `todo` | administrators' devices, the administrator's topic | on Sundays from 10 a.m., if something is under “To review” that was not there the Sundays before ([Silent failures](#silent-failures)) |
| `newMusic` | administrators' devices, the administrator's topic | new music from the folder watch is in Navidrome and the playlists are up to date, even if another step failed (the run “Process new music …”, recognized by its English name, `notify.NEW_MUSIC_RUN`) |
| `autoAssigned` | administrators' devices, the administrator's topic | new music worlds were created during a run, or bands were automatically assigned to one |
| `favorites` | devices of the person's account, their topic (`person.push`) | an album by a favorite band was added in the last 3 days (after the scan, once per album) |
| `review` | devices of the person's account, their topic | in the first three days of the month, if the person has a recap playlist “Your month” |
| `year` | devices of the person's account, their topic | “Your <year> in music” in the first week of December (1st to 7th – set up later in December, nothing comes mid-month), if the account played something this year; tapping opens the year story `#/jahr` |
| `weekly` | devices of the person's account, their topic | “New for you this week” on Monday (still on Tuesday if no run came on Monday), if the person has an active “Discovered for you”, “Album of the week” or “Mixtape of the week” that renews weekly and was renewed this week: how many never played songs, which album and which song the mixtape is built around – to the topic once per person and week, to the devices of the account once per week; tapping opens the first of them |

Each event is sent only once (`state/notified.json`): per person to its ntfy topic (`fav|<person>|<album>`,
`review|<person>|<month>`, `weekly|<person>|<week>`, `year|<person>|<year>`) and per account to its devices
(`favpush|…`, `reviewpush|…`, `weeklypush|…`, `yearpush|…`). One person per Navidrome account, so the devices of an account get exactly their person's news.
The family is a person like the others (`notify.for_persons()`): its favorite bands, its recap and its weekly news –
from the plays on its account. Nobody signs in with the family's account, so it has no devices of its own; its
messages go only to an ntfy topic entered for it.

### Silent failures

`app/alerts.py` looks every 10 minutes (`web._look_for_trouble()`, last in the [schedule](01-architecture.md#the-schedule-daily_loop))
for what fails without a run that could report it:

| Problem | How it shows |
|---|---|
| `backup` | the nightly backup is due and not there (`web._backup_missing()`); it is tried again every hour |
| `password\|<account>` | Navidrome rejects the stored password of a person's account, of one that gets stars or of the admin access (`auth.password_rejected()`; every account is checked every 6 hours) |
| `plugin` | the plugin has passed on plays within the last 30 days, but since its last sign of life – a play or a question – Navidrome counted at least 10 plays on at least 2 later days (`PLUGIN_PLAYS`, `PLUGIN_DAYS`). The counts come once a day and need the account's stored password, so it takes about 3 days until it shows. Nobody listening is no problem |

A problem counts once it has lasted 2 hours (`GRACE`). Then it stands first under “To review” with its details, also with
notifications turned off, and goes by itself when it is over; “hide” holds for this occurrence. The message goes out once
per problem, several rejected passwords in one, and only between 8 a.m. and 9 p.m. (`DAY`). It names no account and no
reason: an ntfy topic can be read along. If it cannot be delivered, the next check tries again.

The message on Sundays (`alerts.review()`) compares what is under “To review” with what was there before, without the
counts – one song fewer in a playlist is nothing new. Offers, what already has a message of its own (classified bands, new
music worlds) and the problems above do not count. It names bands; of notes about playlists and people it only says how
many. If Tuttiphon is off on Sunday, it still comes until Tuesday, otherwise the Sunday after. The first time after
turning it on, it only takes note.

### Via the app (web push)

No extra app and no third-party account (`app/webpush.py`): each device signs up once – administrators under
Settings → Notifications → “This device”, everyone else in their profile under “To your phone” → “Turn on for this
device”. The browser asks for permission.

- **https required:** browsers only allow this when Tuttiphon is opened via `https` (or as `localhost`). So use the
  address via the reverse proxy, not `http://<NAS>:8765`. The device has to trust its certificate: with a self-signed one,
  browsers such as Chrome open the page after a warning, but allow no notifications (“This device” then says so).
- **iPhone/iPad** (iOS 16.4 and later): only if Tuttiphon has been added to the home screen and is opened from there.
  **Android:** in the browser and as an installed app.
- **Message path:** Tuttiphon sends the message to the browser's push service (Google for Chrome/Android, Mozilla,
  Apple, Microsoft), which delivers it. It is end-to-end encrypted – the service only sees that something is coming
  and from which Tuttiphon: the `https` address the device signed up at goes along as the sender's contact.
  The container needs internet access for this; the `cryptography` package is in the Docker image.
- Tapping opens Tuttiphon on the matching page (at the address through which the device was signed up).
- **Language:** every device gets its notifications in the language of its interface (kept when it signs up and after
  every change of language); a person's ntfy topic in the language of their account's devices, the administrator's
  topic in the server language. Playlist names in them stay as in Navidrome.
- At most 10 devices per account are remembered (`state/push.json`). If the push service reports a device as expired
  (app deleted, permission revoked), it is dropped. Tuttiphon creates the sender key (`state/push_keys.json`) the
  first time; it is included in the backup. If it or the list of devices is lost, every device signs up again by itself the
  next time Tuttiphon is opened on it. Signing out ends the notifications on that device until the same account signs in again.
- Messages for administrators go to everyone who is an administrator at that moment – whoever loses the role gets no more.

### Via ntfy

Free via ntfy.sh or your own ntfy server, e.g. as another container on the NAS.

1. Install the ntfy app on the phone.
2. Settings → Notifications → “Via ntfy”: keep the server or enter your own, choose a topic of your own
   (only letters, digits, `-`, `_`) and “Send test”. Under “Tuttiphon address”, enter the address at which
   Tuttiphon can be reached from the phone – tapping the message then opens the matching page.
3. Subscribe to the same topic in the app. People enter their own topic in their profile under “Or via the ntfy app”.

Messages are sent as JSON to the server address (`{"topic", "title", "message", "tags", "click"}`). Anyone who knows a
topic on ntfy.sh can read it – so choose one that is hard to guess. For protected topics on your own
server, enter the access token as `NTFY_TOKEN` in the `.env` or in `docker-compose.yaml` under `environment:`. It is only
sent to a server address with `https://` – a protected topic at `http://<NAS>:<port>` refuses the messages. Enter the
address at which the server itself answers: a redirect (e.g. from `http` to `https`) is not followed, “Send test” names
the right address.

## Navidrome plugin

With the Tuttiphon plugin, Navidrome asks Tuttiphon for similar songs and similar artists – and passes every play on
(as a scrobbler: exact listening times, real skips for the mixes, and for accounts without a stored password the
plays in the recap, [Playlists](04-playlists.md#mixes-that-learn-appfeedbackpy)): Instant Mix in Navidrome's
web interface, “similar songs”, song and artist radio in Symfonium and other apps (`getSimilarSongs2`,
`getArtistInfo2`) and the OpenSubsonic extension `sonicSimilarity` (`getSonicSimilarTracks`, `findSonicPath`) then
follow the sound of the own files ([Intelligence](06-intelligence.md#for-navidrome-the-plugin-appsonicpy)). Needs
Navidrome 0.64 or later (plugins, Instant Mix and the `sonicSimilarity` extension); the answers come from the AI
sound analysis, so the Docker image – without it, the plugin answers with the radio (similar bands, genres).

1. **Key:** Settings → Navidrome → “Navidrome plugin” → “Create key” (shown once – copy it).
2. **Plugin file:** “Download the plugin” there (`/plugin/tuttiphon.ndp`, part of the image) or `tuttiphon.ndp` from
   the GitHub release. Put it as it is – not unpacked; an `.ndp` is a zip of `manifest.json` and `plugin.wasm` – into
   Navidrome's plugins folder: `<DataFolder>/plugins`, in the Navidrome container usually `/data/plugins`.
3. **Navidrome's agents:** `tuttiphon` first, in front of the list Navidrome uses so far – in `navidrome.toml`
   `Agents = "tuttiphon,deezer,lastfm,listenbrainz"`, in its `docker-compose.yaml`
   `ND_AGENTS=tuttiphon,deezer,lastfm,listenbrainz` (`deezer,lastfm,listenbrainz` are Navidrome 0.64's defaults; the
   environment variable wins over the toml; a second `Agents` line in the toml is an error). Where Tuttiphon has no
   answer (an empty list), Navidrome asks the next agent. Plugins are on by default (`Plugins.Enabled`). Restart
   Navidrome.
4. **In Navidrome:** Settings → Plugins → “Tuttiphon”: turn on, enter the address of Tuttiphon as Navidrome reaches it
   and the key, and allow it all users (“Users” – Navidrome only hands on the plays of the users assigned to it).
   Best the address in the home network, e.g. `http://<NAS>:8765` – or, if both containers share a Docker network,
   the name of Tuttiphon's container (`http://tuttiphon:8765`); never `localhost` (inside the Navidrome container that
   is Navidrome itself), and not an https address through a reverse proxy: such a proxy may turn the requests from the
   Navidrome container away (Navidrome's log then says “Tuttiphon answered 403: …”). The file name stays exactly
   `tuttiphon.ndp` – Navidrome takes it as the plugin's name in the list of agents.
5. **Music apps:** apps that ask Navidrome for similar songs (Instant Mix, song radio) get them from Tuttiphon
   without any setting. In **Symfonium**, turn on “Use similar tracks for Radio Mix” in the settings of the Navidrome
   server (Settings → Media providers → the server) – Instant Mix, song radio and the smart queue then come from
   Tuttiphon.

Check: Settings → Navidrome in Tuttiphon shows “Last request from Navidrome” after an Instant Mix – with the person
the answer was for (when it was unclear: the family, without a family “for everyone”) – and “Plays from Navidrome” after a song (with the accounts). From
version 0.65 on Navidrome says who asks for an Instant Mix or a radio; for the smart queue by sonic analysis, and with
Navidrome 0.64, the answers follow the one listening from the plays. Both need all users allowed for the plugin
([Intelligence](06-intelligence.md#for-navidrome-the-plugin-appsonicpy)) and the names a `tuttiphon.ndp` newer than 2.6.0. Problems: in
Navidrome's log lines with `plugin=tuttiphon` (more with `ND_PLUGINS_LOGLEVEL=debug`) – “Tuttiphon not reachable”
(address, network between the containers), “Tuttiphon answered 401” (key: create a new one and enter it), “answered
429” (too many wrong keys from this address – wait 10 minutes). “Last request” counts only Navidrome's questions, not
the plays.

**When Tuttiphon is not reachable** (being updated, restarting, the NAS asleep): for questions the plugin tells
Navidrome to try again in 2 minutes (`retry_later`) – Navidrome asks its next agents meanwhile; plays (scrobbles)
Navidrome keeps and hands on again later, with a wrong key after 15 minutes; starts and reports are only of use right
away and are dropped. Nothing needs to be done after Tuttiphon is back.

**Building it:** `tools/build-plugin.sh` (Go and TinyGo – in `PATH` or `TUTTIPHON_GO_TOOLS` in `dev.local.env`) writes
`navidrome-plugin/dist/tuttiphon.ndp` (manifest with Tuttiphon's version + `plugin.wasm`); `npm run release` and the
image workflow build it, the Dockerfile copies it to `/app/plugin/`, the workflow also attaches it to the GitHub
release. `tools/plugin-check.sh` (maintainers) runs the whole way end to end: test music made with ffmpeg, a throwaway
Navidrome (`TUTTIPHON_NAVIDROME` or in `PATH`, port 4599) with the plugin, a throwaway Tuttiphon (port 8799) with
made-up sound vectors, then `getSimilarSongs2` (for the person of the account asking, with nobody playing),
`getSonicSimilarTracks`, `findSonicPath` and `getArtistInfo2` through
Navidrome and a play (`scrobble`, `reportPlayback`) passed on, then `getSimilarSongs2` for the song playing, which has
to leave out the songs just heard (the answer for the one listening, also proving that Navidrome keeps no answer) –
never the real Navidrome or the real data. The
`.ndp` carries the licenses of the parts compiled into it (`LICENSES.txt`, `GPL-3.0.txt`).

## Backup

Only the data folder needs to be backed up. Tuttiphon recreates the playlist files in the music folder from
`config.json`. Lyrics and Opus files are part of the music backup.

### Built-in backup (`app/backup.py`)

Tuttiphon backs up by itself – once a day from the time `dailyAt` on (schedule, `web._backup_daily()`; only the
responsible instance, so not on the PC while a container is running; one that was missed as soon as it is possible) and on demand under Settings → Backup:

- **Content:** `config.json`, `.env`, `state/` without `cache/`, `sessions.json`, `task.lock`, `install_id`
  (`backup.SKIP_STATE` – a restored copy elsewhere is another installation) and instance status files, plus `backup/` (only backed-up original playlists `*.nsp`/`*.m3u`, `backup.KEEP_BACKUP`). Excluded is what rebuilds itself or has been set aside
  (`backup.SKIP_NAMES`: `liedtexte.db*`, `watch_files.json`, `fingerprints.json`, `*.defekt-*`), every `*.zip` (Tuttiphon keeps none in
  `state/` or `backup/` – it could only be an earlier backup) and everything in a backup folder that is a subfolder of
  `state/` or `backup/`. So a backup never contains the earlier ones. No logs. The list of backups is cached
  until the folder changes (the schedule asks every minute).
- **File:** `tuttiphon-sicherung-YYYY-MM-DD_HHMMSS.zip`, from less than 1 MB for a new installation to about 16 MB with
  25,000 songs, AI results and two years of plays. It contains credentials and is therefore
  created with permissions 600 right away (temporary file `.<name>.<pid>.<random>.tmp`, created via
  `os.open(…, O_EXCL | O_NOFOLLOW, 0o600)` – always a new file of its own, never through a link –, then renamed).
- **Errors:** what can't be read right now (e.g. being replaced on NFS) is tried again twice within 1.5 seconds
  (`backup.WAITS`). If a file or folder of `state/` or `backup/` still can't be read, it is left out and named: in the server
  log (daily backup), in the answer to “Back up now” and under Settings → Backup below “Latest” (the names are in the
  comment of the ZIP). A file goes into the ZIP only after it has been read completely, so never half of it. A file dated before
  1980 gets that year in the ZIP, which knows no earlier dates. Older backups
  are deleted as usual – repair the access before the last complete one is gone. If
  `config.json` is gone or can't be read, or `.env` exists but can't be read, the backup fails instead of being written without settings or
  credentials: the temporary file is removed, “Back up now” reports the error, and the daily backup tries again an
  hour later.
- **Location:** `settings.backup.dir` – empty = environment variable `BACKUP_DIR` (in the template `docker-compose.yaml` `/backup`, mounted from `./backups` next to it), otherwise `<data-folder>/sicherungen`; absolute or relative to the Navidrome folder
  (`TUTTIPHON_BASE`). Recommendation: a folder on a different disk, or one that is backed up
  externally – then the backup also survives a disk failure. Not inside `state/` or `backup/` of the data folder: the
  setting refuses it (“every backup would contain the earlier ones”); `BACKUP_DIR` pointing there still works, the
  rules above keep the backups from nesting.
- **Retention:** the newest `settings.backup.keep` (default 14); `backup.prune()` deletes older ones.
- **Download:** Settings → Backup (`GET /api/backups/file`, admin only).
- **Restore** (deliberately by hand; `tests/python/test_restore.py` goes through these steps):
  1. Stop Tuttiphon or the container.
  2. In the data folder (`/config`), rename the folder `state`, e.g. to `state.old`. Otherwise files newer than the backup
     stay next to those from it, and everything played since then counts twice in the recap. An empty data folder needs
     no such step.
  3. Unzip the ZIP into the data folder, overwriting existing files.
  4. Give everything to the user from `user:`, e.g. `chown -R 1000:1000 config` in the project folder – many tools unpack
     as `root`. On the PC, unpack as the user who starts Tuttiphon.
  5. Start again. Everyone signs in once more (`sessions.json` is not in the backup, the old one is in `state.old`). When
     everything works, `state.old` can be deleted.

  What the backup leaves out comes back by itself: the lyrics index right after the start when someone has kid-safe mode
  on (a few minutes – until then the songs with rude lyrics known at the time of the backup are hidden; the playlists in
  Navidrome are written again afterwards), otherwise with the first search or run; the fingerprints over the next nights.

  Stars that Tuttiphon set after the backup are still in Navidrome, but the restored `deezer.json` does not know them: they
  count as given by hand, stay as they are, and a song with 1 star drops out of the person's mixes. To put them right,
  choose “Check everything again” with “also overwrite stars given by hand” (Settings → Deezer; about 45–60 minutes) –
  stars really given by hand are lost with it. “Recalculate stars now” is not enough: it leaves out songs rated for the
  first time after the backup.

  Playlists made after that backup stay in Navidrome without being updated; “To review” names them and can remove them
  ([Playlists](04-playlists.md#states)).

### What belongs in the data folder

| Path in the data folder | Content | Back up? |
|---|---|---|
| `config.json` | people, music worlds, vibes, playlists, settings, roles | **yes** – the most important |
| `.env` | credentials (permissions 0600) | **yes**, keep it protected |
| `state/plays/` | daily counter snapshots for the recap; Navidrome stores no history | **yes** – cannot be restored |
| `state/deezer.json` | Deezer ranks per song | **yes** – rebuilding takes about 45–60 min |
| `state/audio.json` | raw measurements of the sound analysis | **yes** – rebuilding takes hours |
| `state/ml.json` | results of the AI sound analysis | **yes** – rebuilding takes several nights on the NAS |
| `state/feedback/` | what the mixes have learned per account | **yes** – cannot be restored |
| `state/managed_playlists.json` | which playlist files belong to Tuttiphon | **yes** |
| `backup/` | originals of taken-over handmade playlists and overwritten third-party files | yes |
| `state/history.jsonl`, `logs/` | history and logs of the runs | optional |
| `state/eigene-cover/` | uploaded custom playlist covers | **yes** – cannot be restored |
| `state/sound_vectors.json` | sound vectors of the AI (sound similarity) | **yes** – without it the AI analyzes all songs again |
| `state/lautstaerke.json` | measured loudness per song | **yes** – rebuilding takes hours |
| `state/push.json`, `state/push_keys.json` | devices with notifications and the key pair for them (permissions 0600) | yes – without them every device signs up again by itself the next time Tuttiphon is opened on it |
| `state/plugin_key.json` | key of the Navidrome plugin (only its hash) | yes – without it a new key has to be entered in Navidrome |
| `state/kidsafe.json` | what kid-safe mode knew before | yes – it keeps songs with rude lyrics out until the lyrics index is built again |
| `state/lyrics.json` | when each song was last searched | optional (without it: searched again) |
| `state/bands.json`, `state/lastfm.json` | similar bands and tags from ListenBrainz, MusicBrainz, Deezer and Last.fm, valid for 30 days | optional (fetched again – what Last.fm delivered only with a key) |
| `state/mixes.json`, `daily.json`, `night.json`, `watch.json`, `watch_files.json` | today's mix selection, last daily refresh, what is left of the night analysis, state of the folder watch and the files it has seen | optional |
| `state/auto_assigned.json` | bands that the classification has already assigned to a music world automatically | optional – without it, a band that was taken out again can be classified automatically again |
| `config.defekt-….json`, `*.defekt-…` in `state/` and its folders | damaged files, set aside | no – for rescuing by hand, can be deleted afterwards; not in the built-in backup |
| `state/mix_history.json` | selection of the last periods per mix (otherwise those not yet evaluated are missing for learning) | optional |
| `state/selfcheck.json` | result of the last self-check | optional (recreated at the next scan) |
| `state/secret` | key for the session cookies (permissions 0600) | optional – without it Tuttiphon creates a new one, and everyone has to sign in again |
| `state/sessions.json` | valid sessions (permissions 0600) | optional – without it everyone has to sign in again |
| `state/admin_password.json` | hash of the password of the local administrator set in the browser (permissions 0600) | **yes** – without it the server waits for the setup with a new code again |
| `setup-code.txt` | one-time setup code, only until the password is set (permissions 0600) | no – not in the built-in backup; a new one is created when needed |
| `state/navidrome_users.json` | account list last read from Navidrome (roles when Navidrome is not reachable) | no – fetched again |
| `state/install_id` | ID of this installation ([Multiple instances](#multiple-instances)) | no – not in the built-in backup; created again |
| `state/liedtexte.db*`, `state/fingerprints.json` | lyrics index, audio fingerprints | no – not in the built-in backup; built again by themselves |
| `state/cache/` | image cache, artist info | no – pure cache |
| the rest of `state/` (`alerts.json`, `covers.json`, `deezer-api.json`, `fingerprint_matches.json`, `langzeit.json`, `notified.json`, `passwords.json`, `seen.json`, `song_paths.json`, `sound_map.json`) | small notes and the sound map – each file: [Data model](02-data-model.md#state) | optional – written again |

Not to be backed up are the instance status files (`instance-*.json`) and the lock file `task.lock` in the shared
folder – normally `<playlist-folder>/.tuttiphon/`, so not in the data folder at all; as a fallback `state/`.

In the container, `docker-compose.yaml` is also part of the backup, because it contains paths and possibly
credentials (`NAV_ADMIN_PASS`).

Tuttiphon tidies up logs, history and image cache once a day by itself (`tasks.tidy()`): logs older than
90 days, cached images not renewed for 60 days and files left half-written are deleted, `history.jsonl` is shortened to the last 2000
lines. `backup/` is left untouched. See [Maintenance](05-maintenance.md#daily-tidy-up). You may also empty `logs/`
by hand; the history then no longer shows a log for old runs.

### Migration

Stop the old Tuttiphon for good first – two of them with separate settings write into the same playlist folder. Then
[restore](#built-in-backup-appbackuppy) a built-in backup in the new data folder, or copy `config.json`, `.env`, `state/` and
`backup/` there (e.g. from `data/` on the PC to `/config`), without `state/install_id`: with the same ID in both places the
notice “Tuttiphon is running twice” does not appear ([Multiple instances](#multiple-instances)). As after a restore, all
files must belong to the user from `user:`. If the target runs a **different** Navidrome with a new database – or Navidrome
had to start over with an empty one –, every song has a new ID. With the same files in the same folders, what Tuttiphon
knows about them goes along by itself with the next run ([New song IDs](05-maintenance.md#new-song-ids)). With other folders it
does not: then run Deezer “Check everything again” and Lyrics “Search all missing now” once; the night analysis
catches up on the sound analysis and AI sound analysis.

## Multiple instances

An **instance** is a running Tuttiphon server, on the PC or in the container. PC and container usually have separate
data folders (PC: `data/`, container: `/config`), but write to the same playlist folder and the same Navidrome.
That is why the status files and the lock are in the **shared folder** `<playlist-folder>/.tuttiphon/` on the NAS
share (see [Shared folder](#shared-folder-of-the-instances)); `app/instances.py` and `tasks._InstanceLock` implement
this. That way PC and container see and lock each other even with separate data folders.

**Instance status** (`instances.heartbeat()`): each instance writes its own file `instance-<id>.json` (permissions
`0666`) – at startup, then every minute in the schedule, immediately at the start and end of each run, and every
minute during a run (`TaskRunner._run()`), so that long runs are not considered finished either.

```json
{"id": "docker:tuttiphon", "ts": 1791808925.0, "host": "tuttiphon", "docker": true, "running": false,
 "install": "8d41c07e9b2a65f3"}
```

- The ID is `pc:<hostname>` or `docker:<hostname>` (in the container the container hostname, fixed in the template as
  `hostname: tuttiphon`), without a process ID – so a restart is not a second instance. Without a fixed hostname,
  a newly created container (e.g. after an update) gets a new ID; its old status file then still counts as another
  instance for up to 180 s – for the run lock, not for the notice (see `install` below). In the file name, characters
  other than letters, digits, `_`, `.` and `-` become `_` (`instance-pc_rechner.json`). `tuttiphon.py run` reports with its own ID `<id>:run-<process>`
  (`instances.use_cli_id()`), so that it does not overwrite the status of a server on the same computer; its file
  is removed at the end of the run.
- `running` says whether the instance is currently working on a run.
- `install` is the ID of the installation (`instances.install_id()`): 16 random hex characters per data folder in
  `state/install_id`, created on first use and kept across restarts, updates and a new host name. A new ID only comes
  if the file is missing or contains no valid ID; if it is briefly unreadable (NFS), `install_id()` returns an empty
  value for the moment and reads it again later – a new ID would look like another installation. It is not part of
  backups (`backup.SKIP_STATE`): a copy restored elsewhere is another installation and gets its own ID.
- `instances.others()` reads the files of the others: an instance counts as active if its status is younger than 180 s.
  Files older than 7 days are deleted in the process, as are those from more than 7 days in the future (written while the
  clock was wrong; from one day on they no longer count); broken or foreign files (no JSON object, `ts` not a number) are
  skipped. With `foreign_only=True` it also skips status files with the
  own installation ID under another instance ID – the own installation is not “a second Tuttiphon”, e.g. the container
  from before an update with a different host name or a `tuttiphon.py run` of the same installation.
- Consequences: administrators see the warning “Tuttiphon is running twice” under “To review”. `GET /api/status` lists
  the other instances (`instance.others` with `host`, `docker`, `running`). Both use `others(foreign_only=True)`.
  A PC instance leaves the recap, folder watch and daily refresh to the container as long as the container is active;
  it still tidies up its own data
  folder itself.
- Without a schedule (`TUTTIPHON_NO_SCHEDULER=1`) and with `tuttiphon.py run`, a process only reports its status during
  a run.

**Run lock** (`tasks._InstanceLock`, acquired in `TaskRunner.start()`): a run only starts if

1. no other active instance reports `running: true` (`instances.busy_elsewhere()` – this counts the own installation
   under another ID as well, so a command-line run of the same installation still blocks) and
2. the process gets an exclusive POSIX lock (`fcntl.lockf`) on `task.lock` in the shared folder without waiting.

Otherwise nothing starts at all: the caller gets the message “Another Tuttiphon instance (PC or Docker) is working
right now – please try again later.”, and neither a log nor a history entry is created. The interface shows the message,
auto-apply tries again after 20 s, the daily refresh and folder watch in the next minute, and `tuttiphon.py run`
exits with code 1 ([Maintenance](05-maintenance.md#lock-against-concurrent-runs)).

- The lock is tied to the open file handle and ends with the run or the process. The empty file `task.lock` stays.
  It is opened with `O_NOFOLLOW` (a link in its place is removed first) and gets `0666` via `fchmod`. If it cannot be
  opened because it has permissions 000, Tuttiphon sets `0666` and tries again.
- If the file system cannot lock at all (e.g. `ENOLCK`), only the status of the other instances decides.
- Over NFS, the POSIX lock only works if the NFS server supports locks.

**Limits:** PC and container only see each other if both reach the same shared folder. If they point to
different playlist folders, if `TUTTIPHON_SHARED_DIR` is set differently, or if the playlist folder is not writable for
one instance (it then falls back to its own `state/`), they do not lock each other. Use only one instance for
editing anyway: with a shared data folder, configurations overwrite each other; with separate data folders,
two different configurations write to the same playlist folder. The lock only protects runs, not saving the
configuration.

## Troubleshooting

### Where to look

| Source | Content |
|---|---|
| History (interface, `GET /api/history`) | the last 60 runs from `state/history.jsonl`: name, steps, result per step, summary, log file, dry run. A run that was stopped hard has no entry, only its log file. |
| Logs (`logs/`, `GET /api/log?file=…`) | one file per run: `<YYYY-MM-DD_HHMMSS>_<steps>.log`, lines `[HH:MM:SS] …`. Starts with “▶ <name> – <date time>” (the date as usual in the server language), per step “━━ <title> ━━” and the duration, at the end “■ Done. …”. The API returns at most the last 400,000 characters. |
| Live log (`GET /api/task`) | the current run with step and new lines; for users without lines |
| Status (`GET /api/status`) | Navidrome reachable?, version, scan state, storage locations (present/writable), other instances (with `running`), daily refresh, folder watch |
| Server log (standard output; Docker: `docker logs tuttiphon` or UGOS → Container → Log) | short lines with date and time: startup with version and storage locations, runs in short form, sign-ins, unexpected errors, daily backup, shutdown – see [below](#server-log). The server does not log requests. With `tuttiphon.py run`, the whole log of the run (without timestamps) goes to standard output. |

History, logs and live lines are visible to administrators only.

**Result per step:** `ok` · `warnung` (warning: the step reports a partial problem, e.g. Opus errors for individual
files, or playlists still missing after the scan) · `fehler` (error: an exception; in the log “❌ <message>”) ·
`abgebrochen` (canceled: also the step that was running when the run was canceled – or paused briefly for a takeover;
the continuation is then called “… (continued)”). A failed step does not hold up the following ones. A run
that the lock against other instances prevents does not appear in the history at all.

**API errors** come as JSON `{"error": "…"}`: 400 for invalid input, Navidrome errors and runs that cannot
start; 401 without sign-in; 403 without permission; 413 for a request that is too large (over 2 MB, cover upload over
10 MB); 429 after too many failed sign-ins; 503 when a file on the share was briefly not accessible; 500 with the
error type.

### Server log

`app/events.py`, function `say(text)`, writes each line as `[DD.MM. HH:MM:SS] <text>` to standard output
(under a lock, with `flush`; in the image, `PYTHONUNBUFFERED=1` makes sure nothing gets stuck). On the PC this ends up
in the terminal – a server started via the menu entry has none, so it cannot be seen there.

The server log is **always English**, whatever the server language: every translated text carries its English form
(`i18n.Text`, `.en`), and `say()` as well as the console output of `tuttiphon.py` print it (`i18n.english()`). The run
logs in `logs/` and in the interface stay in the server language. Lines glued together with `+` keep both forms;
`i18n.join()` and `i18n.said()` (message of an exception) do the same for lists and errors.

| When | Lines | Code |
|---|---|---|
| Startup | “Tuttiphon <version> is starting[ in the Docker container]”, then indented per storage location “Data/Music/Playlists/Archive/Backups: <path> – writable \| NOT writable \| created when needed \| MISSING”, “Navidrome: <NAV_URL>” (or “address missing …”, possibly with “– admin access not entered yet”), “AI sound analysis: ready” or the reason, “Daily at <dailyAt>: <mode> · night analysis <from>–<to> · folder watch on” (the last two only if turned on). In the container then “Ready – port 8765”; on the PC instead (without timestamp) “Tuttiphon is running at http://…/ (Ctrl+C quits)”. Files Tuttiphon has no access to: “⚠ Not accessible in the data folder: <files> – everything in it must belong to the user Tuttiphon runs as …”. If the overview fails: “(Startup overview not possible: …)” | `tuttiphon.py`, `web.startup_report()` |
| Run | every non-indented, non-empty line of the run log, in English: “▶ <name> – <date time>”, “━━ <step> ━━”, messages from the steps (e.g. “Scan finished: …”, “Classification: …”), “❌ …”, “⏸ Short pause for “…” …”, “■ Done. <step>: <result>, …”. Indented detail lines are only in `logs/` | `TaskRunner.log()` (only in the server, not with `run`) |
| Sign-in | “Signed in: <account>”, “Sign-in failed: <name>” (only failed attempts that count), “Sign-in blocked (too many failed attempts): <name>”; the local administrator is called “Local administrator” (`web._who()`), a wrong setup code “setup code”. “⚠ The password of <account> could not be stored for statistics and stars: …” – the sign-in itself worked | `Handler._login()`, `Handler._limited()`, `auth.login()` |
| Setup | “No administrator password yet – open Tuttiphon in the browser and set it with the setup code.” followed by a line of its own “Setup code: XXXX-XXXX  (also in setup-code.txt in the data folder)” – at every start while the setup is pending, as soon as setup mode begins while running (e.g. after deleting `state/admin_password.json`) and when the setup page is opened (at most every 2 minutes); “Setup: the password of the local administrator is set.”; “The password of the local administrator was changed.” (Settings → Users & permissions) | `tuttiphon.py`, `localadmin.announce()`, `Handler._setup()`, `Handler._admin_password()` |
| Error | “⚠ Error at <method> <path>: <type>: <text>” for every request that ends with `500` | `Handler._handle()` |
| Background | “⚠ In the background: <type>: <text> – trying again later.” – the same problem of a scheduled job once a day; “⚠ New music (<n> files): tried for a week without success – “Update everything” catches up.” | `web._safe()`, `watch._give_up()` |
| Backup | “Backup created: <file> (<n> KB) in <folder>” – only the daily one, not “Back up now”; “⚠ Not in the backup, because Tuttiphon cannot read it: <files>” right after it; “Backup failed: <error>” (once a day, tried again every hour) | `web._backup_daily()` |
| Shutdown | “Canceling the running task “<name>”, saving its progress …” (only if a run is in progress), “Shut down.” | `tuttiphon.py` |

`tuttiphon.py` prints its warning before the start without a timestamp (with `--unsafe-no-password` and no password:
no sign-in), and the message when the data folder is not writable or a file in it is not readable (code 2). A `config.json` that is damaged or from a
version before Tuttiphon 2.0 ends the start with “✕ …” (code 1).

### Common errors

| Message / symptom | Cause | Fix |
|---|---|---|
| “The data folder … is not writable” at startup, code 2 | data folder missing or with wrong permissions; in the container, `/config` is not writable for `user:` | create the folder, set permissions for the UID:GID from `user:` |
| “… cannot be read (Permission denied). The files in the data folder must belong to the user Tuttiphon runs as …” at startup, code 2 | `config.json`, `.env`, `state/secret`, `state/admin_password.json` or `state/sessions.json` belongs to another user, e.g. after a backup was unpacked as `root` | `chown -R 1000:1000 config` in the project folder, with the numbers from `user:` |
| HTTP 421 “Access only via 127.0.0.1 – or set an administrator password (Settings → Users & permissions).” | without a password and not bound to a network address, only the host `127.0.0.1`/`localhost`/`::1` is allowed | open via `127.0.0.1`, set a password (Settings → Users & permissions), or add the name to `TUTTIPHON_HOSTS` |
| Sign-in page asks for a setup code – where is it? | no administrator password yet ([setup mode](07-security.md#setup-mode)) | in the container log (`docker logs tuttiphon`, line “Setup code: XXXX-XXXX …”, repeated at every start) and in `setup-code.txt` in the data folder (`config/` next to `docker-compose.yaml`) |
| Password of the local administrator forgotten | – | delete `state/admin_password.json` in the data folder – within about 10 s Tuttiphon is back in setup mode and logs a new code (on the PC without network binding: no sign-in until a new one is set) |
| HTTP 503 “the interface has not been built yet” | `web/index.html` is missing | `npm run build` or `./tuttiphon.sh` |
| “Tuttiphon: the interface needs Node.js (npm run build).” | no `npm` and no build present | install Node.js ≥ 22.15 |
| “Another Tuttiphon instance (PC or Docker) is working right now – please try again later.” (interface: HTTP 400; `run`: code 1) | another instance reports `running` or holds `task.lock` in the shared folder | wait; check whether a `run` or a second instance is still running (`GET /api/status`, “To review”). The status of a crashed instance no longer counts after 180 s, and its lock ends with its process ([Multiple instances](#multiple-instances)). |
| HTTP 400 “A task is already running.” | a run is already in progress in this process | wait for it to finish or cancel it |
| “Navidrome address missing – Settings → Navidrome”, “Navidrome address invalid (…) – it starts with http:// or https://” / “Navidrome admin access missing” | `NAV_URL` is missing or does not start with `http(s)://`, or the admin access is not set. `navidrome._check_url()` reports this as `NavidromeError` before a connection is attempted; the interface runs anyway | enter the address (with `http://`) and the admin under Settings → Navidrome, or `NAV_URL` in `docker-compose.yaml` |
| “Navidrome API POST /auth/login: HTTP 429” or “… too many requests” | Navidrome rate-limits sign-ins; every new Tuttiphon process (restart, test server, `run`) signs in again | wait a few minutes, don't restart constantly. Tuttiphon itself waits and retries up to three times. |
| HTTP 429 “Too many failed attempts – please try again in a few minutes.” | Tuttiphon's own lock within 10 minutes: 10 failed sign-ins for the same account from the same address, 30 from the same address, or 50 for the same account from all addresses; for the setup code 10 from the same address or 50 from all addresses. “Navidrome not reachable” and an empty password do not count. Behind a reverse proxy without `TUTTIPHON_TRUSTED_PROXIES`, everyone shares the proxy's address | wait ([Security](07-security.md#sign-in-lockout)); behind a proxy set `TUTTIPHON_TRUSTED_PROXIES` ([Reverse proxy](#reverse-proxy-https)) |
| “Navidrome not reachable (…)” | `NAV_URL` wrong, Navidrome off, network | test the address under Settings → Navidrome |
| “Credentials incomplete for user '…'” | `NAV_URL`, admin name or admin password missing | Settings → Navidrome or `.env`/compose |
| “Navidrome error 40: … (user …)” | wrong password for this account | enter the password again |
| “The account “…” is not an administrator in Navidrome.”, “Navidrome error 50: … (user …)” at the scan, “Navidrome API GET /api/user: HTTP 403” | the admin access is an ordinary Navidrome account | enter an administrator of Navidrome under Settings → Navidrome (or in the compose file), or make the account one there |
| “Navidrome’s address redirects to …” | the address is one the reverse proxy leads on from, e.g. from `http` to `https` – what Tuttiphon sends is lost on the way | enter the address named, or Navidrome's address in the local network |
| “Not Navidrome but another page answers at …” | a sign-in page (SSO) in front of Navidrome that lets only `/rest` through | use Navidrome's address in the local network, or let `/auth` and `/api` through as well |
| “Music folder missing: … (Settings → Storage locations)”, “Music folder … not found” | music folder not mounted or wrong path | check the NFS mount or the volume for `/music` (and `MUSIC_DIR`), [Storage locations](#storage-locations) |
| “⚠ …: 20 songs in a row could not be read (…) – the next run carries on” | the music folder is not reachable (share gone, not mounted) | check the mount; nothing is marked as broken, the analysis carries on by itself |
| “⚠ …: the results could not be saved (…) – the next run carries on”, “⚠ The history cannot be written: …” | usually: disk full | make room in the data folder; the analysis carries on by itself |
| “The music folder is empty – it is probably not mounted right now.” | the folder watch knew files, but finds none | check the mount |
| “Navidrome does not report a single song right now – the playlists stay as they are.” | Navidrome is just starting, or its music folder is not mounted | usually nothing – it is tried again; otherwise check Navidrome's library |
| “… playlists stay as they are because an account cannot be read right now …” | Navidrome did not give away the song list of this account (timeout, an error) while a new edition was due | usually nothing – it is tried again; if it stays: check the account's password and Navidrome's log |
| “… playlists could not be updated in the playlist folder.” | the playlist folder does not take the files: mounted read-only, wrong owner or permissions, disk full – the lines above it in the run log give the reason per playlist | make the folder writable for the user from `user:`; it is tried again, otherwise the next run catches up |
| “ffmpeg, ffprobe missing – please install” | not installed on the PC | install `ffmpeg` |
| Settings → Intelligence: “Essentia is not installed (included in the Docker image).” | AI sound analysis on the PC without `essentia-tensorflow` | normal on the PC; the AI runs in the container |
| “AI models missing (n files) – rebuild the image.” | the download during the image build (partly) failed | rebuild the image, check the build log for “⚠ …: checksum does not match” or network errors |
| “⚠ Not in the backup, because Tuttiphon cannot read it: …”, the same under Settings → Backup | files or folders in the data folder belong to another user or have no read permission, or the disk has errors | give everything in the data folder to the user from `user:` (`chown -R 1000:1000 config` in the project folder); with “Input/output error” in other messages check the disk |
| “⚠ AI sound analysis: the analysis process keeps crashing (not enough memory?) …” | the AI process was killed four times in a row, usually by the memory limit – or by the watchdog because it hung on one song for longer than 600 s | check `mem_limit` (the AI needs about 850 MB extra), lower `analysis.mlThreads`; the rest follows in the next run |
| “To review”: ““…”: Navidrome shows n instead of m songs” | the [self-check](05-maintenance.md#self-check) after the scan: for mixes, Navidrome does not find entries of the `.m3u` (paths); for smart playlists, Navidrome evaluates the rules differently from Tuttiphon | mix: check the folder name of the playlist folder and the paths, have it rewritten; smart playlist: look at the rules, save again; if it persists, compare the evaluation in `rules.Library` with Navidrome |
| “⚠ not in Navidrome yet: …”, “Some playlists are missing in Navidrome – having them read in again.” | Navidrome has not read in the file (yet). Tuttiphon resets the file's modification time and scans a second time. | if it persists: is the playlist folder in Navidrome's library? Does the folder have the same name? |
| “Could not read file paths from Navidrome”, “No file paths were found for the mix …” | mixes need the real paths from the native API | check the admin access and reachability |
| “No password for “…””, “No user available for rating” (Deezer) | `NAV_PASS_<ACCOUNT>` is missing for the accounts | enter the password under Settings → Navidrome |
| “No accounts selected for rating” (Deezer) | there are people, but no account is checked under Settings → Deezer stars (`settings.deezer.users` empty) | check at least one account |
| Reading on the share briefly fails with `PermissionError`/EACCES; API response HTTP 503 “A file was not accessible just now – please try again in a moment.” | NFS briefly reports EACCES while a file is being replaced | `read_text()`/`read_bytes()` try four times (pauses 0.15/0.3/0.45 s); if it still fails, the API answers with 503 instead of 403. If the error persists, the permissions really are wrong. |
| Files on the share with permissions `---------` (000), unreadable afterwards | happens on the NAS share when a file is written without explicit permissions | Tuttiphon writes with `write_atomic()`: create the temporary file `.<name>.<pid>.<thread>.<random>.tmp` right away with the target permissions (0664 on the music share, 0640 in the data folder, `.env` 0600), write, set permissions, rename, set permissions again. Your own code must do the same. Repair affected files with `chmod 664`. |
| hidden `.….tmp` or `.….part` files (e.g. `.Song.flac.opus.encode.….part`, `.cover.jpg.cover.….part`) are left behind | writing or converting was interrupted hard (crash, power failure, `docker kill`, or `docker stop` after `stop_grace_period` has expired) | they may be deleted. Opus converts again in the next run; Deezer saves every 200 songs, the sound analysis and the AI every 2 minutes. |
| “⚠ Sound analysis: the results file was damaged – set aside as audio.defekt-….json, starting over.” (likewise “⚠ AI sound analysis: …” with `ml.defekt-….json`) | `state/audio.json` or `state/ml.json` did not contain valid JSON | Tuttiphon sets the file aside instead of overwriting it, and analyzes again. To rescue the work: stop Tuttiphon, copy the file back from the last [backup](#backup), start again. |
| “⚠ Deezer: the file with the ranks was damaged – set aside as deezer.defekt-….json.” (the step stops), likewise “⚠ Recap: …”, “⚠ Mixes learn: …”, “⚠ Lyrics index damaged …” | `state/deezer.json`, a file in `state/plays/<account>/`, `state/feedback/`, `state/mix_history.json` or `state/liedtexte.db` was damaged | set aside instead of overwritten ([Data model](02-data-model.md)); the next run starts with a fresh state – the lyrics index is built anew right away. To rescue: copy the file back from the last [backup](#backup) |
| at startup “✕ The configuration …/config.json is damaged and cannot be read (…)”, Tuttiphon does not start | `config.json` is no valid JSON, not saved as UTF-8 (e.g. edited by hand) or has the wrong structure | correct the file, or replace it with the `config.json` from a backup (`tuttiphon-sicherung-*.zip`), then start again. If it happens while Tuttiphon is running, it keeps working with the last good state, copies the damaged file to `config.defekt-….json` and writes the good state back with the next save |
| “⚠ managed_playlists.json was damaged – set aside as managed_playlists.defekt-….json.” (likewise `auto_assigned.json`, `push.json`, `sessions.json`, `notified.json`, `mixes.json`, `lyrics.json` and others → `<name>.defekt-….json`) | the file named in `state/` did not contain valid JSON | set aside instead of overwritten ([Data model](02-data-model.md#managed_playlistsjson)); files with the Tuttiphon marker still count as Tuttiphon's own. To rescue: copy the file back from the last [backup](#backup) |
| “⚠ The configuration …/config.json is gone – Tuttiphon keeps working with the last good state and writes it back with the next save.” | `config.json` was deleted or moved while Tuttiphon is running, or the share was briefly empty | nothing to do – the next save writes the file again ([Data model](02-data-model.md#version-and-damaged-files)); to write it right away, change any setting |
| at startup “✕ The configuration …/config.json is from a version before Tuttiphon 2.0 and cannot be read by this one. …”, Tuttiphon does not start | `config.json` has a `version` below `CONFIG_VERSION` (13) – nothing is converted, the file stays untouched ([Data model](02-data-model.md#version-and-damaged-files)) | move the file away and start with a new setup, or go back to the version that wrote it ([Updates](#updates)) |
| “⚠ Playlist “…” cannot be built: …” in the server log, the playlist shows an error | a playlist has a value that can't be built (e.g. a minimum length as text, edited by hand) | open the playlist and save it again with a valid value, or delete it; the other playlists are written as usual, its file stays |
| “⚠ <playlist>: too many rules – Navidrome reads at most 100 KB per smart playlist. …”, the run ends with errors | its rules – bands, or in kid-safe mode one rule per explicit title – are longer than Navidrome reads of a file | choose fewer music worlds or turn it into a mix; until then its previous file stays |

### Testing without risk

Never test against the real data. `tools/testserver.sh <port> <work-dir> [--auth [--user <account>]] [--web <dir>]
[--family] [--samples]` copies `data/` once into the work folder (in a Git worktree without `data/`, the data of the main folder;
`TUTTIPHON_TEST_DATA` in `dev.local.env` or the environment names another data folder to copy, e.g. an unpacked
backup), `--family` gives the copy a family entry if it has none (only in its configuration, no Navidrome account),
`--samples` (with `--auth`) gives the user account a playlist of the first music world and one in the trash for the browser tests,
turns off auto-apply and folder watch there, and starts a server with `TUTTIPHON_NO_SCHEDULER=1` on
`127.0.0.1:<port>`. If something already runs on that port, it ends with an error before copying anything. It puts the
instance status and run lock into the work folder with `TUTTIPHON_SHARED_DIR=<work-dir>/shared`, not into the real
playlist folder. Playlist files go into
`<work-dir>/sandbox` (`TUTTIPHON_SANDBOX`; the first time it copies the real playlist folder there, so the states match),
and Navidrome is only read: the `scan` step is skipped, and every call that would change something there is refused
with an error. No notification goes out either, although the copy has the real ntfy topics and devices: `notify._post()`
and `webpush.send()` send nothing, the test buttons say so. With `--auth` it gives the copy a random administrator
password with `localadmin.set_password()` if the copy has none yet (as if set in the browser), and prints session
cookies for the local administrator and a user account
(`--user <account>`, otherwise `TUTTIPHON_TEST_USER` from `dev.local.env`, otherwise the first account with the role
“user” in the copied configuration).

The test server works with a copy of the data, but reads the **real** Navidrome and the **real**
music folder. Playlists, Navidrome and people's phones are protected (above); lyrics, covers in album folders,
conversions and the archive are not. So don't trigger any writing actions there: no runs, no takeover, no covers, no
Deezer without dry run. Even with auto-apply off, a test server can apply on its own (kid-safe mode after new rude songs, see
[Data model](02-data-model.md#state)) – that only writes into its sandbox. Because the test server has its own
shared folder, no real instance locks it either. Stop it via the PID (see [Stopping](#stopping)).
The browser tests use the same approach ([Interface](09-interface.md)).
