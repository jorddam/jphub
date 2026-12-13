"""The tidying of reading copies. Every text here is made up."""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import reader_build     # noqa: E402
import reader_clean     # noqa: E402

HEAD = "<h1>作り物の記事</h1>\n<p><small>試験サイト · 名無し</small></p>\n"
FOOT = "<hr/>\n<p><small>元の記事： https://example.test/a/1</small></p>\n"
ABOUT = "このサイトは試験のために作られた架空の読みものサイトで、毎週あたらしい作り物の記事をお届けしています。"


def para(i, n=4):
    return "".join("<p>これは記事%dの%d番目の段落で、どの記事の本文でもない作り物の文章です。</p>\n" % (i, k) for k in range(n))


def copy(i, tail="", n=4):
    return HEAD + para(i, n) + tail + FOOT


class SiteText(unittest.TestCase):
    def test_a_long_line_in_three_articles_is_the_sites(self):
        arts = [{ABOUT, "記事%dだけの文です。これは他の記事にはありません。" % i} for i in range(3)]
        self.assertEqual(reader_clean.site_text(arts), {ABOUT})

    def test_a_short_line_needs_most_of_the_source(self):
        arts = [{"ありがとう。"} if i < 5 else {"別の文%d" % i} for i in range(20)]      # 5 of 20: ordinary prose that repeats
        self.assertEqual(reader_clean.site_text(arts), set())
        arts = [{"Tweet"} for _ in range(20)]
        self.assertEqual(reader_clean.site_text(arts), {"Tweet"})

    def test_a_middling_line_needs_more_than_a_few_in_a_big_source(self):
        arts = [{"ありがとうございました。"} if i < 5 else {"x%d" % i} for i in range(100)]   # 5 of 100
        self.assertEqual(reader_clean.site_text(arts), set())


class Clean(unittest.TestCase):
    def test_site_lines_go_and_the_article_stays(self):
        raw = copy(1, "<p>%s</p>\n<ul><li>%s</li>\n</ul>\n" % (ABOUT, ABOUT))
        out, rep = reader_clean.clean(raw, "試験サイト", {ABOUT})
        self.assertNotIn(ABOUT, out)
        self.assertNotIn("<ul", out)
        self.assertEqual(rep["site"], 2)
        for k in range(4):
            self.assertIn("記事1の%d番目の段落" % k, out)
        self.assertIn("<h1>作り物の記事</h1>", out)
        self.assertIn("元の記事： https://example.test/a/1", out)

    def test_what_follows_a_marker_late_in_the_page_is_cut(self):
        raw = copy(1, "<h2>関連記事</h2>\n<ul><li>作り物の別の記事の題</li>\n<li>もう一つの題</li>\n</ul>\n<p>おまけの行</p>\n")
        out, rep = reader_clean.clean(raw, "試験サイト")
        self.assertNotIn("関連記事", out)
        self.assertNotIn("作り物の別の記事の題", out)
        self.assertNotIn("おまけの行", out)
        self.assertIn("記事1の3番目の段落", out)
        self.assertIn("元の記事：", out)

    def test_a_marker_early_in_the_page_is_left_alone(self):
        raw = HEAD + "<p>短い前置き。</p>\n<h2>プロフィール</h2>\n" + para(1, 6) + FOOT
        out, rep = reader_clean.clean(raw, "試験サイト")
        self.assertEqual(out, raw)
        self.assertEqual(rep["cut"], 0)

    def test_the_sites_lines_do_not_count_when_placing_a_marker(self):
        tail = "<h2>ランキング</h2>\n" + "".join("<p>%s%d</p>\n" % (ABOUT, k) for k in range(8))
        site = {ABOUT + str(k) for k in range(8)}
        out, _ = reader_clean.clean(HEAD + "<p>%s0</p>\n" % ABOUT * 0 + para(1, 2) + tail + FOOT, "試験サイト", site)
        self.assertNotIn("ランキング", out)
        self.assertIn("記事1の1番目の段落", out)

    def test_each_page_of_a_joined_article_is_cut_on_its_own(self):
        raw = HEAD + para(1) + "<p>関連記事</p>\n<p>一ページ目のおまけ</p>\n<hr/>\n" + para(2) + "<p>関連記事</p>\n<p>二ページ目のおまけ</p>\n" + FOOT
        out, _ = reader_clean.clean(raw, "試験サイト")
        self.assertNotIn("おまけ", out)
        self.assertIn("記事1の3番目", out)
        self.assertIn("記事2の3番目", out)
        self.assertEqual(out.count("<hr"), 2)

    def test_a_sources_own_rule_cuts_wherever_the_line_stands(self):
        raw = HEAD + "<p>本文の一行目。これは作り物です。</p>\n" + para(1, 2) + "<p>【Books&amp;Appsからのお知らせ】</p>\n" + para(9, 6) + FOOT
        out, _ = reader_clean.clean(raw, "Books&Apps")
        self.assertIn("本文の一行目", out)
        self.assertNotIn("記事9の", out)
        self.assertEqual(reader_clean.clean(raw, "試験サイト")[0], raw)

    def test_rows_without_words_go(self):
        raw = copy(1, "<table><tr><td></td></tr><tr><td></td></tr></table>\n")
        out, _ = reader_clean.clean(raw, "試験サイト")
        self.assertNotIn("<table", out)

    def test_tidying_twice_changes_nothing_more(self):
        raw = copy(1, "<p>%s</p>\n<h2>関連記事</h2>\n<p>題</p>\n" % ABOUT)
        once, _ = reader_clean.clean(raw, "試験サイト", {ABOUT})
        self.assertEqual(reader_clean.clean(once, "試験サイト", {ABOUT})[0], once)

    def test_odd_markup_and_near_empty_results_are_left_as_they_were(self):
        odd = "<p>閉じていない"
        self.assertEqual(reader_clean.clean(odd, "試験サイト")[0], odd)
        raw = HEAD + "<p>%s</p>\n" % ABOUT + FOOT
        self.assertEqual(reader_clean.clean(raw, "試験サイト", {ABOUT})[0], raw)


