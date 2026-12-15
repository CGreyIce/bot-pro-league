#!/usr/bin/env python3
"""Pro player Rating Points: opponent-aware Elo + individual performance (from 2026-10-05).

Seed: everyone starts at the league average (1150). Every event since the first Minor (26 Apr 2020)
has a scoreboard, so the whole career is replayed; seeding from the sheet stats would count those maps
twice (user, 2026-12-07). Then every recorded map is replayed in the order it was entered. Per player, per map:

  result = K_RES  * (won - expected)              expected = Elo win chance, team avg points vs opponents'
  perf   = K_PERF * ((map rating - opponents' avg map rating) - expected edge)
           expected edge = EDGE * (own Elo win chance vs those opponents - 0.5)
  change = clamp(result + perf, +-CAP)            (x PLACEMENT for a new player's first PLACE_MAPS maps)

So beating a stronger team pays more than beating a weaker one, losing to a weaker team costs more,
and out-playing stronger opponents earns points even in a loss.

SCALE and EDGE were calibrated on the 519 recorded maps (2026-10-05): favourites on paper win only
~55% of maps in this league, so a points gap is worth far less than in chess (SCALE 2000, not 400).
Players with no recorded maps keep their career rating. Levels/tiers follow the points as before.
An event's "ratingWeight" scales the change from each of its maps (Pistol Palace, MR1 pistols: 0.1, the user
10 Dec 2026), rounded away from zero: a +27 map gives +3, a -27 map costs -3. "ratingWeightPlayoffs" is the
weight of its playoff maps when they count differently (Pistol Palace: 0.2, the user 12 Dec 2026).

Softening (the user, 16 Dec 2026; maps from SOFT_FROM on, older maps keep the points they gave): when the
change goes the expected way, a higher-rated player gaining or a lower-rated player losing, it is scaled by
SOFT_GAP / (SOFT_GAP + gap), gap = the player's own points vs the other team's average. Half the points at
a 300-point gap, 75% at 100. Upsets (an underdog gaining, a favourite losing) stay in full. This stops the
top from running away and lets lower-rated players keep their points against much stronger teams.
"""
import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone

K_RES, K_PERF, EDGE, CAP, SCALE = 24, 30, 0.8, 60, 2000
DEFAULT, PLACEMENT, PLACE_MAPS = 1150, 1.5, 8
SOFT_GAP = 300
SOFT_FROM = datetime(2026, 12, 16, tzinfo=timezone(timedelta(hours=8))).timestamp()   # 16 Dec 2026, Malaysia time


def soften(d, gap):
    """Scale an expected-way change (higher-rated gaining / lower-rated losing) down by the points gap."""
    if (gap > 0 and d > 0) or (gap < 0 and d < 0):
        return d * SOFT_GAP / (SOFT_GAP + abs(gap))
    return d


def match_rating(k, a, d, score, R):
    """HLTV-style map rating (same as the site's matchRating); ~1.00 = average."""
    if not R:
        return None
    return 0.44 * (k / R / 0.707) + 0.25 * ((R - d) / R / 0.293) + 0.24 * (score / R / 1.793) + 0.07 * (a / R / 0.108)


def expect(a, b):
    return 1 / (1 + 10 ** ((b - a) / SCALE))


def series_chance(p, bo):
    """Chance to win a best-of-`bo` series given a per-map win chance p (maps independent)."""
    need = bo // 2 + 1
    from math import comb
    return sum(comb(need - 1 + k, k) * p ** need * (1 - p) ** k for k in range(need))


def playoff_matches(tr):
    """id() of every match in the event's elimination stages."""
    return {id(m) for st in tr.get("stages") or [] if st.get("format") in ("single_elim", "double_elim")
            for rd in st["rounds"] for m in rd["matches"]}


def _key(tr, m):
    if m.get("ts"):
        return m["ts"]
    try:
        return datetime.fromisoformat(tr.get("date") or "2000-01-01").timestamp()
    except ValueError:
        return 0


