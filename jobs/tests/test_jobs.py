"""Run from the jphub folder:  py -3.9 -m unittest discover -s jobs/tests -v"""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import library_snapshot  # noqa: E402
import outbox_apply  # noqa: E402
from lib.articles import FixtureArticles  # noqa: E402
from lib.library import BY_TAB, col_letter, series_status, snapshot_tab, work_key  # noqa: E402
from lib.sheets import FixtureSheet  # noqa: E402

NOW = "2026-11-22T12:00:00Z"
MANGA_HEAD = ["Title (日本語)", "Reading", "English Title", "Vol.", "Author", "Status", "My Rating (1-5)"]
WEB_HEAD = ["Rank", "Title", "Author", "Status", "Site", "Genre", "Style", "Characters", "Pages", "Status"]


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.dir, "_sheet"))
        self.sheet = FixtureSheet(os.path.join(self.dir, "_sheet"))
        self.put("Ebooks", [["Title (日本語)", "English Title", "Author", "Status", "My Rating (1-5)"],
                           ["かがみの孤城", "Lonely Castle in the Mirror", "辻村深月", "", ""],
                           ["キッチン", "Kitchen", "吉本ばなな", "On hold", ""],
                           ["秘密", "Secret", "東野圭吾", "", ""],
                           ["秘密", "Secret (another edition)", "東野圭吾", "", ""]])
        self.put("Manga", [MANGA_HEAD,
                          ["MONSTER 完全版", "", "", "1", "浦沢直樹", "Finished", ""],
                          ["MONSTER 完全版", "", "", "2", "浦沢直樹", "In progress", ""],
                          ["MONSTER 完全版", "", "", "3", "浦沢直樹", "", ""],
                          ["よつばと!", "", "", "2", "あずまきよひこ", "", ""],
                          ["よつばと!", "", "", "1", "あずまきよひこ", "", ""],
                          ["よつばと!", "", "", "10", "あずまきよひこ", "", ""]])
        self.put("Online stories", [WEB_HEAD,
                                   ["1", "横浜駅SF", "柞刈湯葉", "", "カクヨム", "SF", "", "", "", "Complete"]])
        self.put("Wishlist", [["Title (日本語)", "English Title"], ["黒牢城", "Kokurojo"]])

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def put(self, tab, values):
        with open(os.path.join(self.dir, "_sheet", tab + ".json"), "w", encoding="utf-8") as f:
            json.dump({"tab": tab, "values": values}, f, ensure_ascii=False)

    def col(self, tab, header_index):
        return [r[header_index] if len(r) > header_index else "" for r in self.sheet.read(tab)[1:]]

    def apply(self, **req):
        req.setdefault("target", "sheet")
        return outbox_apply.apply_sheet_request(req, self.sheet)


class RowWrites(Base):
    def test_sets_status_when_cell_is_as_the_app_saw_it(self):
        out = self.apply(tab="Ebooks", match={"title": "かがみの孤城"}, rowHint=2,
                         set={"Status": "In progress"}, expect={"Status": ""})
        self.assertEqual(out["result"], "applied")
        self.assertEqual(self.col("Ebooks", 3)[0], "In progress")

    def test_leaves_a_cell_changed_elsewhere_and_reports_it(self):
        out = self.apply(tab="Ebooks", match={"title": "キッチン"}, rowHint=3,
                         set={"Status": "In progress"}, expect={"Status": ""})
        self.assertEqual(out["result"], "conflict")
        self.assertEqual(out["current"], "On hold")
        self.assertEqual(self.col("Ebooks", 3)[1], "On hold")

    def test_blank_and_not_started_count_as_the_same(self):
        out = self.apply(tab="Ebooks", match={"title": "かがみの孤城"},
                         set={"Status": "In progress"}, expect={"Status": "Not started"})
        self.assertEqual(out["result"], "applied")

    def test_finds_the_book_again_when_rows_have_shifted(self):
        out = self.apply(tab="Ebooks", match={"title": "キッチン"}, rowHint=2,
                         set={"Status": "Finished", "Rating": 4}, expect={"Status": "On hold"})
        self.assertEqual(out["result"], "applied")
        self.assertEqual(out["row"], 3)
        self.assertEqual(self.sheet.read("Ebooks")[2][3:5], ["Finished", 4])
        self.assertEqual(self.col("Ebooks", 3)[0], "")

    def test_same_value_is_a_noop(self):
        out = self.apply(tab="Ebooks", match={"title": "キッチン"}, set={"Status": "On hold"})
        self.assertEqual(out["result"], "noop")

    def test_two_rows_with_one_title_need_a_row_hint(self):
        out = self.apply(tab="Ebooks", match={"title": "秘密"}, set={"Status": "In progress"})
        self.assertEqual(out["result"], "ambiguous")
        out = self.apply(tab="Ebooks", match={"title": "秘密"}, rowHint=5, set={"Status": "In progress"})
        self.assertEqual(out["result"], "applied")
        self.assertEqual(self.col("Ebooks", 3)[2:], ["", "In progress"])

    def test_missing_title(self):
        out = self.apply(tab="Ebooks", match={"title": "存在しない本"}, set={"Status": "Finished"})
        self.assertEqual(out["result"], "row_missing")

    def test_writes_my_status_column_not_the_story_status(self):
        out = self.apply(tab="Online stories", match={"title": "横浜駅SF"}, set={"Status": "In progress"})
        self.assertEqual(out["result"], "applied")
        row = self.sheet.read("Online stories")[1]
        self.assertEqual((row[3], row[9]), ("In progress", "Complete"))


