#!/usr/bin/env python3
"""Deathmatch records for the site (28 Dec 2026, user): Records > Deathmatch, and a Deathmatch part under Records > Weapons.

BPL Bots saves every counted deathmatch (free for all) as one file, data/deathmatch/<id>.json:
  {"id", "map", "at" (ms), "time" (s), "done", "left", "players": [{"key": slug or "@name" for a person, "name", "human", "gain",
   "k", "d", "a", "hs", "ns" (AWP noscope kills), "wb" (wallbang kills), "best" (longest streak), "w": {weapon: [kills, headshots]}, "vs": [kills on each of the others, in this order]}]}
Points start at 1000 and are what the games add up to, the same sum BPL Bots does (lib/deathmatch.js ranking()). Nothing here
reaches BPL stats, ratings or rankings.

build() writes site/deathmatch.json, which the player leaderboard's Deathmatch tab (#/players/deathmatch) and the Records tab
fetch: "board", everyone who has played, best first (the player pages read theirs from it too, with their peak points and peak
rank), and ready-made record cards, each with its top 10. Runs with every full build, and by itself after a deathmatch (python build/deathmatch.py; with the weapon records).
"""
import datetime
import json
import os
import re
import unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
START = 1000
MIN_GAMES = 3          # for averages and percentages (fewer while nobody has played that many)
MIN_KILLS = 20         # for the best K/D in one game
MAPS = ["Dust2", "Mirage", "Inferno", "Cache", "Vertigo", "Anubis", "Ancient"]


def map_name(m):
    return re.sub(r"^de_", "", m or "").capitalize()


def day(g):
    # Malaysian time, like the rest of the site's dates
    t = datetime.datetime.fromtimestamp(g["at"] / 1000, datetime.timezone(datetime.timedelta(hours=8)))
    return t.strftime("%Y-%m-%d")


def games(root):
    """Every counted deathmatch, oldest first."""
    d = os.path.join(root, "data", "deathmatch")
    out = []
    for fn in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if not fn.endswith(".json"):
            continue
        try:
            g = json.load(open(os.path.join(d, fn), encoding="utf-8"))
        except (OSError, ValueError):
            print(f"deathmatch: {fn} can't be read, left out")
            continue
        if g.get("players"):
            out.append(g)
    return sorted(out, key=lambda g: (g["at"], g["id"]))


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", s or "").lower())


def _slug(s):
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", (s or "").lower())).strip("-")


def people(data):
    """who(key, name) -> (key today, name, link, team slug, team name, iso)"""
    by, aka = {}, {}
    teams = {t["name"]: t.get("slug") for k in ("amateurTeams", "teams") for t in data.get(k) or []}   # (most amateur teams have no page)
    for pool in ("pro", "amateur", "solo"):
        for p in (data.get("players") or {}).get(pool) or []:
            by.setdefault(p["slug"], p)
    for p in by.values():
        for a in p.get("aka") or []:
            if _slug(a) not in by:
                aka[_slug(a)] = p["slug"]
    humans = {}
    for h in data.get("soloHumans") or []:
        for n in [h["name"], *(h.get("ingame") or [])]:
            humans.setdefault(_norm(n), h)

    def who(key, name):
        if key.startswith("@"):
            h = humans.get(_norm(key))
            return ("@" + _norm(h["name"]), h["name"], f"#/human/{h['slug']}", None, "", h.get("iso") or "") if h else (key, name, None, None, "", "")
        key = aka.get(key, key)
        p = by.get(key)
        if not p:
            return key, name, None, None, "", ""
        team = p.get("team") or ""
        return key, p["name"], f"#/player/{key}", teams.get(team), team, p.get("iso") or ""
    return who


