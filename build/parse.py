#!/usr/bin/env python3
"""Bot Pro League — data pipeline.
Reads the raw Google-Sheet CSV exports, the roster .txt, the major-playoff grids
and the team-logo folder, normalizes everything into one dataset, computes a fresh
BPL Rating per player (normalized within each pool), and writes site/data.json.

Run:  python build/parse.py
Re-run any time the source data changes.
"""
import csv, hashlib, json, os, re, sys, time, unicodedata
from collections import defaultdict
from datetime import date as _date

# make stdout tolerant of unicode names on Windows consoles
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
SITE = os.path.join(ROOT, "site")
LOGO_DIR = os.path.join(ROOT, "assets", "teams")

# ---------- helpers ----------
def norm_key(s):
    """Loose key for matching names across sources (case/space/punct-insensitive)."""
    s = unicodedata.normalize("NFKD", s or "")
    return re.sub(r"[^a-z0-9]", "", s.lower())

def num(v, default=0.0):
    if v is None:
        return default
    v = str(v).strip().replace(",", "").replace("%", "")
    if v in ("", "-", "—", "N/A", "#DIV/0!"):
        return default
    try:
        return float(v)
    except ValueError:
        return default

def pct(v):
    return num(v) / 100.0

def read_csv(name):
    with open(os.path.join(DATA, name), encoding="utf-8") as f:
        return list(csv.reader(f))

def slug(s):
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", (s or "").lower())).strip("-")

# nationality -> ISO-3166 alpha-2 (for flag images)
COUNTRY_ISO = {
    "singapore":"sg","malaysia":"my","japan":"jp","philippines":"ph","phillipines":"ph",
    "ukraine":"ua","usa":"us","united states":"us","australia":"au","taiwan":"tw",
    "thailand":"th","germany":"de","indonesia":"id","united kingdom":"gb","uk":"gb",
    "france":"fr","netherlands":"nl","korea":"kr","south korea":"kr","canada":"ca",
    "new zealand":"nz","austria":"at","poland":"pl","finland":"fi","italy":"it",
    "belgium":"be","iceland":"is","sweden":"se","kazakhstan":"kz","hong kong":"hk",
    "brazil":"br","china":"cn","vietnam":"vn","india":"in","pakistan":"pk",
    "bosnia&herzegovina":"ba","bosnia and herzegovina":"ba","bosnia":"ba",
    "czechia":"cz","czech republic":"cz","greece":"gr","lithuania":"lt","norway":"no",
    "russia":"neutral","russian":"neutral","land of make believe":"neutral",  # neutral (flagless) flag
}
# ISO alpha-2 -> region label (for the region shown on a team profile)
REGION_BY_ISO = {
    "sg":"SEA","my":"SEA","ph":"SEA","id":"SEA","th":"SEA","vn":"SEA",
    "jp":"East Asia","kr":"East Asia","tw":"East Asia","hk":"East Asia","cn":"East Asia",
    "au":"Oceania","nz":"Oceania",
    "us":"North America","ca":"North America",
    "br":"South America",
    "gb":"Europe","fr":"Europe","de":"Europe","nl":"Europe","be":"Europe","at":"Europe",
    "pl":"Europe","fi":"Europe","it":"Europe","is":"Europe","se":"Europe","ua":"Europe",
    "ba":"Europe","cz":"Europe","gr":"Europe","lt":"Europe","no":"Europe",
    "kz":"Central Asia",
    "in":"South Asia","pk":"South Asia",
}
def team_region(isos, origin_iso=None):
    """A team's region from its players' countries: the region most of them come from, or
    "International" when no region has a majority (e.g. 2 SEA + 2 North America + 1 Oceania).
    Plurality ties resolve toward the origin country's region."""
    isos = [i for i in isos if i and i != "neutral"]
    if not isos:
        return ""
    reg_count = defaultdict(int)
    for i in isos:
        reg_count[REGION_BY_ISO.get(i, "Other")] += 1
    top = max(reg_count.values())
    if len(isos) >= 3 and top * 2 <= len(isos):
        return "International"
    tied = [r for r, c in reg_count.items() if c == top]
    oreg = REGION_BY_ISO.get(origin_iso, "Other") if origin_iso else None
    return oreg if oreg in tied else sorted(tied)[0]


def load_nat():
    d = {}
    path = os.path.join(DATA, "allplayer.txt")
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            parts = line.rstrip("\n").split("\t")
            nm = parts[0].strip()
            if not nm or nm.lower() == "player":
                continue
            nat = parts[1].strip() if len(parts) > 1 else ""
            d[norm_key(nm)] = {"nat": nat, "iso": COUNTRY_ISO.get(nat.lower(), "")}
    # manual overrides (data/player_nat.json: {name: country}) take precedence
    ov = os.path.join(DATA, "player_nat.json")
    if os.path.exists(ov):
        for nm, nat in json.load(open(ov, encoding="utf-8")).items():
            d[norm_key(nm)] = {"nat": nat, "iso": COUNTRY_ISO.get(nat.lower(), "")}
    return d

# ---------- team logos ----------
logo_files = [f for f in os.listdir(LOGO_DIR) if f.lower().endswith((".png", ".jpg", ".jpeg", ".webp"))]
logo_by_key = {norm_key(os.path.splitext(f)[0]): f for f in logo_files}
# manual aliases: sheet/team name -> logo file stem key
LOGO_ALIAS = {
    "entity": "ntt", "theগigarage": "gigarage", "thegigarage": "gigarage",
    "thenomads": "thenomads", "teamneverseen": "teamnsn", "newjade": "newjade",
    "settingsun": "settingsun", "division20": "div20", "caelumscala": "caelumscala",
    "bloomesports": "bloom", "99lives": "99lives",
}
def find_logo(team_name):
    k = norm_key(team_name)
    if k in logo_by_key:
        return "assets/teams/" + logo_by_key[k]
    ak = LOGO_ALIAS.get(k)
    if ak and ak in logo_by_key:
        return "assets/teams/" + logo_by_key[ak]
    # loose contains match
    for lk, f in logo_by_key.items():
        if lk and (lk in k or k in lk):
            return "assets/teams/" + f
    return None

# ---------- rating ----------
TIERS = [  # (min_rating_inclusive, tier name) — calibrated to the K=20 shrunk scale (~0.89..1.12, mean 1.00)
    (1.103, "Champion"), (1.081, "Grandmaster"), (1.055, "Master"),
    (1.029, "Diamond"), (1.012, "Emerald"), (0.994, "Platinum"),
    (0.969, "Gold"), (0.945, "Silver"), (0.918, "Bronze"), (0.0, "Iron"),
]
def tier_for(rating):
    for lo, name in TIERS:
        if rating >= lo:
            return name
    return "Iron"

# FACEIT-style Rating Points (ELO-like) derived from the shrunk rating, plus Level 1..10 from
# the points via FACEIT thresholds. Points is the public metric; Level is f(points).
def points_for(rating):
    if rating is None:
        return None
    return int(max(100, min(3500, round(1150 + (rating - 1.0) * 3900))))
_LEVEL_CUTS = [501, 751, 901, 1051, 1201, 1351, 1531, 1751, 2001]   # upper bound of L1..L9
def level_for(rating):
    pts = points_for(rating)
    if pts is None:
        return None
    for i, cut in enumerate(_LEVEL_CUTS):
        if pts < cut:
            return i + 1
    return 10

WEIGHTS = {"kdr": 0.40, "kpm": 0.30, "mvppm": 0.15, "apm": 0.10, "wr": 0.05}

_TIER_TOKEN = re.compile(r"\b(Champion|Grandmaster|Master|Diamond|Emerald|Platinum|Gold|Silver|Bronze|Iron)\b")
def refresh_bio_dynamics(pro, amateur, solo):
    """Keep the volatile parts of each hand-written bio in sync with the live FACEIT-style
    stats: tier language becomes 'Level N', rating values become 'N points', counting stats
    (kills/MVP/assists/deaths/K-D) track the live totals, and the 'highest-rated in the league'
    epithet follows the true combined #1 -- so a bio's ranking claim re-grades itself every
    build as ratings move. Pro & amateur are one leaderboard now, so legacy 'amateur/pro pool'
    wording is retired to 'league'. Runs each build."""
    def sync(p):
        bio = p.get("bio")
        if not bio:
            return
        ss = p.get("soloStats") or {}
        lvl = p.get("level") or ss.get("level")                            # fall back to BPL Ranked standing
        pts = p.get("ratingPoints") if p.get("ratingPoints") is not None else ss.get("ratingPoints")
        if lvl:
            new = re.sub(r"\b(?:Champion|Grandmaster|Master|Diamond|Emerald|Platinum|Gold|Silver|Bronze|Iron)-tier\b",
                         f"Level {lvl}", bio, count=1)                       # "Grandmaster-tier rifler" -> "Level 8 rifler"
            if new == bio:
                new = _TIER_TOKEN.sub(f"Level {lvl}", bio, count=1)         # standalone "Champion" -> "Level 8"
            bio = new
        if pts is not None:
            bio = re.sub(r"\b(at\s+)(?:1\.\d\d|0\.\d\d)\b", lambda m: m.group(1) + f"{pts} points", bio)   # "Level 8 at 1609 points"
            bio = re.sub(r"\b(?:1\.\d\d|0\.\d\d)\s+rating\b", f"{pts} points", bio)                         # "1.14 rating" -> "1609 points"
        # live counting stats so hard numbers in the prose never go stale (kills / MVP / assists / deaths / K-D)
        kills, mvp, assists, deaths, kdr = p["kills"], p["mvp"], p["assists"], p["deaths"], p["kdr"]
        if not p.get("maps") and ss:            # unranked in the main pool -> use BPL Ranked figures
            kills, mvp = ss.get("kills", kills), ss.get("mvp", mvp)
            assists, deaths, kdr = ss.get("assists", assists), ss.get("deaths", deaths), ss.get("kdr", kdr)
        bio = re.sub(r"\b\d+(\s+career)?\s+kills\b", lambda m: f"{kills}{m.group(1) or ''} kills", bio)     # "535 kills" -> "683 kills"
        bio = re.sub(r"\b\d+\s+MVP\b", f"{mvp} MVP", bio)                                                   # "90 MVP rounds" -> "121 MVP rounds"
        bio = re.sub(r"\b\d+\s+assists\b", f"{assists} assists", bio)
        bio = re.sub(r"\b\d+\s+deaths\b", f"{deaths} deaths", bio)
        bio = re.sub(r"\b\d\.\d+\s+K/D\b", f"{kdr:.2f} K/D", bio)                                           # "1.14 K/D" -> live K/D
        # pro & amateur are now one combined leaderboard -> retire the old "pool" wording
        bio = (bio.replace("amateur pool", "league").replace("pro pool", "league")
                  .replace("the pool's", "the league's"))
        p["bio"] = bio
    for pool in (pro, amateur, solo):
        for p in pool:
            sync(p)
    # "highest-rated player in the league" epithet follows the true combined #1 automatically,
    # so a bio's ranking claim re-grades itself every build as ratings move.
    rated = [p for p in pro if p.get("rating") is not None]
    if rated:
        top = max(rated, key=lambda p: p["rating"])
        the = "the highest-rated player in the league"
        one = "one of the highest-rated players in the league"
        for p in pro:
            b = p.get("bio")
            if not b:
                continue
            p["bio"] = b.replace(one, the) if p is top else b.replace(the, one)

# Players that don't belong in a given pool (removed before rating normalization).
EXCLUDE_TEAMS = {
    "pro":     {"ωteamless", "teamless"},                       # teamless bots don't count as pro
    "amateur": {"floodflashers", "xplosiv", "5percent"},        # these are pro teams, not amateurs
    "solo":    {"admin"},                                       # ADMIN = real humans, not bots
}
def _excluded(pool, team):
    k = norm_key(team)
    if pool == "pro" and "teamless" in k:
        return True
    return k in EXCLUDE_TEAMS.get(pool, set())

def parse_player_pool(rows, pool):
    """rows: raw csv rows; header in row 0. Returns list of player dicts (rating filled later)."""
    players = []
    for r in rows[1:]:
        if not r or not r[0].strip():
            continue
        name = r[0].strip()
        if name.upper() in ("ADMIN",):  # skip section markers if any
            pass
        team = r[1].strip() if len(r) > 1 else ""
        kills, assists, deaths = num(r[2]), num(r[3]), num(r[4])
        mvp = num(r[5]); kdr = num(r[6]); wins = num(r[7]); losses = num(r[8])
        winrate = pct(r[9]); ot = num(r[10])
        role = r[14].strip() if len(r) > 14 else ""
        maps = wins + losses
        if kdr == 0 and deaths > 0:
            kdr = kills / deaths
        players.append({
            "name": name, "team": team, "pool": pool,
            "kills": int(kills), "assists": int(assists), "deaths": int(deaths),
            "mvp": int(mvp), "kdr": round(kdr, 2), "wins": int(wins), "losses": int(losses),
            "winrate": round(winrate, 3), "ot": int(ot), "role": role,
            "maps": int(maps),
            "orig_rank": r[11].strip() if len(r) > 11 else "",
            "orig_level": r[12].strip() if len(r) > 12 else "",
            "orig_rating": num(r[13]) if len(r) > 13 else 0,
            "slug": slug(name) + ("" if pool == "pro" else "-" + pool),
        })
    # ---- drop players that don't belong in this pool ----
    removed = [p["name"] for p in players if _excluded(pool, p["team"])]
    players = [p for p in players if not _excluded(pool, p["team"])]
    if removed:
        print(f"  [{pool}] removed {len(removed)}: {', '.join(removed)}")
    return players

XS_KEYS = ["dmg", "ud", "hs", "fk", "fd", "tk", "k2", "k3", "k4", "k5", "c1", "c2", "c3", "c4", "c5", "kast", "rnd"]


def adv_block(x):
    """Rates from advanced-stat totals: ADR, KAST %, HS %, opening kills/deaths, trades,
    multi-kill rounds [2k, 3k, 4k, 5k], clutches won [1v1..1v5], utility damage per round."""
    r = max(1, x["rnd"])
    return {"maps": x["maps"], "rounds": x["rnd"], "adr": round(x["dmg"] / r, 1),
            "kast": round(100.0 * x["kast"] / r, 1), "hs": round(min(100.0, 100.0 * x["hs"] / max(1, x["k"])), 1),   # capped: a fall takes a kill off the scoreboard
            "fk": x["fk"], "fd": x["fd"], "tk": x["tk"], "udr": round(x["ud"] / r, 1),
            "multi": [x["k2"], x["k3"], x["k4"], x["k5"]], "clutch": [x["c1"], x["c2"], x["c3"], x["c4"], x["c5"]],
            **({"k": x["k"], "d": x["d"]} if "d" in x else {})}      # their kills and deaths on those maps alone


def compute_ratings(players, min_maps=0):
    """Normalize within the pool and compute kdr/winrate/rating/tier/level from the
    CURRENT totals. Call AFTER any recorded-scoreboard stats have been merged in.
    min_maps: players below this many maps stay unrated ('provisional') so a tiny
    sample can't top the board off a freak stat line — their K/D/win rate still show."""
    for p in players:                       # refresh derived fields from (possibly grown) totals
        p["maps"] = p["wins"] + p["losses"]
        p["kdr"] = round(p["kills"] / p["deaths"], 2) if p["deaths"] else 0.0
        p["winrate"] = round(p["wins"] / p["maps"], 3) if p["maps"] else 0.0
    valid = [p for p in players if p["maps"] > 0 and p["deaths"] > 0]
    def avg(key):
        vals = [key(p) for p in valid if key(p) is not None]
        return sum(vals) / len(vals) if vals else 1.0
    a_kdr = avg(lambda p: p["kdr"])
    a_kpm = avg(lambda p: p["kills"] / p["maps"])
    a_mvp = avg(lambda p: p["mvp"] / p["maps"])
    a_apm = avg(lambda p: p["assists"] / p["maps"])
    a_wr  = avg(lambda p: p["winrate"]) or 1.0
    K = 20.0  # shrinkage pseudo-maps: rewards map volume — a small sample is pulled hard toward the
              # league mean (ratio 1.0), so a 13-map player can't outrank a consistent 30-map player
    def shrink(ratio, n):
        return (n * ratio + K * 1.0) / (n + K)
    for p in players:
        p["provisional"] = False
        if p["maps"] <= 0:
            p["rating"] = None; p["ratingPoints"] = None; p["tier"] = None; p["level"] = None
            continue
        if min_maps and p["maps"] < min_maps:          # too few maps to rank -> provisional, unrated
            p["rating"] = None; p["ratingPoints"] = None; p["tier"] = None; p["level"] = None
            p["provisional"] = True
            continue
        n = p["maps"]
        kpm = p["kills"] / n; mvppm = p["mvp"] / n; apm = p["assists"] / n
        r_kdr = shrink(p["kdr"] / a_kdr, n)
        r_kpm = shrink(kpm / a_kpm if a_kpm else 1, n)
        r_mvp = shrink(mvppm / a_mvp if a_mvp else 1, n)
        r_apm = shrink(apm / a_apm if a_apm else 1, n)
        r_wr  = shrink(p["winrate"] / a_wr if a_wr else 1, n)
        rating = (WEIGHTS["kdr"] * r_kdr + WEIGHTS["kpm"] * r_kpm +
                  WEIGHTS["mvppm"] * r_mvp + WEIGHTS["apm"] * r_apm + WEIGHTS["wr"] * r_wr)
        p["rating"] = round(rating, 3)
        p["ratingPoints"] = points_for(rating)
        p["tier"] = tier_for(rating)
        p["level"] = level_for(rating)
        p["kpm"] = round(kpm, 1)
    return {"kdr": a_kdr, "kpm": a_kpm, "mvp": a_mvp, "apm": a_apm, "wr": a_wr}

