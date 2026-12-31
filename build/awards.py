#!/usr/bin/env python3
"""Yearly awards and Player of the Month (from 2026-10-05).

Yearly awards, for every finished year. From 2026 a year's awards stay hidden until the #1 article of its Top 20
countdown is out, and the player awards follow that countdown (22 Dec 2026, user: the page had named the old
formula's #1 as Player of the Year before the countdown had started):
  Player of the Year   up to 2025 the formula #1 (the Top 20 lists follow it, 13 Dec 2026); from 2026 the
                       countdown's #1
  Rookie of the Year   the best player whose first BPL event was that year
  Most Improved        the biggest climb on the year's player list versus the year before (top 20 this year)
  Team of the Year     the most placement points won that year (Major 5x, S-Tier 2.5x / sub-tier, A-Tier 1x)
  Best Upset           the winner with the lowest pre-match chance (player-Elo odds where recorded, else the
                       team results Elo from build/team_rank.py)
From 2026 (NEW_FROM) also, all from that year's events; events played in shorter maps than MR12 don't count for the
ones that use scoreboards (two-round pistol maps would swamp them):
  AWPer of the Year, Highest-Rated Player
                       best average map rating (the HLTV-style one) among AWPers / everyone, min 25 maps
  IGL of the Year      not their own rating: half how far their teams went (placement points, as on the year list),
                       a quarter the share of maps their team won, a quarter their teammates' average rating on those
                       maps. Each part is scaled against the best IGL with 25+ maps
  Clutch Player        most clutches won (1v1..1v5) on recorded scoreboards
  Top Earner           most prize money
  Breakout Team        most placement points by a team in its first pro year (its "origin" event is that year)
  Cinderella Run       the lowest seed to reach the top 4 of an event (seed / finish, 8+ teams)
  Match of the Year    the top of a shortlist of 5 (stage x tier x went the distance x close decider x overtime x upset)
An event counts for the year its final was played, so one that runs past New Year belongs to the new year.
A year's winners can be fixed before they are announced ("awards" in the release queue, build/release_queue.py), so
events played after the list was made can't change them.
The player list uses the Top 20 "Balanced" formula: team success x (rating / 1150)^1.5, with plain tier weights up
to 2025; from 2026 the prize-pool sub-tier weights and the current Rating Points. Up to 2025 the rating is the
player's Rating Points at the end of that year, from the Elo replay's history (13 Dec 2026, user: after the replay
from 2020 the old pre-2026 seed was gone and the lists had fallen back to today's Rating Points).
Top 20 Players chips: up to 2025 the formula's top 20 (each links to its countdown article once one names them);
from 2026 the published countdown articles (the 2026 list is its own "blend").

Player of the Month: the best average map rating in a calendar month of recorded scoreboards (match record
time), minimum 8 maps.
"""
import copy
import re
from collections import Counter, defaultdict
from datetime import datetime

TIER = {"major": 5.0, "s": 2.5, "a": 1.0}
_EV_DATES = []          # historyEvents' dates (build/history.py), for each player's rating at the end of a year
POTM_MIN_MAPS = 8
NEW_FROM = 2026            # the extra awards start this year
AWARD_MIN_MAPS = 25        # rating awards
SHORTLIST = 5              # Match of the Year nominees

PLAYER_AWARDS = (("poy", "Player of the Year"), ("rookie", "Rookie of the Year"), ("improved", "Most Improved Player"),
                 ("awp", "AWPer of the Year"), ("igl", "IGL of the Year"), ("rating", "Highest-Rated Player"),
                 ("clutch", "Clutch Player of the Year"), ("earner", "Top Earner of the Year"))


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def placement_points(rank):
    return (100 if rank == 1 else 70 if rank == 2 else 45 if rank <= 4 else 25 if rank <= 8 else 12 if rank <= 12
            else 7 if rank <= 16 else 5 if rank <= 24 else 3 if rank <= 32 else 2)


def _matches(tr):
    if tr.get("stages"):
        return [(f"{st['id']}-{m['i']}", m) for st in tr["stages"] for rd in st["rounds"] for m in rd["matches"]]
    return [(str(m.get("i")), m) for rd in tr.get("bracket", []) for m in rd["matches"]]


def _matches_r(tr):
    """Like _matches, with each match's round title."""
    if tr.get("stages"):
        return [(f"{st['id']}-{m['i']}", rd.get("title") or rd.get("name") or "", m)
                for st in tr["stages"] for rd in st["rounds"] for m in rd["matches"]]
    return [(str(m.get("i")), rd.get("title") or rd.get("name") or "", m) for rd in tr.get("bracket", []) for m in rd["matches"]]


