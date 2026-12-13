"""Prepare the daily five for reading inside Gyokan.

For each recent article in snapshots/articles/ that has no reading copy yet, fetch it (joining the
pages of a split article), and save it as a small one-article EPUB that Gyokan imports with the same
code it uses for books. The copies live on their own branch of the private data repo ("reader"),
so the main branch stays small and the read-only copy the view job publishes never includes them.

    <out>/index.json                 every article on the shelf, newest first
    <out>/<YYYY-MM>/<id>.epub        one article

With text=True (what runs now) a copy is the article's text only, as a small JSON file, and <out> is
snapshots/reader/ on the main branch: there the hub's articles page can read it on every device, the
passphrase ones included, and hand it to Gyokan to show in its reader.

    <out>/<YYYY-MM>/<id>.json        {v, id, rec, url, title, source, author, date, partial, chars, html}

With a raw folder as well (raw=..., what runs now) the copy as extracted is kept there, outside snapshots/,
and the copy in <out> is made from it by reader_clean: the site's own text that came along (menus,
announcements, what follows 関連記事 ...) is taken out. Every run makes every copy again from its raw copy, so a
line that turns out to repeat across a source's articles also leaves the copies made before that was known.
A copy far shorter than the archive's length label says it should be is not kept as a copy: the article is
listed as a link.

Nothing is ever removed here: the shelf keeps an article until it is taken off in Gyokan.

An article that cannot be fetched (a bot check, a refusal, nothing but a login wall) is tried on three
runs and then listed without a file, so the shelf still shows it and opens the original site instead.
index.json and the job's output hold titles, links and counts only; article text is only in the EPUBs.
"""
import datetime
import glob
import hashlib
import json
import os
import re
import uuid
import zipfile
from html import escape
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

INDEX = "index.json"
TRIES = 3                   # runs an article is tried on before it is listed as link-only
EXTRACT = 3                 # raise when the fetching or extracting changes: every copy is then fetched again, a batch at a time
                            # (2: a picture's caption is kept as a paragraph, so no page of an article loses its captions;
                            #  3: pictures are kept, small, in a file beside the copy)
THIN_PER_MIN = 150          # characters per minute of the archive's length label; a copy with fewer is missing most of the article
THIN = 600                  # a login-walled article with less free text than this is not worth a copy


def _read(path, fallback):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return fallback


def _write(path, idx):
    """One article per line: small, and a day's change reads as a day's change."""
    one = lambda o: json.dumps(o, ensure_ascii=False, separators=(",", ":"))  # noqa: E731
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write('{"v":%d,"at":%s,"trying":%s,"articles":[\n' % (idx.get("v", 1), one(idx.get("at")), one(idx.get("trying") or {})))
        f.write(",\n".join(one(a) for a in idx["articles"]))
        f.write("\n]}\n")


def load_index(out_dir):
    idx = _read(os.path.join(out_dir, INDEX), None)
    if not isinstance(idx, dict) or not isinstance(idx.get("articles"), list):
        idx = {"v": 1, "articles": [], "trying": {}}
    idx.setdefault("trying", {})
    return idx


def url_key(url):
    """The same article reached by two spellings of its address counts once."""
    u = urlsplit((url or "").strip())
    query = urlencode(sorted((k, v) for k, v in parse_qsl(u.query, keep_blank_values=True)
                             if not k.lower().startswith("utm_") and k.lower() not in ("fbclid", "gclid", "ref")))
    host = u.netloc.lower()
    host = host[4:] if host.startswith("www.") else host
    return urlunsplit(("", host, u.path.rstrip("/") or "/", query, ""))


def article_id(rec):
    rid = re.sub(r"[^A-Za-z0-9]", "", str(rec.get("id") or ""))
    return "art-" + (rid or hashlib.sha1(url_key(rec.get("url")).encode("utf-8")).hexdigest()[:16])


def recent_records(data_dir, since):
    """Every snapshot record added on or after `since` (YYYY-MM-DD), newest first."""
    out = []
    for path in sorted(glob.glob(os.path.join(data_dir, "snapshots", "articles", "*.json")), reverse=True):
        month = os.path.basename(path)[:-5]
        if month == "index" or month < since[:7]:
            continue
        for rec in (_read(path, {}) or {}).get("records") or []:
            if isinstance(rec, dict) and (rec.get("added") or "")[:10] >= since and rec.get("url"):
                out.append(rec)
    out.sort(key=lambda r: r.get("added") or "", reverse=True)
    return out


