"""Slow lines and pauses: a download over a slow line arrives completely, a client that stands still is dropped, and a
paused song (the MP3 form, which a browser cannot fetch the rest of later) goes on. A real server on the loopback address,
with a time limit of a fraction of a second instead of 30."""
from tests.python import env  # noqa: F401  (before app.*)

import http.client
import io
import os
import shutil
import socket
import threading
import time
import unittest
from unittest import mock

from app import backup, config, web
from app.library import Library
from tests.python.factory import base_config, song

LIMIT = 0.3   # Handler.timeout in these tests
SMALL = 32 * 1024   # buffers of the connection: what lies in them has arrived as far as the server can tell


def _connect(address, *args, **kwargs):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, SMALL)
    s.settimeout(10)
    env._real_connect(s, address)
    return s


class SlowClientsTest(unittest.TestCase):
    def setUp(self):
        env.reset_caches()
        self.folder = env.ROOT / "backups-slow"
        self.folder.mkdir()
        self.addCleanup(shutil.rmtree, self.folder, True)
        cfg = base_config()
        cfg["settings"]["backup"] = {"enabled": True, "keep": 14, "dir": str(self.folder)}
        config.save_config(cfg)
        limit = mock.patch.object(web.Handler, "timeout", LIMIT)
        limit.start()
        self.addCleanup(limit.stop)
        server = web._Server(("127.0.0.1", 0), web.Handler)
        server.socket.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, SMALL)   # the connections inherit it
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.port = server.server_address[1]

    def open(self, path):
        with mock.patch("socket.create_connection", _connect):
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
            c.request("GET", path)
            r = c.getresponse()
        self.addCleanup(c.close)
        self.addCleanup(r.close)
        self.assertEqual(r.status, 200)
        return r

    def backup(self, size):
        name, data = f"{backup.PREFIX}2026-01-02_120000.zip", os.urandom(size)
        (self.folder / name).write_bytes(data)
        return data, self.open(f"/api/backups/file?name={name}")

    def test_a_download_over_a_slow_line_arrives_completely(self):
        data, r = self.backup(4_000_000)
        start, got = time.monotonic(), []
        while piece := r.read(48 * 1024):
            got.append(piece)
            time.sleep(0.01)
        self.assertEqual(len(b"".join(got)), len(data))
        self.assertEqual(b"".join(got), data)
        self.assertGreater(time.monotonic() - start, 2 * LIMIT)   # it took longer than one write may take

    def test_a_client_that_stands_still_is_dropped(self):
        _data, r = self.backup(1_000_000)
        time.sleep(2 * LIMIT)
        with self.assertRaises((http.client.IncompleteRead, ConnectionError)):
            r.read()

    def test_a_paused_song_goes_on(self):
        audio = os.urandom(1_000_000)

        class Navidrome:   # as it answers for the MP3 form: no length, no ranges
            def stream(self, song_id, fmt, byte_range=None):
                answer = io.BytesIO(audio)
                answer.status, answer.headers = 200, {"Content-Type": "audio/mpeg"}
                return answer
        with mock.patch.object(web.CACHE, "get", return_value=Library([song("s1", "Sonne")])), \
                mock.patch.object(web, "admin_client", return_value=Navidrome()):
            r = self.open("/api/stream?id=s1&f=mp3")
            first = r.read(10_000)
            time.sleep(2 * LIMIT)
            self.assertEqual(first + r.read(), audio)


if __name__ == "__main__":
    unittest.main()
