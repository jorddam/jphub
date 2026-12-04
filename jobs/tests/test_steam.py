import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import steam  # noqa: E402
from lib.sheets import FixtureSheet  # noqa: E402


def seen(**hours):
    return [{"appid": a, "name": "Game " + a, "recent_h": r, "total_h": t} for a, (r, t) in hours.items()]


class Ledger(unittest.TestCase):
    def test_first_sighting_counts_its_two_week_hours(self):
        led = steam.update_ledger({}, seen(a=(14.4, 40.0), b=(0.3, 0.9)), "2026-11-21")
        self.assertEqual(led["h30"], {"a": 14.4, "b": 0.3})
        self.assertEqual(led["playing"], ["a"])

    def test_later_days_add_the_growth_in_total_hours(self):
        led = steam.update_ledger({}, seen(a=(0.5, 10.0)), "2026-11-01")
        led = steam.update_ledger(led, seen(a=(1.2, 10.7)), "2026-11-05")
        self.assertEqual(led["h30"]["a"], 1.2)
        self.assertEqual(led["games"]["a"]["last_played"], "2026-11-05")
        self.assertEqual(led["playing"], ["a"])

    def test_a_game_gone_quiet_drops_off_after_three_weeks(self):
        led = steam.update_ledger({}, seen(a=(5.0, 50.0)), "2026-11-01")
        led = steam.update_ledger(led, seen(a=(0.0, 50.0)), "2026-11-25")
        self.assertEqual(led["h30"]["a"], 5.0)
        self.assertEqual(led["playing"], [])

    def test_old_play_ages_out_of_the_thirty_day_window(self):
        led = steam.update_ledger({}, seen(a=(5.0, 50.0)), "2026-09-01")
        led = steam.update_ledger(led, seen(a=(0.2, 50.2)), "2026-11-20")
        self.assertEqual(led["h30"].get("a", 0), 0)
        self.assertNotIn("2026-09-01", led["days"])

    def test_profile_page_parsing(self):
        xml = ("<mostPlayedGame><gameName><![CDATA[Dead Cells]]></gameName>"
               "<gameLink><![CDATA[https://steamcommunity.com/app/588650]]></gameLink>"
               "<hoursPlayed>14.9</hoursPlayed><hoursOnRecord>1,040</hoursOnRecord></mostPlayedGame>")
        orig = steam._get
        steam._get = lambda url: xml
        try:
            self.assertEqual(steam.fetch_profile_xml("1"), [
                {"appid": "588650", "name": "Dead Cells", "recent_h": 14.9, "total_h": 1040.0}])
        finally:
            steam._get = orig


class Reply:
    """What urlopen gives back, cut down to what the job uses."""
    def __init__(self, text):
        self.text = text

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self.text.encode("utf-8")


def refused(code, headers=None):
    return urllib.error.HTTPError("https://example.invalid/?key=SECRET", code, "no", headers or {}, None)


class BusySteam(unittest.TestCase):
    """Steam often says 429 to shared servers. The job waits and tries again, then skips the day."""

    def get(self, replies, **kw):
        waited = []
        with mock.patch.object(steam.urllib.request, "urlopen", side_effect=replies) as urlopen:
            try:
                return steam._get("https://example.invalid/?key=SECRET", sleep=waited.append, **kw), waited, urlopen
            except Exception as e:      # noqa: BLE001 - the tests look at what was raised
                return e, waited, urlopen

    def test_a_rate_limit_is_tried_again_after_a_wait(self):
        got, waited, _ = self.get([refused(429), refused(503), Reply("ok")])
        self.assertEqual(got, "ok")
        self.assertEqual(waited, list(steam.RETRY_WAITS[:2]))

    def test_a_dropped_connection_is_tried_again(self):
        got, waited, _ = self.get([urllib.error.URLError("reset"), TimeoutError(), Reply("ok")])
        self.assertEqual(got, "ok")
        self.assertEqual(len(waited), 2)

    def test_it_gives_up_after_the_last_wait_without_naming_the_address(self):
        got, waited, urlopen = self.get([refused(429)] * 4)
        self.assertIsInstance(got, steam.Busy)
        self.assertEqual(str(got), "HTTP 429")
        self.assertEqual(waited, list(steam.RETRY_WAITS))
        self.assertEqual(urlopen.call_count, len(steam.RETRY_WAITS) + 1)

    def test_steam_can_ask_for_a_longer_wait_up_to_a_limit(self):
        _, waited, _ = self.get([refused(429, {"Retry-After": "30"}), refused(429, {"Retry-After": "9999"}),
                                 refused(429, {"Retry-After": "1"}), Reply("ok")], waits=(5, 5, 5))
        self.assertEqual(waited, [30, steam.MAX_WAIT, 5])

    def test_a_wrong_key_or_profile_fails_at_once(self):
        for code in (400, 401, 403, 404):
            got, waited, urlopen = self.get([refused(code), Reply("never")])
            self.assertIsInstance(got, urllib.error.HTTPError, code)
            self.assertEqual((waited, urlopen.call_count), ([], 1), code)