def build(root=ROOT, data=None):
    if data is None:
        data = json.load(open(os.path.join(root, "site", "data.json"), encoding="utf-8"))
    who = people(data)
    P, single, pairs, where = {}, [], {}, []
    place = lambda r: (-r["p"], -r["k"], r["name"].lower())      # the leaderboard's order
    n_kills = n_games_all = 0
    for g in games(root):
        n_games_all += 1
        at = f"{map_name(g['map'])} · {day(g)}"
        keys = []
        for x in g["players"]:
            key, name, href, tslug, team, iso = who(x["key"], x["name"])
            keys.append(key)
            r = P.setdefault(key, {"p": START, "peak": START, "peakAt": "", "peakDay": "", "rank": None, "rankDay": "", "g": 0, "k": 0, "d": 0, "a": 0, "hs": 0, "ns": 0, "wb": 0, "win": 0, "top3": 0, "knife": 0, "best": 0})
            r.update(name=name, href=href, team=team, tslug=tslug, iso=iso, human=key.startswith("@"))
        # places in a game: by kills, then fewest deaths. Only a game played to the end has a winner.
        order = sorted(range(len(keys)), key=lambda i: (-g["players"][i]["k"], g["players"][i]["d"]))
        for i, x in enumerate(g["players"]):
            key, r = keys[i], P[keys[i]]
            r["p"] = max(0, r["p"] + x["gain"])
            if r["p"] > r["peak"]:
                r["peak"], r["peakAt"], r["peakDay"] = r["p"], at, day(g)
            r["g"] += 1
            for f in ("k", "d", "a", "hs", "ns", "wb"):
                r[f] += x.get(f) or 0
            n_kills += x["k"]
            knife = ((x.get("w") or {}).get("knife") or [0])[0]
            r["knife"] += knife
            r["best"] = max(r["best"], x.get("best") or 0)
            if g.get("done"):
                r["win"] += x["k"] == g["players"][order[0]]["k"]
                r["top3"] += i in order[:3]
            single.append({"key": key, "at": at, "map": map_name(g["map"]), "k": x["k"], "d": x["d"], "a": x.get("a") or 0, "hs": x["hs"], "ns": x.get("ns") or 0, "wb": x.get("wb") or 0,
                           "gain": x["gain"], "loss": -x["gain"], "best": x.get("best") or 0, "knife": knife, "done": g.get("done")})
            for j, n in enumerate(x.get("vs") or []):
                if n and j < len(keys):
                    pairs[(key, keys[j])] = pairs.get((key, keys[j]), 0) + n
                    where.append((n, key, keys[j], at))
        # peak rank (29 Dec 2026, user: "their peak rank same as ranked but for deathmatch"): everyone's best place on the
        # leaderboard after any game, their own or somebody else's, with the day they first had it
        for i, r in enumerate(sorted(P.values(), key=place)):
            if r["rank"] is None or i + 1 < r["rank"]:
                r["rank"], r["rankDay"] = i + 1, day(g)

    need = min(MIN_GAMES, max((r["g"] for r in P.values()), default=0))
    enough = [r for r in P.values() if r["g"] >= need]
    mins = f"min {need} games" if need > 1 else ""
    cards = []

    def card(sec, title, rows, fmt=str, minimum="", least=1):
        """rows: (value, name, link, small print), best first when equal; a card needs a value of `least`"""
        rows = sorted((r for r in rows if r[0] >= least), key=lambda r: -r[0])
        if not rows:
            return
        tied = sum(1 for r in rows if r[0] == rows[0][0]) - 1
        cards.append({"sec": sec, "t": title, **({"min": minimum} if minimum else {}), "tied": tied,
                      "rows": [[n, h, fmt(v), round(v, 4), s] for v, n, h, s in rows[:10]]})

    career = lambda f, sub=lambda r: "", who_=None: [(f(r), r["name"], r["href"], sub(r)) for r in (who_ if who_ is not None else P.values())]
    n_games = lambda r: f"{r['g']} game{'s' if r['g'] != 1 else ''}"
    kd = lambda r: r["k"] / max(1, r["d"])
    two, pct = (lambda v: f"{v:.2f}"), (lambda v: f"{100 * v:.1f}%")
    record = lambda r: f"{r['k']}–{r['d']} in {n_games(r)}"
    card("Players", "Best Player", career(lambda r: r["p"], record), lambda v: f"{v} pts")
    card("Players", "Highest Points Ever", career(lambda r: r["peak"], lambda r: r["peakAt"], [r for r in P.values() if r["peak"] > START]), lambda v: f"{v} pts")
    card("Players", "Most Kills", career(lambda r: r["k"], n_games))
    card("Players", "Best K/D", career(kd, record, enough), two, mins, 0.01)
    card("Players", "Most Games Played", career(lambda r: r["g"], lambda r: f"{r['p']} pts"))
    card("Players", "Most Wins", career(lambda r: r["win"], n_games), lambda v: f"{v}×")
    card("Players", "Most Top 3 Finishes", career(lambda r: r["top3"], n_games), lambda v: f"{v}×")
    card("Players", "Most Kills per Game", career(lambda r: r["k"] / r["g"], n_games, enough), lambda v: f"{v:.1f}", mins, 0.01)
    card("Players", "Most Headshots", career(lambda r: r["hs"], lambda r: f"{pct(r['hs'] / max(1, r['k']))} of kills"))
    card("Players", "Best Headshot %", career(lambda r: r["hs"] / max(1, r["k"]), lambda r: f"{r['hs']} of {r['k']} kills", [r for r in enough if r["k"] >= MIN_KILLS]), pct, mins, 0.01)
    card("Players", "Most Assists", career(lambda r: r["a"], n_games))
    card("Players", "Most AWP Noscopes", career(lambda r: r["ns"], n_games))
    card("Players", "Most Wallbang Kills", career(lambda r: r["wb"], n_games))
    card("Players", "Most Knife Kills", career(lambda r: r["knife"], n_games))
    card("Players", "Most Kills on One Player", [(n, P[a]["name"], P[a]["href"], f"against {P[b]['name']}") for (a, b), n in pairs.items()], lambda v: f"{v}×")
    card("Players", "Most Deaths", career(lambda r: r["d"], n_games))

    one = lambda f, sub=lambda s: s["at"], rows=None: [(f(s), P[s["key"]]["name"], P[s["key"]]["href"], sub(s)) for s in (single if rows is None else rows)]
    line = lambda s: f"{s['k']}–{s['d']} · {s['at']}"
    card("In one game", "Most Kills in a Game", one(lambda s: s["k"], line))
    card("In one game", "Best K/D in a Game", one(lambda s: s["k"] / max(1, s["d"]), line, [s for s in single if s["k"] >= MIN_KILLS]), two, f"min {MIN_KILLS} kills", 0.01)
    card("In one game", "Most Points Won", one(lambda s: s["gain"], line), lambda v: f"+{v}")
    card("In one game", "Most Points Lost", one(lambda s: s["loss"], line), lambda v: f"−{v}")
    card("In one game", "Longest Kill Streak", one(lambda s: s["best"]), lambda v: f"{v} kills", least=2)
    card("In one game", "Most Headshots in a Game", one(lambda s: s["hs"], line))
    card("In one game", "Most Assists in a Game", one(lambda s: s["a"], line))
    card("In one game", "Most AWP Noscopes in a Game", one(lambda s: s["ns"], line))
    card("In one game", "Most Wallbang Kills in a Game", one(lambda s: s["wb"], line))
    card("In one game", "Most Knife Kills in a Game", one(lambda s: s["knife"], line))
    card("In one game", "Most Kills on One Player in a Game", [(n, P[a]["name"], P[a]["href"], f"against {P[b]['name']} · {at}") for n, a, b, at in where], lambda v: f"{v}×", least=2)
    card("In one game", "Most Deaths in a Game", one(lambda s: s["d"], line))
    for m in MAPS:
        card("On each map", f"Most Kills on {m}", one(lambda s: s["k"], line, [s for s in single if s["map"] == m]))

    teams = {}
    for r in P.values():
        if r["team"]:
            teams.setdefault(r["team"], []).append(r)
    t_rows = lambda f, sub, least=1: [(f(rs), t, f"#/team/{rs[0]['tslug']}" if rs[0]["tslug"] else None, sub(rs)) for t, rs in teams.items() if len(rs) >= least]
    names = lambda rs: ", ".join(r["name"] for r in sorted(rs, key=lambda r: -r["p"])[:5])
    card("Teams", "Best Team", t_rows(lambda rs: round(sum(r["p"] for r in rs) / len(rs)), names, 3), lambda v: f"{v} pts", "average points, min 3 of its players", 1)
    card("Teams", "Most Kills by a Team", t_rows(lambda rs: sum(r["k"] for r in rs), names))

    board = sorted(P.values(), key=place)
    doc = {"games": n_games_all, "kills": n_kills, "players": len(P), "cards": cards,
           "board": [[r["name"], r["href"], r["team"], r["iso"], r["p"], r["k"], r["d"], r["a"], r["hs"], r["g"], r["win"], r["human"],
                      r["ns"], r["wb"], r["knife"], r["best"], r["peak"], r["peakDay"], r["rank"], r["rankDay"]] for r in board]}
    with open(os.path.join(root, "site", "deathmatch.json"), "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
    return doc


if __name__ == "__main__":
    import heatmaps
    d = json.load(open(os.path.join(ROOT, "site", "data.json"), encoding="utf-8"))
    doc = build(ROOT, d)
    w = heatmaps.weapon_records(ROOT, d.get("tournaments") or [])
    print(f"deathmatch.json: {doc['games']} games, {doc['players']} players, {len(doc['cards'])} records; weapons.json: {w['dm']['kills']} deathmatch kills")
