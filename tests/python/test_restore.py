"""Restoring a backup, start to finish as the handbook says (docs/08-operations.md, "Restore"): a filled data folder is
backed up, unpacked into an empty folder and over the existing one, and the real program is started on it. Settings,
people, playlists, sign-in, plays, stars and kid-safe mode have to be what they were. Navidrome is a small server on the
loopback address; the program started here cannot reach anything else."""
from tests.python import env  # noqa: F401  (before app.*)

import datetime as dt
import hashlib
import http.client
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
import zipfile
from pathlib import Path
from unittest import mock

from app import auth, backup, config, deezer, liedtext, localadmin, playlists, rueckblick
from app.library import Library
from app.rules import BuildContext
from tests.python.factory import base_config, song
from tests.python.test_audit_access import _loopback
from tests.python.test_navidrome_away import Answer, FakeNavidrome

PASSWORD = "ein-gutes-passwort"
ACCOUNTS = {"root": "root-pw", "anna": "anna-pw", "mia": "mia-pw"}
TITLES = {"s1": "Sonne", "s2": "Regen", "s3": "Feuer", "s4": "Nacht", "s5": "Sturm", "s6": "Wind"}
RUDE, BY_HAND, BY_DEEZER = "s2", "s3", "s4"   # rude lyrics · 1 star given by Anna herself · 1 star set by the Deezer rating
TODAY = dt.datetime.now().replace(hour=5, minute=30, second=0, microsecond=0)

# tuttiphon.py itself, on a free port and with the loopback address as its only network
PROGRAM = """
import socket, sys
connect = socket.socket.connect
def only_here(sock, address):
    if sock.family in (socket.AF_INET, socket.AF_INET6) and address[0] != "127.0.0.1":
        raise OSError("blocked in the tests")
    return connect(sock, address)
socket.socket.connect = only_here
import tuttiphon
from app import web
serve = web.serve
def started(*args, **kw):
    server = serve(*args, **kw)
    print("PORT", server.server_address[1], flush=True)
    return server
web.serve = started
sys.argv = ["tuttiphon.py", "serve", "--port", "0", "--no-browser"]
sys.exit(tuttiphon.main())
"""


class Family(Answer):
    """Navidrome with three accounts: every one with its password, its plays and its stars."""

    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        query = dict(urllib.parse.parse_qsl(url.query))
        if url.path == "/api/user":
            return self.reply([{"id": f"u-{a}", "userName": a, "name": a, "isAdmin": a == "root"} for a in ACCOUNTS])
        if url.path == "/api/song":   # the real paths, next to which the lyrics lie
            return self.reply([{"id": s["id"], "path": s["path"]} for s in self.server.songs("root")])
        if url.path.startswith("/rest/"):
            account = query.get("u", "").lower()
            if query.get("t") != hashlib.md5((ACCOUNTS.get(account, "?") + query.get("s", "")).encode()).hexdigest():
                return self.reply({"subsonic-response": {"status": "failed", "error": {"code": 40, "message": "Wrong username or password"}}})
            if url.path == "/rest/search3":
                return self.reply({"subsonic-response": {"status": "ok", "searchResult3": {"song": self.server.songs(account)}}})
        return super().do_GET()


class Navidrome(FakeNavidrome):
    def __init__(self):
        super().__init__()
        self.RequestHandlerClass = Family
        self.plays = {}   # song -> how often Anna has played it

    def songs(self, account):
        anna = account == "anna"
        return [song(sid, title=title, artist="Iron Test", album=title, path=f"Iron Test/{sid}.opus", plays=self.plays.get(sid, 0) if anna else 0,
                     rating=1 if anna and sid in (BY_HAND, BY_DEEZER) else None) for sid, title in TITLES.items()]


