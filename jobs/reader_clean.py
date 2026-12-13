"""Tidy a reading copy: take out the site's own text that came along with the article.

The reader job saves what the extractor found (the "raw" copy) and this turns it into the copy that is read.
Three things are removed, and nothing is ever added or reworded:

  1. Site text. A line or paragraph that also stands, word for word, in several other articles of the same
     source is the site's (a menu, an announcement, an "about us", a series blurb), not the article's.
     How many articles it takes depends on its length, so a short line of ordinary prose that happens to
     repeat ("ありがとうございました。") is left alone.
  2. What follows an end-of-article marker (関連記事, ランキング, 著者プロフィール ...), to the end of that page of
     the article, when the marker stands in the second half of the page (measured without the site text).
  3. A few sources have a rule of their own (RULES below).
  4. Table rows with no words in them (rows of pictures or logos).

The title line and the source line that the job puts at the top, and its closing line with the address of the
original, are never touched. If a copy cannot be read as the simple markup the job writes, or tidying would
leave next to nothing, it is left exactly as it was.

Standard library only. Raw copies are kept, so better rules can be applied to every copy later.
"""
import math
import re
import xml.etree.ElementTree as ET

VERSION = 1                 # raise when the rules change: every copy is then made again from its raw copy
UNITS = {"p", "li", "h2", "h3", "h4", "h5", "h6", "figcaption", "pre", "tr"}
KEEP_AT_LEAST = 50          # characters of article that must remain, or the copy is left as it was
EDGE = " \t\r\n　・■□▼▲▽△◆◇●○★☆【】[]［］<>＜＞〈〉《》「」『』:：-–—―|｜"
# A short line that is one of these ends the article on that page.
MARKERS = {"関連記事", "関連リンク", "関連コンテンツ", "関連する記事", "あわせて読みたい", "合わせて読みたい", "こちらもおすすめ", "おすすめ記事",
           "おすすめの記事", "人気記事", "人気の記事", "人気ランキング", "ランキング", "新着記事", "最新記事", "この記事をシェアする", "この記事をシェア",
           "シェアする", "著者プロフィール", "筆者プロフィール", "執筆者プロフィール", "プロフィール", "MAIL MAGAZINE", "メールマガジン",
           "バックナンバーいちらんへ", "コメントを書く", "コメント一覧"}
MARKER_STARTS = ("この記事を書いた", "この記事を読んだ人", "記事への反応")
# source -> lines that end the article wherever they stand (not only in the second half of a page)
RULES = {
    "はてな匿名ダイアリー": ("記事への反応",),                    # replies, then the site's list of popular entries
    "Books&Apps": ("Books&Appsからのお知らせ",),                  # announcements, then the writer's profile
}

_ws = re.compile(r"\s+")
_jp = re.compile(r"[぀-ヿ一-鿿]")


def norm(text):
    return _ws.sub(" ", text or "").strip()


def _text(el):
    return norm("".join(el.itertext()))


def parse(xhtml):
    """The copy as a tree under one root, or None when it is not the simple markup the job writes."""
    try:
        return ET.fromstring("<r>" + xhtml + "</r>")
    except ET.ParseError:
        return None


def _units(el):
    """The lines and paragraphs inside el, in reading order (el itself when it is one)."""
    if el.tag in UNITS and not any(c.tag in ("ul", "ol") for c in el):
        return [el]
    out = []
    if el.tag in UNITS:         # a list item that holds a list: its own words count through its inner items
        for c in el:
            out += _units(c)
        return out or [el]
    for c in el:
        out += _units(c)
    return out


def _layout(root):
    """(head, pages, foot): the job's own top lines, the article's pages (lists of top-level elements), its own closing lines."""
    kids = list(root)
    head = []
    if kids and kids[0].tag == "h1":
        head.append(kids.pop(0))
        if kids and kids[0].tag == "p" and len(kids[0]) == 1 and kids[0][0].tag == "small" and not norm(kids[0].text):
            head.append(kids.pop(0))
    foot = []
    for i in range(len(kids) - 1, -1, -1):
        if kids[i].tag == "hr":
            tail = " ".join(_text(k) for k in kids[i + 1:])
            if "元の記事：" in tail or "ここから先は元のサイトで読めます" in tail:
                foot, kids = kids[i:], kids[:i]
            break
    pages, cur = [], []
    for k in kids:
        if k.tag == "hr":
            pages.append(cur)
            cur = []
        else:
            cur.append(k)
    pages.append(cur)
    return head, pages, foot


