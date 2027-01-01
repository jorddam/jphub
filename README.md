# 日本語ハブ

One home for a set of personal Japanese-learning tools. Static pages (no build step) plus a few background jobs.
The data lives in a separate private repo; this repo holds code only.

```
index.html, home.js     今日: everything in use, today's articles, notes, station lines
library/                every media type from the library sheet, with status write-back
articles/               the daily five and every earlier article in one list, with search and filters
notebook/               one place to read every note; opt-in AI
settings/               tokens and manual sync
lib/                    shared code: page helpers, data access, library model, notes, AI call
jobs/                   Python jobs run by GitHub Actions (snapshot, outbox, steam, articles, reader, publish) + tests
deploy/data-repo/       workflow files to copy into the private data repo
tools/                  local dev server and sample-data builder (sample_articles.py: the articles)
```

## Run locally

```
py -3.9 tools/dev_server.py --port 8765
```

Open http://localhost:8765/jphub/ . The dev server stands in for GitHub Pages, the data repo and the Actions, using the sample data folder next to this one.

## Test

```
py -3.9 -m unittest discover -s jobs/tests
```

## Read-only devices

A device that only needs to look opens the hub with a passphrase instead of a token. The `publish` job encrypts
the data with that passphrase and puts the encrypted files on a public Pages site next to the hub; the hub
decrypts them on the device and hides everything that writes. The format is described in `lib/view.js` and
`jobs/view_publish.py`.

## The daily five in Gyokan

Gyokan's 記事 tab shows this hub's `articles/` page in a frame, the same way its ハブ tab shows the home page; the hub signs in
by itself there. The page's ランダムに一本 button draws one article from the whole history and shows its card first.

The list runs back to the first article. The page opens on this month and last, reads the earlier months straight after,
and builds the cards a few days at a time as the list is scrolled. An article's text is read only when it is opened.

The page narrows the history by ★ 受賞 (the archive's Award box), 種類 (Type) and 話題 (Topic), together with 未読 and the search;
with any of them on, the button draws from the articles that match. The `articles` job reads only this month and last on a
usual run. To bring in changes to older rows, run it with `--full` (in the data repo: Actions → articles → Run workflow → full).

The `reader` job (reading copies of each article as one-article EPUBs on the data repo's `reader` branch, for a shelf inside
Gyokan) is no longer used: its workflow in the data repo was switched off on 2026-12-12. The code and the branch are left as they were.

## Rules this code keeps

- Pages build the DOM with `h()` and never insert data as HTML. Every page ships a Content-Security-Policy.
- No key or token is in this repo. Service keys live in the data repo's Actions secrets; device tokens are typed into 設定.
- Jobs treat requests from the apps as data: only the Status and Rating cells of known tabs, and an article's Read box, can change.
- Storage names all start with `jphub`, so this app never touches Gyokan's or Kikitori's data on the shared origin.
