#!/usr/bin/env python3
"""The Groups page (Players menu, 25 Dec 2026): data/groups.json -> data["groups"].

A group is a set of players who belong together outside the BPL (VSPO! is the first), whatever team they play
for. The file lists members by name; here they become player slugs, following renames (name_changes.json and the
"also known as" names). The page works everything else out from the players themselves, so it never goes stale.
Names that match nobody are kept in "missing", which Site Health reports (build/health.py).
A section can take in another group ("group": its slug) instead of listing members: VTubers takes in VSPO!.
"""
import json, os, re, unicodedata


def _key(s):
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", s or "").lower())


def _load(path):
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def run(players, data_dir):
    by = {}
    for p in players:                                   # current names win over old ones
        by.setdefault(_key(p["name"]), p["slug"])
    for p in players:
        for a in p.get("aka") or []:
            by.setdefault(_key(a), p["slug"])
    for old, new in _load(os.path.join(data_dir, "name_changes.json")).items():
        if isinstance(new, str) and _key(new) in by:
            by.setdefault(_key(old), by[_key(new)])
    raw = _load(os.path.join(data_dir, "groups.json")).get("groups", [])
    named = {g["slug"]: [n for s in g.get("sections", []) for n in s.get("members", [])] for g in raw}
    out = []
    for g in raw:
        sections, missing = [], []
        for s in g.get("sections", []):
            slugs = []                                  # a player can be in more than one section
            for n in named.get(s["group"], []) if s.get("group") else s.get("members", []):
                slug = by.get(_key(n))
                if not slug:
                    if not s.get("group") and n not in missing:   # reported once, by the group that lists them
                        missing.append(n)
                elif slug not in slugs:
                    slugs.append(slug)
            if s.get("group") and s["group"] not in named:
                missing.append(f"group:{s['group']}")
            sec = {"name": s.get("name") or "", "short": s.get("short") or "", "members": slugs}
            if s.get("group"):
                sec["group"] = s["group"]
            sections.append(sec)
        row = {k: g[k] for k in ("slug", "name", "tag", "color", "logo", "about", "url", "asOf", "sectionLabel") if g.get(k)}
        row["sections"] = sections
        if missing:
            row["missing"] = missing
        out.append(row)
    return out