def apply(pro, tournaments, avg, weights, tier_fn, level_cuts, contrib_fn, norm_key, now_ts=None):
    """Replace pro players' rating/ratingPoints/tier/level/rankDelta with the Elo system.
    Leaves p["_traj"] (per-match trajectory) for history.py, and returns {"climbers": [...]}."""
    by ={p["slug"]: p for p in pro}
    order = [p["slug"] for p in pro]
    idx = {s: i for i, s in enumerate(order)}

    # recorded matches, in the order they were entered
    recorded, weight = [], {}                      # weight: id(match) -> what its changes are scaled by
    for tr in tournaments:
        if tr.get("playerStats") is False:         # team results only: no Rating Points from it
            continue
        w_ev = tr.get("ratingWeight")
        w_po = tr.get("ratingWeightPlayoffs")
        po = playoff_matches(tr) if w_po is not None else set()
        ms = ([m for st in tr["stages"] for rd in st["rounds"] for m in rd["matches"]] if tr.get("stages")
              else [m for rd in tr.get("bracket", []) for m in rd["matches"]])
        for m in ms:
            if m.get("stats") and m.get("w") in (1, 2):
                recorded.append((_key(tr, m), tr, m))
                weight[id(m)] = w_po if id(m) in po else w_ev
    recorded.sort(key=lambda x: x[0])

    # seeds: everyone with a recorded map starts at the league average, sheet-counted ("base") lines
    # included, since those maps are replayed too
    plays = {pl.get("slug") for _, _, m in recorded for mp in m["stats"]["maps"]
             for pl in mp.get("players", []) if pl.get("slug") in by}
    elo, seeded, played = {}, {}, defaultdict(int)
    for p in pro:                               # everyone ranked (with or without recorded maps)
        s = p["slug"]
        if s in plays:
            elo[s], seeded[s] = DEFAULT, False
        elif p.get("ratingPoints") is not None:
            elo[s] = p["ratingPoints"]           # no recorded maps: keeps the career rating

    def rank_of(s):
        v = elo.get(s)
        if v is None:
            return None
        rv, i = round(v), idx[s]
        return 1 + sum(1 for o in order if o in elo and (round(elo[o]) > rv or (round(elo[o]) == rv and idx[o] < i)))

    # peak rank (osu!-style "Highest Rank"): the whole ladder is re-ranked after every recorded match,
    # so a player can peak when rivals lose too. Ties keep the FIRST date the rank was reached.
    peak = {}
    def update_peaks(when, only=None):
        lad = sorted((s for s in order if s in elo), key=lambda s: (-round(elo[s]), idx[s]))
        for i, s in enumerate(lad):
            if only is not None and s not in only:
                continue
            if s not in peak or i + 1 < peak[s][0]:
                peak[s] = (i + 1, when)
    # the full ladder is tracked from the first match that has a real record time: an old scoreboard
    # without one must not backdate the starting ladder to years ago. Old events typed in
    # later (Audax Esse 2023 etc.) still count for the players who had played a recorded map by then,
    # dated to that event (user, 2026-11-26: Sketch's Audax Esse 2023 peak showed 21 Aug 2026)
    start_n = next((i for i, (_, _, m) in enumerate(recorded) if m.get("ts")), None)

    cutoff = (now_ts - 7 * 86400) if now_ts else None
    snap, last_prev, last_players = None, {}, set()
    traj = defaultdict(list)
    started = set()
    for n, (key, tr, m) in enumerate(recorded):
        if n == start_n:
            update_peaks(tr.get("date", ""))                 # the ladder when recorded play began
        if cutoff is not None and snap is None and key > cutoff:
            snap = {s: rank_of(s) for s in order}           # ranks just before the 7-day window
        in_match = {}
        maps_won = defaultdict(lambda: [0, 0])
        before = {}
        path = {}                                           # slug -> rating after each map (match page swings)
        w = weight[id(m)]                                   # Pistol Palace: 0.1, playoffs 0.2 (see the top)
        w = 1.0 if w is None else float(w)
        soft = key >= SOFT_FROM
        side_of = {}
        for mi, mp in enumerate(m["stats"]["maps"]):
            sa, sb = mp.get("scoreA"), mp.get("scoreB")
            if sa is None or sb is None:
                continue
            R = sa + sb
            sides = {"a": [], "b": []}
            for pl in mp.get("players", []):
                s = pl.get("slug")
                if s not in elo or s not in by:
                    continue
                side = "a" if norm_key(pl.get("team", "")) == norm_key(m.get("a", "")) else "b"
                sides[side].append((s, match_rating(pl.get("k", 0), pl.get("a", 0), pl.get("d", 0), pl.get("score", 0), R)))
            if not sides["a"] or not sides["b"]:
                continue
            for side in sides:
                for s, _ in sides[side]:
                    before.setdefault(s, elo[s])
                    if s not in started:
                        started.add(s)
                        if seeded.get(s):
                            traj[s].append([tr["slug"], tr["name"], tr.get("date", ""), round(elo[s]), rank_of(s), "", "S"])
            avg_pts = {k: sum(elo[s] for s, _ in v) / len(v) for k, v in sides.items()}
            rt = {k: [r for _, r in v if r is not None] for k, v in sides.items()}
            avg_rt = {k: (sum(v) / len(v) if v else None) for k, v in rt.items()}
            won_a = 1 if sa > sb else 0 if sb > sa else 0.5
            deltas = {}
            for side, opp in (("a", "b"), ("b", "a")):
                S = won_a if side == "a" else 1 - won_a
                E = expect(avg_pts[side], avg_pts[opp])
                for s, r in sides[side]:
                    res = K_RES * (S - E)
                    perf = 0.0
                    if r is not None and avg_rt[opp] is not None:
                        perf = K_PERF * ((r - avg_rt[opp]) - EDGE * (expect(elo[s], avg_pts[opp]) - 0.5))
                    d = res + perf
                    if not seeded.get(s) and played[s] < PLACE_MAPS:
                        d *= PLACEMENT
                    if soft:
                        d = soften(d, elo[s] - avg_pts[opp])
                    d = max(-CAP, min(CAP, d))
                    if w != 1 and d:                        # scaled, then rounded away from zero (27 -> 3, -27 -> -3)
                        d = math.copysign(math.ceil(round(abs(d) * w, 6)), d)
                    deltas[s] = d
                    in_match[s] = m.get("b") if side == "a" else m.get("a")
                    maps_won[s][0 if S == 1 else 1] += 1 if S in (0, 1) else 0
            for s, d in deltas.items():
                path.setdefault(s, [before[s]] + [None] * len(m["stats"]["maps"]))
                elo[s] += d
                path[s][mi + 1] = elo[s]
                played[s] += 1
            for side in sides:
                for s, _ in sides[side]:
                    side_of[s] = side
        if path:
            # rating swings for the match page: rounded points before + after every map (None = sat out),
            # so the per-map changes always add up to the total shown; plus the pre-match win chance
            m["elo"] = {s: [None if v is None else int(round(v)) for v in pts] for s, pts in path.items()}
            pre = {k: [path[s][0] for s in path if side_of.get(s) == k] for k in ("a", "b")}
            if len(pre["a"]) >= 3 and len(pre["b"]) >= 3:
                m["odds"] = round(series_chance(expect(sum(pre["a"]) / len(pre["a"]), sum(pre["b"]) / len(pre["b"])), m.get("bo") or 1), 3)
        for s, opp in in_match.items():
            w, l = maps_won[s]
            traj[s].append([tr["slug"], tr["name"], tr.get("date", ""), round(elo[s]), rank_of(s), opp or "",
                            "W" if w > l else "L" if l > w else "D"])
        if in_match and start_n is not None and n >= start_n:
            update_peaks(tr.get("date", ""))
        elif in_match:
            update_peaks(tr.get("date", ""), only=started)
        if n == len(recorded) - 1:                         # the most recent match drives the rank arrows
            last_prev, last_players = before, set(in_match)

    for p in pro:
        if p["slug"] in peak:
            p["peak"] = {"rank": peak[p["slug"]][0], "date": peak[p["slug"]][1]}

    # write the new numbers onto the players
    for p in pro:
        s = p["slug"]
        if s not in plays:
            continue
        v = elo[s]
        r = 1.0 + (v - 1150) / 3900
        p["ratingPoints"] = int(round(v))
        p["rating"] = round(r, 3)
        p["tier"] = tier_fn(r)
        p["level"] = next((i + 1 for i, cut in enumerate(level_cuts) if p["ratingPoints"] < cut), 10)
        p["eloMaps"] = played[s]
        p["_traj"] = traj.get(s, [])

    # rank movement vs. before the most recent recorded match (only its players get an arrow)
    cur = sorted((s for s in order if by[s].get("ratingPoints") is not None), key=lambda s: (-by[s]["ratingPoints"], idx[s]))
    cur_rank = {s: i + 1 for i, s in enumerate(cur)}
    prev_val = {s: (round(last_prev[s]) if s in last_prev else by[s]["ratingPoints"]) for s in cur}
    prev_order = sorted(cur, key=lambda s: (-prev_val[s], cur_rank[s]))
    prev_rank = {s: i + 1 for i, s in enumerate(prev_order)}
    for p in pro:
        s = p["slug"]
        p["rankDelta"] = (prev_rank[s] - cur_rank[s]) if (s in cur_rank and s in last_players) else 0

    climbers = []
    if snap:
        for s in order:
            b, now_r = snap.get(s), rank_of(s)
            if b and now_r and b > now_r and (by[s].get("maps") or 0) >= 5:
                climbers.append({"slug": s, "from": b, "to": now_r, "gain": b - now_r})
        climbers.sort(key=lambda x: (-x["gain"], x["to"]))
    print(f"elo: {len(plays)} players rated from {len(recorded)} recorded matches")
    return {"climbers": climbers[:5]}


