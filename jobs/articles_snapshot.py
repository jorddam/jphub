"""Copy the Airtable Reading Feed (the daily five) into snapshots/articles/<YYYY-MM>.json.

The monthly files are the hub's permanent copy of every article. Airtable only keeps a recent
window, so a record the feed no longer returns stays in its month file; nothing is ever dropped here.
snapshots/articles/index.json lists the months on hand, for the page that browses the history.
"""
import datetime
import glob
import json
import os

INDEX = "index.json"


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


def write_index(out_dir):
    """List every month file and how many articles it holds. Rewritten only when that changes."""
    months = []
    for path in sorted(glob.glob(os.path.join(out_dir, "*.json"))):
        name = os.path.basename(path)
        if name == INDEX:
            continue
        months.append({"month": name[:-5], "count": len(_records(path) or [])})
    path = os.path.join(out_dir, INDEX)
    try:
        with open(path, encoding="utf-8") as f:
            old = json.load(f).get("months")
    except (OSError, ValueError, AttributeError):
        old = None
    if old != months:
        _write(path, {"months": months})
    return months


def run(data_dir, feed, now, months_back=1):
    out_dir = os.path.join(data_dir, "snapshots", "articles")
    os.makedirs(out_dir, exist_ok=True)
    today = datetime.date.fromisoformat(now[:10])
    first = (today.replace(day=1) - datetime.timedelta(days=28 * months_back)).replace(day=1).isoformat()
    # Until the index exists the history has never been copied in full: take everything the feed has.
    if not os.path.exists(os.path.join(out_dir, INDEX)):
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
        have = {r.get("id") for r in records}
        merged = records + [r for r in (old or []) if r.get("id") not in have]
        merged.sort(key=lambda r: r.get("added") or "", reverse=True)
        if old != merged:
            _write(path, {"month": month, "at": now, "records": merged})
            written.append(month)
    write_index(out_dir)
    return written
