#!/usr/bin/env python3
"""Release queue: news articles written ahead of time that go live on their own day (22 Dec 2026).

data/release_queue.bin holds {"articles": [the same fields as data/articles.json], "awards": {"<year>": {...}}}.
It is packed (zlib + base64) only so nobody reads the next articles by browsing the repo; it is not a secret.
Each article goes live at 00:00 Malaysian time on its "date":
  - build/parse.py adds the ones that are due to every build (due());
  - .github/workflows/deploy.yml runs this file before every deploy, and on a timer just after midnight, so an
    article comes out without anyone building or pushing. It adds the due articles to site/data.json on the way
    to the live site and hands out the awards again (build/awards.py). If anything goes wrong data.json is left
    exactly as it was committed.
Once every article is out, move them into data/articles.json and delete the .bin and the timer.

Testing: BPL_TODAY=2027-01-05 pretends it is that day.
"""
import base64, json, os, re, sys, time, zlib
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
QUEUE = os.path.join(DATA, "release_queue.bin")
OUT = os.path.join(ROOT, "site", "data.json")


def today():
    return os.environ.get("BPL_TODAY") or datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d")


def load(path=QUEUE):
    if not os.path.exists(path):
        return {"articles": [], "awards": {}}
    with open(path, encoding="ascii") as f:
        return json.loads(zlib.decompress(base64.b64decode(f.read())).decode("utf-8"))


def save(queue, path=QUEUE):
    packed = base64.b64encode(zlib.compress(json.dumps(queue, ensure_ascii=False).encode("utf-8"), 9)).decode("ascii")
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(packed[i:i + 120] for i in range(0, len(packed), 120)) + "\n")


def due(have=()):
    """The queued articles whose day has come and whose slug isn't in `have`."""
    now, have = today(), set(have)
    return [dict(a) for a in load()["articles"] if a["date"] <= now and a["slug"] not in have]


def fixed_awards():
    return load().get("awards") or {}


def finish(a, index):
    """What the page needs from an article: [[wiki links]] turned into real links (the editor keeps the original in
    "src"; unknown names are reported) and a snippet for the news list."""
    import wikilinks
    if "[[" in (a.get("body") or ""):
        a["src"] = a["body"]
        a["body"], unres, amb = wikilinks.resolve(a["src"], index)
        if unres:
            a["unresolved"] = unres
        if amb:
            a["ambiguous"] = amb
    raw = a.get("body", "")
    raw = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", raw)   # [text](url) -> text
    raw = re.sub(r"\*\*([^*]+)\*\*", r"\1", raw).replace("*", "")   # drop bold/italic markers
    snip = re.sub(r"\s+", " ", raw).strip()
    a["snippet"] = (snip[:180].rstrip() + "…") if len(snip) > 180 else snip
    return a


def order(articles):
    articles.sort(key=lambda a: (a.get("date", ""), a.get("slug", "")), reverse=True)


def release(data):
    """Add the due articles to a built data.json (as a dict). Returns how many were added."""
    import awards, wikilinks
    new = due(a["slug"] for a in data["articles"])
    if not new:
        return 0
    players = [p for pool in ("pro", "amateur", "solo") for p in data["players"][pool]]
    index = wikilinks.Index(players, data["teams"], data["tournaments"], DATA)
    data["articles"] += [finish(a, index) for a in new]
    order(data["articles"])
    data.update(awards.run(data["tournaments"], players, data["teams"], data["articles"], data.get("historyEvents"), fixed_awards()))
    by_slug = {p["slug"]: p for p in players}
    for t in data["teams"]:                # in the file a roster holds its own copy of each player
        for x in t.get("roster") or []:
            x.pop("awards", None)
            if by_slug.get(x.get("slug"), {}).get("awards"):
                x["awards"] = by_slug[x["slug"]]["awards"]
    return len(new)


def main():
    os.environ["TZ"] = "MYT-8"             # Player of the Month goes by the match's local month, as in a build at home
    if hasattr(time, "tzset"):
        time.tzset()
    with open(OUT, encoding="utf-8") as f:
        data = json.load(f)
    n = release(data)
    if n:
        with open(OUT + ".new", "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(OUT + ".new", OUT)
    print(f"release queue: {today()}, {n} article(s) added")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:                 # the last good build still goes out, without today's article
        print(f"::warning::release queue failed, nothing added: {e.__class__.__name__}: {e}")
