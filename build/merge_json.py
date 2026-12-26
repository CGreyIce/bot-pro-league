"""Merging the data files two PCs both changed (21 Dec 2026), so this PC and the laptop can both run an event
and publish at the same time. During a publish's rebase (admin_server.sync_with_github, the BPL Bots app's
lib/publish.js) a clash in a file the build writes keeps this PC's copy and the rebuild writes it again; a
clash in one of these is merged here from git's three copies (the common base, GitHub's, this PC's):

  data/storyline_log.json   every entry of both, by id (GitHub's copy of one both have), oldest first, the
                            newest 200 kept, as build/storylines.py keeps it
  data/article_drafts.json  draft by draft (by id): a draft new on either side is added, one removed on
                            either side is removed
  data/match_stats.json     event by event, match by match: each PC adds the matches of its own event
  data/solo_scoreboards.json  ranked games: both PCs number a new one with the next free id, so one added here
                            whose id GitHub has already used gets the next free one after it (27 Dec 2026: a
                            friend's game added on this PC while the laptop played ranked)

Only a real clash stops it: the same match (or draft) changed differently on both PCs. Then nothing is
written and the publish stops with "needs merging by hand", as before.

  python build/merge_json.py <file> [<file> ...]    run from the repo during a rebase; exit 0 = all merged
"""
import json, os, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MERGEABLE = {
    "data/storyline_log.json": "log",
    "data/article_drafts.json": "list",
    "data/match_stats.json": "events",
    "data/solo_scoreboards.json": "games",
}
LOG_KEEP = 200                    # build/storylines.py keeps the newest 200

class Clash(Exception):
    pass

_GONE = object()                  # an entry that isn't there (never added, or removed)

def _pick(where, base, ours, theirs):
    """One entry from its three copies: the side that changed it wins; both changing it differently clashes."""
    if ours == theirs:
        return ours
    if ours == base:
        return theirs
    if theirs == base:
        return ours
    raise Clash(where)

def merge_events(base, ours, theirs, levels=2, where=""):
    """Dicts merged key by key, two levels deep (event, then match): GitHub's order, then this PC's new keys."""
    out = {}
    for k in list(ours) + [k for k in theirs if k not in ours]:
        b, o, t = base.get(k, _GONE), ours.get(k, _GONE), theirs.get(k, _GONE)
        if levels > 1 and isinstance(o, dict) and isinstance(t, dict) and o != t:
            v = merge_events(b if isinstance(b, dict) else {}, o, t, levels - 1, where + str(k) + " ")
        else:
            v = _pick(where + str(k), b, o, t)
        if v is not _GONE:
            out[k] = v
    return out

def _by_id(items, what):
    ix = {}
    for x in items:
        if not isinstance(x, dict) or "id" not in x or x["id"] in ix:
            raise Clash(what + ": an entry without an id, or an id twice")
        ix[x["id"]] = x
    return ix

def merge_list(base, ours, theirs):
    """Lists of entries with an id: GitHub's order, then this PC's new ones."""
    b, o, t = _by_id(base, "base"), _by_id(ours, "GitHub's copy"), _by_id(theirs, "this PC's copy")
    out = []
    for x in ours + [x for x in theirs if x["id"] not in o]:
        v = _pick(x["id"], b.get(x["id"], _GONE), o.get(x["id"], _GONE), t.get(x["id"], _GONE))
        if v is not _GONE:
            out.append(v)
    return out

def merge_games(base, ours, theirs):
    """Ranked games: GitHub's, then this PC's new ones, renumbered when GitHub has used their id. The same game
    added on both PCs (a friend's result code entered twice) stays once."""
    b, o, t = _by_id(base, "base"), _by_id(ours, "GitHub's copy"), _by_id(theirs, "this PC's copy")
    out = []
    for x in ours:                # the games both started from can be corrected or removed on either side
        v = _pick(x["id"], b[x["id"]], x, t.get(x["id"], _GONE)) if x["id"] in b else x
        if v is not _GONE:
            out.append(v)
    def same(g):
        return json.dumps({k: v for k, v in g.items() if k != "id"}, sort_keys=True)
    have = {same(x) for x in ours if b.get(x["id"]) != x}
    used = set(b) | set(o)
    for x in theirs:
        if x["id"] in b:
            if x["id"] not in o and x != b[x["id"]]:
                raise Clash(x["id"])          # removed on GitHub, changed here
            continue
        if same(x) in have:
            continue
        if x["id"] in used:
            x = {**x, "id": max(used) + 1}
        used.add(x["id"])
        out.append(x)
    return out

def merge_log(base, ours, theirs):
    seen = {}
    for e in ours + theirs:       # GitHub's first: an entry both have stays as it was published
        if isinstance(e, dict) and "id" in e:
            seen.setdefault(e["id"], e)
    return sorted(seen.values(), key=lambda e: e.get("ts", 0))[-LOG_KEEP:]

def _dump(obj, like, crlf=None):
    """As build/ writes it (json.dump, indent=1, ensure_ascii=False). Line endings: crlf, else those of like."""
    s = json.dumps(obj, ensure_ascii=False, indent=1)
    if crlf if crlf is not None else b"\r\n" in like:
        s = s.replace("\n", "\r\n")
    data = s.encode("utf-8")
    if like.endswith(b"\n"):
        data += b"\r\n" if like.endswith(b"\r\n") else b"\n"
    return data

def _stage(n, path, cwd):
    r = subprocess.run(["git", "show", ":%d:%s" % (n, path)], cwd=cwd, capture_output=True)
    return r.stdout if r.returncode == 0 else None

def merge(path, cwd=ROOT):
    """Merge one clashing file in place (during a rebase). Returns (ok, why)."""
    kind = MERGEABLE.get(path.replace("\\", "/"))
    if not kind:
        return False, path
    base, ours, theirs = (_stage(n, path, cwd) for n in (1, 2, 3))
    if ours is None or theirs is None:
        return False, path + " (removed on one PC)"
    try:
        b = json.loads(base.decode("utf-8")) if base else ({} if kind == "events" else [])
        o, t = json.loads(ours.decode("utf-8")), json.loads(theirs.decode("utf-8"))
        if kind == "log":
            m = merge_log(b, o, t)
        elif kind == "list":
            m = merge_list(b, o, t)
        elif kind == "games":
            m = merge_games(b, o, t)
        else:
            m = merge_events(b, o, t)
    except Clash as e:
        return False, "%s (%s changed on both PCs)" % (path, e)
    except ValueError as e:
        return False, "%s (%s)" % (path, e)
    # git keeps these with LF and (core.autocrlf) writes them out with CRLF, as Python's json.dump does on
    # Windows: the merged file takes the line endings of the one on disk (the clash's), like the rest
    disk = os.path.join(cwd, path)
    try:
        with open(disk, "rb") as f:
            head = f.read(4096)
    except OSError:
        head = b""
    with open(disk, "wb") as f:
        f.write(_dump(m, ours, b"\r\n" in head or b"\r\n" in ours))
    return True, ""

def merge_all(paths, cwd=ROOT):
    """Merge every one, or none: (ok, why) with why naming the files that need merging by hand."""
    paths = list(paths)
    bad = [p for p in paths if p.replace("\\", "/") not in MERGEABLE]
    if bad:
        return False, ", ".join(bad[:3])
    for p in paths:
        ok, why = merge(p, cwd)
        if not ok:
            return False, why
    return True, ""

if __name__ == "__main__":
    ok, why = merge_all(sys.argv[1:], os.getcwd())
    print("merged" if ok else why)
    sys.exit(0 if ok else 1)