def _short(tr):
    """Played in shorter maps than MR12 (Pistol Palace)."""
    return (tr.get("rules") or {}).get("maxRounds", 24) < 24


def _rating(pl, R):
    return (0.44 * (pl.get("k", 0) / R / 0.707) + 0.25 * ((R - pl.get("d", 0)) / R / 0.293)
            + 0.24 * (pl.get("score", 0) / R / 1.793) + 0.07 * (pl.get("a", 0) / R / 0.108))


def _seed(p, year):
    if year >= 2026:
        return p.get("ratingPoints") or 1150
    if _EV_DATES:                      # their Rating Points after their last map of that year; 1150 before their first
        last = None
        for e, pts, *_ in p.get("rh") or []:
            if 0 <= e < len(_EV_DATES) and _EV_DATES[e] and _EV_DATES[e] < f"{year + 1}":
                last = pts
        return last or 1150
    rh = p.get("rh") or []
    if rh and rh[0][4] == "S":
        return rh[0][1]
    return p.get("ratingPoints") or 1150


def _mult(tr, year):
    return tr.get("pointsMult") if year >= 2026 and tr.get("pointsMult") else TIER.get(tr["tier"], 1.0)


def _year(tr):
    """The year an event counts for: when its final was played (build/tournaments.py event_year)."""
    return str(tr.get("year") or tr.get("date") or "")[:4]


def _year_events(tournaments, year):
    return [t for t in tournaments if _year(t) == str(year) and t.get("champion")]


def year_list(tournaments, by_slug, year):
    """[slug] best first, plus {teamSlug: points} for the year."""
    score, team_pts = year_scores(tournaments, by_slug, year)
    ranked = sorted(score, key=lambda s: -(score[s] * (_seed(by_slug[s], year) / 1150) ** 1.5))
    return ranked, team_pts


def year_scores(tournaments, by_slug, year):
    """{slug: placement points earned with their teams}, {teamSlug: points} for the year."""
    evs = _year_events(tournaments, year)
    count = Counter((pl["slug"], _norm(r["team"])) for t in evs for r in t.get("attending", []) for pl in r["players"] if pl.get("slug"))
    score, team_pts = defaultdict(float), defaultdict(float)
    for tr in evs:
        mult = _mult(tr, year)
        chosen = {}
        for r in tr.get("attending", []):
            for pl in r["players"]:
                s = pl.get("slug")
                if s and (s not in chosen or count[(s, _norm(r["team"]))] > count[(s, _norm(chosen[s]["team"]))]):
                    chosen[s] = r
        stl = tr.get("finalStandings") or tr.get("standings") or []
        rank = {}
        for x in stl:
            rank[_norm(x.get("name") or x.get("team"))] = x.get("rank")
            if x.get("teamSlug"):
                rank[x["teamSlug"]] = x.get("rank")
                if x.get("rank"):
                    team_pts[x["teamSlug"]] += placement_points(x["rank"]) * mult
        for r in tr.get("attending", []):
            rk = rank.get(r.get("teamSlug")) or rank.get(_norm(r["team"]))
            if not rk:
                continue
            for pl in r["players"]:
                if pl.get("slug") in by_slug and chosen.get(pl["slug"]) is r:
                    score[pl["slug"]] += placement_points(rk) * mult
    return score, team_pts


def _countdown(articles, year, by_slug):
    """{rank: slug} from the year's published Top 20 countdown articles. An article may use a former name."""
    by_name = {}
    for s, p in by_slug.items():
        for nm in [p["name"]] + list(p.get("aka") or []):
            by_name.setdefault(_norm(nm), s)
    out = {}
    for a in articles:
        m = re.match(rf"top-20-players-{year}-(\d{{2}})-", a.get("slug", ""))
        nm = re.search(r"#\d+ (.+)$", a.get("title", ""))
        s = by_name.get(_norm(nm.group(1))) if m and nm else None
        if s:
            out[int(m.group(1))] = s
    return out