class Rejections(Base):
    def test_only_status_and_rating_can_change(self):
        for bad in ({"set": {"Author": "x"}}, {"set": {"Status": "Whatever"}}, {"set": {"Rating": 9}},
                    {"set": {}}, {"set": {"Status": "Finished"}, "op": "delete_everything"}):
            out = self.apply(tab="Ebooks", match={"title": "キッチン"}, **bad)
            self.assertEqual(out["result"], "rejected", bad)
        before = self.sheet.read("Ebooks")
        self.assertEqual(before[2][2], "吉本ばなな")

    def test_tabs_without_a_status_column_are_read_only(self):
        self.assertEqual(self.apply(tab="Wishlist", match={"title": "黒牢城"},
                                    set={"Status": "Finished"})["result"], "rejected")
        self.assertEqual(self.apply(tab="In Progress", match={"title": "x"},
                                    set={"Status": "Finished"})["result"], "rejected")

    def test_series_scope_only_on_series_tabs(self):
        out = self.apply(tab="Ebooks", scope="series", match={"title": "秘密"}, set={"Status": "Finished"})
        self.assertEqual(out["result"], "rejected")


class Series(Base):
    def statuses(self, title):
        return [r[5] for r in self.sheet.read("Manga")[1:] if r[0] == title]

    def test_next_volume_finishes_current_and_starts_the_next(self):
        out = self.apply(tab="Manga", scope="series", op="next_volume", match={"title": "MONSTER 完全版"},
                         expect={"Status": "In progress"})
        self.assertEqual(out["result"], "applied")
        self.assertEqual(self.statuses("MONSTER 完全版"), ["Finished", "Finished", "In progress"])

    def test_next_volume_on_the_last_volume_finishes_the_series(self):
        for _ in range(2):
            self.apply(tab="Manga", scope="series", op="next_volume", match={"title": "MONSTER 完全版"})
        self.assertEqual(self.statuses("MONSTER 完全版"), ["Finished"] * 3)
        vols = [{"status": s} for s in self.statuses("MONSTER 完全版")]
        self.assertEqual(series_status(vols), "Finished")

    def test_starting_a_series_marks_volume_one_by_number_not_row_order(self):
        out = self.apply(tab="Manga", scope="series", match={"title": "よつばと!"},
                         set={"Status": "In progress"}, expect={"Status": ""})
        self.assertEqual(out["result"], "applied")
        rows = [r for r in self.sheet.read("Manga")[1:] if r[0] == "よつばと!"]
        self.assertEqual({r[3]: r[5] for r in rows}, {"2": "", "1": "In progress", "10": ""})

    def test_hold_moves_the_current_volume_only(self):
        self.apply(tab="Manga", scope="series", match={"title": "MONSTER 完全版"}, set={"Status": "On hold"})
        self.assertEqual(self.statuses("MONSTER 完全版"), ["Finished", "On hold", ""])

    def test_finishing_a_series_finishes_every_volume(self):
        self.apply(tab="Manga", scope="series", match={"title": "よつばと!"}, set={"Status": "Finished"})
        self.assertEqual(self.statuses("よつばと!"), ["Finished"] * 3)

    def test_series_conflict_when_the_sheet_moved_on(self):
        out = self.apply(tab="Manga", scope="series", match={"title": "MONSTER 完全版"},
                         set={"Status": "Dropped"}, expect={"Status": ""})
        self.assertEqual((out["result"], out["current"]), ("conflict", "In progress"))
        self.assertEqual(self.statuses("MONSTER 完全版"), ["Finished", "In progress", ""])


