"""Run from the jphub folder:  py -3.9 -m unittest discover -s jobs/tests -v

The page tests use made-up pages and need the job's packages (requests, lxml, trafilatura, Pillow);
without them they are skipped and the rest still run.
"""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import reader_build  # noqa: E402

try:
    from lib import reader_page
    from PIL import Image
except ImportError:
    reader_page = None

NOW = "2026-12-11T12:00:00Z"
PARA = "これは試験のための作り物の文章で、どの記事の本文でもありません。" * 6


def rec(i, added, url=None, **more):
    r = {"id": "rec%04d" % i, "jp": "作り物の記事%d" % i, "url": url or "https://example.test/a/%d" % i, "source": "試験サイト",
         "author": "名無し", "added": added}
    r.update(more)
    return r


class Base(unittest.TestCase):
    def setUp(self):
        self.data, self.out = tempfile.mkdtemp(), tempfile.mkdtemp()
        os.makedirs(os.path.join(self.data, "snapshots", "articles"))

    def tearDown(self):
        shutil.rmtree(self.data, ignore_errors=True)
        shutil.rmtree(self.out, ignore_errors=True)

    def month(self, name, records):
        with open(os.path.join(self.data, "snapshots", "articles", name + ".json"), "w", encoding="utf-8") as f:
            json.dump({"month": name, "at": NOW, "records": records}, f, ensure_ascii=False)

    def index(self):
        return reader_build.load_index(self.out)

    def copy(self, rel):
        with open(os.path.join(self.out, rel), "rb") as f:
            return f.read()

    def run_job(self, build, **kw):
        return reader_build.run(self.data, self.out, kw.pop("now", NOW), build=build, log=lambda *_: None, **kw)


def good(item, fetch):
    return ({"title": item["title"], "source": item["source"], "author": item["author"],
             "xhtml": "<h1>%s</h1>\n<p>%s</p>\n" % (item["title"], PARA), "images": {}},
            {"pages": [1200], "chars": 1200, "pictures": 0, "partial": False, "problems": []})


def refused(item, fetch):
    return None, {"pages": [], "pictures": 0, "partial": False, "problems": ["first page: 403"]}


class Planning(Base):
    def test_takes_recent_records_newest_first_and_leaves_old_ones(self):
        self.month("2026-12", [rec(1, "2026-12-11T11:00:00Z"), rec(2, "2026-12-01T11:00:00Z")])
        self.month("2026-11", [rec(3, "2026-11-28T11:00:00Z"), rec(4, "2026-11-20T11:00:00Z")])
        todo = reader_build.plan(self.data, self.index(), "2026-12-11", 14)
        self.assertEqual([r["id"] for r in todo], ["rec0001", "rec0002", "rec0003"])

    def test_one_article_listed_twice_is_built_once(self):
        self.month("2026-12", [rec(1, "2026-12-09T11:00:00Z", url="https://www.example.test/a/9/?utm_source=x"),
                               rec(2, "2026-12-08T11:00:00Z", url="https://example.test/a/9")])
        self.assertEqual(len(reader_build.plan(self.data, self.index(), "2026-12-11", 14)), 1)
        self.run_job(good)
        self.assertEqual(len(self.index()["articles"]), 1)
        self.assertEqual(reader_build.plan(self.data, self.index(), "2026-12-11", 14), [])

    def test_ids_are_safe_file_names(self):
        self.assertEqual(reader_build.article_id({"id": "2c1d9e45-6ca4/8198", "url": "https://x.test/"}), "art-2c1d9e456ca48198")
        self.assertRegex(reader_build.article_id({"url": "https://x.test/a"}), r"^art-[0-9a-f]{16}$")


