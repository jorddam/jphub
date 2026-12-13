"""One article, fetched and made ready to read in Gyokan: pages joined, pictures shrunk, the body
reduced to the few tags Gyokan keeps.

This is the only job code that needs packages beyond the standard library
(requests, lxml, trafilatura, Pillow), so it is imported only when there is something to build.

Rules it keeps:
  - one polite request at a time, with a pause between them
  - a page that answers with a bot check or a refusal is recorded as such and left alone
  - an article that stops at a login or membership wall is kept as far as it goes and marked partial
"""
import io
import re
import time
from html import escape
from urllib.parse import parse_qs, urljoin, urlsplit

import requests
import trafilatura
from lxml import etree, html as lhtml

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0.0.0 Safari/537.36")
PAUSE = 1.2                 # seconds between requests for pages
PAUSE_PICTURE = 0.3         # and for pictures, which come from the site's file servers
MAX_PAGES = 12
MAX_IMAGES = 70             # per article
IMG_WIDTH = 1000
MIN_IMG_SIDE = 140          # smaller than this is an icon or a spacer
READ_REST = re.compile(r"^(つづきを読む|続きを読む|全文を読む|記事全文を読む|このままWebで読む)")
GATE = re.compile(r"ここから先は会員限定|会員登録して続きを読む|続きを読むには|有料会員(登録|限定)|この記事は会員限定|"
                  r"ログインして続きを|この続きは(有料|会員)|残り\s*[0-9,]+\s*文字")
BLOCKED = re.compile(r"Just a moment\.\.\.|Attention Required|Access Denied|captcha", re.I)
JP = re.compile(r"[぀-ヿ一-鿿]")
CAPTION = "⁣"          # marks alt text that is a real caption, not a site's filler alt
CAPTION_LINE = "⟦写真の説明⟧"   # text-only copies: marks a paragraph that is a picture's caption
PLACE = "⟦写真:%d⟧"            # text copies with pictures: stands where a captioned picture was; the number is its place in the page's list
PLACE_RE = re.compile(r"^⟦写真:(\d+)⟧")
PLACE_ANY = re.compile(r"⟦写真:\d+⟧")
SMALL_WIDTH = 720           # pictures in a text copy: narrow, WebP, low quality (a photo comes to roughly 20-40 KB)
SMALL_QUALITY = 45
SMALL_BUDGET = 4 * 1024 * 1024      # and no more than this for one article


class Web:
    """The real fetcher. fetch(url, referer=None, binary=False) -> (status, bytes or None)."""

    def __init__(self, pause=PAUSE):
        self.pause, self.last = pause, 0.0
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": UA, "Accept-Language": "ja,en;q=0.7",
                                     "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"})

    def fetch(self, url, referer=None, binary=False):
        wait = (min(self.pause, PAUSE_PICTURE) if binary else self.pause) - (time.time() - self.last)
        if wait > 0:
            time.sleep(wait)
        try:
            r = self.session.get(url, timeout=30, headers={"Referer": referer} if referer else None)
        except requests.RequestException as e:
            self.last = time.time()
            return "error: " + type(e).__name__, None
        self.last = time.time()
        if r.status_code != 200:
            return r.status_code, None
        if not binary and BLOCKED.search(r.text[:3000] if r.encoding else ""):
            return "bot check", None
        return 200, r.content


# ---------- finding the rest of an article ----------
def stem(path):
    return re.sub(r"(index\.html?|\.html?|/)$", "", path)


def page_number(link, first):
    """Which page of the article at `first` this link points to, or None."""
    u, f = urlsplit(link), urlsplit(first)
    if u.netloc != f.netloc:
        return None
    fstem = stem(f.path)
    fq = parse_qs(f.query)
    if stem(u.path) == fstem:
        q = parse_qs(u.query)
        for key in ("page", "pg", "paged", "pn", "p"):
            if key in q and key not in fq and q[key][0].isdigit() and 1 < int(q[key][0]) <= 40:
                # everything else in the query must match the first page (?all=1&page=2 follows ?all=1)
                rest = {k: v for k, v in q.items() if k != key}
                if rest == fq:
                    return int(q[key][0])
    m = re.fullmatch(re.escape(fstem) + r"(?:/page/|/|_|-)(\d{1,2})(?:\.html?|/)?", u.path)
    if m and not u.query and 1 < int(m.group(1)) <= 40:
        return int(m.group(1))
    return None


def links(doc, base):
    out = []
    for a in doc.iter("a"):
        href = a.get("href")
        if href and not href.startswith(("javascript:", "#", "mailto:")):
            out.append((urljoin(base, href).split("#")[0], "".join(a.itertext()).strip()))
    return out