class Snapshot(Base):
    def test_keys_columns_and_fields(self):
        snap = snapshot_tab(BY_TAB["Online stories"], self.sheet.read("Online stories"), NOW)
        self.assertEqual(snap["statusCol"], "D")
        row = snap["rows"][0]
        self.assertEqual((row["row"], row["title"], row["creator"], row["site"]), (2, "横浜駅SF", "柞刈湯葉", "カクヨム"))
        self.assertEqual(row["key"], work_key("Online stories", "横浜駅SF"))
        self.assertEqual(len(row["key"]), 10)
        self.assertEqual([col_letter(i) for i in (0, 19, 25, 26)], ["A", "T", "Z", "AA"])

    def test_volumes_of_a_series_share_one_key(self):
        snap = snapshot_tab(BY_TAB["Manga"], self.sheet.read("Manga"), NOW)
        keys = {r["key"] for r in snap["rows"] if r["title"] == "MONSTER 完全版"}
        self.assertEqual(len(keys), 1)
        self.assertTrue(snap["series"])


class WholeRun(Base):
    def test_pending_requests_are_applied_logged_and_removed(self):
        os.makedirs(os.path.join(self.dir, "outbox", "pending"))
        os.makedirs(os.path.join(self.dir, "snapshots", "articles"))
        with open(os.path.join(self.dir, "snapshots", "articles", "2026-11.json"), "w", encoding="utf-8") as f:
            json.dump({"records": [{"id": "recA", "read": False}]}, f)
        reqs = [
            {"id": "o1", "target": "sheet", "tab": "Ebooks", "match": {"title": "かがみの孤城"},
             "set": {"Status": "In progress"}, "expect": {"Status": ""}},
            {"id": "o2", "target": "airtable", "match": {"id": "recA"}, "set": {"Read": True}},
            {"id": "o3", "target": "shell", "run": "rm -rf /"},
        ]
        for i, r in enumerate(reqs):
            with open(os.path.join(self.dir, "outbox", "pending", "%d.json" % i), "w", encoding="utf-8") as f:
                json.dump(r, f, ensure_ascii=False)
        with open(os.path.join(self.dir, "outbox", "pending", "9.json"), "w", encoding="utf-8") as f:
            f.write("{not json")
        library_snapshot.run(self.dir, self.sheet, NOW)
        results, touched = outbox_apply.run(self.dir, self.sheet, FixtureArticles(self.dir), NOW)
        self.assertEqual([r["result"] for r in results], ["applied", "applied", "rejected", "rejected"])
        self.assertEqual(touched, ["Ebooks"])
        self.assertEqual(os.listdir(os.path.join(self.dir, "outbox", "pending")), [])
        with open(os.path.join(self.dir, "outbox", "status.json"), encoding="utf-8") as f:
            self.assertEqual([r["id"] for r in json.load(f)["results"]], ["o1", "o2", "o3", "9"])
        with open(os.path.join(self.dir, "snapshots", "articles", "2026-11.json"), encoding="utf-8") as f:
            self.assertTrue(json.load(f)["records"][0]["read"])
        library_snapshot.run(self.dir, self.sheet, "2026-11-22T12:05:00Z", only_tabs=touched)
        with open(os.path.join(self.dir, "snapshots", "library", "ebooks.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["rows"][0]["status"], "In progress")


class Articles(Base):
    def test_feed_is_split_by_month_and_rewritten_only_when_changed(self):
        import articles_snapshot

        class Feed:
            def list_since(self, iso):
                self.since = iso
                return [{"id": "a", "added": "2026-11-22T18:20:12.000Z", "read": False},
                        {"id": "b", "added": "2026-10-30T10:00:00.000Z", "read": True},
                        {"id": "c", "added": "2026-11-21T11:14:50.000Z", "read": False}]
        feed = Feed()
        self.assertEqual(articles_snapshot.run(self.dir, feed, NOW), ["2026-10", "2026-11"])
        self.assertEqual(feed.since, "2000-01-01")     # the first run copies the whole history
        with open(os.path.join(self.dir, "snapshots", "articles", "2026-11.json"), encoding="utf-8") as f:
            self.assertEqual([r["id"] for r in json.load(f)["records"]], ["a", "c"])
        self.assertEqual(articles_snapshot.run(self.dir, feed, "2026-11-22T13:00:00Z"), [])
        self.assertEqual(feed.since, "2026-10-01")     # after that, this month and last
        with open(os.path.join(self.dir, "snapshots", "articles", "index.json"), encoding="utf-8") as f:
            index = json.load(f)
        self.assertEqual(index["months"], [{"month": "2026-10", "count": 1}, {"month": "2026-11", "count": 2}])
        self.assertEqual(index["fields"], articles_snapshot.FIELDS)

    def test_articles_the_feed_no_longer_has_are_kept(self):
        import articles_snapshot

        class Feed:
            def __init__(self, records):
                self.records = records

            def list_since(self, iso):
                return [dict(r) for r in self.records]
        a = {"id": "a", "added": "2026-11-22T18:20:12.000Z", "read": False}
        c = {"id": "c", "added": "2026-11-21T11:14:50.000Z", "read": True}
        articles_snapshot.run(self.dir, Feed([a, c]), NOW)
        # Airtable was trimmed: c is gone, a was marked read, d is new.
        d = {"id": "d", "added": "2026-11-23T11:00:00.000Z", "read": False}
        later = "2026-11-23T13:00:00Z"
        self.assertEqual(articles_snapshot.run(self.dir, Feed([dict(a, read=True), d]), later), ["2026-11"])
        path = os.path.join(self.dir, "snapshots", "articles", "2026-11.json")
        with open(path, encoding="utf-8") as f:
            records = json.load(f)["records"]
        self.assertEqual([(r["id"], r["read"]) for r in records], [("d", False), ("a", True), ("c", True)])
        # An empty answer from the feed changes nothing.
        self.assertEqual(articles_snapshot.run(self.dir, Feed([]), later), [])
        with open(path, encoding="utf-8") as f:
            self.assertEqual(len(json.load(f)["records"]), 3)
        with open(os.path.join(self.dir, "snapshots", "articles", "index.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["months"], [{"month": "2026-11", "count": 3}])

    def index(self):
        with open(os.path.join(self.dir, "snapshots", "articles", "index.json"), encoding="utf-8") as f:
            return json.load(f)

    def month(self, month):
        with open(os.path.join(self.dir, "snapshots", "articles", month + ".json"), encoding="utf-8") as f:
            return json.load(f)["records"]

    def old_files(self, index):
        """Month files as they were before the award, type and topic fields: an index with no "fields"."""
        out = os.path.join(self.dir, "snapshots", "articles")
        os.makedirs(out)
        old = [{"id": "old", "added": "2026-06-03T11:00:00.000Z", "read": True, "hook": "before"},
               {"id": "gone", "added": "2026-06-02T11:00:00.000Z", "read": False}]
        with open(os.path.join(out, "2026-06.json"), "w", encoding="utf-8") as f:
            json.dump({"month": "2026-06", "records": old}, f)
        if index is not None:
            with open(os.path.join(out, "index.json"), "w", encoding="utf-8") as f:
                json.dump(index, f)

    class Since:                            # a feed that answers by date, as Notion does
        def __init__(self, records):
            self.records, self.asked = records, []

        def list_since(self, iso):
            self.asked.append(iso)
            return [dict(r) for r in self.records if r["added"][:10] >= iso]

    def test_files_from_before_the_new_fields_are_copied_in_full_once(self):
        import articles_snapshot
        self.old_files({"months": [{"month": "2026-06", "count": 2}]})
        self.assertTrue(articles_snapshot.needs_full(self.dir))
        feed = self.Since([
            {"id": "old", "added": "2026-06-03T11:00:00.000Z", "read": True, "hook": "rewritten", "award": True,
             "award_note": "Why.", "type": "ルポ / Reportage", "topic": "土地・歴史 / Places & history"},
            {"id": "new", "added": "2026-11-22T11:00:00.000Z", "read": False, "award": False, "type": "エッセイ / Essay"}])
        self.assertEqual(articles_snapshot.run(self.dir, feed, NOW), ["2026-06", "2026-11"])
        old, gone = self.month("2026-06")
        self.assertEqual((old["hook"], old["award"], old["type"]), ("rewritten", True, "ルポ / Reportage"))
        self.assertEqual(gone["id"], "gone")           # the feed no longer has it: kept as it was
        self.assertEqual(self.index()["fields"], articles_snapshot.FIELDS)
        self.assertFalse(articles_snapshot.needs_full(self.dir))
        # Only once: the runs after it look at this month and last again.
        self.assertEqual(articles_snapshot.run(self.dir, feed, "2026-11-22T13:00:00Z"), [])
        self.assertEqual(feed.asked, ["2000-01-01", "2026-10-01"])

    def test_the_one_full_copy_ends_even_when_the_feed_has_no_new_fields(self):
        import articles_snapshot
        for index in ({"months": []}, {"months": [], "fields": "?"}, ["not an index"]):
            shutil.rmtree(os.path.join(self.dir, "snapshots"), ignore_errors=True)
            self.old_files(index)
            # Stands in for the Airtable fallback: its rows have no award, type or topic at all.
            feed = self.Since([{"id": "old", "added": "2026-06-03T11:00:00.000Z", "read": True}])
            articles_snapshot.run(self.dir, feed, NOW)
            articles_snapshot.run(self.dir, feed, NOW)
            articles_snapshot.run(self.dir, self.Since([]), NOW)
            self.assertEqual(feed.asked, ["2000-01-01", "2026-10-01"])
            self.assertEqual(self.index(), {"months": [{"month": "2026-06", "count": 2}], "fields": articles_snapshot.FIELDS})

    def test_a_full_copy_that_fails_is_tried_again(self):
        import articles_snapshot
        self.old_files({"months": [{"month": "2026-06", "count": 2}]})

        class Down:
            def list_since(self, iso):
                raise SystemExit("Notion answered 502")
        with self.assertRaises(SystemExit):
            articles_snapshot.run(self.dir, Down(), NOW)
        self.assertTrue(articles_snapshot.needs_full(self.dir))
        self.assertEqual(len(self.month("2026-06")), 2)

    def test_a_full_copy_on_request(self):
        import articles_snapshot
        rows = [{"id": "old", "added": "2026-06-03T11:00:00.000Z", "read": False, "summary": "first"},
                {"id": "new", "added": "2026-11-22T11:00:00.000Z", "read": False}]
        articles_snapshot.run(self.dir, self.Since(rows), NOW)
        # An old row is rewritten in Notion. The usual run does not reach back to June; a full one does.
        rows[0]["summary"] = "second"
        feed = self.Since(rows)
        self.assertEqual(articles_snapshot.run(self.dir, feed, NOW), [])
        self.assertEqual(self.month("2026-06")[0]["summary"], "first")
        self.assertEqual(articles_snapshot.run(self.dir, feed, NOW, full=True), ["2026-06"])
        self.assertEqual(self.month("2026-06")[0]["summary"], "second")
        self.assertEqual(feed.asked, ["2026-10-01", "2000-01-01"])
        self.assertEqual(articles_snapshot.run(self.dir, feed, NOW), [])           # asking once is not a switch left on
        self.assertEqual(feed.asked[-1], "2026-10-01")

    def test_the_fallback_feed_does_not_wipe_fields_it_never_had(self):
        import articles_snapshot
        notion = {"id": "a", "added": "2026-11-22T11:00:00.000Z", "read": False, "award": True, "award_note": "Why.",
                  "type": "評論 / Criticism", "topic": "本・ことば / Books & language"}
        articles_snapshot.run(self.dir, self.Since([notion]), NOW)
        airtable = {"id": "a", "added": "2026-11-22T11:00:00.000Z", "read": True}
        self.assertEqual(articles_snapshot.run(self.dir, self.Since([airtable]), NOW), ["2026-11"])
        self.assertEqual(self.month("2026-11"), [dict(notion, read=True)])
        # Notion itself clearing a value does clear it: its rows always carry every field.
        articles_snapshot.run(self.dir, self.Since([dict(notion, award=False, award_note=None)]), NOW)
        self.assertEqual((self.month("2026-11")[0]["award"], self.month("2026-11")[0]["award_note"]), (False, None))

    def test_run_py_takes_full_and_says_which_kind_of_run_it_was(self):
        import contextlib
        import io
        import run as jobs_run
        asked = []

        class Feed:
            def list_since(self, iso):
                asked.append(iso)
                return [{"id": "a", "added": "2026-11-22T11:00:00.000Z", "read": False}]
        real = jobs_run.adapters
        jobs_run.adapters = lambda args: (None, Feed())
        try:
            said = []
            for argv in (["articles", "--data", self.dir], ["articles", "--data", self.dir],
                         ["articles", "--data", self.dir, "--full"]):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    self.assertEqual(jobs_run.main(argv), 0)
                said.append(json.loads(out.getvalue())["full"])
        finally:
            jobs_run.adapters = real
        self.assertEqual(said, [True, False, True])       # the first run of all, a usual run, a run with --full
        self.assertEqual([a == "2000-01-01" for a in asked], [True, False, True])

    def test_a_read_mark_lands_in_the_hub_copy_when_airtable_has_let_go(self):
        os.makedirs(os.path.join(self.dir, "outbox", "pending"))
        os.makedirs(os.path.join(self.dir, "snapshots", "articles"))
        path = os.path.join(self.dir, "snapshots", "articles", "2026-08.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"records": [{"id": "recOld", "read": False}]}, f)

        class Trimmed:                      # stands in for Airtable: it has neither record any more
            def set_read(self, record_id, value):
                return False
        for i, rec in enumerate(["recOld", "recNowhere"]):
            with open(os.path.join(self.dir, "outbox", "pending", "%d.json" % i), "w", encoding="utf-8") as f:
                json.dump({"id": "o%d" % i, "target": "airtable", "match": {"id": rec}, "set": {"Read": True}}, f)
        results, _ = outbox_apply.run(self.dir, self.sheet, Trimmed(), NOW)
        self.assertEqual([r["result"] for r in results], ["applied", "row_missing"])
        with open(path, encoding="utf-8") as f:
            self.assertTrue(json.load(f)["records"][0]["read"])


def notion_page(page_id, title, added, airtable_id="", read=False, award=None, kind=None, topic=None):
    text = lambda v: [{"plain_text": v}] if v else []
    return {"object": "page", "id": page_id, "properties": {
        "Award": {"type": "checkbox", "checkbox": bool(award)},
        "Award note": {"type": "rich_text", "rich_text": text(award)},
        "Type": {"type": "select", "select": {"name": kind} if kind else None},
        "Topic": {"type": "select", "select": {"name": topic} if topic else None},
        "Title JP": {"type": "title", "title": [{"plain_text": title[:1]}, {"plain_text": title[1:]}]},
        "Title EN": {"type": "rich_text", "rich_text": text("English")},
        "URL": {"type": "url", "url": "https://example.jp/a"},
        "Source": {"type": "rich_text", "rich_text": text("オモコロ")},
        "Author": {"type": "rich_text", "rich_text": []},
        "Published": {"type": "date", "date": {"start": "2026-12-01", "end": None}},
        "Added": {"type": "date", "date": {"start": added}},
        "Category": {"type": "select", "select": {"name": "エッセイ / Essay"}},
        "Difficulty": {"type": "select", "select": {"name": "N2"}},
        "Length": {"type": "select", "select": None},
        "Summary": {"type": "rich_text", "rich_text": text("S")},
        "Hook": {"type": "rich_text", "rich_text": text("H")},
        "Key Vocab": {"type": "rich_text", "rich_text": text("語（ご） - word")},
        "Read": {"type": "checkbox", "checkbox": read},
        "Airtable ID": {"type": "rich_text", "rich_text": text(airtable_id)}}}


class Notion(Base):
    def feed(self, pages):
        from lib.articles import NotionArticles
        feed, calls = NotionArticles("token"), []

        def call(method, path, body=None):
            calls.append((method, path, body))
            if method == "PATCH":
                return {}
            flt = body["filter"]
            if flt["property"] == "Airtable ID":
                hits = [p for p in pages if p["properties"]["Airtable ID"]["rich_text"]
                        and p["properties"]["Airtable ID"]["rich_text"][0]["plain_text"] == flt["rich_text"]["equals"]]
                return {"results": hits, "has_more": False, "next_cursor": None}
            start = int(body.get("start_cursor") or 0)          # two per page, to exercise the paging
            return {"results": pages[start:start + 2], "has_more": start + 2 < len(pages),
                    "next_cursor": str(start + 2) if start + 2 < len(pages) else None}
        feed._call = call
        return feed, calls

    def test_pages_become_article_rows(self):
        pages = [notion_page("11111111-2222-3333-4444-555555555555", "題名", "2026-12-08T06:12:00.000-05:00", "recOld", True,
                             award="A rare look inside.", kind="ルポ / Reportage", topic="仕事・社会 / Work & society"),
                 notion_page("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", "新しい", "2026-12-09T11:05:00.000+00:00"),
                 notion_page("99999999-bbbb-cccc-dddd-eeeeeeeeeeee", "三つ目", "2026-12-09T11:05:00.000Z")]
        feed, calls = self.feed(pages)
        rows = feed.list_since("2026-11-01")
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][1], "data_sources/430d9e45-6ca4-8198-9f45-000bd2465f7c/query")
        self.assertEqual(calls[0][2]["filter"], {"property": "Added", "date": {"on_or_after": "2026-11-01"}})
        self.assertEqual(rows[0], {
            "id": "recOld", "jp": "題名", "en": "English", "url": "https://example.jp/a", "source": "オモコロ",
            "author": None, "published": "2026-12-01", "summary": "S", "hook": "H", "category": "エッセイ / Essay",
            "difficulty": "N2", "length": None, "vocab": "語（ご） - word", "read": True,
            "added": "2026-12-08T11:12:00.000Z", "award": True, "award_note": "A rare look inside.",
            "type": "ルポ / Reportage", "topic": "仕事・社会 / Work & society"})
        # A row not filled in yet: no award, and nothing for the page to show as type or topic.
        self.assertEqual([rows[1][k] for k in ("award", "award_note", "type", "topic")], [False, None, None, None])
        # An article that never was in Airtable is known by its Notion page id.
        self.assertEqual([r["id"] for r in rows[1:]], ["aaaaaaaabbbbccccddddeeeeeeeeeeee", "99999999bbbbccccddddeeeeeeeeeeee"])
        self.assertEqual(list(rows[0]), list(rows[1]))

    def test_read_marks_find_the_page_either_way(self):
        pages = [notion_page("11111111-2222-3333-4444-555555555555", "題名", "2026-12-08T11:12:00.000Z", "recOld")]
        feed, calls = self.feed(pages)
        self.assertTrue(feed.set_read("recOld", True))
        self.assertEqual(calls[-1], ("PATCH", "pages/11111111-2222-3333-4444-555555555555", {"properties": {"Read": {"checkbox": True}}}))
        self.assertTrue(feed.set_read("aaaaaaaabbbbccccddddeeeeeeeeeeee", False))
        self.assertEqual(calls[-1][1], "pages/aaaaaaaabbbbccccddddeeeeeeeeeeee")
        self.assertFalse(feed.set_read("recGone", True))

    def test_the_copy_job_reads_notion(self):
        import articles_snapshot
        pages = [notion_page("11111111-2222-3333-4444-555555555555", "題名", "2026-11-30T11:12:00.000Z", "recOld"),
                 notion_page("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", "新しい", "2026-12-09T11:05:00.000Z")]
        feed, _ = self.feed(pages)
        self.assertEqual(articles_snapshot.run(self.dir, feed, "2026-12-09T12:00:00Z"), ["2026-11", "2026-12"])
        with open(os.path.join(self.dir, "snapshots", "articles", "2026-12.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["records"][0]["jp"], "新しい")


if __name__ == "__main__":
    unittest.main()