class SkippedDay(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.dir, "config"))
        with open(os.path.join(self.dir, "config", "ids.json"), "w", encoding="utf-8") as f:
            json.dump({"steamProfile": "1"}, f)
        self.ledger = os.path.join(self.dir, "snapshots", "steam", "ledger.json")
        self.env = mock.patch.dict(os.environ)
        self.env.start()
        for name in ("STEAM_PROFILE", "STEAM_API_KEY", "GITHUB_ACTIONS"):
            os.environ.pop(name, None)

        def busy(url):
            raise steam.Busy("HTTP 429")
        self.get = mock.patch.object(steam, "_get", busy)
        self.get.start()

    def tearDown(self):
        self.get.stop()
        self.env.stop()
        shutil.rmtree(self.dir, ignore_errors=True)

    def read_on(self, day):
        steam.run(self.dir, day + "T08:52:00Z", seen=seen(a=(2.0, 20.0)))
        with open(self.ledger, "rb") as f:
            return f.read()

    def test_a_missed_day_changes_nothing_and_is_not_a_failure(self):
        before = self.read_on("2026-12-02")
        out = steam.run(self.dir, "2026-12-04T08:52:00Z")
        self.assertEqual(out, {"skipped": "HTTP 429", "lastReading": "2026-12-02T08:52:00Z", "stale": False})
        with open(self.ledger, "rb") as f:
            self.assertEqual(f.read(), before)

    def test_several_missed_days_in_a_row_are_a_failure(self):
        self.read_on("2026-12-02")
        self.assertFalse(steam.run(self.dir, "2026-12-05T08:52:00Z")["stale"])
        self.assertTrue(steam.run(self.dir, "2026-12-06T08:52:00Z")["stale"])

    def test_no_reading_ever_is_a_failure(self):
        out = steam.run(self.dir, "2026-12-04T08:52:00Z")
        self.assertEqual((out["lastReading"], out["stale"]), (None, True))
        self.assertFalse(os.path.exists(self.ledger))

    def test_the_job_ends_cleanly_on_a_missed_day_and_fails_on_a_stale_one(self):
        import run
        self.read_on("2026-12-02")
        for today, code in (("2026-12-04", 0), ("2026-12-09", 1)):
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.object(run, "now_iso", lambda: today + "T08:52:00Z"), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                self.assertEqual(run.main(["steam", "--data", self.dir]), code)
            self.assertEqual(json.loads(out.getvalue())["skipped"], "HTTP 429")   # stdout stays JSON on a PC
            self.assertIn("::%s::" % ("error" if code else "warning"), err.getvalue())

    def test_on_github_the_note_goes_where_actions_reads_it(self):
        import run
        self.read_on("2026-12-02")
        os.environ["GITHUB_ACTIONS"] = "true"
        out = io.StringIO()
        with mock.patch.object(run, "now_iso", lambda: "2026-12-04T08:52:00Z"), contextlib.redirect_stdout(out):
            self.assertEqual(run.main(["steam", "--data", self.dir]), 0)
        self.assertTrue(out.getvalue().startswith("::warning::Steam gave no reading today (HTTP 429)."))


class SheetUpdate(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.dir, "_sheet"))
        with open(os.path.join(self.dir, "_sheet", "Games (PC).json"), "w", encoding="utf-8") as f:
            json.dump({"tab": "Games (PC)", "values": [
                ["jp_tier", "game", "id", "hours", "last_played", "status"],
                ["S", "Fata Morgana", "303310", "", "", ""],
                ["", "Dead Cells", "588650", "30", "", "Finished"],
                ["", "Untouched", "111", "", "", ""]]}, f)
        self.sheet = FixtureSheet(os.path.join(self.dir, "_sheet"))

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_fills_playtime_and_starts_only_untouched_games(self):
        out = steam.run(self.dir, "2026-11-22T08:52:00Z", sheet=self.sheet, seen=[
            {"appid": "303310", "name": "Fata Morgana", "recent_h": 2.5, "total_h": 2.5},
            {"appid": "588650", "name": "Dead Cells", "recent_h": 14.9, "total_h": 40.5}])
        rows = self.sheet.read("Games (PC)")
        self.assertEqual(rows[1][3:], ["2.5", "2026-11-22", "In progress"])
        self.assertEqual(rows[2][3:], ["40.5", "2026-11-22", "Finished"])
        self.assertEqual(rows[3][3:], ["", "", ""])
        self.assertEqual(out["playing"], ["Dead Cells", "Fata Morgana"])


if __name__ == "__main__":
    unittest.main()
