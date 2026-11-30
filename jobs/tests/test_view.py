import base64
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import view_publish as view  # noqa: E402

try:
    OPENSSL = view.find_openssl()
except SystemExit:
    OPENSSL = None

PHRASE = "test passphrase カナ 一二三"
SALT = bytes(range(16))
# The same two files are in the hub's tests/view.test.js, which opens them in the browser's own code.
JSON_PATH, JSON_NAME = "snapshots/library/ebooks.json", "52a746498a2d464bd5dd89cfb658e129.bin"
JSON_TEXT = json.dumps({"title": "吾輩は猫である", "rows": [1, 2, 3], "note": "x" * 200}, ensure_ascii=False).encode("utf-8")
BIN_PATH = "covers/ebooks/a.jpg"
BIN_FILE = ("SlYxAJ911M+GTuXdPmHrpJNkL0keV3A/lHD4LPBMH3NsMtHZw+qeab3WzCR4iktwpHDYEiEIgfAU7rsQ/NTTLpYY2QK+WEabB8pCLH2lvZ9D7P6zdwtm"
            "SkVBRnh1AnPzCx6ntc3fMbNkN/1QUCfDhWOSBpgOd8T7AELVVLQu8A7FN4mraZ6UD13XHu3H0s91BNsiO+PKzRBobxf6Pf11jalao3+3FIUslGVhb/0B"
            "W7FFIFBiL/fkOpvlz7rKA4WS/94KraO9RDniLrZz6WCyb7lrsFbZoxNVlmJ0pWprBQn04xjBRlkDM5JoD/C8g87TwluTmbB6CCyjeho7X1GyVvweGQPg"
            "rgbGVclr0l3RXK7DpCzxLFMhGR7fLvtB9IPs7luGiIMZyAhfo/SRtXyWcoaPPDdd0Fi/Nlk8IUBa/Koz7FHYmjUNTMZDWa0dh2ZIZnSXB8XSWKEKAZvC"
            "M5Pw9cG9GwYTQf32Ji96bVXNe9y649uNXGj1SF3Unb3Zd+zMyNRDoUK9G2mfR6wJ2e1EuqsXrcfPC9if4jugMZEmQa+3LeswuotJBW8/NVS2yt2SUFLr"
            "SKX18ObLheHyOHq0wbneCXUHzp9t3FMl78lCStafXbBBEWfh8FVOUjoomMshufg7VibtG1gkbgFdIavnkJQ/c11MJ+FdkP/IXdzYYPrU+dMT/kNykeN8"
            "k6CtdsLqMB00lc4EhbF+8NLsJDZ8xEdFQfMH3aLnhT0WCzQdjGc=")


def keys(phrase=PHRASE):
    return view.Keys(view.derive(phrase, SALT, 1000))


class Keys(unittest.TestCase):
    def test_the_key_is_the_one_the_hub_derives(self):
        self.assertEqual(base64.b64encode(view.derive(PHRASE, SALT, 1000)).decode(), "RklFtiylAwuk+hsDTleHb5HPR2Wy7ZitWVIdkbUD0rc=")

    def test_spaces_and_width_forms_do_not_change_the_key(self):
        self.assertEqual(view.derive("  test passphrase ｶﾅ 一二三　", SALT, 1000), view.derive(PHRASE, SALT, 1000))

    def test_names_come_from_the_path_and_the_key(self):
        self.assertEqual(view.name_of(keys(), JSON_PATH), JSON_NAME)
        self.assertNotEqual(view.name_of(keys("another passphrase"), JSON_PATH), JSON_NAME)