def read_rest_link(doc, url):
    """A 'read the rest' link to a fuller view of this same article (?all=1, ?detail=true…)."""
    f = urlsplit(url)
    for href, text in links(doc, url):
        u = urlsplit(href)
        if READ_REST.match(text) and u.netloc == f.netloc and stem(u.path) == stem(f.path) \
                and u.query and u.query != f.query and "page=" not in u.query:
            return href
    return None


# ---------- one page: the article body as simple XML ----------
def picture_address(img):
    """Where the picture really is: sites that load pictures late keep it in another attribute."""
    for attr in ("data-src", "data-lazy-src", "data-original", "src"):
        v = (img.get(attr) or "").strip()
        if v and not v.startswith("data:"):
            return v
    return ""


def with_captions(doc, as_text=False, figures=None):
    """A figure's caption is part of the article (on photo-led sites it carries the commentary), but the
    extractor drops it. Move it into the picture's alt text, which the extractor keeps.

    as_text (text-only copies): make the caption a paragraph of its own after the figure instead. The alt text
    only survives when the extractor's own reading of the page is used; when it falls back to another method
    for a page (it does when that finds more text), pictures and their alt text are gone, and with them every
    caption of that page. A paragraph is kept either way.

    figures (a list, with as_text): the copy keeps pictures too. The paragraph then also stands for the picture:
    it starts with a numbered mark, and the picture's address is added to the list under that number."""
    for fig in list(doc.iter("figure")):
        cap, img = fig.find(".//figcaption"), fig.find(".//img")
        if cap is None or img is None:
            continue
        text = " ".join(cap.text_content().split())
        cap.drop_tree()
        if not text:
            continue
        if as_text:
            p = lhtml.Element("p")
            if figures is not None and picture_address(img):
                p.text = PLACE % len(figures) + text
                figures.append(picture_address(img))
                img.drop_tree()             # it is in the list now: not a second time through the extractor
            else:
                p.text = CAPTION_LINE + text
            p.tail, fig.tail = fig.tail, None
            fig.addnext(p)
        else:
            img.set("alt", CAPTION + text)
    return lhtml.tostring(doc, encoding="unicode")


def extract(raw, url):
    """trafilatura's XML for the main text of the page, or None."""
    xml = trafilatura.extract(raw, url=url, output_format="xml", include_images=True, include_links=False,
                              include_comments=False, include_tables=True, with_metadata=True,
                              favor_recall=True, deduplicate=False)
    if not xml:
        return None
    try:
        return etree.fromstring(xml.encode("utf-8"))
    except etree.XMLSyntaxError:
        return None


def jp_chars(text):
    return len(JP.findall(text or ""))


def diagnose(raw, url):
    """Counts that say why a page gave no text (never the text itself)."""
    out = {"bytes": len(raw)}
    try:
        raw.decode("utf-8")
        out["utf8"] = True
    except UnicodeDecodeError:
        out["utf8"] = False
    m = re.search(rb"charset=[\"']?([\w-]+)", raw[:20000], re.I)
    out["charset"] = m.group(1).decode("ascii", "ignore") if m else None
    try:
        doc = lhtml.fromstring(raw)
        out["p"] = len(doc.findall(".//p"))
        out["jp_all"] = jp_chars(doc.text_content())
        out["article_tags"] = len(doc.findall(".//article"))
        out["figures"] = len(doc.findall(".//figure"))
        plain = trafilatura.extract(raw, url=url, favor_recall=True) or ""
        out["jp_plain"] = jp_chars(plain)
        capt = trafilatura.extract(with_captions(lhtml.fromstring(raw)), url=url, favor_recall=True) or ""
        out["jp_after_captions"] = jp_chars(capt)
        xml = trafilatura.extract(raw, url=url, output_format="xml", include_images=True, with_metadata=True,
                                  favor_recall=True, deduplicate=False) or ""
        out["jp_xml"] = jp_chars(xml)
    except Exception as e:
        out["error"] = type(e).__name__
    return out