def unit_texts(xhtml):
    """Every line and paragraph of the article itself (not the job's own lines), for counting what repeats."""
    root = parse(xhtml)
    if root is None:
        return set()
    _, pages, _ = _layout(root)
    return {t for page in pages for top in page for u in _units(top) for t in [_text(u)] if t}


def site_text(texts_per_article):
    """From the lines of every raw copy of one source (a list of sets), the ones that are the site's."""
    n = len(texts_per_article)
    counts = {}
    for texts in texts_per_article:
        for t in texts:
            counts[t] = counts.get(t, 0) + 1
    out = set()
    for t, c in counts.items():
        size = len(t)
        need = max(3, math.ceil(0.04 * n)) if size >= 20 else max(4, math.ceil(0.15 * n)) if size >= 8 else max(4, math.ceil(0.6 * n))
        if c >= need:
            out.add(t)
    return out


def _is_marker(text, source):
    if len(text) > 30:
        return None
    core = text.strip(EDGE)
    for start in RULES.get(source, ()):
        if core.startswith(start):
            return "always"
    if core in MARKERS or core.startswith(MARKER_STARTS):
        return "late"
    return None


def clean(xhtml, source="", site=frozenset()):
    """Returns (xhtml, report). report: {"site": lines taken out, "cut": lines after a marker, "kept": characters left}."""
    rep = {"site": 0, "cut": 0}
    root = parse(xhtml)
    if root is None:
        return xhtml, dict(rep, kept=len(_jp.findall(xhtml)), skipped="markup")
    head, pages, foot = _layout(root)
    parent = {c: p for p in root.iter() for c in p}
    gone = set()
    for page in pages:
        units = [(top, u, _text(u)) for top in page for u in _units(top)]
        # where a marker stands is measured in the article's own words: the site's lines do not count
        total = sum(len(t) for _, _, t in units if t not in site) or 1
        seen, cut_from = 0, None
        for top, u, t in units:
            kind = _is_marker(t, source)
            if kind == "always" or (kind == "late" and seen >= 0.5 * total):
                cut_from = top
                break
            if t not in site:
                seen += len(t)
        if cut_from is not None:
            at = page.index(cut_from)
            for top in page[at:]:
                rep["cut"] += len(_units(top))
                gone.add(top)
        for top, u, t in units:
            if top in gone or u in gone:
                continue
            if t in site:
                rep["site"] += 1
                gone.add(u)
            elif u.tag == "tr" and not t:
                gone.add(u)

    def drop(el):
        p = parent.get(el)
        if p is None or el not in list(p):
            return False
        if el.tail and el.tail.strip():         # words that stood after it stay
            kids = list(p)
            i = kids.index(el)
            if i:
                kids[i - 1].tail = (kids[i - 1].tail or "") + el.tail
            else:
                p.text = (p.text or "") + el.tail
        p.remove(el)
        return True

    changed = False
    for el in [e for e in root.iter() if e in gone]:        # in reading order, so the result is the same every time
        changed = drop(el) or changed
    again = True                                # a list, quote, figure or table left with nothing in it goes too
    while again:
        again = False
        for el in list(root.iter()):
            if el.tag in ("ul", "ol", "blockquote", "figure", "table", "tbody", "thead", "li") and not len(el) and not norm(el.text):
                if drop(el):
                    again = changed = True
    if not changed:
        return xhtml, dict(rep, kept=len(_jp.findall("".join(_text(t) for p in pages for t in p))))
    # a page that was only site text leaves two dividers side by side: keep one
    kids = list(root)
    for a, b in zip(kids, kids[1:]):
        if a.tag == "hr" and b.tag == "hr" and b in list(root):
            root.remove(b)
    body = "".join(norm("".join(k.itertext())) for k in root if k not in head and k not in foot and k.tag != "hr")
    kept = len(_jp.findall(body))
    if kept < KEEP_AT_LEAST:
        return xhtml, {"site": 0, "cut": 0, "kept": len(_jp.findall(xhtml)), "skipped": "too little left"}
    out = (root.text or "") + "".join(ET.tostring(k, encoding="unicode", short_empty_elements=True) for k in root)
    return out, dict(rep, kept=kept)
