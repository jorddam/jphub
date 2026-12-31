"""Where the daily five come from: the Notion archive (読み物 — Archive), the older Airtable
Reading Feed, and the hub's own monthly files (also the stand-in for tests)."""
import datetime
import glob
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

FIELDS = {
    "jp": "fldX1JPttxMNOV54M", "en": "fldGnSlagx4CICkMB", "url": "fldJ77qu5JRr8ySpv",
    "source": "fldLqaprqVFMVcceJ", "author": "fldcueyrcyCerIhYW", "published": "fldo5Z5s9XD4uCgvQ",
    "summary": "fldNmXGi1Ze6Nq8nE", "hook": "fldfUDRZtaoIF9oEB", "category": "fldyrs4S6mU9hchIx",
    "difficulty": "fldRrRmTuV8Y1oMxz", "length": "fldx27EAaKQBwR0kE", "vocab": "fldADPsofSz9BhvuZ",
    "read": "fldvwREjH8jMmJUcD", "added": "fldt9EvOjAnN62PdN",
}


def month_files(data_dir):
    return sorted(glob.glob(os.path.join(data_dir, "snapshots", "articles", "*.json")))


class FixtureArticles:
    """Marks an article read straight in the snapshot files."""

    def __init__(self, data_dir):
        self.data_dir = data_dir

    def set_read(self, record_id, value):
        for path in month_files(self.data_dir):
            with open(path, encoding="utf-8") as f:
                month = json.load(f)
            for rec in month.get("records", []):
                if rec.get("id") == record_id:
                    rec["read"] = value
                    with open(path, "w", encoding="utf-8", newline="\n") as f:
                        json.dump(month, f, ensure_ascii=False, separators=(",", ":"))
                    return True
        return False