def _rating_value(kills, deaths, assists, mvp, wins, losses, avg):
    """The same rating formula as compute_ratings, for arbitrary totals — used to
    recompute a player's rating for a 'before the last match' snapshot."""
    maps = wins + losses
    if maps <= 0 or deaths <= 0:
        return None
    n = maps; K = 20.0
    def shrink(ratio):
        return (n * ratio + K * 1.0) / (n + K)
    r_kdr = shrink((kills / deaths) / avg["kdr"] if avg["kdr"] else 1)
    r_kpm = shrink((kills / n) / avg["kpm"] if avg["kpm"] else 1)
    r_mvp = shrink((mvp / n) / avg["mvp"] if avg["mvp"] else 1)
    r_apm = shrink((assists / n) / avg["apm"] if avg["apm"] else 1)
    r_wr  = shrink((wins / maps) / avg["wr"] if avg["wr"] else 1)
    return (WEIGHTS["kdr"] * r_kdr + WEIGHTS["kpm"] * r_kpm +
            WEIGHTS["mvppm"] * r_mvp + WEIGHTS["apm"] * r_apm + WEIGHTS["wr"] * r_wr)

# ---------- Ranked rating (different philosophy from the tournament pools) ----------
# Win rate is the primary driver, made trustworthy by volume (win rate counts more the more
# maps you've played), but GATED by individual fragging so a weak fragger can't reach the top
# no matter how many games they win. Fragging = K/D + kills/map + MVP/map, regressed toward the
# league mean so a tiny-sample freak line can't game it.
SOLO_PERF_W = {"kdr": 0.50, "kpm": 0.30, "mvp": 0.20}   # the "did you frag well" composite
SOLO_WIN_A  = 0.85    # how hard win rate (× volume × frag-gate) moves the rating
SOLO_PERF_B = 0.14    # small direct fragging reward (separates equal-win-rate players)
SOLO_KP     = 10.0    # regression pseudo-maps for the fragging composite (tames freak samples)
SOLO_CWIN   = 15.0    # volume half-weight for win rate: maps/(maps+CWIN) -> more maps count more
SOLO_GATE_LO, SOLO_GATE_HI = 0.45, 1.35   # frag gate clamp: weak fraggers scale the win bonus down
def _solo_rating_value(kills, deaths, assists, mvp, wins, losses, avg):
    """Solo rating from arbitrary totals. `avg` holds pool means {kdr, kpm, mvp}."""
    maps = wins + losses
    if maps <= 0 or deaths <= 0:
        return None
    perf_raw = (SOLO_PERF_W["kdr"] * ((kills / deaths) / avg["kdr"] if avg["kdr"] else 1)
              + SOLO_PERF_W["kpm"] * ((kills / maps) / avg["kpm"] if avg["kpm"] else 1)
              + SOLO_PERF_W["mvp"] * ((mvp / maps) / avg["mvp"] if avg["mvp"] else 1))
    perf = (maps * perf_raw + SOLO_KP * 1.0) / (maps + SOLO_KP)   # regress toward average
    gate = max(SOLO_GATE_LO, min(SOLO_GATE_HI, perf))
    conf = maps / (maps + SOLO_CWIN)                              # volume confidence in the win rate
    win_dev = (wins / maps) - 0.5                                 # above/below a 50% baseline
    return 1.0 + SOLO_WIN_A * win_dev * conf * gate + SOLO_PERF_B * (perf - 1.0)

def compute_solo_ratings(players, min_maps=0, adj=None):
    """BPL Ranked variant of compute_ratings: win-rate-led, volume-rewarded, frag-gated.
    Players under min_maps stay unrated ('provisional'). Returns pool means {kdr, kpm, mvp}.
    adj: {slug: [dw, dn]}, the softened games' change to the weighted win rate (build/solo_seasons.py)."""
    from solo_seasons import eff_wins
    for p in players:
        p["maps"] = p["wins"] + p["losses"]
        p["kdr"] = round(p["kills"] / p["deaths"], 2) if p["deaths"] else 0.0
        p["winrate"] = round(p["wins"] / p["maps"], 3) if p["maps"] else 0.0
    valid = [p for p in players if p["maps"] > 0 and p["deaths"] > 0]
    def avg(key):
        vals = [key(p) for p in valid]
        return sum(vals) / len(vals) if vals else 1.0
    a = {"kdr": avg(lambda p: p["kdr"]), "kpm": avg(lambda p: p["kills"] / p["maps"]),
         "mvp": avg(lambda p: p["mvp"] / p["maps"]) or 1.0}
    for p in players:
        p["provisional"] = False
        if p["maps"] <= 0 or (min_maps and p["maps"] < min_maps):
            p["rating"] = None; p["ratingPoints"] = None; p["tier"] = None; p["level"] = None
            p["provisional"] = p["maps"] > 0
            continue
        w = eff_wins(p["wins"], p["losses"], *(adj or {}).get(p["slug"], (0.0, 0.0)))
        rating = _solo_rating_value(p["kills"], p["deaths"], p["assists"], p["mvp"], w, p["maps"] - w, a)
        p["rating"] = round(rating, 3)
        p["ratingPoints"] = points_for(rating)
        p["tier"] = tier_for(rating)
        p["level"] = level_for(rating)
        p["kpm"] = round(p["kills"] / p["maps"], 1)
    return a

def compute_player_deltas(players, avg, contrib, rating_fn=_rating_value, adj=None):
    """Set p['rankDelta'] = places moved in the pool's rating order vs. before the most
    recent recorded match (whose per-player stat contributions are in `contrib`).
    adj: BPL Ranked's softened-games win-rate change {slug: [dw, dn]} (contrib then carries its own dw/dn)."""
    from solo_seasons import eff_wins
    rated = [p for p in players if p.get("rating") is not None]
    if not rated:
        return
    cur_order = sorted(rated, key=lambda p: -p["rating"])
    cur_rank = {p["slug"]: i + 1 for i, p in enumerate(cur_order)}
    prev_val = {}
    for p in rated:
        c = contrib.get(p["slug"])
        if not c:
            prev_val[p["slug"]] = p["rating"]        # not in the last match -> unchanged
        else:
            wb, lb = p["wins"] - c["w"], p["losses"] - c["l"]
            if adj and p["slug"] in adj:
                a = adj[p["slug"]]
                wb = eff_wins(wb, lb, a[0] - c.get("dw", 0.0), a[1] - c.get("dn", 0.0))
                lb = p["wins"] - c["w"] + p["losses"] - c["l"] - wb
            r = rating_fn(p["kills"] - c["k"], p["deaths"] - c["d"], p["assists"] - c["a"],
                          p["mvp"] - c["mvp"], wb, lb, avg)
            prev_val[p["slug"]] = r if r is not None else p["rating"]
    prev_order = sorted(rated, key=lambda p: (-prev_val[p["slug"]], cur_rank[p["slug"]]))
    prev_rank = {p["slug"]: i + 1 for i, p in enumerate(prev_order)}
    # only the players who actually played the most recent match show a movement arrow
    for p in players:
        p["rankDelta"] = (prev_rank[p["slug"]] - cur_rank[p["slug"]]) \
            if (p.get("rating") is not None and p["slug"] in contrib) else 0

# ---------- team ranking points (computed from tournament results) ----------
# BPL Rank Points are computed live from the events on the site, so recording/editing
# a result updates the ladder automatically. Each event awards placement points scaled
# by its tier, faded by recency so current form drives the ranking.
POINTS_HALFLIFE_DAYS = 730             # a result loses half its weight every ~2 years
TIER_POINT_MULT = {"major": 5.0, "s": 2.5, "a": 1.0}   # Major title=500, S=250, A=100
def _placement_points(rank):
    # Playoff placement: title down to a first-round exit. Deeper ranks (older events that list
    # every team without a stage label) taper off toward the group scale.
    return (100 if rank == 1 else 70 if rank == 2 else 45 if rank <= 4
            else 25 if rank <= 8 else 12 if rank <= 12     # playoffs (down to first round)
            else 7 if rank <= 16 else 5 if rank <= 24
            else 3 if rank <= 32 else 2)
def _group_points(pos):
    # A group-stage finish, scored by standing among the event's group cohort (pos: 0 = best).
    # Always below a first-round (rank 9-12) playoff exit, so making the bracket is worth more.
    return 8 if pos < 6 else 6 if pos < 12 else 4 if pos < 24 else 2
def _pdate(s):
    y, m, d = (int(x) for x in s.split("-")); return _date(y, m, d)
def compute_team_points(teams, tournaments):
    """Override each team's rank_points with a value derived from completed events:
    Σ placement_points(rank) × tier_mult × recency_decay. Then re-sort + re-rank, and
    record how each team's rank moved vs. before the most recent completed event."""
    import extras
    now = extras.league_now(tournaments)
    ref = _pdate(now) if now else None                    # newest event that has begun = "now"
    # Only COMPLETED events award points: a champion name plus a date. An in-progress event (no
    # champion yet, e.g. Bot Pro Cup while the playoffs are still being played) awards nothing until
    # it finishes. Champion NAME is used, not the resolved slug, so an event won by a non-tracked
    # team still credits the tracked teams that competed. Group-stage finishers still earn their
    # smaller points, but only once the whole event is done.
    counted = [tr for tr in tournaments if tr.get("champion") and tr.get("date")]
    latest_date = max((tr["date"] for tr in counted), default=None)  # most recent completed event

    def tally(exclude_latest):
        pts = defaultdict(float); bd = defaultdict(list)
        for tr in counted:
            if exclude_latest and tr["date"] == latest_date:
                continue
            mult = tr.get("pointsMult") or TIER_POINT_MULT.get(tr["tier"], 1.0)
            w = 0.5 ** ((ref - _pdate(tr["date"])).days / POINTS_HALFLIFE_DAYS) if ref else 1.0
            # finalStandings is the COMPLETE ranking (playoffs + group stage) for the newer manual
            # events; older events only have `standings`, which is already complete for them.
            stlist = tr.get("finalStandings") or tr.get("standings") or []
            # group-stage finishers are scored by their standing among the group cohort; playoff
            # finishers use the placement scale.
            grp_ranks = sorted(s["rank"] for s in stlist
                               if str(s.get("result") or "").startswith("Group") and s.get("rank") is not None)
            gpos = {r: i for i, r in enumerate(grp_ranks)}
            for s in stlist:
                if not s.get("teamSlug"):
                    continue
                is_group = str(s.get("result") or "").startswith("Group")
                base = _group_points(gpos.get(s["rank"], 0)) if is_group else _placement_points(s["rank"])
                p = base * mult * w
                pts[s["teamSlug"]] += p
                bd[s["teamSlug"]].append({
                    "event": tr["name"], "slug": tr["slug"], "date": tr["date"],
                    "tier": tr["tier"], "placement": s["rank"], "points": round(p, 1)})
        return pts, bd

    pts, breakdown = tally(False)
    prev_pts, _ = tally(True)
    for t in teams:
        t["rank_points"] = round(pts.get(t["slug"], 0))
        t["points_breakdown"] = sorted(breakdown.get(t["slug"], []), key=lambda b: -b["points"])
    # Provisional teams have a page but aren't pro yet — keep them out of the ranked ladder
    # entirely (no rank, and they don't push the real pro teams down).
    ranked = [t for t in teams if not t.get("provisional")]
    ranked.sort(key=lambda t: -t["rank_points"])
    for i, t in enumerate(ranked):
        t["rank"] = i + 1
    for t in teams:
        if t.get("provisional"):
            t["rank"] = None
    # rank before the most recent event (tie-break on current rank), for the movement arrow
    prev_order = sorted(ranked, key=lambda t: (-prev_pts.get(t["slug"], 0), t["rank"]))
    prev_rank = {t["slug"]: i + 1 for i, t in enumerate(prev_order)}
    for t in ranked:
        t["rankDelta"] = prev_rank.get(t["slug"], t["rank"]) - t["rank"]   # + = moved up
    for t in teams:
        if t.get("provisional"):
            t["rankDelta"] = 0
    # keep the list itself ordered by rank (ranked teams first, provisional last)
    teams.sort(key=lambda t: (t["rank"] is None, t["rank"] or 0))

# ---------- roster .txt (team lore) ----------
def parse_rosters():
    path = os.path.join(DATA, "rosters.txt")
    txt = open(path, encoding="utf-8", errors="replace").read()
    teams = {}
    # split into blocks: a header line followed by bot_add lines
    lines = txt.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        # a header is a non-empty line NOT starting with bot_add and followed by a bot_add line
        if line and not line.startswith("bot_add") and not line.startswith("mp_") \
                and not line.startswith("bot_kick") and not line.startswith("☆ for") \
                and not set(line) <= set("- "):
            j = i + 1
            while j < len(lines) and not lines[j].strip():
                j += 1
            if j < len(lines) and lines[j].strip().startswith("bot_add"):
                star = "☆" in line
                om = re.search(r"\(([^)]*)\)", line)      # first (...) = origin
                nm = re.search(r"\[([^\]]*)\]", line)      # first [...] = roster note
                origin = om.group(1).strip() if om else ""
                notes = nm.group(1).strip() if nm else ""
                # name = text before the first of ( [ ☆
                cut = len(line)
                for ch in ("(", "[", "☆"):
                    p = line.find(ch)
                    if p != -1:
                        cut = min(cut, p)
                name = line[:cut].strip()
                tm = re.search(r'bot_add\s+"([^ ]+)\s', lines[j])
                tag = tm.group(1) if tm else ""
                if name:
                    teams[norm_key(name)] = {
                        "roster_name": name, "star": star, "origin": origin,
                        "notes": notes, "tag": tag,
                    }
                i = j
                continue
        i += 1
    return teams

# ---------- major playoff grids ----------
def parse_playoffs():
    rows = read_csv("major_playoffs.csv")
    header = rows[0]
    # three blocks separated by blank columns. Detect block starts where a cell == "Pro Team Name"
    blocks = []
    for ci, cell in enumerate(header):
        if cell.strip() == "Pro Team Name":
            # years are the following non-empty cells until blank
            years = []
            k = ci + 1
            while k < len(header) and header[k].strip():
                years.append(header[k].strip()); k += 1
            blocks.append((ci, years))
    labels = ["Major Playoffs", "Audax Esse Playoffs", "Pro Cup Top 16"]
    result = defaultdict(dict)  # team_key -> {label: {year: status}}
    for bi, (ci, years) in enumerate(blocks):
        label = labels[bi] if bi < len(labels) else f"Block {bi+1}"
        for r in rows[1:]:
            if ci >= len(r):
                continue
            tname = r[ci].strip()
            if not tname:
                continue
            yd = {}
            for yi, yr in enumerate(years):
                cell = r[ci + 1 + yi].strip() if ci + 1 + yi < len(r) else ""
                if cell and cell.lower() != "no":
                    yd[yr] = cell  # "Yes" / "Won"
            if yd:
                result[norm_key(tname)][label] = yd
    return result

# ---------- teams ----------
def parse_teams(roster_meta, playoffs):
    rows = read_csv("pro_team.csv")
    teams = []
    for r in rows[1:]:
        if not r or not r[0].strip():
            continue
        name = r[0].strip()
        k = norm_key(name)
        meta = roster_meta.get(k, {})
        teams.append({
            "name": name, "slug": slug(name), "key": k,
            "logo": find_logo(name),
            "map_wins": int(num(r[1])), "map_losses": int(num(r[2])), "map_ties": int(num(r[3])),
            "total_maps": int(num(r[4])), "wlr": pct(r[5]),
            "a_tier_wins": int(num(r[6])), "s_tier_wins": int(num(r[7])),
            "major_wins": int(num(r[8])), "major_playoffs": int(num(r[9])),
            "events_played": int(num(r[10])), "podiums": int(num(r[11])),
            "major_podiums": int(num(r[12])), "rank_points": int(num(r[13])),
            "tag": meta.get("tag", ""), "origin": meta.get("origin", ""),
            "notes": meta.get("notes", ""), "star": meta.get("star", False),
            "playoffs": playoffs.get(k, {}),
        })
    teams.sort(key=lambda t: -t["rank_points"])
    for i, t in enumerate(teams):
        t["rank"] = i + 1
    return teams