@unittest.skipUnless(OPENSSL, "needs the openssl program")
class Files(unittest.TestCase):
    def test_an_image_is_sealed_to_exactly_the_bytes_the_hub_test_opens(self):
        sealed = view.seal(keys(), BIN_PATH, bytes(range(256)) * 2, OPENSSL)
        self.assertEqual(base64.b64encode(sealed).decode(), BIN_FILE)

    def test_json_is_compressed_and_opens_again(self):
        sealed = view.seal(keys(), JSON_PATH, JSON_TEXT, OPENSSL)
        self.assertEqual(sealed[3], 1)
        self.assertLess(len(sealed), len(JSON_TEXT))
        self.assertEqual(view.open_file(keys(), JSON_PATH, sealed, OPENSSL), JSON_TEXT)
        self.assertEqual(view.seal(keys(), JSON_PATH, JSON_TEXT, OPENSSL), sealed, "the same input gives the same bytes")

    def test_a_changed_file_another_path_and_another_passphrase_are_refused(self):
        sealed = view.seal(keys(), JSON_PATH, JSON_TEXT, OPENSSL)
        for bad in (sealed[:20] + bytes([sealed[20] ^ 1]) + sealed[21:], sealed[:40]):
            with self.assertRaises(ValueError):
                view.open_file(keys(), JSON_PATH, bad, OPENSSL)
        with self.assertRaises(ValueError):
            view.open_file(keys(), "snapshots/library/manga.json", sealed, OPENSSL)
        with self.assertRaises(ValueError):
            view.open_file(keys("another passphrase"), JSON_PATH, sealed, OPENSSL)


