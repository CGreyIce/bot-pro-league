"""Kill heatmaps (6 Nov 2026). Every kill the BPL Bots launcher recorded in BPL matches
(data/kills/<event slug>/<match ref>.json, filed by manual.save_kills) goes into one file per map
for the site's Heatmaps page, site/heatmaps/<Map>.json:

  {"map", "nav": {"areas": [[x1, y1, x2, y2, z]], "places": [[label, x, y]]},
   "events": [[slug, name]], "teams": [name], "players": [name], "weapons": [name],
   "kills": [[kx, ky, vx, vy, side, killer, victim, killer's team, victim's team, headshot, event, weapon, kz, vz]]}

side is the killer's (0 T, 1 CT); killer/victim/teams/event/weapon index the lists (-1: not a BPL
player of that match). The floor comes from data/heatmap_nav/<Map>.json (bpl-bots
tools/heatmap_nav.py, drawn from the map's nav, not Valve's radar images). site/heatmaps/index.json
lists the maps with their kill counts. Kept out of data.json: the page loads one map at a time.

Kill feeds keep the names a match was played under; players and teams are shown under today's names
(data/name_changes.json, data/team_changes.json), so a renamed player isn't split in two (26 Nov 2026)."""
import json
import os
import re
import unicodedata


def current_names(root):
    """(player, team): functions giving today's name for a name a kill feed recorded (unchanged if never renamed)."""
    def load(fname):
        try:
            return json.load(open(os.path.join(root, "data", fname), encoding="utf-8"))
        except (OSError, ValueError):
            return {}
    key = lambda s: re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", s or "").lower())
    pl = {key(k): v for k, v in load("name_changes.json").items()}
    tm = {key(k): v for k, v in load("team_changes.json").items()}
    return (lambda n: pl.get(key(n), n) if n else n), (lambda t: tm.get(key(t), t) if t else t)


DUELS = "duels.json"      # sits with the heatmaps, so publishing already treats it as a file the build writes


