"""Sample articles for the local dev server: snapshots/articles/ in the sample data folder.

  py -3.9 jphub/tools/sample_articles.py [--data <folder>] [--days 200]

Five made-up articles a day up to today, in the month files and index the `articles` job writes, so the
articles page has a history to browse, search, filter and draw from. The newer ones carry the fields added
in 2026-12 (award, award_note, type, topic); the oldest third are left as rows were before them, with only
a category, and a few rows show an option that the page's lists do not know. The same folder gives the same
articles every time. Only snapshots/articles/ is written; the rest of the sample data is left alone.
"""
import argparse
import datetime
import json
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
HUB = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(HUB, "jobs"))

import articles_snapshot  # noqa: E402

TYPES = ["エッセイ / Essay", "ルポ / Reportage", "インタビュー / Interview", "解説 / Explainer", "評論 / Criticism",
         "体験・実験 / Tried it", "まとめ / Thread", "創作 / Fiction & humor"]
# For each topic: things an article might be about, and a reading for the vocabulary list.
TOPICS = {
    "暮らし・食 / Life & food": [("立ち食いそば", "たちぐいそば", "stand-up soba"), ("古い台所", "ふるいだいどころ", "an old kitchen"), ("朝の弁当", "あさのべんとう", "the morning lunchbox")],
    "人生・家族 / Family & life stories": [("祖母の手紙", "そぼのてがみ", "a grandmother's letters"), ("父の本棚", "ちちのほんだな", "a father's bookshelf"), ("引っ越しの夜", "ひっこしのよる", "the night of the move")],
    "仕事・社会 / Work & society": [("夜勤の工場", "やきんのこうじょう", "a factory night shift"), ("商店街", "しょうてんがい", "the shopping street"), ("最後の出勤日", "さいごのしゅっきんび", "the last day at work")],
    "科学・自然 / Science & nature": [("渡り鳥", "わたりどり", "migrating birds"), ("深海の音", "しんかいのおと", "sounds of the deep sea"), ("冬の星座", "ふゆのせいざ", "winter constellations")],
    "本・ことば / Books & language": [("方言の辞書", "ほうげんのじしょ", "a dialect dictionary"), ("翻訳の癖", "ほんやくのくせ", "a translator's habits"), ("古本屋", "ふるほんや", "the used bookshop")],
    "音楽・映像・ゲーム / Arts & games": [("深夜ラジオ", "しんやラジオ", "late-night radio"), ("昔のゲーム", "むかしのゲーム", "an old video game"), ("町の映画館", "まちのえいがかん", "the town cinema")],
    "土地・歴史 / Places & history": [("廃線の駅", "はいせんのえき", "a station on a closed line"), ("城下町", "じょうかまち", "the castle town"), ("島の灯台", "しまのとうだい", "the island lighthouse")],
    "ネット・技術 / Internet & tech": [("個人サイト", "こじんサイト", "personal websites"), ("古い掲示板", "ふるいけいじばん", "an old message board"), ("壊れたキーボード", "こわれたキーボード", "a broken keyboard")],
}
TITLES = {
    "エッセイ / Essay": ("%sのこと", "On %s"), "ルポ / Reportage": ("%sを歩く", "Walking through %s"),
    "インタビュー / Interview": ("%sを語る人に聞く", "An interview about %s"), "解説 / Explainer": ("%sはなぜ残ったのか", "Why %s survived"),
    "評論 / Criticism": ("%s論", "A critique: %s"), "体験・実験 / Tried it": ("%sを一週間試してみた", "I tried %s for a week"),
    "まとめ / Thread": ("%sについての話まとめ", "A thread about %s"), "創作 / Fiction & humor": ("もしも%sがしゃべったら", "If %s could talk"),
    "対談 / Dialogue": ("%sをめぐる対談", "A dialogue about %s"),
}
SOURCES = [("オモコロ", "ヨッピー"), ("デイリーポータルZ", "林雄司"), ("note", None), ("はてなブログ", None), ("ほぼ日刊イトイ新聞", "糸井重里"), ("Web河出", None)]
NOTES = ["Plain sentences that carry more than they say; the ending lands hard.", "Reported on foot over months. The detail is the argument.",
         "Funny on every line, and exact about how people talk.", "A rare piece that changes how the subject looks afterwards."]
OLD = "対談 / Dialogue"       # an option the page's lists do not have: it should still be offered, last


def build(today, days, seed=5):
    rnd = random.Random(seed)
    topics = list(TOPICS)
    records = []
    for back in range(days):
        day = today - datetime.timedelta(days=back)
        for slot in range(5):
            n = (days - back) * 5 + slot
            kind = OLD if n % 97 == 0 else rnd.choices(TYPES, weights=[8, 4, 3, 5, 2, 4, 2, 2])[0]
            topic = rnd.choice(topics)
            thing, reading, english = rnd.choice(TOPICS[topic])
            source, author = rnd.choice(SOURCES)
            rec = {
                "id": "smp%05d" % n, "jp": TITLES[kind][0] % thing, "en": TITLES[kind][1] % english,
                "url": "https://example.jp/articles/%d" % n, "source": source, "author": author,
                "published": (day - datetime.timedelta(days=rnd.randint(0, 900))).isoformat(),
                "summary": "A piece about %s." % english, "hook": "Why read it: %s, seen from close up." % english,
                "category": kind if kind in TYPES[:5] else "エッセイ / Essay",
                "difficulty": rnd.choice(["N3", "N2", "N2", "N1"]), "length": rnd.choice(["Short", "Medium", "Long"]),
                "vocab": "%s（%s） - %s\n記事（きじ） - article" % (thing, reading, english),
                "read": back > 0 and rnd.random() < (0.75 if back > 3 else 0.3),
                "added": "%sT11:%02d:%02d.000Z" % (day.isoformat(), 5 + slot, rnd.randint(0, 59)),
            }
            # The oldest third stand for rows from before the new fields were filled in.
            if back < days * 2 // 3:
                award = rnd.random() < 0.13
                rec.update({"award": award, "award_note": rnd.choice(NOTES) if award else None, "type": kind, "topic": topic})
            records.append(rec)
    return records


def write(data_dir, records, now):
    out = os.path.join(data_dir, "snapshots", "articles")
    os.makedirs(out, exist_ok=True)
    by_month = {}
    for rec in records:
        by_month.setdefault(rec["added"][:7], []).append(rec)
    for month, recs in by_month.items():
        recs.sort(key=lambda r: r["added"], reverse=True)
        with open(os.path.join(out, month + ".json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump({"month": month, "at": now, "records": recs}, f, ensure_ascii=False, separators=(",", ":"))
    return articles_snapshot.write_index(out, full=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--data", default=os.path.join(os.path.dirname(HUB), "jphub-data-sample"))
    p.add_argument("--days", type=int, default=200)
    args = p.parse_args()
    now = datetime.datetime.now(datetime.timezone.utc)
    records = build(now.date(), args.days)
    months = write(os.path.abspath(args.data), records, now.strftime("%Y-%m-%dT%H:%M:%SZ"))
    print(json.dumps({"articles": len(records), "awarded": sum(1 for r in records if r.get("award")),
                      "unsorted": sum(1 for r in records if "type" not in r), "months": months}))


if __name__ == "__main__":
    main()
