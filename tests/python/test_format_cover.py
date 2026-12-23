"""Covers of the formats (covers.py): which playlist is a format, the format cover is offered only there, a format
without a cover gets it by itself (not over an image set in Navidrome, not after it was removed)."""
from tests.python import env  # noqa: F401  (before app.*)

import copy
import io
import unittest
from unittest import mock

from app import config, covers, playlists, tasks, web
from app.rules import Library
from tests.python.factory import base_config, song

JPEG = b"\xff\xd8\xff\xe0format"


def playlist(pid, **extra):
    return {"id": pid, "person": "jonas", "welt": "*", "stil": "*", "type": "mix", "file": f"{pid}.nsp",
            "mix": {"every": "week"}, **extra}


class KindTest(unittest.TestCase):
    def test_formats_and_their_style(self):
        self.assertEqual(covers.format_kind(playlist("a", album=True)), "album")
        self.assertEqual(covers.format_kind(playlist("u", unheard=True)), "unheard")
        self.assertEqual(covers.format_kind(playlist("m", daytime="morning")), "morning")
        self.assertEqual(covers.format_kind(playlist("s", mix={"flavor": "geschmack"})), "sound")
        self.assertEqual(covers.format_kind({**playlist("r"), "stil": "wiederentdecken", "type": None}), "rediscover")
        self.assertIsNone(covers.format_kind({**playlist("r"), "welt": "kinder", "stil": "wiederentdecken", "type": None}))
        car = playlist("car", welt=["kinder", "metal"], together=["jonas", "oma"], name="Autofahrt")   # the car ride
        self.assertIsNone(covers.format_kind(car))
        self.assertIsNone(covers.format_kind({**playlist("f"), "welt": "metal", "type": None, "fav": {"days": 60}}))
        self.assertEqual(covers.format_kind({**playlist("f"), "type": None, "fav": {"days": 60}}), "fav")
        self.assertEqual(covers.format_kind(playlist("t", together=["jonas", "oma"])), "together")
        plain = {**playlist("p"), "welt": "kinder", "type": None}
        self.assertIsNone(covers.format_kind(plain))
        self.assertIsNone(covers.default_style(plain))
        self.assertNotIn("format", covers.available_styles(plain))
        if covers.HAVE_PIL:
            self.assertEqual(covers.default_style(playlist("u", unheard=True)), "format")
            self.assertEqual(next(iter(covers.available_styles(playlist("u", unheard=True)))), "format")   # first

    def test_format_signature_follows_its_texts(self):
        cfg = base_config()
        pv = {"covers": ["c1"], "topArtists": [], "name": "Entdeckt für Jonas", "color": None}
        p = playlist("u", unheard=True)
        with mock.patch.object(covers.rules, "preview", lambda *a, **k: pv):
            before, plain = covers.signature(cfg, None, p, "format"), covers.signature(cfg, None, p)
            cfg["personen"][1]["name"] = "Jona"   # "for Jona" on the cover now
            self.assertNotEqual(covers.signature(cfg, None, p, "format"), before)
            self.assertEqual(covers.signature(cfg, None, p), plain)   # the other styles as before

    @unittest.skipUnless(covers.HAVE_PIL, "needs Pillow")
    @env.german
    def test_render(self):
        from PIL import Image
        cfg = base_config()
        lib = Library([song(f"s{k}", artist="Gruppe A", album="Platte", genres=("Pop",), rating=4) for k in range(10)])
        with mock.patch.object(covers.images, "get_image", lambda *a, **k: None):   # no album art here
            data = covers.render(cfg, lib, playlist("a", album=True), "format")
        im = Image.open(io.BytesIO(data))
        self.assertEqual((im.format, im.size), ("JPEG", (covers.SIZE, covers.SIZE)))
        self.assertEqual(covers.format_title(cfg, playlist("a", album=True), "x"), "Album der Woche")
        self.assertEqual(covers.format_title(cfg, playlist("s", mix={"flavor": "geschmack"}), "Mein Sound"), "Mein Sound")