def best_upset(tournaments, year):
    best = None
    for tr in tournaments:
        if _year(tr) != str(year) or not tr.get("champion") or _short(tr):   # MR1: coin flips
            continue
        for ref, m in _matches(tr):
            if m.get("w") not in (1, 2) or "(bye)" in (m.get("a"), m.get("b")):
                continue
            pa = m.get("odds") if m.get("odds") is not None else m.get("tE")
            if pa is None:
                continue
            chance = pa if m["w"] == 1 else 1 - pa
            if best is None or chance < best["chance"]:
                win, lose = (m["a"], m["b"]) if m["w"] == 1 else (m["b"], m["a"])
                sw, sl = (m.get("sa"), m.get("sb")) if m["w"] == 1 else (m.get("sb"), m.get("sa"))
                best = {"chance": round(chance, 3), "winner": win, "loser": lose, "score": f"{sw}-{sl}" if sw is not None else "",
                        "winnerSlug": m.get("aTeam") if m["w"] == 1 else m.get("bTeam"),
                        "loserSlug": m.get("bTeam") if m["w"] == 1 else m.get("aTeam"),
                        "event": tr["name"], "slug": tr["slug"], "ref": ref}
    return best


# ---------------- the 2026+ awards ----------------
def stat_awards(tournaments, by_slug, year, pts):
    """AWPer / IGL of the Year, Highest-Rated Player and Clutch Player from the year's recorded scoreboards.
    pts: {slug: placement points earned that year} (year_scores), for IGL of the Year."""
    agg = defaultdict(lambda: {"maps": 0, "rt": 0.0, "cl": [0, 0, 0, 0, 0], "team": "", "won": 0, "dec": 0, "mate": 0.0, "mn": 0})
    for tr in tournaments:
        if _year(tr) != str(year) or _short(tr):
            continue
        for _, m in _matches(tr):
            for mp in (m.get("stats") or {}).get("maps") or []:
                sa, sb = mp.get("scoreA") or 0, mp.get("scoreB") or 0
                R = sa + sb
                if not R:
                    continue
                lines = mp.get("players", [])
                for pl in lines:
                    s = pl.get("slug")
                    if s not in by_slug:
                        continue
                    a = agg[s]
                    a["maps"] += 1
                    a["rt"] += _rating(pl, R)
                    a["team"] = pl.get("team") or a["team"]
                    for i in range(5):
                        a["cl"][i] += int(pl.get(f"c{i + 1}") or 0)
                    tk = _norm(pl.get("team"))
                    if sa != sb:
                        a["dec"] += 1
                        a["won"] += (sa > sb) == (tk == _norm(m.get("a")))
                    for q in lines:
                        if q is not pl and _norm(q.get("team")) == tk:
                            a["mate"] += _rating(q, R)
                            a["mn"] += 1
    out = {}

    def best(key, ok):
        pool = [(a["rt"] / a["maps"], a["maps"], s) for s, a in agg.items() if a["maps"] >= AWARD_MIN_MAPS and ok(by_slug[s])]
        if pool:
            r, n, s = max(pool)
            out[key] = {"slug": s, "name": by_slug[s]["name"], "team": by_slug[s].get("team") or agg[s]["team"], "rating": round(r, 2), "maps": n}
    best("rating", lambda p: True)
    best("awp", lambda p: "awp" in (p.get("role") or "").lower())
    # IGL of the Year: results, maps won and how the team plays around them; the caller's own rating doesn't count
    igls = {s: (pts.get(s, 0.0), a["won"] / a["dec"] if a["dec"] else 0.0, a["mate"] / a["mn"] if a["mn"] else 0.0)
            for s, a in agg.items() if a["maps"] >= AWARD_MIN_MAPS and "igl" in (by_slug[s].get("role") or "").lower()}
    if igls:
        top = [max(v[i] for v in igls.values()) or 1.0 for i in range(3)]
        sc = {s: 0.5 * v[0] / top[0] + 0.25 * v[1] / top[1] + 0.25 * v[2] / top[2] for s, v in igls.items()}
        s = max(sc, key=lambda k: (sc[k], k))
        p_, w_, m_ = igls[s]
        out["igl"] = {"slug": s, "name": by_slug[s]["name"], "team": by_slug[s].get("team") or agg[s]["team"],
                      "pts": round(p_), "winRate": round(w_, 3), "mates": round(m_, 2), "maps": agg[s]["maps"],
                      "rating": round(agg[s]["rt"] / agg[s]["maps"], 2)}
    cl = [(sum(a["cl"]), sum((i + 1) * c for i, c in enumerate(a["cl"])), s) for s, a in agg.items() if sum(a["cl"])]
    if cl:
        tot, _, s = max(cl)
        out["clutch"] = {"slug": s, "name": by_slug[s]["name"], "team": by_slug[s].get("team") or agg[s]["team"], "total": tot,
                         "bySize": agg[s]["cl"], "maps": agg[s]["maps"]}
    return out