class AirtableArticles:
    """Airtable REST API. Needs a token limited to the Reading Feed base."""

    def __init__(self, token, base_id, table_id):
        self.token, self.base, self.table = token, base_id, table_id

    def _call(self, method, url, body=None, missing_ok=False):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Authorization": "Bearer " + self.token, "Content-Type": "application/json",
            "User-Agent": "jphub-jobs/1"})
        try:
            with urllib.request.urlopen(req, timeout=60) as res:
                return json.loads(res.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if missing_ok and e.code == 404:
                return None
            # Airtable's error body says which permission or id is wrong; it holds no secret.
            raise SystemExit("Airtable answered %s: %s" % (e.code, e.read().decode("utf-8", "replace")[:400]))

    def set_read(self, record_id, value):
        url = "https://api.airtable.com/v0/%s/%s/%s" % (self.base, self.table, record_id)
        # A record trimmed from Airtable answers 404; the caller then marks the hub's own copy.
        return self._call("PATCH", url, {"fields": {FIELDS["read"]: bool(value)}}, missing_ok=True) is not None

    def list_since(self, iso_date):
        """Every record added on or after iso_date, as the hub's article rows."""
        out, offset = [], None
        formula = "IS_AFTER({Added}, DATEADD('%s', -1, 'days'))" % iso_date
        while True:
            q = {"returnFieldsByFieldId": "true", "pageSize": "100", "filterByFormula": formula}
            if offset:
                q["offset"] = offset
            page = self._call("GET", "https://api.airtable.com/v0/%s/%s?%s" % (
                self.base, self.table, urllib.parse.urlencode(q)))
            for rec in page.get("records", []):
                f = rec.get("fields", {})
                row = {"id": rec["id"]}
                for name, fid in FIELDS.items():
                    v = f.get(fid)
                    row[name] = v.get("name") if isinstance(v, dict) else v
                row["read"] = bool(row.get("read"))
                out.append(row)
            offset = page.get("offset")
            if not offset:
                return out


# ---- Notion ----------------------------------------------------------------------------------

NOTION_VERSION = "2026-03-11"          # pages come back with every property on this version
ARCHIVE = "430d9e45-6ca4-8198-9f45-000bd2465f7c"   # data source of 読み物 — Archive (an id, not a secret)
PROPS = {
    "jp": "Title JP", "en": "Title EN", "url": "URL", "source": "Source", "author": "Author",
    "published": "Published", "summary": "Summary", "hook": "Hook", "category": "Category",
    "difficulty": "Difficulty", "length": "Length", "vocab": "Key Vocab", "read": "Read", "added": "Added",
    # Added 2026-12: the best articles (a checkbox and why), the kind of writing and the subject.
    # Airtable never had these, so rows read from the fallback come without them.
    "award": "Award", "award_note": "Award note", "type": "Type", "topic": "Topic",
}
PAGE_ID = re.compile(r"^[0-9a-f]{32}$")


def _value(prop):
    """A Notion property value as the plain value the hub stores."""
    kind = (prop or {}).get("type")
    v = (prop or {}).get(kind)
    if kind in ("title", "rich_text"):
        return "".join(part.get("plain_text", "") for part in v or []) or None
    if kind == "select":
        return (v or {}).get("name")
    if kind == "date":
        return (v or {}).get("start")
    return v            # url, checkbox, number


def _utc(stamp):
    """Notion's date-time (any offset) as the UTC form the month files have always used."""
    if not stamp or "T" not in stamp:
        return stamp
    try:
        t = datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return stamp
    if t.tzinfo is None:
        t = t.replace(tzinfo=datetime.timezone.utc)
    return t.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def row_from_page(page):
    props = page.get("properties", {})
    row = {name: _value(props.get(prop)) for name, prop in PROPS.items()}
    # Articles that began in Airtable keep that id, so read marks and links made before the move still match.
    row = dict({"id": _value(props.get("Airtable ID")) or page["id"].replace("-", "")}, **row)
    row["read"] = bool(row.get("read"))
    row["award"] = bool(row.get("award"))
    row["added"] = _utc(row.get("added"))
    return row


class NotionArticles:
    """Notion REST API. Needs the token of a connection that the archive database is shared with."""

    def __init__(self, token, data_source=ARCHIVE):
        self.token, self.source = token, data_source

    def _call(self, method, path, body=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        for attempt in range(4):
            req = urllib.request.Request("https://api.notion.com/v1/" + path, data=data, method=method, headers={
                "Authorization": "Bearer " + self.token, "Notion-Version": NOTION_VERSION,
                "Content-Type": "application/json", "User-Agent": "jphub-jobs/1"})
            try:
                with urllib.request.urlopen(req, timeout=60) as res:
                    return json.loads(res.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                if e.code == 429 and attempt < 3:           # asked to slow down
                    time.sleep(min(float(e.headers.get("Retry-After") or 2), 30))
                    continue
                # Notion's error body says which id or permission is wrong; it holds no secret.
                raise SystemExit("Notion answered %s: %s" % (e.code, e.read().decode("utf-8", "replace")[:400]))

    def _query(self, flt):
        cursor = None
        while True:
            body = {"filter": flt, "page_size": 100}
            if cursor:
                body["start_cursor"] = cursor
            page = self._call("POST", "data_sources/%s/query" % self.source, body)
            for item in page.get("results", []):
                if item.get("object") == "page":
                    yield item
            cursor = page.get("next_cursor")
            if not page.get("has_more") or not cursor:
                return

    def list_since(self, iso_date):
        """Every article added on or after iso_date, as the hub's article rows."""
        return [row_from_page(p) for p in self._query({"property": "Added", "date": {"on_or_after": iso_date}})]

    def set_read(self, record_id, value):
        page_id = record_id if PAGE_ID.match(record_id) else None
        if not page_id:
            found = list(self._query({"property": "Airtable ID", "rich_text": {"equals": record_id}}))
            if not found:
                return False
            page_id = found[0]["id"]
        self._call("PATCH", "pages/" + page_id, {"properties": {"Read": {"checkbox": bool(value)}}})
        return True