class Building(Base):
    def test_builds_a_copy_and_lists_it(self):
        self.month("2026-12", [rec(1, "2026-12-11T11:00:00Z"), rec(2, "2026-12-10T11:00:00Z")])
        out = self.run_job(good)
        self.assertEqual((out["built"], out["left"]), (2, 0))
        idx = self.index()
        self.assertEqual([a["id"] for a in idx["articles"]], ["art-rec0001", "art-rec0002"])
        first = idx["articles"][0]
        self.assertEqual(first["file"], "2026-12/art-rec0001.epub")
        self.assertEqual((first["date"], first["title"], first["chars"]), ("2026-12-11", "作り物の記事1", 1200))
        with zipfile.ZipFile(os.path.join(self.out, first["file"])) as z:
            self.assertEqual(z.namelist()[0], "mimetype")
            self.assertIn("作り物の記事1", z.read("OEBPS/content.opf").decode("utf-8"))
            self.assertIn(PARA, z.read("OEBPS/a1.xhtml").decode("utf-8"))
        # the list itself carries no article text
        with open(os.path.join(self.out, "index.json"), encoding="utf-8") as f:
            self.assertNotIn(PARA[:20], f.read())

    def test_text_copy_is_a_small_json_file_with_the_article_in_it(self):
        self.month("2026-12", [rec(1, "2026-12-11T11:00:00Z")])
        out = self.run_job(good, text=True)
        self.assertEqual(out["built"], 1)
        first = self.index()["articles"][0]
        self.assertEqual(first["file"], "2026-12/art-rec0001.json")
        doc = json.loads(self.copy(first["file"]).decode("utf-8"))
        self.assertEqual((doc["v"], doc["id"], doc["rec"], doc["url"]), (1, "art-rec0001", "rec0001", "https://example.test/a/1"))
        self.assertEqual((doc["title"], doc["source"], doc["date"], doc["partial"], doc["chars"]), ("作り物の記事1", "試験サイト", "2026-12-11", False, 1200))
        self.assertIn(PARA, doc["html"])
        before = self.copy(first["file"])
        self.assertEqual(self.run_job(good, text=True), {"built": 0, "linkOnly": 0, "waiting": 0, "left": 0})
        self.assertEqual(self.copy(first["file"]), before)
        with open(os.path.join(self.out, "index.json"), encoding="utf-8") as f:
            self.assertNotIn(PARA[:20], f.read())

    def test_second_run_builds_nothing_and_keeps_everything(self):
        self.month("2026-12", [rec(1, "2026-12-11T11:00:00Z")])
        self.run_job(good)
        before = self.copy("2026-12/art-rec0001.epub")
        out = self.run_job(lambda *a: self.fail("nothing should be fetched again"))
        self.assertEqual(out["built"], 0)
        self.assertEqual(self.copy("2026-12/art-rec0001.epub"), before)

    def test_old_copies_stay_when_the_article_leaves_the_window(self):
        self.month("2026-11", [rec(1, "2026-11-28T11:00:00Z")])
        self.run_job(good)
        self.month("2026-12", [rec(2, "2026-12-30T11:00:00Z")])
        self.run_job(good, now="2026-12-30T12:00:00Z")
        self.assertEqual([a["id"] for a in self.index()["articles"]], ["art-rec0002", "art-rec0001"])
        self.assertTrue(os.path.exists(os.path.join(self.out, "2026-11", "art-rec0001.epub")))

    def test_batch_limit(self):
        self.month("2026-12", [rec(i, "2026-12-%02dT11:00:00Z" % (11 - i)) for i in range(5)])
        out = self.run_job(good, batch=2)
        self.assertEqual((out["built"], out["left"]), (2, 3))
        self.assertEqual(len(reader_build.plan(self.data, self.index(), "2026-12-11", 14)), 3)

    def test_a_refused_article_is_tried_three_times_then_listed_as_a_link(self):
        self.month("2026-12", [rec(1, "2026-12-11T11:00:00Z")])
        for n in (1, 2):
            out = self.run_job(refused)
            self.assertEqual(out["waiting"], 1)
            self.assertEqual(self.index()["articles"], [])
            self.assertEqual(self.index()["trying"]["rec0001"]["n"], n)
        out = self.run_job(refused)
        self.assertEqual(out["linkOnly"], 1)
        entry = self.index()["articles"][0]
        self.assertIsNone(entry["file"])
        self.assertEqual((entry["why"], entry["url"]), ("first page: 403", "https://example.test/a/1"))
        self.assertEqual(self.index()["trying"], {})
        self.assertEqual(reader_build.plan(self.data, self.index(), "2026-12-11", 14), [])

    def test_a_copy_that_arrives_on_a_later_try_clears_the_count(self):
        self.month("2026-12", [rec(1, "2026-12-11T11:00:00Z")])
        self.run_job(refused)
        self.run_job(good)
        self.assertEqual(self.index()["trying"], {})
        self.assertEqual(self.index()["articles"][0]["file"], "2026-12/art-rec0001.epub")

    def test_a_login_wall_with_only_a_teaser_is_a_link(self):
        def teaser(item, fetch):
            art, rep = good(item, fetch)
            rep.update({"partial": True, "chars": 200, "pages": [200]})
            return art, rep
        self.month("2026-12", [rec(1, "2026-12-11T11:00:00Z")])
        for _ in range(3):
            self.run_job(teaser)
        self.assertEqual(self.index()["articles"][0]["why"], "members only")

    def test_one_broken_page_does_not_stop_the_batch(self):
        def flaky(item, fetch):
            if item["url"].endswith("/1"):
                raise ValueError("odd page")
            return good(item, fetch)
        self.month("2026-12", [rec(1, "2026-12-11T11:00:00Z"), rec(2, "2026-12-10T11:00:00Z")])
        out = self.run_job(flaky)
        self.assertEqual((out["built"], out["waiting"]), (1, 1))


