"""Skins locker catalog (17 Dec 2026): site/skin_catalog.json, read by the site's #/skins page.

The site works out each bot's skins itself, exactly the way BPL Bots' bpl_skins plugin rolls them in game
(the player's slug + their earnings rank), so a new earnings rank or a hand-picked skin (data/bot_skins.json)
shows on the next build with no catalog change. This file only holds what that roll needs from the game, plus
pictures:
  - every knife and gun with the finishes it can roll (real_skins.cfg) and each one's price tier
    (skin_prices.cfg), in the plugin's own order, so the same roll picks the same item;
  - every finish a weapon can have at all (a hand-picked skin can be any of them);
  - finish names, rarities and Doppler phases ("phase2", "sapphire": the game's own codes);
  - a picture per weapon + finish from the ByMykel/CSGO-API skins.json (MIT), served by Steam's image host.

Run it again after changing BPL Bots' plugin/skin_prices.cfg or real_skins.cfg (or after a CS:GO item update):
  python build/make_skin_catalog.py <ByMykel skins.json> [--game <csgo dir>] [--bots <bpl-bots dir>]
"""
import argparse
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GAME = r"C:/Program Files (x86)/Steam/steamapps/common/csgo legacy/csgo"
BOTS = r"C:/BPL/bpl-bots"
IMG_HOST = "https://community.akamai.steamstatic.com/economy/image/"
CUSTOM_PAINT = 1300          # BetterBots' own skins: not in CS:GO
TOP, MID = 6, 4
GEM = re.compile(r"phase\d|ruby|sapphire|blackpearl|emerald")


def kv_parse(path):
    """Valve KeyValues -> nested [(key, value or list)]."""
    txt = open(path, encoding="utf-8", errors="replace").read()
    toks = re.findall(r'"((?:[^"\\]|\\.)*)"|([{}])|//[^\n]*', txt)
    pos = 0

    def block():
        nonlocal pos
        out = []
        while pos < len(toks):
            s, br = toks[pos]
            if br == "}":
                pos += 1
                return out
            if not s and not br:
                pos += 1
                continue
            key = s
            pos += 1
            s2, br2 = toks[pos]
            if br2 == "{":
                pos += 1
                out.append((key, block()))
            else:
                out.append((key, s2))
                pos += 1
        return out
    return block()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("images", help="ByMykel/CSGO-API public/api/en/skins.json")
    ap.add_argument("--game", default=GAME)
    ap.add_argument("--bots", default=BOTS)
    args = ap.parse_args()

    items = json.load(open(os.path.join(args.game, "addons/sourcemod/data/items_en.json"), encoding="utf-8"))
    cfg = os.path.join(args.bots, "plugin")
    prices = {k: dict(v) for k, v in kv_parse(os.path.join(cfg, "skin_prices.cfg"))[0][1]}
    real = set()
    for d, lst in kv_parse(os.path.join(cfg, "real_skins.cfg"))[0][1]:
        for x in lst.split():
            real.add((int(d), int(x)))

    paints = items["paints"]
    paint_name = {p["def_index"]: p["item_name"] for p in paints}
    paint_rar = {p["def_index"]: p["rarity"]["id"] for p in paints}

    def price(sec, key, dflt):
        v = prices.get(sec, {}).get(key)
        return int(v) if v is not None else dflt

    def gun_tier(wname, paint):
        t = price("guns", f"{wname} | {paint_name.get(paint, '')}", -1)
        if t != -1:
            return t
        r = paint_rar.get(paint, 0)
        return 1 if r <= 1 else 6 if r >= 7 else 5 if r == 6 else r

    def finish_tier(paint):
        t = price("paints", str(paint), -1)
        if t != -1:
            return t
        n = paint_name.get(paint, "")
        i = n.find(" (")
        if i != -1:
            n = n[:i]
        return price("knife_finishes", n, MID)

    weapons, knives, used = {}, [], set()
    for w in items["weapons"]:
        d = w["def_index"]
        if d <= 0 or d >= 1024 or d in (42, 59):
            continue
        knife = 500 <= d < 526
        if not knife and (w.get("slot") == 2 or d >= 526):
            continue
        own_raw = w.get("paints") or {}
        own = set(own_raw.values()) if isinstance(own_raw, dict) else set(own_raw)
        roll, every = [], []
        for p in paints:                       # the plugin's order: the game's paint list
            pd = p["def_index"]
            if pd not in own or pd <= 0 or pd >= CUSTOM_PAINT:
                continue
            every.append(pd)
            if real and (d, pd) not in real:
                continue
            roll.append([pd, finish_tier(pd) if knife else gun_tier(w["item_name"], pd)])
        if not roll and not knife:
            continue
        roll.append([0, MID if knife else 0])  # no finish: a vanilla knife / a plain gun
        weapons[str(d)] = {"n": w["item_name"], "k": 1 if knife else 0, "r": roll, "all": every}
        used.update(every)
        if knife:
            knives.append([d, w["item_name"], price("knives", w["item_name"], MID)])

    pmeta = {}
    for p in paints:
        pd = p["def_index"]
        if pd not in used:
            continue
        g = GEM.search(p.get("name") or "")
        pmeta[str(pd)] = [p["item_name"], paint_rar.get(pd, 0)] + ([g.group(0)] if g else [])   # a Doppler phase, by its code

    imgs, missing = {}, 0
    for e in json.load(open(args.images, encoding="utf-8")):
        try:
            key = f"{int(e['weapon']['weapon_id'])}_{int(e['paint_index'])}"
        except (KeyError, TypeError, ValueError):
            continue
        url = e.get("image") or ""
        if url.startswith(IMG_HOST) and key.split("_")[0] in weapons:
            imgs[key] = url[len(IMG_HOST):]
    for d, w in weapons.items():
        for pd in w["all"]:
            if f"{d}_{pd}" not in imgs:
                missing += 1

    out = {"_about": "build/make_skin_catalog.py: BPL Bots' skin roll tables + pictures (ByMykel/CSGO-API, MIT)",
           "img": IMG_HOST, "knives": knives, "w": weapons, "p": pmeta, "i": imgs}
    path = os.path.join(ROOT, "site", "skin_catalog.json")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    print(f"{len(weapons)} weapons ({len(knives)} knives), {len(pmeta)} finishes, {len(imgs)} pictures "
          f"({missing} finishes without one), {os.path.getsize(path) // 1024} KB -> {path}")


if __name__ == "__main__":
    sys.exit(main())