def top_earner(tournaments, by_slug, year):
    best, paid = None, {t["slug"] for t in tournaments if _year(t) == str(year)}
    for s, p in by_slug.items():
        hs = [h for h in p.get("prizeHistory") or [] if h.get("slug") in paid]
        amt = sum(h.get("amount") or 0 for h in hs)
        if amt and (best is None or amt > best[0]):
            best = (amt, len(hs), s)
    if not best:
        return None
    amt, n, s = best
    return {"slug": s, "name": by_slug[s]["name"], "team": by_slug[s].get("team") or "", "amount": amt, "events": n}


def origin_year(origin, tournaments):
    """The year a team turned pro, from its origin note ("BPL Challengers Stage 2026 champion", "Maigo's Rookie Roulette")."""
    m = re.search(r"\b(20\d\d)\b", origin or "")
    if m:
        return int(m.group(1))
    k = _norm(origin)
    if not k:
        return None
    names = sorted(((_norm(t["name"]), int(_year(t))) for t in tournaments if t.get("date")), key=lambda x: -len(x[0]))
    return next((y for n, y in names if n and n in k), None)


def breakout_team(tournaments, teams, team_pts, year):
    cands = [(team_pts.get(t["slug"], 0), t["slug"], t["name"]) for t in teams
             if not t.get("provisional") and origin_year(t.get("origin"), tournaments) == year]
    cands = [c for c in cands if c[0] > 0]
    if not cands:
        return None
    pts, slug, name = max(cands)
    return {"slug": slug, "name": name, "pts": round(pts)}


def cinderella(tournaments, year):
    """The lowest seed to finish in the top 4 of an event with 8+ teams: biggest seed / finish, then tier, then field."""
    best = None
    for tr in _year_events(tournaments, year):
        seeds = tr.get("seeds") or {}
        if tr.get("noHonors") or not seeds:
            continue
        field = len(set(seeds.values()))
        if field < 8:
            continue
        for x in tr.get("finalStandings") or tr.get("standings") or []:
            rk = x.get("rank")
            sd = seeds.get(x.get("teamSlug") or "") or seeds.get(x.get("name") or "")
            if not rk or not sd or rk > 4 or sd < rk + 4:
                continue
            key = (sd / rk, _mult(tr, year), field)
            if best is None or key > best[0]:
                best = (key, {"name": x.get("name"), "slug": x.get("teamSlug"), "seed": sd, "field": field, "rank": rk,
                              "finish": x.get("result") or f"#{rk}", "event": tr["name"], "eventSlug": tr["slug"]})
    return best[1] if best else None


def _round_weight(title):
    t = (title or "").strip().lower()
    if "third" in t or "3rd" in t:
        return 1.0
    if "grand final" in t or t in ("final", "finals"):
        return 3.0
    if "semi" in t:
        return 2.0
    if "quarter" in t:
        return 1.5
    return 1.0


def _ot_periods(hi, lo):
    return 0 if lo < 12 or hi == lo else max(1, round((hi - 13) / 3.0))


def match_candidates(tournaments, year):
    """Every recorded series of the year, scored for Match of the Year (best first)."""
    out = []
    for tr in _year_events(tournaments, year):
        if _short(tr):
            continue
        mult = _mult(tr, year)
        for ref, title, m in _matches_r(tr):
            title = m.get("plt") or title                 # a third-place match sits in the final's round
            maps = [mp for mp in (m.get("stats") or {}).get("maps") or [] if (mp.get("scoreA") or 0) + (mp.get("scoreB") or 0)]
            if m.get("w") not in (1, 2) or not maps or "(bye)" in (m.get("a"), m.get("b")):
                continue
            bo = m.get("bo") or len(maps)
            lost_maps = sum(1 for mp in maps if mp.get("scoreA") != mp.get("scoreB") and (mp["scoreA"] > mp["scoreB"]) != (m["w"] == 1))
            full = bo > 1 and lost_maps == bo // 2
            last = maps[-1]
            hi, lo = max(last["scoreA"], last["scoreB"]), min(last["scoreA"], last["scoreB"])
            ot = _ot_periods(hi, lo)
            pa = m.get("odds") if m.get("odds") is not None else m.get("tE")
            chance = None if pa is None else (pa if m["w"] == 1 else 1 - pa)
            score = (mult * _round_weight(title) * (1.6 if full else 1.0) * (1 + 0.5 * ot) * 6.0 / (4 + hi - lo)
                     * (1 + max(0.0, 0.5 - chance) if chance is not None else 1.0))
            out.append({"slug": tr["slug"], "ref": ref, "event": tr["name"], "round": title,
                        "a": m.get("a"), "b": m.get("b"), "sa": m.get("sa"), "sb": m.get("sb"), "w": m["w"],
                        "aSlug": m.get("aTeam"), "bSlug": m.get("bTeam"), "ot": sum(_ot_periods(max(mp["scoreA"], mp["scoreB"]), min(mp["scoreA"], mp["scoreB"])) for mp in maps),
                        "maps": [f"{mp.get('map') or 'Map'} {mp['scoreA']}-{mp['scoreB']}" for mp in maps],
                        "score": round(score, 2)})
    out.sort(key=lambda x: -x["score"])
    return out