def plan(data_dir, idx, today, days):
    """The records that still need a reading copy, newest first. One per article address."""
    since = (datetime.date.fromisoformat(today) - datetime.timedelta(days=days)).isoformat()
    have_id = {a.get("id") for a in idx["articles"]}
    have_url = {url_key(a.get("url")) for a in idx["articles"]}
    todo = []
    for rec in recent_records(data_dir, since):
        key = url_key(rec["url"])
        if article_id(rec) in have_id or key in have_url:
            continue
        have_url.add(key)       # the archive now and then lists one article twice
        todo.append(rec)
    return todo


# ---------- the one-article book ----------
XHTML = ('<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n<html xmlns="http://www.w3.org/1999/xhtml" '
         'xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="ja" lang="ja">\n<head><meta charset="utf-8"/>'
         "<title>{title}</title></head>\n<body>\n{body}</body>\n</html>\n")


def write_epub(path, aid, art, now):
    """Deterministic for the same article, so a rebuilt copy that did not change commits nothing."""
    title, images = art["title"], art.get("images") or {}
    uid = "urn:uuid:" + str(uuid.UUID(hashlib.md5(aid.encode("utf-8")).hexdigest()))
    manifest = ['<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
                '<item id="a1" href="a1.xhtml" media-type="application/xhtml+xml"/>']
    for j, name in enumerate(sorted(images), 1):
        manifest.append('<item id="i%d" href="%s" media-type="image/jpeg"/>' % (j, name))
    opf = ('<?xml version="1.0" encoding="utf-8"?>\n<package xmlns="http://www.idpf.org/2007/opf" version="3.0" '
           'unique-identifier="uid" xml:lang="ja">\n<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
           '<dc:identifier id="uid">%s</dc:identifier>\n<dc:title>%s</dc:title>\n<dc:creator>%s</dc:creator>\n'
           '<dc:language>ja</dc:language>\n<meta property="dcterms:modified">%s</meta>\n</metadata>\n<manifest>\n%s\n'
           '</manifest>\n<spine page-progression-direction="ltr">\n<itemref idref="a1"/>\n</spine>\n</package>\n'
           % (uid, escape(title, quote=False), escape(art.get("source") or "", quote=False), now, "\n".join(manifest)))
    nav = XHTML.format(title="目次", body='<nav epub:type="toc"><h1>目次</h1><ol>\n<li><a href="a1.xhtml">%s</a></li>\n</ol></nav>\n'
                       % escape(title, quote=False))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    stamp = (2026, 1, 1, 0, 0, 0)
    with zipfile.ZipFile(path, "w") as z:
        def put(name, data, how):
            info = zipfile.ZipInfo(name, date_time=stamp)
            info.compress_type = how
            z.writestr(info, data)
        put("mimetype", "application/epub+zip", zipfile.ZIP_STORED)
        put("META-INF/container.xml",
            '<?xml version="1.0"?>\n<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">\n'
            '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>\n</container>\n',
            zipfile.ZIP_DEFLATED)
        put("OEBPS/content.opf", opf, zipfile.ZIP_DEFLATED)
        put("OEBPS/nav.xhtml", nav, zipfile.ZIP_DEFLATED)
        put("OEBPS/a1.xhtml", XHTML.format(title=escape(title, quote=False), body=art["xhtml"]), zipfile.ZIP_DEFLATED)
        for name in sorted(images):
            put("OEBPS/" + name, images[name], zipfile.ZIP_STORED)


def write_text(path, aid, art, entry, chars, partial):
    """The text-only copy. The same article gives the same bytes, so a rebuilt copy commits nothing."""
    doc = {"v": 1, "id": aid, "rec": entry.get("rec"), "url": entry["url"], "title": art["title"], "source": art.get("source") or "",
           "author": art.get("author") or "", "date": entry.get("date") or "", "partial": bool(partial), "chars": chars, "html": art["xhtml"]}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")


def write_pictures(out_dir, rel, images):
    """The copy's pictures, in one file beside it: {v, images: {name: base64}}. Returns its path under out_dir, or None.
    A copy without pictures has no such file (one left from an earlier fetch is removed)."""
    import base64
    rel_img = rel[:-5] + ".img.json"
    path = os.path.join(out_dir, rel_img)
    if not images:
        if os.path.exists(path):
            os.remove(path)
        return None
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write('{"v":1,"images":{\n')
        f.write(",\n".join('%s:"%s"' % (json.dumps(name), base64.b64encode(images[name]).decode("ascii")) for name in sorted(images)))
        f.write("\n}}\n")
    return rel_img


def _minutes(label):
    m = re.search(r"(\d+)\s*min", str(label or ""))
    return int(m.group(1)) if m else 0


def _doc_text(doc):
    return json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n"


