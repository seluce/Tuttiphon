#!/usr/bin/env python3
"""Tuttiphon – smart playlists and maintenance for Navidrome.

  python3 tuttiphon.py                      start the interface (http://127.0.0.1:8765)
  python3 tuttiphon.py run                  update everything (for cron/systemd timers)
  python3 tuttiphon.py run deezer           single steps only: flac lyrics cover analyse playlists scan deezer
  python3 tuttiphon.py run deezer --deezer-mode full     rate all songs again (takes hours)
  python3 tuttiphon.py run --dry-run                     dry run: only show, change nothing
"""
import argparse
import os
import signal
import sys
import threading
import time
import webbrowser

sys.dont_write_bytecode = True   # no __pycache__ folders on the NAS

from app.i18n import _s, english  # noqa: E402
from app.tasks import PIPELINE, STEP_TITLES, TaskRunner, pipeline  # noqa: E402


def interrupt(*_args):
    """SIGTERM (docker stop, systemd, kill): like Ctrl+C – cancel the running task so it saves its progress."""
    raise KeyboardInterrupt


def cancel(runner, say):
    """Cancel the running task, if there is one, and wait until it has saved its progress."""
    if runner.running():
        say(_s("Canceling the running task “{name}”, saving its progress …", name=runner.name))
        runner.cancel()
        runner.thread.join(timeout=20)


def main():
    parser = argparse.ArgumentParser(description="Tuttiphon – smart playlists and maintenance for Navidrome")
    sub = parser.add_subparsers(dest="cmd")

    p_serve = sub.add_parser("serve", help="start the web interface (default)")
    p_serve.add_argument("--host", default="127.0.0.1",
                         help="0.0.0.0 = reachable from phones on the Wi-Fi too (the first start asks for the administrator password with a setup code)")
    p_serve.add_argument("--port", type=int, default=8765)
    p_serve.add_argument("--no-browser", action="store_true")
    p_serve.add_argument("--unsafe-no-password", action="store_true", help="start on the network even without a password (not recommended)")

    p_run = sub.add_parser("run", help="run steps directly (without the interface)")
    p_run.add_argument("steps", nargs="*", choices=PIPELINE + ["all"], default="all",   # not a list: Python 3.12 refuses it
                       help=", ".join(f"{k} = {v}" for k, v in STEP_TITLES.items()))
    p_run.add_argument("--deezer-mode", choices=["new", "missing", "full", "recalc"], default=None,
                       help="new = new songs only, missing = songs not found, again, full = all (can be continued), "
                            "recalc = recalculate stars from saved ranks (default: setting)")
    p_run.add_argument("--overwrite-manual", action="store_true", default=None, help="Deezer: also overwrite stars set by hand")
    p_run.add_argument("--lyrics-all", action="store_true", help="Lyrics: search again also for songs recently searched without success")
    p_run.add_argument("--full-scan", action="store_true")
    p_run.add_argument("--dry-run", action="store_true",
                       help="dry run: only show what would happen – nothing is written, Navidrome is not scanned")

    args = parser.parse_args()
    sys.stdout.reconfigure(errors="replace")   # a file name that is not valid UTF-8: a "?" in the log, not the end of a run
    from app.config import ensure_dirs
    problem = ensure_dirs()
    if problem:
        print("✕ " + english(problem), flush=True)   # the console (docker logs) is always English
        return 2
    if args.cmd == "run":
        from app import instances
        instances.use_cli_id()   # do not overwrite the report of a server on the same machine
        runner = TaskRunner(echo=True)
        signal.signal(signal.SIGTERM, interrupt)
        try:
            steps = pipeline() if "all" in args.steps else args.steps
            runner.start(steps, deezer_mode=args.deezer_mode, overwrite_manual=args.overwrite_manual,
                         full_scan=args.full_scan, dry_run=args.dry_run, lyrics_all=args.lyrics_all)
            while runner.running():   # not thread.join(): interrupted, it takes the thread for ended
                time.sleep(0.2)
        except (RuntimeError, ValueError) as e:   # another instance is working right now, config.json is damaged …
            print("✕ " + english(e), flush=True)
            return 1
        except KeyboardInterrupt:
            cancel(runner, lambda text: print(english(text), flush=True))
            return 1
        return 0 if all(runner.results.get(s) == "ok" for s in steps) else 1

    from app.web import serve
    host = getattr(args, "host", "127.0.0.1")
    port = getattr(args, "port", 8765)
    from app import localadmin
    on_network = host not in ("127.0.0.1", "localhost", "::1")
    unsafe = getattr(args, "unsafe_no_password", False)
    if on_network and unsafe and not localadmin.configured():
        print(english(_s("⚠ Without an administrator password there is no login – Tuttiphon then only answers "
                         "requests via 127.0.0.1/localhost and the names in TUTTIPHON_HOSTS.")), flush=True)
    server = serve(host, port, strict=not getattr(args, "unsafe_no_password", False))
    shown = "127.0.0.1" if host == "0.0.0.0" else "[::1]" if host == "::" else f"[{host}]" if ":" in host else host
    url = f"http://{shown}:{port}/"
    from app import events
    from app.instances import IN_DOCKER
    from app.web import start_schedule, startup_report
    try:
        for line in startup_report():
            events.say(line)
    except Exception as e:   # noqa: BLE001 – the overview must never prevent the start
        events.say(_s("(Startup overview not possible: {error})", error=e))
    if IN_DOCKER:
        events.say(_s("Ready – port {port}", port=port))
    else:
        print(english(_s("Tuttiphon is running at {url}  (Ctrl+C quits)", url=url)), flush=True)
    if on_network and not unsafe and not localadmin.configured():   # first start: waiting for the setup in the browser
        code, created = localadmin.setup_code()
        if not created:   # a new one was announced right away – an existing one again at every start
            localadmin.announce(code)
    start_schedule()
    if not getattr(args, "no_browser", False):
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    signal.signal(signal.SIGTERM, interrupt)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        from app.web import RUNNER
        cancel(RUNNER, events.say)
        events.say(_s("Shut down."))
        if not RUNNER.running():   # everything is saved – Python would still wait for questions Navidrome does not answer
            sys.stdout.flush()
            sys.stderr.flush()
            os._exit(0)
    return 0


if __name__ == "__main__":
    sys.exit(main())
