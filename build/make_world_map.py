"""Draws the country shapes for the site's World map page (#/world): site/world.json.

Run by hand, only when the shapes need redrawing; parse.py never does:
    python build/make_world_map.py countries-50m.json
The input is countries-50m.json from the npm package world-atlas 2.0.2 (Natural Earth 1:50m, public domain).
Output: {"w", "h", "c": [[iso2, name, path, x, y, size], ...]}. x, y = the middle of the country's biggest piece and
size = that piece's shorter side, both in map units, so the page can put a dot on countries too small to click.
Borders are simplified once per shared arc, so neighbours never pull apart. Countries across the date line (Russia, Fiji)
are cut there, or their shapes would run back across the whole map."""
import json, math, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
W = 2000.0
TOL = 0.35            # how far (map units) a simplified coast may stray
MIN_AREA = 0.6        # smaller islands are left out, unless they're the country's biggest piece

ISO = """004 af 008 al 010 aq 012 dz 016 as 020 ad 024 ao 028 ag 031 az 032 ar 036 au 040 at 044 bs 048 bh 050 bd 051 am 052 bb
056 be 060 bm 064 bt 068 bo 070 ba 072 bw 076 br 084 bz 086 io 090 sb 092 vg 096 bn 100 bg 104 mm 108 bi 112 by 116 kh 120 cm
124 ca 132 cv 136 ky 140 cf 144 lk 148 td 152 cl 156 cn 158 tw 170 co 174 km 178 cg 180 cd 184 ck 188 cr 191 hr 192 cu 196 cy
203 cz 204 bj 208 dk 212 dm 214 do 218 ec 222 sv 226 gq 231 et 232 er 233 ee 234 fo 238 fk 239 gs 242 fj 246 fi 248 ax 250 fr
258 pf 260 tf 262 dj 266 ga 268 ge 270 gm 275 ps 276 de 288 gh 296 ki 300 gr 304 gl 308 gd 316 gu 320 gt 324 gn 328 gy 332 ht
334 hm 336 va 340 hn 344 hk 348 hu 352 is 356 in 360 id 364 ir 368 iq 372 ie 376 il 380 it 384 ci 388 jm 392 jp 398 kz 400 jo
404 ke 408 kp 410 kr 414 kw 417 kg 418 la 422 lb 426 ls 428 lv 430 lr 434 ly 438 li 440 lt 442 lu 446 mo 450 mg 454 mw 458 my
462 mv 466 ml 470 mt 478 mr 480 mu 484 mx 492 mc 496 mn 498 md 499 me 500 ms 504 ma 508 mz 512 om 516 na 520 nr 524 np 528 nl
531 cw 533 aw 534 sx 540 nc 548 vu 554 nz 558 ni 562 ne 566 ng 570 nu 574 nf 578 no 580 mp 583 fm 584 mh 585 pw 586 pk 591 pa
598 pg 600 py 604 pe 608 ph 612 pn 616 pl 620 pt 624 gw 626 tl 630 pr 634 qa 642 ro 643 ru 646 rw 652 bl 654 sh 659 kn 660 ai
662 lc 663 mf 666 pm 670 vc 674 sm 678 st 682 sa 686 sn 688 rs 690 sc 694 sl 702 sg 703 sk 704 vn 705 si 706 so 710 za 716 zw
724 es 728 ss 729 sd 732 eh 740 sr 748 sz 752 se 756 ch 760 sy 762 tj 764 th 768 tg 776 to 780 tt 784 ae 788 tn 792 tr 795 tm
796 tc 800 ug 804 ua 807 mk 818 eg 826 gb 831 gg 832 je 833 im 834 tz 840 us 850 vi 854 bf 858 uy 860 uz 862 ve 876 wf 882 ws
887 ye 894 zm""".split()
ISO = dict(zip(ISO[::2], ISO[1::2]))
NAMES = {"us": "United States", "ba": "Bosnia and Herzegovina", "mk": "North Macedonia", "cz": "Czechia", "do": "Dominican Republic",
         "cd": "DR Congo", "cf": "Central African Republic", "gq": "Equatorial Guinea", "ss": "South Sudan", "eh": "Western Sahara",
         "sb": "Solomon Islands", "fk": "Falkland Islands", "tf": "French Southern Lands", "gs": "South Georgia"}


def project(lon, lat):
    """Natural Earth projection (Savric et al.), scaled to W wide."""
    x, y = math.radians(lon), math.radians(lat)
    p2 = y * y
    p4 = p2 * p2
    px = x * (0.8707 - 0.131979 * p2 + p4 * (-0.013791 + p4 * (0.003971 * p2 - 0.001529 * p4)))
    py = y * (1.007226 + p2 * (0.015085 + p4 * (-0.044475 + 0.028874 * p2 - 0.005916 * p4)))
    k = W / (2 * 0.8707 * math.pi)
    return W / 2 + px * k, -py * k