def page(body, title="作り物の記事"):
    return ("<html><head><meta charset='utf-8'><title>%s</title></head><body><header><a href='/'>試験サイト</a></header>"
            "<article><h1>%s</h1>%s</article><footer>© 試験</footer></body></html>" % (title, title, body)).encode("utf-8")


def paras(tag, n=4):
    return "".join("<p>%s%sの段落です。%s</p>" % (tag, i, PARA) for i in range(n))


@unittest.skipUnless(reader_page, "needs requests, lxml, trafilatura and Pillow")
class Pages(unittest.TestCase):
    def site(self, pages):
        def fetch(url, referer=None, binary=False):
            self.asked.append(url)
            data = pages.get(url)
            return (200, data) if data else (404, None)
        self.asked = []
        return fetch

    def build(self, pages, url="https://example.test/a/1", **kw):
        return reader_page.build({"url": url, "title": "作り物の記事", "source": "試験サイト", "author": ""}, self.site(pages), **kw)

    def test_text_only_copy_fetches_no_picture_and_keeps_the_caption(self):
        body = paras("前", 2) + "<figure><img src='/img/big.jpg'><figcaption>作り物の写真の説明</figcaption></figure>" + paras("後", 2)
        art, rep = self.build({"https://example.test/a/1": page(body), "https://example.test/img/big.jpg": b"not asked for"}, pictures=False)
        self.assertEqual(self.asked, ["https://example.test/a/1"])
        self.assertEqual((rep["pictures"], art["images"]), (0, {}))
        self.assertNotIn("<img", art["xhtml"])
        self.assertIn("<figure><figcaption>作り物の写真の説明</figcaption></figure>", art["xhtml"])
        self.assertIn("後1の段落です", art["xhtml"])

    def test_single_page(self):
        art, rep = self.build({"https://example.test/a/1": page(paras("一"))})
        self.assertEqual(len(rep["pages"]), 1)
        self.assertFalse(rep["partial"])
        self.assertIn("一0の段落です", art["xhtml"])
        self.assertEqual(art["xhtml"].count("<h1>"), 1)
        self.assertIn("元の記事： https://example.test/a/1", art["xhtml"])

    def test_split_article_is_joined_in_order(self):
        nav = "<p><a href='/a/1'>1</a> <a href='/a/1/2'>2</a> <a href='/a/1/3'>3</a> <a href='/a/7'>別の記事</a></p>"
        art, rep = self.build({"https://example.test/a/1": page(paras("一") + nav),
                               "https://example.test/a/1/2": page(paras("二") + nav),
                               "https://example.test/a/1/3": page(paras("三") + nav)})
        self.assertEqual(len(rep["pages"]), 3)
        x = art["xhtml"]
        self.assertLess(x.index("一0の段落"), x.index("二0の段落"))
        self.assertLess(x.index("二0の段落"), x.index("三0の段落"))
        self.assertNotIn("https://example.test/a/7", self.asked)
        self.assertIn("3ページを結合", x)

    def test_read_the_rest_view_is_followed(self):
        art, rep = self.build({"https://example.test/a/1": page(paras("冒頭", 1) + "<p><a href='/a/1?all=1'>続きを読む</a></p>"),
                               "https://example.test/a/1?all=1": page(paras("全文"))})
        self.assertIn("全文3の段落です", art["xhtml"])

    def test_login_wall_keeps_the_free_part_and_says_so(self):
        art, rep = self.build({"https://example.test/a/1": page(paras("無料") + "<p>ここから先は会員限定です。</p>" + paras("有料"))})
        self.assertTrue(rep["partial"])
        self.assertIn("無料0の段落です", art["xhtml"])
        self.assertNotIn("有料0の段落です", art["xhtml"])
        self.assertIn("ここから先は元のサイトで読めます", art["xhtml"])

    def test_refusal_is_reported_and_nothing_is_built(self):
        art, rep = self.build({})
        self.assertIsNone(art)
        self.assertEqual(rep["problems"], ["first page: 404"])

    def test_pictures_are_kept_with_their_captions_and_icons_dropped(self):
        def jpeg(w, h):
            buf = io.BytesIO()
            Image.new("RGB", (w, h), (120, 140, 160)).save(buf, "JPEG")
            return buf.getvalue()
        body = (paras("前", 2) + "<figure><img src='/img/big.jpg'><figcaption>作り物の写真の説明</figcaption></figure>"
                + paras("中", 2) + "<p><img src='/img/icon.jpg'></p>" + paras("後", 2))
        art, rep = self.build({"https://example.test/a/1": page(body),
                               "https://example.test/img/big.jpg": jpeg(2000, 1200), "https://example.test/img/icon.jpg": jpeg(32, 32)})
        self.assertEqual(rep["pictures"], 1)
        self.assertIn("<figcaption>作り物の写真の説明</figcaption>", art["xhtml"])
        im = Image.open(io.BytesIO(art["images"]["img/01.jpg"]))
        self.assertEqual(im.width, reader_page.IMG_WIDTH)

    def test_text_copy_with_pictures_keeps_them_small_with_their_captions(self):
        def jpeg(w, h):
            buf = io.BytesIO()
            Image.new("RGB", (w, h), (120, 140, 160)).save(buf, "JPEG")
            return buf.getvalue()
        lazy = "<figure><img src='/img/loading.png' data-src='/img/big.jpg' class='lazy'><figcaption>作り物の写真の説明</figcaption></figure>"
        body = paras("前", 2) + lazy + paras("中", 2) + "<figure><img src='/img/gone.jpg'><figcaption>届かない写真の説明</figcaption></figure>" + paras("後", 2)
        art, rep = self.build({"https://example.test/a/1": page(body), "https://example.test/img/big.jpg": jpeg(2000, 1200),
                               "https://example.test/img/loading.png": jpeg(32, 32)}, text=True)
        self.assertEqual(list(art["images"]), ["img/01.webp"])
        self.assertIn('<figure><img src="img/01.webp" alt=""/><figcaption>作り物の写真の説明</figcaption></figure>', art["xhtml"])
        self.assertIn("<figure><figcaption>届かない写真の説明</figcaption></figure>", art["xhtml"])      # the caption stays when its picture does not come
        self.assertNotIn("⟦", art["xhtml"])
        im = Image.open(io.BytesIO(art["images"]["img/01.webp"]))
        self.assertEqual((im.format, im.width), ("WEBP", reader_page.SMALL_WIDTH))
        self.assertLess(len(art["images"]["img/01.webp"]), 20000)
        self.assertNotIn("https://example.test/img/loading.png", self.asked)                         # the real address is used, not the placeholder

    def test_page_numbers(self):
        first = "https://example.test/archives/215679"
        self.assertEqual(reader_page.page_number("https://example.test/archives/215679/2", first), 2)
        self.assertEqual(reader_page.page_number("https://example.test/archives/215679?page=3", first), 3)
        self.assertIsNone(reader_page.page_number("https://example.test/archives/215680", first))
        self.assertIsNone(reader_page.page_number("https://other.test/archives/215679/2", first))
        self.assertEqual(reader_page.page_number("https://example.test/kiji/x_2.html", "https://example.test/kiji/x.html"), 2)


if __name__ == "__main__":
    unittest.main()