def new_awards(tournaments, by_slug, teams, team_pts, year):
    aw = stat_awards(tournaments, by_slug, year, year_scores(tournaments, by_slug, year)[0])
    for key, val in (("earner", top_earner(tournaments, by_slug, year)), ("breakout", breakout_team(tournaments, teams, team_pts, year)),
                     ("cinderella", cinderella(tournaments, year))):
        if val:
            aw[key] = val
    cands = match_candidates(tournaments, year)
    if cands:
        aw["matchShortlist"] = cands[:SHORTLIST]
        aw["match"] = dict(cands[0])
    return aw


def player_of_month(tournaments, by_slug):
    agg = defaultdict(lambda: defaultdict(lambda: {"maps": 0, "rt": 0.0, "team": ""}))
    for tr in tournaments:
        if tr.get("playerStats") is False or _short(tr):   # MR1 (Pistol Palace): 2-round ratings would swamp a month
            continue
        for _, m in _matches(tr):
            maps = (m.get("stats") or {}).get("maps") or []
            if not maps:
                continue
            when = datetime.fromtimestamp(m["ts"]).strftime("%Y-%m") if m.get("ts") else (tr.get("date") or "")[:7]
            if not when:
                continue
            for mp in maps:
                R = (mp.get("scoreA") or 0) + (mp.get("scoreB") or 0)
                if not R:
                    continue
                for pl in mp.get("players", []):
                    s = pl.get("slug")
                    if s in by_slug:
                        a = agg[when][s]
                        a["maps"] += 1; a["rt"] += _rating(pl, R); a["team"] = pl.get("team") or a["team"]
    out = []
    for month in sorted(agg):
        pool = {s: a for s, a in agg[month].items() if a["maps"] >= POTM_MIN_MAPS}
        if not pool:
            continue
        s, a = max(pool.items(), key=lambda kv: kv[1]["rt"] / kv[1]["maps"])
        p = by_slug[s]
        out.append({"month": month, "slug": s, "name": p["name"], "iso": p.get("iso", ""), "team": a["team"],
                    "rating": round(a["rt"] / a["maps"], 2), "maps": a["maps"]})
    return out


