"""Team playstyle numbers (25 Dec 2026): how each team wins its rounds, for the Playstyle card on team pages and the team
comparison. data["teamStyle"][team slug] =
  {"maps", "rounds", "est",                 maps and rounds whose winners are known; est = maps worked out from the kill feed
   "ct": [won, played], "t": [...],         rounds by side
   "pistol": [won, played],                 the first round of each half
   "back": [won, trailed at half-time],     maps turned around
   "close": [won, led at half-time],        maps seen out
   "fmaps", "frounds",                      maps and rounds with a detailed scoreboard
   "open": [first kills, first kills + first deaths], "trade": [trade kills, rounds], "clutch": [won, rounds]}

BPL Bots has recorded who won each round since 17 Dec 2026 (mp["rounds"]). Older maps with a kill feed are worked out: a
side that lost all five players lost the round (right in 98.8% of the rounds where both are known), and the final score
says how many of the leftover rounds each team won; they go to whoever had more players left. Checked against 115
maps with both: 97.6% of all rounds come out right. Events on their own short maps (Pistol Palace, MR1) are left out."""
import collections, json, os

HALF = 12                                   # MR12
OTHER = {"T": "CT", "CT": "T"}


def _matches(tr):
    if tr.get("stages"):
        for st in tr["stages"]:
            for rd in st["rounds"]:
                for m in rd["matches"]:
                    yield f"{st['id']}-{m['i']}", m
    else:
        for rd in tr.get("bracket") or []:
            for m in rd["matches"]:
                yield str(m["i"]), m


def _block(r):
    """The stretch of rounds with the same sides that round r (from 0) is in: a half, or a half of an MR3 overtime."""
    return r // HALF if r < 2 * HALF else 2 + (r - 2 * HALF) // 3


def _fill_sides(side):
    """A round nobody died in has no side in the feed: it takes its half's."""
    by = collections.defaultdict(collections.Counter)
    for r, s in enumerate(side):
        if s:
            by[_block(r)][s] += 1
    if by[0] and not by[1]:
        by[1][OTHER[by[0].most_common(1)[0][0]]] += 1
    if by[1] and not by[0]:
        by[0][OTHER[by[1].most_common(1)[0][0]]] += 1
    return [s or (by[_block(r)].most_common(1)[0][0] if by[_block(r)] else None) for r, s in enumerate(side)]


def from_rounds(rows, total):
    """(winner, team a's side) per round from the recorded round history; None where a round is missing."""
    win, side = [None] * total, [None] * total
    for r in rows:
        n = r[0] - 1
        if 0 <= n < total and r[1] in ("a", "b") and r[2] in OTHER:
            win[n], side[n] = r[1], r[2] if r[1] == "a" else OTHER[r[2]]
    return win, _fill_sides(side)


def from_kills(kills, a, b, sa, sb):
    """The same, worked out from the kill feed and the final score. None if the feed doesn't fit the map."""
    total = sa + sb
    names = {k[3] for k in kills} | {k[5] for k in kills}
    if not names <= {a, b}:                 # one team has been renamed since: the other name places it
        if len(names) != 2 or not names & {a, b}:
            return None
        new = (names - {a, b}).pop()
        a, b = (a, new) if a in names else (new, b)
    rounds = collections.defaultdict(list)
    for k in kills:
        rounds[k[0]].append(k)
    if not rounds or max(rounds) >= total:
        return None
    side, win, open_ = [None] * total, [None] * total, []
    for r in range(total):
        ks = rounds.get(r, [])
        seen = collections.Counter(k[1] if k[3] == a else OTHER.get(k[1]) for k in ks)
        if seen:
            side[r] = seen.most_common(1)[0][0]
        dead = collections.Counter({k[4]: k[5] for k in ks}.values())
        if dead[a] >= 5 > dead[b]:
            win[r] = "b"
        elif dead[b] >= 5 > dead[a]:
            win[r] = "a"
        else:
            open_.append((r, dead[b] - dead[a]))
    left = sa - win.count("a")
    if not 0 <= left <= len(open_):         # a wipe that still lost (the bomb went off): only off by a round or so
        left = min(max(left, 0), len(open_))
    for i, (r, _) in enumerate(sorted(open_, key=lambda o: -o[1])):
        win[r] = "a" if i < left else "b"
    return win, _fill_sides(side)