@unittest.skipUnless(covers.HAVE_PIL, "needs Pillow")
class AutoTest(unittest.TestCase):
    def run_refresh(self, cfg, by_file, reported=None, dropped=None, images=None):
        native = mock.Mock()
        native.playlists.return_value = [{"id": nid, "uploadedImage": img} for nid, img in (reported or {}).items()]
        native.playlist_image.side_effect = lambda nid: images[nid] if images and isinstance(images[nid], bytes) \
            else (_ for _ in ()).throw(OSError("gone"))
        stored = copy.deepcopy(cfg)
        with mock.patch.object(covers, "render", lambda *a: JPEG), \
                mock.patch.object(covers, "signature", lambda *a: "sig1"), \
                mock.patch.object(covers, "load_config", lambda: copy.deepcopy(stored)):
            n = covers.refresh_auto(cfg, Library([]), native, by_file, log=lambda *a: None, dropped=dropped)
        self.native = native
        return n, native.upload_playlist_image.call_args_list

    def test_a_format_gets_its_cover_once(self):
        cfg = base_config()
        cfg["playlists"] = [playlist("u", unheard=True), {**playlist("p"), "welt": "kinder", "type": None}]
        by_file = {"u.nsp": {"id": "n-u"}, "p.nsp": {"id": "n-p"}}
        n, calls = self.run_refresh(cfg, by_file, reported={"n-u": "n-u_1.jpg"})
        self.assertEqual((n, [c.args[0] for c in calls]), (1, ["n-u"]))   # not the ordinary playlist
        cv = cfg["playlists"][0]["cover"]
        self.assertEqual((cv["style"], cv["auto"], cv["sig"], cv["nid"], cv["img"]), ("format", True, "sig1", "n-u", "n-u_1.jpg"))
        self.assertNotIn("cover", cfg["playlists"][1])
        by_file["u.nsp"]["uploadedImage"] = "n-u_1.jpg"   # our own image
        self.assertEqual(self.run_refresh(cfg, by_file)[0], 0)   # unchanged material: nothing again

    def test_not_over_an_image_or_after_removing(self):
        cfg = base_config()
        cfg["playlists"] = [playlist("u", unheard=True), playlist("a", album=True, cover={"style": "none"}),
                            playlist("m", daytime="morning", status="pausiert")]
        by_file = {"u.nsp": {"id": "n-u", "uploadedImage": "set-by-hand.jpg"}, "a.nsp": {"id": "n-a"}, "m.nsp": {"id": "n-m"}}
        self.assertEqual(self.run_refresh(cfg, by_file), (0, []))
        self.assertNotIn("cover", cfg["playlists"][0])

    def test_an_image_set_later_in_navidrome_stays(self):
        cfg = base_config()
        ours = {"style": "format", "auto": True, "sig": "old", "nid": "n-u", "img": "n-u_1.jpg"}
        cfg["playlists"] = [playlist("u", unheard=True, cover=dict(ours)), playlist("d", unheard=True, cover=dict(ours, nid="n-d"))]
        by_file = {"u.nsp": {"id": "n-u", "uploadedImage": "n-u_2.jpg"},   # set by hand in Navidrome
                   "d.nsp": {"id": "n-d", "uploadedImage": ""}}            # removed there
        n, calls = self.run_refresh(cfg, by_file)
        self.assertEqual((n, calls), (2, []))   # nothing uploaded over it
        self.assertEqual(cfg["playlists"][0]["cover"]["style"], "navidrome")
        self.assertEqual(cfg["playlists"][1]["cover"]["style"], "none")

    def test_same_name_another_image_stays(self):
        """Navidrome names the image after the playlist – an image of the same type set by hand keeps the name, its
        content tells."""
        cfg = base_config()
        ours = {"style": "format", "auto": True, "sig": "old", "img": "n_tuttiphon.jpeg", "hash": covers.digest(JPEG)}
        cfg["playlists"] = [playlist("u", unheard=True, cover=dict(ours, nid="n-u")),
                            playlist("k", unheard=True, cover=dict(ours, nid="n-k")),
                            playlist("g", unheard=True, cover=dict(ours, nid="n-g"))]
        by_file = {f"{x}.nsp": {"id": f"n-{x}", "uploadedImage": "n_tuttiphon.jpeg"} for x in "ukg"}
        n, calls = self.run_refresh(cfg, by_file, images={"n-u": b"set by hand", "n-k": JPEG, "n-g": None})
        self.assertEqual(cfg["playlists"][0]["cover"]["style"], "navidrome")   # not overwritten
        self.assertEqual(sorted(c.args[0] for c in calls), ["n-g", "n-k"])     # still ours / unknown: renewed
        self.assertEqual(cfg["playlists"][1]["cover"]["hash"], covers.digest(JPEG))
        self.assertEqual(n, 3)

    def test_an_error_answer_is_no_image(self):
        """Subsonic answers an error with 200 and a JSON body – that is no image set by hand, the cover is renewed."""
        from app import navidrome

        class Answer:
            def __init__(self, ctype):
                self.headers = {"Content-Type": ctype}

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return b'{"subsonic-response": {"status": "failed"}}'
        nav = navidrome.Navidrome("http://navidrome.test", "admin", "pw")
        with mock.patch("urllib.request.urlopen", lambda *a, **k: Answer("application/json")):
            with self.assertRaises(navidrome.NavidromeError):
                nav.cover_art("pl-x")
        cfg = base_config()
        ours = {"style": "format", "auto": True, "sig": "old", "img": "n_t.jpeg", "hash": covers.digest(JPEG), "nid": "n-u"}
        cfg["playlists"] = [playlist("u", unheard=True, cover=dict(ours))]
        n, calls = self.run_refresh(cfg, {"u.nsp": {"id": "n-u", "uploadedImage": "n_t.jpeg"}}, images={"n-u": None})
        self.assertEqual([c.args[0] for c in calls], ["n-u"])   # unknown: renewed, not frozen
        self.assertEqual(cfg["playlists"][0]["cover"]["style"], "format")

    def test_the_checksum_of_what_navidrome_serves(self):
        cfg = base_config()
        cfg["playlists"] = [playlist("u", unheard=True)]
        self.run_refresh(cfg, {"u.nsp": {"id": "n-u"}}, reported={"n-u": "n_t.jpeg"}, images={"n-u": b"as served"})
        self.assertEqual(cfg["playlists"][0]["cover"]["hash"], covers.digest(b"as served"))

    def test_an_image_set_in_navidrome_goes_with_a_new_playlist(self):
        cfg = base_config()
        cfg["playlists"] = [playlist("u", unheard=True, cover={"style": "navidrome", "nid": "n-old", "at": "2026-10-01"})]
        n, calls = self.run_refresh(cfg, {"u.nsp": {"id": "n-new"}}, reported={"n-new": "n_t.jpeg"})
        self.assertEqual([c.args[0] for c in calls], ["n-new"])   # the format cover comes back
        self.assertEqual(cfg["playlists"][0]["cover"]["style"], "format")

    def test_no_longer_a_format(self):
        cfg = base_config()
        cfg["playlists"] = [{**playlist("r"), "welt": "kinder", "stil": "wiederentdecken", "type": None,
                             "cover": {"style": "format", "auto": True, "sig": "x", "nid": "n-r"}}]
        dropped = set()
        n, calls = self.run_refresh(cfg, {"r.nsp": {"id": "n-r"}}, dropped=dropped)
        self.assertEqual((n, calls, dropped), (1, [], {"r"}))
        self.native.delete_playlist_image.assert_called_once_with("n-r")
        self.assertNotIn("cover", cfg["playlists"][0])

    def test_writing_back_respects_changes_in_between(self):
        stored = base_config()
        stored["playlists"] = [playlist("u", unheard=True), playlist("d", unheard=True), playlist("r", unheard=True,
                               cover={"style": "format", "auto": True, "sig": "x", "nid": "n-r"})]
        meanwhile = copy.deepcopy(stored)
        meanwhile["playlists"][1]["cover"] = {"style": "none"}   # removed after the run had uploaded its cover

        def refresh(cfg, lib, native, by_file, log=None, dropped=None):
            for p in cfg["playlists"]:
                if p["id"] in ("u", "d"):
                    p["cover"] = {"style": "format", "auto": True, "sig": "s", "nid": f"n-{p['id']}"}
                else:
                    p["cover"]["sig"] = "new"
            return 3
        native = mock.Mock()
        with mock.patch.object(tasks, "load_config", lambda: copy.deepcopy(stored)), \
                mock.patch.object(tasks, "update_config", lambda fn: fn(meanwhile)), \
                mock.patch.object(covers, "refresh_auto", refresh), \
                mock.patch.object(tasks.playlists, "native_api", lambda env: native), \
                mock.patch.object(tasks.playlists, "navidrome_index", lambda native, cfg: {}):
            tasks.TaskRunner()._refresh_covers({}, mock.Mock())
        got = {p["id"]: p.get("cover") for p in meanwhile["playlists"]}
        self.assertEqual(got["u"]["nid"], "n-u")            # new auto cover written
        self.assertEqual(got["d"], {"style": "none"})       # the removal wins – it has taken the image away itself
        native.delete_playlist_image.assert_not_called()    # by now there may be another one
        self.assertEqual(got["r"]["sig"], "new")


