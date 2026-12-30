#!/usr/bin/env python3
"""Manual (admin-entered) tournaments — STAGE based.

A tournament is a list of stages; each stage has a format:
  single_elim   auto-advancing bracket (standard seeding, byes)
  round_robin   everyone plays everyone (circle method), standings by record
  swiss         a flat match list you add to by hand, standings by record
  ext_gsl       Extended GSL group: 6 or 4 teams, double elimination, two qualify (see gen_ext_gsl)
  double_elim   a whole double-elimination bracket, any size (see gen_double_elim)

Group stage + playoffs = e.g. two round_robin stages ("Group A/B") + a
single_elim stage ("Playoffs"). Editable master: data/manual/<slug>.json.
On save we also write the standard data/tournaments/<slug>.json for parse.py.
"""
import itertools, json, math, os, re, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MANUAL = os.path.join(ROOT, "data", "manual")
TDIR = os.path.join(ROOT, "data", "tournaments")
os.makedirs(MANUAL, exist_ok=True)
os.makedirs(TDIR, exist_ok=True)

def slugify(s):
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", (s or "").lower())).strip("-")

def is_placement(m):
    """Placement-bracket matches sit outside the main tree: the 3rd-place match, any decider with
    a `place` (its winner takes that place, the loser the next one, e.g. place 5 -> 5th/6th), and
    `classif` semis that only feed deciders (e.g. the 5th-8th semifinals)."""
    return bool(m.get("thirdPlace") or m.get("place") or m.get("classif"))

def placement_of(m):
    return m.get("place") or (3 if m.get("thirdPlace") else None)

def ordinal(n):
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"

# ---------------- generators ----------------
def seed_order(p):
    order = [1, 2]
    while len(order) < p:
        m = len(order) * 2 + 1
        order = [x for s in order for x in (s, m - s)]
    return order

def default_round_title(r, rounds, n_in_round):
    if r == rounds: return "Final"
    if r == rounds - 1: return "Semifinals"
    if r == rounds - 2: return "Quarterfinals"
    return f"Round of {n_in_round * 2}"

def gen_single_elim(teams):
    n = len(teams)
    p = 1
    while p < max(2, n):
        p *= 2
    order = seed_order(p)
    rounds = int(math.log2(p))
    matches, mid, prev = [], 1, []
    for k in range(0, p, 2):
        matches.append({"id": mid, "round": 1, "fa": {"seed": order[k]}, "fb": {"seed": order[k + 1]},
                        "sa": None, "sb": None}); prev.append(mid); mid += 1
    for r in range(2, rounds + 1):
        cur = []
        for j in range(0, len(prev), 2):
            matches.append({"id": mid, "round": r, "fa": {"match": prev[j]}, "fb": {"match": prev[j + 1]},
                            "sa": None, "sb": None}); cur.append(mid); mid += 1
        prev = cur
    per = {}
    for m in matches:
        per[m["round"]] = per.get(m["round"], 0) + 1
    titles = {str(r): default_round_title(r, rounds, per[r]) for r in per}
    return matches, titles

def gen_round_robin(teams):
    ts = list(teams)
    if len(ts) % 2:
        ts = ts + [None]                         # odd -> phantom bye
    n = len(ts); rounds = n - 1; half = n // 2
    arr = ts[:]; matches = []; mid = 1
    for r in range(rounds):
        for i in range(half):
            a, b = arr[i], arr[n - 1 - i]
            if a is not None and b is not None:
                matches.append({"id": mid, "round": r + 1, "a": a, "b": b, "sa": None, "sb": None}); mid += 1
        arr = [arr[0]] + [arr[-1]] + arr[1:-1]   # rotate keeping first fixed
    titles = {str(r + 1): f"Round {r + 1}" for r in range(rounds)}
    return matches, titles

# Extended GSL (9 Nov 2026, first used at Maigo's Rookie Roulette): a six-team double-elimination group.
# Seeds 1-4 start in the upper bracket, 5-6 in the lower. The upper final's winner and the lower final's
# winner qualify. The match ids are fixed: site/js/app.js draws the group from them (GSL_TBD).
# A group of 4 (30 Dec 2026, The Sub1K Invitational) is the same without seeds 5 and 6: no matches 3 and 6, and the
# winner of the first-round losers' match goes straight to the lower final.
EXT_GSL = "ext_gsl"
GROUP_FORMATS = ("swiss", "round_robin", EXT_GSL)
GSL_UPPER_FINAL, GSL_LOWER_R2, GSL_LOWER_FINAL = 5, 6, 7

def gen_ext_gsl(teams):
    if len(teams) not in (4, 6):
        raise ValueError("An Extended GSL group needs exactly 4 or 6 teams, in seed order.")
    if len(teams) == 4:
        plan = [(1, 1, {"seed": 1}, {"seed": 4}), (2, 1, {"seed": 2}, {"seed": 3}),    # upper round 1
                (4, 2, {"loserOf": 1}, {"loserOf": 2}),                               # lower round 1
                (GSL_UPPER_FINAL, 3, {"match": 1}, {"match": 2}),
                (GSL_LOWER_FINAL, 4, {"match": 4}, {"loserOf": GSL_UPPER_FINAL})]
        return ([{"id": i, "round": r, "fa": fa, "fb": fb, "sa": None, "sb": None} for i, r, fa, fb in plan],
                {"1": "Upper Round 1", "2": "Lower Round 1", "3": "Upper Final", "4": "Lower Final"})
    plan = [(1, {"seed": 1}, {"seed": 4}), (1, {"seed": 2}, {"seed": 3}),          # upper round 1
            (2, {"seed": 5}, {"seed": 6}), (2, {"loserOf": 1}, {"loserOf": 2}),    # lower round 1
            (3, {"match": 1}, {"match": 2}),                                       # upper final
            (4, {"match": 3}, {"match": 4}),                                       # lower round 2
            (5, {"match": 6}, {"loserOf": 5})]                                     # lower final
    matches = [{"id": i, "round": r, "fa": fa, "fb": fb, "sa": None, "sb": None} for i, (r, fa, fb) in enumerate(plan, 1)]
    return matches, {"1": "Upper Round 1", "2": "Lower Round 1", "3": "Upper Final", "4": "Lower Round 2", "5": "Lower Final"}

# Double elimination (7 Dec 2026, first used at Bot Pro Minor League 16): the Challonge bracket the
# Minors were played on. Any number of teams: the full bracket is drawn for the next power of two with
# standard seeding, then every match a bye decides is taken out, so an odd field gets play-in matches
# (33 teams: seed 32 v 33 in the upper bracket, and its loser plays one first-round loser in the lower).
# Upper rounds are numbered 1, 2, ... and the grand final is the last upper round; lower rounds are -1,
# -2, ... (the scraped Challonge events use the same signs). No bracket reset: the grand final is one
# match. Losers drop into the lower bracket reversed every other round, so teams that just met don't
# meet again straight away.
# Best-of (the user's Minor rule): the stage Bo (normally 1) until the upper quarterfinals and the lower
# round the quarterfinal losers drop into; from there every match is a Bo3, and the grand final a Bo5.
DOUBLE_ELIM = "double_elim"
ELIM_FORMATS = ("single_elim", DOUBLE_ELIM)