def redo(idx):
    """Listed articles whose copy was extracted the old way, newest first: they are fetched again."""
    return [a for a in idx["articles"] if a.get("x") != EXTRACT and a.get("url")
            and (a.get("file") or a.get("why") == "shorter than its length label")]


def stale(idx):
    """How many listed copies were made by an older set of tidying rules (or by none)."""
    import reader_clean
    return sum(1 for a in idx["articles"] if a.get("file") and a.get("clean") != reader_clean.VERSION)


def refresh(data_dir, out_dir, raw_dir, idx, log=print):
    """Make every reading copy again from its raw copy. Writes only the files that change. Returns counts."""
    import reader_clean
    entries = {a["id"]: a for a in idx["articles"]}
    raws = {}
    for path in glob.glob(os.path.join(raw_dir, "*", "art-*.json")):
        doc = _read(path, None)
        if isinstance(doc, dict) and isinstance(doc.get("html"), str) and doc.get("id"):
            raws[doc["id"]] = (os.path.relpath(path, raw_dir).replace(os.sep, "/"), doc)
    for a in idx["articles"]:       # a copy from before there was a raw folder is the raw copy
        if a.get("file") and a["id"] not in raws:
            doc = _read(os.path.join(out_dir, a["file"]), None)
            if isinstance(doc, dict) and isinstance(doc.get("html"), str) and "clean" not in doc:
                path = os.path.join(raw_dir, a["file"])
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8", newline="\n") as f:
                    f.write(_doc_text(doc))
                raws[a["id"]] = (a["file"], doc)
    by_source = {}
    for _, doc in raws.values():
        by_source.setdefault(doc.get("source") or "", []).append(reader_clean.unit_texts(doc["html"]))
    site = {s: reader_clean.site_text(v) for s, v in by_source.items()}
    labels = {article_id(r): r.get("length") for r in recent_records(data_dir, "0000")}
    done = {"copies": 0, "rewritten": 0, "siteLines": 0, "cutLines": 0, "thin": 0}
    for aid in sorted(raws):
        rel, doc = raws[aid]
        a = entries.get(aid)
        if a is None:
            continue
        path = os.path.join(out_dir, rel)
        mins = _minutes(labels.get(aid))
        if mins and not doc.get("partial") and (doc.get("chars") or 0) < THIN_PER_MIN * mins:
            for gone in (path, path[:-5] + ".img.json"):
                if os.path.exists(gone):
                    os.remove(gone)
            for k in ("bytes", "clean", "img"):
                a.pop(k, None)
            a.update({"file": None, "why": "shorter than its length label"})
            done["thin"] += 1
            continue
        html, rep = reader_clean.clean(doc["html"], doc.get("source") or "", site.get(doc.get("source") or "", ()))
        text = _doc_text(dict(doc, html=html, chars=rep["kept"], clean=reader_clean.VERSION))
        try:
            with open(path, encoding="utf-8") as f:
                same = f.read() == text
        except OSError:
            same = False
        if not same:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            done["rewritten"] += 1
        a.update({"file": rel, "bytes": len(text.encode("utf-8")), "chars": rep["kept"], "clean": reader_clean.VERSION})
        a.pop("why", None)
        done["copies"] += 1
        done["siteLines"] += rep["site"]
        done["cutLines"] += rep["cut"]
    return done


def _entry(rec, aid):
    return {"id": aid, "rec": rec.get("id"), "date": (rec.get("added") or "")[:10], "title": rec.get("jp") or rec.get("en") or rec["url"],
            "source": rec.get("source") or urlsplit(rec["url"]).netloc, "author": rec.get("author") or "", "url": rec["url"]}