@unittest.skipUnless(covers.HAVE_PIL, "needs Pillow")
class ChosenMeanwhileTest(unittest.TestCase):
    """Someone chooses a cover while a run renews the old one: afterwards Navidrome has the image the configuration names."""

    class Navidrome:
        def __init__(self, image):
            self.image, self.nid = image, "n1"

        def playlists(self, timeout=None):
            return [{"id": self.nid, "path": "00_SmartPlaylists/k.nsp", "name": "K", "uploadedImage": "n1_K.jpg" if self.image else ""}]

        def upload_playlist_image(self, nid, data, filename=None, ctype=None):
            self.image = data

        def delete_playlist_image(self, nid):
            self.image = None

        def playlist_image(self, nid):
            return self.image

    def run_with(self, choice, cover, sig="new", kind=None):
        """A run in which `choice` happens while the new image is being made. -> (style in the configuration, image)"""
        env.reset_caches()
        nav = self.Navidrome(b"\xff\xd8\xffold")
        cfg = base_config()
        cfg["playlists"] = [{"id": "k", "person": "jonas", "welt": "kinder", "stil": "*", "status": "aktiv", "file": "k.nsp",
                             "cover": {"nid": "n1", "at": "2026-12-01", "rev": 1, **cover}, **(kind or {})}]
        config.save_config(cfg)
        self.addCleanup(covers.forget_own, "k")
        waiting = [choice]

        def render(cfg, lib, p, style):
            data = b"\xff\xd8\xff" + f"{style} {sig}".encode()   # begun before …
            if waiting:
                waiting.pop()()
            return data
        runner = tasks.TaskRunner()
        runner.log = lambda *a: None
        with mock.patch.object(covers, "render", render), mock.patch.object(covers, "signature", lambda c, lib, p, style=None: f"{style} {sig}"), \
                mock.patch.object(playlists, "native_api", lambda env: nav), mock.patch.object(web, "_own_playlist_id", web._find_playlist), \
                mock.patch.object(web.CACHE, "get", lambda *a, **k: Library([])):
            self.nav = nav
            for _n in range(3):   # nothing changes any more after the first one
                runner._refresh_covers({}, mock.Mock(lib=Library([])))
        return (config.load_config()["playlists"][0].get("cover") or {}).get("style"), nav.image and nav.image[3:]

    def test_the_choice_wins(self):
        ours = {"style": "farbe", "sig": "old", "img": "n1_K.jpg", "hash": covers.digest(b"\xff\xd8\xffold")}
        self.assertEqual(self.run_with(lambda: None, ours), ("farbe", b"farbe new"))
        self.assertEqual(self.run_with(lambda: web.api_cover_upload("k", b"\xff\xd8\xffmine", "image/jpeg"), ours), ("eigenes", b"mine"))
        self.assertEqual(self.run_with(lambda: web.api_cover_apply({"id": "k", "style": "mosaik"}), ours), ("mosaik", b"mosaik new"))
        self.assertEqual(self.run_with(lambda: web.api_cover_remove({"id": "k"}), ours), (None, None))
        self.assertEqual(self.run_with(lambda: web.api_cover_remove({"id": "k"}), {**ours, "style": "format"},   # does not come back
                                       kind={"type": "mix", "unheard": True, "file": "k.nsp"}), ("none", None))

    def test_an_own_image_is_not_uploaded_again_over_it(self):
        """Navidrome created the playlist anew, the run reads the copy of the own image – and just then another style is chosen."""
        self.run_with(lambda: None, {"style": "farbe", "sig": "farbe new"})
        covers.keep_own("k", b"\xff\xd8\xffmine")
        real, waiting = covers._own_file, []

        def own_file(pid):
            if waiting:
                waiting.pop()()
            return real(pid)
        with mock.patch.object(covers, "_own_file", own_file):
            waiting.append(lambda: web.api_cover_apply({"id": "k", "style": "mosaik"}))
            self.assertEqual(self.run_with(lambda: None, {"style": "eigenes", "nid": "n0"}), ("mosaik", b"mosaik new"))

    def test_both_at_once_wait_for_each_other(self):
        """The upload of the run and that of the choice: the later one of both is the one the configuration names."""
        ours = {"style": "farbe", "sig": "old"}
        seen = []

        def choice():
            upload = self.nav.upload_playlist_image

            def slow(*a, **k):   # the run is uploading: the choice has to wait
                self.nav.upload_playlist_image = upload
                seen.append(covers.CHANGING.locked())
                upload(*a, **k)
            self.nav.upload_playlist_image = slow
        self.assertEqual(self.run_with(choice, ours), ("farbe", b"farbe new"))
        self.assertEqual(seen, [True])


class RemoveTest(unittest.TestCase):
    def remove(self, p):
        fresh = {"playlists": [copy.deepcopy(p)]}
        native = mock.Mock()
        with mock.patch.object(web, "_own_playlist_id", lambda pid: p), \
                mock.patch.object(web, "_navidrome_playlist", lambda x: (native, {"id": "n1"})), \
                mock.patch.object(web, "update_config", lambda fn: fn(fresh)), \
                mock.patch.object(covers, "forget_own", lambda pid: None):
            web.api_cover_remove({"id": p["id"]})
        native.delete_playlist_image.assert_called_once_with("n1")
        return fresh["playlists"][0].get("cover")

    @unittest.skipUnless(covers.HAVE_PIL, "needs Pillow")
    def test_a_removed_format_cover_stays_away(self):
        self.assertEqual(self.remove(playlist("u", unheard=True, cover={"style": "format", "auto": True})), {"style": "none"})

    def test_an_ordinary_playlist_has_none_again(self):
        self.assertIsNone(self.remove({**playlist("p"), "type": None, "welt": "kinder", "cover": {"style": "mosaik"}}))


if __name__ == "__main__":
    unittest.main()