def run(tournaments, players, teams, articles, history_events=None, fixed=None):
    """fixed: {"2026": {...}} = a year's winners decided earlier (the release queue), shown once its #1 article is out."""
    global _EV_DATES
    _EV_DATES = [e[2] if len(e) > 2 else "" for e in history_events or []]
    by_slug = {p["slug"]: p for p in players}
    team_by = {t["slug"]: t for t in teams}
    for p in players:
        p.pop("awards", None)
    for t in teams:
        t.pop("awards", None)
    def give(slug, award, year):
        if slug in by_slug:
            by_slug[slug].setdefault("awards", []).append({"award": award, "year": year})
    def give_team(slug, award, year, link=None):
        if slug in team_by:
            team_by[slug].setdefault("awards", []).append({"award": award, "year": year, **({"link": link} if link else {})})

    debut = {}
    for tr in tournaments:
        y = _year(tr)
        for r in tr.get("attending", []):
            for pl in r["players"]:
                if pl.get("slug") and y and (pl["slug"] not in debut or y < debut[pl["slug"]]):
                    debut[pl["slug"]] = y
    years = sorted({int(_year(t)) for t in tournaments if t.get("date") and t.get("champion")})
    out, prev_rank, lists = {}, {}, {}
    for y in years:
        top20 = _countdown(articles, y, by_slug) if y >= 2026 else {}
        if y >= 2026 and 1 not in top20:             # announced with the countdown's #1, not before
            continue
        ranked, team_pts = year_list(tournaments, by_slug, y)
        if not ranked:
            continue
        if top20:                                    # the countdown is the year's list; the formula only orders the rest
            ranked = [top20[r] for r in sorted(top20)] + [s for s in ranked if s not in top20.values()]
        rank = {s: i + 1 for i, s in enumerate(ranked)}
        lists[y] = ranked[:20]
        aw = {}
        poy = ranked[0]
        aw["poy"] = {"slug": poy, "name": by_slug[poy]["name"]}
        rook = next((s for s in ranked if debut.get(s) == str(y)), None) if y != years[0] else None   # year one: everyone debuted
        if rook:
            aw["rookie"] = {"slug": rook, "name": by_slug[rook]["name"], "rank": rank[rook]}
        if prev_rank:
            cands = [(prev_rank[s] - rank[s], s) for s in ranked[:20] if s in prev_rank and prev_rank[s] > rank[s]]
            if cands:
                gain, s = max(cands)
                aw["improved"] = {"slug": s, "name": by_slug[s]["name"], "from": prev_rank[s], "to": rank[s]}
        if team_pts:
            ts = max(team_pts, key=team_pts.get)
            if ts in team_by:
                aw["team"] = {"slug": ts, "name": team_by[ts]["name"], "pts": round(team_pts[ts])}
        up = best_upset(tournaments, y)
        if up:
            aw["upset"] = up
        if y >= NEW_FROM:
            aw.update(new_awards(tournaments, by_slug, teams, team_pts, y))
            if (fixed or {}).get(str(y)):
                aw = {**copy.deepcopy(fixed[str(y)]), "poy": aw["poy"]}
        out[str(y)] = aw
        for key, label in PLAYER_AWARDS:
            if key in aw:
                give(aw[key]["slug"], label, y)
        if y >= NEW_FROM:                            # team pages show their awards from 2026
            if aw.get("team"):
                give_team(aw["team"]["slug"], "Team of the Year", y)
            if aw.get("breakout"):
                give_team(aw["breakout"]["slug"], "Breakout Team of the Year", y)
            if aw.get("cinderella"):
                give_team(aw["cinderella"].get("slug"), "Cinderella Run", y, f"#/tournament/{aw['cinderella']['eventSlug']}")
            if aw.get("upset"):
                give_team(aw["upset"].get("winnerSlug"), "Best Upset", y, f"#/match/{aw['upset']['slug']}/{aw['upset']['ref']}")
            if aw.get("match"):
                for s in sorted({aw["match"].get("aSlug"), aw["match"].get("bSlug")} - {None}):
                    give_team(s, "Match of the Year", y, f"#/match/{aw['match']['slug']}/{aw['match']['ref']}")
        prev_rank = rank
    potm = player_of_month(tournaments, by_slug)
    for x in potm:
        give(x["slug"], "Player of the Month", x["month"])
    # Top 20 Players of the Year: every listed player gets their placing. Up to 2025 the formula's top 20, linking to
    # the countdown article that names them at that place (none yet while the articles are being rewritten); from
    # 2026 the published countdown articles. The #1 already holds Player of the Year, so no second chip for it.
    by_name = {}
    for p in players:
        for nm in [p["name"]] + list(p.get("aka") or []):
            by_name.setdefault(_norm(nm), p["slug"])
    placings, article_at = [], {}
    for a in articles:
        m = re.match(r"top-20-players-(\d{4})-(\d{2})-", a.get("slug", ""))
        nm = re.search(r"#\d+ (.+)$", a.get("title", ""))
        if not m or not nm:
            continue
        year, rank, slug = int(m.group(1)), int(m.group(2)), by_name.get(_norm(nm.group(1)))
        if not slug:
            continue
        article_at[(year, rank, slug)] = a["slug"]
        if year >= 2026:
            placings.append((year, rank, slug))
    for year, top in lists.items():
        if year <= 2025:
            placings += [(year, i + 1, s) for i, s in enumerate(top)]
    t20 = 0
    for year, rank, slug in sorted(placings):
        if rank == 1 and any(x["award"] == "Player of the Year" and x["year"] == year for x in by_slug[slug].get("awards", [])):
            continue
        chip = {"award": f"Top 20 Players of {year}", "year": year, "rank": rank}
        if (year, rank, slug) in article_at:
            chip["link"] = f"#/article/{article_at[(year, rank, slug)]}"
        by_slug[slug].setdefault("awards", []).append(chip)
        t20 += 1
    print(f"awards: {len(out)} years of awards, {len(potm)} Players of the Month, {t20} Top 20 placings")
    return {"yearAwards": out, "playerOfMonth": potm}