def run(data_dir, out_dir, now, days=14, batch=15, fetch=None, build=None, log=print, text=False, raw=None):
    """Build up to `batch` missing copies. `fetch` and `build` are replaced in tests.
    text=True makes text-only JSON copies (no picture is fetched); otherwise one-article EPUBs.
    raw=<folder> (with text): keep the copy as extracted there and make the tidied copy in out_dir from it."""
    idx = load_index(out_dir)
    todo = plan(data_dir, idx, now[:10], days)
    again = redo(idx) if text and raw else []
    done = {"built": 0, "linkOnly": 0, "waiting": 0, "left": max(0, len(todo) - batch)}
    if not todo and not again:
        if text and raw and stale(idx):
            done["tidied"] = refresh(data_dir, out_dir, raw, idx, log)
            idx["v"], idx["at"] = 1, now
            _write(os.path.join(out_dir, INDEX), idx)
        return done
    if build is None:
        from lib import reader_page
        build = (lambda item, get: reader_page.build(item, get, pictures=True, text=True)) if text else reader_page.build
        fetch = fetch or reader_page.Web().fetch
    for rec in todo[:batch]:
        aid, key = article_id(rec), str(rec.get("id") or url_key(rec["url"]))
        try:
            art, rep = build({"url": rec["url"], "title": rec.get("jp") or "", "source": rec.get("source") or "",
                              "author": rec.get("author") or ""}, fetch)
        except Exception as e:      # one odd page must not stop the rest of the batch
            art, rep = None, {"pages": [], "pictures": 0, "partial": False, "problems": ["error: " + type(e).__name__]}
        why = "; ".join(str(p) for p in rep.get("problems") or [])
        if art and rep.get("partial") and rep.get("chars", 0) < THIN:
            art, why = None, "members only"
        elif art and rep.get("chars", 0) < 200:
            art, why = None, why or "no article text found"
        entry = _entry(rec, aid)
        if art:
            rel = "%s/%s.%s" % (entry["date"][:7] or "undated", aid, "json" if text else "epub")
            path = os.path.join(raw if text and raw else out_dir, rel)
            if text:
                write_text(path, aid, art, entry, rep.get("chars", 0), rep.get("partial"))
            else:
                write_epub(path, aid, art, now)
            entry.update({"file": rel, "bytes": os.path.getsize(path), "chars": rep.get("chars", 0), "pages": len(rep.get("pages") or []),
                          "pics": rep.get("pictures", 0), "partial": bool(rep.get("partial")), "built": now})
            if text:
                entry["x"] = EXTRACT
                entry["img"] = write_pictures(out_dir, rel, art.get("images"))
                entry["imgBytes"] = sum(len(b) for b in (art.get("images") or {}).values())
            idx["articles"].append(entry)
            idx["trying"].pop(key, None)
            done["built"] += 1
        else:
            t = idx["trying"].get(key) or {"n": 0}
            t = {"n": t["n"] + 1, "why": why or "nothing fetched", "last": now}
            if t["n"] >= TRIES:
                entry.update({"file": None, "why": t["why"], "built": now})
                idx["articles"].append(entry)
                idx["trying"].pop(key, None)
                done["linkOnly"] += 1
            else:
                idx["trying"][key] = t
                done["waiting"] += 1
        log(json.dumps({"id": aid, "source": entry["source"], "ok": bool(art), "pages": rep.get("pages"), "pictures": rep.get("pictures"),
                        "partial": rep.get("partial"), "why": why, "diag": rep.get("diag")}, ensure_ascii=False))
    # Copies extracted the old way are fetched again with what is left of the batch. If the page cannot be had
    # this time, the copy there is stays as it is.
    room = max(0, batch - len(todo[:batch]))
    done["again"] = {"better": 0, "kept": 0, "left": max(0, len(again) - room)}
    for a in again[:room]:
        try:
            art, rep = build({"url": a["url"], "title": a.get("title") or "", "source": a.get("source") or "", "author": a.get("author") or ""}, fetch)
        except Exception as e:
            art, rep = None, {"pages": [], "partial": False, "problems": ["error: " + type(e).__name__]}
        a["x"] = EXTRACT
        if art and rep.get("chars", 0) >= 200 and not (rep.get("partial") and rep.get("chars", 0) < THIN):
            rel = "%s/%s.json" % ((a.get("date") or "")[:7] or "undated", a["id"])
            write_text(os.path.join(raw, rel), a["id"], art, a, rep.get("chars", 0), rep.get("partial"))
            a.update({"file": rel, "chars": rep.get("chars", 0), "pages": len(rep.get("pages") or []), "partial": bool(rep.get("partial")), "built": now,
                      "pics": rep.get("pictures", 0), "img": write_pictures(out_dir, rel, art.get("images")),
                      "imgBytes": sum(len(b) for b in (art.get("images") or {}).values())})
            a.pop("why", None)
            a.pop("clean", None)
            done["again"]["better"] += 1
        else:
            done["again"]["kept"] += 1
        log(json.dumps({"id": a["id"], "source": a.get("source"), "again": True, "ok": bool(art), "pages": rep.get("pages"),
                        "why": "; ".join(str(p) for p in rep.get("problems") or [])}, ensure_ascii=False))
    if text and raw:
        done["tidied"] = refresh(data_dir, out_dir, raw, idx, log)
    idx["articles"].sort(key=lambda a: (a.get("date") or "", a.get("id") or ""), reverse=True)
    idx["v"], idx["at"] = 1, now
    _write(os.path.join(out_dir, INDEX), idx)
    return done