# ---------- main ----------
def main():
    roster_meta = parse_rosters()
    playoffs = parse_playoffs()
    teams = parse_teams(roster_meta, playoffs)
    # teams that have a page but aren't pro yet (excluded from the pro leaderboard/rankings)
    _prov_path = os.path.join(DATA, "provisional_teams.json")
    _prov = set(json.load(open(_prov_path, encoding="utf-8")).get("slugs", [])) if os.path.exists(_prov_path) else set()
    for t in teams:
        if t["slug"] in _prov:
            t["provisional"] = True
    team_by_key = {t["key"]: t for t in teams}

    pro = parse_player_pool(read_csv("bot_tourney_stats.csv"), "pro")
    amateur_src = parse_player_pool(read_csv("bot_amateur_tourney_stats.csv"), "amateur")
    solo = parse_player_pool(read_csv("bot_competitive_me.csv"), "solo")

    # ---- combine the pro + amateur tournament pools into ONE pool ----
    # A player's tournament stats = pro-sheet stats + amateur-sheet stats, summed. Identity is
    # the clean slug (amateur slug is "<clean>-amateur"); the merged pool keeps the clean slug so
    # profiles, rosters and recorded scoreboards all resolve to a single entry. Solo stays separate.
    def _clean_slug(p): return p["slug"][:-8] if p["slug"].endswith("-amateur") else p["slug"]
    _STAT = ("kills", "assists", "deaths", "mvp", "wins", "losses", "ot")
    _combined = {}
    for p in pro:
        p["slug"] = _clean_slug(p); p["pool"] = "pro"; _combined[p["slug"]] = p
    for ap in amateur_src:
        cs = _clean_slug(ap)
        if cs in _combined:                          # same person on both sheets -> sum
            c = _combined[cs]
            for k in _STAT:
                c[k] = int(c.get(k, 0)) + int(ap.get(k, 0))
            c["maps"] = c["wins"] + c["losses"]
            if not c.get("role"):
                c["role"] = ap.get("role", "")
            if not c.get("team"):                    # keep the pro team; adopt amateur only if none
                c["team"] = ap.get("team", "")
        else:
            ap["slug"] = cs; ap["pool"] = "pro"; ap["amateurOrigin"] = True; _combined[cs] = ap
    pro = list(_combined.values())
    amateur = []                                     # merged into pro; kept as an empty pool

    # nationalities / flags
    nat = load_nat()
    for pool in (pro, amateur, solo):
        for p in pool:
            info = nat.get(norm_key(p["name"]), {})
            p["nat"] = info.get("nat", ""); p["iso"] = info.get("iso", "")

    # shared lookups
    pmap = {}
    for pool in (pro, amateur, solo):
        for p in pool:
            pmap.setdefault(norm_key(p["name"]), p)
    slug_to_player = {p["slug"]: p for pool in (pro, amateur, solo) for p in pool}
    ncp = os.path.join(DATA, "name_changes.json")
    old2new = {norm_key(k): v for k, v in json.load(open(ncp, encoding="utf-8")).items()} if os.path.exists(ncp) else {}
    # A human player may go by a name a bot used to have (Mashiro, 27 Dec 2026: the bot is Nikorasu now). In ranked
    # games that name is the human's, so the bot renames leave it alone there.
    import solo_humans as _shn
    _human_names = {norm_key(h["name"]) for h in _shn.load(DATA)}
    ranked_old2new = {k: v for k, v in old2new.items() if k not in _human_names}

    # ---- tournaments (built early so recorded scoreboards can feed player stats) ----
    import manual as manual_mod
    _fresh = manual_mod.refresh_standards()          # manual events: standings always from the latest scores + scoreboards
    if _fresh:
        print(f"manual events refreshed: {', '.join(_fresh)}")
    import tournaments as tourney_mod
    team_map = {t["key"]: {"name": t["name"], "slug": t["slug"]} for t in teams}
    team_alias = tourney_mod.load_team_alias(ROOT)  # norm(old team) -> norm(current team)
    team_rebrand = tourney_mod.load_team_rebrands(ROOT)  # norm(old name) -> norm(new name): old name kept, new page credited
    tournaments = tourney_mod.process_all(team_map, team_alias, team_rebrand)
    # a provisional team that wins its named event is pro from then on (provisional_teams.json
    # "untilChampion": Eiromancers and the Phase Shift Invitational I, the user's call 2026-11-06)
    _until = (json.load(open(_prov_path, encoding="utf-8")).get("untilChampion") or {}) if os.path.exists(_prov_path) else {}
    for _ts, _ev in _until.items():
        _tr = next((x for x in tournaments if x["slug"] == _ev), None)
        _tm = next((x for x in teams if x["slug"] == _ts), None)
        if _tr and _tm and _tm.get("provisional") and _tr.get("champion") and (
                _tr.get("championTeam") == _ts or norm_key(_tr["champion"]) == _tm["key"]):
            _tm["provisional"] = False
            print(f"provisional: {_tm['name']} won {_tr['name']}, so they're pro now")
    # prize pools set each S-Tier event's sub-tier ("S-Tier 2") and ranking weight (build/prizes.py)
    import prizes as prize_mod
    prize_mod.apply_tiers(tournaments, prize_mod.load(DATA))

    # ---- per-match scoreboards: attach to matches AND merge into player career totals ----
    msp = os.path.join(DATA, "match_stats.json")
    match_stats = json.load(open(msp, encoding="utf-8")) if os.path.exists(msp) else {}
    # Simulated history (user, 7 Dec 2026): scoreboards for the events played before per-match stats were
    # kept (2020-2025, Minor 13-15 and Audax Esse 2026's group matches) live in match_stats_history.json,
    # apart from the file the BPL Bots app writes. A scoreboard saved for the same match in match_stats.json
    # wins. Lines marked "base" are maps the player sheet already counts (Ranking Reshuffle, Legends and
    # Conquerors 2025, Minor 13-15, Audax Esse 2026's groups): they show on match and event pages and count
    # for event MVPs, but they don't add to careers a second time.
    _msh = os.path.join(DATA, "match_stats_history.json")
    if os.path.exists(_msh):
        for _ev, _refs in json.load(open(_msh, encoding="utf-8")).items():
            _cur = match_stats.setdefault(_ev, {})
            for _ref, _rec in _refs.items():
                if _ref not in _cur:
                    _cur[_ref] = _rec
                    continue
                for _mi, _mp in enumerate(_cur[_ref].get("maps", [])):      # edited since: keep the marks
                    _old = _rec["maps"][_mi] if _mi < len(_rec["maps"]) else {}
                    _b = {norm_key(p["name"]) for p in _old.get("players", []) if p.get("base")}
                    for p in _mp.get("players", []):
                        if norm_key(p.get("name", "")) in _b:
                            p["base"] = 1
    # A team renamed since the match (data/team_changes.json): its scoreboard lines and veto notes get today's
    # name, like the match's own sides do. Otherwise its players match neither side and their wins turn into
    # losses (13 Dec 2026, Pastel Mocha -> Honeybark).
    def team_now(name):
        new = team_map.get(team_alias.get(norm_key(name or "")))
        return new["name"] if new else name
    with open(os.path.join(DATA, "team_changes.json"), encoding="utf-8") as _f:
        old_teams = [o for o in json.load(_f) if team_now(o) != o]
    def veto_now(v):
        steps = []
        for s in v.get("steps") or []:
            why = s.get("reason") or ""
            for o in old_teams:
                why = re.sub(rf"(?<!\w){re.escape(o)}(?='s | are )", lambda _m, o=o: team_now(o), why)
            steps.append({**s, "reason": why} if "reason" in s else s)
        return {**v, "steps": steps} if "steps" in v else v
    def resolve_sb_players(players):
        out = []
        for p in players:
            k = norm_key(p["name"]); tgt = old2new.get(k)
            cur = pmap.get(norm_key(tgt) if tgt else k)
            info = nat.get(norm_key(cur["name"]) if cur else k, {})
            out.append({**p, "name": cur["name"] if cur else p["name"],
                        "slug": cur["slug"] if cur else None, "iso": info.get("iso", "")})
            if p.get("team"):
                out[-1]["team"] = team_now(p["team"])
        return out
    def resolve_sb(rec):
        maps = rec["maps"] if "maps" in rec else [{"map": rec.get("map", ""), "players": rec.get("players", [])}]
        out = {"maps": [{"map": mp.get("map", ""), "scoreA": mp.get("scoreA"), "scoreB": mp.get("scoreB"),
                         "players": resolve_sb_players(mp.get("players", [])),
                         **({"rounds": mp["rounds"]} if mp.get("rounds") else {})} for mp in maps]}
        if rec.get("veto"):
            out["veto"] = veto_now(rec["veto"])          # the BPL Bots launcher's map veto for the match
        return out
    slug_to_team = {t["slug"]: t for t in teams}
    def overtime_periods(sa, sb):
        """OT periods a map's final round score implies. Regulation is MR12 (first to 13);
        reaching 12-12 forces overtime, and each OT is MR3 (first to 4). So the loser must have
        >=12 for any OT to have happened, and the winner's rounds past 13 come in blocks of 3
        (tied OTs) plus the deciding 4. Returns 0 for a regulation or unfinished/tied map."""
        if sa is None or sb is None:
            return 0
        hi, lo = max(sa, sb), min(sa, sb)
        if lo < 12 or hi == lo:               # never reached 12-12, or a tie/unfinished map
            return 0
        return max(1, round((hi - 13) / 3.0))

    # Advanced stats (ADR, KAST, opening duels, clutches...) from maps the BPL Bots plugin recorded
    # them for: a scoreboard line with "rnd" (rounds played). Older scoreboards don't have them, so
    # each player's advanced numbers cover only those maps (adv.maps). Totals here, rates in adv_block.
    def add_xs(tgt, pl):
        rnd = int(pl.get("rnd") or 0)
        if rnd <= 0:
            return
        x = tgt.setdefault("_xs", {k: 0 for k in XS_KEYS + ["k", "d", "maps"]})
        for k in XS_KEYS:
            x[k] += int(pl.get(k) or 0)
        x["k"] += int(pl.get("k") or 0)
        x["d"] += int(pl.get("d") or 0)
        x["maps"] += 1

    def merge_scoreboard(m):
        for mp in m["stats"]["maps"]:
            sa, sb = mp.get("scoreA"), mp.get("scoreB")
            ot_periods = overtime_periods(sa, sb)
            for pl in mp["players"]:
                tgt = slug_to_player.get(pl.get("slug"))
                if not tgt or pl.get("base"):          # "base": already in the player sheet's totals
                    continue
                tgt["kills"] += int(pl.get("k", 0)); tgt["deaths"] += int(pl.get("d", 0))
                tgt["assists"] += int(pl.get("a", 0)); tgt["mvp"] += int(pl.get("mvp", 0))
                tgt["ot"] += ot_periods
                add_xs(tgt, pl)
                on_a = norm_key(pl.get("team", "")) == norm_key(m.get("a", ""))
                if sa is not None and sb is not None and sa != sb:
                    won = (sa > sb) if on_a else (sb > sa)
                elif m.get("w") in (1, 2):
                    won = (m["w"] == 1) if on_a else (m["w"] == 2)
                else:
                    continue
                tgt["wins"] += 1 if won else 0
                tgt["losses"] += 0 if won else 1
    sb_matches = []   # (recorded_ts, match) for every match that has a scoreboard
    for tr in tournaments:
        smap = match_stats.get(tr["slug"], {})
        if not smap:
            continue
        # "playerStats": false: team results only. The scoreboards still show on the match pages, but add nothing
        # to anyone's career, Rating Points or rank arrows. (Pistol Palace counts, its Rating Points at 10%, 20% in the playoffs:
        # "ratingWeight" in elo.py; its MR1 maps stay out of map stats and single-map records.)
        counts = tr.get("playerStats") is not False
        for st in tr.get("stages", []):
            for rd in st["rounds"]:
                for m in rd["matches"]:
                    ref = f"{st['id']}-{m.get('i')}"
                    if ref in smap:
                        m["stats"] = resolve_sb(smap[ref])
                        if counts:
                            merge_scoreboard(m); sb_matches.append((m.get("ts") or 0, m))
        for rd in tr.get("bracket", []):
            for m in rd["matches"]:
                ref = str(m.get("i"))
                if m.get("i") is not None and ref in smap:
                    m["stats"] = resolve_sb(smap[ref])
                    if counts:
                        merge_scoreboard(m); sb_matches.append((m.get("ts") or 0, m))

    # ---- team map record: counted from every recorded match, scraped and site-run alike (6 Dec 2026, user).
    # It used to be the sheet's (pro_team.csv) totals plus the site-run events, but the sheet's base matched no
    # recorded match for a lot of teams (Syzygy 52-60 against the 37-42 its matches add up to). Per-map wins
    # come from each match's score: a round score (>=13) is one map (Bo1); small numbers are maps won
    # (Bo3/Bo5). A completed level score (15-15 in the MR15 days) is a tied map.
    mdir = os.path.join(DATA, "manual")
    manual_slugs = {os.path.splitext(f)[0] for f in os.listdir(mdir)} if os.path.isdir(mdir) else set()
    for t in teams:
        t["map_wins"] = t["map_losses"] = t["map_ties"] = 0
    for tr in tournaments:
        for rd in tr.get("bracket", []):
            for m in rd["matches"]:
                if m.get("a") == "(bye)" or m.get("b") == "(bye)":
                    continue
                ta = slug_to_team.get(m.get("aTeam")); tb = slug_to_team.get(m.get("bTeam"))
                sa, sb = m.get("sa"), m.get("sb")
                if m.get("w") == 0 and sa is not None and sa == sb and (sa >= 13 or m.get("rs")):
                    for tm in (ta, tb):
                        if tm:
                            tm["map_ties"] += 1
                    continue
                if m.get("w") not in (1, 2):
                    continue
                if sa is not None and sb is not None:
                    wa, wb = ((1, 0) if sa > sb else (0, 1)) if max(sa, sb) >= 13 or m.get("rs") else (sa, sb)
                else:
                    wa, wb = (1, 0) if m["w"] == 1 else (0, 1)
                if ta:
                    ta["map_wins"] += wa; ta["map_losses"] += wb
                if tb:
                    tb["map_wins"] += wb; tb["map_losses"] += wa

    # team totals from that recount
    for t in teams:
        t["total_maps"] = t["map_wins"] + t["map_losses"] + t["map_ties"]
        denom = t["map_wins"] + t["map_losses"]
        t["wlr"] = round(t["map_wins"] / denom, 3) if denom else 0.0

    # ---- per-team per-map records (for the map veto simulator) ----
    # Active map pool of 7 (Split is a custom 3rd-place-only map and is ignored). Best/worst maps
    # come from this pool only. Ancient replaced Tuscan in October 2026.
    POOL_MAPS = ["Mirage", "Dust2", "Inferno", "Cache", "Ancient", "Vertigo", "Anubis"]
    # Also tracked: Tuscan, out of the rotation, so its past results still show in team map stats.
    STATS_MAPS = POOL_MAPS + ["Tuscan"]
    _mapkey = {m.lower(): m for m in STATS_MAPS}
    map_rec = defaultdict(lambda: defaultdict(lambda: [0, 0]))          # team slug -> mapName -> [w, l]
    player_map_rec = defaultdict(lambda: defaultdict(lambda: [0, 0]))   # player slug -> mapName -> [w, l]
    for tr in tournaments:
        if tr.get("playerStats") is False or (tr.get("rules") or {}).get("maxRounds", 24) < 24:   # MR1 pistols: says nothing about a map pool
            continue
        mlist = ([m for st in tr.get("stages", []) for rd in st["rounds"] for m in rd["matches"]]
                 if tr.get("stages") else [m for rd in tr.get("bracket", []) for m in rd["matches"]])
        for m in mlist:
            stats = m.get("stats")
            if not stats:
                continue
            aT, bT = m.get("aTeam"), m.get("bTeam")
            for mp in stats.get("maps", []):
                cm = _mapkey.get((mp.get("map") or "").strip().lower())
                if not cm:
                    continue                                     # skips Split + anything off-pool
                sa, sb = mp.get("scoreA"), mp.get("scoreB")
                if sa is None or sb is None or sa == sb:
                    continue
                a_won = sa > sb
                if aT: map_rec[aT][cm][0 if a_won else 1] += 1
                if bT: map_rec[bT][cm][1 if a_won else 0] += 1
                for pl in mp.get("players", []):                  # per-player map W/L (their side's result)
                    s = pl.get("slug")
                    if not s:
                        continue
                    on_a = norm_key(pl.get("team", "")) == norm_key(m.get("a", ""))
                    won = a_won if on_a else (not a_won)
                    player_map_rec[s][cm][0 if won else 1] += 1
    def _seed(s):
        h = 2166136261
        for ch in s:
            h = ((h ^ ord(ch)) * 16777619) & 0xFFFFFFFF
        return h
    for t in teams:
        base = t.get("wlr") or 0.5
        stats = {}
        for cm in STATS_MAPS:
            w, l = map_rec[t["slug"]].get(cm, [0, 0]); g = w + l
            if g >= 2:                                           # enough real maps -> real win rate
                wr, real = round(w / g, 3), True
            else:                                                # not enough data -> deterministic seeded rate
                off = (_seed(t["slug"] + "|" + cm) % 4200) / 10000.0 - 0.21   # ~[-0.21, +0.21]
                wr, real = round(max(0.18, min(0.85, base + off)), 3), False
            stats[cm] = {"w": w, "l": l, "g": g, "wr": wr, "real": real}
        order = sorted(POOL_MAPS, key=lambda cm: (-stats[cm]["wr"], cm))
        t["mapStats"] = stats
        t["bestMaps"] = order[:2]
        t["worstMaps"] = [order[-1], order[-2]]

    # ---- BPL Ranked scoreboards (admin-entered) on top of the competitive_me sheet base ----
    solo_by_name = {}
    for p in solo:
        solo_by_name.setdefault(norm_key(p["name"]), p)
    ssp = os.path.join(DATA, "solo_scoreboards.json")
    solo_sb = json.load(open(ssp, encoding="utf-8")) if os.path.exists(ssp) else []
    # Each PC numbers its own new games, so when several wait on one PC git can merge the file cleanly with a
    # number used twice: the later game gets the next free one (27 Dec 2026).
    _ids, _renumbered = set(), []
    for g in solo_sb:
        if g["id"] in _ids:
            _renumbered.append(g["id"])
            g["id"] = max(x["id"] for x in solo_sb) + 1
        _ids.add(g["id"])
    if _renumbered:
        _nl = "\r\n" if b"\r\n" in open(ssp, "rb").read(4096) else "\n"
        with open(ssp, "w", encoding="utf-8", newline=_nl) as f:
            json.dump(solo_sb, f, ensure_ascii=False, indent=1)
        print(f"BPL Ranked: {len(_renumbered)} games had a number already in use and got a new one")
    # A tournament player who isn't on the solo sheet (bot_competitive_me.csv: anyone signed after it was
    # made) still plays BPL Ranked: give them an empty solo record before the games are added, or every
    # game they play is dropped and they sit at 0 maps, unranked (69 players on 6 Dec 2026, user).
    _tourney_by = {norm_key(p["name"]): p for p in pro + amateur}
    _added = []
    for g in solo_sb:
        for pl in g.get("players", []):
            k = norm_key(pl.get("name", "")); nn = ranked_old2new.get(k)
            bk = norm_key(nn) if nn else k
            tp = _tourney_by.get(bk)
            if tp and bk not in solo_by_name:
                sp = {"name": tp["name"], "team": tp.get("team", ""), "pool": "solo",
                      "kills": 0, "assists": 0, "deaths": 0, "mvp": 0, "kdr": 0.0, "wins": 0, "losses": 0,
                      "winrate": 0.0, "ot": 0, "role": tp.get("role", ""), "maps": 0,
                      "orig_rank": "", "orig_level": "", "orig_rating": 0,
                      "slug": tp["slug"] + "-solo", "nat": tp.get("nat", ""), "iso": tp.get("iso", "")}
                solo.append(sp); solo_by_name[bk] = sp; _added.append(tp["name"])
    if _added:
        print(f"BPL Ranked: {len(_added)} tournament players not on the solo sheet, counted from their games")
    # the solo sheet's own totals, before any game: where the Preseason starts (build/solo_seasons.py)
    solo_base = {k: {f: p[f] for f in ("kills", "deaths", "assists", "mvp", "wins", "losses")} for k, p in solo_by_name.items()}
    # Softening (16 Dec 2026, user; the rule is in build/solo_seasons.py): from then on, a game that went the
    # expected way counts as part of a game in the Overall view's win rate too, from everyone's Overall points
    # going into it. solo_w8: {(game id, norm name): weight}; solo_adj: {slug: [dw, dn]} for the formula.
    import solo_seasons as _soft
    def _overall_key(name):
        k = norm_key(name); nn = ranked_old2new.get(k)
        bk = norm_key(nn) if nn else k
        return bk if bk in solo_by_name else "human:" + k
    solo_w8 = _soft.overall_weights(solo_sb, solo_base, _overall_key, _solo_rating_value, norm_key)
    solo_adj = {}
    def _w8_of(g, pl):
        return solo_w8.get((str(g.get("id")), norm_key(pl.get("name", ""))), 1.0)
    for g in solo_sb:
        for pl in g.get("players", []):
            k = norm_key(pl.get("name", "")); nn = ranked_old2new.get(k)
            tgt = solo_by_name.get(norm_key(nn) if nn else k)
            if not tgt:
                continue
            tgt["kills"] += int(pl.get("k", 0)); tgt["deaths"] += int(pl.get("d", 0))
            tgt["assists"] += int(pl.get("a", 0)); tgt["mvp"] += int(pl.get("mvp", 0))
            tgt["wins"] += 1 if pl.get("won") else 0; tgt["losses"] += 0 if pl.get("won") else 1
            _sf = _w8_of(g, pl)
            if _sf != 1.0:
                _sa = solo_adj.setdefault(tgt["slug"], [0.0, 0.0])
                _sa[0] += (_sf - 1) if pl.get("won") else 0
                _sa[1] += _sf - 1
            add_xs(tgt, pl)

    # per-player contributions from the MOST RECENT ranked game -> drives the solo tab's rank arrows
    # (the tournament scoreboard equivalent, latest_contrib, is built below for the pro/amateur tabs)
    solo_contrib = defaultdict(lambda: {"k": 0, "a": 0, "d": 0, "mvp": 0, "w": 0, "l": 0, "dw": 0.0, "dn": 0.0})
    if solo_sb:
        latest_solo = max(enumerate(solo_sb), key=lambda t: (t[1].get("date") or "", t[0]))[1]
        for pl in latest_solo.get("players", []):
            k = norm_key(pl.get("name", "")); nn = ranked_old2new.get(k)
            tgt = solo_by_name.get(norm_key(nn) if nn else k)
            if not tgt:
                continue
            o = solo_contrib[tgt["slug"]]
            o["k"] += int(pl.get("k", 0)); o["d"] += int(pl.get("d", 0))
            o["a"] += int(pl.get("a", 0)); o["mvp"] += int(pl.get("mvp", 0))
            o["w"] += 1 if pl.get("won") else 0; o["l"] += 0 if pl.get("won") else 1
            _sf = _w8_of(latest_solo, pl)
            o["dw"] += (_sf - 1) if pl.get("won") else 0
            o["dn"] += _sf - 1

    # ---- ratings (computed AFTER scoreboards are merged into totals) ----
    # BPL Ranked needs a placement minimum: many players have only a game or two, and an
    # extreme small-sample K/D would otherwise top the board over a proven high-volume player.
    SOLO_MIN_MAPS = 5
    pro_avg = compute_ratings(pro); am_avg = compute_ratings(amateur)
    solo_avg = compute_solo_ratings(solo, min_maps=SOLO_MIN_MAPS, adj=solo_adj)   # win-rate-led, frag-gated

    # ---- player rank movement vs. before the most recent recorded match ----
    def scoreboard_contrib(m):
        """Per-player stat totals this match's scoreboard added: {slug:{k,a,d,mvp,w,l}}."""
        out = defaultdict(lambda: {"k": 0, "a": 0, "d": 0, "mvp": 0, "w": 0, "l": 0})
        for mp in m["stats"]["maps"]:
            sa, sb = mp.get("scoreA"), mp.get("scoreB")
            for pl in mp["players"]:
                s = pl.get("slug")
                if not s or pl.get("base"):           # sheet-counted lines never added anything
                    continue
                o = out[s]
                o["k"] += int(pl.get("k", 0)); o["d"] += int(pl.get("d", 0))
                o["a"] += int(pl.get("a", 0)); o["mvp"] += int(pl.get("mvp", 0))
                on_a = norm_key(pl.get("team", "")) == norm_key(m.get("a", ""))
                if sa is not None and sb is not None and sa != sb:
                    won = (sa > sb) if on_a else (sb > sa)
                elif m.get("w") in (1, 2):
                    won = (m["w"] == 1) if on_a else (m["w"] == 2)
                else:
                    continue
                o["w"] += 1 if won else 0; o["l"] += 0 if won else 1
        return out
    latest_contrib = scoreboard_contrib(max(sb_matches, key=lambda x: x[0])[1]) if sb_matches else {}
    # pro Rating Points = opponent-aware Elo + performance (build/elo.py), seeded from the career
    # (stat-formula) rating above; it also sets the rank arrows and each player's chart trajectory
    import elo, time as _time
    _elo = elo.apply(pro, tournaments, pro_avg, WEIGHTS, tier_for, _LEVEL_CUTS, scoreboard_contrib, norm_key,
                     now_ts=_time.time())
    compute_player_deltas(amateur, am_avg, latest_contrib)
    compute_player_deltas(solo, solo_avg, solo_contrib, rating_fn=_solo_rating_value, adj=solo_adj)   # solo arrows follow the last ranked game

    # ---- fold Ranked stats into tournament profiles; keep only solo-ONLY players standalone ----
    solo_ranked = sorted([p for p in solo if p.get("rating") is not None], key=lambda p: -p["rating"])
    for i, p in enumerate(solo_ranked):
        p["soloRank"] = i + 1

    # ---- per-game rating-point gain (marginal contribution of each ranked game) ----
    # For every recorded ranked game, how many rating points each player's record moved by
    # having played it: points(current totals) − points(totals minus this game). Shown in the
    # admin game popup. Keyed by game id, then by the player's normalized name.
    solo_game_stats = {}
    for g in solo_sb:
        entry = {}
        for pl in g.get("players", []):
            k = norm_key(pl.get("name", "")); nn = ranked_old2new.get(k)
            tgt = solo_by_name.get(norm_key(nn) if nn else k)
            if not tgt or tgt.get("ratingPoints") is None:
                continue
            _swb, _slb = tgt["wins"] - (1 if pl.get("won") else 0), tgt["losses"] - (0 if pl.get("won") else 1)
            _sa, _sf = solo_adj.get(tgt["slug"], (0.0, 0.0)), _w8_of(g, pl)
            _sew = _soft.eff_wins(_swb, _slb, _sa[0] - ((_sf - 1) if pl.get("won") else 0), _sa[1] - (_sf - 1))
            r_before = _solo_rating_value(tgt["kills"] - int(pl.get("k", 0)), tgt["deaths"] - int(pl.get("d", 0)),
                                          tgt["assists"] - int(pl.get("a", 0)), tgt["mvp"] - int(pl.get("mvp", 0)),
                                          _sew, _swb + _slb - _sew, solo_avg)
            pts_before = points_for(r_before) or 0
            entry[k] = {"gain": tgt["ratingPoints"] - pts_before, "ratingPoints": tgt["ratingPoints"],
                        "soloRank": tgt.get("soloRank")}
        solo_game_stats[str(g.get("id"))] = entry

    # ---- human players (BPL Ranked only, data/solo_humans.json; build/solo_humans.py) ----
    # Rated on the bots' scale without touching the bots' averages or ranks, and kept out of
    # DATA.players so no other part of the site picks them up.
    import solo_humans as _sh
    solo_humans = _sh.build(_sh.load(DATA), solo_sb, solo_avg, _solo_rating_value, points_for, tier_for, level_for,
                            norm_key, {norm_key(p["name"]) for p in pro + amateur + solo},
                            [p["rating"] for p in solo_ranked], SOLO_MIN_MAPS, weights=solo_w8)
    hum_by = {norm_key(h["name"]): h for h in solo_humans}
    for g in solo_sb:                            # their advanced stats, like the bots'
        for pl in g.get("players", []):
            h = hum_by.get(norm_key(pl.get("name", "")))
            if h:
                add_xs(h, pl)
    for h in solo_humans:
        if "_xs" in h:
            h["adv"] = adv_block(h.pop("_xs"))
    for h in solo_humans:                        # their rating-point change per game, for the game popups
        if h["ratingPoints"] is None:
            continue
        _sa = h.get("_adj") or (0.0, 0.0)
        for gm in h["games"]:
            _swb, _slb = h["wins"] - (1 if gm["won"] else 0), h["losses"] - (0 if gm["won"] else 1)
            _sf = solo_w8.get((str(gm["id"]), norm_key(h["name"])), 1.0)
            _sew = _soft.eff_wins(_swb, _slb, _sa[0] - ((_sf - 1) if gm["won"] else 0), _sa[1] - (_sf - 1))
            r_before = _solo_rating_value(h["kills"] - gm["k"], h["deaths"] - gm["d"], h["assists"] - gm["a"],
                                          h["mvp"] - gm["mvp"], _sew, _swb + _slb - _sew, solo_avg)
            solo_game_stats.setdefault(str(gm["id"]), {})[norm_key(h["name"])] = {
                "gain": h["ratingPoints"] - (points_for(r_before) or 0), "ratingPoints": h["ratingPoints"],
                "soloRank": None, "human": h["kind"]}
    for h in solo_humans:
        h.pop("_adj", None)                      # the softening's working numbers stay out of the site data
    # humans on a team: their tournament scoreboard lines -> their own Pro block (rated with the pro
    # averages, no Elo), and the team page lists them beside the bots (t["humans"]).
    _sh.attach_pro(solo_humans, tournaments, norm_key, _rating_value, pro_avg, points_for, tier_for, level_for,
                   {norm_key(p["name"]) for p in pro + amateur + solo}, add_xs, adv_block)
    for h in solo_humans:
        tm = team_by_key.get(norm_key(h["team"])) if h.get("team") and not h.get("left") else None
        if h.get("team") and not tm:
            print(f"  ! solo_humans.json: {h['name']}'s team '{h['team']}' has no team page")
        if tm:
            h["teamSlug"] = tm["slug"]
            h["team"] = tm["name"]
            tm.setdefault("humans", []).append({"name": h["name"], "slug": h["slug"], "kind": h["kind"],
                                                "iso": h.get("iso", ""), "role": h.get("role"), "joined": h.get("joined")})

    # ---- Ranked seasons (build/solo_seasons.py, 23 Nov 2026): each player's record per season, newest
    # first ("seasons"), with placement, rank, peak and final standing. The season games' ±Pts in the game
    # popups become season points. Career solo stats (and BPL Bots' play rating) stay as they are. ----
    import solo_seasons
    _hum_keys = {norm_key(h["name"]): h for h in solo_humans}
    def _season_who(name):
        k = norm_key(name); nn = ranked_old2new.get(k)
        bk = norm_key(nn) if nn else k
        if bk in solo_by_name:
            return ("bot", bk)
        return ("human", k) if k in _hum_keys else None
    solo_season_meta, _seas = solo_seasons.run(
        DATA, _date.today(), bots=solo_by_name, base=solo_base, humans=_hum_keys, games=solo_sb, resolve=_season_who,
        rating_fn=_solo_rating_value, points_for=points_for, tier_for=tier_for, level_for=level_for,
        min_maps=SOLO_MIN_MAPS, xs_keys=XS_KEYS, adv_block=adv_block, game_stats=solo_game_stats,
        old2new=old2new, norm_key=norm_key,
        extra=[{f: p[f] for f in ("kills", "deaths", "assists", "mvp", "wins", "losses")}
               for p in solo if solo_by_name.get(norm_key(p["name"])) is not p])
    for k, sp in solo_by_name.items():
        sp["seasons"] = _seas.get(("bot", k), [])
    for h in solo_humans:
        h["seasons"] = _seas.get(("human", norm_key(h["name"])), [])
    _cs = next(x for x in solo_season_meta["seasons"] if x["id"] == solo_season_meta["current"])
    print(f"Ranked seasons:  {_cs['name']} (from {_cs['start']}): {_cs['games']} games, {_cs['ranked']} ranked")

    # ---- the Ranked tab's games (build/solo_games.py): site/solo_games.json, read only by that tab;
    # each side named team_<its highest-rated player going in> (user, 17 Nov 2026) ----
    import solo_games
    def _solo_resolve(name):
        k = norm_key(name); nn = ranked_old2new.get(k)
        tgt = solo_by_name.get(norm_key(nn) if nn else k)
        if tgt:
            return tgt["name"], tgt
        h = hum_by.get(k) or next((x for x in solo_humans if k in {norm_key(n) for n in x.get("ingame", [])}), None)
        return (h["name"], h) if h else None
    _n = solo_games.build(solo_sb, _solo_resolve, _solo_rating_value, points_for, solo_avg, solo_game_stats,
                          norm_key, SITE)
    print(f"Ranked games:    {_n} (site/solo_games.json)")
    for pool in (pro, amateur, solo):
        for p in pool:
            if "_xs" in p:
                p["adv"] = adv_block(p.pop("_xs"))
    solo_lookup = {}
    for p in solo:
        solo_lookup.setdefault(norm_key(p["name"]), p)
    def solo_block(sp):
        return {"kills": sp["kills"], "deaths": sp["deaths"], "assists": sp["assists"], "mvp": sp["mvp"],
                "wins": sp["wins"], "losses": sp["losses"], "maps": sp["maps"], "kdr": sp["kdr"],
                "winrate": sp["winrate"], "rating": sp["rating"], "ratingPoints": sp.get("ratingPoints"),
                "tier": sp["tier"], "level": sp["level"], "soloRank": sp.get("soloRank"), "soloTotal": len(solo_ranked),
                "rankDelta": sp.get("rankDelta", 0), "provisional": sp.get("provisional", False),
                "adv": sp.get("adv"), "seasons": sp.get("seasons", [])}
    tourney_names = {norm_key(p["name"]) for p in pro} | {norm_key(p["name"]) for p in amateur}
    for pool in (pro, amateur):
        for p in pool:
            sp = solo_lookup.get(norm_key(p["name"]))
            # any ranked game at all (6 Dec 2026): under 5 maps they're unranked, but their maps still show
            if sp and (sp.get("rating") is not None or sp.get("maps") or sp.get("seasons")):
                p["soloStats"] = solo_block(sp)
    # standalone BPL Ranked pool = players with no pro/amateur (tournament) profile
    solo = [p for p in solo if norm_key(p["name"]) not in tourney_names]

    # ---- player bios: provisional copy from the previous build (gender + early fallback only).
    # The real bios are regenerated from live data at the END of the build by bio_engine.py. ----
    bios_path = os.path.join(DATA, "player_bios.json")
    if os.path.exists(bios_path):
        bios = json.load(open(bios_path, encoding="utf-8"))
        for pool in (pro, amateur, solo):
            for p in pool:
                b = bios.get(norm_key(p["name"]))
                if b:
                    p["bio"] = b.get("bio", "")
                    if b.get("gender") in ("M", "F"):
                        p["gender"] = b["gender"]
    refresh_bio_dynamics(pro, amateur, solo)  # sync tier/rating/#1 language to live stats

    # ---- team profile bios (broadcast descriptions; data/team_bios_override.json) ----
    tbp = os.path.join(DATA, "team_bios_override.json")
    team_bios = json.load(open(tbp, encoding="utf-8")) if os.path.exists(tbp) else {}
    for t in teams:
        b = team_bios.get(t["slug"]) or team_bios.get(t["key"])
        if b:
            t["bio"] = b

    # attach pro players to teams (sorted by rating)
    roster = defaultdict(list)
    for p in pro:
        tk = norm_key(p["team"])
        if tk in team_by_key:
            roster[tk].append(p)
    for t in teams:
        t["roster"] = sorted(roster.get(t["key"], []), key=lambda p: -(p["rating"] or 0))
    # ---- team region + origin country, derived from the roster's nationalities ----
    for t in teams:
        isos = [p.get("iso") for p in t.get("roster", []) if p.get("iso") and p["iso"] != "neutral"]
        if not isos:
            t["region"] = ""; t["originIso"] = ""; t["originCountry"] = ""
            continue
        iso_count = defaultdict(int)
        for i in isos:
            iso_count[i] += 1
        origin_iso = max(iso_count, key=lambda i: (iso_count[i], i))   # most common country
        t["region"] = team_region(isos, origin_iso)
        t["originIso"] = origin_iso
        t["originCountry"] = next((p.get("nat", "") for p in t["roster"] if p.get("iso") == origin_iso), "")
    # attach each team's event history (matched by teamSlug)
    slug_to_team = {t["slug"]: t for t in teams}
    for t in teams:
        t["events"] = []
    for tr in tournaments:
        added = set()
        # A finished leaderboard event (no playoff: Challengers/Legends 2026) has only its last group's
        # table as `standings`, so its placements come from the full finalStandings instead. Legends
        # 2026 had shown Group D's top 3 (Kiedz, Setting Sun, Astral Bloom) as its gold/silver/bronze.
        board = bool(tr.get("leaderboard") and tr.get("champion") and tr.get("finalStandings"))
        # a finished event's placement is its final standings rank, as the event page and the points show it
        # (every quarterfinal loser 5th); the bracket's own order had them 5th to 8th (user, 2026-12-10)
        fs_rank = ({s["teamSlug"]: s["rank"] for s in tr["finalStandings"] if s.get("teamSlug") and s.get("rank") is not None}
                   if tr.get("champion") and tr.get("finalStandings") else {})
        for s in (tr["finalStandings"] if board else tr["standings"]):
            tm = slug_to_team.get(s["teamSlug"]) if s.get("teamSlug") else None
            if tm and tm["slug"] not in added:
                tm["events"].append({
                    "slug": tr["slug"], "name": tr["name"], "date": tr["date"],
                    "tier": tr["tier"], "tierLabel": tr["tierLabel"],
                    "placement": fs_rank.get(tm["slug"], s["rank"]), "isChampion": (tr["championTeam"] == tm["slug"]),
                    **({"placementLabel": s.get("result") or "Group Stage"} if board else {}),
                })
                added.add(tm["slug"])
        # Teams eliminated before the final stage (e.g. the group stage) aren't in the
        # playoff standings — surface them from finalStandings so the event still shows on
        # their profile, with a labelled placement ("Group Stage", "Quarterfinals", …).
        # Only for finished events; they earn no ladder points, so the Pts column shows "—".
        if tr.get("champion"):
            for s in (tr.get("finalStandings") or []):
                tslug = s.get("teamSlug")
                if not tslug or tslug in added:
                    continue
                tm = slug_to_team.get(tslug)
                if not tm:
                    continue
                tm["events"].append({
                    "slug": tr["slug"], "name": tr["name"], "date": tr["date"],
                    "tier": tr["tier"], "tierLabel": tr["tierLabel"],
                    "placement": s.get("rank"), "isChampion": tr.get("championTeam") == tslug,
                    "placementLabel": s.get("result") or "Group Stage",
                })
                added.add(tslug)
    for t in teams:
        t["events"].sort(key=lambda e: e["date"], reverse=True)
        # keep Events Played in sync with the actual event history (the sheet value goes stale as
        # new events are recorded); never drop below the sheet's scraped-history count.
        t["events_played"] = max(int(t.get("events_played", 0) or 0), len(t["events"]))
        # Podiums from the same event history, by the team page's Podium Finishes rule (a title, or 1st/2nd/
        # 3rd). The sheet's columns stopped at its last edit: Aimpunch showed 8 after The Heritage Cup's
        # bronze made 9, and a few teams had a 4th counted (6 Dec 2026, user).
        meds = [e for e in t["events"] if e.get("isChampion") or e.get("placement") in (1, 2, 3)]
        t["podiums"] = len(meds)
        t["major_podiums"] = sum(1 for e in meds if e.get("tier") == "major")

    # ---- team trophy counts recomputed from championships (event tier is source of truth) ----
    # Challengers & Legends stages count as S-Tier; only the Conquerors stage is a Major title.
    for t in teams:
        t["major_wins"] = t["s_tier_wins"] = t["a_tier_wins"] = 0
    for tr in tournaments:
        tm = slug_to_team.get(tr.get("championTeam")) if tr.get("championTeam") else None
        if not tm:
            continue
        tier = tr.get("tier")
        if tier == "major":
            tm["major_wins"] += 1
        elif tier == "s":
            tm["s_tier_wins"] += 1
        elif tier == "a":
            tm["a_tier_wins"] += 1
    # A Major title earns the team its star even before data/rosters.txt gets its hand-set ☆
    # (Flood Flashers won the Conquerors Stage 2026 and showed no star, 21 Dec 2026).
    for t in teams:
        if t["major_wins"]:
            t["star"] = True

    # ---- Playoff & S-Tier history: auto-update from completed site-run (manual) S-tier/Major
    # events. Historical scraped events stay in the sheet; a manual event is authoritative for
    # its own (category, year). Categories: Major Playoffs (got out of the groups at the
    # Conquerors Stage and played in the playoff bracket. 2026 was the first year with groups; 2022-2025 were
    # one bracket from the first round, so every team there counts and the sheet stays as it is, 26 Dec 2026),
    # Audax Esse Playoffs (made the AUXE playoff bracket), Pro Cup Top 16 (top-16 finish). ----
    computed_po = {}  # (label, year) -> set(team slug)
    for tr in tournaments:
        if tr["slug"] not in manual_slugs or tr.get("tier") not in ("s", "major") or not tr.get("champion"):
            continue
        yr = tr.get("year"); nm = tr["name"]; fs = tr.get("finalStandings") or []
        if not yr or not fs:
            continue
        if "Audax Esse" in nm:
            label = "Audax Esse Playoffs"
            makers = {s["teamSlug"] for s in fs if s.get("teamSlug") and s.get("result") != "Group Stage"}
        elif "Conquerors" in nm:
            label = "Major Playoffs"
            makers = {s["teamSlug"] for s in fs if s.get("teamSlug") and s.get("result") != "Group Stage"}
        elif "Pro Cup" in nm:
            label = "Pro Cup Top 16"
            makers = {s["teamSlug"] for s in fs if s.get("teamSlug") and s.get("rank", 99) <= 16}
        else:
            continue
        computed_po[(label, yr)] = (makers, tr.get("championTeam"))
    for (label, yr), (makers, champ_slug) in computed_po.items():
        for t in teams:                       # manual event is authoritative — clear any stale sheet entry
            t.get("playoffs", {}).get(label, {}).pop(yr, None)
        for slug in makers:
            tm = slug_to_team.get(slug)
            if tm:
                tm.setdefault("playoffs", {}).setdefault(label, {})[yr] = "Won" if slug == champ_slug else "Yes"
    # Major playoff runs: the years listed above, so a finished Conquerors Stage counts (the sheet column
    # wouldn't have moved; 6 Dec 2026)
    for t in teams:
        t["major_playoffs"] = len((t.get("playoffs") or {}).get("Major Playoffs", {}))

    # ---- website-computed BPL Rank Points (overrides the sheet value; re-ranks) ----
    compute_team_points(teams, tournaments)

    # ---- historical attending rosters (from scraped Challonge descriptions) ----
    old2new = {}
    ncp = os.path.join(DATA, "name_changes.json")
    if os.path.exists(ncp):
        old2new = {norm_key(k): v for k, v in json.load(open(ncp, encoding="utf-8")).items()}
    # Rosters / team history / former players resolve to a player's real profile — the amateur
    # (or pro) entry — NOT the pro "shadow" (which only exists to hold S-Tier scoreboard stats
    # under team "—"). Skip shadows here so an amateur keeps their amateur profile + team.
    pmap = {}
    for pool in (pro, amateur, solo):
        for p in pool:
            if p.get("shadowAmateur"):
                continue
            pmap.setdefault(norm_key(p["name"]), p)

    # ---- BPL Ranked co-play: teammates in recorded ranked games ----
    # "played with" = same team in a ranked game; a game's teams are its winners vs its losers, so
    # only games with both sides are usable (an all-loss legacy entry can't be split into teams).
    def _canon(nm):
        k = norm_key(nm); nn = ranked_old2new.get(k); return norm_key(nn) if nn else k
    co_play = defaultdict(int)                    # frozenset({nkA, nkB}) -> games together
    for g in solo_sb:
        wnr = [_canon(pl.get("name", "")) for pl in g.get("players", []) if pl.get("won")]
        lsr = [_canon(pl.get("name", "")) for pl in g.get("players", []) if not pl.get("won")]
        if not wnr or not lsr:
            continue
        for side in (wnr, lsr):
            for i in range(len(side)):
                for j in range(i + 1, len(side)):
                    if side[i] and side[j] and side[i] != side[j]:
                        co_play[frozenset((side[i], side[j]))] += 1
    STACKS_MIN = 3                                # shared ranked games before a pair counts as a stack
    # each player's most-frequent BPL Ranked partner (shown on the profile; pros included if they queue).
    # Bots only count other bots: humans are kept off bot pages (see build/solo_humans.py).
    for p in (pro + amateur + solo):
        pk = norm_key(p["name"]); best, bestc = None, 0
        for pair, c in co_play.items():
            if pk in pair and c > bestc:
                other = next(iter(pair - {pk}), None)
                if other in pmap:
                    bestc, best = c, other
        bp = pmap.get(best) if best else None
        if bp and bp["slug"] != p["slug"]:
            p["playsWith"] = {"slug": bp["slug"], "name": bp["name"], "iso": bp.get("iso", ""), "games": bestc}
    # humans and admins: their most-frequent teammate too, a bot or another human
    _h_by_key = {norm_key(h["name"]): h for h in solo_humans}
    for h in solo_humans:
        hk = norm_key(h["name"]); best, bestc = None, 0
        for pair, c in co_play.items():
            if hk in pair and c > bestc:
                other = next(iter(pair - {hk}), None)
                if other in pmap or other in _h_by_key:
                    bestc, best = c, other
        if best in pmap:
            bp = pmap[best]
            h["playsWith"] = {"slug": bp["slug"], "name": bp["name"], "iso": bp.get("iso", ""), "games": bestc}
        elif best in _h_by_key:
            o = _h_by_key[best]
            h["playsWith"] = {"slug": o["slug"], "name": o["name"], "iso": o.get("iso", ""), "games": bestc,
                              "human": True, "kind": o["kind"]}
    # stacks fed to the admin random-lineup generator: the hand-kept list + auto-detected ones.
    def _sl(nk_):                                 # canonical slug for a normalized name
        bp = pmap.get(nk_); return bp["slug"] if bp else None
    sp = os.path.join(DATA, "stacks.json")
    _manual = json.load(open(sp, encoding="utf-8")) if os.path.exists(sp) else []
    _valid = {p["slug"] for pool in (pro, amateur, solo) for p in pool}
    # entry types (the user's, 17 Nov 2026), all read by BPL Bots:
    #   duo / trio / full: a fixed premade
    #   group: any 2, 3 or 5 of them ("sizes") queue together, at most one of each "alts" pair; "core" players are
    #          in every premade it sends, "team" (a team slug) adds that team's current roster to it, and
    #          "clusters" (with "bias") make a member pick mates from their own cluster that often
    #          "friends_of" (28 Dec 2026): its players can queue with whoever that player queues with, worked out
    #          below at every build, so a new friend of theirs counts too
    #   avoid (once "apart"): the two never queue together or play on one team
    #   no-queue (28 Dec 2026): the two never form a stack by themselves, but can land on one team. Only used here.
    _roster_of = {t["slug"]: [p["slug"] for p in t.get("roster", [])] for t in teams}
    stacks, _joiners = [], [s for s in _manual if s.get("friends_of")]
    for s in _manual:
        if s.get("friends_of") or s.get("type") == "no-queue":
            continue
        if s.get("team"):
            if s["team"] not in _roster_of:
                print(f"  ! stacks.json: no team '{s['team']}' for {s.get('players')}")
            s = {**s, "players": list(dict.fromkeys(s.get("players", []) + _roster_of.get(s["team"], [])))}
        pl = [x for x in s.get("players", []) if x in _valid]
        if s.get("type") == "group" and len(pl) >= 2:      # a group keeps the members that exist
            stacks.append({**s, "players": pl, "alts": [a for a in s.get("alts", []) if all(x in _valid for x in a)],
                           **({"core": [x for x in s["core"] if x in pl]} if s.get("core") else {}),
                           **({"clusters": [[x for x in c if x in pl] for c in s["clusters"]]} if s.get("clusters") else {})})
        elif len(pl) >= 2 and len(pl) == len(s.get("players", [])):
            stacks.append(s)
        else:
            print(f"  ! stacks.json: {s.get('type')} {s.get('players')} has players BPL doesn't know")
    _have = {frozenset(s["players"]) for s in stacks}
    # pairs a hand-kept entry already covers (or keeps apart): never an extra auto duo. A group with core
    # players only covers the pairs with one of them in.
    _covered = {frozenset((a, b)) for s in stacks for a in s["players"] for b in s["players"]
                if a != b and (not s.get("core") or a in s["core"] or b in s["core"])}
    _apart = {frozenset(s["players"]) for s in _manual if s.get("type") in ("avoid", "apart", "no-queue")}
    hot = {pair for pair, c in co_play.items() if c >= STACKS_MIN}
    _hadj = defaultdict(set)
    for pair in hot:
        a, b = tuple(pair); _hadj[a].add(b); _hadj[b].add(a)
    _trio_pairs = set()
    _hnodes = sorted(_hadj)
    for i in range(len(_hnodes)):                 # auto trios: three players all mutually hot
        for j in range(i + 1, len(_hnodes)):
            if frozenset((_hnodes[i], _hnodes[j])) not in hot: continue
            for k in range(j + 1, len(_hnodes)):
                a, b, c = _hnodes[i], _hnodes[j], _hnodes[k]
                if frozenset((a, c)) in hot and frozenset((b, c)) in hot:
                    slugs = [_sl(a), _sl(b), _sl(c)]
                    if all(slugs) and frozenset(slugs) not in _have and not any(
                            frozenset(pr) in _apart for pr in ((slugs[0], slugs[1]), (slugs[0], slugs[2]), (slugs[1], slugs[2]))):
                        stacks.append({"type": "trio", "players": slugs, "source": "auto"})
                        _have.add(frozenset(slugs))
                        _trio_pairs |= {frozenset((a, b)), frozenset((a, c)), frozenset((b, c))}
    for pair in hot:                              # auto duos: hot pairs not folded into a trio/manual
        if pair in _trio_pairs: continue
        a, b = [_sl(x) for x in pair]
        if a and b and frozenset((a, b)) not in _have and frozenset((a, b)) not in _covered:
            stacks.append({"type": "duo", "players": [a, b], "source": "auto", "games": co_play[pair]})
            _have.add(frozenset((a, b)))
    # "friends_of": that player, everyone they queue with in the entries above (hand-kept and formed by playing
    # together; from an entry with core players only those, they're the friend) and the others joining them
    def _friends(who):
        out = []
        for s in stacks:
            if who in s["players"] and s.get("type") not in ("avoid", "apart"):
                out += s["players"] if not s.get("core") or who in s["core"] else s["core"]
        return out
    _of = {w: _friends(w) for w in {s["friends_of"] for s in _joiners}}
    for s in _joiners:
        w = s["friends_of"]; me = [x for x in s["players"] if x in _valid]
        if w not in _valid or len(me) < len(s["players"]):
            print(f"  ! stacks.json: friends_of {w}: {s['players']} has players BPL doesn't know"); continue
        pl = me + [w] + _of[w] + [x for o in _joiners if o["friends_of"] == w for x in o["players"]]
        pl = [x for x in dict.fromkeys(pl) if x in _valid and not any(frozenset((x, m)) in _apart for m in me)]
        stacks.append({**s, "players": pl})

    hist_path = os.path.join(DATA, "hist_rosters.json")
    hist_rosters = json.load(open(hist_path, encoding="utf-8")) if os.path.exists(hist_path) else {}
    team_by_key2 = {t["key"]: t for t in teams}
    mdir_a = os.path.join(DATA, "manual")
    manual_slugs_a = {os.path.splitext(f)[0] for f in os.listdir(mdir_a)} if os.path.isdir(mdir_a) else set()
    slug_to_team_a = {t["slug"]: t for t in teams}
    for tr in tournaments:
        att = []
        for row in hist_rosters.get(tr["slug"], []):
            pls = []
            for pl in row["players"]:
                k = norm_key(pl["name"])
                tgt = old2new.get(k)
                cur = pmap.get(norm_key(tgt) if tgt else k)
                # a human on a frozen line-up (an event completed with them on it): their own entry,
                # so they aren't a profile-less name (and aren't added a second time below)
                hum = None if cur else (_h_by_key.get(k) or next((x for x in solo_humans if pl.get("curSlug") and x["slug"] == pl["curSlug"]), None))
                if hum:
                    pls.append(_sh.attending_entry(hum))
                    continue
                pls.append({
                    "hist": pl["name"],
                    "name": cur["name"] if cur else (tgt or pl["name"]),
                    "slug": cur["slug"] if cur else None,
                    "iso": cur.get("iso", "") if cur else "",
                    "captain": pl.get("captain", False),
                })
            # resolve team via alias (typo/rebrand -> current team name + page)
            tkey = team_alias.get(norm_key(row["team"]), norm_key(row["team"]))
            tm = team_by_key2.get(tkey)
            # a rebrand (team_rebrands.json): the line-up keeps the name it played under, but belongs to
            # the new team's page (former players, core, the champion's titles)
            rb = None if tm else team_by_key2.get(team_rebrand.get(tkey))
            att.append({
                "team": tm["name"] if tm else row["team"],
                "teamSlug": tm["slug"] if tm else (rb["slug"] if rb else None),
                **({"rebrand": True} if rb else {}),
                "players": pls,
            })
        # site-run (manual) events: fill in any participating team not already covered by a
        # recorded line-up, using that team's current roster (additive, so partial hist_rosters
        # — e.g. only the ad-hoc amateur teams — still leave the pro teams' rosters showing).
        if tr["slug"] in manual_slugs_a:
            # participating team slugs: from stage team lists (works before any game is played)
            # plus standings, so every roster shows even in a brand-new event.
            part = []
            if tr.get("stages"):
                for st in tr["stages"]:
                    part += [t[1] for t in st.get("teams", []) if isinstance(t, (list, tuple)) and t[1]]
                    part += [s.get("teamSlug") for s in st.get("standings", [])]
            else:
                part += [s.get("teamSlug") for s in tr["standings"]]
            seen_t = {a.get("teamSlug") for a in att if a.get("teamSlug")}
            for ts in part:
                if not ts or ts in seen_t:
                    continue
                seen_t.add(ts)
                tm = slug_to_team_a.get(ts)
                if not tm:
                    continue
                att.append({
                    "team": tm["name"], "teamSlug": tm["slug"],
                    "players": [{"hist": rp["name"], "name": rp["name"], "slug": rp["slug"],
                                 "iso": rp.get("iso", ""), "captain": False} for rp in tm.get("roster", [])],
                })
            # a human on the team (solo_humans.json "team", from "joined"): on the line-up too, flagged
            # "human" (the BPL Bots app plays them as the human; their slug is their h- profile)
            for row in att:
                for h in solo_humans:
                    if _sh.on_team(h, norm_key(row["team"]), tr.get("date"), norm_key) and \
                            not any(pl.get("slug") == h["slug"] for pl in row["players"]):
                        row["players"].append(_sh.attending_entry(h))
        tr["attending"] = att

    # ---- events before their draw (manual "field"): Teams Attending = the field ----
    # Entrants by name get their team's current roster. A slot {"tbc", "from", "place"} is the place-N
    # team of another event (e.g. Challengers #1 -> Legends) once that event has a champion, with the
    # line-up it played there; until then it shows as TBC, marked with where it comes from.
    _tr_by_slug = {t["slug"]: t for t in tournaments}
    for tr in tournaments:
        if not tr.get("field") or tr.get("stages"):
            continue
        att = []
        for e in tr["field"]:
            if not e.get("tbc"):
                tm = slug_to_team_a.get(e.get("teamSlug"))
                att.append({"team": tm["name"] if tm else e.get("team", ""), "teamSlug": tm["slug"] if tm else None,
                            "inviteRank": e.get("rank"),
                            "players": [{"hist": rp["name"], "name": rp["name"], "slug": rp["slug"], "iso": rp.get("iso", ""),
                                         "captain": False} for rp in (tm.get("roster", []) if tm else [])]})
                continue
            src = _tr_by_slug.get(e.get("from"))
            src_name = src["name"] if src else (e.get("from") or "")
            frm = {"slug": e.get("from"), "name": src_name, "place": e.get("place"),
                   "short": re.sub(r"^BPL\s+|\s+\d{4}$", "", src_name)}
            got = None
            if src and src.get("champion"):
                got = next((x for x in src.get("finalStandings", []) if x.get("rank") == e.get("place")), None)
            if got:
                srow = next((r for r in src.get("attending", []) if (got.get("teamSlug") and r.get("teamSlug") == got["teamSlug"])
                             or norm_key(r.get("team", "")) == norm_key(got["name"])), None)
                # the team as it stands now, not the line-up that played there: a team with a page brings
                # its current roster; one without brings whoever currently plays for it (players who
                # left since don't come along, new signings do). The played line-up is the fallback.
                tm = slug_to_team_a.get(got.get("teamSlug"))
                if tm:
                    cur = list(tm.get("roster", []))
                else:
                    cur = [p_ for p_ in (pro + amateur) if norm_key(p_.get("team") or "") == norm_key(got["name"])]
                players = [{"hist": rp["name"], "name": rp["name"], "slug": rp["slug"], "iso": rp.get("iso", ""),
                            "captain": False} for rp in cur] if cur else (srow["players"] if srow else [])
                att.append({"team": got["name"], "teamSlug": got.get("teamSlug"), "players": players, "via": frm})
            else:
                att.append({"team": f"TBC · {frm['short']} #{e.get('place')}", "teamSlug": None, "players": [], "tbc": frm})
        tr["attending"] = att

    # ---- BPL team ranking (build/team_rank.py): opponent-weighted placements + results Elo + core rule.
    # Needs the attending rosters above (ad-hoc squad strength, who earned each result), so it runs here
    # and supersedes the placement-only compute_team_points() pass earlier in the build.
    # prize money: payouts by placement, split between each team's line-up (needs the rosters above)
    prize_mod.apply_earnings(tournaments, pro + amateur + solo, teams)
    # a human on a paid line-up: their share (the split already counts them) goes on their profile
    _h_slug = {h["slug"]: h for h in solo_humans}
    for tr in tournaments:
        for pz in tr.get("prizes") or []:
            row = next((r for r in tr.get("attending", []) if (pz.get("teamSlug") and r.get("teamSlug") == pz["teamSlug"])
                        or norm_key(r.get("team", "")) == norm_key(pz.get("name") or "")), None)
            for pl in (row or {}).get("players", []):
                h = _h_slug.get(pl.get("slug")) if pl.get("human") else None
                if h and pz.get("perPlayer"):
                    h["earnings"] = h.get("earnings", 0) + pz["perPlayer"]
                    h.setdefault("prizeHistory", []).append({"event": tr["name"], "slug": tr["slug"], "date": tr.get("date"),
                                                             "place": pz["rank"], "team": row["team"], "amount": pz["perPlayer"]})
    # market values, transfer fees and team budgets (build/economy.py)
    import economy
    economy.apply(pro, pro + amateur + solo, teams, tournaments, DATA)

    import team_rank
    team_rank.apply(teams, tournaments, pro + amateur + solo, TIER_POINT_MULT, _placement_points, _group_points)
    import elo as _elo_mod                 # win chance for upcoming/live matches (from the line-ups' Rating Points)
    print(f"odds: {_elo_mod.upcoming_odds(tournaments, pro, norm_key)} upcoming matches priced")

    # ---- Nations Cup: each nation's team = the winning squad from its qualifier ----
    # A qualifier carries "nationTeam" (e.g. "Team Singapore"); once it has a champion (the
    # winning squad), copy that squad's five players onto the matching Nations Cup team. Until
    # then the pre-seeded placeholder squad stays.
    _nc = next((tr for tr in tournaments if tr["slug"] == "bpl-nations-cup-2026"), None)
    if _nc:
        for tr in tournaments:
            nt, champ = tr.get("nationTeam"), tr.get("champion")
            if not nt or not champ:
                continue
            qrow = next((r for r in tr.get("attending", []) if norm_key(r["team"]) == norm_key(champ)), None)
            ncrow = next((r for r in _nc.get("attending", []) if norm_key(r["team"]) == norm_key(nt)), None)
            if qrow and ncrow:
                ncrow["players"] = qrow["players"]

    # ---- in-progress ad-hoc tournament teams override a player's displayed team ----
    # While a site-run event is live, show each ad-hoc-team player their tournament team instead
    # of "—" (e.g. amateur free agents on a Bot Pro Cup roster). Ad-hoc = a team with no page
    # (teamSlug is None). Pro players keep their real team. Reverts to "—" once the event finishes
    # (a champion exists), where the promote-to-pro / disband rules then apply.
    _prov_keys = {t["key"] for t in teams if t.get("provisional")}
    _disb_path = os.path.join(DATA, "disbanded_teams.json")
    _disbanded = {norm_key(n) for n in (json.load(open(_disb_path, encoding="utf-8")).get("teams", []) if os.path.exists(_disb_path) else [])}
    for tr in tournaments:
        if tr["slug"] not in manual_slugs_a or tr.get("champion") or "nations-cup" in tr["slug"]:
            continue                          # national-team players keep their real club team
        for row in tr.get("attending", []):
            # disbanded teams stay on the attending roster (who played) but no longer re-home their
            # players — those revert to free agency (or to a team pinned in the amateur sheet).
            if norm_key(row["team"]) in _disbanded:
                continue
            # real pro team page keeps its own roster/team; provisional teams aren't pro yet,
            # so their (amateur) players still show the team name.
            if row.get("teamSlug") and norm_key(row["team"]) not in _prov_keys:
                continue
            # a team with no games left in the event keeps showing on its players until they're moved
            # (transferred or released since the event began): then their profile follows the move.
            # (A leaderboard event like Challengers 2026 has every team "finished" once the groups end.)
            _done = manual_mod.team_finished(tr["slug"], row["team"])
            for pl in row["players"]:
                p = slug_to_player.get(pl.get("slug"))
                if _done and p and manual_mod.moved_since(p["name"], tr.get("date")):
                    continue
                # show the tournament team for anyone with no real pro team right now: amateur-origin
                # players (the pro+amateur pools are merged, so key off amateurOrigin, not pool) AND
                # pro-origin free agents (no current team) — otherwise a free agent on an ad-hoc roster
                # would silently drop out of the line-up (and the veto bot_add lines).
                if p and (p.get("amateurOrigin") or not (p.get("team") or "").strip()):
                    p["team"] = row["team"]
                    p["teamTourney"] = tr["name"]

    # ---- provisional teams source their current roster from the combined tournament pool ----
    # (matched by team name; their players live in the merged pool now). Done after the override.
    _prov_teams = [t for t in teams if t.get("provisional")]
    if _prov_teams:
        am_by_key = defaultdict(list)
        for p in pro:
            k = norm_key(p.get("team", ""))
            if k:
                am_by_key[k].append(p)
        for t in _prov_teams:
            t["roster"] = sorted(am_by_key.get(t["key"], []), key=lambda p: -(p["rating"] or 0))
            isos = [p.get("iso") for p in t["roster"] if p.get("iso") and p["iso"] != "neutral"]
            if isos:
                iso_count = defaultdict(int)
                for i in isos:
                    iso_count[i] += 1
                origin_iso = max(iso_count, key=lambda i: (iso_count[i], i))
                t["region"] = team_region(isos, origin_iso)
                t["originIso"] = origin_iso
                t["originCountry"] = next((p.get("nat", "") for p in t["roster"] if p.get("iso") == origin_iso), "")

    # Per-map W/L keyed by team DISPLAY NAME, across every event. Ad-hoc and national teams carry
    # no team slug (aTeam/bTeam are null), so slug-based map_rec above misses them — this keys off
    # the a/b names instead. Scanned each build, so recording any new game's scoreboard feeds it.
    _name_map_rec = defaultdict(lambda: defaultdict(lambda: [0, 0]))   # team name -> map -> [w, l]
    for tr in tournaments:
        if tr.get("playerStats") is False or (tr.get("rules") or {}).get("maxRounds", 24) < 24:   # MR1 pistols (Pistol Palace): no map profile
            continue
        mlist = ([m for st in tr.get("stages", []) for rd in st["rounds"] for m in rd["matches"]]
                 if tr.get("stages") else [m for rd in tr.get("bracket", []) for m in rd["matches"]])
        for m in mlist:                              # stages OR bracket, never both (shared objects)
            for mp in (m.get("stats") or {}).get("maps", []):
                cm = _mapkey.get((mp.get("map") or "").strip().lower())
                sa, sb = mp.get("scoreA"), mp.get("scoreB")
                if not cm or sa is None or sb is None or sa == sb:
                    continue
                a, b = m.get("a"), m.get("b")
                if a: _name_map_rec[a][cm][0 if sa > sb else 1] += 1
                if b: _name_map_rec[b][cm][1 if sa > sb else 0] += 1

    # ---- map profiles for ad-hoc amateur teams (for the veto simulator) — in-progress events ----
    # Same lifecycle as the team override above: available while the event is live, gone once it
    # finishes (unless a team is promoted to pro and gains its own page). Per map, in priority:
    #   1) the team's OWN recorded games once it has a real sample (2+ maps),
    #   2) else ESTIMATED — the average of its roster players' real per-map win rates (e.g. Nations
    #      Cup form), which the team's own results replace as they come in,
    #   3) else a seeded projection around a base set by the roster's average Rating Points.
    adhoc_map_teams = []
    for tr in tournaments:
        if tr["slug"] not in manual_slugs_a or tr.get("champion") or "nations-cup" in tr["slug"]:
            continue                          # national teams are temporary; not veto teams
        for row in tr.get("attending", []):
            if row.get("teamSlug"):
                continue
            rs = [slug_to_player[pl["slug"]]["rating"] for pl in row["players"]
                  if pl.get("slug") and slug_to_player.get(pl["slug"]) and slug_to_player[pl["slug"]].get("rating") is not None]
            avg = sum(rs) / len(rs) if rs else 1.0
            base = max(0.38, min(0.60, 0.5 + (avg - 1.0) * 0.9))
            stats = {}
            for cm in STATS_MAPS:
                tw, tl = _name_map_rec.get(row["team"], {}).get(cm, [0, 0]); tg = tw + tl
                if tg >= 2:                               # the team's OWN games -> real, replaces the estimate
                    stats[cm] = {"w": tw, "l": tl, "g": tg, "wr": round(tw / tg, 3), "real": True, "est": False}
                    continue
                wrs, sample = [], 0                       # else: roster players who've actually played this map
                for pl in row["players"]:
                    w, l = player_map_rec.get(pl.get("slug"), {}).get(cm, [0, 0])
                    if w + l > 0:
                        wrs.append(w / (w + l)); sample += w + l
                if wrs:                                   # estimate from the players' own map form
                    stats[cm] = {"w": tw, "l": tl, "g": 0, "wr": round(sum(wrs) / len(wrs), 3),
                                 "real": False, "est": True, "estN": len(wrs), "estMaps": sample}
                else:                                     # nobody has played it -> seeded projection
                    off = (_seed(row["team"] + "|" + cm) % 4200) / 10000.0 - 0.21
                    stats[cm] = {"w": tw, "l": tl, "g": 0, "wr": round(max(0.20, min(0.82, base + off)), 3),
                                 "real": False, "est": False}
            order = sorted(POOL_MAPS, key=lambda cm: (-stats[cm]["wr"], cm))
            adhoc_map_teams.append({"name": row["team"], "slug": "adhoc-" + norm_key(row["team"]),
                                    "mapStats": stats, "bestMaps": order[:2],
                                    "worstMaps": [order[-1], order[-2]], "adhoc": True, "event": tr["name"]})

    # A nation team is exactly the squad that won its qualifier (same five players), matched by
    # roster so an all-star pick that differs falls back to the seeded profile.
    _qual_squad_by_roster = {}
    for tr in tournaments:
        if not tr["slug"].startswith("nations-cup-qualifier-"):
            continue
        for row in tr.get("attending", []):
            key = frozenset(pl["slug"] for pl in row.get("players", []) if pl.get("slug"))
            if key:
                _qual_squad_by_roster[key] = row["team"]

    # ---- map profiles for Nations Cup national teams (veto "Nation Teams") ----
    nation_map_teams = []
    _ncv = next((tr for tr in tournaments if tr["slug"] == "bpl-nations-cup-2026"), None)
    if _ncv:
        _nc_champ = _ncv.get("champion")          # once the Cup is over, only the winner stays in the veto
        for row in _ncv.get("attending", []):
            if not row.get("players"):
                continue                          # a TBC team (qualifier undecided) has no roster yet
            if _nc_champ and row["team"] != _nc_champ:
                continue                          # event finished -> drop the beaten nations
            rs = [slug_to_player[pl["slug"]]["rating"] for pl in row["players"]
                  if pl.get("slug") and slug_to_player.get(pl["slug"]) and slug_to_player[pl["slug"]].get("rating") is not None]
            avg = sum(rs) / len(rs) if rs else 1.0
            base = max(0.38, min(0.60, 0.5 + (avg - 1.0) * 0.9))
            stats = {}
            for cm in STATS_MAPS:
                off = (_seed(row["team"] + "|" + cm) % 4200) / 10000.0 - 0.21
                stats[cm] = {"w": 0, "l": 0, "g": 0, "wr": round(max(0.20, min(0.82, base + off)), 3), "real": False}
            # overlay real form: this nation's own games (as "Team X") + the qualifier squad it
            # was built from. Any future Nations Cup result flows in here on the next rebuild.
            names = [row["team"]]
            squad = _qual_squad_by_roster.get(frozenset(pl["slug"] for pl in row["players"] if pl.get("slug")))
            if squad and squad != row["team"]:
                names.append(squad)
            for cm in STATS_MAPS:
                w = sum(_name_map_rec[n].get(cm, [0, 0])[0] for n in names)
                l = sum(_name_map_rec[n].get(cm, [0, 0])[1] for n in names)
                g = w + l
                if g >= 1:
                    stats[cm] = {"w": w, "l": l, "g": g, "wr": round(w / g, 3), "real": True}
            order = sorted(POOL_MAPS, key=lambda cm: (-stats[cm]["wr"], cm))
            nation_map_teams.append({"name": row["team"], "slug": "nation-" + norm_key(row["team"]),
                                     "mapStats": stats, "bestMaps": order[:2],
                                     "worstMaps": [order[-1], order[-2]], "nation": True})

    # ---- map profiles for the qualifier squads (veto "Nation Qualifiers") ----
    # Same temporary lifecycle as the ad-hoc teams: a qualifier's squad teams are only
    # veto-selectable while that qualifier is live. Once it finishes they retire from the
    # simulator (their real per-map form is carried forward onto the nation team below).
    qualifier_map_teams = []
    for tr in tournaments:
        if not tr["slug"].startswith("nations-cup-qualifier-") or tr.get("champion"):
            continue
        for row in tr.get("attending", []):
            if not row.get("players"):
                continue
            rs = [slug_to_player[pl["slug"]]["rating"] for pl in row["players"]
                  if pl.get("slug") and slug_to_player.get(pl["slug"]) and slug_to_player[pl["slug"]].get("rating") is not None]
            avg = sum(rs) / len(rs) if rs else 1.0
            base = max(0.38, min(0.60, 0.5 + (avg - 1.0) * 0.9))
            stats = {}
            for cm in STATS_MAPS:
                off = (_seed(row["team"] + "|" + cm) % 4200) / 10000.0 - 0.21
                stats[cm] = {"w": 0, "l": 0, "g": 0, "wr": round(max(0.20, min(0.82, base + off)), 3), "real": False}
            order = sorted(POOL_MAPS, key=lambda cm: (-stats[cm]["wr"], cm))
            qualifier_map_teams.append({"name": row["team"], "slug": "qual-" + norm_key(row["team"]),
                                        "mapStats": stats, "bestMaps": order[:2],
                                        "worstMaps": [order[-1], order[-2]], "nation": True})

    # ---- per-player team history (chronological, from attending rosters) ----
    player_teams = defaultdict(dict)  # player slug -> {teamName: {teamSlug, isPro, first, years}}
    for tr in sorted(tournaments, key=lambda t: t["date"]):
        for row in tr["attending"]:
            for pl in row["players"]:
                if not pl["slug"]:
                    continue
                ts_ = None if row.get("rebrand") else row["teamSlug"]     # the old name was a team of its own then
                e = player_teams[pl["slug"]].setdefault(row["team"], {
                    "teamSlug": ts_, "isPro": bool(ts_),
                    "first": tr["date"], "years": set(), "roster": []})
                e["first"] = min(e["first"], tr["date"])
                e["years"].update(y for y in (tr["date"][:4], tr["year"]) if y)     # both, for an event over New Year
                e["roster"] = row["players"]  # loop is date-ascending, so this ends as the latest lineup
    # ensure each pro player's CURRENT team (from the roster/sheet) is in their career history,
    # even if no historical line-up captured it (e.g. a 2026 move into a manual event)
    import extras
    cur_date = extras.league_now(tournaments)
    cur_year = cur_date[:4]
    for p in pro:
        tn = p.get("team")
        tm = team_by_key.get(norm_key(tn)) if tn else None
        if not tm:
            continue                                  # teamless / not a known pro team
        existing = next((v for v in player_teams[p["slug"]].values()
                         if v["teamSlug"] == tm["slug"]), None)
        if existing:
            if cur_year:
                existing["years"].add(cur_year)       # already known — ensure current year present
        else:
            player_teams[p["slug"]][tm["name"]] = {
                "teamSlug": tm["slug"], "isPro": True, "first": cur_date,
                "years": {cur_year} if cur_year else set(),
                "roster": [{"name": rp["name"], "slug": rp["slug"], "iso": rp.get("iso", ""),
                            "captain": False} for rp in tm.get("roster", [])]}
    slug_to_player = {}
    for pool in (pro, amateur, solo):
        for p in pool:
            slug_to_player.setdefault(p["slug"], p)
    transfers = []   # chronological roster-move feed (player left team A -> joined team B)
    # a rebrand isn't a transfer (data/team_rebrands.json {old name: new name}; past events keep the old name)
    _rb_p = os.path.join(DATA, "team_rebrands.json")
    _rebrands = {(norm_key(a), norm_key(b)) for a, b in json.load(open(_rb_p, encoding="utf-8")).items()} if os.path.exists(_rb_p) else set()
    for slug, teams_map in player_teams.items():
        p = slug_to_player.get(slug)
        if not p:
            continue
        ordered = sorted(teams_map.items(), key=lambda kv: kv[1]["first"])
        p["teamHistory"] = [{
            "team": name, "teamSlug": e["teamSlug"], "isPro": e["isPro"],
            "years": sorted(e["years"]), "roster": e["roster"],
        } for name, e in ordered]
        prev = None
        for k, (name, e) in enumerate(ordered):
            entry = {"team": name, "teamSlug": e["teamSlug"], "isPro": e["isPro"], "date": e["first"]}
            # a rebrand from any earlier team of theirs (an ad-hoc national squad can sit in between)
            if prev and any((norm_key(x), norm_key(name)) in _rebrands for x, _ in ordered[:k]):
                prev = entry
                continue
            transfers.append({
                "type": "transfer" if prev else "debut",
                "player": p["name"], "playerSlug": p["slug"], "iso": p.get("iso", ""),
                "fromTeam": prev["team"] if prev else None,
                "fromSlug": prev["teamSlug"] if prev else None,
                "toTeam": name, "toSlug": e["teamSlug"], "toPro": e["isPro"],
                "date": e["first"],
            })
            prev = entry
    transfers.sort(key=lambda t: t["date"], reverse=True)

    # ---- manual roster moves (user-directed post-event swaps, incl. releases to free agency) ----
    rmp = os.path.join(DATA, "roster_moves.json")
    if os.path.exists(rmp):
        _tbk = {t["key"]: t for t in teams}
        for mv in json.load(open(rmp, encoding="utf-8")):
            p = pmap.get(norm_key(mv.get("player", "")))
            if not p:
                continue
            def _side(nm):
                tm = _tbk.get(norm_key(nm)) if nm else None
                return (nm or None, tm["slug"] if tm else None)   # unknown name (e.g. 'Free agent') shows plainly
            fromName, fromSlug = _side(mv.get("from"))
            toName, toSlug = _side(mv.get("to"))
            # drop any auto-generated entry this move supersedes (same player + same real destination)
            if toSlug:
                transfers[:] = [t for t in transfers if not (t["playerSlug"] == p["slug"] and t.get("toSlug") == toSlug)]
            elif toName:                      # a team with no page: the same move worked out from the roster of its next event
                transfers[:] = [t for t in transfers if not (t["playerSlug"] == p["slug"] and not t.get("toSlug") and (t.get("date") or "") >= mv.get("date", "")
                                                             and norm_key(t.get("toTeam") or "") == norm_key(toName))]
            transfers.append({
                "type": "transfer", "player": p["name"], "playerSlug": p["slug"], "iso": p.get("iso", ""),
                "fromTeam": fromName, "fromSlug": fromSlug, "toTeam": toName, "toSlug": toSlug,
                "toPro": bool(toSlug), "date": mv.get("date", cur_date), "fee": int(mv.get("fee") or 0) or None})
        transfers.sort(key=lambda t: t["date"], reverse=True)

    # ---- per-team former players (inverted from historical attending rosters) ----
    team_seen = defaultdict(dict)   # teamSlug -> {playerSlug: {name, iso, years:set()}}
    for tr in tournaments:
        yr = tr.get("year")
        for row in tr["attending"]:
            ts = row.get("teamSlug")
            if not ts:
                continue
            for pl in row["players"]:
                if not pl.get("slug") or pl.get("human"):     # humans: their team is on their own profile
                    continue
                e = team_seen[ts].setdefault(pl["slug"],
                        {"name": pl["name"], "iso": pl.get("iso", ""), "years": set()})
                e["years"].update(y for y in ((tr.get("date") or "")[:4], yr) if y)     # both, for an event over New Year
    # a recorded release keeps the player's tenure on that team through the move's year, even if
    # the team played no event that year (event history alone would cut it off early).
    if os.path.exists(rmp):
        _tbk_fp = {t["key"]: t for t in teams}
        for mv in json.load(open(rmp, encoding="utf-8")):
            fr = _tbk_fp.get(norm_key(mv.get("from", "")))
            p = pmap.get(norm_key(mv.get("player", "")))
            yr = (mv.get("date", "") or "")[:4]
            if fr and p and yr:
                e = team_seen[fr["slug"]].setdefault(p["slug"],
                        {"name": p["name"], "iso": p.get("iso", ""), "years": set()})
                e["years"].add(yr)
    for t in teams:
        cur = {p["slug"] for p in t.get("roster", [])}
        former = []
        for pslug, info in team_seen.get(t["slug"], {}).items():
            if pslug in cur:
                continue                          # still on the roster
            cp = slug_to_player.get(pslug)
            now = team_by_key2.get(norm_key(cp["team"])) if cp and cp.get("team") else None
            former.append({
                "slug": pslug, "name": info["name"], "iso": info["iso"],
                "years": sorted(info["years"]),
                "nowTeam": now["name"] if now else (cp["team"] if cp else ""),
                "nowTeamSlug": now["slug"] if now else None,
            })
        former.sort(key=lambda x: (x["years"][-1] if x["years"] else "", x["name"].lower()), reverse=True)
        t["formerPlayers"] = former

    # ---- manually-added former players (predate recorded event rosters, e.g. banned) ----
    fpx_path = os.path.join(DATA, "former_players_extra.json")
    fpx = json.load(open(fpx_path, encoding="utf-8")) if os.path.exists(fpx_path) else {}
    for t in teams:
        extra = fpx.get(t["slug"])
        if not extra:
            continue
        have = {f["name"].lower() for f in t["formerPlayers"]}
        for e in extra:
            if not isinstance(e, dict) or not e.get("name") or e["name"].lower() in have:
                continue
            t["formerPlayers"].append({
                "slug": e.get("slug"), "name": e["name"], "iso": e.get("iso", ""),
                "years": [str(y) for y in e.get("years", [])],
                "nowTeam": "", "nowTeamSlug": None,
                "status": e.get("status"), "replacedBy": e.get("replacedBy"),
            })
        t["formerPlayers"].sort(key=lambda x: (x["years"][-1] if x["years"] else "", x["name"].lower()), reverse=True)

    # ---- humans who left their team (solo_humans.json "left", 8 Nov 2026: CGreyIce off Eiromancers) ----
    # A former player on that team's page (flagged human, a free agent now) and h["formerTeam"] on
    # their profile. "team" comes off the output so the boards show them teamless; the events they
    # played before "left" keep them on those line-ups (on_team above), with their stats and prize money.
    for h in solo_humans:
        if not (h.get("team") and h.get("left")):
            continue
        tm = team_by_key.get(norm_key(h["team"]))
        if not tm:
            continue
        y0, y1 = (h.get("joined") or h["left"])[:4], h["left"][:4]
        yrs = [str(y) for y in range(int(y0), int(y1) + 1)]
        h["formerTeam"] = {"name": tm["name"], "slug": tm["slug"], "joined": h.get("joined"), "left": h["left"],
                           "role": h.get("role")}
        tm.setdefault("formerPlayers", []).append({
            "slug": h["slug"], "name": h["name"], "iso": h.get("iso", ""), "years": yrs,
            "human": True, "kind": h["kind"], "role": h.get("role"), "joined": h.get("joined"), "left": h["left"],
            "nowTeam": "", "nowTeamSlug": None})
        tm["formerPlayers"].sort(key=lambda x: (x["years"][-1] if x["years"] else "", x["name"].lower()), reverse=True)
        for k in ("team", "role", "joined", "left"):
            h.pop(k, None)

    # ---- also-known-as (former names) per current player ----
    nc_raw = json.load(open(ncp, encoding="utf-8")) if os.path.exists(ncp) else {}
    aka = defaultdict(list)
    for old, cur in nc_raw.items():
        pp = pmap.get(norm_key(cur))
        if pp and norm_key(old) != norm_key(cur):
            aka[pp["slug"]].append(old)
    for slug, olds in aka.items():
        if slug in slug_to_player:
            seen, uniq = set(), []
            for o in olds:
                if norm_key(o) not in seen:
                    seen.add(norm_key(o)); uniq.append(o)
            slug_to_player[slug]["aka"] = uniq

    # ---- player honors: titles won (on the champion's event roster) + event MVPs ----
    for tr in tournaments:
        # titles: skipped for noHonors (selection/qualifier events award no titles). MVP is
        # still awarded for every event with recorded scoreboards, any tier — see below.
        if not tr.get("noHonors"):
            # champion's roster: resolved team by slug, else (ad-hoc champion, e.g. a Nations Cup
            # "Team Singapore") the attending row matched by champion name.
            ct = tr.get("championTeam")
            row = None
            if ct:
                row = next((r for r in tr["attending"] if r.get("teamSlug") == ct), None)
            elif tr.get("champion"):
                row = next((r for r in tr["attending"] if norm_key(r.get("team", "")) == norm_key(tr["champion"])), None)
            if row:
                for pl in row["players"]:
                    p = slug_to_player.get(pl.get("slug"))
                    if p:
                        p.setdefault("titles", []).append({
                            "event": tr["name"], "slug": tr["slug"], "tier": tr["tier"],
                            "tierLabel": tr["tierLabel"], "year": tr["year"], "team": row["team"]})
            # silver/bronze for AD-HOC podium teams (e.g. Nations Cup "Team Korea"/"Team Indonesia").
            # Pro-team podiums are inferred client-side from the team page; ad-hoc teams have none,
            # so award them here off the finalStandings runner-up / 3rd-place rows.
            for _res, _medal in (("Runner-up", "s"), ("3rd Place", "b")):
                fst = next((s for s in (tr.get("finalStandings") or []) if s.get("result") == _res), None)
                if not fst or fst.get("teamSlug"):        # no such placement, or it's a real (pro) team
                    continue
                prow = next((r for r in tr["attending"] if norm_key(r.get("team", "")) == norm_key(fst["name"])), None)
                if not prow:
                    continue
                for pl in prow["players"]:
                    p = slug_to_player.get(pl.get("slug"))
                    if p:
                        p.setdefault("podiums", []).append({
                            "m": _medal, "event": tr["name"], "slug": tr["slug"], "tier": tr["tier"],
                            "tierLabel": tr["tierLabel"], "year": tr["year"], "team": prow["team"]})
        # event MVP from any recorded scoreboards (every tournament, any tier; none for a team-results-only event)
        agg = {}
        # MR1 (Pistol Palace): rating over all rounds played (a 2-round map weighs 2 rounds), and at least 4 maps
        # (or every map so far, early on)
        short_ev = (tr.get("rules") or {}).get("maxRounds", 24) < 24
        def _scan(rounds):
            for rd in rounds:
                for m in rd["matches"]:
                    for mp in ([] if tr.get("playerStats") is False else m.get("stats", {}).get("maps", [])):
                        R = (mp.get("scoreA") or 0) + (mp.get("scoreB") or 0)
                        for pl in mp.get("players", []):
                            s = pl.get("slug")
                            if not s:
                                continue
                            a = agg.setdefault(s, {"mvp": 0, "k": 0, "team": "", "maps": 0, "rt": 0.0, "w": 0})
                            a["mvp"] += int(pl.get("mvp", 0)); a["k"] += int(pl.get("k", 0))
                            if R:
                                a["maps"] += 1; a["w"] += R if short_ev else 1
                                a["rt"] += (R if short_ev else 1) * (0.44 * (pl.get("k", 0) / R / 0.707) + 0.25 * ((R - pl.get("d", 0)) / R / 0.293)
                                            + 0.24 * (pl.get("score", 0) / R / 1.793) + 0.07 * (pl.get("a", 0) / R / 0.108))
                            if pl.get("team"):
                                a["team"] = pl["team"]   # team the player represented in THIS event
        # scan stages OR the flattened bracket — never both (a multi-stage event stores every
        # match in both, so scanning both double-counts every stat, e.g. qebo's 11 MVPs -> 22).
        if tr.get("stages"):
            for st in tr["stages"]:
                _scan(st["rounds"])
        else:
            _scan(tr.get("bracket", []))
        if agg:
            # MVP = best average HLTV-style map rating among players who played at least half as many maps
            # as the busiest player (so deep runs count); MVP rounds break ties. No usable scores -> MVP rounds.
            most = max(a["maps"] for a in agg.values())
            pool = {s_: a for s_, a in agg.items() if most and a["maps"] >= max(min(4, most) if short_ev else 2, most / 2)}
            if pool:
                best = max(pool.items(), key=lambda kv: (kv[1]["rt"] / kv[1]["w"], kv[1]["mvp"]))
            else:
                best = max(agg.items(), key=lambda kv: (kv[1]["mvp"], kv[1]["k"]))
            p = slug_to_player.get(best[0])
            if p:
                p.setdefault("mvpAwards", []).append({
                    "event": tr["name"], "slug": tr["slug"], "year": tr["year"]})
                # crown the event MVP on the tournament too (for the tournament page)
                tr["mvp"] = {"name": p["name"], "slug": p["slug"], "iso": p.get("iso", ""),
                             "team": best[1].get("team") or p.get("team", ""),   # in-event team
                             "mvpRounds": best[1]["mvp"], "kills": best[1]["k"], "maps": best[1]["maps"],
                             "rating": round(best[1]["rt"] / best[1]["w"], 2) if pool else None}
    for p in (pro + amateur + solo):
        if p.get("titles"):
            p["titles"].sort(key=lambda x: x["year"], reverse=True)

    # ---- head-to-head team records + per-team chronological results (form/streak) ----
    h2h = defaultdict(lambda: defaultdict(lambda: {"w": 0, "l": 0}))
    team_matches = defaultdict(list)
    for tr in tournaments:
        ri = 0
        for rd in tr["bracket"]:
            for m in rd["matches"]:
                a, b, w = m.get("aTeam"), m.get("bTeam"), m.get("w")
                if w not in (1, 2):
                    continue
                if m.get("a") == "(bye)" or m.get("b") == "(bye)":
                    continue                 # a bye isn't a played match — no win, no form entry
                if a and b:  # both current teams -> head-to-head
                    if w == 1:
                        h2h[a][b]["w"] += 1; h2h[b][a]["l"] += 1
                    else:
                        h2h[a][b]["l"] += 1; h2h[b][a]["w"] += 1
                base = {"date": tr["date"], "event": tr["name"], "eventSlug": tr["slug"], "ord": ri}
                if a:
                    team_matches[a].append({**base, "opp": m.get("b"), "oppSlug": b,
                                            "result": "W" if w == 1 else "L", "sf": m.get("sa"), "sa2": m.get("sb")})
                if b:
                    team_matches[b].append({**base, "opp": m.get("a"), "oppSlug": a,
                                            "result": "W" if w == 2 else "L", "sf": m.get("sb"), "sa2": m.get("sa")})
                ri += 1
    for t in teams:
        recs = h2h.get(t["slug"], {})
        t["h2h"] = sorted(
            [{"opp": o, "oppName": slug_to_team[o]["name"], "w": r["w"], "l": r["l"]}
             for o, r in recs.items() if o in slug_to_team and o != t["slug"]],
            key=lambda x: (-(x["w"] + x["l"]), -x["w"]))
        ms = sorted(team_matches.get(t["slug"], []), key=lambda x: (x["date"], x["ord"]))
        t["recentResults"] = [{"date": m["date"], "event": m["event"], "eventSlug": m["eventSlug"],
                               "opp": m["opp"], "oppSlug": m["oppSlug"], "result": m["result"],
                               "sf": m["sf"], "sa": m["sa2"]} for m in ms[-10:]]
        last, streak = None, 0
        for m in reversed(ms):
            if last is None:
                last, streak = m["result"], 1
            elif m["result"] == last:
                streak += 1
            else:
                break
        t["streak"] = (last + str(streak)) if last else ""

    # ---- all-time longest win streak (per team, across group-stage AND bracket matches) ----
    allm = defaultdict(list)
    for tr in tournaments:
        seq = 0
        ordered = []
        # stages already contain every match (groups + playoffs); bracket is a flattened
        # DUPLICATE of them for multi-stage events — scan one or the other, never both.
        if tr.get("stages"):
            for st in tr["stages"]:
                for rd in st["rounds"]:
                    ordered += rd["matches"]
        else:
            for rd in tr.get("bracket", []):
                ordered += rd["matches"]
        for m in ordered:
            w = m.get("w")
            if w not in (1, 2) or m.get("a") == "(bye)" or m.get("b") == "(bye)":
                continue
            a, b = m.get("aTeam"), m.get("bTeam")
            base = {"date": tr["date"], "event": tr["name"], "eventSlug": tr["slug"], "ord": seq}
            if a:
                allm[a].append({**base, "res": "W" if w == 1 else "L", "opp": m.get("b")})
            if b:
                allm[b].append({**base, "res": "W" if w == 2 else "L", "opp": m.get("a")})
            seq += 1
    for t in teams:
        ms = sorted(allm.get(t["slug"], []), key=lambda x: (x["date"], x["ord"]))
        def longest_streak(res_char):
            best = cur = 0
            best_start = best_end = cur_start = None
            for m in ms:
                if m["res"] == res_char:
                    if cur == 0:
                        cur_start = m
                    cur += 1
                    if cur > best:
                        best, best_start, best_end = cur, cur_start, m
                else:
                    cur = 0
            return ({"len": best,
                     "startEvent": best_start["event"], "startDate": best_start["date"],
                     "endEvent": best_end["event"], "endSlug": best_end["eventSlug"],
                     "endDate": best_end["date"]} if best >= 2 else None)
        t["longestWinStreak"] = longest_streak("W")
        t["longestLossStreak"] = longest_streak("L")

    # ---- news / articles (admin-authored) ----
    ap = os.path.join(DATA, "articles.json")
    articles = json.load(open(ap, encoding="utf-8")) if os.path.exists(ap) else []
    # [[wiki links]] -> real links and a snippet for each; articles written ahead join on their day (build/release_queue.py)
    import release_queue, wikilinks
    articles += release_queue.due(a.get("slug") for a in articles)
    _wix = wikilinks.Index(pro + amateur + solo, teams, tournaments, DATA)
    for a in articles:
        release_queue.finish(a, _wix)
    release_queue.order(articles)

    # ---- Hall of Fame (curated inductees; app resolves slugs to profiles) ----
    hof_path = os.path.join(DATA, "hall_of_fame.json")
    hall_of_fame = json.load(open(hof_path, encoding="utf-8")) if os.path.exists(hof_path) else {"players": [], "teams": []}

    # ---- all-time biggest single rank climb (persisted so it STICKS past the event that set it) ----
    # rankDelta only reflects the most recent match, so it resets each build. We remember the largest
    # positive climb ever observed in data/rank_climb_record.json and only overwrite it when beaten.
    rc_path = os.path.join(DATA, "rank_climb_record.json")
    rank_climb = json.load(open(rc_path, encoding="utf-8")) if os.path.exists(rc_path) else {}
    _ref_date = extras.league_now(tournaments)
    _best = max((p for p in pro if (p.get("rankDelta") or 0) > 0), key=lambda p: p["rankDelta"], default=None)
    if _best and _best["rankDelta"] > rank_climb.get("delta", 0):
        rank_climb = {"slug": _best["slug"], "name": _best["name"],
                      "delta": _best["rankDelta"], "date": _ref_date}
        json.dump(rank_climb, open(rc_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    # ---- player bios: regenerated from the finished live data on every build (build/bio_engine.py),
    # so they always match current team/role/rank/stats/results. Hand-written lore notes
    # (data/player_bio_notes.json) ride along only while the facts they were written against hold.
    from bio_engine import build_bios
    build_bios(pro, amateur, solo, tournaments, teams, hall_of_fame, DATA, rank_climb)

    # ---- rating / ranking history (build/history.py): rebuilt from recorded scoreboards (players)
    # and completed events (teams) every build, so profile charts always end on the live numbers ----
    import history
    _hist = history.build(pro, teams)
    history_events = _hist["events"]

    # ---- rifler sub-roles (entry / lurker / anchor / support), kept with each player (build/subroles.py).
    # Last thing before the output: every team's line-up is final by now (ad-hoc and provisional
    # teams are filled in late in the build).
    import subroles as _subroles
    _subroles.apply(pro + amateur, DATA, norm_key, lambda p: p.get("rating") or 0)

    # ---- amateur teams (no team page) for the region rankings: whoever currently plays for each ----
    _page_keys = {norm_key(t["name"]) for t in teams}
    _am_players = defaultdict(list)
    for p_ in pro + amateur:
        tn = (p_.get("team") or "").strip()
        if not tn or tn.startswith("Ω") or norm_key(tn) in _page_keys or norm_key(tn) in ("freeagent", "teamless"):
            continue
        _am_players[tn].append(p_)
    _last_event = {}
    for tr_ in sorted((x for x in tournaments if x.get("date")), key=lambda x: x["date"]):
        for r_ in tr_.get("attending", []):
            _last_event[norm_key(r_.get("team", ""))] = {"name": tr_["name"], "slug": tr_["slug"], "date": tr_["date"]}
    amateur_teams = []
    for tn, ps in _am_players.items():
        isos = [x.get("iso") for x in ps]
        counts = defaultdict(int)
        for i in isos:
            if i and i != "neutral":
                counts[i] += 1
        origin = max(counts, key=lambda i: (counts[i], i)) if counts else ""
        rps = [x["ratingPoints"] for x in ps if x.get("ratingPoints") is not None]
        amateur_teams.append({
            "name": tn, "region": team_region(isos, origin) or "Other", "iso": origin,
            "players": [{"slug": x["slug"], "name": x["name"], "iso": x.get("iso", ""), "ratingPoints": x.get("ratingPoints")}
                        for x in sorted(ps, key=lambda x: -(x.get("ratingPoints") or 0))],
            "avgRP": round(sum(rps) / len(rps)) if rps else None,
            "lastEvent": _last_event.get(norm_key(tn)),
        })
    amateur_teams.sort(key=lambda a: (-(a["avgRP"] or 0), a["name"].lower()))

    data = {
        "teams": teams,
        "amateurTeams": amateur_teams,
        "articles": articles,
        "hallOfFame": hall_of_fame,
        "rankClimbRecord": rank_climb or None,
        "historyEvents": history_events,
        "players": {"pro": pro, "amateur": amateur, "solo": solo},
        "pool_avg": {"pro": pro_avg, "amateur": am_avg, "solo": solo_avg},
        "weights": WEIGHTS,
        "tiers": [t[1] for t in TIERS],
        "tournaments": tournaments,
        "transfers": transfers,
        "adhocMapTeams": adhoc_map_teams,
        "nationMapTeams": nation_map_teams,
        "qualifierMapTeams": qualifier_map_teams,
        "soloGameStats": solo_game_stats,
        "soloSeasons": solo_season_meta,
        "soloHumans": solo_humans,
        "stacks": stacks,
    }
    # ---- team page colours + the BPL-dle daily game schedule (build/extras.py) ----
    import extras
    extras.team_colors(teams, LOGO_DIR, SITE, DATA)
    extras.generations(pro + amateur + solo, tournaments)
    # ---- player pictures (build/player_pictures.py): site/assets/players/<number>.webp ----
    import player_pictures
    player_pictures.attach(pro + amateur + solo, solo_humans, SITE, DATA)
    # ---- groups of players who belong together outside the BPL (build/groups.py): the Groups page ----
    import groups
    data["groups"] = groups.run(pro + amateur + solo, DATA)
    data["dle"] = extras.dle(pro, DATA)
    # ---- skins picked by hand for a player's bot (data/bot_skins.json, by player name; 13 Dec 2026) ----
    # BPL Bots (lib/skins.js) reads them from here by slug, so a change needs no BPL Bots update.
    data["botSkins"] = {}
    _bs_path = os.path.join(DATA, "bot_skins.json")
    if os.path.exists(_bs_path):
        with open(_bs_path, encoding="utf-8") as f:
            _bs = json.load(f)
        _bs_slugs = defaultdict(list)
        for p in pro + amateur + solo:
            _bs_slugs[norm_key(p["name"])].append(p["slug"])
        for k, v in _bs.items():
            if k.startswith("_") or not isinstance(v, dict):
                continue
            if not _bs_slugs.get(norm_key(k)):
                print(f"  bot_skins.json: no player called {k!r}")
            for s in _bs_slugs.get(norm_key(k), []):
                data["botSkins"][s] = v
    # build time (ms): live scores pushed from admin after this build are newer than this data.json
    data["teamRenames"] = {o: team_now(o) for o in old_teams}     # old links (#/team/<old slug>) and old scrims
    data["builtAt"] = int(time.time() * 1000)

    # ---- yearly awards + Player of the Month (build/awards.py) ----
    import awards
    data.update(awards.run(tournaments, pro + amateur + solo, teams, articles, data.get("historyEvents"),
                           release_queue.fixed_awards()))

    # ---- storylines + auto news drafts (build/storylines.py): what just happened since the last build ----
    import storylines
    data["storylines"] = storylines.run(data, DATA, climbers=_elo["climbers"])

    # ---- how each team wins its rounds (build/team_style.py): the Playstyle card on team pages ----
    import team_style
    data["teamStyle"] = team_style.build(ROOT, data.get("tournaments"))

    # ---- site health check (build/health.py): results go to the log + the admin Site Health panel ----
    from health import run as run_health
    data["health"] = run_health(data, DATA)

    # ---- former names a player asked us never to show (data/private_old_names.json, 21 Dec 2026) ----
    # Everything above still used them to join old results to the player. Here they leave the output:
    # "aka" lists ("Also known as"), the old name shown on event line-ups ("hist") and ranked game
    # keys under the old name (the page looks games up by the current name, so those were never read).
    _pn = os.path.join(DATA, "private_old_names.json")
    _private = {norm_key(n) for n in (json.load(open(_pn, encoding="utf-8")).get("names") or [])} if os.path.exists(_pn) else set()
    if _private:
        _now = {norm_key(o): c for o, c in nc_raw.items()}
        def _scrub(o):
            if isinstance(o, dict):
                if isinstance(o.get("aka"), list):
                    o["aka"] = [a for a in o["aka"] if norm_key(a) not in _private]
                    if not o["aka"]:
                        del o["aka"]
                if isinstance(o.get("hist"), str) and norm_key(o["hist"]) in _private:
                    o["hist"] = o.get("name") or _now.get(norm_key(o["hist"]), "")
                for v in o.values():
                    _scrub(v)
            elif isinstance(o, list):
                for v in o:
                    _scrub(v)
        _scrub(data)
        for _g in (data.get("soloGameStats") or {}).values():
            for _k in [k for k in _g if k in _private]:
                del _g[_k]

    os.makedirs(SITE, exist_ok=True)
    with open(os.path.join(SITE, "data.json"), "w", encoding="utf-8") as f:
        # compact: no indentation (it was ~40% of the file), the site parses it the same
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))

    # ---- kill heatmaps (build/heatmaps.py): site/heatmaps/<Map>.json, loaded one map at a time ----
    try:
        import heatmaps
        hm = heatmaps.build(ROOT, data.get("tournaments"))
        print(f"Heatmaps:            {len(hm)} map(s), {sum(m['kills'] for m in hm)} kills")
        du = heatmaps.player_duels(ROOT, data)
        print(f"Player duels:        {len(du['duels'])} pairs of opponents, {len(du['players'])} players")
    except Exception as e:                   # never fails the build
        print("heatmaps skipped:", e)
    try:
        import deathmatch
        dm = deathmatch.build(ROOT, data)
        print(f"Deathmatch:          {dm['games']} games, {dm['players']} players, {len(dm['cards'])} records")
    except Exception as e:                   # never fails the build
        print("deathmatch skipped:", e)

    # sync team logos into the deployable site folder so site/ is self-contained
    import shutil
    site_logos = os.path.join(SITE, "assets", "teams")
    os.makedirs(site_logos, exist_ok=True)
    for f in os.listdir(LOGO_DIR):
        if f.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
            shutil.copy2(os.path.join(LOGO_DIR, f), os.path.join(site_logos, f))

    # cache-bust js/css so browsers fetch new builds instead of a stale cached copy.
    # The version is a hash of the JS+CSS, so it only changes when those files change.
    try:
        idx_path = os.path.join(SITE, "index.html")
        html = open(idx_path, encoding="utf-8").read()
        h = hashlib.md5()
        for f in ("js/app.js", "css/style.css"):
            p = os.path.join(SITE, f)
            if os.path.exists(p):
                h.update(open(p, "rb").read())
        ver = h.hexdigest()[:8]
        html = re.sub(r'(src="js/app\.js)(\?v=[^"]*)?"', rf'\1?v={ver}"', html)
        html = re.sub(r'(href="css/style\.css)(\?v=[^"]*)?"', rf'\1?v={ver}"', html)
        open(idx_path, "w", encoding="utf-8").write(html)
    except Exception as e:
        print("cache-bust skipped:", e)

    # ---------- validation report ----------
    print(f"Teams parsed:        {len(teams)}")
    missing_logo = [t['name'] for t in teams if not t['logo']]
    print(f"Teams missing logo:  {len(missing_logo)} {missing_logo if missing_logo else ''}")
    no_meta = [t['name'] for t in teams if not t['origin']]
    print(f"Teams missing origin:{len(no_meta)} {no_meta if no_meta else ''}")
    empty_roster = [t['name'] for t in teams if not t['roster']]
    print(f"Teams w/ 0 players:  {len(empty_roster)} {empty_roster if empty_roster else ''}")
    print(f"Pro players:         {len(pro)}")
    print(f"Amateur players:     {len(amateur)}")
    print(f"BPL Ranked players:  {len(solo)}")
    print(f"Pool avg (pro):      KDR {pro_avg['kdr']:.2f}  KPM {pro_avg['kpm']:.1f}  MVP/map {pro_avg['mvp']:.2f}")
    top = sorted([p for p in pro if p['rating']], key=lambda p: -p['rating'])[:12]
    print("\nTop 12 pro players by new BPL Rating:")
    for p in top:
        print(f"  {p['rating']:.2f}  L{p['level']:<2} {p['tier']:<12} {p['name']:<22} {p['team']:<16} "
              f"KDR {p['kdr']:.2f}  {p['kills']}k/{p['deaths']}d  {p['mvp']}mvp")
    # tier distribution
    dist = defaultdict(int)
    for p in pro:
        if p['tier']:
            dist[p['tier']] += 1
    print("\nPro tier distribution:")
    for _, name in TIERS:
        if dist[name]:
            print(f"  {name:<12} {dist[name]}")

if __name__ == "__main__":
    main()