class Refresh(unittest.TestCase):
    def setUp(self):
        self.data = tempfile.mkdtemp()
        self.out, self.raw = os.path.join(self.data, "snapshots", "reader"), os.path.join(self.data, "reader-raw")
        os.makedirs(os.path.join(self.data, "snapshots", "articles"))

    def tearDown(self):
        shutil.rmtree(self.data, ignore_errors=True)

    def records(self, n, length="Short (~3 min)"):
        recs = [{"id": "rec%04d" % i, "jp": "作り物の記事%d" % i, "url": "https://example.test/a/%d" % i, "source": "試験サイト", "author": "名無し",
                 "added": "2026-12-1%dT11:00:00Z" % (i % 3), "length": length} for i in range(n)]
        with open(os.path.join(self.data, "snapshots", "articles", "2026-12.json"), "w", encoding="utf-8") as f:
            json.dump({"month": "2026-12", "records": recs}, f, ensure_ascii=False)

    def build(self, chars=1200):
        def b(item, fetch):
            i = int(item["url"].rsplit("/", 1)[1])
            return ({"title": item["title"], "source": item["source"], "author": item["author"], "images": {},
                     "xhtml": HEAD + para(i, 6) + "<p>%s</p>\n" % ABOUT + FOOT},
                    {"pages": [chars], "chars": chars, "pictures": 0, "partial": False, "problems": []})
        return b

    def doc(self, i, where=None):
        with open(os.path.join(where or self.out, "2026-12", "art-rec%04d.json" % i), encoding="utf-8") as f:
            return json.load(f)

    def test_raw_is_kept_and_the_copy_is_tidied(self):
        self.records(4)
        out = reader_build.run(self.data, self.out, "2026-12-13T12:00:00Z", build=self.build(), log=lambda *_: None, text=True, raw=self.raw)
        self.assertEqual(out["built"], 4)
        self.assertEqual(out["tidied"]["siteLines"], 4)
        self.assertIn(ABOUT, self.doc(1, self.raw)["html"])
        self.assertNotIn(ABOUT, self.doc(1)["html"])
        self.assertEqual(self.doc(1)["clean"], reader_clean.VERSION)
        idx = reader_build.load_index(self.out)
        self.assertEqual(reader_build.stale(idx), 0)
        self.assertTrue(all(a["clean"] == reader_clean.VERSION and a["file"] for a in idx["articles"]))

    def test_pictures_go_in_a_file_beside_the_copy_and_leave_with_it(self):
        self.records(3)

        def b(item, fetch):
            i = int(item["url"].rsplit("/", 1)[1])
            return ({"title": item["title"], "source": item["source"], "author": item["author"], "images": {"img/01.webp": b"made-up bytes %d" % i},
                     "xhtml": HEAD + para(i, 6) + '<figure><img src="img/01.webp" alt=""/><figcaption>記事%dの写真の説明です。</figcaption></figure>\n' % i + FOOT},
                    {"pages": [1200], "chars": 1200, "pictures": 1, "partial": False, "problems": []})
        reader_build.run(self.data, self.out, "2026-12-13T12:00:00Z", build=b, log=lambda *_: None, text=True, raw=self.raw)
        idx = reader_build.load_index(self.out)
        a = next(x for x in idx["articles"] if x["id"] == "art-rec0001")
        self.assertEqual((a["img"], a["pics"], a["x"]), ("2026-12/art-rec0001.img.json", 1, reader_build.EXTRACT))
        with open(os.path.join(self.out, a["img"]), encoding="utf-8") as f:
            import base64
            self.assertEqual(base64.b64decode(json.load(f)["images"]["img/01.webp"]), b"made-up bytes 1")
        self.assertIn('<img src="img/01.webp" alt=""', self.doc(1)["html"])
        self.assertEqual(reader_build.refresh(self.data, self.out, self.raw, idx)["rewritten"], 0)
        # fetched again without pictures: the file goes
        for x in idx["articles"]:
            x.pop("x")
        reader_build._write(os.path.join(self.out, "index.json"), idx)
        reader_build.run(self.data, self.out, "2026-12-14T12:00:00Z", build=self.build(), log=lambda *_: None, text=True, raw=self.raw)
        self.assertFalse(os.path.exists(os.path.join(self.out, "2026-12", "art-rec0001.img.json")))
        self.assertIsNone(next(x for x in reader_build.load_index(self.out)["articles"] if x["id"] == "art-rec0001")["img"])

    def test_copies_from_before_become_raw_and_a_second_pass_writes_nothing(self):
        self.records(4)
        reader_build.run(self.data, self.out, "2026-12-13T12:00:00Z", build=self.build(), log=lambda *_: None, text=True)     # the old way: raw in out
        idx = reader_build.load_index(self.out)
        self.assertEqual(reader_build.stale(idx), 4)
        out = reader_build.run(self.data, self.out, "2026-12-13T13:00:00Z", build=self.build(), log=lambda *_: None, text=True, raw=self.raw)
        self.assertEqual((out["built"], out["tidied"]["rewritten"], out["tidied"]["siteLines"]), (0, 4, 4))
        self.assertIn(ABOUT, self.doc(2, self.raw)["html"])
        self.assertNotIn(ABOUT, self.doc(2)["html"])
        idx = reader_build.load_index(self.out)
        self.assertEqual(reader_build.refresh(self.data, self.out, self.raw, idx)["rewritten"], 0)

    def test_copies_extracted_the_old_way_are_fetched_again_and_a_failed_fetch_keeps_the_old_copy(self):
        self.records(4)
        reader_build.run(self.data, self.out, "2026-12-13T12:00:00Z", build=self.build(), log=lambda *_: None, text=True, raw=self.raw)
        idx = reader_build.load_index(self.out)
        for a in idx["articles"]:
            a.pop("x")                                              # as if made before the extractor changed
        reader_build._write(os.path.join(self.out, "index.json"), idx)
        self.assertEqual(len(reader_build.redo(idx)), 4)

        def better(item, fetch):
            i = int(item["url"].rsplit("/", 1)[1])
            if i == 3:
                return None, {"pages": [], "partial": False, "problems": ["first page: 403"]}
            return ({"title": item["title"], "source": item["source"], "author": item["author"], "images": {},
                     "xhtml": HEAD + para(i, 6) + "<figure><figcaption>記事%dの写真の説明がこんどは入っています。</figcaption></figure>\n" % i + FOOT},
                    {"pages": [1300], "chars": 1300, "pictures": 0, "partial": False, "problems": []})
        one = reader_build.run(self.data, self.out, "2026-12-14T12:00:00Z", build=better, log=lambda *_: None, text=True, raw=self.raw, batch=3)["again"]
        two = reader_build.run(self.data, self.out, "2026-12-14T13:00:00Z", build=better, log=lambda *_: None, text=True, raw=self.raw, batch=3)["again"]
        self.assertEqual((one["better"] + one["kept"], one["left"], two["better"] + two["kept"], two["left"]), (3, 1, 1, 0))
        self.assertEqual((one["better"] + two["better"], one["kept"] + two["kept"]), (3, 1))
        idx = reader_build.load_index(self.out)
        self.assertEqual(reader_build.redo(idx), [])
        self.assertIn("こんどは入っています", self.doc(1)["html"])
        self.assertNotIn("こんどは入っています", self.doc(3)["html"])      # the one that could not be fetched keeps its copy
        self.assertTrue(all(a["file"] for a in idx["articles"]))

    def test_a_copy_far_shorter_than_its_label_becomes_a_link(self):
        self.records(3, "Long (15 min+)")
        out = reader_build.run(self.data, self.out, "2026-12-13T12:00:00Z", build=self.build(chars=900), log=lambda *_: None, text=True, raw=self.raw)
        self.assertEqual(out["tidied"]["thin"], 3)
        idx = reader_build.load_index(self.out)
        self.assertTrue(all(a["file"] is None and a["why"] == "shorter than its length label" for a in idx["articles"]))
        self.assertFalse(os.path.exists(os.path.join(self.out, "2026-12", "art-rec0001.json")))
        self.assertTrue(os.path.exists(os.path.join(self.raw, "2026-12", "art-rec0001.json")))
        self.assertEqual(reader_build.plan(self.data, idx, "2026-12-13", 14), [])      # and it is not fetched again


if __name__ == "__main__":
    unittest.main()
