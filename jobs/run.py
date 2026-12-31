"""Entry point for the hub's background jobs.

  python jobs/run.py snapshot --data <data repo folder>
  python jobs/run.py outbox   --data <data repo folder>
  python jobs/run.py steam    --data <data repo folder>
  python jobs/run.py articles --data <data repo folder> [--full]
                              (--full reads the whole archive again, not only this month and last)
  python jobs/run.py publish  --data <data repo folder> --out <folder> [--gyokan <gyokan.json>]
                              (the encrypted read-only copy; the passphrase comes from VIEW_PASSPHRASE)
  python jobs/run.py reader   --data <data repo folder> --out <data repo folder>/snapshots/reader --text [--plan]
                              (reading copies of the daily five for Gyokan; --plan only counts what is missing)

With --fixture the jobs use the JSON stand-in sheet in <data>/_sheet instead of
Google, so the whole loop can run on a PC with no credentials.
In a GitHub Action the credentials come from the environment:
  GOOGLE_SA_JSON, SHEET_ID, NOTION_TOKEN (and NOTION_DATA_SOURCE to point at another archive)
  Without NOTION_TOKEN the articles still come from Airtable: AIRTABLE_TOKEN, AIRTABLE_BASE, AIRTABLE_TABLE
"""
import argparse
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import library_snapshot  # noqa: E402
import outbox_apply  # noqa: E402
from lib.articles import ARCHIVE, AirtableArticles, FixtureArticles, NotionArticles  # noqa: E402
from lib.sheets import FixtureSheet, GoogleSheet  # noqa: E402


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def adapters(args):
    if args.fixture:
        return FixtureSheet(os.path.join(args.data, "_sheet")), FixtureArticles(args.data)
    sheet = None
    if os.environ.get("GOOGLE_SA_JSON"):
        from lib.google_auth import access_token
        sheet = GoogleSheet(os.environ["SHEET_ID"], access_token(os.environ["GOOGLE_SA_JSON"]))
    elif os.environ.get("GOOGLE_ACCESS_TOKEN"):
        sheet = GoogleSheet(os.environ["SHEET_ID"], os.environ["GOOGLE_ACCESS_TOKEN"])
    elif args.job in ("snapshot", "outbox"):
        raise SystemExit("GOOGLE_SA_JSON and SHEET_ID are required for this job")
    articles = None
    if os.environ.get("NOTION_TOKEN"):
        articles = NotionArticles(os.environ["NOTION_TOKEN"], os.environ.get("NOTION_DATA_SOURCE") or ARCHIVE)
    elif os.environ.get("AIRTABLE_TOKEN"):
        articles = AirtableArticles(os.environ["AIRTABLE_TOKEN"], os.environ["AIRTABLE_BASE"],
                                    os.environ["AIRTABLE_TABLE"])
    return sheet, articles


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("job", choices=["snapshot", "outbox", "steam", "articles", "covers", "publish", "reader"])
    p.add_argument("--data", required=True)
    p.add_argument("--fixture", action="store_true")
    p.add_argument("--limit", type=int, default=int(os.environ.get("COVERS_LIMIT") or 40))
    p.add_argument("--out", help="publish: the folder that holds the encrypted copy; reader: the reader branch")
    p.add_argument("--plan", action="store_true", help="reader: only say how many articles still need a copy")
    p.add_argument("--raw", help="reader --text: the folder for copies as extracted; the tidied copies in --out are made from them")
    p.add_argument("--text", action="store_true", help="reader: text-only JSON copies (no pictures) instead of EPUBs; --out is then snapshots/reader")
    p.add_argument("--days", type=int, default=int(os.environ.get("READER_DAYS") or 14), help="reader: how far back to look")
    p.add_argument("--batch", type=int, default=int(os.environ.get("READER_BATCH") or 15), help="reader: most articles per run")
    p.add_argument("--full", action="store_true", help="articles: copy the whole archive again, so changes to old rows arrive")
    p.add_argument("--gyokan", help="publish: Gyokan's sync file, if it should be included")
    args = p.parse_args(argv)
    now = now_iso()

    if args.job == "publish":     # the read-only copy; its only secret is the passphrase
        import view_publish
        if not args.out:
            raise SystemExit("publish needs --out")
        print(json.dumps(view_publish.run(args.data, args.out, os.environ.get("VIEW_PASSPHRASE", ""), gyokan=args.gyokan)))
        return 0

    if args.job == "reader":      # needs no credentials: it reads the snapshots and the articles' public pages
        import reader_build
        if not args.out:
            raise SystemExit("reader needs --out")
        if args.plan:
            idx = reader_build.load_index(args.out)       # work to do: articles without a copy, and copies to tidy again
            print(len(reader_build.plan(args.data, idx, now[:10], args.days)) + (reader_build.stale(idx) + len(reader_build.redo(idx)) if args.text and args.raw else 0))
            return 0
        print(json.dumps(reader_build.run(args.data, args.out, now, days=args.days, batch=args.batch, text=args.text, raw=args.raw), ensure_ascii=False))
        return 0

    if args.job == "covers":      # needs no credentials: it reads the snapshots and public pages
        import covers
        print(json.dumps(covers.run(args.data, now, limit=args.limit), ensure_ascii=False))
        return 0

    sheet, articles = adapters(args)
    if args.job == "steam":
        import steam
        out = steam.run(args.data, now, sheet=sheet)
        if "skipped" in out:      # Steam was busy. One missed day is fine; several in a row fail the job.
            level = "error" if out["stale"] else "warning"
            note = "::%s::Steam gave no reading today (%s). Last reading: %s." % (
                level, out["skipped"], out["lastReading"] or "none yet")
            print(note, file=sys.stdout if os.environ.get("GITHUB_ACTIONS") else sys.stderr)
            print(json.dumps(out, ensure_ascii=False))
            return 1 if out["stale"] else 0
        if out["sheetCells"]:
            library_snapshot.run(args.data, sheet, now, only_tabs=["Games (PC)"])
        print(json.dumps(out, ensure_ascii=False))
    elif args.job == "articles":
        import articles_snapshot
        if isinstance(articles, FixtureArticles) or articles is None:
            print(json.dumps({"skipped": "needs NOTION_TOKEN"}))
        else:
            full = args.full or articles_snapshot.needs_full(args.data)     # asked for, or the files predate a field
            print(json.dumps({"from": type(articles).__name__, "full": full,
                              "months": articles_snapshot.run(args.data, articles, now, full=full)}))
    elif args.job == "snapshot":
        changed = library_snapshot.run(args.data, sheet, now)
        print(json.dumps({"changed": changed}, ensure_ascii=False))
    else:
        results, touched = outbox_apply.run(args.data, sheet, articles, now)
        if touched:
            library_snapshot.run(args.data, sheet, now, only_tabs=touched)
        print(json.dumps({"results": results, "resnapshot": touched}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