class Pictures:
    """Downloads the pictures of one article, shrinks them, and names them for the book."""

    def __init__(self, fetch, small=False):
        self.fetch, self.files, self.seen, self.skipped = fetch, {}, {}, 0
        self.small, self.bytes, self.figures = small, 0, []

    def add(self, src, page_url):
        if not src or src.startswith("data:"):
            return None
        src = urljoin(page_url, src)
        if src in self.seen:
            return self.seen[src]
        name = None
        if len(self.files) < MAX_IMAGES and not (self.small and self.bytes >= SMALL_BUDGET):
            _, data = self.fetch(src, referer=page_url, binary=True)
            if data:
                try:
                    from PIL import Image      # only a copy with pictures needs Pillow
                    im = Image.open(io.BytesIO(data))
                    im.load()
                    if min(im.size) >= MIN_IMG_SIDE:
                        if im.mode not in ("RGB", "L"):
                            bg = Image.new("RGB", im.size, (255, 255, 255))
                            im = im.convert("RGBA")
                            bg.paste(im, mask=im.split()[3])
                            im = bg
                        width = SMALL_WIDTH if self.small else IMG_WIDTH
                        if im.width > width:
                            im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
                        buf = io.BytesIO()
                        if self.small:
                            im.convert("RGB").save(buf, "WEBP", quality=SMALL_QUALITY, method=4)
                            name = "img/%02d.webp" % (len(self.files) + 1)
                        else:
                            im.convert("RGB").save(buf, "JPEG", quality=72)
                            name = "img/%02d.jpg" % (len(self.files) + 1)
                        self.files[name] = buf.getvalue()
                        self.bytes += len(self.files[name])
                except Exception:
                    name = None
        if name is None:
            self.skipped += 1
        self.seen[src] = name
        return name


class NoPictures:
    """For a text-only copy: no picture is fetched, and a picture's caption is kept as a line of its own."""
    captions_only = True

    def __init__(self):
        self.files, self.skipped, self.figures = {}, 0, []

    def add(self, src, page_url):
        return None


def to_xhtml(el, pics, page_url):
    """trafilatura XML -> the few XHTML tags Gyokan keeps."""
    tag = el.tag if isinstance(el.tag, str) else ""
    inner = escape(el.text or "", quote=False)
    for child in el:
        inner += to_xhtml(child, pics, page_url) + escape(child.tail or "", quote=False)
    if tag in ("main", "doc", "body", "comments", "ref", "div"):
        return inner
    if tag == "head":
        level = (el.get("rend") or "h2").lower()
        level = level if level in ("h2", "h3", "h4", "h5", "h6") else "h2"
        return "<%s>%s</%s>\n" % (level, inner, level) if inner.strip() else ""
    if tag == "p":
        if inner.startswith(CAPTION_LINE):
            cap = inner[len(CAPTION_LINE):].strip()
            return "<figure><figcaption>%s</figcaption></figure>\n" % cap if cap else ""
        m = PLACE_RE.match(inner)
        if m:                           # a captioned picture: fetch it now, and keep the caption whether or not it comes
            n, cap = int(m.group(1)), inner[m.end():].strip()
            name = pics.add(pics.figures[n], page_url) if n < len(pics.figures) else None
            if not name and not cap:
                return ""
            return "<figure>%s%s</figure>\n" % ('<img src="%s" alt=""/>' % name if name else "", "<figcaption>%s</figcaption>" % cap if cap else "")
        return "<p>%s</p>\n" % inner if inner.strip() else ""
    if tag == "list":
        kind = "ol" if (el.get("rend") or "").startswith("ol") else "ul"
        return "<%s>%s</%s>\n" % (kind, inner, kind)
    if tag == "item":
        return "<li>%s</li>\n" % inner
    if tag == "quote":
        return "<blockquote>%s</blockquote>\n" % inner
    if tag == "code":
        return "<pre>%s</pre>\n" % inner
    if tag == "lb":
        return "<br/>"
    if tag == "hi":
        rend = el.get("rend") or ""
        t = "strong" if "b" in rend else "em" if "i" in rend else "span"
        return "<%s>%s</%s>" % (t, inner, t)
    if tag == "graphic":
        name = pics.add(el.get("src"), page_url)
        alt = el.get("alt") or ""
        cap = escape(alt[len(CAPTION):].strip(), quote=False) if alt.startswith(CAPTION) else ""
        if not name:
            return "<figure><figcaption>%s</figcaption></figure>\n" % cap if cap and getattr(pics, "captions_only", False) else ""
        return '<figure><img src="%s" alt=""/>%s</figure>\n' % (name, "<figcaption>%s</figcaption>" % cap if cap else "")
    if tag == "table":
        return "<table>%s</table>\n" % inner
    if tag == "row":
        return "<tr>%s</tr>" % inner
    if tag == "cell":
        t = "th" if el.get("role") == "head" else "td"
        return "<%s>%s</%s>" % (t, inner, t)
    return inner


def cut_at_gate(root):
    """Drop the membership notice and everything after it. True if there was one."""
    main = root.find("main")
    if main is None:
        return False
    for i, el in enumerate(list(main)):
        if GATE.search("".join(el.itertext())):
            for later in list(main)[i:]:
                main.remove(later)
            return True
    return False


