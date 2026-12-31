"""Copy the daily five from the Notion archive into snapshots/articles/<YYYY-MM>.json.

The monthly files are the hub's own copy of every article. A record the feed no longer returns
stays in its month file; nothing is ever dropped here.
snapshots/articles/index.json lists the months on hand, for the page that browses the history.

A usual run reads only the rows added since the start of last month. The whole archive is read again
(a full copy) when it is asked for, and once by itself whenever FIELDS below is raised: that is how a new
property, or text rewritten on old rows, reaches the months that a usual run never looks at.
"""
import datetime
import glob
import json
import os

INDEX = "index.json"
# Which set of article fields the month files were last copied in full with; index.json remembers it.
# Raise it when lib/articles.py gains a field that old rows carry too. 2: award, award_note, type, topic.
FIELDS = 2


def _records(path):
    try:
        with open(path, encoding="utf-8") as f:
            records = json.load(f).get("records")
    except (OSError, ValueError, AttributeError):
        return None
    return records if isinstance(records, list) else None


def _write(path, obj):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))


def _index(out_dir):
    try:
        with open(os.path.join(out_dir, INDEX), encoding="utf-8") as f:
            index = json.load(f)
    except (OSError, ValueError):
        return None
    return index if isinstance(index, dict) else None


def needs_full(data_dir):
    """True when the month files have never been copied in full, or were last copied with fewer fields.

    The mark is the index's own "fields" number, not what the records hold: a feed that has no such
    fields (the Airtable fallback, a stand-in) still moves the mark forward, so this is true for one
    run and not again. A full copy that fails writes no index, and the next run tries again.
    """
    index = _index(os.path.join(data_dir, "snapshots", "articles"))
    fields = (index or {}).get("fields", 1)
    return index is None or not isinstance(fields, int) or fields < FIELDS


def write_index(out_dir, full=False):
    """List every month file and how many articles it holds. Rewritten only when that changes.

    "fields" moves up to FIELDS only after a full copy."""
    months = []
    for path in sorted(glob.glob(os.path.join(out_dir, "*.json"))):
        name = os.path.basename(path)
        if name == INDEX:
            continue
        months.append({"month": name[:-5], "count": len(_records(path) or [])})
    old = _index(out_dir)
    fields = (old or {}).get("fields", 1)
    new = {"months": months, "fields": FIELDS if full or not isinstance(fields, int) else fields}
    if old != new:
        _write(os.path.join(out_dir, INDEX), new)
    return months


def run(data_dir, feed, now, months_back=1, full=False):
    """Returns the months written. full: read the whole archive, not only this month and last."""
    out_dir = os.path.join(data_dir, "snapshots", "articles")
    os.makedirs(out_dir, exist_ok=True)
    today = datetime.date.fromisoformat(now[:10])
    first = (today.replace(day=1) - datetime.timedelta(days=28 * months_back)).replace(day=1).isoformat()
    # Until the index exists the history has never been copied in full, and until it carries today's
    # FIELDS the older months lack the newer fields: take everything the feed has.
    full = full or needs_full(data_dir)
    if full:
        first = "2000-01-01"
    by_month = {}
    for rec in feed.list_since(first):
        added = rec.get("added") or ""
        if added[:7]:
            by_month.setdefault(added[:7], []).append(rec)
    written = []
    for month, records in sorted(by_month.items()):
        path = os.path.join(out_dir, month + ".json")
        old = _records(path)
        # The feed wins for the records it still has; the ones it has let go of are kept as they were.
        # A field the feed's rows do not have at all (Airtable knows no award, type or topic) keeps the
        # value already here, so a run on the fallback does not undo what Notion gave.
        was = {r.get("id"): r for r in old or []}
        records = [dict(rec, **{k: v for k, v in was.get(rec.get("id"), {}).items() if k not in rec}) for rec in records]
        have = {r.get("id") for r in records}
        merged = records + [r for r in (old or []) if r.get("id") not in have]
        merged.sort(key=lambda r: r.get("added") or "", reverse=True)
        if old != merged:
            _write(path, {"month": month, "at": now, "records": merged})
            written.append(month)
    write_index(out_dir, full)
    return written