def upcoming_odds(tournaments, pro, norm_key):
    """Win chance for matches not played yet (upcoming / live): the current Rating Points of each team's
    line-up at that event (its attending roster). Played matches keep the pre-match chance apply() stored
    from the ratings at the time. Needs 3+ rated players per team, like the played matches."""
    pts = {p["slug"]: p["ratingPoints"] for p in pro if p.get("ratingPoints") is not None}
    n = 0
    for tr in tournaments:
        if tr.get("champion"):
            continue
        line = {norm_key(r["team"]): [pts[pl["slug"]] for pl in r.get("players", []) if pl.get("slug") in pts]
                for r in tr.get("attending", [])}
        ms = ([m for st in tr["stages"] for rd in st["rounds"] for m in rd["matches"]] if tr.get("stages")
              else [m for rd in tr.get("bracket", []) for m in rd["matches"]])
        for m in ms:
            if m.get("w") in (1, 2) or not m.get("a") or not m.get("b") or "(bye)" in (m["a"], m["b"]):
                continue
            ra, rb = line.get(norm_key(m["a"])) or [], line.get(norm_key(m["b"])) or []
            if len(ra) >= 3 and len(rb) >= 3:
                m["odds"] = round(series_chance(expect(sum(ra) / len(ra), sum(rb) / len(rb)), m.get("bo") or 1), 3)
                n += 1
        # Playoff chances (the site simulates a group's remaining matches, rounds not drawn yet
        # included): each team's line-up average, and the scale expect() uses, so the site prices a
        # map exactly like the match pages do.
        if tr.get("stages"):
            names = {x for m in ms for x in (m.get("a"), m.get("b")) if x and x != "(bye)"}
            pts_by = {}
            for nm in sorted(names):
                r = line.get(norm_key(nm)) or []
                if len(r) >= 3:
                    pts_by[nm] = round(sum(r) / len(r), 1)
            tr["chanceModel"] = {"scale": SCALE, "pts": pts_by}
    return n