def drop_repeated_title(main, title):
    """The page's own headline comes back as a heading on every page; the article already opens with it."""
    if main is None or not title:
        return
    norm = lambda t: re.sub(r"\s+", "", t or "")  # noqa: E731
    t = norm(title)
    for h in list(main.iter("head")):
        x = norm("".join(h.itertext()))
        if len(x) > 5 and (x in t or t in x):
            if h.tail and h.tail.strip():
                continue
            h.getparent().remove(h)


def build(item, fetch, pictures=True, text=False):
    """item: {url, title, source, author}. Returns (article or None, report).
    With pictures=False nothing but the article's pages is fetched: the copy is its text and captions.
    With text=True the copy is for reading as text (captions as lines of their own); with pictures as well,
    its pictures are kept small.

    article: {title, source, author, xhtml, images{name: bytes}}
    report:  counts only — pages (characters per page), pictures, partial, problems. Never article text.
    """
    url = item["url"]
    rep = {"pages": [], "pictures": 0, "pictures_skipped": 0, "partial": False, "problems": []}
    text = text or not pictures
    pics = Pictures(fetch, small=text) if pictures else NoPictures()
    body, title, site, author = "", "", "", ""

    status, raw = fetch(url)
    if not raw:
        rep["problems"].append("first page: %s" % status)
        return None, rep
    doc = lhtml.fromstring(raw)
    fuller = read_rest_link(doc, url)
    if fuller:
        s2, raw2 = fetch(fuller, referer=url)
        if raw2:
            url, raw, doc = fuller, raw2, lhtml.fromstring(raw2)
        else:
            rep["problems"].append("read-the-rest view: %s" % s2)

    first, page, cur = url, 1, url
    while True:
        gated = bool(GATE.search(doc.text_content() or ""))
        pics.figures = [] if text and pictures else None
        root = extract(with_captions(doc, as_text=text, figures=pics.figures), cur)
        pics.figures = pics.figures or []
        if page == 1 and (root is None or not jp_chars("".join(root.itertext()))):
            rep["diag"] = diagnose(raw, cur)
        if root is None:
            rep["problems"].append("page %d: no article text found" % page)
            rep["pages"].append(0)
        else:
            title = title or (root.get("title") or "").strip()
            site = site or (root.get("sitename") or "").strip()
            author = author or (root.get("author") or "").strip()
            cut = cut_at_gate(root)
            main = root.find("main")
            for known in {item.get("title") or "", title}:      # the archive's wording and the page's own
                drop_repeated_title(main, known)
            words = PLACE_ANY.sub("", ("".join(main.itertext()) if main is not None else "").replace(CAPTION_LINE, ""))
            rep["pages"].append(jp_chars(words))
            if page > 1:
                body += "<hr/>\n"
            body += to_xhtml(main, pics, cur) if main is not None else ""
            if cut or gated:
                rep["partial"] = True
                break
        nxt = next((h for h, _ in links(doc, cur) if page_number(h, first) == page + 1), None)
        if not nxt or page >= MAX_PAGES:
            break
        status, raw = fetch(nxt, referer=cur)
        if not raw:
            rep["problems"].append("page %d: %s" % (page + 1, status))
            rep["partial"] = True
            break
        cur, page, doc = nxt, page + 1, lhtml.fromstring(raw)

    rep["pictures"], rep["pictures_skipped"] = len(pics.files), pics.skipped
    rep["chars"] = sum(rep["pages"])
    body = PLACE_ANY.sub("", body.replace(CAPTION_LINE, ""))       # a mark the extractor moved into other text is not shown
    if not body.strip():
        return None, rep
    # The archive's own title, source and author are the ones the crawl checked; the page's are the fallback.
    title = (item.get("title") or "").strip() or title or item["url"]
    source = (item.get("source") or "").strip() or site or urlsplit(item["url"]).netloc
    author = (item.get("author") or "").strip() or author
    meta = " · ".join(x for x in (source, author, "%dページを結合" % len(rep["pages"]) if len(rep["pages"]) > 1 else "") if x)
    head = "<h1>%s</h1>\n<p><small>%s</small></p>\n" % (escape(title, quote=False), escape(meta, quote=False))
    if rep["partial"]:
        foot = ("<hr/>\n<p><strong>ここから先は元のサイトで読めます。</strong>（会員登録やログインが必要な部分です）</p>\n"
                "<p><small>%s</small></p>\n" % escape(item["url"], quote=False))
    else:
        foot = "<hr/>\n<p><small>元の記事： %s</small></p>\n" % escape(item["url"], quote=False)
    return {"title": title, "source": source, "author": author, "xhtml": head + body + foot, "images": pics.files}, rep