def player_duels(root, data):
    """site/heatmaps/duels.json (25 Dec 2026), for the Nemesis part of the player pages: who killed whom in the BPL's
    tournament matches. BPL Ranked and scrim kill feeds only name the killer, so they can't be in it.
      {"since": first event's date, "players": [slug], "maps": [recorded maps each played], "duels": [[i, j, i killed j, j killed i]]}
    Someone who isn't on the site today is left out."""
    key = lambda s: re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", s or "").lower())
    by = {}
    people = [p for pool in ("pro", "amateur", "solo") for p in (data.get("players") or {}).get(pool, [])]
    for p in people:
        by.setdefault(key(p["name"]), p["slug"])
    for p in people:
        for a in p.get("aka") or []:
            by.setdefault(key(a), p["slug"])
    for h in data.get("soloHumans") or []:
        by.setdefault(key(h["name"]), h["slug"])
    by.pop("", None)
    cur = current_names(root)[0]
    dates = {t.get("name", t["slug"]): t.get("date") or "" for t in data.get("tournaments") or []}
    slugs, pos, maps, duels, since = [], {}, [], {}, ""

    def at(name):
        slug = by.get(key(cur(name)))
        if slug and slug not in pos:
            pos[slug] = len(slugs)
            slugs.append(slug)
            maps.append(0)
        return pos.get(slug)

    for event, played in _tournament_kills(root, data.get("tournaments")):
        for mp in played:
            seen = set()
            for k in (mp or {}).get("kills") or []:
                a, b = at(k[2]), at(k[4])
                seen.update((a, b))
                if a is None or b is None or a == b:
                    continue
                d = duels.setdefault((min(a, b), max(a, b)), [0, 0])
                d[0 if a < b else 1] += 1
            for i in seen - {None}:
                maps[i] += 1
            if seen and dates.get(event) and (not since or dates[event] < since):
                since = dates[event]
    doc = {"since": since, "players": slugs, "maps": maps, "duels": [[i, j, *n] for (i, j), n in sorted(duels.items())]}
    os.makedirs(os.path.join(root, "site", "heatmaps"), exist_ok=True)
    with open(os.path.join(root, "site", "heatmaps", DUELS), "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
    return doc


def build(root, tournaments):
    kdir = os.path.join(root, "data", "kills")
    ndir = os.path.join(root, "data", "heatmap_nav")
    out = os.path.join(root, "site", "heatmaps")
    names = {t["slug"]: t.get("name", t["slug"]) for t in tournaments or []}
    cur, cur_team = current_names(root)
    per = {}

    def index(lst, pos, key):
        if not key:
            return -1
        if key not in pos:
            pos[key] = len(lst)
            lst.append(key)
        return pos[key]

    for slug in sorted(os.listdir(kdir)) if os.path.isdir(kdir) else []:
        sdir = os.path.join(kdir, slug)
        if not os.path.isdir(sdir):
            continue
        for fn in sorted(os.listdir(sdir)):
            if not fn.endswith(".json"):
                continue
            try:
                maps = json.load(open(os.path.join(sdir, fn), encoding="utf-8")).get("maps", [])
            except (OSError, ValueError):
                continue
            for mp in maps:
                name = (mp.get("map") or "").strip()
                if not name or not mp.get("kills"):
                    continue
                e = per.setdefault(name, {"events": [], "teams": [], "players": [], "weapons": [], "kills": [],
                                          "_ev": {}, "_t": {}, "_p": {}, "_w": {}})
                ev = e["_ev"].get(slug)
                if ev is None:
                    ev = e["_ev"][slug] = len(e["events"])
                    e["events"].append([slug, names.get(slug, slug)])
                for k in mp["kills"]:
                    try:
                        r, side, kn, kt, vn, vt, kx, ky, kz, vx, vy, vz, wpn, hs = k[:14]
                    except ValueError:
                        continue
                    kn, vn, kt, vt = cur(kn), cur(vn), cur_team(kt), cur_team(vt)
                    e["kills"].append([int(kx), int(ky), int(vx), int(vy), 1 if side == "CT" else 0,
                                       index(e["players"], e["_p"], kn), index(e["players"], e["_p"], vn),
                                       index(e["teams"], e["_t"], kt), index(e["teams"], e["_t"], vt),
                                       1 if hs else 0, ev, index(e["weapons"], e["_w"], wpn), int(kz), int(vz)])

    os.makedirs(out, exist_ok=True)
    written = set()
    listing = []
    for name, e in sorted(per.items()):
        try:
            nav = json.load(open(os.path.join(ndir, name + ".json"), encoding="utf-8"))
        except (OSError, ValueError):
            nav = {"areas": [], "places": []}
        doc = {"map": name, "nav": {"areas": nav.get("areas", []), "places": nav.get("places", [])},
               **{k: v for k, v in e.items() if not k.startswith("_")}}
        fn = name + ".json"
        with open(os.path.join(out, fn), "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
        written.add(fn)
        listing.append({"map": name, "kills": len(e["kills"]), "file": fn})
    for fn in os.listdir(out):                       # a map whose kills are all gone
        if fn.endswith(".json") and fn not in ("index.json", DUELS) and fn not in written:
            os.remove(os.path.join(out, fn))
    with open(os.path.join(out, "index.json"), "w", encoding="utf-8") as f:
        json.dump({"maps": listing}, f, separators=(",", ":"))
    weapon_records(root, tournaments)
    return listing


# ---- weapon records (Records tab, site/weapons.json): who got the kills with what, from the same kill feed ----
WEAPON_NAMES = {"ak47": "AK-47", "m4a1": "M4A4", "m4a1_silencer": "M4A1-S", "awp": "AWP", "ssg08": "SSG 08", "aug": "AUG", "sg556": "SG 553",
                "galilar": "Galil AR", "famas": "FAMAS", "glock": "Glock-18", "hkp2000": "P2000", "usp_silencer": "USP-S", "usp_silencer_off": "USP-S",
                "p250": "P250", "deagle": "Desert Eagle", "fiveseven": "Five-SeveN", "tec9": "Tec-9", "cz75a": "CZ75-Auto", "elite": "Dual Berettas",
                "revolver": "R8 Revolver", "mac10": "MAC-10", "mp9": "MP9", "mp7": "MP7", "mp5sd": "MP5-SD", "ump45": "UMP-45", "p90": "P90", "bizon": "PP-Bizon",
                "nova": "Nova", "xm1014": "XM1014", "sawedoff": "Sawed-Off", "mag7": "MAG-7", "negev": "Negev", "m249": "M249", "scar20": "SCAR-20", "g3sg1": "G3SG1",
                "hegrenade": "HE Grenade", "inferno": "Fire", "taser": "Zeus x27", "knife_t": "Knife", "knife": "Knife"}
_PISTOLS = {"glock", "hkp2000", "usp_silencer", "usp_silencer_off", "p250", "deagle", "fiveseven", "tec9", "cz75a", "elite", "revolver"}
_GROUPS = [("AK-47", {"ak47"}), ("M4", {"m4a1", "m4a1_silencer"}), ("AWP", {"awp"}), ("Scout", {"ssg08"}), ("AUG & SG", {"aug", "sg556"}),
           ("SMGs", {"mac10", "mp9", "mp7", "mp5sd", "ump45", "p90", "bizon"}), ("Pistols", _PISTOLS), ("Desert Eagle", {"deagle"}),
           ("Grenades", {"hegrenade", "inferno", "molotov", "incgrenade", "flashbang", "smokegrenade", "decoy"})]
PISTOL_ROUNDS = {0, 12}       # MR12: the first round of each half (the feed counts rounds from 0)


def _groups_of(wpn, rnd):
    out = [g for g, ws in _GROUPS if wpn in ws]
    if wpn.startswith("knife") or wpn == "bayonet":
        out.append("Knife")
    if rnd in PISTOL_ROUNDS:
        out.append("Pistol Rounds")
    return out


def _tournament_kills(root, tournaments):
    """(event name, maps) for every BPL match with a kill feed (data/kills/<event slug>/<ref>.json), in file order."""
    kdir = os.path.join(root, "data", "kills")
    names = {t["slug"]: t.get("name", t["slug"]) for t in tournaments or []}
    off = {t["slug"] for t in tournaments or [] if t.get("playerStats") is False}   # team results only: no records
    # MR1 (Pistol Palace): its kills count for the weapon totals, but no single-map hauls from a 2-round map
    short = {t["slug"] for t in tournaments or [] if (t.get("rules") or {}).get("maxRounds", 24) < 24}
    for slug in sorted(os.listdir(kdir)) if os.path.isdir(kdir) else []:
        sdir = os.path.join(kdir, slug)
        if not os.path.isdir(sdir) or slug in off:
            continue
        for fn in sorted(os.listdir(sdir)):
            if fn.endswith(".json"):
                try:
                    maps = json.load(open(os.path.join(sdir, fn), encoding="utf-8")).get("maps", [])
                    for mp in maps if slug in short else []:
                        if isinstance(mp, dict):
                            mp["noHaul"] = True
                    yield names.get(slug, slug), maps
                except (OSError, ValueError):
                    continue


def _side_kills(root, folder, fallback):
    """(label, maps) for each scrim / solo game kill feed BPL Bots saved (data/kills_scrims, data/kills_solo; 21 Nov 2026):
    {"event", "date", "maps": [{"map", "kills": [[round, killer, weapon, headshot]]}]}. Never read by the heatmaps."""
    d = os.path.join(root, "data", folder)
    for fn in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        if fn.endswith(".json"):
            try:
                doc = json.load(open(os.path.join(d, fn), encoding="utf-8"))
            except (OSError, ValueError):
                continue
            # BPL Ranked was called Solo Queue until 25 Dec 2026: older files (and older BPL Bots) say so in their label
            yield re.sub(r"^Solo Queue\b", "Ranked", doc.get("event") or fallback), doc.get("maps", [])


def _deathmatch_kills(root):
    """(label, maps) for each deathmatch (build/deathmatch.py): its kills are counts per gun, turned back into kills here.
    Its "round" is one that's no pistol round."""
    import deathmatch
    for g in deathmatch.games(root):
        kills = [[1, x["name"], wpn, 1 if i < hs else 0] for x in g["players"] for wpn, (n, hs) in (x.get("w") or {}).items() for i in range(n)]
        yield f"Deathmatch, {deathmatch.day(g)}", [{"map": deathmatch.map_name(g["map"]), "kills": kills}]


def _weapon_doc(sources, cur=lambda n: n):
    """{"maps", "kills", "weapons": [[name, kills, headshots]], "groups": {group: {"players": [[name, kills, headshots]], "maps":
    [[kills, name, map, event]]}}}: the top 50 players per group, and the top 15 single-map hauls. sources: (event, maps).
    A kill is a full kill-feed row (tournaments: [round, side, killer, ..., weapon, headshot]) or [round, killer, weapon, headshot]."""
    weapons, players, hauls, where = {}, {}, {}, {}
    n_maps = n_kills = 0
    for h, (event, maps) in enumerate(sources):
        for i, mp in enumerate(maps):
            if not mp.get("kills"):
                continue
            n_maps += 1
            where[(h, i)] = (mp.get("map") or "", event)
            for k in mp["kills"]:
                try:
                    if len(k) >= 14:
                        rnd, _, kn, _, _, _, _, _, _, _, _, _, wpn, hs = k[:14]
                    else:
                        rnd, kn, wpn, hs = k[:4]
                except (TypeError, ValueError):
                    continue
                if not kn or not wpn:
                    continue
                kn = cur(kn)                     # today's name (current_names)
                n_kills += 1
                hs = 1 if hs else 0
                w = weapons.setdefault(WEAPON_NAMES.get(wpn, wpn), [0, 0])
                w[0] += 1
                w[1] += hs
                for g in _groups_of(wpn, rnd):
                    p = players.setdefault(g, {}).setdefault(kn, [0, 0])
                    p[0] += 1
                    p[1] += hs
                    hg = hauls.setdefault(g, {})
                    if mp.get("noHaul"):                 # MR1 map (Pistol Palace): no single-map record
                        continue
                    key = (h, i, kn)
                    hg[key] = hg.get(key, 0) + 1
    groups = {}
    for g, ps in players.items():
        top = sorted(([n, v[0], v[1]] for n, v in ps.items()), key=lambda x: (-x[1], x[0].lower()))[:50]
        best = sorted(hauls[g].items(), key=lambda kv: (-kv[1], kv[0]))[:15]
        groups[g] = {"players": top, "maps": [[c, key[2], *where[key[:2]]] for key, c in best]}
    return {"maps": n_maps, "kills": n_kills, "groups": groups,
            "weapons": sorted(([n, v[0], v[1]] for n, v in weapons.items()), key=lambda x: -x[1])}


def weapon_records(root, tournaments):
    """site/weapons.json: the tournaments' weapon records at the top level (as before), plus "scrims", "solo" and "dm" (deathmatch), the same
    records from the scrims' and BPL Ranked games' kill feeds (Records > Weapons, 21 Nov 2026). Scrims and solo games
    never reach the heatmaps or anyone's stats: only this file reads their kills."""
    cur = current_names(root)[0]
    doc = _weapon_doc(_tournament_kills(root, tournaments), cur)
    doc["scrims"] = _weapon_doc(_side_kills(root, "kills_scrims", "Scrim"), cur)
    doc["solo"] = _weapon_doc(_side_kills(root, "kills_solo", "Ranked"), cur)
    doc["dm"] = _weapon_doc(_deathmatch_kills(root), cur)
    with open(os.path.join(root, "site", "weapons.json"), "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
    return doc


if __name__ == "__main__":
    # python build/heatmaps.py --weapons: site/weapons.json alone (BPL Bots runs it after a scrim, which doesn't rebuild
    # the site). The event names come from the last build's site/data.json.
    import sys
    if "--weapons" in sys.argv:
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        try:
            tours = json.load(open(os.path.join(root, "site", "data.json"), encoding="utf-8")).get("tournaments", [])
        except (OSError, ValueError):
            tours = []
        d = weapon_records(root, tours)
        print(f"weapons.json: {d['kills']} tournament kills, {d['scrims']['kills']} scrim kills, {d['solo']['kills']} BPL Ranked kills")