class Program:
    """The program on a data folder, until the end of the test."""

    def __init__(self, test, data):
        self.test, self.data = test, data
        # with its schedules (the counters are read at the start): the folders of env.py, nothing due in this configuration
        environment = {k: v for k, v in os.environ.items() if not k.startswith("TUTTIPHON_NO_")}
        environment.update(TUTTIPHON_DATA=str(data), MUSIC_DIR=str(env.MUSIC), ARCHIVE_DIR=str(env.ARCHIVE),
                           PLAYLIST_DIR=str(env.PLAYLISTS), PYTHONUNBUFFERED="1")
        self.process = subprocess.Popen([sys.executable, "-c", PROGRAM], cwd=Path(__file__).resolve().parents[2], text=True,
                                        env=environment, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        test.addCleanup(self.end)
        self.log, self.port = [], None
        for line in self.process.stdout:
            self.log.append(line)
            if line.startswith("PORT"):
                self.port = int(line.split()[1])
                break
        test.assertIsNotNone(self.port, "".join(self.log))
        self.reader = threading.Thread(target=lambda: self.log.extend(self.process.stdout), daemon=True)
        self.reader.start()

    def end(self):
        self.process.terminate()
        try:
            self.process.wait(20)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.reader.join(5)
        self.process.stdout.close()

    def ask(self, method, path, body=None, cookie=""):
        """-> (status, answer, session cookie)"""
        with mock.patch("socket.create_connection", _loopback):
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
            c.request(method, path, json.dumps(body) if body is not None else None, {"X-Tuttiphon": "1", "Cookie": cookie})
            r = c.getresponse()
            data = r.read()
            c.close()
        return r.status, json.loads(data), (r.getheader("Set-Cookie") or "").split(";")[0]

    def sign_in(self, name, password):
        status, answer, cookie = self.ask("POST", "/api/login", {"username": name, "password": password})
        self.test.assertEqual(status, 200, (name, answer, "".join(self.log)))
        return cookie

    def wait(self, what, fn, seconds=30):
        end = time.time() + seconds
        while not (got := fn()):
            self.test.assertLess(time.time(), end, f"{what}: not within {seconds} s\n{''.join(self.log)}")
            time.sleep(0.05)
        return got


class RestoreTest(unittest.TestCase):
    def setUp(self):
        self.addCleanup(self.clean)
        self.clean()
        self.root = Path(tempfile.mkdtemp(prefix="restore-", dir=env.ROOT))
        self.nav = Navidrome()
        self.addCleanup(self.nav.end)
        self.fill()
        name = backup.create(log=lambda *_: None)["name"]
        self.zip = self.root / "backups" / name
        self.wanted = config.load_config()
        self.files = {p.name: p.read_bytes() for p in env.PLAYLISTS.iterdir()}
        self.later()

    @staticmethod
    def clean():
        for folder in (env.DATA, env.MUSIC, env.SHARED):
            env.clear_dir(folder)
        env.PLAYLISTS.mkdir(exist_ok=True)
        config.ensure_dirs()
        env.reset_caches()
        localadmin._cache.update(key=None, hash="")
        liedtext._derb_cache.update(stamp=None, ids=frozenset())

    def snapshot(self, days_ago, **plays):
        for sid, n in plays.items():
            self.nav.plays[sid] = self.nav.plays.get(sid, 0) + n
        rueckblick.snapshot("anna", self.nav.songs("anna"), TODAY - dt.timedelta(days=days_ago))

    def fill(self):
        """A family that has used Tuttiphon for a while."""
        cfg = base_config()
        cfg["personen"] = [{"id": "anna", "name": "Anna", "user": "anna", "likes": {"artists": ["Iron Test"]}, "dislikes": {}},
                           {"id": "mia", "name": "Mia", "user": "mia", "likes": {}, "dislikes": {}, "child": True, "clean": True}]
        world = {"welt": "metal", "stil": "*", "status": "aktiv", "minRating": 0}
        cfg["playlists"] = [{"id": "alles", "name": "Alles", "person": "anna", **world},
                            {"id": "mix", "name": "Mix", "person": "anna", "type": "mix", **world, "mix": {"size": 20, "perArtist": 0, "every": "month"}},
                            {"id": "kind", "name": "Kind", "person": "mia", **world}]
        cfg["accounts"] = {"mia": {"role": "user", "dismissed": ["mia|metal|*|"]}}
        cfg["settings"].update(autoApply=False, dailyMode="aus", language="de", welten={"auto": False},
                               backup={"enabled": True, "keep": 14, "dir": str(self.root / "backups")})
        cfg["settings"]["analysis"]["night"]["enabled"] = False
        config.save_config(cfg)
        config.save_env({"NAV_URL": self.nav.url, "NAV_ADMIN_USER": "root", "NAV_ADMIN_PASS": ACCOUNTS["root"],
                         "NAV_PASS_ANNA": ACCOUNTS["anna"], "NAV_PASS_MIA": ACCOUNTS["mia"]})
        localadmin.set_password(PASSWORD)
        self.old_cookie = "tuttiphon=" + auth.make_token("anna")
        self.snapshot(6)
        self.snapshot(5, s1=2, s5=1)
        deezer.save_state({"songs": {sid: {"r": 100, "s": 1, "t": 1, "u": {"anna": 1}} for sid in TITLES if sid != BY_HAND}})
        lyrics = env.MUSIC / "Iron Test"
        lyrics.mkdir()
        (lyrics / f"{RUDE}.lrc").write_text("[00:01.00]what the fuck\n")
        (lyrics / "s1.lrc").write_text("[00:01.00]the sun is shining\n")
        lib = Library(self.nav.songs("root"), ratings_exact=False)
        lib.path_loader = lambda: ({s["id"]: s["path"] for s in lib.songs}, {})
        liedtext.update(lib)
        self.assertEqual(liedtext.derb(), {RUDE})
        cfg = config.load_config()
        with mock.patch("app.stats.songs_for", lambda user, base, old_ok=False: Library(self.nav.songs(user.lower()), user=user)):
            playlists.write(cfg, BuildContext(lib), log=lambda *_: None)
        config.save_config(cfg)   # with the names of the files, as the step of a run does
        self.assertEqual(len(list(env.PLAYLISTS.iterdir())), 3)

    def later(self):
        """What happens between the backup and the day it is needed."""
        self.snapshot(3, s1=1, s6=2)
        self.snapshot(2, s1=3)
        self.snapshot(1, s5=1)

        def change(cfg):
            cfg["playlists"] = cfg["playlists"][:1]
            cfg["personen"][1]["child"] = cfg["personen"][1]["clean"] = False
        config.update_config(change)
        localadmin.set_password("ein-anderes-passwort")

    def unpack(self, folder):
        """Like most file managers of a NAS: everything with the usual permissions, not those from the ZIP."""
        with zipfile.ZipFile(self.zip) as z:
            z.extractall(folder)

    def check(self, data):
        program = Program(self, data)
        admin = program.sign_in("", PASSWORD)
        anna, mia = program.sign_in("Anna", ACCOUNTS["anna"]), program.sign_in("mia", ACCOUNTS["mia"])
        self.assertEqual(program.ask("GET", "/api/me", cookie=mia)[1]["role"], "user")

        got = program.ask("GET", "/api/config", cookie=admin)[1]
        for key in ("version", "settings", "personen", "welten", "stile", "playlists", "dismissed", "ignored"):
            self.assertEqual(got[key], self.wanted[key], key)
        self.assertEqual(got["accounts"]["mia"]["dismissed"], ["mia|metal|*|"])

        # kid-safe mode: the lyrics index is not in the backup – it comes back by itself, soon after the start
        program.wait("kid-safe mode", lambda: program.ask("GET", f"/api/song?id={RUDE}", cookie=mia)[0] == 403)
        self.assertEqual(program.ask("GET", "/api/song?id=s1", cookie=mia)[0], 200)
        self.assertEqual(program.ask("GET", f"/api/song?id={RUDE}", cookie=anna)[0], 200)

        # playlists: the files in the music folder are still ours, and a run writes exactly the same ones again – the
        # child's without the rude song, Anna's mix without the song she gave 1 star (but with the one Deezer did)
        managed = json.loads((data / "state" / "managed_playlists.json").read_text())
        self.assertEqual(managed["current"].keys(), self.files.keys())
        rows = program.ask("GET", "/api/playlists", cookie=admin)[1]
        self.assertEqual((len(rows["playlists"]), rows["orphans"], rows["handmade"]), (3, [], []))
        for file in env.PLAYLISTS.iterdir():
            file.write_text("{}")
        self.assertEqual(program.ask("POST", "/api/task", {"steps": ["playlists"]}, cookie=admin)[0], 200)
        program.wait("the run", lambda: not (state := program.ask("GET", "/api/task", cookie=admin)[1])["running"] and state["results"])
        written = {p.name: p.read_bytes() for p in env.PLAYLISTS.iterdir()}
        self.assertEqual(written, self.files)
        by_id = {p["id"]: written[p["file"]].decode() for p in got["playlists"]}
        self.assertIn(TITLES[RUDE], by_id["kind"])   # its rule names the song to leave out
        self.assertNotIn(TITLES[RUDE], by_id["alles"])
        mix = {sid for sid in TITLES if f"{sid}.opus" in by_id["mix"]}
        self.assertEqual(mix, set(TITLES) - {BY_HAND})

        # plays: counted once – those after the backup on one day in between
        base = data / "state" / "plays" / "anna" / "baseline.json"
        program.wait("the counters", lambda: json.loads(base.read_text())["counts"] == self.nav.plays)
        with mock.patch.object(rueckblick, "PLAYS_DIR", data / "state" / "plays"):
            played = rueckblick.plays_between("anna", (TODAY - dt.timedelta(days=30)).date(), TODAY.date())[0]
        self.assertEqual(dict(played), self.nav.plays)
        self.assertEqual(program.ask("GET", "/api/me", cookie=self.old_cookie)[0], 401)   # everyone signs in once more

        for name in (".env", "state/secret", "state/admin_password.json"):   # whatever the unpacking made of them
            self.assertEqual(stat.S_IMODE((data / name).stat().st_mode), 0o600, name)

    def test_into_an_empty_folder(self):
        data = self.root / "new"
        data.mkdir()
        self.unpack(data)
        self.check(data)

    def test_over_the_existing_folder(self):
        os.rename(env.DATA / "state", env.DATA / "state.old")
        self.unpack(env.DATA)
        self.check(env.DATA)


if __name__ == "__main__":
    unittest.main()