@unittest.skipUnless(OPENSSL, "needs the openssl program")
class Publish(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.data, self.out = os.path.join(self.tmp, "data"), os.path.join(self.tmp, "out")
        self.write("snapshots/library/index.json", {"tabs": []})
        self.write("state/hub.json", {"pins": ["a"]})
        self.write("covers/ebooks/a.jpg", b"\xff\xd8 not really a picture")
        self.write("outbox/pending/o_1.json", {"secret": "a request that is still waiting"})
        self.write("_sheet/Ebooks.json", {"rows": []})
        self.write("config/ids.json", {"steamProfile": "1"})
        self.write("state/.gitkeep", b"")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, rel, value):
        path = os.path.join(self.data, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(value if isinstance(value, bytes) else json.dumps(value).encode("utf-8"))

    def publish(self, phrase=PHRASE, **kw):
        return view.run(self.data, self.out, phrase, openssl=OPENSSL, iterations=1000, **kw)

    def opened(self, phrase=PHRASE):
        with open(os.path.join(self.out, "meta.json"), encoding="utf-8") as f:
            meta = json.load(f)
        k = self.keys = view.Keys(view.derive(phrase, base64.b64decode(meta["salt"]), meta["iter"]))

        def read(path):
            with open(os.path.join(self.out, view.name_of(k, path)), "rb") as f:
                return view.open_file(k, path, f.read(), OPENSSL)
        index = json.loads(read(view.INDEX))
        return index, read

    def bins(self):
        return sorted(n for n in os.listdir(self.out) if n.endswith(".bin"))

    def test_publishes_what_the_hub_reads_and_nothing_else(self):
        self.assertEqual(self.publish(), {"files": 3, "written": 4, "removed": 0})
        index, read = self.opened()
        self.assertEqual(sorted(index["files"]), ["covers/ebooks/a.jpg", "snapshots/library/index.json", "state/hub.json"])
        self.assertEqual(json.loads(read("state/hub.json")), {"pins": ["a"]})
        self.assertEqual(read("covers/ebooks/a.jpg"), b"\xff\xd8 not really a picture")
        self.assertEqual(len(self.bins()), 4)
        # Nothing published says what it is: no path, no title, no plain JSON.
        for name in os.listdir(self.out):
            with open(os.path.join(self.out, name), "rb") as f:
                blob = f.read()
            for word in (b"hub.json", b"pins", b"picture", b"waiting", b"steamProfile"):
                self.assertNotIn(word, blob, name)

    def test_a_second_run_with_nothing_new_writes_nothing(self):
        self.publish()
        before = {n: os.path.getmtime(os.path.join(self.out, n)) for n in os.listdir(self.out)}
        self.assertEqual(self.publish(), {"files": 3, "written": 0, "removed": 0})
        self.assertEqual({n: os.path.getmtime(os.path.join(self.out, n)) for n in os.listdir(self.out)}, before)

    def test_one_changed_file_rewrites_that_file_and_the_index(self):
        self.publish()
        self.write("state/hub.json", {"pins": ["a", "b"]})
        self.assertEqual(self.publish()["written"], 2)
        self.assertEqual(json.loads(self.opened()[1]("state/hub.json")), {"pins": ["a", "b"]})

    def test_a_file_that_is_gone_is_taken_down(self):
        self.publish()
        os.remove(os.path.join(self.data, "covers", "ebooks", "a.jpg"))
        self.assertEqual(self.publish(), {"files": 2, "written": 1, "removed": 1})
        self.assertEqual(len(self.bins()), 3)

    def test_a_damaged_published_file_is_made_again(self):
        self.publish()
        _, read = self.opened()
        target = os.path.join(self.out, view.name_of(self.keys, "state/hub.json"))
        with open(target, "r+b") as f:
            f.seek(20)
            f.write(b"\x00\x00")
        self.assertEqual(self.publish()["written"], 1)
        self.assertEqual(json.loads(read("state/hub.json")), {"pins": ["a"]})

    def test_a_new_passphrase_replaces_everything_and_the_old_one_stops_working(self):
        self.publish()
        old = self.bins()
        self.assertEqual(self.publish("a different passphrase"), {"files": 3, "written": 4, "removed": 4})
        self.assertFalse(set(old) & set(self.bins()))
        with self.assertRaises(OSError):
            self.opened(PHRASE)
        self.assertEqual(len(self.opened("a different passphrase")[0]["files"]), 3)

    def test_a_short_passphrase_is_refused(self):
        for phrase in ("", "short", "  eleven char  "):
            with self.assertRaises(SystemExit):
                self.publish(phrase)
        self.assertFalse(os.path.exists(self.out))

    def test_gyokan_file_is_cut_down_to_what_the_hub_shows(self):
        g = os.path.join(self.tmp, "gyokan.json")
        with open(g, "w", encoding="utf-8") as f:
            json.dump({"app": "gyokan", "when": "2026-11-29T00:00:00Z", "settings": {"key": "private"}, "known": ["猫"],
                       "books": [{"title": "本", "pos": 5}], "summaries": [{"id": "s1", "points": [{"head": "要点"}]}],
                       "quotes": [{"id": "q1", "text": "引用", "book": "本", "added": 1, "bookId": "b1", "sig": {"title": "本"}}],
                       "notes": [{"id": "n1", "hand": "メモ", "comment": "c", "book": "本", "added": 2, "g": 99}],
                       "vocab": [{"id": "v1", "word": "猫", "read": "ねこ", "gloss": "cat", "sent": "猫だ", "book": "本", "added": 3, "ws": 0}]}, f)
        self.assertEqual(self.publish(gyokan=g)["files"], 4)
        got = json.loads(self.opened()[1](view.GYOKAN_PATH))
        self.assertEqual(sorted(got), ["app", "notes", "points", "quotes", "summaries", "vocab"])
        self.assertEqual(got["summaries"], [{"id": "s1", "points": [{"head": "要点"}]}])
        self.assertEqual(got["quotes"], [{"id": "q1", "text": "引用", "book": "本", "added": 1}])
        self.assertEqual(got["notes"], [{"id": "n1", "hand": "メモ", "comment": "c", "book": "本", "added": 2}])
        self.assertEqual(got["vocab"][0], {"id": "v1", "word": "猫", "read": "ねこ", "gloss": "cat", "sent": "猫だ", "book": "本", "added": 3})

    def test_a_file_that_is_not_gyokans_is_left_out(self):
        g = os.path.join(self.tmp, "gyokan.json")
        for text in ("not json", json.dumps({"app": "something else"}), json.dumps([1, 2])):
            with open(g, "w", encoding="utf-8") as f:
                f.write(text)
            self.publish(gyokan=g)
            self.assertNotIn(view.GYOKAN_PATH, self.opened()[0]["files"])
        self.assertEqual(self.publish(gyokan=os.path.join(self.tmp, "missing.json"))["files"], 3)


if __name__ == "__main__":
    unittest.main()