def gen_double_elim(teams):
    n = len(teams)
    if n < 3:
        raise ValueError("A double-elimination bracket needs at least 3 teams.")
    P = 1
    while P < n:
        P *= 2
    U = int(math.log2(P))
    order = seed_order(P)
    nodes = []                                     # the full bracket: {"side", "r", "pos", "fa", "fb"}
    def add(side, r, pos, fa, fb):
        nodes.append({"side": side, "r": r, "pos": pos, "fa": fa, "fb": fb}); return len(nodes) - 1
    up = {}
    for k in range(P // 2):
        up[1, k] = add("U", 1, k, {"seed": order[2 * k]}, {"seed": order[2 * k + 1]})
    for r in range(2, U + 1):
        for k in range(P // 2 ** r):
            up[r, k] = add("U", r, k, {"match": up[r - 1, 2 * k]}, {"match": up[r - 1, 2 * k + 1]})
    low, lr = {}, 0
    if U >= 2:
        lr = 1                                     # lower round 1: the upper round 1 losers, in pairs
        for k in range(P // 4):
            low[1, k] = add("L", 1, k, {"loserOf": up[1, 2 * k]}, {"loserOf": up[1, 2 * k + 1]})
        for r in range(2, U + 1):                  # upper round r's losers drop in, then (not after the
            cnt = P // 2 ** r                      # upper final) the survivors play each other
            drop = [up[r, k] for k in range(cnt)]
            drop = drop[::-1] if r % 2 == 0 else drop[cnt // 2:] + drop[:cnt // 2]
            lr += 1
            for k in range(cnt):
                low[lr, k] = add("L", lr, k, {"match": low[lr - 1, k]}, {"loserOf": drop[k]})
            if r < U:
                lr += 1
                for k in range(cnt // 2):
                    low[lr, k] = add("L", lr, k, {"match": low[lr - 1, 2 * k]}, {"match": low[lr - 1, 2 * k + 1]})
        gf = add("GF", U + 1, 0, {"match": up[U, 0]}, {"match": low[lr, 0]})
    # take out what the byes decide: a slot is live if a real team can reach it
    status = {}
    def live(f):
        if "seed" in f:
            return f["seed"] <= n
        st = state(f.get("match", f.get("loserOf")))
        return st != "dead" if "match" in f else st == "real"
    def state(i):
        if i not in status:
            a, b = live(nodes[i]["fa"]), live(nodes[i]["fb"])
            status[i] = "real" if a and b else "walk" if a or b else "dead"
        return status[i]
    def through(f):                                # a feeder, skipping walkovers (None: nobody comes)
        if "seed" in f:
            return f if f["seed"] <= n else None
        i = f.get("match", f.get("loserOf"))
        if "loserOf" in f:
            return f if state(i) == "real" else None
        if state(i) == "real":
            return f
        if state(i) == "walk":
            nd = nodes[i]
            return through(nd["fa"]) or through(nd["fb"])
        return None
    real = [i for i in range(len(nodes)) if state(i) == "real"]
    # ids: upper rounds, then lower rounds, then the grand final last (the final is the highest id)
    def key(i):
        nd = nodes[i]
        return ({"U": 0, "L": 1, "GF": 2}[nd["side"]], nd["r"], nd["pos"])
    real.sort(key=key)
    new_id = {i: k + 1 for k, i in enumerate(real)}
    urounds = sorted({nodes[i]["r"] for i in real if nodes[i]["side"] == "U"})
    lrounds = sorted({nodes[i]["r"] for i in real if nodes[i]["side"] == "L"})
    rnum = {("U", r): k + 1 for k, r in enumerate(urounds)}
    rnum.update({("L", r): -(k + 1) for k, r in enumerate(lrounds)})
    rnum["GF", U + 1] = len(urounds) + 1
    def remap(f):
        f = through(f)
        if "seed" in f:
            return dict(f)
        return {("match" if "match" in f else "loserOf"): new_id[f.get("match", f.get("loserOf"))]}
    matches = []
    for i in real:
        nd = nodes[i]
        matches.append({"id": new_id[i], "round": rnum[nd["side"], nd["r"]], "fa": remap(nd["fa"]),
                        "fb": remap(nd["fb"]), "sa": None, "sb": None})
    # titles and the Minor best-of rule. The upper bracket's last three rounds before the grand final
    # are the final, semifinals and quarterfinals (when the field is big enough to have them).
    nu = len(urounds)
    titles = {}
    full_from = next((k + 1 for k, r in enumerate(urounds) if sum(1 for i in real if nodes[i]["side"] == "U"
                     and nodes[i]["r"] == r) == P // 2 ** r), 1)
    for k in range(1, nu + 1):
        back = nu - k                             # 0 = upper final
        if k < full_from:
            titles[str(k)] = "Play-in" if full_from - k == 1 else f"Play-in {k}"
        else:
            size = 2 ** (back + 1)
            titles[str(k)] = {0: "Upper Final", 1: "Upper Semifinals", 2: "Upper Quarterfinals"}.get(back, f"Upper Round of {size}")
    titles[str(nu + 1)] = "Grand Final"
    nl = len(lrounds)
    for k in range(1, nl + 1):
        titles[str(-k)] = "Lower Final" if k == nl else f"Lower Round {k}"
    qf_round = nu - 2 if nu >= 3 else 1            # upper quarterfinals (or the first round of a small bracket)
    qf_ids = {m["id"] for m in matches if m["round"] == qf_round}
    drop_round = next((m["round"] for m in matches if m["round"] < 0
                       and any(f.get("loserOf") in qf_ids for f in (m["fa"], m["fb"]))), None)
    for m in matches:
        if m["round"] == nu + 1:
            m["bestOf"] = 5
        elif (m["round"] > 0 and m["round"] >= qf_round) or (drop_round is not None and m["round"] <= drop_round < 0):
            m["bestOf"] = 3
    return matches, titles

def de_next(stage):
    """{match id: id of the match its winner plays next} in a double-elimination stage (for the page's
    bracket lines). A lower-bracket match never points into the upper bracket except the lower final,
    whose winner plays the grand final."""
    nx = {}
    for m in stage.get("matches", []):
        for f in (m.get("fa") or {}, m.get("fb") or {}):
            if "match" in f:
                nx[f["match"]] = m["id"]
    return nx

# ---------------- swiss auto-pairing ----------------
SWISS_DEFAULT_ROUNDS = 5
def swiss_records(stage):
    """Per-team W/L/round-diff, opponents already faced, and bye count — from played matches.
    A bye is a team not appearing in any match of a round; it grants no win (matches the league)."""
    rec = {t: {"w": 0, "l": 0, "diff": 0, "opps": set(), "byes": 0} for t in stage["teams"]}
    for m in stage["matches"]:
        a, b = m.get("a"), m.get("b")
        if a in rec and b in rec:
            rec[a]["opps"].add(b); rec[b]["opps"].add(a)
        sa, sb = m.get("sa"), m.get("sb")
        if sa is None or sb is None:
            continue
        d = sa - sb
        if d > 0:
            if a in rec: rec[a]["w"] += 1; rec[a]["diff"] += d
            if b in rec: rec[b]["l"] += 1; rec[b]["diff"] -= d
        elif d < 0:
            if b in rec: rec[b]["w"] += 1; rec[b]["diff"] -= d
            if a in rec: rec[a]["l"] += 1; rec[a]["diff"] += d
    for r in {m["round"] for m in stage["matches"]}:
        playing = {x for m in stage["matches"] if m["round"] == r for x in (m.get("a"), m.get("b"))}
        for t in stage["teams"]:
            if t not in playing:
                rec[t]["byes"] += 1
    return rec

def swiss_next_pairs(stage):
    """Pairings for the next Swiss round, or None if not applicable (round still in
    progress, next round already drafted, or the Swiss has reached its round limit)."""
    if stage.get("format") != "swiss":
        return None
    total = stage.get("rounds", SWISS_DEFAULT_ROUNDS)
    present = [m["round"] for m in stage["matches"]]
    cur = max(present) if present else 0
    if cur >= total:
        return None                                   # swiss finished
    if cur >= 1:                                       # current round must be fully scored
        cm = [m for m in stage["matches"] if m["round"] == cur]
        if not cm or any(m.get("sa") is None or m.get("sb") is None for m in cm):
            return None
    nxt = cur + 1
    if any(m["round"] == nxt for m in stage["matches"]):
        return None                                   # already drafted
    rec = swiss_records(stage)
    # level teams by name, or (an MR1 stage, where every map is two rounds apart) by their seed in the group
    tie = (lambda t: stage["teams"].index(t)) if stage.get("roundScores") else (lambda t: t.lower())
    teams = sorted(stage["teams"], key=lambda t: (-rec[t]["w"], -rec[t]["diff"], rec[t]["l"], tie(t)))
    played = {frozenset((m.get("a"), m.get("b"))) for m in stage["matches"] if m.get("a") and m.get("b")}
    bye = None
    if len(teams) % 2 == 1:                            # odd -> lowest-ranked team without a prior bye sits out
        bye = next((t for t in reversed(teams) if rec[t]["byes"] == 0), teams[-1])
        teams = [t for t in teams if t != bye]
    pairs = _swiss_match(teams, played)
    if pairs is None:                                  # no rematch-free matching exists -> allow rematches
        pool, pairs = list(teams), []
        while len(pool) >= 2:
            a = pool.pop(0); pairs.append((a, pool.pop(0)))
    return {"round": nxt, "pairs": pairs, "bye": bye}

def _swiss_match(teams, played):
    """Backtracking perfect matching that avoids rematches; teams are standing-sorted so the
    first solution found keeps pairings as close to the standings as possible. None if impossible."""
    if not teams:
        return []
    a = teams[0]
    for i in range(1, len(teams)):
        b = teams[i]
        if frozenset((a, b)) in played:
            continue
        sub = _swiss_match(teams[1:i] + teams[i + 1:], played)
        if sub is not None:
            return [(a, b)] + sub
    return None

def auto_draft_swiss(stage):
    """If the current Swiss round is complete, append the next round's matches (in place)."""
    res = swiss_next_pairs(stage)
    if not res or not res["pairs"]:
        return False
    nid = max([m["id"] for m in stage["matches"]], default=0)
    for a, b in res["pairs"]:
        nid += 1
        stage["matches"].append({"id": nid, "round": res["round"], "a": a, "b": b, "sa": None, "sb": None})
    stage["roundTitles"].setdefault(str(res["round"]), f"Round {res['round']}")
    return True

# ---------------- stage resolution ----------------
def _elim_resolved(stage):
    teams = stage["teams"]; n = len(teams)
    name_by_seed = {i + 1: nm for i, nm in enumerate(teams)}
    by_id = {m["id"]: m for m in stage["matches"]}
    memo = {}
    def is_bye(f): return "seed" in f and f["seed"] > n
    def team_of(f):
        if "seed" in f:
            s = f["seed"]; return name_by_seed.get(s) if s <= n else None
        if "loserOf" in f:                       # 3rd-place decider: pull the beaten semifinalist
            return loser_of(f["loserOf"])
        return winner_of(f["match"])
    def winner_of(mid):
        if mid in memo: return memo[mid]
        memo[mid] = None
        m = by_id[mid]; a, b = team_of(m["fa"]), team_of(m["fb"]); w = None
        if a and b is None and is_bye(m["fb"]): w = a
        elif b and a is None and is_bye(m["fa"]): w = b
        elif a and b and m.get("sa") is not None and m.get("sb") is not None:
            w = a if m["sa"] > m["sb"] else b if m["sb"] > m["sa"] else None
        memo[mid] = w; return w
    def loser_of(mid):
        m = by_id[mid]; a, b = team_of(m["fa"]), team_of(m["fb"]); w = winner_of(mid)
        return (a if w == b else b if w == a else None) if w else None
    res = {}
    for m in stage["matches"]:
        a, b = team_of(m["fa"]), team_of(m["fb"]); w = winner_of(m["id"])
        wi = 1 if (w and w == a) else 2 if (w and w == b) else 0
        # a slot facing an out-of-range seed is a bye even before the bracket is seeded (TBD vs bye)
        walk = is_bye(m["fb"]) or is_bye(m["fa"])
        res[m["id"]] = {"a": a, "b": b, "w": wi, "bye": walk}
    # the final is the last real match — a placement decider must never be mistaken for it
    final_id = max((m["id"] for m in stage["matches"] if not is_placement(m)), default=None)
    champ = winner_of(final_id) if final_id else None
    return res, champ

def _flat_resolved(stage):
    res = {}
    for m in stage["matches"]:
        a, b = m.get("a"), m.get("b"); w = 0
        if m.get("sa") is not None and m.get("sb") is not None:
            w = 1 if m["sa"] > m["sb"] else 2 if m["sb"] > m["sa"] else 0
        res[m["id"]] = {"a": a, "b": b, "w": w, "bye": False}
    return res

def stage_resolved(stage):
    return _elim_resolved(stage) if stage["format"] in ("single_elim", EXT_GSL, DOUBLE_ELIM) else (_flat_resolved(stage), None)

def _winner_loser(r):
    """(winner, loser) of a resolved match, (None, None) while it's undecided."""
    a, b = r.get("a"), r.get("b")
    return (a, b) if r.get("w") == 1 else (b, a) if r.get("w") == 2 else (None, None)

def _ext_gsl_order(order, res):
    """An Extended GSL group's table: who's qualified, then who's still in, then who's out (latest exit first)."""
    top = [n for n in (_winner_loser(res[m])[0] for m in (GSL_UPPER_FINAL, GSL_LOWER_FINAL)) if n]
    out = [n for n in (_winner_loser(res[m])[1] for m in (GSL_LOWER_FINAL, GSL_LOWER_R2, 4, 3) if m in res) if n]
    return top + [n for n in order if n not in top and n not in out] + out

def stage_standings(stage, res):
    rec = {}
    for mid, r in res.items():
        if r["w"] not in (1, 2):
            continue
        a, b = r["a"], r["b"]
        win, lose = (a, b) if r["w"] == 1 else (b, a)
        for t in (win, lose):
            rec.setdefault(t, {"w": 0, "l": 0, "diff": 0})
        m = next(x for x in stage["matches"] if x["id"] == mid)
        sa, sb = m.get("sa"), m.get("sb")
        rec[win]["w"] += 1; rec[lose]["l"] += 1
        if sa is not None:
            hi, lo = (sa, sb) if r["w"] == 1 else (sb, sa)
            rec[win]["diff"] += hi - lo; rec[lose]["diff"] += lo - hi
    order = sorted(rec.keys(), key=lambda n: (-rec[n]["w"], rec[n]["l"], -rec[n]["diff"], (n or "").lower()))
    if stage.get("_lbSlug") and stage["format"] == "swiss":
        stats, h2h = _stage_table(stage, stage["_lbSlug"])
        order = [n for n, _ in _rank_teams([n for n in order if n in stats], stats, h2h, stage.get("_lbMapsFirst", False))]
    if stage.get("_ovOrder"):                         # an overall-table event: the same order (kill difference, ...)
        order = [n for n in stage["_ovOrder"] if n in rec] + [n for n in order if n not in set(stage["_ovOrder"])]
    if stage["format"] == "single_elim":
        _, champ = _elim_resolved(stage)
        # explicit podium: champion, runner-up (final loser), then the 3rd-place decider's
        # winner and loser — so a lost semifinal doesn't get mis-sorted by round-diff
        top = []
        finals = [m for m in stage["matches"] if not is_placement(m)]
        fin = max(finals, key=lambda m: m["id"]) if finals else None
        if champ:
            top.append(champ)
            fr = res.get(fin["id"], {}) if fin else {}
            ru = fr.get("b") if fr.get("w") == 1 else fr.get("a") if fr.get("w") == 2 else None
            if ru:
                top.append(ru)
        for pm in sorted((m for m in stage["matches"] if placement_of(m)), key=placement_of):
            tr = res.get(pm["id"], {})
            if tr.get("w") in (1, 2):
                top.append(tr["a"] if tr["w"] == 1 else tr["b"])
                top.append(tr["b"] if tr["w"] == 1 else tr["a"])
        top = list(dict.fromkeys(n for n in top if n))
        order = top + [n for n in order if n not in top]
    if stage["format"] == EXT_GSL:
        order = _ext_gsl_order(order, res)
    if stage["format"] == DOUBLE_ELIM:
        placed = de_placements(stage, res)          # champion and runner-up on top, teams that are out at the bottom
        top = [p["name"] for p in placed if p["rank"] <= 2]
        out = [p["name"] for p in placed if p["rank"] > 2]
        order = top + [n for n in order if n not in top and n not in out] + [n for n in out if n in rec]
    return [{"name": n, "w": rec[n]["w"], "l": rec[n]["l"]} for n in order]

def de_placements(stage, res=None):
    """Who's finished where in a double-elimination stage, Challonge style: champion, runner-up (the
    grand final's loser), then by the lower round a team went out in, later first. Teams out in the
    same round share the place: everyone still in after that round, plus one (33 teams: 3, 4, 5-6,
    7-8, 9-12, 13-16, 17-24, 25-32, 33). Only decided teams are listed, so it fills in as matches finish."""
    if res is None:
        res, _ = _elim_resolved(stage)
    ms = stage["matches"]
    gf = max(ms, key=lambda m: m["id"])
    n = len([t for t in stage["teams"] if t])
    titles = stage.get("roundTitles", {})
    out = []
    w, l = _winner_loser(res.get(gf["id"], {}))
    if w:
        out.append({"rank": 1, "name": w, "result": "Champion"})
        out.append({"rank": 2, "name": l, "result": "Runner-up"})
    lower = sorted({m["round"] for m in ms if m["round"] < 0}, reverse=True)     # -1, -2, ...
    gone = 0
    per_round = {}
    for r in lower:
        rm = [m for m in ms if m["round"] == r]
        gone += len(rm)
        per_round[r] = (n - gone + 1, rm)
    for r in sorted(lower):                                                        # the lower final first
        rank, rm = per_round[r]
        for m in sorted(rm, key=lambda m: m["id"]):
            lo = _winner_loser(res.get(m["id"], {}))[1]
            if lo:
                out.append({"rank": rank, "name": lo, "result": titles.get(str(r), f"Lower Round {-r}"),
                            "tie": len(rm) > 1})
    return out

# ---------------- to standard schema ----------------
def stage_to_standard(stage):
    res, _ = stage_resolved(stage)
    nxt = de_next(stage) if stage["format"] == DOUBLE_ELIM else {}
    rounds = {}
    for m in stage["matches"]:
        rounds.setdefault(m["round"], [])
    out_matches = []
    for m in stage["matches"]:
        rr = res[m["id"]]; a, b = rr["a"], rr["b"]
        out_matches.append({"r": m["round"], "i": m["id"], "a": a or "",
                            "b": b or ("(bye)" if rr.get("bye") else ""),
                            "sc": [m.get("sa"), m.get("sb")] if m.get("sa") is not None else "",
                            "w": rr["w"], "st": "complete" if rr["w"] else "pending",
                            "grp": False, "tp": bool(m.get("thirdPlace")), "pl": is_placement(m),
                            "plt": m.get("placeLabel") or ("Third Place Match" if m.get("thirdPlace") else None),
                            "bo": m.get("bestOf") or stage.get("bestOf", 1), "ts": m.get("ts"),
                            **({"rs": True} if _bo1_rounds(stage, m) else {}),   # the score is rounds (MR1), not maps
                            **({"nx": nxt[m["id"]]} if m["id"] in nxt else {}),
                            # one match's own set map and rules for BPL Bots (the Conquerors 2026 third-place match:
                            # Split, VALORANT economy; the user, 21 Dec 2026). The rules go over the event's.
                            **({"setMap": m["setMap"]} if m.get("setMap") else {}),
                            **({"rules": m["rules"]} if m.get("rules") else {})})
    return {
        "id": stage["id"], "name": stage["name"], "format": stage["format"],
        "bestOf": stage.get("bestOf", 1), "roundTitles": stage.get("roundTitles", {}),
        "teams": list(stage.get("teams", [])),
        "matches": out_matches, "standings": stage_standings(stage, res),
        **({"swissRounds": stage.get("rounds", SWISS_DEFAULT_ROUNDS)} if stage["format"] == "swiss" else {}),
        # every match of a round on one set map ({"1": "Dust2", ...}, Pistol Palace): BPL Bots plays it, no veto
        **({"roundMaps": stage["roundMaps"]} if stage.get("roundMaps") else {}),
        **({"roundScores": True} if stage.get("roundScores") else {}),
    }

# ---------------- final leaderboard (no playoff games) ----------------
def _bo1_rounds(stage, m):
    """A short-map stage ("roundScores": true, Pistol Palace's MR1 groups, 10 Dec 2026) stores every Bo1's
    score as rounds (2-0, 3-1 after overtime), below the 13 the usual round-or-maps check looks for."""
    return bool(stage and stage.get("roundScores")) and int(m.get("bestOf") or stage.get("bestOf", 1)) == 1

def _match_rounds(slug, ref, m, stage=None):
    """(rounds for A, rounds for B) of a played match: from its map scoreboards when recorded,
    else from a Bo1 score (13-9 is rounds); a Bo3 map score alone (2-1) has no round data."""
    ms = _LB_STATS.get(slug, {}).get(ref, {}).get("maps") or []
    ra = sum(mp.get("scoreA") or 0 for mp in ms); rb = sum(mp.get("scoreB") or 0 for mp in ms)
    if ra or rb:
        return ra, rb
    sa, sb = m.get("sa"), m.get("sb")
    if sa is not None and sb is not None and (max(sa, sb) >= 13 or _bo1_rounds(stage, m)):
        return sa, sb
    return 0, 0

_LB_STATS = {}
def _load_stats():
    global _LB_STATS
    try:
        _LB_STATS = json.load(open(os.path.join(ROOT, "data", "match_stats.json"), encoding="utf-8"))
    except Exception:
        _LB_STATS = {}

def _stage_table(stage, slug):
    """Per-team match W/L, maps, rounds for/against, plus head-to-head wins, from a group's played matches."""
    stats = {t: {"w": 0, "l": 0, "mw": 0, "ml": 0, "rf": 0, "ra": 0, "played": 0} for t in stage["teams"] if t}
    h2h = {}
    for m in stage["matches"]:
        a, b, sa, sb = m.get("a"), m.get("b"), m.get("sa"), m.get("sb")
        if sa is None or sb is None or a not in stats or b not in stats or sa == sb:
            continue
        win, lose = (a, b) if sa > sb else (b, a)
        stats[win]["w"] += 1; stats[lose]["l"] += 1
        stats[a]["played"] += 1; stats[b]["played"] += 1
        mapsA, mapsB = (sa, sb) if max(sa, sb) <= 5 and not _bo1_rounds(stage, m) else ((1, 0) if sa > sb else (0, 1))
        stats[a]["mw"] += mapsA; stats[a]["ml"] += mapsB; stats[b]["mw"] += mapsB; stats[b]["ml"] += mapsA
        ra, rb = _match_rounds(slug, f"{stage['id']}-{m['id']}", m, stage)
        stats[a]["rf"] += ra; stats[a]["ra"] += rb; stats[b]["rf"] += rb; stats[b]["ra"] += ra
        h2h[(win, lose)] = h2h.get((win, lose), 0) + 1
    return stats, h2h

def _rank_teams(names, stats, h2h, maps_first=False):
    """Wins, then losses, then head-to-head (only when every tied team played each other), then round
    difference, then map difference. Returns [(name, tiebreak or None)] best first.
    maps_first (finalLeaderboard "tiebreak": "maps", the user's rule from Legends 2026 on): wins, then
    losses, then map difference, then round difference, with no head-to-head. A 5-0 on 10-1 maps
    then ranks above a 5-0 on 10-3, which round difference had the other way round (more maps played
    means more rounds won)."""
    rd = lambda n: stats[n]["rf"] - stats[n]["ra"]
    md = lambda n: stats[n]["mw"] - stats[n]["ml"]
    names = sorted(names, key=lambda n: (-stats[n]["w"], stats[n]["l"]))
    out, i = [], 0
    while i < len(names):
        j = i
        while j < len(names) and (stats[names[j]]["w"], stats[names[j]]["l"]) == (stats[names[i]]["w"], stats[names[i]]["l"]):
            j += 1
        block = names[i:j]
        if maps_first:
            block.sort(key=lambda n: (-md(n), -rd(n), n.lower()))
            for n in block:
                tb = None
                if len(block) > 1:
                    tb = "round difference" if any(md(o) == md(n) for o in block if o != n) else "map difference"
                out.append((n, tb))
            i = j
            continue
        met = len(block) > 1 and all((x, y) in h2h or (y, x) in h2h for x in block for y in block if x != y)
        hw = {n: (sum(h2h.get((n, o), 0) for o in block if o != n) if met else 0) for n in block}
        block.sort(key=lambda n: (-hw[n], -rd(n), -(stats[n]["mw"] - stats[n]["ml"]), n.lower()))
        tb = None
        if len(block) > 1:
            tb = "head-to-head" if met and len(set(hw.values())) > 1 else "round difference"
        out += [(n, tb) for n in block]
        i = j
    return out

def _maps_first(man):
    """The event breaks ties on map difference before round difference: finalLeaderboard "tiebreak":
    "maps" (Legends 2026), or "tiebreak": "maps" on an event with a playoff (Conquerors 2026's groups)."""
    return (man.get("finalLeaderboard") or {}).get("tiebreak") == "maps" or man.get("tiebreak") == "maps"

def leaderboard(man, per=None):
    """man["finalLeaderboard"] = {"perGroup": 2}: instead of a playoff, the top `perGroup` of every
    swiss group go onto ONE leaderboard ranked purely on their group-stage results (ALGS-style), with
    the same ordering the event's group tables use: match wins, then losses, then head-to-head (only
    when every tied team played each other), then round difference, then map difference; with
    "tiebreak": "maps", wins, losses, map difference, round difference. #1 is the champion.
    Returns {"rows", "complete", "perGroup", "pending", "tiebreak"} (projected while groups are unfinished).
    With `per`, the same board for an event that has a playoff (autoSeed "leaderboard"): internal only."""
    cfg = man.get("finalLeaderboard")
    if not cfg and per is None:
        return None
    _load_stats()
    per = int(per if per is not None else cfg.get("perGroup", 2))
    mf = _maps_first(man)
    groups = [g for g in man.get("stages", []) if g["format"] == "swiss"]
    complete = bool(groups) and all(_group_complete(g) for g in groups)
    allstats, allh2h, quals, pending = {}, {}, [], []
    for g in groups:
        stats, h2h = _stage_table(g, man["slug"])
        allstats.update(stats); allh2h.update(h2h)
        if not any(st["played"] for st in stats.values()):
            pending.append(g["name"]); continue
        for place, (n, _) in enumerate(_rank_teams(list(stats), stats, h2h, mf)[:per], 1):
            quals.append((n, g["name"], place))
    info = {n: (gname, place) for n, gname, place in quals}
    ranked = _rank_teams([q[0] for q in quals], allstats, allh2h, mf)
    # teams from the same group keep their group order: within each tied block, the slots a group's
    # teams land in (by round difference) are refilled in group-placing order. Maps first, the group
    # order is the same key with no head-to-head, so there's nothing to refill.
    i = len(ranked) if mf else 0
    while i < len(ranked):
        j = i
        key = lambda n: (allstats[n]["w"], allstats[n]["l"])
        while j < len(ranked) and key(ranked[j][0]) == key(ranked[i][0]):
            j += 1
        block = ranked[i:j]
        for gname in {info[n][0] for n, _ in block}:
            slots = [k for k, (n, _) in enumerate(block) if info[n][0] == gname]
            if len(slots) > 1:
                ordered = sorted((block[k] for k in slots), key=lambda x: info[x[0]][1])
                for k, item in zip(slots, ordered):
                    block[k] = (item[0], "group placing")
        ranked[i:j] = block
        i = j
    rows = []
    for k, (n, tb) in enumerate(ranked, 1):
        st = allstats[n]
        rows.append({"rank": k, "name": n, "group": info[n][0], "groupPlace": info[n][1], "w": st["w"], "l": st["l"],
                     "mw": st["mw"], "ml": st["ml"], "rf": st["rf"], "ra": st["ra"], **({"tiebreak": tb} if tb else {})})
    return {"rows": rows, "complete": complete, "perGroup": per, "pending": pending, "tiebreak": "maps" if mf else "rounds"}

def _norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())

def overall_table(man):
    """A playoff stage with autoSeed "overall" (Pistol Palace, the user's format, 10 Dec 2026): every team of
    every swiss group goes onto ONE table, ranked on its group results: wins, then losses, then FEWER rounds
    played (the user, 10 Dec 2026: a clean 2-0 sweep beats a win that needed overtime; every MR1 map ends two
    rounds apart, so round difference can't split level teams), then kill difference (its players' kills
    minus deaths over its group maps, from the scoreboards), then opponents' wins (Buchholz: the wins of
    every team it played), then its seed coming in (groupSeeds, the BPL ranking). The top len(playoff
    teams) go to the playoff, seeded in table order (1 v 16, ...).
    Returns {"rows", "complete", "top", "pending", "tiebreak"} (projected while groups are unfinished), or None."""
    po = next((s for s in man.get("stages", []) if s.get("autoSeed") == "overall"), None)
    groups = [g for g in man.get("stages", []) if g["format"] == "swiss"]
    if not po or not groups:
        return None
    _load_stats()
    seed = man.get("groupSeeds") or man.get("seeds") or {}
    complete = all(_group_complete(g) for g in groups)
    s, gname, pending, kd, opps = {}, {}, [], {}, {}
    for g in groups:
        stats, _ = _stage_table(g, man["slug"])
        s.update(stats)
        if not any(st["played"] for st in stats.values()):
            pending.append(g["name"])
        for n in stats:
            gname[n], kd[n], opps[n] = g["name"], 0, []
        for m in g["matches"]:
            a, b = m.get("a"), m.get("b")
            if m.get("sa") is None or m.get("sb") is None or a not in stats or b not in stats:
                continue
            opps[a].append(b); opps[b].append(a)
            side = {_norm(a): a, _norm(b): b}
            for mp in _LB_STATS.get(man["slug"], {}).get(f"{g['id']}-{m['id']}", {}).get("maps") or []:
                for pl in mp.get("players", []):
                    t = side.get(_norm(pl.get("team")))
                    if t:
                        kd[t] += int(pl.get("k") or 0) - int(pl.get("d") or 0)
    ow = {n: sum(s[o]["w"] for o in opps[n]) for n in s}
    tbs = [("rounds played", lambda n: -(s[n]["rf"] + s[n]["ra"])), ("kill difference", lambda n: kd[n]),
           ("opponents' wins", lambda n: ow[n]), ("seed", lambda n: -seed.get(n, 999))]
    names = sorted(s, key=lambda n: (-s[n]["w"], s[n]["l"], *(-f(n) for _, f in tbs), n.lower()))
    place = {}
    for g in groups:                          # a team's place in its group: the same order, within the group
        for k, n in enumerate((n for n in names if gname[n] == g["name"]), 1):
            place[n] = k
    rows, top = [], len(po["teams"])
    for k, n in enumerate(names, 1):
        level = [o for o in names[max(0, k - 2):k + 1] if o != n and (s[o]["w"], s[o]["l"]) == (s[n]["w"], s[n]["l"])
                 and s[n]["played"]]                  # nothing to break before a team has played
        tb = None
        for o in level:                       # the deepest tiebreak it took to split it from a level neighbour
            i = next((i for i, (_, f) in enumerate(tbs) if f(o) != f(n)), None)
            if i is not None and (tb is None or i > tb):
                tb = i
        st = s[n]
        rows.append({"rank": k, "name": n, "group": gname[n], "groupPlace": place[n], "w": st["w"], "l": st["l"],
                     "mw": st["mw"], "ml": st["ml"], "rf": st["rf"], "ra": st["ra"], "kd": kd[n], "ow": ow[n], "q": k <= top,
                     **({"tiebreak": tbs[tb][0]} if tb is not None else {})})
    return {"rows": rows, "complete": complete, "top": top, "pending": pending, "tiebreak": "rounds played"}

def tournament_placements(man):
    """Full final standings across the whole event: playoff finishers by bracket
    placement (champion, runner-up, 3rd/4th, then round-by-round tiers), followed by
    the teams that didn't advance, ranked by their group record. Recomputes each build."""
    stages = man.get("stages", [])
    if not stages:
        return []
    out, placed = [], set()
    lb = leaderboard(man)
    if lb and lb["complete"]:
        for r in lb["rows"]:
            res = "Champion" if r["rank"] == 1 else "Runner-up" if r["rank"] == 2 else f"{ordinal(r['rank'])} Place"
            out.append({"rank": r["rank"], "name": r["name"], "result": res}); placed.add(r["name"])
    playoff = next((s for s in reversed(stages) if s["format"] == "single_elim"), None)
    in_bracket = {t for t in playoff["teams"] if t} if playoff else set()   # seeded: they didn't go out in the groups
    if playoff and any(m.get("sa") is not None for m in playoff["matches"]):
        res, champ = _elim_resolved(playoff)
        real = [m for m in playoff["matches"] if not is_placement(m)]
        titles = playoff.get("roundTitles", {})
        seed_of = {t: i for i, t in enumerate(playoff["teams"])}
        maxRound = max(m["round"] for m in real)
        finalM = max((m for m in real if m["round"] == maxRound), key=lambda m: m["id"])
        fr = res.get(finalM["id"], {})
        if champ:
            out.append({"rank": 1, "name": champ, "result": "Champion"}); placed.add(champ)
            ru = fr.get("b") if fr.get("w") == 1 else fr.get("a") if fr.get("w") == 2 else None
            if ru:
                out.append({"rank": 2, "name": ru, "result": "Runner-up"}); placed.add(ru)
        # placement deciders (3rd place, 5th-8th, 9th...): winner takes `place`, loser `place + 1`
        for pm in sorted((m for m in playoff["matches"] if placement_of(m)), key=placement_of):
            tr = res.get(pm["id"], {})
            if tr.get("w") in (1, 2):
                pl = placement_of(pm)
                w = tr["a"] if tr["w"] == 1 else tr["b"]; l = tr["b"] if tr["w"] == 1 else tr["a"]
                if w and w not in placed:
                    out.append({"rank": pl, "name": w, "result": f"{ordinal(pl)} Place"}); placed.add(w)
                if l and l not in placed:
                    out.append({"rank": pl + 1, "name": l, "result": f"{ordinal(pl + 1)} Place"}); placed.add(l)
        out.sort(key=lambda e: e["rank"])
        losers_by_round = {}
        for m in real:
            r = res.get(m["id"], {})
            if r.get("w") in (1, 2):
                loser = r["b"] if r["w"] == 1 else r["a"]
                if loser and loser not in placed:
                    losers_by_round.setdefault(m["round"], []).append(loser)
        size = 2 ** maxRound
        for rnd in sorted(losers_by_round, reverse=True):
            teams = sorted({t for t in losers_by_round[rnd]}, key=lambda t: seed_of.get(t, 999))
            label = titles.get(str(rnd), "Round %d" % rnd)
            tie = len(teams) > 1
            # a round's losers place just below everyone still in after it (Round of 16 = 9th-16th),
            # even while later rounds are unplayed
            rank = max(len(out) + 1, size // 2 ** rnd + 1)
            for t in teams:
                if t not in placed:
                    out.append({"rank": rank, "name": t, "result": label, "tie": tie}); placed.add(t)
    de = next((s for s in stages if s["format"] == DOUBLE_ELIM), None)
    if de:
        for e in de_placements(de):
            if e["name"] not in placed:
                out.append(e); placed.add(e["name"])
        out.sort(key=lambda e: e["rank"])
        return out
    # teams that didn't reach the playoff bracket — rank by their group record. Not while the groups are
    # still being played (an unplayed match, or a swiss round still to draft): nobody's out yet.
    grps = [s for s in stages if s["format"] in GROUP_FORMATS]
    if any(m.get("sa") is None for s in grps for m in s["matches"]) or any(
            s["format"] == "swiss" and s.get("rounds") and not _group_complete(s) for s in grps):
        return out
    ov = overall_table(man)
    if ov and ov["complete"]:                  # one table: everyone below the playoff in its order, no ties
        rank = max(len(out), len(in_bracket)) + 1
        for r in ov["rows"]:
            if r["name"] not in placed and r["name"] not in in_bracket:
                out.append({"rank": rank, "name": r["name"], "result": "Group Stage"}); rank += 1
        return out
    grp_rec, exit_tier = {}, {}
    for s in stages:
        if s["format"] not in GROUP_FORMATS:
            continue
        r2, _ = stage_resolved(s)
        if s["format"] == EXT_GSL:              # going out later in the lower bracket ranks higher
            for tier, mids in enumerate(((GSL_LOWER_FINAL,), (GSL_LOWER_R2,), (4, 3))):
                for mid in mids:
                    if mid in r2:
                        exit_tier[_winner_loser(r2[mid])[1]] = tier
        for row in stage_standings(s, r2):
            nm = row["name"]
            if nm and nm not in grp_rec:
                grp_rec[nm] = (row["w"], -row["l"])
    remaining = sorted((nm for nm in grp_rec if nm not in placed and nm not in in_bracket),
                       key=lambda nm: (exit_tier.get(nm, 0), -grp_rec[nm][0], grp_rec[nm][1], nm.lower()))
    rank = max(len(out), len(in_bracket)) + 1
    for nm in remaining:
        out.append({"rank": rank, "name": nm, "result": "Group Stage", "tie": True}); rank += 1
    return out

def _display_seeds(man):
    """Seed-number badges for the bracket. Use an explicit man['seeds'] map if set, otherwise
    derive it from the single-elim stage's team order (position 1 = seed 1, and so on)."""
    if man.get("seeds"):
        return man["seeds"]
    elim = next((st for st in man.get("stages", []) if st.get("format") in ELIM_FORMATS), None)
    if elim and elim.get("teams"):
        return {nm: i + 1 for i, nm in enumerate(elim["teams"])}
    return {}

def to_standard(man):
    if man.get("finalLeaderboard") or _maps_first(man):
        _load_stats()
        for st in man["stages"]:
            st["_lbSlug"] = man["slug"]            # in-memory only: group tables use the leaderboard's tiebreaks
            st["_lbMapsFirst"] = _maps_first(man)
    ov = overall_table(man) if any(s.get("autoSeed") == "overall" for s in man["stages"]) else None
    for st in man["stages"]:
        if ov and st["format"] == "swiss":
            st["_ovOrder"] = [r["name"] for r in ov["rows"]]   # in-memory only: group tables in the overall table's order
    stages = [stage_to_standard(s) for s in man["stages"]]
    for st in man["stages"]:
        st.pop("_lbSlug", None); st.pop("_lbMapsFirst", None); st.pop("_ovOrder", None)
    # champion = decisive result of the last stage
    champion = None
    lb = leaderboard(man)
    if lb is not None:
        champion = lb["rows"][0]["name"] if lb["complete"] and lb["rows"] else None
    elif man["stages"]:
        last = man["stages"][-1]
        if last["format"] in ELIM_FORMATS:
            _, champion = _elim_resolved(last)
        else:
            st = stages[-1]["standings"]
            # only crown if every match played
            if st and all(m.get("sa") is not None for m in last["matches"]) and last["matches"]:
                champion = st[0]["name"]
    # all participants (unique). Playoff brackets re-enter a subset of the field (or, for a
    # not-yet-seeded event, placeholder slots) — so count the opening group stages when present.
    _grp = [s for s in man["stages"] if s["format"] not in ELIM_FORMATS]
    _src = _grp if _grp else man["stages"]
    seen, parts = set(), []
    for s in _src:
        for t in s["teams"]:
            if t and t not in seen:
                seen.add(t); parts.append({"id": len(parts) + 1, "s": len(parts) + 1, "n": t})
    # flat match list for downstream feeds (results/H2H/records)
    flat = []
    for si, s in enumerate(stages):
        for m in s["matches"]:
            flat.append({**m, "r": (si + 1) * 1000 + (m["r"] or 0), "grp": s["format"] not in ELIM_FORMATS})
    return {
        "slug": man["slug"], "name": man["name"], "date": man["date"], "tier": man["tier"],
        "type": "multi" if len(stages) != 1 else {"single_elim": "single elimination",
                 "round_robin": "round robin", "swiss": "swiss", EXT_GSL: "extended gsl",
                 DOUBLE_ELIM: "double elimination"}[man["stages"][0]["format"]],
        "manual": True, "champion": champion, "stages": stages,
        "participants": parts, "matches": flat, "roundTitles": {},
        "finalStandings": tournament_placements(man),
        "seeds": _display_seeds(man),
        "predictionsLocked": bool(man.get("predictionsLocked")),
        # "playoffs": predictions skip the group stage. They open once the playoff bracket is added
        # and cover it alone (Conquerors 2026, the user's call).
        "predictionsMode": man.get("predictions") or None,
        "completed": bool(man.get("completed")),
        "noHonors": bool(man.get("noHonors")),
        "nationTeam": man.get("nationTeam"),
        "leaderboard": lb,
        "advancePerGroup": advance_per_group(man),     # group tables mark this many as qualified
        # one table of every group team, the top n to the playoff (autoSeed "overall", Pistol Palace)
        **({"overall": ov} if ov else {}),
        # the event's own match rules for BPL Bots ({"maxRounds": 2, "otMaxRounds": 2, "cvars": {...}})
        **({"rules": man["rules"]} if man.get("rules") else {}),
        # false: the maps count for team results only, never for player stats, Rating Points or records
        **({"playerStats": False} if man.get("playerStats") is False else {}),
        # Rating Points from these maps x this, rounded away from zero (Pistol Palace 0.1; elo.py)
        # "ratingWeightPlayoffs": the same for its playoff maps (0.2), "formWeight": how much its matches move
        # the teams' results Elo (0.3; team_rank.py). Both the user's, 12 Dec 2026.
        **({k: man[k] for k in ("ratingWeight", "ratingWeightPlayoffs", "formWeight") if man.get(k) is not None}),
        "groupTiebreak": "maps" if _maps_first(man) else "rounds",   # how level teams are split (see _rank_teams)
        # Before the groups are drawn: who's in (by name) and the slots still to be decided, each
        # filled from another event's final standings ({"tbc": true, "from": <event slug>, "place": n}).
        # parse.py resolves the slots and builds the Teams Attending list from this.
        "field": man.get("field") or [],
        "formatLabel": man.get("formatLabel", ""),
        "formatNote": man.get("formatNote", ""),
    }

# ---------------- persistence ----------------
def path(slug): return os.path.join(MANUAL, slug + ".json")
def load(slug):
    p = path(slug)
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else None
def ensure_third_place(man):
    """S-Tier and Major events always get a 3rd-place decider between the two beaten
    semifinalists. Adds one to any single-elim stage that has a real final (fed by two
    semifinals) and does not already have a third-place match. Idempotent."""
    if man.get("tier") not in ("s", "major"):
        return
    for stage in man.get("stages", []):
        if stage.get("format") != "single_elim":
            continue
        ms = stage.get("matches", [])
        if not ms or any(m.get("thirdPlace") for m in ms):
            continue
        reals = [m for m in ms if not is_placement(m)]
        final = max(reals, key=lambda m: m["id"])
        fa, fb = final.get("fa", {}), final.get("fb", {})
        if "match" in fa and "match" in fb:            # a real final fed by two semifinals
            nid = max(m["id"] for m in ms) + 1
            ms.append({"id": nid, "round": final["round"],
                       "fa": {"loserOf": fa["match"]}, "fb": {"loserOf": fb["match"]},
                       "bestOf": None, "thirdPlace": True})

def _group_complete(st):
    if st.get("format") == EXT_GSL:
        return bool(st["matches"]) and all(m.get("sa") is not None and m.get("sb") is not None for m in st["matches"])
    total = st.get("rounds", SWISS_DEFAULT_ROUNDS)
    rounds = {m["round"] for m in st["matches"]}
    return (rounds == set(range(1, total + 1)) and
            all(m.get("sa") is not None and m.get("sb") is not None for m in st["matches"]))

def _meet_round(order, s, t):
    """The bracket round in which seeds s and t would meet (1 = first round), given seed_order()."""
    pa, pb, r = order.index(s), order.index(t), 1
    while pa // 2 != pb // 2:
        pa //= 2; pb //= 2; r += 1
    return r

def _swiss_top2_seeds(man, groups, n):
    """The playoff's teams in seed order (seed 1 first), or None if the groups don't fill it.
    Each group's order is the one its table shows (the event's tiebreaks: map difference first when
    "tiebreak" is "maps"). Group winners take seeds 1..G, ranked across groups on the same key. The
    runners-up fill G+1..2G so that two teams from the same group meet as late as possible (only in the
    final for 4 groups / 8 teams), and otherwise the better runner-up gets the better seed."""
    _load_stats()
    mf = _maps_first(man)
    winners, runners, allstats = [], [], {}
    for g in groups:
        stats, h2h = _stage_table(g, man["slug"])
        allstats.update(stats)
        if man.get("finalLeaderboard") or mf:
            order = [nm for nm, _ in _rank_teams(list(stats), stats, h2h, mf)]
        else:
            res, _ = stage_resolved(g)
            order = [x["name"] for x in stage_standings(g, res)]
        if len(order) < 2:
            return None
        winners.append((order[0], g["name"])); runners.append((order[1], g["name"]))
    if 2 * len(winners) != n:
        return None
    md = lambda nm: allstats[nm]["mw"] - allstats[nm]["ml"]
    rd = lambda nm: allstats[nm]["rf"] - allstats[nm]["ra"]
    key = lambda x: (-allstats[x[0]]["w"], allstats[x[0]]["l"]) + ((-md(x[0]), -rd(x[0])) if mf else (-rd(x[0]), -md(x[0]))) + (x[0].lower(),)
    winners.sort(key=key); runners.sort(key=key)
    G = len(winners)
    p = 1
    while p < n:
        p *= 2
    so = seed_order(p)
    rounds = int(math.log2(p))
    group_of = {nm: gname for nm, gname in winners + runners}
    best = None
    for perm in itertools.permutations(range(G)):          # perm[k] = which runner gets seed G+1+k
        teams = [w for w, _ in winners] + [runners[i][0] for i in perm]
        meets = [0] * rounds
        for a in range(n):
            for b in range(a + 1, n):
                if group_of[teams[a]] == group_of[teams[b]]:
                    meets[_meet_round(so, a + 1, b + 1) - 1] += 1
        cost = (tuple(meets), perm)                          # earliest same-group meeting first, then rank order
        if best is None or cost < best[0]:
            best = (cost, teams)
    return best[1]

def ext_gsl_qualifiers(st):
    """(upper final winner, lower final winner) of a finished Extended GSL group, else (None, None)."""
    if not _group_complete(st):
        return None, None
    res, _ = _elim_resolved(st)
    return _winner_loser(res[GSL_UPPER_FINAL])[0], _winner_loser(res[GSL_LOWER_FINAL])[0]

def _seed_from_ext_gsl(man, po):
    """Four Extended GSL groups feed an 8-team bracket, each group's two slots as soon as it ends. The
    quarterfinals are A upper v B lower and C upper v D lower in one half, B upper v A lower and D upper v
    C lower in the other, so two teams from one group can only meet in the final. Slot order is seed
    order (gen_single_elim plays 1v8, 4v5, 2v7, 3v6). The seed badges stay the group draw's."""
    groups = [s for s in man["stages"] if s.get("format") == EXT_GSL]
    if len(groups) != 4 or len(po["teams"]) != 8:
        return
    (au, al), (bu, bl), (cu, cl), (du, dl) = [ext_gsl_qualifiers(g) for g in groups]
    was_seeded = all(po["teams"])
    po["teams"] = [t or "" for t in (au, bu, du, cu, dl, cl, al, bl)]
    if all(po["teams"]) and not was_seeded and man.get("predictions") == "playoffs":
        man["predictionsLocked"] = False            # ▶ Start locked them for the groups

def advance_per_group(man):
    """How many of each swiss group reach the self-seeding playoff (None without one)."""
    po = next((s for s in man.get("stages", []) if s.get("autoSeed")), None)
    groups = [s for s in man.get("stages", []) if s.get("format") == "swiss"]
    if not po or not groups or po.get("autoSeed") == "overall":
        return None
    return int(po.get("perGroup") or len(po["teams"]) // len(groups))

def auto_seed_playoffs(man):
    """A playoff stage with an autoSeed fills itself from the swiss groups once EVERY group is complete:
    "swiss_top2": the top 2 of each group, placed by _swiss_top2_seeds;
    "leaderboard" (Conquerors 2026, the user's call): the top `perGroup` of each group go onto one
    internal leaderboard, ordered exactly like a finalLeaderboard event's (Legends 2026), and take
    seeds 1..n from it (1 v n, ...). The board itself is never published.
    Re-evaluated on every save until a playoff score exists (so a corrected group score re-seeds);
    while groups are unfinished the slots stay TBD. Playoff-only predictions open the moment it seeds."""
    po = next((s for s in man.get("stages", []) if s.get("autoSeed") in ("swiss_top2", "leaderboard", "overall", EXT_GSL)), None)
    if not po or any(m.get("sa") is not None for m in po["matches"]):
        return
    if po["autoSeed"] == EXT_GSL:
        _seed_from_ext_gsl(man, po)
        return
    groups = [s for s in man["stages"] if s.get("format") == "swiss"]
    n = len(po["teams"])
    was_seeded = all(po["teams"])
    if groups and all(_group_complete(g) for g in groups):
        if po["autoSeed"] == "overall":
            order = [r["name"] for r in overall_table(man)["rows"]][:n]
            order = order if len(order) == n else None
        elif po["autoSeed"] == "leaderboard":
            order = [r["name"] for r in leaderboard(man, advance_per_group(man))["rows"]]
            order = order if len(order) == n else None
        else:
            order = _swiss_top2_seeds(man, groups, n)
        if order:
            man.setdefault("groupSeeds", man.get("seeds") or {})
            po["teams"] = order
            man["seeds"] = {nm: i + 1 for i, nm in enumerate(order)}
            if not was_seeded and man.get("predictions") == "playoffs":
                man["predictionsLocked"] = False             # ▶ Start locked them for the groups
            return
    po["teams"] = [""] * n                                  # not ready: every slot TBD
    if "groupSeeds" in man:
        man["seeds"] = man["groupSeeds"]

def save(man):
    auto_seed_playoffs(man)
    ensure_third_place(man)
    json.dump(man, open(path(man["slug"]), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(to_standard(man), open(os.path.join(TDIR, man["slug"] + ".json"), "w", encoding="utf-8"),
              ensure_ascii=False)
_moves_cache = {"mtime": None, "moves": []}


def moved_since(player, date):
    """True if the player has a roster move (transfer, release, signing) dated on or after `date`:
    they've moved on from whatever team they played an earlier event for."""
    p = os.path.join(ROOT, "data", "roster_moves.json")
    try:
        mt = os.path.getmtime(p)
        if mt != _moves_cache["mtime"]:
            _moves_cache["moves"] = json.load(open(p, encoding="utf-8"))
            _moves_cache["mtime"] = mt
    except Exception:
        return False
    n = lambda x: re.sub(r"[^a-z0-9]", "", (x or "").lower())
    k = n(player)
    return any(n(m.get("player")) == k and (m.get("date") or "") >= (date or "") for m in _moves_cache["moves"])


def team_finished(slug, team):
    """True when `team` has no games left in the running manual event `slug`: none of its matches are
    unplayed, its swiss group is complete, and no playoff still has unseeded slots it could enter.
    Players of a finished team are free to move: their event line-up stays as it played, but the
    live-roster rules (profile shows the event team, Site Health, Roster Tools warnings) stop applying."""
    man = load(slug)
    if not man or not team:
        return False
    n = lambda x: re.sub(r"[^a-z0-9]", "", (x or "").lower())
    k = n(team)
    for st in man.get("stages", []):
        if st["format"] == "single_elim" and st.get("autoSeed") != EXT_GSL and any(not t for t in st.get("teams", [])):
            return False                                    # unseeded playoff: they might still qualify
        if st["format"] == EXT_GSL and not _group_complete(st):
            r_, _ = _elim_resolved(st)                      # through, but the playoff slot fills when the group ends
            if k in {n(_winner_loser(r_[x])[0]) for x in (GSL_UPPER_FINAL, GSL_LOWER_FINAL)}:
                return False
        if st["format"] == "swiss" and k in {n(t) for t in st.get("teams", [])} and not _group_complete(st):
            return False
        res, _ = stage_resolved(st)
        for r in res.values():
            if r.get("w") in (1, 2) or r.get("bye"):
                continue
            if k in (n(r.get("a")), n(r.get("b"))):
                return False
    return True

def refresh_standards():
    """Rewrite every manual event's standard file from its current data (run at the start of each build),
    so standings that depend on other files (scoreboards -> round difference) are never stale.
    Only files whose content changed are written. Returns the slugs rewritten."""
    done = []
    for f in sorted(os.listdir(MANUAL)):
        if not f.endswith(".json"):
            continue
        man = load(f[:-5])
        if not man:
            continue
        out = os.path.join(TDIR, man["slug"] + ".json")
        new = json.dumps(to_standard(man), ensure_ascii=False)
        old = open(out, encoding="utf-8").read() if os.path.exists(out) else None
        if new != old:
            open(out, "w", encoding="utf-8").write(new)
            done.append(man["slug"])
    return done

def delete(slug):
    for d in (MANUAL, TDIR):
        p = os.path.join(d, slug + ".json")
        if os.path.exists(p): os.remove(p)
def list_manual():
    out = []
    for fn in sorted(os.listdir(MANUAL)):
        if fn.endswith(".json"):
            m = json.load(open(os.path.join(MANUAL, fn), encoding="utf-8"))
            out.append({"slug": m["slug"], "name": m["name"], "tier": m["tier"], "date": m["date"],
                        "stages": len(m.get("stages", [])), "predictionsLocked": bool(m.get("predictionsLocked")),
                        "completed": bool(m.get("completed"))})
    return out

# ---------------- mutations ----------------
def create(name, tier, date):
    man = {"slug": slugify(name), "name": name.strip(), "tier": tier, "date": date, "stages": []}
    save(man); return man

def _next_stage_id(man):
    return (max([s["id"] for s in man["stages"]], default=0) + 1)

def add_stage(slug, name, fmt, teams, best_of=1):
    man = load(slug)
    if not man: return None
    teams = [t.strip() for t in teams if t and t.strip()]
    if fmt == "single_elim":
        matches, titles = gen_single_elim(teams)
        if man.get("finalBestOf") and matches:         # e.g. Bo3 bracket with a Bo5 grand final
            matches[-1]["bestOf"] = int(man["finalBestOf"])
    elif fmt == "round_robin":
        matches, titles = gen_round_robin(teams)
    elif fmt == EXT_GSL:
        matches, titles = gen_ext_gsl(teams)
    elif fmt == DOUBLE_ELIM:
        matches, titles = gen_double_elim(teams)
    else:  # swiss — start empty, add matches by hand
        matches, titles = [], {}
    man["stages"].append({"id": _next_stage_id(man), "name": name.strip() or fmt,
                          "format": fmt, "bestOf": int(best_of or 1), "teams": teams,
                          "matches": matches, "roundTitles": titles})
    # Playoff-only predictions open when the bracket goes in, even if ▶ Start locked them during the groups.
    if fmt == "single_elim" and man.get("predictions") == "playoffs":
        man["predictionsLocked"] = False
    save(man); return man

def set_predictions_locked(slug, locked):
    """Lock/unlock predictions for an event. Locking = the tournament has started,
    so no new predictions and no edits to existing ones are accepted by the UI."""
    man = load(slug)
    if not man: return None
    man["predictionsLocked"] = bool(locked)
    save(man); return man

def _freeze_rosters(slug):
    """Snapshot the event's current resolved line-ups into hist_rosters.json so a later roster
    change can't retroactively rewrite who played this finished event ('the roster that played')."""
    data_path = os.path.join(ROOT, "site", "data.json")
    if not os.path.exists(data_path):
        return
    try:
        d = json.load(open(data_path, encoding="utf-8"))
    except Exception:
        return
    tr = next((t for t in d.get("tournaments", []) if t.get("slug") == slug), None)
    if not tr:
        return
    rows = []
    for r in tr.get("attending", []):
        players = [{"name": p["name"], "captain": bool(p.get("captain")), "curSlug": p.get("slug")}
                   for p in r.get("players", []) if p.get("name")]
        if players:
            rows.append({"team": r.get("team"), "teamSlug": r.get("teamSlug"), "players": players})
    if not rows:
        return
    hp = os.path.join(ROOT, "data", "hist_rosters.json")
    hist = json.load(open(hp, encoding="utf-8")) if os.path.exists(hp) else {}
    hist[slug] = rows
    json.dump(hist, open(hp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

def set_completed(slug, completed):
    """Mark an event finished. On completion its rosters are frozen (pinned) so they stay 'the
    roster that played', and it's archived off the active admin list. Reopening just un-archives
    it (the pinned rosters remain until it's completed again)."""
    man = load(slug)
    if not man: return None
    man["completed"] = bool(completed)
    if man["completed"]:
        _freeze_rosters(slug)
    save(man); return man

def _stage(man, sid):
    return next((s for s in man["stages"] if s["id"] == int(sid)), None)

def set_score(slug, sid, mid, sa, sb):
    man = load(slug); st = _stage(man, sid) if man else None
    if not st: return None
    for m in st["matches"]:
        if m["id"] == int(mid):
            was = (m.get("sa"), m.get("sb"))
            m["sa"] = None if sa in ("", None) else int(sa)
            m["sb"] = None if sb in ("", None) else int(sb)
            if m["sa"] is not None and m["sb"] is not None:
                # when this result was recorded (surfaces recent matches, orders the rating replay).
                # Saving the same score again keeps the first time (2026-11-26: re-saving an August
                # result stamped it as new, so it replayed last and posted a fresh "upset" card).
                if not (m.get("ts") and was == (m["sa"], m["sb"])):
                    m["ts"] = int(time.time())
            else:
                m.pop("ts", None)
    if st.get("format") == "swiss":
        auto_draft_swiss(st)                    # completing a round auto-drafts the next one
    save(man); return man

def add_match(slug, sid, rnd, a, b):
    man = load(slug); st = _stage(man, sid) if man else None
    if not st: return None
    nid = max([m["id"] for m in st["matches"]], default=0) + 1
    st["matches"].append({"id": nid, "round": int(rnd or 1), "a": a, "b": b, "sa": None, "sb": None})
    st["roundTitles"].setdefault(str(int(rnd or 1)), f"Round {int(rnd or 1)}")
    save(man); return man

def del_match(slug, sid, mid):
    man = load(slug); st = _stage(man, sid) if man else None
    if not st: return None
    st["matches"] = [m for m in st["matches"] if m["id"] != int(mid)]
    save(man); return man

def rename_round(slug, sid, rnd, title):
    man = load(slug); st = _stage(man, sid) if man else None
    if not st: return None
    st.setdefault("roundTitles", {})[str(rnd)] = title
    save(man); return man

def set_bestof(slug, sid, bo):
    man = load(slug); st = _stage(man, sid) if man else None
    if not st: return None
    st["bestOf"] = int(bo or 1); save(man); return man

def rename_stage(slug, sid, name):
    man = load(slug); st = _stage(man, sid) if man else None
    if not st: return None
    st["name"] = name.strip() or st["name"]; save(man); return man

def reseed(slug, sid, teams):
    man = load(slug); st = _stage(man, sid) if man else None
    if not st: return None
    teams = [t.strip() for t in teams if t and t.strip()]
    st["teams"] = teams
    if st["format"] == "single_elim":
        st["matches"], st["roundTitles"] = gen_single_elim(teams)
    elif st["format"] == "round_robin":
        st["matches"], st["roundTitles"] = gen_round_robin(teams)
    elif st["format"] == EXT_GSL:
        st["matches"], st["roundTitles"] = gen_ext_gsl(teams)
    elif st["format"] == DOUBLE_ELIM:
        titles = st.get("roundTitles") or {}       # keep renamed rounds when the structure is the same
        st["matches"], fresh = gen_double_elim(teams)
        st["roundTitles"] = titles if set(titles) == set(fresh) else fresh
    save(man); return man

def del_stage(slug, sid):
    man = load(slug)
    if not man: return None
    man["stages"] = [s for s in man["stages"] if s["id"] != int(sid)]
    save(man); return man

# ---------- per-match player scoreboards ----------
MSFILE = os.path.join(ROOT, "data", "match_stats.json")
KILLS_DIR = os.path.join(ROOT, "data", "kills")

def save_kills(slug, ref, maps):
    """The heatmaps' kills (6 Nov 2026): the BPL Bots launcher sends each map it played with a
    "kills" list ([round, side, killer, killer's team, victim, victim's team, kx, ky, kz, vx, vy, vz,
    weapon, headshot]). They're taken off the maps here (in place) and kept in
    data/kills/<slug>/<ref>.json, one list per map in order, since match_stats.json is read whole
    by the build. A map that comes without them (the admin's scoreboard form, maps already on the
    page) keeps the ones stored for it, when it's still the same map. build/heatmaps.py reads them."""
    path = os.path.join(KILLS_DIR, slug, f"{ref}.json")
    try:
        old = json.load(open(path, encoding="utf-8")).get("maps", [])
    except (OSError, ValueError):
        old = []
    out = []
    for i, m in enumerate(maps):
        k = m.pop("kills", None)
        if k is None:
            prev = old[i] if i < len(old) else None
            k = prev["kills"] if prev and prev.get("map") == m.get("map") else []
        out.append({"map": m.get("map"), "kills": k})
    if any(x["kills"] for x in out):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        json.dump({"maps": out}, open(path, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    elif os.path.exists(path):
        os.remove(path)
def _derive_match_score(maps):
    """From the per-map scoreboards, return (sa, sb) for the match, or None.
    1 map  -> that map's round score (Bo1, e.g. 13-8).
    2+ maps -> maps won by each side (Bo3/Bo5, e.g. 2-1)."""
    scored = [m for m in maps if m.get("scoreA") is not None and m.get("scoreB") is not None]
    if not scored:
        return None
    if len(scored) == 1:
        return int(scored[0]["scoreA"]), int(scored[0]["scoreB"])
    sa = sum(1 for m in scored if int(m["scoreA"]) > int(m["scoreB"]))
    sb = sum(1 for m in scored if int(m["scoreB"]) > int(m["scoreA"]))
    return sa, sb

def save_match_stats(slug, ref, maps, best_of=None, veto=None):
    """best_of (optional, e.g. 3): the series length, for scoreboards uploaded map by map (the
    BPL Bots launcher). The match result is then only set once a team has won the series; until
    then it stays unplayed, so a Bo3 with one map in isn't recorded as a 13-8 Bo1.
    veto (optional): the map veto the launcher played the match from, {"fmt", "steps": [{"side"
    ("a"/"b"/"d", the match's team a/b), "action" (ban/pick/decider), "map", "reason", "wrA", "wrB",
    "startSide"/"sideAB"/"coin" on played maps}]}. Without one (the admin's scoreboard form), the
    match keeps the veto it had."""
    data = json.load(open(MSFILE, encoding="utf-8")) if os.path.exists(MSFILE) else {}
    data.setdefault(slug, {})
    maps = [m for m in (maps or []) if m.get("players")]
    save_kills(slug, ref, maps)          # the heatmaps' kills go to their own file, not into match_stats.json
    if maps:
        veto = veto or data[slug].get(str(ref), {}).get("veto")
        old_maps = data[slug].get(str(ref), {}).get("maps", [])
        for i, m in enumerate(maps):      # the round history (BPL Bots plugin): kept when a save comes without it
            if not m.get("rounds") and i < len(old_maps) and old_maps[i].get("map") == m.get("map") and old_maps[i].get("rounds"):
                m["rounds"] = old_maps[i]["rounds"]
        data[slug][str(ref)] = {"maps": maps, **({"veto": veto} if veto else {})}
    else:
        data[slug].pop(str(ref), None)
        if not data[slug]:
            data.pop(slug, None)
    json.dump(data, open(MSFILE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    # auto-set the match result from the scoreboards (manual "stageId-matchId" refs only)
    if maps and "-" in str(ref):
        derived = _derive_match_score(maps)
        if best_of and int(best_of) > 1:
            scored = [m for m in maps if m.get("scoreA") is not None and m.get("scoreB") is not None]
            wa = sum(1 for m in scored if int(m["scoreA"]) > int(m["scoreB"]))
            wb = sum(1 for m in scored if int(m["scoreB"]) > int(m["scoreA"]))
            need = int(best_of) // 2 + 1
            derived = (wa, wb) if max(wa, wb) >= need else (None, None)
        if derived is not None:
            try:
                sid, mid = str(ref).split("-", 1)
                set_score(slug, int(sid), int(mid), derived[0], derived[1])
            except (ValueError, TypeError):
                pass