def build(root, tournaments):
    out = {}
    row = lambda slug: out.setdefault(slug, {"maps": 0, "rounds": 0, "est": 0, "ct": [0, 0], "t": [0, 0], "pistol": [0, 0],
                                             "back": [0, 0], "close": [0, 0], "fmaps": 0, "frounds": 0, "open": [0, 0],
                                             "trade": [0, 0], "clutch": [0, 0]})
    for tr in tournaments or []:
        if tr.get("playerStats") is False or (tr.get("rules") or {}).get("maxRounds", 24) < 24:
            continue
        kdir = os.path.join(root, "data", "kills", tr["slug"])
        for ref, m in _matches(tr):
            slugs = {"a": m.get("aTeam"), "b": m.get("bTeam")}
            if not any(slugs.values()):
                continue
            feed = None
            for i, mp in enumerate((m.get("stats") or {}).get("maps") or []):
                _fights(row, slugs, m, mp)
                sa, sb = mp.get("scoreA"), mp.get("scoreB")
                if sa is None or sb is None or sa + sb < HALF + 1 or sa == sb:
                    continue
                est = not mp.get("rounds")
                if est:
                    if feed is None:
                        try:
                            feed = json.load(open(os.path.join(kdir, ref + ".json"), encoding="utf-8")).get("maps", [])
                        except (OSError, ValueError):
                            feed = []
                    if i >= len(feed) or feed[i].get("map") != mp.get("map") or not feed[i].get("kills"):
                        continue
                    res = from_kills(feed[i]["kills"], m["a"], m["b"], sa, sb)
                else:
                    res = from_rounds(mp["rounds"], sa + sb)
                if res:
                    _rounds(row, slugs, *res, sa > sb, est)
    return out


def _rounds(row, slugs, win, side, a_won, est):
    half = win[:HALF]
    lead = None if None in half else (half.count("a") > HALF / 2) - (half.count("b") > HALF / 2)
    for k, slug in slugs.items():
        if not slug:
            continue
        s = row(slug)
        s["maps"] += 1
        s["est"] += est
        for r, w in enumerate(win):
            if not w or not side[r]:
                continue
            mine = side[r] if k == "a" else OTHER[side[r]]
            s["rounds"] += 1
            for key in [mine.lower()] + (["pistol"] if r in (0, HALF) else []):
                s[key][0] += w == k
                s[key][1] += 1
        if lead:
            key = "close" if (lead > 0) == (k == "a") else "back"
            s[key][0] += a_won == (k == "a")
            s[key][1] += 1


def _fights(row, slugs, m, mp):
    """First kills, trades and clutches from the detailed scoreboard (BPL Bots, since October 2026)."""
    ps = mp.get("players") or []
    if len(ps) < 10 or any(p.get("kast") is None for p in ps):
        return
    rnd = (mp.get("scoreA") or 0) + (mp.get("scoreB") or 0)
    for k, slug in slugs.items():
        mine = [p for p in ps if p.get("team") == m[k]]
        if not slug or not mine or not rnd:
            continue
        s = row(slug)
        s["fmaps"] += 1
        s["frounds"] += rnd
        fk, fd = (sum(p.get(x) or 0 for p in mine) for x in ("fk", "fd"))
        s["open"][0] += fk
        s["open"][1] += fk + fd
        s["trade"][0] += sum(p.get("tk") or 0 for p in mine)
        s["trade"][1] += rnd
        s["clutch"][0] += sum(p.get(f"c{n}") or 0 for p in mine for n in range(1, 6))
        s["clutch"][1] += rnd