def simplify(where, tol):
    """Douglas-Peucker on (lon, lat) points, measured on the map; ends kept."""
    if len(where) < 3:
        return where
    pts = [project(*q) for q in where]
    keep, stack = {0, len(pts) - 1}, [(0, len(pts) - 1)]
    if pts[0] == pts[-1]:                        # a closed ring has no chord: split it at the furthest point
        far = max(range(len(pts)), key=lambda i: math.dist(pts[i], pts[0]))
        keep.add(far)
        stack = [(0, far), (far, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        (ax, ay), (bx, by) = pts[a], pts[b]
        dx, dy = bx - ax, by - ay
        n = math.hypot(dx, dy)
        best, at = tol, None
        for i in range(a + 1, b):
            x, y = pts[i]
            d = abs(dy * (x - ax) - dx * (y - ay)) / n if n else math.hypot(x - ax, y - ay)
            if d > best:
                best, at = d, i
        if at is not None:
            keep.add(at)
            stack += [(a, at), (at, b)]
    return [where[i] for i in sorted(keep)]


def unwrap(pts):
    """Longitudes without the jump from 180 to -180."""
    out, off = [], 0
    for i, (x, y) in enumerate(pts):
        if i:
            d = x - pts[i - 1][0]
            off += -360 if d > 180 else 360 if d < -180 else 0
        out.append((x + off, y))
    return out


def cut(ring):
    """The ring as one or two rings inside -180..180."""
    ring = unwrap(ring)
    parts = []
    for shift in (0, 360, -360):
        pts = [(x + shift, y) for x, y in ring]
        for edge, keep in ((180, lambda x: x <= 180), (-180, lambda x: x >= -180)):
            new = []
            for i, b in enumerate(pts):
                a = pts[i - 1]
                if keep(a[0]) != keep(b[0]):
                    f = (edge - a[0]) / (b[0] - a[0])
                    new.append((edge, a[1] + f * (b[1] - a[1])))
                if keep(b[0]):
                    new.append(b)
            pts = new
        if len(pts) > 2:
            parts.append(pts)
    return parts


def area(ring):
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:] + ring[:1])) / 2


def middle(ring):
    s = area(ring)
    cx = sum((a[0] + b[0]) * (a[0] * b[1] - b[0] * a[1]) for a, b in zip(ring, ring[1:] + ring[:1])) / (6 * s)
    cy = sum((a[1] + b[1]) * (a[0] * b[1] - b[0] * a[1]) for a, b in zip(ring, ring[1:] + ring[:1])) / (6 * s)
    return cx, cy


def main(src):
    topo = json.load(open(src, encoding="utf-8"))
    (sx, sy), (tx, ty) = topo["transform"]["scale"], topo["transform"]["translate"]
    raw, thin = [], []
    for arc in topo["arcs"]:
        x = y = 0
        pts = []
        for dx, dy in arc:
            x, y = x + dx, y + dy
            pts.append((x * sx + tx, y * sy + ty))
        raw.append(pts)
        thin.append(simplify(pts, TOL))

    def ring_of(refs, arcs):
        out = []
        for r in refs:
            pts = arcs[r] if r >= 0 else arcs[~r][::-1]
            out += pts[1:] if out else pts
        return out[:-1] if out and out[0] == out[-1] else out

    top = -project(0, 84)[1]
    rows, height = [], 0
    for g in topo["objects"]["countries"]["geometries"]:
        iso = ISO.get(g.get("id") or "", "")
        name = NAMES.get(iso) or g["properties"]["name"]
        if name == "Ashmore and Cartier Is.":
            continue                             # shares Australia's number
        if iso == "aq" or not g.get("arcs"):
            continue
        polys = g["arcs"] if g["type"] == "MultiPolygon" else [g["arcs"]]
        flat = []                                # one entry per piece: its outline and holes, full and simplified
        for p in polys:
            for n, r in enumerate(p):
                full, slim = ring_of(r, raw), ring_of(r, thin)
                if len(slim) < 4 <= len(full):
                    slim = simplify(full + full[:1], TOL / 6)[:-1]
                if len(slim) < 3:
                    slim = full
                for piece in cut(slim):
                    flat.append((n, [project(*q) for q in piece]))
        if not flat:
            continue                             # smaller than the map can draw
        big = max((q for n, q in flat if not n), key=lambda q: abs(area(q)))
        parts = []
        for n, ring in flat:
            if ring is not big and abs(area(ring)) < MIN_AREA:
                continue
            pts = [(round(x * 10), round((y + top) * 10)) for x, y in ring]
            pts = [q for j, q in enumerate(pts) if not j or q != pts[j - 1]]
            if len(pts) < 3:
                continue
            height = max(height, max(q[1] for q in pts) / 10)
            d, last = f"M{pts[0][0] / 10:g},{pts[0][1] / 10:g}l", pts[0]
            steps = []
            for q in pts[1:]:
                steps.append(f"{(q[0] - last[0]) / 10:g},{(q[1] - last[1]) / 10:g}")
                last = q
            parts.append(d + " ".join(steps) + "z")
        cx, cy = middle(big)
        xs, ys = [q[0] for q in big], [q[1] for q in big]
        rows.append([iso, name, "".join(parts), round(cx, 1), round(cy + top, 1), round(min(max(xs) - min(xs), max(ys) - min(ys)), 1)])
    rows.sort(key=lambda r: (r[0] or "~", r[1]))
    out = os.path.join(ROOT, "site", "world.json")
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"w": int(W), "h": math.ceil(height), "c": rows}, f, ensure_ascii=False, separators=(",", ":"))
    print(len(rows), "countries,", os.path.getsize(out) // 1024, "KB, height", math.ceil(height))


if __name__ == "__main__":
    main(sys.argv[1])
