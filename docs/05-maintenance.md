# Maintenance: runs and steps

This chapter describes how Tuttiphon maintains the library: how a run is started, locked, logged, canceled and briefly
paused for an apply, what “Update everything” does and how each step works in detail – Opus conversion, lyrics,
Navidrome scan with self-check, Deezer stars. It also covers the schedules (daily refresh, night analysis, daily
tidy-up, folder watch) and the command line. Sound analysis, AI sound analysis, similar bands and classification are in
[06-intelligence.md](06-intelligence.md); writing and syncing the playlists and learning the mixes are in
[04-playlists.md](04-playlists.md).

## The steps

A **run** executes one or more **steps** one after another. There are seven steps; their fixed order is defined in
`PIPELINE` (`app/tasks.py`):

| Step | Title in the log | Code | Summary |
|---|---|---|---|
| `flac` | Convert music | `app/opus.py` | lossless files → Opus or AAC, archive/keep/delete the original |
| `lyrics` | Find & tidy up lyrics | `app/lyrics.py` | delete duplicate `.txt`, search LRCLIB/NetEase for missing lyrics |
| `cover` | Fetch missing covers | `app/albumcover.py` | for albums with no image at all, save a cover from the Cover Art Archive or Deezer as `cover.jpg` ([below](#step-cover-fetch-missing-covers)) |
| `analyse` | Understand music (sound, AI & similar bands) | `app/audio.py`, `app/ml.py`, `app/bandinfo.py`, `app/lastfm.py`, `app/classify.py`, `app/fingerprint.py` | similar bands and tags (ListenBrainz, Deezer, Last.fm), sound analysis, AI sound analysis, classification of new bands, audio fingerprints (same recording twice) |
| `playlists` | Write playlists | `app/playlists.py`, `app/feedback.py` | evaluate expired mix periods (learning mixes), write `.nsp`/`.m3u` to the playlist folder |
| `scan` | Navidrome scan & sync | `app/navidrome.py`, `app/playlists.py`, `app/selfcheck.py` | trigger the scan and wait for it, sync playlists in Navidrome, renew covers, self-check |
| `deezer` | Deezer rating | `app/deezer.py` | popularity on Deezer → stars in Navidrome |

Each step is a method `_step_<name>()` of the class `TaskRunner`.

## Runs

### Who starts runs

The server has exactly one `TaskRunner` (`RUNNER` in `app/web.py`). All triggers go through `RUNNER.start()`:

| Trigger | Steps | Run name | Code |
|---|---|---|---|
| Interface (administrator only) | any selection; without one, `pipeline()` | automatic (see below) | `api_task_start()` → `POST /api/task` |
| “Apply now” | `playlists`, `scan` | Apply playlists in Navidrome | `POST /api/apply/now` (during a running run via `pause_for()`) |
| Auto-apply | `playlists`, `scan` | Applied automatically | `AutoApply._fire()` (during a running run via `pause_for()`) |
| Daily refresh | `playlists`, `scan` or `pipeline()` | Daily refresh / Daily refresh (everything) | `daily_loop()` |
| Folder watch | depending on the settings, see below | Process new music (N files) | `watch.check()` |
| A new account that gets stars | `deezer` with `deezer_mode: "new"`, `playlists`, `scan` – only `deezer` while there are no ranks yet or without auto-apply | Stars for a new account | `stars_for_new_accounts()`, see [below](#accounts-for-the-stars) |
| Night analysis | `cover`, `deezer`, `analyse` – whatever is due –, with `night_until` | Sound analysis (at night) / Refresh Deezer (at night) / Missing covers (at night) | `_night_analysis()`, see [below](#night-analysis) |
| Continuation after a pause | the steps that were still open when the run was paused | name of the paused run + “ (continued)” | `TaskRunner._continue()`, see [Short pause](#short-pause-for-an-apply-pause_for) |
| Command line | arguments or `pipeline()` | automatic | `tuttiphon.py run` |

Without a given name, `_start()` names the run as follows: exactly the steps of `pipeline()` → “Update everything”;
`playlists` + `scan` → “Apply playlists in Navidrome”; only `deezer` → depending on the option `deezer_mode` (without
the option, the mode from the settings, `deezer_pipeline_mode()`) “Deezer: new songs”, “… new + not found”, “… songs
not found, once more”, “… full check” or “… recalculate stars”; otherwise the step titles joined with “ + ”.

`start()` checks for unknown steps and for none at all (`ValueError`) and whether a run is already in progress (`RuntimeError` “A task is
already running.”). Then it acquires the lock against other instances (see [below](#lock-against-concurrent-runs));
if that fails, it ends with `RuntimeError` “Another Tuttiphon instance (PC or Docker) is working right now – please
try again later.”. Checking, locking and starting happen under `start_lock`, so that a double click does not start two
runs. The run itself executes in a daemon thread; only the command line calls it in the foreground with
`background=False`.

### How a run proceeds

```mermaid
flowchart TD
  A["RUNNER.start(steps, **opts)"] --> B{"is a run already<br>active in this process?"}
  B -- yes --> X["RuntimeError"]
  B -- no --> D{"lock available?<br>(reports of the other instances,<br>.tuttiphon/task.lock)"}
  D -- "no (other instance)" --> Y["RuntimeError –<br>no run, no history entry"]
  D -- yes --> H["instance report: running"]
  H --> C["thread starts _run()"]
  C --> E["open log file in logs/"]
  E --> F["steps one after another:<br>_step_flac() … _step_deezer()"]
  F --> G["“■ Done. …”<br>entry in state/history.jsonl<br>release lock, report: not running"]
```

For each step, `_run_locked()` writes a heading (“━━ Title ━━”), calls `_step_<name>(ctx, **opts)` and records the
duration. An exception in one step does not stop the others. The shared `ctx["summary"]` collects each step's figures
for the history. Once the stop signal is set, the remaining steps are not started.

### Results

| Result | When |
|---|---|
| `ok` | the step ran through and did not return `False` |
| `warnung` (warning) | the step returned `False` (see the table below) |
| `fehler` (error) | exception in the step; the log gets “❌ message”, and for exceptions other than `RuntimeError` also the last line of the traceback |
| `abgebrochen` (canceled) | the stop signal was set – before the step began or while it was running (this also applies to the step that was running at the moment of cancellation, as long as it ends without an exception); likewise after a [short pause](#short-pause-for-an-apply-pause_for) for an apply |

When a step reports `warnung`:

| Step | `warnung` if … |
|---|---|
| `flac` | at least one file failed |
| `lyrics` | at least one search failed (e.g. network down) |
| `cover` | the services did not answer (`problem`) |
| `analyse` | a part failed or could not finish: music folder not reachable, results not saved, the AI process keeps crashing … – the other parts still ran |
| `scan` | stopped waiting for the scan after 4 h, or playlists are still missing after the second scan |
| `deezer` | songs were left for the next run because Deezer did not answer, or new songs because MusicBrainz or Navidrome did not (`away` and `skipped` in the summary) – not for ListenBrainz alone, and not for a Deezer that [has closed its interface](#when-deezer-closes-its-interface) |

`playlists` never reports `warnung`. A playlist that cannot be built only appears in the log; if no other one is there
to be written, the result is `fehler`. It is also `fehler` – with everything else written – when the playlist folder does
not take or give up a file (read-only, wrong permissions, disk full) or an account cannot be read right now, since
another try can make up for that, and when Navidrome reports no song at all although Tuttiphon has written playlists
before (Navidrome just starting, its music folder not mounted) – otherwise every mix would be written empty.

### Another try by itself

What runs in the background makes up for a failure without anyone having to look (`tasks.incomplete()`: `fehler`, or
`warnung` in any step except `scan`):

| Started by | Tried again | Remembered in |
|---|---|---|
| [Night analysis](#night-analysis) | only the failed steps, after 10, 20, 40 and 60 minutes, as long as the window lasts; then the next night | `state/night.json` |
| [Daily refresh](#daily-refresh) | after `fehler` or an interruption, `alles` from the first step on that failed: three times 15 minutes apart, then every hour, 10 attempts a day at most | `state/daily.json` |
| [Folder watch](#folder-watch) | from the first failed step on, after 15 minutes, 1 hour and 3 hours, then once a day for a week | `state/watch.json` |
| [Auto-apply](#auto-apply) and “Apply now” | writing the playlists and the scan, after 2, 5, 15 and 60 minutes; then with the daily refresh | memory (`AutoApply.owed`; after a restart the daily refresh takes over) |
| Play counts for the recap, backup | every hour until it worked | memory |

A run that was interrupted – the container was restarted or killed – counts as failed, one canceled by hand
(`TaskRunner.cancel_by_hand()`, `byHand` in the history) does not. If another try follows, the log says “↻ Another try
follows from … on.”, the history entry gets `again`, and no notification about the error is sent: only the last outcome is
worth one. So `again` is decided at the end of the run: if there is no time left for another try, the error is reported.
Two exceptions: when the folder watch goes over to one try a day, the failure is reported although another one follows. And
a step no further try does again is reported right away, although the entry has `again` for others: auto-apply only
writes and scans, so in a run whose playlists and Deezer step both failed, Deezer is worth a message (`final` in the entry
that `notify.after_run()` gets).

### Not the song's fault

`app/outage.py` decides for sound analysis, AI, loudness and fingerprints whether a failure says anything about the song.
It does not if the file cannot be opened right now, if ffmpeg, `fpcalc` or the AI process was ended from outside
(`SIGKILL`/`SIGTERM`, typically because memory ran out) or could not even start. Such a song is not marked, it stays due.
After 20 of them in a row (`LIMIT`) 12 random other songs are tried (`PROBE`): if none can be read either, the music
folder is gone and the part ends (“… songs in a row could not be read … – the next run carries on”) instead of trying
thousands of files. If others can be read, it goes on; at the end the files that still cannot be opened count as not
readable (wrong permissions, deleted) and wait 30 days like broken ones – `settle()`. The same end comes when the results
cannot be saved (disk full).

### Lock against concurrent runs

Within one process, `start_lock` (a `threading.RLock` – reentrant, because a run in the foreground (`background=False`)
ends inside `start()`) + `running()` prevent a second run. Across process and machine boundaries (PC via NFS
and Docker container on the NAS, or `tuttiphon.py run` next to the server), `_InstanceLock` ensures that only one
instance works at a time. `TaskRunner.start()` acquires the lock before the run thread starts:

1. `instances.busy_elsewhere()`: if another instance reports `running` in the shared folder (report younger than
   180 s; one from more than a day in the future does not count), there is no lock.
2. Lock file `task.lock` in the shared folder (`<playlist folder>/.tuttiphon/`, see
   [08-operations.md](08-operations.md#multiple-instances)), locked with `fcntl.lockf(LOCK_EX | LOCK_NB)` (POSIX lock,
   works over NFS if the server supports locks). The file gets permissions `0666` (via `fchmod` on the open file) so
   that PC and container can open it even as different users; if it has permissions `000` on the share, they are
   repaired. Because the shared folder is writable for everyone, the file is opened with `O_NOFOLLOW` – a link someone
   put in its place is removed first. If the lock fails
   (`EAGAIN`/`EACCES`), another instance is working right now.
3. If the file system does not support locks (`ENOLCK`, no `fcntl`, file cannot be created), only point 1 decides,
   instead of blocking everything.

Once it has the lock, `start()` immediately writes its own instance report with `running: true`, so that other
instances do not see it only a minute later. At the end of the run, `_run()` closes the lock file (which releases the
lock) and reports `running: false`.

Without the lock nothing starts: no run thread, no log file, no history entry. The caller gets the `RuntimeError` and
reacts on its own:

| Caller | Reaction |
|---|---|
| Interface, “Apply now” | HTTP 400 response with the message |
| Auto-apply | reschedules itself 20 s later |
| Daily refresh | does not record the day (or the new attempt) in `state/daily.json` and tries again in the next minute |
| Folder watch | does not advance `last` in `state/watch.json`, does not write `state/watch_files.json` and looks again in the next minute – the same files then still count as new (see [Folder watch](#folder-watch)) |
| Night analysis | does not mark the night as done and tries again in the next minute |
| Command line | prints “✕ …” and exits with code 1 |

### Live log and status

`TaskRunner.log()` strips ANSI color codes, shows bytes of a file name that are not valid UTF-8 as “?”
(`events.printable()`), splits multi-line text and appends each line as
`(sequence number, time, text)` to `lines`. The buffer holds at most 4000 lines; beyond that, the oldest 1000 are
discarded. Each line also goes to the log file at the same time (immediate `flush`). On the command line
(`TaskRunner(echo=True)`) each line additionally goes unchanged to standard output; in the server only the
non-indented, non-empty lines – header “▶ …”, step headings “━━ … ━━”, step messages, “❌ …”, “⏸ …” and “■ Done. …” –
go to the server log with date and time (`events.say()`, see [08-operations.md](08-operations.md#server-log)).
Indented detail lines, such as the duration “   (12 s)” or individual files, are only in the log file.

`status(since)` returns `running`, `name`, `steps`, the current `step` and its index `pos`, `durations` (seconds per
step), `elapsed`, `progress`, the `results` so far, `again` (it failed and another try follows by itself – as in the
history), `startedAt`, `finishedAt` and all lines with a number greater than `since`. The numbers count from 1 again
after a restart; `logId` tells the interface, which then fetches all lines anew.
`progress` comes from `app/progress.py`: the steps' modules report the part they are at (`progress.part(id, total,
until)`) and every item done (`progress.at(done)`) – conversion per file, lyrics, similar bands, Last.fm, sound analysis, AI,
loudness, fingerprints and Deezer per song or band, covers per album, playlists per playlist, the scan with the files
Navidrome has read; maintenance, learning, classification, sync, lyrics index and self-check only name their part.
The runner clears it at every step and at the end; the remaining time comes from the pace so far
([API](03-api.md#runs)). The interface polls `GET /api/task?since=<n>` regularly and so gets only new
lines. Users only see whether something is running – `lines` is always empty for them. The response also contains
`auto` = `AutoApply.state()`: `due` (seconds until the next auto-apply, or `null`) and, as long as an auto-apply is
scheduled and a run is in progress, `waiting: true` (see [Auto-apply](#auto-apply)). Details on the endpoints:
[03-api.md](03-api.md).

### Canceling

`POST /api/task/cancel` (administrator only) calls `RUNNER.cancel_by_hand()` – `cancel()` plus the note that nothing is
to start again by itself – and calls off a scheduled auto-apply. During a [short pause](#short-pause-for-an-apply-pause_for)
it drops the runs still queued as well: neither the apply nor the rest of the paused run starts, and the night, the new
music or the daily refresh that rest belonged to counts as canceled (`api_task_cancel()`).
`cancel()`

1. sets the stop signal `stop` (a `threading.Event`), which the steps check between two units (file, song, artist,
   block, scan status query) – only `playlists` always runs to the end –, and
2. terminates all registered subprocesses including their process group with `SIGTERM` (`os.killpg`). Subprocesses are
   started with `start_new_session=True` and registered and unregistered via `_track()`; a subprocess that only starts
   after the stop is terminated immediately.

Registered are the ffmpeg processes of the Opus conversion (including the complete decoding that checks the new file),
of the sound analysis and of the loudness measurement, `fpcalc`, as well as the analysis process of the AI sound
analysis (`ml_worker.py`). An Opus conversion terminated this way leaves no file behind (the `.part`
file is deleted, the original stays); a canceled sound measurement or AI analysis is discarded and repeated in the next
run. Short `ffprobe` calls (length, codec, tags) and extracting a cover run to completion. A running Navidrome scan
continues in Navidrome; Tuttiphon only stops waiting. The step that was running at the moment of cancellation gets the
result `abgebrochen`, as do all following ones.

### Short pause for an apply (`pause_for()`)

So that changed playlists do not wait for hours for an analysis or a Deezer full check, a run can pause briefly for an
apply. `TaskRunner.pause_for(steps, name, **opts)` pauses the running run, runs `steps` in between and then continues
with the rest. Only steps that pick up where they left off at the next start may be paused (`PAUSABLE` = `flac`,
`lyrics`, `cover`, `analyse`, `deezer`): Opus converts the remaining files, lyrics and Deezer skip what has already been
searched or rated, covers are fetched for what is still missing, sound analysis and AI know their finished songs from
`state/audio.json` and `state/ml.json`.

`pause_for()` checks under `start_lock` (`can_pause()`) and returns `False` (nothing happens) if

- no run is in progress, the run is already ending (`_ending`, see below), is already being canceled (`stop` set) or a
  pause is already queued (`_chain` not empty),
- the open steps – the running one and all after it in the step list (`steps[_pos:]`, `_pos` = position of the running
  step, so a step that occurs twice counts by its position) – are not **all** in `PAUSABLE`. A run that still has
  `playlists` or `scan` ahead of it writes the changes anyway and is waited for.

Otherwise it queues two runs in `_chain` – `(steps, opts, name)` and `(open steps, options of the running run,
“<name> (continued)”)`; if the English form of the name (`i18n.english()`) already ends in “(continued)”, it stays as it
is –, writes “⏸ Short pause for “<name>” – this run continues afterwards.” to the log and calls `cancel()`. The paused
run ends as after “Cancel” (running and open steps `abgebrochen`, its own history entry). At the end of `_run()` – after
the instance lock is released – it takes `_chain` under `start_lock` and sets `_ending` at the same time, so a pause
either gets into this chain or is refused; it never lands in a chain nobody continues. `_start()` resets `_ending` for
the next run. `_continue()` then gets the chain (`_rest`; `busy()` is true as long as it is at work): a separate thread waits for the run thread to end and starts the
queued runs one after another via `start()`, each only after the previous one has ended. If a start fails
(`RuntimeError`, e.g. another instance or another trigger was faster), it retries up to 180 times at 10 s intervals
(up to half an hour); after that it logs “⚠ “<name>” could not be continued – the next run catches up.”, and the
following queued runs are dropped too. `cancel_by_hand()` empties `_chain` and `_rest`, also under `start_lock`.

| Run | When pausable |
|---|---|
| Night analysis and all runs that consist only of `flac`, `lyrics`, `cover`, `analyse`, `deezer` | always |
| “Update everything”, daily refresh `alles` (with all steps) | only in the last step `deezer` – before that, `playlists` and `scan` are still pending |
| Folder watch | only once the first `scan` is done and no `playlists` or `scan` is pending: without classification during `analyse` and `deezer`, with classification (second `playlists` + `scan`) only during `deezer` |
| `playlists` + `scan` (applies, daily refresh `playlists`) | never |

The continuation gets the same options as the paused run (for the night analysis the same `night_until` and `night_end`, for the folder
watch the same file lists). Time limits (`budgetMinutes` etc.) start afresh in the continuation. Callers are
`AutoApply._fire()` and `POST /api/apply/now`, both with `["playlists", "scan"]`.


### History and log files

Each run writes a log file `logs/<YYYY-MM-DD_HHMMSS>_<steps>.log` (e.g. `2026-10-12_053000_playlists-scan.log`), each
line prefixed with `[HH:MM:SS]`. At the end, `_run_locked()` appends a line to `state/history.jsonl` – also after an
exception (`finally`):

```json
{"start": "2026-10-12T05:30:00", "end": "2026-10-12T05:31:12", "name": "Daily refresh",
 "steps": ["playlists", "scan"], "results": {"playlists": "ok", "scan": "ok"},
 "summary": {"playlists": {"written": 3, "unchanged": 40, "removed": 0, "failed": 0},
             "scan": {"files": 22400, "changed": 1, "deleted": 0, "missing": 0}},
 "log": "2026-10-12_053000_playlists-scan.log", "dryRun": false}
```

`byHand` is added when someone canceled the run, `again` when another try follows by itself, `music` (Unix time of the
first run) for new music from the folder watch. A log or history that cannot be written (disk full) does not stop the
run; the server log says so. An entry the history cannot take stays in memory and is written with the next run – so a daily
refresh that went well does not count as failed.

Both files get permissions `0664`. A run that does not start at all because of the lock leaves neither a file nor an
entry. A run that was killed has a log file, but no entry. The daily
tidy-up deletes logs after 90 days and trims `history.jsonl` to the last 2000 lines ([Daily tidy-up](#daily-tidy-up)).
The interface shows the newest 60 (`GET /api/history`); a log file is served by `GET /api/log?file=…` (the last
400,000 characters, only files from `logs/`). What `summary` contains per step and how `state/` is structured:
[02-data-model.md](02-data-model.md).

### Dry run

The option `dry_run` is passed to every step. What each step does in a dry run:

| Step | In a dry run |
|---|---|
| `flac` | lists the files, what would happen to the original and which cover would be saved from the file; converts nothing. The archive checks run too (without the write test); an archive name taken by a different file shows the free name the original would get. |
| `lyrics` | lists the `.txt` files to be deleted; **still queries the providers**, but saves neither lyrics nor `state/lyrics.json` |
| `cover` | **still asks the services** and lists the covers it would save; saves neither covers nor `state/covers.json` |
| `analyse` | measures nothing (no AI either), asks no source for similar bands and saves nothing; only reports “(dry run) Similar bands and sound analysis skipped. Classification: N confident suggestions.” (confidence of 0.6 or more) |
| `playlists` | shows which files would be written or removed; writes nothing, does not change the configuration, does not evaluate mix periods and does not record a mix selection |
| `scan` | starts no Navidrome scan, no sync and no self-check; only reports “(dry run) [Full] Navidrome scan and sync skipped.” |
| `deezer` | queries Deezer and logs the stars; sets no stars and does not save `state/deezer.json` |

So a dry run changes neither music, lyrics or playlist files nor Navidrome nor `state/`. As in every run, only the
instance report and the lock file are written, plus the log file and the history entry with `"dryRun": true`.

### Run options

| Option | Step | Effect | Interface / command line |
|---|---|---|---|
| `dry_run` | all | dry run (see above) | home page “Dry run without changing anything”, lyrics/Opus “Dry run” / `--dry-run` |
| `full_scan` | `scan` | full instead of quick scan | home page / `--full-scan` |
| `deezer_mode` | `deezer` | `new`, `missing`, `full`, `recalc`, `refresh` | Deezer buttons / `--deezer-mode`; `refresh`: night analysis only (`POST /api/task` takes it too) |
| `overwrite_manual` | `deezer` | also overwrite manually set stars | Deezer card / `--overwrite-manual` |
| `lyrics_all` | `lyrics` | also songs recently searched without success, no time limit | “Retry recent misses too” / `--lyrics-all` |
| `lyrics_full` | `lyrics` | no time limit | “Search all missing now” / – |
| `analyse_full` | `analyse` | similar bands, sound analysis and AI sound analysis without a time limit | “Analyze everything without a time limit” / – |
| `lyrics_files` | `lyrics` | only these files, tags from the file | folder watch only |
| `flac_files` | `flac` | convert only these files, without the waiting time `minAgeMinutes` | folder watch only |
| `night_until` | `analyse` | sound analysis and AI without a time limit, but at the latest until this point in time (a `time.time()` value); the similar bands keep their time limit | night analysis only |
| `night_end` | – | the night the run belongs to (end of the window): what is over or failed is noted in `state/night.json` | night analysis only |
| `new_files`, `new_since` | `analyse` | only these new files; what is over or failed is noted in `state/watch.json` | folder watch only |
| `retry` | – | after an error the schedule starts the run again (no notification) | daily refresh only |

`api_task_start()` accepts only the first seven options from the request body and validates `deezer_mode`.

## “Update everything”

“Update everything” is the run with the steps from `pipeline()`: the list `settings.pipeline` from the configuration,
put into the fixed order of `PIPELINE` (the order in the configuration does not matter). If the key is missing, all
seven steps run. The selection is made under Settings → Automation; `_validate_settings()` only allows known steps
without duplicates. The page keeps at least one step; with an empty list (written by hand) nothing starts, and the button,
the command line and – once a day – the server log say that no step is chosen.

```text
flac → lyrics → cover → analyse → playlists → scan → deezer
```

The order has reasons: lyrics, sound analysis and the mixes work with the new Opus files – the song list still names the
originals until the scan, `Library.real_path()` gives the new file for them (`opus.moved_to()`, see
[Conversion](#conversion)); the classification (`analyse`) can assign bands to a music world before `playlists` writes;
`scan` reads in the new playlists; after the scan, Deezer also rates the songs that Navidrome has only just learned about.

Time limits keep a run from taking hours after large imports – whatever is not finished is handled in the next run:

| Part | Setting | Default | No limit |
|---|---|---|---|
| Lyrics search | `settings.lyrics.budgetMinutes` | 5 min | `0`, `lyrics_full`, `lyrics_all` |
| Similar bands (per source: ListenBrainz and Deezer, then Last.fm) | `settings.analysis.bandBudget` | 3 min | `0`, `analyse_full` |
| Sound analysis | `settings.analysis.budgetMinutes` | 10 min | `0`, `analyse_full`; night analysis until the end of its window |
| AI sound analysis | `settings.analysis.mlBudget` | 15 min | `0`, `analyse_full`; night analysis until the end of its window |
| Audio fingerprints | `settings.analysis.budgetMinutes` | 10 min | `0`, `analyse_full`; night analysis until the end of its window |
| Waiting for the scan | fixed | 4 h | – |

Opus conversion and Deezer have no time limit for the run; a single song that hangs while converting is ended (see
[Checks](#checks)).

## Step `flac`: Convert music

`_step_flac()` calls `opus.run(cfg, log, stop, track, dry_run, files)`. If `settings.opus.enabled` is off, the step
ends with a message. Without `ffmpeg` or `ffprobe` in the `PATH`, without an existing music folder, and for AAC
without the package `mutagen`, it aborts with `RuntimeError`. With `original: "archive"` and files to convert it also
aborts – before converting anything – when the archive folder is the music folder or lies inside it (the originals there would be
converted again, and the archive would nest into itself), when it does not exist (it is never created – in the
container a missing `/archive` mount would otherwise put the originals into the container, where the next update
deletes them) or when it is not writable (`archive_problem()`, with a real write test). Otherwise every song would get
its new file while the original cannot be moved – and the next run would find the same originals again. For the same
reason a song for whose original the archive has no room is not converted (see [Checks](#checks)).

`opus.target()` determines the target from `settings.opus.codec`:

| `codec` | File | Bitrate | Intended for |
|---|---|---|---|
| `opus` (default) | `<name>.opus` | `bitrate`, default 160 | Android (Symfonium): smallest |
| `aac` | `<name>.m4a` | `aacBitrate`, default 224 | Apple devices: they play AAC everywhere |

The switch only applies to new conversions; finished files stay as they are (converting lossy into lossy would degrade
the sound).

### Which files

In a normal run (`files` is `None`), `find_sources()` searches the music folder (`paths()["music"]`, see
[08-operations.md](08-operations.md)) recursively:

- Folders starting with `@`, `#` or `.` are skipped (Synology metadata `@eaDir`, recycle bin `#recycle`, hidden
  folders), as are files starting with `._`.
- The extensions follow from `settings.opus.formats`:

  | Format | Extensions |
  |---|---|
  | `flac` | `.flac` |
  | `wav` | `.wav` |
  | `aiff` | `.aif`, `.aiff` |
  | `ape` | `.ape` |
  | `wv` | `.wv` |
  | `alac` | `.m4a` – only if `ffprobe` reports the codec `alac` (AAC in `.m4a` is left untouched) |

- Files whose last change (`changed_at()`: `max(mtime, ctime)`) is more recent than `minAgeMinutes` are left alone – an
  import may still be writing. A modification time more than 5 minutes in the future (wrong clock) does not count, then
  only `ctime` does.
- With `original: "keep"`, originals that already have a file with the target extension (`.opus` or `.m4a`) next to
  them are dropped – they count as converted and are not checked again. ALAC → AAC would have the same name (`.m4a`);
  with `keep`, such a file is therefore left alone entirely.
- The list is sorted by path. For the settings page (`GET /api/opus/info`) it is cached for 10 minutes; the step itself
  always searches afresh.

The folder watch passes its new files instead (option `flac_files`). Of these, only those remain whose extension
matches `formats`, that still exist, that are really ALAC in the case of `.m4a` and – with `keep` – that do not yet
have a file with the target extension next to them. `minAgeMinutes` does not apply to this list; the watch reports
files only once they have been unchanged for 120 s.

In both cases, symbolic links to single songs come first, and the rest only after all of them: once the song itself is
converted and archived or deleted, a link to it would lead nowhere.

### Conversion

For each file (`convert()`), in parallel with `settings.opus.jobs` threads:

```shell
# Opus
ffmpeg -nostdin -v error -y -i <source> -map 0:a:0 -c:a libopus -b:a <bitrate>k -f opus <folder>/.<file>.opus.encode.<random>.part
# AAC
ffmpeg -nostdin -v error -y -i <source> -map 0:a:0 -map_metadata -1 -c:a aac -b:a <aacBitrate>k -movflags +faststart \
       -f ipod <folder>/.<file>.m4a.encode.<random>.part
```

- The target is `<name>.opus` or `<name>.m4a` in the same folder. ffmpeg first writes to a hidden temporary file that
  `config.new_temp()` creates beforehand as a new, empty file under a unique name: `.<file>.<ext>.encode.<random>.part`
  with the source's file name (`.Song.flac.opus.encode.3f9a…part`; a long one is cut, see
  [Temporary files](02-data-model.md#temporary-files)), created with `O_EXCL | O_NOFOLLOW` (never
  into an existing file or through a link someone put into the album folder); ffmpeg then writes into it (`-y`). Whatever
  goes wrong until it is renamed, it is deleted again.
- **More than two channels:** libopus only takes certain arrangements (`OPUS_LAYOUTS`). `_opus_layout()` therefore adds
  a filter where needed (`-af aformat=channel_layouts=…`): 5.1(side) and 5.0(side) – common for music from DVDs –
  become 5.1 and 5.0, everything else (2.1, 4.0 …) goes into 5.1, or 7.1 with more than six channels, where no channel
  gets lost.
- **Complete?** With `-v error`, ffmpeg prints only errors; any message about the audio while converting (a cut-off WAV,
  a damaged FLAC frame) counts as failure, even if ffmpeg ends with exit code 0 – messages about an embedded picture do
  not (`audio_errors()`). Then `verify()` decodes the new file
  completely (`ffmpeg -i <new> -map 0:a:0 -ac 1 -ar 8000 -f u8 -`, counting the samples) and compares that with the
  length the source **declares** (`declared_length()`): FLAC from `STREAMINFO` (total samples / sample rate), WAV from
  the size of the `data` chunk (PCM only), AIFF from the `COMM` chunk, everything else from `ffprobe`. A file that is
  still being copied or was never fully downloaded (zeros where audio should be – older ffmpeg versions such as
  6.1 skip them silently, newer ones report decoding errors) still declares its full length, the decoded result is shorter. More than 0.3 s difference (AAC pads up to one frame) or
  any decoding error → the conversion fails, the original stays. The decoding is registered with the runner like the
  conversion. If the run is canceled meanwhile, `convert()` returns `stop`: no error and no word about the file; if ffmpeg
  is ended from outside (out of memory), the error says so and does not blame the file.
- **Opus tags:** ffmpeg writes tags into `.opus` itself, but joins several values of a field into one (`ARTISTS` of a
  FLAC becomes `Anna;Niklas` – one artist nobody knows) or keeps only the first (ID3, APEv2, MP4) and gives the
  MusicBrainz IDs of ID3 and MP4 names with spaces that Navidrome does not read. `copy_tags_opus()` therefore replaces
  them with what mutagen reads in the source: the Vorbis comments of a FLAC one to one (without picture, encoder and
  channel mask), from WAV/AIFF, APE/WavPack and ALAC field by field under the Vorbis names (`source_tags()`; a value
  noted under two names of a field comes once); what only ffmpeg reads stays (RIFF `INFO` in WAV, text chunks in AIFF).
  Afterwards every value is compared; a missing one makes the conversion fail. Without mutagen (PC without the package)
  ffmpeg's tags stay as they are. Files converted by 2.6.0 or earlier keep their joined values.
- **AAC tags:** In `.m4a`, ffmpeg writes only the common fields. `copy_tags_mp4()` therefore uses mutagen to transfer
  all tags of the source the way MusicBrainz Picard stores them in MP4 and Navidrome reads them (Navidrome's
  `resources/mappings.yaml`): title, artist, album etc. into the iTunes fields (`©nam`, `©ART`, `aART`, `trkn`,
  `disk`, `©lyr` …), MusicBrainz IDs as `----:com.apple.iTunes:MusicBrainz Track Id` etc., everything else (ISRC,
  LABEL, ARTISTS, REPLAYGAIN_* …) as `----:com.apple.iTunes:<NAME>`; multiple values stay multiple. Tags are read from
  Vorbis comments (FLAC), APEv2 (APE, WavPack) and ID3 (WAV, AIFF; `source_tags()`); if mutagen finds neither title
  nor artist there (RIFF `INFO` in WAV, text chunks in AIFF), the tags as `ffprobe` reads them fill the gaps. ALAC
  carries over its MP4 fields unchanged. The cover is added as `covr` (the front cover). Afterwards a spot check
  (title, artist, MusicBrainz ID) verifies that the values are really readable in the file; otherwise the conversion
  counts as failed.
- **Values** arrive exactly as they are in the source, spaces around them too: for Navidrome “Song ” and “Song” are two
  titles, so the song would get a new ID ([Song IDs](#song-ids)) and lose its plays and stars.
- **Dates:** each one stays what Navidrome takes it for. In libraries created before Navidrome 0.65 the release date is
  part of the album ID – if a song got one through the conversion, it would be a new song without plays, stars, favorites
  and its places in playlists. Navidrome reads the date from `DATE`, `TDRC` and APEv2 `Year`, the release date from
  `RELEASEDATE`, `YEAR`, `TDRL` and MP4 `©day` (`©day` also as the date). So `DATE` goes into AAC as
  `----:com.apple.iTunes:DATE`, not as `©day` (programs that only know `©day` show no year then), `YEAR` as
  `RELEASEDATE`, and `©day` of an ALAC goes into Opus as `DATE` and `RELEASEDATE`. The exception is new music from the
  folder watch: if the `.m4a` of the same album in the folder carry `©day` (converted by 2.6.0 or earlier, or bought), it
  gets `©day` too, otherwise Navidrome would show the album twice (`_album_has_day()`).
- **Albums in one file:** an `Album.flac` with an `Album.cue` next to it stays as it is – its songs are only in the sheet, which
  names the original (`_cue_stems()`); the log says how many.
- **Tags arrived?** For both formats: if `ffprobe` sees a title or an artist in the source, but neither in the new
  file (`tags_lost()`), the conversion counts as failed.
- **ALAC → AAC** keeps the same name (`.m4a`): the new file replaces the original in one step (`os.replace`) – with
  `archive` once the original is in the archive too ([below](#archive-keep-or-delete-the-original)).
- Only the first audio stream is taken (`-map 0:a:0`); images embedded in the file (for FLAC a separate picture stream)
  are **not** carried over by ffmpeg.
- **Cover:** that is why the front cover is written with mutagen – into Opus by `copy_tags_opus()`
  (`METADATA_BLOCK_PICTURE`, picture type 3, as in FLAC), into AAC as above – every song keeps its own cover, also in a
  folder of singles. `front_cover()` takes the picture marked as front cover, otherwise the first one. What kind of image
  it is, the first bytes say (`_image_type()`: JPEG, PNG, WebP, GIF, BMP), not the type noted next to it. Opus takes it
  as it is; MP4 only knows JPEG and PNG, so others become PNG there. Something that is no such image is left out, with a
  warning in the log. A cover that cannot be written, or an original that cannot be read at that moment, makes the
  conversion fail – never “no cover”. Without mutagen nothing is embedded in Opus.
- In addition `keep_cover()` saves the front cover as a file once the new file has passed all checks (for both target
  formats) – only if there is no cover image in the folder yet (file name `cover`, `folder`, `front` or `album` with
  extension `.jpg`, `.jpeg`, `.png`, `.webp`) and all songs in the folder belong to the same album (`single_album()`: the
  same `album` tag – or none at all – according to `ffprobe`, remembered per folder for the run). A folder of singles or
  a mixed folder gets no common image. JPEG becomes `cover.jpg`, PNG becomes `cover.png`, other formats are not saved. The
  image goes into a hidden temporary file (`config.new_temp()`: `.cover.jpg.cover.<random>.part`, a new file, never
  through a link), which is renamed only if no other cover image has appeared in the meantime; permissions `0644`, owner as below. Existing cover files stay as they are.
- The ffmpeg process of the conversion is registered with the runner and terminated on cancel.
- `opus.RECENT` remembers every newly created file (path → time); the folder watch therefore does not mistake it for
  new music (after a restart: [Folder watch](#folder-watch), point 4).
- `opus.MOVED` remembers every original that was archived or deleted. Navidrome's song list names it until the next scan
  has been read; until then `Library.real_path()` returns the new file (`moved_to()`) – so the other steps of the run, and
  playlists written during a pause of the conversion, find it. An original put back counts again.

### Checks

| Check | Consequence |
|---|---|
| Another source in the same folder would become the same file (`Song.flac` and `Song.wav` with both formats on) | error for both, both stay – “please rename one of the two” |
| Mode `archive`, the archive folder has gone missing during the run | error, the original stays |
| Mode `archive`, the free space there is smaller than the original plus 10 MB (`_Room`; with several `jobs` the songs on their way count too), or writing there has already failed in this run for lack of space (a quota does not show in the free space) | error before converting, the original stays – otherwise the song would lie in the music folder twice. A smaller song may still fit |
| Mode `archive` and a file with the same name already exists in the archive | byte-identical (an earlier run was interrupted after copying to another volume, or the original could not be deleted there): counts as archived – after the conversion only the original in the music folder is removed. Different: the original goes to the archive under a free name (`Song (2).flac`); the file there stays untouched. Cannot be compared right now: error, the original stays. Checked before the conversion and again before moving |
| Target file already exists (only possible with `archive`/`delete`; with `keep` such an original is not selected; not for ALAC → AAC) | not the target codec (`ffprobe`) → error, the original stays. Otherwise `verify()` as above: complete → “Opus/AAC already existed”, continue with the original (a file still at `0600` from an interrupted run gets `0644`); incomplete → error “The existing … file is incomplete …” – or, if the archive holds an original of the same name in another format, “… belongs to another original …” (that Opus file is not the one to delete) |
| ALAC → AAC with `original: "keep"` | error, the original stays (both would have the same name) |
| ffmpeg ends with an error or prints one, the tags or the cover cannot be written, title/artist got lost, or the decoded `.part` file is not as long as the source declares | `.part` is deleted, error with the reason (for ffmpeg the last 300 characters of its output), the original stays |
| ffmpeg is not done with the new file after an hour (`ENCODE_LIMIT`; a recording that plays longer: after its length, at most a day) – it hangs | ffmpeg is ended (`SIGKILL` to its process group), `.part` is deleted, error “the conversion took too long”, the original stays; the run goes on with the next song, the next run tries this one again |
| everything fine | `os.replace()` turns `.part` into `.opus` or `.m4a` |

The original is touched only after a verified new file exists. Before that, `config.flush()` has the new file – and a copy
in the archive – written to the disk itself (`fsync`, on the file opened for writing: SMB shares only do it then), so
that a power cut cannot take the original and what replaces it from memory; if this fails, the original stays. An error
in one file does not stop the others. At the end the log says “Done: N converted, M errors.”, the history `{"converted": N, "errors": M}`.

### Archive, keep or delete the original

| `settings.opus.original` | What happens |
|---|---|
| `archive` (default) | the original goes to `<archive>/<same relative folder>/<file>` first (`copy_to_archive()`: a second name for the same file on the same volume, a hard link; on another one, or without hard links, a hidden copy – `config.temp_copy()`: a new file `.<file>.copy.<random>.part` with `O_EXCL \| O_NOFOLLOW`, times and permission bits of the original –, size checked, on the disk (`flush()`), renamed). Only then the new file gets its name in the music folder and the original is deleted there, with a few attempts: a scan by Navidrome while both lie there would make the new file another song, without the plays and stars of the original. If the archive takes no copy, or the new file does not get its name, only the original stays; if only deleting fails, the next run does that. Never overwrites anything (see the checks above) |
| `keep` | the original stays next to the new file; later runs skip it as long as the file with the target extension is next to it. For Navidrome these are two songs ([Song IDs](#song-ids)) |
| `delete` | the original is deleted |

The archive folder is `paths()["archive"]`: `ARCHIVE_DIR` from the environment, otherwise `settings.paths.archive`,
otherwise `Archiv`; relative paths are relative to the **parent** folder of the
music folder. It must lie outside the music folder: the settings refuse an archive that is the music folder or inside
it (`config.archive_in_music()`, also `POST /api/paths/check`), and the step does not run with such a folder from
`docker-compose.yaml` either. The archive folder itself must exist; only the subfolders below it are created.

### Song IDs

Plays, stars, favorites and playlists in Navidrome belong to a song's ID, and so does everything Tuttiphon stores per song.
Navidrome (checked with 0.65) recognizes a file again that was moved, renamed or converted, or whose tags were changed in
its place, and keeps the ID. A song gets a new one – and starts without plays, stars and favorites, for all accounts – when

- the tags that identify it (title, track number, album, album artist, in older libraries the release date) change together
  with the file name, extension or folder – this is why the conversion carries the tags over exactly, dates included;
- the new file was read in while the old one was still there. So with `keep`, deleting the originals later (also by
  switching to `archive` or `delete`) loses what belongs to them; with `archive`, the new file only appears once the
  original is in the archive.

### Owner and permissions

`_own()` sets permissions explicitly so that no unreadable files are created on the NAS share:

- the new file and a cover saved from the file: `chmod 0644`, before renaming and once more afterwards,
- every folder in the archive that is created now: `chmod 0755` (existing folders keep their permissions and owner –
  e.g. setgid or group write),
- in each case additionally `chown` to `settings.opus.owner` (`UID:GID`, e.g. `1000:1000`; empty = no `chown`). Without the right to do so
  (as a normal user over NFS), the owner silently stays as it is.

### Settings `settings.opus`

| Key | Default | Allowed | Meaning |
|---|---|---|---|
| `enabled` | `false` | | step on/off |
| `codec` | `"opus"` | `opus`, `aac` | target format |
| `bitrate` | `160` | 48–320 | kbit/s for Opus (libopus) |
| `aacBitrate` | `224` | 64–320 | kbit/s for AAC (ffmpeg's built-in encoder `aac`) |
| `formats` | `["flac"]` | `flac`, `wav`, `aiff`, `ape`, `wv`, `alac` | source formats |
| `original` | `"archive"` | `archive`, `keep`, `delete` | what happens to the original |
| `minAgeMinutes` | `10` | 0–1440 | waiting time after the last change to a file (not for files from the folder watch) |
| `owner` | `""` | `UID:GID` or empty | owner of new files and archive folders; empty = the user Tuttiphon runs as |
| `jobs` | `1` | 1–8 | simultaneous conversions |

## Step `lyrics`: Find & tidy up lyrics

In a normal run, `_step_lyrics()` calls `lyrics.run(cfg, lib, …)` with the song list from the library cache
(`CACHE.get()`). Only the folder watch uses `fetch_files()` (see [below](#folder-watch)). `run()` needs the music
folder (otherwise `RuntimeError`) and does two things, each of which can be turned off separately:

1. **Tidy up** (`settings.lyrics.cleanup`): `cleanup()` searches the music folder (without `@`/`#`/`.` folders) and
   deletes every `<name>.txt` that has a `<name>.lrc` with synced lyrics next to it – at least one timed line with
   words (`has_synced_lines()`). Next to an empty `.lrc`, one with only header tags (`[ar: …]`) or only the
   instrumental marker `[au: instrumental]`, the `.txt` stays.
2. **Search** (`settings.lyrics.fetch`): `fetch()`.

### Which songs are searched

`_plan()` goes through all songs of the library. Navidrome's own API supplies the real file path
(`Library.real_path()`, relative to the music folder); it also reports which songs have embedded lyrics. There is a
single directory listing per folder.

| Situation | Decision |
|---|---|
| audio file not (or no longer) present | skipped, not counted |
| `<name>.lrc` present or lyrics embedded in the file | done (“synced”) |
| only `<name>.txt` present | “text only” – searched again if `upgradePlain` is on and the last attempt was not recent |
| nothing present | searched, unless the last attempt was recent |

“Recent” means: the last attempt (from `state/lyrics.json`) was less than `retryDays` × spread factor ago. The spread
factor (0.80 … 1.19) depends on the last bytes of the song ID, so that not all retries fall on the same day.
`lyrics_all` lifts this block. The list is sorted by date added, **new songs first**.

### Providers

`settings.lyrics.providers` is an ordered list `[{"id": "lrclib", "on": true}, {"id": "netease", "on": false}]`.
`lookup()` asks the enabled providers in order, each first with the artist name and then with a shortened version
(cut off before “ feat. ”, “ feat ”, “ ft. ”, “ featuring ”, “ & ”, “, ” or “;”):

- Synced lyrics win immediately.
- Plain text or “instrumental” is remembered, and the next provider is asked for a synced version. If none finds one:
  plain text beats “instrumental”; on a tie, the first find wins. So “instrumental” no longer ends the search.
- If a provider already returns something with the full artist name, `lookup()` does not ask it again with the
  shortened version. Hits for the shortened version must name this artist, alone or beside others (`_names()`): “Sam” is
  not “Sam Smith”.
- The title of a hit must fit (`_title_fit()`, in any script, without accents and punctuation): the same, the same apart
  from additions (brackets, “ - Remastered 2011”, “feat. …”), or at least 85 % alike with the same numbers. A longer title
  (“Home Sweet Home” for “Home”) or another number (“Part II”, “Part III”) is another song.

| | LRCLIB (`Lrclib`) | NetEase (`NetEase`) |
|---|---|---|
| Interface | `https://lrclib.net/api` | `https://music.163.com/api` (unofficial) |
| Requests | one at a time, at most 1.4/s – it allows about 90 a minute | at most 2/s |
| Search | `/search?artist_name&track_name`; hits with more than 3 s length difference are dropped, as are hits with “instrumental” in the title if the song's own title does not contain the word (“Song (Instrumental)” is not the vocal version); the title must fit – the same one (also apart from additions) comes before one that is only alike, then synced > text > instrumental, then the same album, then the same additions | `/search/get` with “artist title”, 8 hits; the title must fit (the best one wins), the artist must be contained, length ±3 s; compared in any script (`_norm()`: lower case, without accents, brackets and punctuation), a song without title or artist finds nothing |
| Follow-up | if there are hits but none that fits: `/get-cached` with artist, title, album, duration | `/song/lyric?id=…`; credit lines (作词, 作曲 …) are removed |

Both providers get the user agent `Tuttiphon/<version> ( https://github.com/seluce/tuttiphon )`. Responses 400/404
count as “nothing found”; for 429 and 5xx as well as network errors, the request is retried up to twice, after which the song counts as an error and is tried again in
the next run. `_Http` keeps the pace for all threads together, repeats included. If a provider asks for a pause
(`Retry-After`), no thread sends anything to it before that is over (plus up to 30 %); without this, the pause is a few
seconds. The waiting ends at once on “Cancel”, and if it would outlast the time limit, the rest follows in the next run.

After five songs in a row without an answer (`GIVE_UP`), or if the pause is longer than two minutes (`MAX_PAUSE`), the
provider is not asked again in this run: one warning (“⚠ Lyrics: … does not answer …”), the rest stays due. The other
provider is still asked, but only synced lyrics from it are saved then – everything else stays due as well, because the
first one might have something better.

A folder that cannot be written to is not searched any further in this run; after `LOCKED` = 20 such folders and nothing saved
the search ends. One line at the end says how many folders it was, and their songs stay due.

### Saving

`_write()` puts the file next to the audio file, using `write_atomic()` (permissions `0664`):

| Result | File | Condition |
|---|---|---|
| synced | `<name>.lrc` | no `.lrc` there yet – one that someone saved during the search stays (result `plain-had`) |
| instrumental | `<name>.lrc` with `[au: instrumental]` | `instrumental: "mark"` and no `.txt` next to it – an existing text is never replaced by the marker (result `plain-had`, the `.txt` stays); with `"skip"` nothing is written (result `skip`) |
| text only | `<name>.txt` | `savePlain` on and no `.txt` there yet |

If a synced `.lrc` is written and a `.txt` was next to it, the `.txt` is deleted (if `cleanup` is on). Navidrome reads
both file types at the next scan.

Counting works like this: `synced`, `plain` and `instrumental` as found; `none` (nothing found) and `skip`
(instrumental, but not to be marked) as “not found”; `plain-had` (only plain text or “instrumental” found, and the
`.txt` was already there) neither as found nor as “not found”.

### Attempt list and time limit

`state/lyrics.json` remembers the last attempt per song ID as `[timestamp, result]` (result `synced`, `plain`,
`instrumental`, `plain-had`, `none`, `skip`). Failed attempts due to network errors are not remembered. In addition
there are `lastRun`, `backlog` (what stayed open because of the time limit or a cancellation) and `summary` (totals:
all, synced, text only, missing) for the settings page (`GET /api/lyrics/stats`). It is saved every 250 songs and at
the end; never in a dry run. If that fails (disk full), the search ends there and the step with a warning (“⚠ Lyrics: the
results could not be saved …”) – the next run would ask for the same songs again. The format is described in
[02-data-model.md](02-data-model.md).

The time limit (`budgetMinutes`) is checked before each song. Whatever is still on the list after that is counted as
“later” and reported in the log as “… more follow in the next run (time limit)”. The search runs with
`settings.lyrics.workers` parallel threads.

### Settings `settings.lyrics`

| Key | Default | Allowed | Meaning |
|---|---|---|---|
| `cleanup` | `true` | | delete duplicate `.txt` (also after a synced find) |
| `fetch` | `true` | | search for missing lyrics (also in the folder watch) |
| `savePlain` | `true` | | also save plain text as `.txt` |
| `upgradePlain` | `true` | | search songs that only have a `.txt` again later for synced lyrics |
| `instrumental` | `"mark"` | `mark`, `skip` | mark instrumentals as `.lrc` or write nothing |
| `retryDays` | `30` | 1–365 | search again only after this many days (spread) |
| `workers` | `6` | 1–8 | songs searched at the same time; LRCLIB is still asked for one at a time |
| `budgetMinutes` | `5` | 0–600 | time limit in the run, `0` = none |
| `providers` | LRCLIB on, NetEase off | `lrclib`, `netease` | order and on/off of the providers |

## Step `cover`: Fetch missing covers

`albumcover.run()` fetches Navidrome's album list (native API) and takes only albums for which Navidrome knows **no**
image at all (`imageHash` empty, not `missing`), whose songs are in exactly one folder – and that folder contains only
this album (otherwise loose files or a singles folder would get one image for all) –, that have been in Navidrome for
at least two days (Lidarr saves covers itself on import) and whose folder contains no image file
(`cover|folder|front|album` + `.jpg/.jpeg/.png/.webp`, `opus._folder_has_cover()`). Source: Cover Art Archive via
`mbzAlbumId`, then `mbzReleaseGroupId` (500 px), otherwise Deezer (album and artist name must match without
parenthetical additions, in any script – names of nothing but signs like “÷” exactly –, `cover_xl`; a hit with the same
additions, e.g. “(Live)”, comes first). An image must be JPEG or PNG, at least 8 KB and – checked with Pillow – 250
pixels. It is saved as `cover.jpg`/`cover.png` with `write_atomic()` (permissions 0644, owner from
`settings.opus.owner`), never over an existing image – the step checks once more right before writing. At most 60
albums per run, a one-second pause per album; the result per album goes to `state/covers.json`, and anything not found
is tried again only after 30 days. A service that does not answer (`NoAnswer`: not reachable, overloaded) has not said
that there is no cover: the album stays due – unless it is Deezer and that [has closed its interface](#when-deezer-closes-its-interface):
then only the Cover Art Archive counts. After five in a row (`GIVE_UP`) the step ends with a warning, and the search is
due again right away instead of in a week (`save_state(done=False)` dates the file eight days back). An album whose folder refused
the file (read-only) comes last from then on; after five refusals in a row the step ends with a warning, too. Navidrome reads the
covers at the next scan. Besides “Update everything”, the step
runs once a week in the night analysis (`albumcover.due()`: `state/covers.json` older than 7 days or from the future).
`settings.covers.enabled: false` turns off both.

## Step `analyse`: Understand music

`_step_analyse()` works in five parts one after another, each with a time limit:

1. **Similar bands and tags**: first ListenBrainz and Deezer (free, without a key, each can be turned off), then
   Last.fm (only with a key) – first bands without a music world, then by number of songs
   ([Intelligence](06-intelligence.md#similar-bands-and-tags)). Any error from this – a source that does not answer,
   a key Last.fm no longer accepts, an unexpected exception – is logged as a warning (“⚠ Similar bands: …”,
   “⚠ Last.fm: …”); sound analysis, AI and classification still run. The same goes for every part below: an error in one
   does not stop the others, but the step then ends with `warnung`. So it does if the similar bands could not be saved, and in
   a run of the folder watch if nothing is known yet about a band of the new songs (no source answered, or the time was
   up) – the watch then repeats the step. A band already known does not hold it up when its next check fails.
2. **Sound analysis** (if `settings.analysis.enabled`): measure songs not yet analyzed, new ones first
   (`audio.run()`, time limit `budgetMinutes`).
3. **AI sound analysis** (if `settings.analysis.ml` is also on and the run was not canceled): `ml.run()` over the
   songs the sound analysis already knows, new ones first, time limit `mlBudget`. If Essentia or the models are missing
   (e.g. on the PC), it skips itself without a message in the log; Settings → Intelligence shows the reason.
4. **Classification** according to `settings.analysis.classify`: `auto` puts all bands at or above `autoThreshold`
   directly into a music world (worked out first, then entered with `update_config()` – `TaskRunner._assign()`; each band
   at most once, remembered in `state/auto_assigned.json` by `classify.remember()` only after the configuration has been
   saved). `suggest`, with `settings.analysis.autoNew` (default on), directly assigns only **new**
   bands – first song in the library for at most 30 days, e.g. from Lidarr – at or above `max(0.75, autoThreshold)`
   (`auto_assign(…, new_only=True)`) and reports “Classification: N new band(s) classified automatically, M confident
   suggestions – …”, or without hits only the number of confident suggestions (0.6 or more). `off` does nothing. Each
   automatic assignment appears as an indented line “  ✓ band → world (xx %, reason)” in the log.
5. **Audio fingerprints** (if `settings.analysis.fingerprints` is on and `fpcalc` is installed – otherwise it skips
   itself without a message, like the AI): `fingerprint.run()` fingerprints songs without one, new ones first, with
   the time limit `budgetMinutes`, then compares them if anything changed – the result is the check “Same recording
   twice” in Settings → Check library ([06-intelligence.md](06-intelligence.md#same-recording-twice-appfingerprintpy)).
   Last, because it only produces a hint; an error in it only appears as “⚠ Audio fingerprints: …” in the log.

With `analyse_full`, parts 1–3 and 5 run without a time limit; with `night_until` (night analysis), parts 2, 3 and 5
run without a time limit, but at most until that point in time – first the sound analysis, then the AI (then
loudness) and the audio fingerprints get the remaining time. In a dry run all parts are skipped; the step only
reports the number of confident suggestions. If the run is canceled after part 1, the step ends immediately (result
`abgebrochen`). The history lists the figures per part (`bands`, `lastfm`, `audio`, `ml`, `loudness`, `assigned`,
`fingerprints`). Everything else is in [06-intelligence.md](06-intelligence.md).

## Steps `playlists` and `scan`

**`playlists`** first evaluates expired mix periods (`feedback.learn()`, then `forget_removed()` for deleted
playlists; not in a dry run, and an error here is only logged – see
[Learning mixes](04-playlists.md#mixes-that-learn-appfeedbackpy)). Then it calls `playlists.write()` with a fresh
`BuildContext` and writes all active playlists as `.nsp`/`.m3u` to the playlist folder. Afterwards the step enters new
file names and takeover backups created in the process into the **current** configuration via `update_config()`. It
does not carry over a file name if that was changed elsewhere during the run or if the playlist has meanwhile switched
between smart playlist and mix. The history lists the counts `written`, `unchanged`, `removed`, `failed`.

**`scan`** (`_step_scan()`):

1. Scan type: `settings.navidrome.scan` (`quick` or `full`); the option `full_scan` forces `full`. In a dry run the
   step ends here with a message, without contacting Navidrome.
2. If Navidrome is already scanning, Tuttiphon waits for it first: that scan may have passed the playlist folder before
   the files were written, and it need not be a full one. Then it starts its own (`startScan`, with `fullScan=true` for
   the full one) – `TaskRunner._scan()`, also for the second scan in points 5 and 7.
3. `wait_for_scan()` polls `getScanStatus` every 3 s, logs the progress and gives up after 4 h.
4. Afterwards the library cache is discarded (`CACHE.invalidate()`).
5. `playlists.sync_navidrome()` syncs name, description, visibility and owner and removes orphaned playlists. If
   playlists are missing in Navidrome, the sync touches their files (`os.utime`), and the step starts a second, quick
   scan followed by another sync.
6. `_refresh_covers()` renews designed covers whose material has changed, re-uploads custom covers of newly created
   playlists and enters `sig`/`nid` via `update_config()` – only if the cover has not been changed in the meantime.
7. **Lyrics index** (`_lyrics_index()`) and **new music worlds** (`_autowelten()`): always after runs with `flac`,
   `lyrics`, `cover` or `analyse` (if the scan of such a run fails, after the next scan), otherwise – for example after
   saving a playlist – at most every 6 hours (`tasks.EXTRAS_EVERY`). First, allowed songs with a new ID stay allowed (`liedtext.follow_allowed()`). If the index is
   currently being built in the background, the step does not wait for it. If there is no index yet, building starts in
   the background and the step continues. Otherwise `liedtext.update()` brings it up to date – only new and changed
   lyrics. If a person has kid-safe mode on and there are explicit songs – by their lyrics or marked in the file – that
   were not known when the playlists were written last (`liedtext.blocked_before()`, so also after a canceled run), the
   step rewrites the playlists like the `playlists` step (new file names go into the configuration), has Navidrome read
   them in briefly and syncs
   ([Intelligence](06-intelligence.md#lyrics-search-and-kid-safe-mode)).
8. **Notifications** to the people (`notify.for_persons()`), to the devices of their account and to their ntfy topic:
   news from their favorite bands, new for you this week, the monthly recap and in early December the year
   ([Operations](08-operations.md#notifications)). An error is only logged.
9. If the run was not canceled, the [self-check](#self-check) follows. An error in it is only logged
   (“⚠ Self-check: …”) and does not change the step's result.

After **every** run, `notify.after_run()` reports to the administrators' devices and the administrator's topic, if
turned on: steps with
errors (the same steps at most once a day; not yet if [another try](#another-try-by-itself) does them again), the new music of a folder-watch run (“Tuttiphon: New music has arrived” –
once `scan` and `playlists` are `ok` or `warnung`, whatever became of the other steps; not after a cancellation), new
music worlds (`summary.welten`) and newly classified bands (`summary.analyse.assignedBands`). Never in a dry run.

What exactly happens when writing and syncing is described in [04-playlists.md](04-playlists.md).

### Self-check

`selfcheck.run()` checks after every scan whether Navidrome delivers what Tuttiphon expects – also for folder-watch
runs, which scan as well. Every active playlist that Navidrome already knows is checked:

| Type | Expected | In Navidrome | Skipped if … |
|---|---|---|---|
| Smart playlist | Tuttiphon's own evaluation of the same rules (`Library.match()`, at most `limit`) – with the stars and favorites of the playlist owner (`mixer.person_lib()`) | `owner_count()`: Subsonic `getPlaylist`, signed in **as the owner** (with their password); the returned entries are counted. Navidrome evaluates a smart playlist freshly only for its owner; missing files are thus not counted – as in the music apps | the owner's stars are not known (no password for their account – with average ratings there would be false alarms) or Tuttiphon cannot evaluate a rule |
| Mix | number of entries in the `.m3u` (if a song is missing in Navidrome, the paths are usually wrong) | `NativeApi.playlist_count()` (admin): `songCount` of the playlist | the `.m3u` is not readable |

If the query for a playlist fails, the log shows “⚠ Self-check <name>: …”, and the check continues with the
others.

Up to 2 songs of difference count as equal (`TOLERANCE`, e.g. for time rules such as “in the last 30 days”). A larger
deviation is reported if it amounts to more than 10 % of the expected number (`BIG`) **or** already existed at the
previous check – so freshly imported songs that Tuttiphon does not know yet do not raise an alarm. Reported deviations
appear in the log (“⚠ <name>: Navidrome shows n songs, expected m”, for mixes with “– check the paths in the .m3u”)
and under “To review” ([04-playlists.md](04-playlists.md#to-review-inbox)). Result: `state/selfcheck.json`, in the
history `selfcheck: {checked, problems}`. The summary in the log reads “Self-check: n playlists checked[, k skipped
without the owner's stars] – all as expected.” or “… – j differ.” Only read-only calls to Navidrome.

## Step `deezer`: Stars from Deezer popularity

Origin: the approach and the default rank levels come from [dztnr](https://github.com/scatolo/dztnr) (a fork of
[sptnr](https://github.com/krestaino/sptnr), MIT – notice in [THIRD-PARTY-NOTICES.md](../THIRD-PARTY-NOTICES.md)); `app/deezer.py` is
Tuttiphon's own implementation for several accounts.

`_step_deezer()` takes the mode from the option `deezer_mode`. Without the option, the setting
`settings.deezer.pipelineMode` applies: `"missing"` becomes the internal mode `both` (new **and** previously not found
songs), anything else becomes `new`. Then the step calls `deezer.run()`. If stars have changed, the library cache is
discarded.

### Procedure

1. Fetch all songs via the admin account (Subsonic `search3` with an empty query, in pages of 500).
2. Load `state/deezer.json` (missing or empty: all songs count as new).
3. For each account that should get stars, sign in with its password and read its current stars. If a password is
   missing, the account is skipped with a warning; if all are missing or no account is chosen, the step aborts with an
   error (except in a dry run). Without any person – the first run of a new installation – it only looks up and saves the
   ranks; the stars follow with the first person.
4. Select the songs according to the mode, look them up in blocks of 200 with 4 threads and set stars; after each
   block save `state/deezer.json` and, for more than 200 songs, log the progress with rate and remaining time.

### Search and rank

Purpose of the stars: Symfonium and Navidrome sort a band's top tracks by them (otherwise “Barbie Girl” would not be at
the top for Aqua).

`DeezerClient.best_rank(song)` searches `https://api.deezer.com/search` – first specifically `artist:"Band" track:"Title"`
(title without parenthetical additions), then freely “band title”, finally with further names of the band (for
“A, B & C” also the first one – likewise for “A and B” in every language of the interface: “und”, “and”, “et”, “y”,
“e”, “en”, “i”, only between spaces, so “E-Type” stays whole). A hit counts only if **band and title match** (`matches()`): names compared
without accents, apostrophes and punctuation, titles without parenthetical additions, “ - Remastered …” and “feat. …”;
equality, containment or at least 85 % similarity. The letters of every script count; a name or title without any letter
or digit (“( )”, “???”) has to be equal. Among the matching hits, those with exactly this title come first, wherever they
stand in the answer, and of them the highest `rank` wins – “Love” does not get the rank of “Love Story”; only without one
the merely similar hits among the first ten count. Up to 0.10, the search took the highest rank of the first three hits, no matter whose – in a sample, every twentieth song got the rank
of a different one (Pentatonix “Bored” got that of “Bohemian Rhapsody”).

If the search finds nothing, it goes via the **ISRC**: Navidrome's own API supplies the MusicBrainz ID of the recording
(`mbzRecordingID`, from Lidarr), MusicBrainz its ISRCs (`MusicBrainz.isrcs()`, at most one request per second), and
`https://api.deezer.com/track/isrc:<ISRC>` the exact song including its rank. The ISRC is remembered (`i`) and used
directly at the next check. In a sample, this route found two thirds of the songs not found before.
If one of the services on this route does not answer (quota, HTTP 429/5xx, network; Navidrome for a new song only when it
is not reachable), that is no “not found”: a song with a rank stays as it is, a new one gets no entry – both come again
in the next run (`DOWN`, “N songs left for the next run”). A song that was not found before has nothing to lose and stays
not found with a new check date, so the refresh moves on even if MusicBrainz is gone for good. After `MB_GIVE_UP` = 5
failures in a row MusicBrainz is left out for the rest of the run (logged once).
Still no hit → [ListenBrainz](#listenbrainz-as-the-second-source) if it is on, otherwise rank `null` (“not found”).
If the song previously had stars that still come from Tuttiphon (the account's star = the one last set), they are
removed (`cleared`) – they came from a wrongly matched song.

**Top tracks** (`top_songs()`, `settings.deezer.topBoost`): if at least two different songs of a band (grouped by album
artist; with at least 4 songs that have a rank) share the highest star count and it is below 5, up to three of them get
one more star – the most popular ones, if they have at least 80 % of the rank of the leader and there are still songs on the same level after them.
The same title on several albums counts as one song. A pass at the end of every run adjusts only the stars that change
as a result (mode `top`, without asking Deezer, without a new check date); manually set stars stay as always.

**Refresh** (mode `refresh`, `settings.deezer.refresh`): every night, re-check `REFRESH_PER_RUN` = 1,500 songs – those
not checked for the longest time first (`refresh_order()`, by `t`). A library of 20,000 songs is checked through in
about two weeks; this way the ranks stay current.

**Ranks near a level** (`steady()`): Deezer's ranks go up and down all the time – between two checks two weeks apart by
about 10 % in the middle –, and a fifth of the songs lie that close to one of the levels. So that their stars do not change with
every check, a song only gets other stars once its rank is more than `MARGIN` = 10 % past the level: with the level
300,000, a song with two stars gets the third from 330,000 on and loses it below 270,000. In between it keeps its stars,
and the rank kept in `state/deezer.json` goes only as far as these stars reach (here 299,999 or 300,000), so rank, stars
and the distribution in the settings always agree; the rank Deezer delivered stays next to it (`d`). This applies to a song
that already has a rank from the same source; new songs and “Recalculate stars now” – with the delivered rank – use the
levels as they are. In a sample of 148 songs after two weeks, 11 got other stars instead of 22.

**Song lists:** the run takes the shared list and the lists of the accounts from memory if nothing has changed since
(`CACHE.current()`, `stats.account_list(now=True)` – it asks Navidrome right before, so a star set by hand a minute ago is
seen) and carries the new stars over into them (`stats.rated()`). If an account did something itself during the run, its
list is read again when it is needed.

Requests are throttled to `settings.deezer.rate` per second (default 9; Deezer allows 50 in 5 s). Network errors and
error responses (e.g. quota exceeded) are retried up to six times with increasing pauses; error code 800 means “no
data”. A canceled run ends after the requests that are just running (20 s at most, ListenBrainz 30 s), without a pause or a
further attempt. After six attempts, with ListenBrainz on, the run goes on without Deezer
([below](#listenbrainz-as-the-second-source)); with ListenBrainz off, the step aborts with an error, and the progress so
far is saved.

### When Deezer closes its interface

Deezer is reviewing the access to its public interface (`api.deezer.com`, used without a key) and may close it one day.
`app/deezerapi.py` tells that from an outage. Whoever gets no answer from Deezer, or nothing where there was something
before, calls `closed()`: one **control question**, the search for a song Deezer certainly knows.

| Answer to the control question | Meaning |
|---|---|
| the song with its rank; quota exceeded, service busy (codes 4 and 700, HTTP 429) | Deezer is there |
| HTTP 4xx, any other error (e.g. a login wanted), or no such song – empty lists for everything | **closed**, at once |
| no connection, HTTP 5xx, something other than Deezer's answer (e.g. the page of a blocker) | an outage; **closed** after seven days (`SILENT_DAYS`) |

The answer counts for ten minutes (`FRESH`); before a song or band loses what it has from Deezer, the question is asked anew.
`state/deezer-api.json` remembers since when Deezer has not answered. As long as the file exists, every run asks the control
question first (`gone()`); once it is answered, the file goes and everything is as before. While Deezer is closed:

- **Stars:** songs with a rank from Deezer keep rank and stars and are not looked up; `refresh` and `full` only take the
  others. ListenBrainz rates new songs and those it rated before. A song it does not know counts as not found – it does not
  wait as “new” for ever – and is asked about again like all songs not found. With ListenBrainz off, new songs get no
  stars, and all others stay. A full check is not recorded as begun or completed.
- **The step does not fail** because of Deezer (`closed` in the summary), so no night reports or repeats it. If ListenBrainz
  or Navidrome does not answer either, new songs stay due and the run is repeated as always.
- **Similar bands** ([Intelligence](06-intelligence.md#cache-and-run)) and **covers** ([above](#step-cover-fetch-missing-covers))
  go on with the other source.
- The log says it once per run, the server log when it begins and ends; the interface shows since when (`deezer.closed` of
  `GET /api/status`) on the card of the home page.
- **Names:** otherwise nothing names Deezer any more. Pages, steps and settings are called “Stars” instead of “Deezer stars”
  ([Interface](09-interface.md#without-deezer)), new runs, notices and rule descriptions likewise (`deezerapi.named()`; runs in
  the history keep their names). `settings.deezer` stays as it is.

### ListenBrainz as the second source

`settings.deezer.listenbrainz` (default on). ListenBrainz – free and without a key – counts for every recording how
many of its listeners played it (`POST https://api.listenbrainz.org/1/popularity/recording`, up to 1,000 MusicBrainz
recording IDs per request, `ListenBrainz.listeners()`). Tuttiphon asks it

- for songs Deezer does not find, neither by the search nor by the ISRC, and
- while Deezer does not answer: after the first song whose six attempts failed, the rest of the run does without
  Deezer (logged once) and asks ListenBrainz for every song **without a Deezer rank** – new songs, songs not found so
  far and those rated by ListenBrainz before.

The recording ID comes from Navidrome's own API (`mbzRecordingID`, written by Lidarr and Picard); songs without one get
nothing from ListenBrainz. There is one request per block of 200 songs (`second()` in `run()`); with
`X-RateLimit-Remaining` ≤ 1 the next one waits `X-RateLimit-Reset-In`, HTTP 429 and 5xx are retried up to four times, 400 counts
as “nothing known”.

`listeners_to_rank()` turns the number of listeners into a rank on Deezer's scale, so the levels and the top tracks work
unchanged – log-linear between the points of `LB_ANCHORS`, above the last one the rank stays:

| ListenBrainz listeners | 1 | 10 | 100 | 1,000 | 10,000 | 100,000 |
|---|---|---|---|---|---|---|
| rank | 10,000 | 100,000 | 380,000 | 540,000 | 600,000 | 690,000 |
| stars (default levels) | 1 | 2 | 3 | 3 | 4 | 4 |

From 100 listeners on, the points are measured: 141 top songs of 24 bands from Schlager to metal, the Deezer rank
next to the ListenBrainz listeners of the same recording (by ISRC via MusicBrainz), the median rank per range of
listeners; the rank correlation was 0.59 – good enough for a band's order, not for the exact star. Below 100 listeners
the sample says little (it only holds songs Deezer knows well), so fewer listeners give fewer stars. The stand-in never
gives five stars.

The entry gets `"src": "lb"`, the log line shows `lb:` instead of `r:`, the summary “… of them from ListenBrainz”. The
next check asks Deezer first again; a rank from Deezer replaces the stand-in.

- A song **with a Deezer rank** is never rated by ListenBrainz. While Deezer does not answer, it stays as it is –
  without a new check date, so it comes again in the next run.
- If no source can say anything (Deezer does not answer, and ListenBrainz has no listeners or there is no ID), the song
  is left out: no entry, no star removed. The summary says “N songs left for the next run”, and a full check is not
  finished then.
- If ListenBrainz does not answer, it is left out for the rest of the run (logged once); songs it rated before keep
  their stars.

ListenBrainz' listeners lean towards its community: rock, metal, indie and electronic music are much better covered
than Schlager or children's songs, for which Deezer stays the better source. With the setting off, everything works as
before: Deezer only, and a Deezer that does not answer stops the step.

### Thresholds: rank → stars

`rank_to_stars()` compares the rank (0 to about 1 million, higher = more popular) with five ascending thresholds
`settings.deezer.thresholds`: `thresholds[k]` is the rank from which there are `k+1` stars.

| Rank | Stars (default thresholds `[10000, 100000, 300000, 600000, 850000]`) |
|---|---|
| below 10,000 | 0 (rating is removed) |
| 10,000 – 99,999 | 1 |
| 100,000 – 299,999 | 2 |
| 300,000 – 599,999 | 3 |
| 600,000 – 849,999 | 4 |
| 850,000 and above | 5 |

The settings page also shows the distribution of the stored ranks in buckets of 10,000 (`rank_histogram()`,
`GET /api/deezer/ranks`).

### Modes

| Mode | Which songs | Asks Deezer? |
|---|---|---|
| `new` | without an entry in `state/deezer.json` | yes |
| `missing` | with an entry, but rank `null` | yes |
| `both` | both: without an entry or with rank `null` | yes |
| `full` | all whose entry is older than the start of the full check | yes |
| `refresh` | the 1,500 not checked for the longest time (`REFRESH_PER_RUN`, every night); before them the songs without an entry, if new songs get their stars by themselves: folder watch with stars, nightly refresh and night analysis on (`rates_new()`) | yes |
| `recalc` | all with a stored rank (from ListenBrainz too) | no – only reapply the thresholds, to the rank delivered last |

Every mode that asks Deezer also asks ListenBrainz for what Deezer does not find.

The full check can be resumed: at the start, `state/deezer.json` records the start time and song count under `full`.
A canceled run continues next time with the songs whose timestamp lies before that. Only when it runs through without
cancellation is `full` removed and `lastFull` set.

The setting `pipelineMode` (for “Update everything”, the daily refresh “alles” and `tuttiphon.py run` without
`--deezer-mode`) knows only `new` (“new songs only”) and `missing` (“new + not found”, internally `both`). The button
“Retry not found” and `--deezer-mode missing`, on the other hand, rate only the songs not found so far. `both`
cannot be selected directly, neither via `POST /api/task` nor on the command line. With `full` and `recalc`, the step
logs only songs whose stars change or are set manually.

### Manually set stars

For each account, `_apply()` compares the current star with the calculated one. A star counts as **set manually** if
it

- is not 0,
- differs from the calculated value and
- is not the value Tuttiphon last set for this account (`u` in the entry).

If `u` has no value for the account, Tuttiphon never set a star there – a differing star counts as set by hand and
stays.

Such stars stay, unless `overwrite_manual` (option) or `settings.deezer.overwriteManual` is on – and 1 star by hand stays even
then, since it keeps the song out of the person's mixes; the log then says
“<account>: N★ by hand, stays”. Otherwise Tuttiphon sets the star with `setRating` – signed in as the respective
account, because stars in Navidrome apply per account. If setting fails, the song is not saved, counts as left over and
is processed again in the next run. An account that cannot see the song – Navidrome gives it only some of the libraries – is left out
(Subsonic error 70, `NO_SUCH_DATA`); the others get their star.

### Accounts for the stars

`config.rating_users()` determines the accounts:

1. `settings.deezer.users`, if it contains a list (account names),
2. otherwise all Navidrome accounts that are entered as `user` for a person.

Nobody in the list: the step only saves the ranks and says so in the log. When the people change, the list follows
(`config.stars_follow()`, at every save): the account of a new person joins, a person's new account takes the place of the old one.
For the playlists of an account that gets none, the minimum rating does not count
([Playlists](04-playlists.md#rating-and-only-the-hits)).

The list lives only in the configuration – neither `.env` nor the environment sets it. Settings → Deezer and the setup
step show “Who gets stars?” with every person's account (the family's too) plus accounts still in the list without a
person (`starAccounts()` in `frontend/src/pages/personen/shared.js`); switching one on or off turns `deezer.users` into
a list (`toggleStars()`), and deleting a person removes their account from such a list (`dropStars()`). The same list
is used by the “Passwords missing” notice in “To review”; `env.users` in `GET /api/status` lists every person's account
plus these, with `stars` for the ones Deezer rates.
An account's password comes from `NAV_PASS_<ACCOUNT>` (uppercase, special characters → `_`), for the admin account from
`NAV_ADMIN_PASS` – see [02-data-model.md](02-data-model.md) and [07-security.md](07-security.md). If a password is
missing, the log refers to Settings → Navidrome.

**A new account** gets the stars of the songs rated before from the saved ranks, without asking Deezer again
(`deezer._catch_up()`, in every Deezer run until done; `caughtUp` in `state/deezer.json` names the accounts that have
them). This starts by itself as soon as such an account and its password are there: a new person (a save of the configuration), the
password entered or stored when signing in, the family (`web.stars_for_new_accounts()`, only if `deezer` is part of
“Update everything”). The playlists are written after it – they mostly go by the stars, so the first ones would otherwise
stay empty until the next day; at most 300 songs without a rank (`FEW_SONGS`) come before them. If there are no ranks at
all yet, the whole library is looked up in a run of its own, which pauses when someone applies changes, and auto-apply
follows. Mixes written in such a pause only had the few songs with stars to choose from, so all of them are chosen anew
then (`mixer.choose_again()`). While another run is in progress, this waits for its end.

An account that was removed in Navidrome and created again under its name counts as new, although stars are noted for it:
the family set up anew right away, any other one with the next Deezer run, which finds none of these stars in it
(`deezer._created_again()`).

### `state/deezer.json`

```json
{"version": 1,
 "songs": {"<song-id>": {"r": 412345, "s": 3, "t": 1760240000, "u": {"eltern": 3, "kind": 3}}},
 "caughtUp": ["eltern", "kind"],
 "lastRun": "12.10.2026 05:40", "lastFull": "01.10.2026 22:10", "full": {"started": 1760240000, "total": 22400}}
```

`r` rank (`null` = not found), `d` the delivered rank if `r` was kept near a level, `s` stars, `t` time of the check, `u`
last set stars per account, `i` ISRC (if found that way), `b` 1 = one extra star as a top track, `src` `"lb"` = the rank
comes from ListenBrainz. Full description in [02-data-model.md](02-data-model.md).

### Settings `settings.deezer`

| Key | Default | Allowed | Meaning |
|---|---|---|---|
| `thresholds` | `[10000, 100000, 300000, 600000, 850000]` | 5 ascending integers ≥ 0 | thresholds rank → stars |
| `users` | `null` | list or `null` | accounts for the stars (`null` = automatic) |
| `overwriteManual` | `false` | | also overwrite manually set stars, except 1 star |
| `pipelineMode` | `"new"` | `new`, `missing` | mode when no Deezer mode is given (full run, daily refresh “alles”): `new` = new songs, `missing` = new + not found so far (internally `both`) |
| `rate` | `9` | 1–15 | requests per second to Deezer |
| `topBoost` | `true` | yes/no | one more star for a band's top tracks ([above](#search-and-rank)) |
| `refresh` | `true` | yes/no | re-check a batch every night ([Night analysis](#night-analysis)) |
| `listenbrainz` | `true` | yes/no | ListenBrainz as the second source ([above](#listenbrainz-as-the-second-source)) |

## Even out loudness

`app/lautstaerke.py`, only with `settings.loudness.enabled` (Settings → Conversion, default off) and if ffmpeg and
mutagen are available (in the Docker image; on the PC otherwise “not installed”). Runs in the `analyse` step after
sound analysis and AI – at night until the end of the window, otherwise with `budgetMinutes`.

1. **Measure:** `ffmpeg … -af ebur128=peak=true -f null -` per song (integrated loudness in LUFS, true peak in dBFS),
   as many at a time as `analysis.workers`. What is still missing, whose path has changed or whose file was replaced gets
   measured; state in `state/lautstaerke.json`
   (`{"songs": {id: {"path", "l", "p", "d", "s", "w", "o", "x", "h", "f", "err"}}}`). `s` = size and time of the file: if they
   differ and Tuttiphon's values are gone, it is another file – if they are still in it, only other tags were edited and
   nothing is measured. Silence, songs below −70 LUFS or shorter than 0.4 s have no loudness: they count as not measurable
   (`err`, again after 30 days) and get no values.
2. **Album:** once every song of an album is measured, the album loudness is the length-weighted mean of the energy,
   and the album peak is the maximum (`album_loudness()`). With `loudness.album: false` there are no album values, and
   those Tuttiphon wrote before are removed.
3. **Write:** `REPLAYGAIN_TRACK_GAIN` = −18 LUFS − loudness (“-8.20 dB”), `…_PEAK` linear, likewise for the album –
   as a Vorbis comment (Opus, Ogg, FLAC), ID3 `TXXX` (MP3, WAV, AIFF) or iTunes field (M4A), with mutagen, never re-encoded.
   `write_tags()` first copies the file next to itself (`config.temp_copy()`: a new hidden file
   `.<name>.tuttiphon-rg.<random>.part` with `O_EXCL | O_NOFOLLOW` – never into an existing file or through a link),
   writes into the copy, verifies it (values readable, all other tags as before, same length), gives it the permissions and
   the owner of the original (if the owner cannot be set – no root –, `settings.opus.owner` like for new files), has it
   written to the disk (`config.flush()`) and then
   replaces the original in one step, unless that was replaced meanwhile. ID3 keeps its version (v2.3 stays v2.3) and its
   frames: they are not translated to v2.4, several values stay several, and an ID3v1 tag at the end stays as it is.
   If a file already has ReplayGain or R128 values that do not come from Tuttiphon – also in lower case in M4A or as an
   APEv2 tag in MP3 –, it is left untouched (`x`). Tuttiphon's own values are known by what it wrote last – also after a
   rename or a conversion (`o`) – or because they are exactly what it measures. Only what has changed is written (`w` =
   signature of song and album value) – if a song is added to an album, all songs of the album get the new album value.
   A file that takes no values (raw `.aac`, damaged tags) is tried again after 30 days (`f`). The state is saved once a
   minute, while measuring and while writing; if that fails (disk full), the part ends there.
4. **Links:** a file with a second name (hard link, `st_nlink > 1`, e.g. Lidarr imported a download by hard link and the
   torrent program still shares it) is not written – the copy would take the space twice, writing into the file
   would change the shared download. The song is marked (`h` = time) and tried again in every run; it only makes the
   night analysis due again after 7 days (`pending()`). Once the link is gone, the values are written. The log says
   how many songs wait for this. A file that cannot be written right now (permissions, no space, changed at this moment)
   waits the same way. A symlink stays a link (`x`): the file it points to gets the values if it is a song of the
   collection.

The measurement runs with low priority (`nice -n 19`) in its own process group – “Cancel” ends it right away.

Navidrome reads the values at the next scan and passes them on to the music apps; turn on ReplayGain there.

## Daily refresh

`daily_loop()` in `app/web.py` runs as a daemon thread as long as the server runs, and wakes up every minute:

1. `heartbeat()` – the instance reports in the shared folder `<playlist folder>/.tuttiphon/` (see
   [08-operations.md](08-operations.md#multiple-instances)).
2. `_tidy_daily()` – tidy up once a day (see [below](#daily-tidy-up)); each instance for its own data folder.
3. `stats.purge()` – release song lists of other accounts that nobody has needed for 6 hours, with more than 8 accounts for 30
   minutes (about 10–20 MB per account; [Statistics](06-intelligence.md#statistics)).
4. If this is **not** running in the container and a Docker instance has reported within the last 3 minutes, the
   round ends here: the container is in charge.
5. `_plays_snapshot_daily()` – once a day from `dailyAt` on, save the play counts for the recap (independent of
   `dailyMode`, see [06-intelligence.md](06-intelligence.md#recap)); if Navidrome does not answer – also for a single
   account with a password –, again an hour later.
6. `_backup_daily()` – the built-in backup, once a day from `dailyAt` on ([08-operations.md](08-operations.md#backup)).
7. `watch.check(RUNNER)` – the folder watch; before it, stars for a [new account](#accounts-for-the-stars) that had to wait
   for a run.
8. `_daily_refresh()` – the refresh itself (below).
9. `_night_analysis()` – the [night analysis](#night-analysis).
10. `_look_for_trouble()` – every 10 minutes: what stopped working without a run failing, on Sundays what is new to review
    ([08-operations.md](08-operations.md#silent-failures)).

What needs Navidrome (5 and 7–10) waits on a new installation until its address and the admin access are entered
(`_connected()`). 7–10 also wait while the setup assistant is open (`_in_setup()`: `setup.done` is false and there are
neither people nor playlists yet), since nothing changes before “Finish”. Each of these jobs stands on its own (`_safe()`): a problem with one does not hold up the others. It is said once a day in
the server log (“⚠ In the background: … – trying again later.”).

| `settings.dailyMode` | Steps |
|---|---|
| `playlists` (default) | `playlists`, `scan` |
| `alles` (everything) | `pipeline()`, always with `playlists` and `scan` |
| `aus` (off) | none – mixes and seasons then stand still until the playlists are written some other way |

It starts as soon as the time `settings.dailyAt` (default `05:30`, format `HH:MM`; an unreadable value counts as the
default) is reached, no run is in progress
and `state/daily.json` does not already carry today's date (more precisely: that of the day it was due, see below). Only
once `RUNNER.start()` has actually started the run does the loop write
`{"date": "2026-10-12", "mode": "playlists", "attempt": 1, "at": <Unix time>}` to `state/daily.json`.

**New attempt after an error:** as soon as nothing is running any more, the next round looks up in the history how the run
ended (`_daily_outcome()`) and records it as `result`: `fehler` if a step ended with `fehler`, if the run was interrupted
(container restarted) or has no entry at all (killed, power failure); otherwise `ok` – also when someone canceled it by
hand. If it was paused for an apply, the entry of its rest counts together with its own. With `fehler`, it starts the
refresh again – `alles` only from the first step on that failed or was interrupted (`_daily_results()`), since what went
well before it can take an hour; without any entry all of it. Up to the fourth attempt it does so 15 minutes after the last start (`at`), then
every hour, at most 10 attempts a day (`DAILY_TRIES`), shown in the history as “Daily refresh – attempt 2” etc. This way
Tuttiphon catches up on, for example, a scan that failed because Navidrome was just restarting. Because the history
decides, this also works across a restart and when another run came in between. Midnight ends the series (with a time after
23:00: one hour after that time). The last attempt
of the day is the one a notification reports (`retry` is off, so the entry has no `again`); a failed refresh is not handed
to the [auto-apply](#auto-apply) in addition.

**Shortly before midnight:** the play counts, the backup and the refresh ask for the moment they were due last
(`web._due()`): today at `dailyAt`, or yesterday's for up to an hour (`LATE`). So with 23:59 midnight does not swallow what
takes a moment longer; it counts for the day it was due.

**Catching up:** a server that starts after `dailyAt` (PC switched on in the morning, container restarted) catches up on
the refresh about one minute after starting. Yesterday's refresh and backup stay due until today's (`made_up`): when the server
was off in the evening at 23:00, both are made up for in the morning – except on a new installation, where the first
ones wait for their time. Earlier days are not caught up individually. A time moved to later in the day does not start the
refresh once more on the same day. If something is running at the start time – in this process or in another instance –,
it is retried every minute.

**Mix change:** which “mix day” applies is calculated by `mixer.mix_day()`: before `dailyAt` it is still the previous
day (with `dailyMode: "aus"` the day changes at midnight). Weekly mixes change on Monday, monthly ones on the first of
the month. The daily refresh writes the mixes of the new day and season-dependent smart playlists and has Navidrome
scan. How mixes are selected: [04-playlists.md](04-playlists.md).

With `TUTTIPHON_NO_SCHEDULER=1`, the server starts without this loop (no regular instance report, no refresh, no
tidy-up, no watch, no night analysis, no play-count snapshot at startup) – intended for test servers. If such a
server starts a run, it still reports at the start and end of the run.

## Night analysis

Sound analysis and AI sound analysis have a time limit in everyday use; the big remainder – such as the first pass over
the whole library or after increasing the analysis depth – is handled at night by `_night_analysis()` in `app/web.py`.
It is called in every round of the scheduler and starts a run if all of the following apply:

1. `settings.analysis.night.enabled` is on (default), and no run is in progress.
2. The time is within the window `night.from` to `night.to` (default 01:00–05:00; a window across midnight, e.g.
   23:00–05:00, works too).
3. No night analysis has run this night yet – a canceled run counts too. After a restart during the night (e.g. a
   backup that stops the container) it carries on with the steps that were not over: see [below](#after-a-restart-during-the-night).
4. End = end of the window; with the daily refresh turned on (`dailyMode` ≠ `aus`), at the latest 10 minutes
   before `dailyAt`. If less than 10 minutes remain until then, nothing starts.
5. There is something to do: sound analysis or AI still have songs open (only with `settings.analysis.enabled`;
   `audio.pending()`, `ml.pending()` – the AI only counts if it is turned on and available), loudness has not yet been
   evened out everywhere or a file with values was replaced (`lautstaerke.pending()`), songs still lack an audio
   fingerprint (`fingerprint.pending()`, only if turned on and `fpcalc` is installed), missing covers are due (once a week)
   or Deezer should be refreshed (`settings.deezer.refresh` and at least one account with a password). Otherwise the night counts as done.

Then `RUNNER.start([…], night_until=<end>, night_end=<end of the window>, deezer_mode="refresh")` starts with the steps `cover`, `deezer`,
`analyse` – depending on what is due; name “Sound analysis (at night)”, “Refresh Deezer (at night)” or “Missing covers
(at night)”. The `analyse` step
works as usual (similar bands with their time limit, classification at the end); only sound analysis and AI run without
`budgetMinutes`/`mlBudget` until the end: first the own measurement, then the AI with the remaining time. Whatever
stays open is handled the next night. If the run cannot be started (another instance is working), the next round tries
again. Like the other schedules, the night analysis is skipped on a PC instance as long as a container is
active.

While the run lasts, the [folder watch](#folder-watch) waits: it only looks when no run is in progress, and processes
new music afterwards. “Cancel” ends the night analysis like any run. An apply (auto-apply, “Apply now”), on the other
hand, only pauses it; afterwards it continues as “Sound analysis (at night) (continued)” with the same end
([Short pause](#short-pause-for-an-apply-pause_for)).

### After a restart during the night

`night.py` keeps in `state/night.json` which steps of the night are not over yet. The run writes them down at its start
(`night.begin()`) and crosses off each one that ended (`night.finished()`). A step interrupted by the stop of the container
stays. The new process then starts only what is left, and only if there is still something to do for it; an interrupted
sound analysis carries on, a Deezer refresh that was over does not run a second time. “Cancel” in the interface ends the
night for good (`TaskRunner.cancel_by_hand()`, `night.close()`).

### After an error during the night

A step that failed (`night.failed()`) stays noted with the time and the number of failures. The schedule starts it again –
only this step – after 10, 20, 40 and 60 minutes (`night.PAUSES`), also in a new process, as long as at least 10 minutes
(`night.ROOM`) are left after the pause before the night analysis has to end. After that its next turn is the next night. A
sound analysis with a backlog can take all the time that was left; then the run counts as the last try (`night.again()`) and
its error is reported.

## Daily tidy-up

`tasks.tidy()` runs via `_tidy_daily()` once per calendar day in the scheduler, for the first time in the first round
after startup (about one minute after), independent of `dailyAt`. Which day is done is kept only in memory; after a restart it tidies up once more. Unlike
the recap and the refresh, it also runs on a PC instance while a container is active – each instance tidies up its own
data folder.

| What | Rule |
|---|---|
| `logs/` | files whose modification time is more than 90 days ago are deleted |
| `state/cache/img/` (image cache) | files not renewed for 60 days are deleted |
| `.<name>.<pid>.<thread>.<random>.tmp` in the data, backup and playlist folder | what `write_atomic()` left half-written in a power failure – deleted after a day |
| `state/history.jsonl` | trimmed to the last 2000 lines (`write_atomic()`) |
| `backup/` | left untouched |

## Long-term maintenance

`langzeit.run()` keeps Tuttiphon lean over the years. It runs once a week at the start of a run (`TaskRunner._langzeit()`,
never in a dry run) – the run then holds the lock and no step writes the affected files. Errors in it are only logged
(“⚠ Long-term maintenance: …”), and the run continues. What it did appears as one line “Long-term maintenance: …” at
the beginning of the log. State in `state/langzeit.json`.

| What | Rule |
|---|---|
| Trash | playlists that have been in the trash for 30 days (`deletedAt`) and whose file is no longer in the playlist folder are removed from the configuration – like “Delete permanently”. Without `deletedAt` (older entries), the 30 days count from the first pass |
| Vanished songs | songs that were deleted or got a new ID ([Song IDs](#song-ids)). Song IDs from `deezer.json`, `audio.json`, `ml.json`, `lyrics.json`, `sound_vectors.json`, `lautstaerke.json`, `feedback/<account>.json` and `plays/<account>/first.json` that are no longer in the song list are recorded in `missing` with a date; after 30 days they are dropped from all these files. Only the entry of a song Tuttiphon gave stars (`u` in `deezer.json`) stays for a year (`STARS_DAYS`): if the music comes back – an external disk connected again, an album put back –, Navidrome gives the songs their ID and stars back, and without the entry they would count as given by hand (the 1-star songs left out of the mixes, the others never following their rank again). If the ID reappears, its entry in `missing` is forgotten. The recap's daily files stay unchanged |
| Safeguard | if the song list is smaller than 80 % of its usual size (`maxSongs` – follows a shrunken collection by 3 % per week), nothing is forgotten and this is logged: for example when the music folder was not mounted during the scan and Navidrome lists the songs as missing |
| Date | if the last pass is more than 60 days ago (`PLAUSIBLE_DAYS`) or in the future, the clock may be wrong – e.g. right after a start without network time: nothing is thrown away, and the week starts over |
| Hidden suggestions | entries in `dismissed` (administrators and every account) that have been hidden for 180 days (`dismissedAt`) are dropped – the suggestion reappears if it still fits then. `scene\|…` (deleted music worlds) stays; entries without a date count from the pass |
| Live plays | day files `plays/<account>/live-….jsonl` and `queue-….jsonl` of the Navidrome plugin older than 120 days are removed (`listen.prune_all()`) – also of accounts that no longer play |
| Learning mixes | skip marks older than two years are dropped from `feedback/<account>.json` (with a 60-day half-life they hardly count anyway); entries without marks and without plays are dropped entirely |
| Lyrics index | once a month `liedtext.compact()`: merge FTS segments (`optimize`), `VACUUM`, empty the WAL – not while indexing is in progress |

While Deezer has [closed its interface](#when-deezer-closes-its-interface), an entry with a rank stays, too – it could not be fetched
again.

### New song IDs

When Navidrome starts over with an empty database, or the settings move to another Navidrome with the same music, every song has
a new ID. So that years of ranks, sound analysis, learned preferences and plays are not lost, `app/moves.py` notes once a week which
file belongs to which ID (`state/song_paths.json`). At the start of a run (`TaskRunner._new_ids()`, before long-term maintenance, never in a
dry run) `moves.follow_songs()` looks whether more than half of the known IDs are gone. Then the entries of every song whose file is
in the same place – also converted, so with another ending – go to its new ID: in `deezer.json`, `audio.json`, `ml.json`,
`lyrics.json`, `sound_vectors.json`, `lautstaerke.json`, `fingerprints.json`, `feedback/` and `plays/` (day files and `first.json`). For two
weeks (`MOVING_DAYS`) it goes on doing so, since the first scan of a large library can take days. The new database has no stars; they are
given again from the ranks. Single songs with a new ID are not followed: another song may lie in the place of the file.

A person's account that was only renamed in Navidrome: choose the new name for the person, and the plays and learned preferences come along
(`moves.follow_accounts()`) – if the old account no longer exists and the new one has no counted plays yet.

Images in the cache that are in use stay fresh: `images.get_image()` re-fetches an image older than 14 days
(`MAX_AGE`) from Navidrome and rewrites it. If Navidrome cannot be reached, it returns the old image; if Navidrome no
longer has an image, it deletes the cache file. This way a changed cover appears on its own after 14 days at the
latest.

## Folder watch

`app/watch.py` detects new music by looking regularly instead of via file system events – this also works over NFS/SMB
and in the container. `check()` is called every minute from `daily_loop()`:

1. If `settings.watch.enabled` is off, `state/watch.json` is cleared (when it is turned on again, observation starts
   afresh, not retroactively).
2. The first time after turning it on, only the starting point is set (`last` = now − 2 min). The existing library
   does not count as new.
3. It only looks once at least `interval` minutes have passed since `checked` and no run is in progress – so not
   during the [night analysis](#night-analysis) either; new music is handled afterwards.
4. `scan()` searches the music folder for audio files (all extensions the lyrics step knows, plus the source formats of
   the Opus conversion) – **only in folders that have changed**: for every folder, `state/watch_files.json` records
   its modification time along with the audio files and subfolders from last time. A new, deleted or renamed file
   changes the time of its folder; if the time is unchanged, the remembered entries apply without checking the files
   individually (measured on 22,400 files in 2,000 folders over NFS: 27 s for the full pass, under 0.1 s afterwards). A
   time is only remembered if everything in the folder was finished and the folder has not changed within the last
   `SETTLE` seconds – otherwise it is read again next time. A file is **new** if both conditions hold:
   - `max(ctime, mtime)` is after the last look (with 5 s overlap) and before “now − 120 s” (`SETTLE`: a file must be
     unchanged this long; younger ones are handled next time); an `mtime` in the future does not count
     (`opus.changed_at()`);
   - its path (relative to the music folder) was not in `state/watch_files.json` at the last look. A known file that is
     being changed right now stays known.

   A folder moved here on the same disk leaves the times of the files in it alone. So in a folder that was not in
   `state/watch_files.json` and whose own `ctime` is after the last look – and in all folders below it – files older than
   the last look are new too. The exception is a folder whose older files were all in one folder that has vanished: it was
   only renamed or moved within the music folder.

   So if only permissions or tags of existing files change (new `ctime`), no run for the whole library starts.
   Hidden files and `@`/`#`/`.` folders do not count, nor do `.opus` and `.m4a` files that Tuttiphon itself created in
   this process (`opus.RECENT`) – they count as known. `check()` removes entries older than 24 h only after a look has
   noted them in `state/watch_files.json`, so a conversion may take longer than a day. After a restart, an `.opus` or
   `.m4a` counts as converted if a lossless file of the same name was there at the last look.
5. If `state/watch_files.json` did not exist yet, was unreadable or malformed (`_load_files()`), this look only
   records like the first look – nothing counts as new.
   `check()` writes the folder states only once nothing new was found or the run for the new files has started – and
   only if something has changed.
6. If there are new files, a run “Process new music (N files)” starts with `deezer_mode: "new"`, the whole file list
   as `lyrics_files` and the lossless files among them as `flac_files`. Only once the run has started does `last` in
   `state/watch.json` advance. If it cannot be started (another run, another instance), `last`, `checked` and the
   path list stay unchanged, and the next pass a minute later finds the same files again.
7. If one of the two state files cannot be written (disk full), its content counts from memory (`watch._unsaved`) until
   it can be written again – otherwise the same music would be new at every look.
8. A `checked`, `last` or `todo.at` in the future comes from a clock that was wrong for a while: then it looks right
   away, and only the list of known paths decides what is new.

| Step | When |
|---|---|
| `flac` | `watch.convert` on, conversion turned on and at least one new file is lossless |
| `lyrics` | `watch.lyrics` on |
| `scan` | always |
| `analyse` | `settings.analysis.enabled` on (after the scan, so that Navidrome knows the new songs); only the new music (`new_files`): similar bands for the bands of the new songs, sound analysis and AI for those songs, loudness and fingerprints at most 2 minutes – the rest of the analysis backlog follows in the regular runs and at night, so the playlists after it do not wait for it ([06-intelligence.md](06-intelligence.md#suggestion-or-automatic)) |
| `playlists`, `scan` (second time) | after `analyse`, if the classification may classify new bands by itself: `analysis.classify` = `auto` or `suggest` with `analysis.autoNew` (default) |
| `deezer` | `watch.deezer` on |

With the defaults, the run is therefore `lyrics`, `scan`, `analyse`, `playlists`, `scan`, `deezer`; with conversion
turned on, `flac` comes first. A new band that `analyse` assigns to a music world is thus immediately in that world's
playlists. Without this classification (sound analysis off, `classify` = `off` or `suggest` without `autoNew`),
`playlists` is missing; the scan then only syncs the existing playlist files. `scan` thus occurs twice – the history
shows the result per step only once (that of the last `scan`), `steps` lists both.

The Opus conversion of this run converts exactly the new files passed to it, immediately and without the waiting time
`minAgeMinutes` – they have already been unchanged for 120 s (see [Which files](#which-files)). Other due files of the
library are left for the next run with the `flac` step.

In the lyrics step of this run, `fetch_files()` reads artist, title, album and duration directly from the files via
`ffprobe` – Navidrome does not know them yet before the scan. If a file has been converted in the meantime, the step
takes the `.opus` or `.m4a` with the same name. If `settings.lyrics.fetch` is off, it searches nothing. Files with an
existing `.lrc` or without artist/title are skipped; there is no time limit and no entry in `state/lyrics.json`.

**Nothing gets lost:** a file counts as new only once. So `state/watch.json` keeps under `todo` what the run still has to do
– the files, the steps and, counted from the end, how many are left or failed. If the container is restarted in the middle,
the next process carries on with the step that was interrupted; if a step fails (Navidrome away, a lyrics search without an
answer), the run is repeated from this step on after 15 minutes, 1 hour and 3 hours (`watch.SOON`), then once a day for a
week (`watch.PAUSES`) – the daily refresh usually does not contain these steps. The failure is reported after the fourth
try and after the last one, which the server log names as well; then only “Update everything” catches up. If new music
arrives in the meantime, both go into one run, with files that came at most that week ago (`arrived`). A run canceled by
hand is not repeated. “New music has arrived” is reported once, as soon as Navidrome knows the songs.

If the storage fails while looking (`EIO`, `ESTALE` …) or the music folder is suddenly empty although at least 50 files were
known (not mounted), nothing is recorded; the next round looks again. What is unfinished under `todo` waits for the files to be
back; it is dropped only when a look found the other music, but none of them: then they were deleted or moved.

`state/watch.json` contains `last` (observed up to when), `checked` (last look), `found`, `lastRun` and `todo`;
`state/watch_files.json` contains the paths from the last look.

| Key `settings.watch` | Default | Allowed | Meaning |
|---|---|---|---|
| `enabled` | `false` | | watch on/off |
| `interval` | `15` | 5–1440 (interface: 5, 15, 30, 60) | minutes between two scans |
| `convert` | `true` | | convert new lossless files |
| `lyrics` | `true` | | search lyrics for the new files |
| `deezer` | `true` | | rate new songs on Deezer |

## Auto-apply

After every save of the configuration (`PUT /api/config/changes`) and after an apply, `AutoApply.schedule()` schedules a run
`playlists` + `scan` in 8 seconds – only if `settings.autoApply` is on. Every new change postpones the time. When it
fires (`AutoApply._fire()`):

| Situation | Reaction |
|---|---|
| a run is in progress, and `pending_count()` > 0 or `owed` | `RUNNER.pause_for(["playlists", "scan"], name="Applied automatically")` – the run pauses briefly, then continues as “… (continued)” ([Short pause](#short-pause-for-an-apply-pause_for)) |
| a run is in progress, pause not possible (the run still writes playlists itself, is being canceled or is already paused), or nothing pending, or Navidrome not reachable | reschedule in 30 s |
| no run, `pending_count()` = 0 and not `owed` | nothing |
| no run, Navidrome not reachable | reschedule in 60 s |
| no run, something pending or `owed` | `RUNNER.start(["playlists", "scan"], name="Applied automatically")`; if the start fails (e.g. another instance), reschedule in 20 s |
| anything unexpected (playlist folder or configuration not readable) | reschedule in 60 s |

When a run that writes the playlists is over, it reports to `AutoApply.ended()` (a failed daily refresh does not, it has
attempts of its own). If `playlists` or `scan` failed, `owed` is set until a scan has worked: the files are usually written
already, so `pending_count()` sees nothing more to do although Navidrome has not read them. The next try
follows after 2, 5, 15 and 60 minutes (`PAUSES`) – after “Apply now” also with `settings.autoApply` off, since someone wanted
exactly this. After the fourth the daily refresh takes over, and only then a notification reports the error. A run canceled by
hand is not repeated.

`AutoApply.state()` (in `GET /api/task` as `auto`) returns `{"due": null}` without a schedule,
`{"due": null, "waiting": true}` when it has to wait for a run that cannot be paused (no countdown that restarts again
and again during a long run), otherwise `{"due": <seconds>}`. “Cancel” calls off a scheduled auto-apply. A
manually started run does so only if it contains `playlists` and `scan`, is no dry run and has really started – otherwise
the apply pauses it or follows it; “Apply now” does so once its run has started or the pause is queued. “Apply now”
(`api_apply_now()`) pauses a running run in the same way (name “Apply playlists in Navidrome”); if the run cannot be
paused, it responds with `400 "A task is already running."`. Details:
[04-playlists.md](04-playlists.md).

## Command line

`tuttiphon.py run` runs steps in the foreground without the interface, e.g. for cron or a systemd timer.
`tuttiphon.sh run …` sets `TUTTIPHON_DATA` and `TUTTIPHON_BASE` beforehand and passes all arguments on.

```shell
python3 tuttiphon.py run                                   # Update everything (steps from settings.pipeline)
python3 tuttiphon.py run lyrics analyse                    # only these steps, in the given order
python3 tuttiphon.py run deezer --deezer-mode recalc       # recalculate stars from the stored ranks
python3 tuttiphon.py run playlists scan --dry-run          # dry run
```

| Argument | Meaning |
|---|---|
| `steps` | zero or more of `flac`, `lyrics`, `cover`, `analyse`, `playlists`, `scan`, `deezer`, `all`; none or `all` → `pipeline()` |
| `--deezer-mode {new,missing,full,recalc}` | Deezer mode (`missing` = only songs not found so far); without it, `settings.deezer.pipelineMode` (where `missing` means “new + not found”) |
| `--overwrite-manual` | Deezer: also overwrite manually set stars |
| `--lyrics-all` | Lyrics: also songs recently searched without success, no time limit |
| `--full-scan` | full Navidrome scan |
| `--dry-run` | dry run for all steps, without a Navidrome scan (see [Dry run](#dry-run)) |

The log appears on standard output and, as with every run, in `logs/` and `state/history.jsonl`. The lock against
other instances applies here too: if a server or another instance is currently working on a run, nothing starts –
`run` prints “✕ Another Tuttiphon instance (PC or Docker) is working right now – please try again later.” and exits
with code 1, without a log file or history entry. The same goes for a `config.json` that is damaged or from a version
before Tuttiphon 2.0 (“✕ The configuration … is damaged and cannot be read …”); the file stays as it is. Return value
otherwise: `0` if all steps are `ok`, otherwise `1`; `2` if the data folder is not writable or its files are not
readable (`ensure_dirs()`). Ctrl+C and `SIGTERM` cancel the run like “Cancel” in the interface – with a history entry,
exit code `1` ([Operations](08-operations.md#stopping)). Options for “no time limit” (`lyrics_full`, `analyse_full`) do
not exist on the command line.
