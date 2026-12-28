/* The Connections map (#/connections, 28 Dec 2026, user request): everyone who has played BPL Ranked, on a globe you
   can turn. Plain canvas, no libraries. Loaded by app.js only when the page opens (renderConnections).
   Lines = on the same team in a ranked game, thicker = more games together. Bigger = more connections (different
   teammates), a higher rating or more games. Regions = crews (found from who plays with whom), teams or levels;
   the crown is the region's most connected player.
   BPLConnections(root, people, games, {sheet, start, onPick, minMaps}) */
(function () {
  'use strict';
  const TAU = Math.PI * 2, GOLD = Math.PI * (3 - Math.sqrt(5));
  // [hue, saturation] for each level, 1 to 10, and 0 = still in placements
  const LEVELS = [[262, 14], [220, 10], [200, 26], [172, 40], [140, 42], [66, 44], [48, 52], [34, 56], [20, 60], [4, 60], [340, 62]];
  const levelName = (l) => (l ? `Level ${l}` : 'In placements');
  const HUES = [188, 268, 338, 152, 28, 222, 300, 88, 205, 355, 170, 48];
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const normKey = (s) => String(s || '').toLowerCase().replace(/[^a-z0-9]/g, '');      // as in app.js
  const clamp = (x, a, b) => Math.max(a, Math.min(b, x));
  const ease = (t) => (t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);

  // ---------- groups that play together (Louvain: move players between groups while that keeps more games inside)
  function crews(n, edges, res) {
    let com = [...Array(n).keys()], N = n, E = edges;
    for (let lvl = 0; lvl < 8; lvl++) {
      const adj = Array.from({ length: N }, () => new Map()), self = new Array(N).fill(0); let m2 = 0;
      for (const [a, b, w] of E) {
        if (a === b) self[a] += 2 * w; else { adj[a].set(b, (adj[a].get(b) || 0) + w); adj[b].set(a, (adj[b].get(a) || 0) + w); }
        m2 += 2 * w;
      }
      const k = adj.map((m, i) => { let s = self[i]; for (const w of m.values()) s += w; return s; });
      const c = [...Array(N).keys()], tot = k.slice(); let moved = true, any = false;
      for (let it = 0; it < 40 && moved; it++) {
        moved = false;
        for (let i = 0; i < N; i++) {
          const to = new Map(); for (const [j, w] of adj[i]) to.set(c[j], (to.get(c[j]) || 0) + w);
          tot[c[i]] -= k[i];
          let best = c[i], bg = (to.get(c[i]) || 0) - res * tot[c[i]] * k[i] / m2;
          for (const [g, w] of to) { const q = w - res * tot[g] * k[i] / m2; if (q > bg + 1e-9) { bg = q; best = g; } }
          if (best !== c[i]) { moved = any = true; c[i] = best; }
          tot[best] += k[i];
        }
      }
      if (!any) break;
      const id = new Map(); c.forEach((x) => id.has(x) || id.set(x, id.size)); com = com.map((x) => id.get(c[x]));
      const M = new Map();
      for (const [a, b, w] of E) { const x = id.get(c[a]), y = id.get(c[b]), q = Math.min(x, y) * 1e5 + Math.max(x, y); M.set(q, (M.get(q) || 0) + w); }
      E = [...M].map(([q, w]) => [Math.floor(q / 1e5), q % 1e5, w]); N = id.size;
    }
    return com;
  }

  // The crews carry on from game to game: found once in the first games, then after every few more games a player only
  // changes crew if they now play more with another one. From scratch each time, one game could reshuffle the whole globe.
  const FIRST = 600, STEP = 10, RES = 1.6, bondOf = (k) => Math.pow(k - 1, 1.5) + .05;      // together often counts for much more than together once
  function grow(n, log) {
    const adj = Array.from({ length: n }, () => new Map()), k = new Float64Array(n); let m2 = 0, com = null;
    const add = (g) => g.forEach((s) => s.forEach((a) => s.forEach((b) => { if (a !== b) adj[a].set(b, (adj[a].get(b) || 0) + 1); })));
    const B = Array.from({ length: log.length + 2 }, (_, c) => (c ? bondOf(c) : 0));
    const settle = () => {
      const tot = new Map(); m2 = 0;
      for (let i = 0; i < n; i++) { k[i] = 0; for (const c of adj[i].values()) k[i] += B[c]; m2 += k[i]; tot.set(com[i], (tot.get(com[i]) || 0) + k[i]); }
      for (let it = 0, moved = true; moved && it < 30; it++) {
        moved = false;
        for (let i = 0; i < n; i++) {
          if (!k[i]) continue; const to = new Map(), own = com[i]; for (const [j, c] of adj[i]) to.set(com[j], (to.get(com[j]) || 0) + B[c]);
          tot.set(own, tot.get(own) - k[i]); let best = own, bg = (to.get(own) || 0) - RES * tot.get(own) * k[i] / m2;
          for (const [g, w] of to) { const q = w - RES * tot.get(g) * k[i] / m2; if (q > bg + 1e-9) { bg = q; best = g; } }
          if (best !== own) { com[i] = best; moved = true; } tot.set(best, tot.get(best) + k[i]);
        }
      }
    };
    log.forEach((g, q) => {
      add(g); const at = q + 1;
      if (at === Math.min(FIRST, log.length)) { const E = []; adj.forEach((m, a) => m.forEach((c, b) => { if (a < b) E.push([a, b, bondOf(c)]); })); com = crews(n, E, RES); adj.forEach((m, i) => { if (!m.size) com[i] = n + i; }); }
      else if (at > FIRST && (at % STEP === 0 || at === log.length)) settle();
    });
    return com;
  }

  // ---------- vectors on the sphere, in flat arrays
  const norm = (A, o) => { const l = Math.hypot(A[o], A[o + 1], A[o + 2]) || 1; A[o] /= l; A[o + 1] /= l; A[o + 2] /= l; };
  function basis(x, y, z) {               // two directions along the surface at a point
    const ax = Math.abs(y) < .9 ? 0 : 1, ay = ax ? 0 : 1;
    let ux = ay * z, uy = -ax * z, uz = ax * y - ay * x; const l = Math.hypot(ux, uy, uz); ux /= l; uy /= l; uz /= l;
    return [ux, uy, uz, y * uz - z * uy, z * ux - x * uz, x * uy - y * ux];
  }
  const spin = (key, salt) => { let h = 2166136261 ^ salt; for (const c of String(key)) h = Math.imul(h ^ c.codePointAt(0), 16777619); h = Math.imul(h ^ h >>> 15, 2246822507); return ((h ^ h >>> 13) >>> 0) / 4294967296; };      // the same number for the same name, every time

  // Where everyone goes. size: each player's circle (radians); want: the room each one asks for.
  function place(n, groups, want, links, bands) {
    const P = new Float64Array(n * 3), of = new Int32Array(n); groups.forEach((g, k) => g.m.forEach((i) => { of[i] = k; }));
    if (bands) {                           // ranks: from the best at the top down to the bottom
      const order = groups.flatMap((g) => g.m.slice().sort(bands)); let sum = 0, tot = 0; for (const i of order) tot += want[i] * want[i];
      order.forEach((i, q) => { const a = want[i] * want[i]; const y = 1 - 2 * (sum + a / 2) / tot; sum += a; const r = Math.sqrt(Math.max(0, 1 - y * y)); P[i * 3] = Math.cos(q * GOLD) * r; P[i * 3 + 1] = y; P[i * 3 + 2] = Math.sin(q * GOLD) * r; });
    } else {
      const G = groups.length, C = new Float64Array(G * 3), rad = groups.map((g) => Math.acos(clamp(1 - g.m.reduce((s, i) => s + want[i] * want[i], 0) / 2 / .93, -1, 1)));
      // each region starts from a spot of its own, so a new game doesn't send it to another side of the globe
      groups.forEach((g, k) => { const y = 1 - 2 * spin(g.k, 1), r = Math.sqrt(1 - y * y), a = spin(g.k, 2) * TAU; C.set([Math.cos(a) * r, y, Math.sin(a) * r], k * 3); });
      const pull = new Map(); let big = 0;
      for (const [a, b, w] of links) { const x = of[a], y = of[b]; if (x === y) continue; const q = Math.min(x, y) * G + Math.max(x, y); const v = (pull.get(q) || 0) + w; pull.set(q, v); big = Math.max(big, v); }
      for (let it = 0; it < 500; it++) {
        const cool = 1 - it / 500;
        for (let a = 0; a < G; a++) for (let b = a + 1; b < G; b++) {
          const d = clamp(C[a * 3] * C[b * 3] + C[a * 3 + 1] * C[b * 3 + 1] + C[a * 3 + 2] * C[b * 3 + 2], -1, 1), ang = Math.acos(d), need = rad[a] + rad[b];
          let f = ang < need ? (ang - need) * .32 : (pull.get(a * G + b) || 0) / big * .05 * cool * (ang - need);
          if (!f) continue;
          for (let k = 0; k < 3; k++) { const t = (C[b * 3 + k] - C[a * 3 + k]) / (ang || 1e-3) * f; C[a * 3 + k] += t; C[b * 3 + k] -= t; }
          norm(C, a * 3); norm(C, b * 3);
        }
      }
      groups.forEach((g, k) => {
        const x = C[k * 3], y = C[k * 3 + 1], z = C[k * 3 + 2], B = basis(x, y, z); let sum = 0;
        g.m.forEach((i, q) => {
          const a = want[i] * want[i], r = Math.acos(clamp(1 - (sum + a * (q ? .5 : 0)) / 2 / .93, -1, 1)); sum += a;
          const t = spin(i, 3) * TAU, s = Math.sin(r), c = Math.cos(r), u = Math.cos(t) * s, v = Math.sin(t) * s;
          P[i * 3] = x * c + B[0] * u + B[3] * v; P[i * 3 + 1] = y * c + B[1] * u + B[4] * v; P[i * 3 + 2] = z * c + B[2] * u + B[5] * v;
        });
      });
      // push apart whoever sits too close, and keep each group together
      for (let it = 0; it < 130; it++) {
        const hold = .02 + .05 * (1 - it / 130);
        for (let i = 0; i < n; i++) { const c = of[i] * 3; for (let k = 0; k < 3; k++) P[i * 3 + k] += (C[c + k] - P[i * 3 + k]) * hold; norm(P, i * 3); }
        spread(P, n, want, .5);
      }
    }
    for (let it = 0; it < 14; it++) spread(P, n, want, .3);
    return P;
  }
  function spread(P, n, want, push) {
    for (let i = 0; i < n; i++) {
      const a = i * 3;
      for (let j = i + 1; j < n; j++) {
        const b = j * 3, dx = P[b] - P[a], dy = P[b + 1] - P[a + 1], dz = P[b + 2] - P[a + 2], need = (want[i] + want[j]) * .97, q = dx * dx + dy * dy + dz * dz;
        if (q >= need * need) continue;
        const d = Math.sqrt(q) || 1e-4, f = (need - d) / d * push * .5, wi = want[j] / (want[i] + want[j]) * 2, wj = 2 - wi;
        P[a] -= dx * f * wi; P[a + 1] -= dy * f * wi; P[a + 2] -= dz * f * wi; P[b] += dx * f * wj; P[b + 1] += dy * f * wj; P[b + 2] += dz * f * wj;
        norm(P, a); norm(P, b);
      }
    }
  }

  // Everyone's own patch of the surface: all points nearer to them than to anyone else (bigger players reach further).
  // Coastlines wobble by where they are, so two neighbours always share exactly the same border.
  function wobble(x, y, z) {
    const a = .0125, b = .006;
    let X = x + a * Math.sin(11 * y + 5 * Math.sin(6 * z)) + b * Math.sin(31 * z + 7 * x), Y = y + a * Math.sin(12 * z + 5 * Math.sin(7 * x)) + b * Math.sin(29 * x + 9 * y), Z = z + a * Math.sin(13 * x + 5 * Math.sin(5 * y)) + b * Math.sin(33 * y + 8 * z);
    const l = Math.hypot(X, Y, Z); return [X / l, Y / l, Z / l];
  }
  function patches(P, n, want) {
    const verts = [], cells = [], w = Array.from(want, (r) => 1 / Math.cos(r * .92));
    for (let i = 0; i < n; i++) {
      const x = P[i * 3], y = P[i * 3 + 1], z = P[i * 3 + 2], B = basis(x, y, z), near = [];
      for (let j = 0; j < n; j++) if (j !== i) { const d = x * P[j * 3] + y * P[j * 3 + 1] + z * P[j * 3 + 2]; if (d > .72) near.push([d, j]); }
      near.sort((a, b) => b[0] - a[0]);
      let poly = [[-.7, -.7, -1], [.7, -.7, -1], [.7, .7, -1], [-.7, .7, -1]];      // [s, t, who is across the edge that starts here]
      for (const [d, j] of near) {
        let far = 0; for (const v of poly) far = Math.max(far, v[0] * v[0] + v[1] * v[1]);
        if (Math.acos(d) > 2.1 * Math.atan(Math.sqrt(far)) + .05) break;
        const nx = x * w[i] - P[j * 3] * w[j], ny = y * w[i] - P[j * 3 + 1] * w[j], nz = z * w[i] - P[j * 3 + 2] * w[j];
        const c0 = nx * x + ny * y + nz * z, cs = nx * B[0] + ny * B[1] + nz * B[2], ct = nx * B[3] + ny * B[4] + nz * B[5], out = [];
        for (let k = 0; k < poly.length; k++) {
          const p = poly[k], q = poly[(k + 1) % poly.length], fp = c0 + cs * p[0] + ct * p[1], fq = c0 + cs * q[0] + ct * q[1];
          if (fp >= 0) out.push(p);
          if ((fp >= 0) !== (fq >= 0)) { const t = fp / (fp - fq); out.push([p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t, fp >= 0 ? j : p[2]]); }
        }
        poly = out; if (poly.length < 3) break;
      }
      const cell = { from: verts.length / 3, n: 0, edges: [] };
      const at = (s, t) => { const X = x + B[0] * s + B[3] * t, Y = y + B[1] * s + B[4] * t, Z = z + B[2] * s + B[5] * t, l = Math.hypot(X, Y, Z); return [X / l, Y / l, Z / l]; };
      poly.forEach((p, k) => {
        const q = poly[(k + 1) % poly.length], a = at(p[0], p[1]), b = at(q[0], q[1]), steps = Math.max(1, Math.round(Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]) / .026));
        cell.edges.push([cell.n, steps, p[2]]);
        for (let s = 0; s < steps; s++) { const t = s / steps, X = a[0] + (b[0] - a[0]) * t, Y = a[1] + (b[1] - a[1]) * t, Z = a[2] + (b[2] - a[2]) * t, l = Math.hypot(X, Y, Z); verts.push(...wobble(X / l, Y / l, Z / l)); cell.n++; }
      });
      cells.push(cell);
    }
    return { verts: new Float32Array(verts), cells };
  }

  function gather(people, games) {
    const by = new Map(), seen = new Map(), log = [], pairs = new Map();
    people.forEach((p) => by.set(normKey(p.n), p));      // the games already carry everyone's name of today; an old name can be someone else's now
    // in the order they were played, and players in the order they first played: the crews build on that
    games.slice().sort((a, b) => a.id - b.id).forEach((g) => {
      log.push([true, false].map((won) => {
        const side = [];
        g.players.forEach((x) => { if (!!x.won !== won) return; const p = by.get(normKey(x.name)); if (!p) return; if (!seen.has(p)) seen.set(p, seen.size); side.push(seen.get(p)); });
        side.forEach((a, i) => side.slice(i + 1).forEach((b) => { const q = Math.min(a, b) * 1e5 + Math.max(a, b), e = pairs.get(q) || [0, 0]; e[0]++; e[1] += won ? 1 : 0; pairs.set(q, e); }));
        return side;
      }));
    });
    return { players: [...seen.keys()].map((p) => ({ ...p })), pairs: [...pairs].map(([q, e]) => [Math.floor(q / 1e5), q % 1e5, e[0], e[1]]), log, games: games.length };
  }

  window.BPLConnections = function (root, people, games, opt) {
    const D = gather(people, games), ps = D.players, n = ps.length, sheet = opt.sheet || { cell: 96, cols: 1, at: {} }, C = sheet.cell, calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
    ps.forEach((p, i) => { p.i = i; p.g = p.w + p.l; p.links = []; const m = /players\/(\w+)\.webp\?v=(\w+)/.exec(p.f || ''), c = m && sheet.at[m[1]]; p.at = c && c[1] === m[2] ? c[0] : -1; });
    D.pairs.forEach(([a, b, k, w]) => { ps[a].links.push([b, k, w]); ps[b].links.push([a, k, w]); });
    ps.forEach((p) => p.links.sort((a, b) => b[1] - a[1] || ps[b[0]].p - ps[a[0]].p));
    const linked = ps.slice().sort((a, b) => b.links.length - a.links.length || b.g - a.g);
    linked.forEach((p, k) => { p.place = k && linked[k - 1].links.length === p.links.length ? linked[k - 1].place : k + 1; });
    const best = (a, b) => ps[b].p - ps[a].p || ps[b].g - ps[a].g;
    const most = (a, b) => ps[b].links.length - ps[a].links.length || ps[b].g - ps[a].g || ps[b].p - ps[a].p;      // who leads a region: the most connections
    const bond = D.pairs.map(([a, b, k]) => [a, b, Math.pow(k - 1, 1.5) + .05]);
    const crewOf = grow(n, D.log), steady = (a, b) => spin(a.k, 4) - spin(b.k, 4);

    // ---------- the three ways to group
    const collect = (key, name, tone) => {
      const M = new Map(); ps.forEach((p) => { const k = key(p); if (!M.has(k)) M.set(k, []); M.get(k).push(p.i); });
      return [...M].map(([k, m]) => { m.sort(most); return { k, m, name: name(k, m), tone: tone ? tone(k, m) : null }; });
    };
    const hue = (hex) => { const m = /^#?(..)(..)(..)/.exec(hex || ''); if (!m) return null; const [r, g, b] = m.slice(1).map((x) => parseInt(x, 16) / 255), M = Math.max(r, g, b), d = M - Math.min(r, g, b); if (d < .06) return { h: 220, s: 8 }; const h = M === r ? (g - b) / d % 6 : M === g ? (b - r) / d + 2 : (r - g) / d + 4; return { h: (h * 60 + 360) % 360, s: clamp(d / M * 75, 25, 62) }; };
    const GROUPS = {
      crews: () => collect((p) => crewOf[p.i], (k, m) => `${ps[m[0]].n}'s crew`).sort(steady),
      teams: () => collect((p) => p.t || 'No team', (k) => k, (k, m) => hue(ps[m[0]].c)).sort(steady),
      rank: () => collect((p) => p.level, levelName, (k) => ({ h: LEVELS[k][0], s: LEVELS[k][1] })).sort((a, b) => b.k - a.k),
    };
    const lo = ps.map((p) => p.p).filter(Boolean).sort((a, b) => a - b)[Math.floor(n * .05)] || 0, hi = Math.max(...ps.map((p) => p.p)), gmax = Math.max(...ps.map((p) => p.g));
    const SIZE = { rating: (p) => clamp((p.p - lo) / (hi - lo), 0, 1) ** 1.9, games: (p) => (p.g / gmax) ** 1.25, links: (p) => (p.links.length / linked[0].links.length) ** 1.6 };
    const cache = {};
    function layout(by, size) {
      const key = by + size; if (cache[key]) return cache[key];
      const rad = Float64Array.from(ps, (p) => .019 + .07 * SIZE[size](p)), want = rad.map((r) => r * 1.12 + .027);
      let s = 0; for (const x of want) s += x * x; const k = Math.sqrt(4 * .86 / s); for (let i = 0; i < n; i++) want[i] *= k;
      const groups = GROUPS[by](), P = place(n, groups, want, bond, by === 'rank' && best), V = patches(P, n, want), of = new Int32Array(n);
      groups.forEach((g, q) => g.m.forEach((i) => { of[i] = q; }));
      // colours: neighbours never share one (teams and ranks bring their own)
      const next = groups.map(() => new Set()); V.cells.forEach((c, i) => c.edges.forEach((e) => { if (e[2] >= 0 && of[e[2]] !== of[i]) next[of[i]].add(of[e[2]]); }));
      groups.map((g, q) => [g, q]).sort((a, b) => b[0].m.length - a[0].m.length).forEach(([g, q]) => { if (g.tone) return; const used = new Set([...next[q]].map((x) => groups[x].tone?.h)), from = Math.floor(spin(g.k, 5) * HUES.length), own = HUES.map((_, t) => HUES[(t + from) % HUES.length]); g.tone = { h: own.find((x) => !used.has(x)) ?? own[0], s: 42 }; });
      groups.forEach((g) => {
        const { h, s: sat } = g.tone; g.fill = `hsl(${h} ${sat}% 21%)`; g.line = `hsl(${h} ${Math.min(80, sat + 22)}% 66%)`; g.ink = `hsl(${h} ${Math.min(90, sat + 34)}% 76%)`;
        const c = [0, 0, 0]; g.m.forEach((i) => { const w = want[i] ** 2; for (let t = 0; t < 3; t++) c[t] += P[i * 3 + t] * w; }); g.y = g.m.reduce((t, i) => t + P[i * 3 + 1] * want[i] ** 2, 0) / g.m.reduce((t, i) => t + want[i] ** 2, 0); norm(c, 0); g.c = c; });
      return cache[key] = { P, rad, want, groups, of, ...V, Q: new Float32Array(V.verts.length) };
    }

    // ---------- the page
    root.classList.add('cn'); root.innerHTML = `<canvas aria-label="A globe of everyone who plays BPL Ranked. Drag to turn it, click a player to see who they play with."></canvas>
      <div class="cn-top"><h2>Connections map</h2><span class="cn-sub"></span><div class="cn-find"><input type="search" placeholder="Find a player" aria-label="Find a player" autocomplete="off"><div class="cn-hits" hidden></div></div><button class="cn-most" data-most>Most connected</button></div>
      <div class="cn-ctl"><button data-z="1.35" aria-label="Zoom in">+</button><button data-z=".74" aria-label="Zoom out">−</button><button data-spin aria-label="Turn by itself" title="Turn by itself">⟳</button></div>
      <div class="cn-opt"><div class="cn-seg" data-opt="by"><span>Regions</span><button data-v="crews">Crews</button><button data-v="teams">Teams</button><button data-v="rank">Levels</button></div>
        <div class="cn-seg" data-opt="size"><span>Size</span><button data-v="links">Connections</button><button data-v="rating">Rating</button><button data-v="games">Games</button></div></div>
      <aside class="cn-card" hidden></aside>`;
    const cv = root.querySelector('canvas'), g = cv.getContext('2d'), card = root.querySelector('.cn-card'), sub = root.querySelector('.cn-sub'), $ = (s) => root.querySelector(s);
    const st = { by: 'crews', size: 'links', sel: -1, grp: -1, list: false, hover: -1, zoom: 1, spin: !calm, R: [1, 0, 0, 0, 1, 0, 0, 0, 1], vx: 0, vy: 0, fly: null, morph: null, dirty: true, alive: true };
    let L = layout(st.by, st.size), W = 0, H = 0, dpr = 1, cx = 0, cy = 0, R0 = 1, sky = null, S = new Float32Array(n * 4), spots = [], boxes = [], faces = null;

    // turning: R is a 3x3 matrix (rows), applied to every point
    const mul = (A, B) => { const o = []; for (let r = 0; r < 3; r++) for (let c = 0; c < 3; c++) o.push(A[r * 3] * B[c] + A[r * 3 + 1] * B[3 + c] + A[r * 3 + 2] * B[6 + c]); return o; };
    const turn = (ax, ay, a) => { const c = Math.cos(a), s = Math.sin(a), t = 1 - c; return [c + ax * ax * t, ax * ay * t, ay * s, ax * ay * t, c + ay * ay * t, -ax * s, -ay * s, ax * s, c]; };
    const drag = (dx, dy) => { const a = Math.hypot(dx, dy); if (a > 1e-6) { st.R = mul(turn(dy / a, dx / a, a), st.R); fix(); } };
    const fix = () => { const m = st.R; norm(m, 0); const d = m[0] * m[3] + m[1] * m[4] + m[2] * m[5]; for (let k = 0; k < 3; k++) m[3 + k] -= d * m[k]; norm(m, 3); m[6] = m[1] * m[5] - m[2] * m[4]; m[7] = m[2] * m[3] - m[0] * m[5]; m[8] = m[0] * m[4] - m[1] * m[3]; };
    const rot = (v, o = 0) => { const m = st.R; return [m[0] * v[o] + m[1] * v[o + 1] + m[2] * v[o + 2], m[3] * v[o] + m[4] * v[o + 1] + m[5] * v[o + 2], m[6] * v[o] + m[7] * v[o + 1] + m[8] * v[o + 2]]; };
    function flyTo(v, zoom) {              // turn the globe so this point faces you
      const p = rot(v), a = Math.acos(clamp(p[2], -1, 1)), l = Math.hypot(p[0], p[1]) || 1;
      st.fly = { ax: p[1] / l, ay: -p[0] / l, a, z0: st.zoom, z1: zoom || st.zoom, t0: performance.now(), ms: calm ? 1 : 500 + a * 350, done: 0 }; st.vx = st.vy = 0; wake();
    }

    function resize() {
      const b = root.getBoundingClientRect(); if (!b.width) return; dpr = Math.min(2, window.devicePixelRatio || 1); W = b.width; H = b.height; cv.width = W * dpr; cv.height = H * dpr;
      const wide = W > 900; const side = W > 760 && !card.hidden ? 330 : 0; cx = (W - side) / 2; cy = H / 2 + (wide ? 6 : 10); R0 = Math.min((W - side) * (wide && !side ? .4 : .47), H * .43);
      if (W <= 760 && !card.hidden) { const room = H - 24 - card.offsetHeight - 58; cy = 58 + room / 2; R0 = Math.min(R0, room / 2); }      // phones: the globe moves up above the card
      sky = document.createElement('canvas'); sky.width = cv.width; sky.height = cv.height; const s = sky.getContext('2d'); s.scale(dpr, dpr);
      s.fillStyle = '#070a14'; s.fillRect(0, 0, W, H); let q = 7; const rnd = () => (q = q * 16807 % 2147483647) / 2147483647;
      for (let i = 0; i < W * H / 3600; i++) { s.globalAlpha = .12 + rnd() * .5; s.fillStyle = rnd() < .12 ? '#ff9a7a' : rnd() < .3 ? '#8fb6ff' : '#dfe6f5'; const r = rnd() < .06 ? 1.5 : .7; s.fillRect(rnd() * W, rnd() * H, r, r); }
      s.globalAlpha = 1; wake();
    }

    // ---------- drawing
    const front = (z) => clamp((z - .02) / .3, 0, 1);
    function regions(l, alpha) {
      const { verts, cells, Q, of, groups } = l, m = st.R, R = R0 * st.zoom, on = new Array(groups.length); let k = 0;
      for (; k < verts.length; k += 3) { const x = verts[k], y = verts[k + 1], z = verts[k + 2]; let X = m[0] * x + m[1] * y + m[2] * z, Y = m[3] * x + m[4] * y + m[5] * z; const Z = m[6] * x + m[7] * y + m[8] * z;
        if (Z < 0) { const h = Math.hypot(X, Y) || 1; X /= h; Y /= h; } Q[k] = cx + X * R; Q[k + 1] = cy - Y * R; Q[k + 2] = Z; }
      const paths = groups.map(() => null), edge = groups.map(() => null); const inner = new Path2D();
      cells.forEach((c, i) => {
        const p = l.P, z = m[6] * p[i * 3] + m[7] * p[i * 3 + 1] + m[8] * p[i * 3 + 2]; if (z < -.24 || !c.n) return;
        const q = of[i], F = paths[q] || (paths[q] = new Path2D()), E = edge[q] || (edge[q] = new Path2D()); let o = c.from * 3; F.moveTo(Q[o], Q[o + 1]); for (let t = 1; t < c.n; t++) F.lineTo(Q[o + t * 3], Q[o + t * 3 + 1]); F.closePath();
        for (const [a, steps, j] of c.edges) { const mine = j >= 0 && of[j] === q; if (mine && j < i) continue; const T = mine ? inner : E; let open = false;
          for (let t = 0; t <= steps; t++) { const v = (c.from + (a + t) % c.n) * 3; if (Q[v + 2] < 0) { open = false; continue; } if (open) T.lineTo(Q[v], Q[v + 1]); else { T.moveTo(Q[v], Q[v + 1]); open = true; } } }
      });
      const pick = st.sel >= 0 ? of[st.sel] : st.grp;
      paths.forEach((F, q) => { if (!F) return; g.globalAlpha = alpha * (pick < 0 || q === pick ? .95 : .62); g.fillStyle = groups[q].fill; g.fill(F); g.strokeStyle = groups[q].fill; g.lineWidth = 1; g.stroke(F); });
      g.globalAlpha = alpha * .1; g.strokeStyle = '#cfe0ff'; g.lineWidth = .7; g.stroke(inner);
      edge.forEach((E, q) => { if (!E) return; g.globalAlpha = alpha * (pick < 0 ? .62 : q === pick ? 1 : .3); g.strokeStyle = groups[q].line; g.lineWidth = q === pick ? 2.2 : 1.1; g.stroke(E); });
      g.globalAlpha = 1;
    }
    const pos = (i) => [S[i * 4], S[i * 4 + 1], S[i * 4 + 2]];
    function arc(a, b, color, width, alpha) {          // a line that rises off the ground between two people
      const A = pos(a), B = pos(b), d = clamp(A[0] * B[0] + A[1] * B[1] + A[2] * B[2], -1, 1), an = Math.acos(d); if (an < .02 || (A[2] < -.25 && B[2] < -.25)) return;
      const s = Math.sin(an) || 1e-3, up = .05 + .2 * (an / Math.PI), steps = Math.max(8, Math.ceil(an * 18)), R = R0 * st.zoom; let open = false; g.beginPath();
      for (let k = 0; k <= steps; k++) { const t = k / steps, u = an > 3.1 ? 1 - t : Math.sin((1 - t) * an) / s, v = an > 3.1 ? t : Math.sin(t * an) / s, h = 1 + up * Math.sin(Math.PI * t), x = (A[0] * u + B[0] * v) * h, y = (A[1] * u + B[1] * v) * h, z = (A[2] * u + B[2] * v) * h;
        if (z < 0 && x * x + y * y < 1) { open = false; continue; } if (open) g.lineTo(cx + x * R, cy - y * R); else { g.moveTo(cx + x * R, cy - y * R); open = true; } }
      g.strokeStyle = color; g.globalAlpha = alpha * .22; g.lineWidth = width * 3.2; g.stroke(); g.globalAlpha = alpha; g.lineWidth = width; g.stroke();
    }
    function crown(x, y, s, color) { g.fillStyle = color; g.strokeStyle = 'rgba(5,8,16,.85)'; g.lineWidth = Math.max(1, s * .1); g.beginPath(); g.moveTo(x - s, y); g.lineTo(x - s * 1.12, y - s * .95); g.lineTo(x - s * .45, y - s * .42); g.lineTo(x, y - s * 1.25); g.lineTo(x + s * .45, y - s * .42); g.lineTo(x + s * 1.12, y - s * .95); g.lineTo(x + s, y); g.closePath(); g.stroke(); g.fill(); }
    function pill(x, y, parts, line, alpha, big) {
      g.font = `600 ${big ? 13 : 12}px 'Chakra Petch', 'Segoe UI', sans-serif`; const pad = 8, ws = parts.map((p) => g.measureText(p[0]).width), w = ws.reduce((a, b) => a + b, 0) + pad * 2 + (parts.length - 1) * 12, h = big ? 24 : 21, X = Math.round(x - w / 2), Y = Math.round(y - h / 2);
      if (X < 4 || X + w > W - 4 || Y < 4 || Y + h > H - 4) return null; for (const b of boxes) if (X < b[2] + 4 && X + w > b[0] - 4 && Y < b[3] + 3 && Y + h > b[1] - 3) return null;
      boxes.push([X, Y, X + w, Y + h]); g.globalAlpha = alpha; g.beginPath(); g.roundRect(X, Y, w, h, 6); g.fillStyle = 'rgba(9,13,24,.9)'; g.fill(); g.strokeStyle = line; g.lineWidth = 1; g.stroke(); g.textBaseline = 'middle'; g.textAlign = 'left'; let q = X + pad;
      parts.forEach((p, k) => { if (k) { g.fillStyle = 'rgba(255,255,255,.22)'; g.fillRect(q + 5.5, Y + 6, 1, h - 12); q += 12; } g.fillStyle = p[1]; g.fillText(p[0], q, Y + h / 2 + 1); q += ws[k]; }); g.globalAlpha = 1; return [X, Y, X + w, Y + h];
    }
    function spot(q) {
      const R = R0 * st.zoom; if (st.by === 'rank') { const a = rot([0, 1, 0]), y = clamp(q.y, -.97, .97), h = Math.sqrt(1 - y * y), l = Math.hypot(a[0], a[1]) || 1; return [a[0] * y - a[2] * a[0] / l * h, a[1] * y - a[2] * a[1] / l * h, a[2] * y + l * h, 0]; }
      const i = q.m[0], z = S[i * 4 + 2]; return [S[i * 4], S[i * 4 + 1], z, S[i * 4 + 3] * R * (.42 + .58 * Math.sqrt(Math.max(0, z))) + 15];
    }
    function draw(now) {
      const R = R0 * st.zoom, m = st.R; g.setTransform(1, 0, 0, 1, 0, 0); g.drawImage(sky, 0, 0); g.setTransform(dpr, 0, 0, dpr, 0, 0);
      // the glow around it, the sea, two orbits
      let G = g.createRadialGradient(cx, cy, R * .96, cx, cy, R * 1.42); G.addColorStop(0, 'rgba(86,126,255,.5)'); G.addColorStop(.16, 'rgba(64,92,220,.2)'); G.addColorStop(1, 'rgba(40,40,120,0)'); g.fillStyle = G; g.beginPath(); g.arc(cx, cy, R * 1.42, 0, TAU); g.fill();
      const orbit = (tilt, rx, ry, sp, col) => { const a = now / sp; g.save(); g.translate(cx, cy); g.rotate(tilt); g.strokeStyle = 'rgba(150,180,255,.2)'; g.lineWidth = 1; g.beginPath(); g.ellipse(0, 0, R * rx, R * ry, 0, 0, TAU); g.stroke(); g.fillStyle = col; g.beginPath(); g.arc(Math.cos(a) * R * rx, Math.sin(a) * R * ry, 3, 0, TAU); g.fill(); g.restore(); };
      orbit(-.42, 1.33, .62, 26000, '#ff7a5a'); orbit(.5, 1.24, .86, 34000, '#7fb2ff');
      g.fillStyle = '#0b1122'; g.beginPath(); g.arc(cx, cy, R, 0, TAU); g.fill();
      // everyone's place right now (between two layouts while the regions change)
      const mo = st.morph, mt = mo ? ease(clamp((now - mo.t0) / mo.ms, 0, 1)) : 1;
      for (let i = 0; i < n; i++) { let x = L.P[i * 3], y = L.P[i * 3 + 1], z = L.P[i * 3 + 2], r = L.rad[i];
        if (mo) { const o = mo.from; x = o.P[i * 3] * (1 - mt) + x * mt; y = o.P[i * 3 + 1] * (1 - mt) + y * mt; z = o.P[i * 3 + 2] * (1 - mt) + z * mt; const l = Math.hypot(x, y, z) || 1; x /= l; y /= l; z /= l; r = o.rad[i] * (1 - mt) + r * mt; }
        S[i * 4] = m[0] * x + m[1] * y + m[2] * z; S[i * 4 + 1] = m[3] * x + m[4] * y + m[5] * z; S[i * 4 + 2] = m[6] * x + m[7] * y + m[8] * z; S[i * 4 + 3] = r; }
      if (mo) { if (mt < .5) regions(mo.from, 1 - mt * 2); else regions(L, mt * 2 - 1); if (mt >= 1) { st.morph = null; } } else regions(L, 1);
      // shading: the edge falls away into the dark, light from the top left
      G = g.createRadialGradient(cx - R * .3, cy - R * .36, R * .1, cx, cy, R); G.addColorStop(0, 'rgba(150,185,255,.13)'); G.addColorStop(.55, 'rgba(20,30,70,0)'); G.addColorStop(.86, 'rgba(8,14,44,.42)'); G.addColorStop(1, 'rgba(36,70,190,.62)'); g.fillStyle = G; g.beginPath(); g.arc(cx, cy, R, 0, TAU); g.fill();
      g.strokeStyle = 'rgba(130,175,255,.75)'; g.lineWidth = 1.4; g.beginPath(); g.arc(cx, cy, R, 0, TAU); g.stroke();

      const sel = st.sel, near = sel >= 0 ? new Map(ps[sel].links.map((l) => [l[0], l])) : null, grp = sel < 0 ? st.grp : -1;
      g.lineCap = 'round'; g.globalCompositeOperation = 'lighter';
      if (sel < 0) { for (const [a, b, k] of D.pairs) if (k >= 4 && (grp < 0 || (L.of[a] === grp && L.of[b] === grp))) arc(a, b, grp >= 0 ? L.groups[grp].line : '#8fb4ff', .5 + k * .11, (grp >= 0 ? .75 : .34) * Math.min(front(S[a * 4 + 2]), front(S[b * 4 + 2]))); }
      g.globalCompositeOperation = 'source-over';

      // faces, the far ones first
      const order = []; for (let i = 0; i < n; i++) if (S[i * 4 + 2] > .015) order.push(i); order.sort((a, b) => S[a * 4 + 2] - S[b * 4 + 2]); spots = [];
      const face = (i, lift) => { const z = S[i * 4 + 2], r = S[i * 4 + 3] * R * (.42 + .58 * Math.sqrt(z)), x = cx + S[i * 4] * R, y = cy - S[i * 4 + 1] * R, p = ps[i], gr = L.groups[L.of[i]], top = gr.m[0] === i && gr.m.length > 1;
        const dim = sel >= 0 ? (i === sel || near.has(i) ? 1 : .2) : grp >= 0 && L.of[i] !== grp ? .28 : 1; spots.push([x, y, r, i]); g.globalAlpha = (.3 + .7 * front(z)) * dim;
        if (r < 2.4) { g.fillStyle = gr.line; g.beginPath(); g.arc(x, y, Math.max(1.2, r), 0, TAU); g.fill(); return; }
        if (i === sel || i === st.hover) { const q = g.createRadialGradient(x, y, r, x, y, r * 2.3); q.addColorStop(0, i === sel ? 'rgba(255,106,61,.75)' : 'rgba(190,210,255,.5)'); q.addColorStop(1, 'rgba(255,61,100,0)'); g.fillStyle = q; g.beginPath(); g.arc(x, y, r * 2.3, 0, TAU); g.fill(); }
        if (faces && p.at >= 0) g.drawImage(faces, p.at % sheet.cols * C, Math.floor(p.at / sheet.cols) * C, C, C, x - r, y - r, r * 2, r * 2);
        else if (p.own) g.drawImage(p.own, x - r, y - r, r * 2, r * 2);
        else { g.fillStyle = '#1b2540'; g.beginPath(); g.arc(x, y, r, 0, TAU); g.fill(); if (r > 6) { g.fillStyle = '#dbe4f7'; g.font = `700 ${r}px 'Chakra Petch', sans-serif`; g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillText(p.n[0].toUpperCase(), x, y + r * .06); } }
        g.strokeStyle = i === sel ? '#ff6a3d' : top ? '#ffcf4a' : p.h ? '#ff5a4e' : gr.line; g.lineWidth = clamp(r * .1, 1, 3); g.beginPath(); g.arc(x, y, r, 0, TAU); g.stroke();
        if (top && r > 5) crown(x, y - r * 1.12, clamp(r * .42, 4, 13), '#ffcf4a'); };
      const above = []; for (const i of order) { if (sel >= 0 && (i === sel || near.has(i))) above.push(i); else face(i); }
      if (sel >= 0) { g.globalCompositeOperation = 'lighter'; for (const [j, k] of [...ps[sel].links].reverse()) { const far = S[j * 4 + 2] < 0; if (k > 1 || !far) arc(sel, j, k >= 8 ? '#ff6a3d' : k >= 2 ? '#ffb27a' : '#86a9e8', .6 + Math.min(k, 14) * .27, (k >= 3 ? .95 : k === 2 ? .7 : .2) * (far ? .45 : 1)); } g.globalCompositeOperation = 'source-over'; above.forEach(face); }
      g.globalAlpha = 1; boxes = []; const labels = [];

      // names: who is picked, their closest, the big ones when zoomed in; then the regions
      const tag = (i, big, num) => { const s = S[i * 4 + 2]; if (s < .1) return; const r = S[i * 4 + 3] * R * (.42 + .58 * Math.sqrt(s)), x = cx + S[i * 4] * R, y = cy - S[i * 4 + 1] * R, k = near && near.get(i); const b = pill(x, y + r + 15, k ? [[ps[i].n, '#eef3ff'], [`${k[1]}×`, '#ffb27a']] : num ? [[ps[i].n, '#fff'], [String(num), '#ffb27a']] : [[ps[i].n, '#fff']], i === sel ? '#ff6a3d' : 'rgba(255,255,255,.22)', front(s), big); if (b) labels.push([...b, -1 - i]); };
      if (sel >= 0) { tag(sel, true); ps[sel].links.filter((l) => l[1] >= 2).slice(0, 14).forEach((l) => tag(l[0])); }
      if (st.hover >= 0 && st.hover !== sel) tag(st.hover, true);
      if (sel < 0 && grp < 0 && st.list) { if (!mo || mt > .8) linked.filter((p) => S[p.i * 4 + 2] > .3).slice(0, 14).forEach((p) => tag(p.i, true, p.links.length)); }
      else if (sel < 0 && (!mo || mt > .8)) {
        L.groups.map((q, k) => [spot(q), q, k]).filter((e) => e[0][2] > .3 && e[1].m.length > 1 && (grp < 0 || e[2] === grp)).sort((a, b) => b[1].m.length * b[0][2] - a[1].m.length * a[0][2]).slice(0, st.by === 'teams' ? 16 : 14).forEach(([p, q, k]) => { const b = pill(cx + p[0] * R, cy - p[1] * R + p[3], [[q.name, q.ink], [String(q.m.length), '#fff']], q.line, clamp((p[2] - .3) / .2, 0, 1), true); if (b) labels.push([...b, k]); });
        if (st.zoom > 1.5) order.slice().reverse().filter((i) => S[i * 4 + 3] * R > 19).slice(0, 40).forEach((i) => tag(i));
      }
      st.labels = labels;
    }

    // ---------- the loop: only draws while something moves
    let raf = 0, last = 0;
    function wake() { st.dirty = true; if (!raf && st.alive) raf = requestAnimationFrame(tick); }
    function tick(now) {
      raf = 0; if (!st.alive || !cv.isConnected) return; const dt = Math.min(50, now - last || 16); last = now;
      if (st.fly) { const f = st.fly, t = ease(clamp((now - f.t0) / f.ms, 0, 1)); st.R = mul(turn(f.ax, f.ay, (t - f.done) * f.a), st.R); fix(); f.done = t; st.zoom = f.z0 + (f.z1 - f.z0) * t; if (t >= 1) st.fly = null; }
      else if (!st.held) { if (Math.abs(st.vx) + Math.abs(st.vy) > 1e-4) { drag(st.vx, st.vy); const k = Math.pow(.94, dt / 16); st.vx *= k; st.vy *= k; } else if (st.spin && st.sel < 0 && st.grp < 0 && st.hover < 0) drag(dt * .00006, 0); }
      draw(now); if (st.spin || st.fly || st.morph || st.held || Math.abs(st.vx) + Math.abs(st.vy) > 1e-4) raf = requestAnimationFrame(tick);
    }

    // ---------- picking someone
    const img = (i, px) => { const p = ps[i], look = p.at >= 0 ? `background-image:url(${esc(sheet.src)});background-size:${sheet.cols * px}px auto;background-position:-${p.at % sheet.cols * px}px -${Math.floor(p.at / sheet.cols) * px}px` : p.f ? `background-image:url(${esc(p.f)});background-size:cover` : '';
      return `<i class="cn-face" style="width:${px}px;height:${px}px;${look}">${look ? '' : esc(p.n[0].toUpperCase())}</i>`; };
    const from = (p) => [p.h && 'Human player', p.t].filter(Boolean).map(esc).join(' · ');
    const row = (i, right, extra) => `<button class="cn-row" data-p="${i}">${img(i, 30)}<span><b>${esc(ps[i].n)}</b><small>${extra}</small></span><em>${right}</em></button>`;
    function show() {
      const p = ps[st.sel], q = st.grp >= 0 ? L.groups[st.grp] : null; const was = card.hidden; card.hidden = !p && !q && !st.list; root.classList.toggle('cn-open', !card.hidden); $('[data-most]').setAttribute('aria-pressed', st.list && !p && !q);
      if (p) { const gr = L.groups[L.of[p.i]], often = p.links.filter((l) => l[1] >= 2).length;
        card.innerHTML = `<header>${img(p.i, 62)}<div><h3><a href="${esc(p.href)}">${esc(p.n)}</a></h3><small>${[p.h && 'Human player', p.t && (p.ts ? `<a href="#/team/${esc(p.ts)}">${esc(p.t)}</a>` : esc(p.t))].filter(Boolean).join(' · ')}</small></div><button data-x aria-label="Close">×</button></header>
          <div class="cn-big">${p.level ? `<span class="lvl-chip lvl-${p.level}">${p.level}</span><span><b>${p.p}</b> points${p.r ? ` · #${p.r}` : ''}</span>` : `<span>In placements · ${p.now} of ${opt.minMaps} games this season</span>`}</div>
          <dl><div><dt>${p.g}</dt><dd>games</dd></div><div><dt>${p.g ? Math.round(p.w / p.g * 100) : 0}%</dt><dd>won</dd></div><div><dt>${p.links.length}</dt><dd>connections</dd></div><div><dt>${often}</dt><dd>more than once</dd></div></dl>
          <button class="cn-place" data-most>#${p.place} most connected of ${n}</button>
          <h4>Plays most with</h4><div class="cn-list">${p.links.slice(0, 8).map(([j, k, w]) => row(j, `${k}×`, `${Math.round(w / k * 100)}% won together`)).join('')}</div>
          <div class="cn-go"><button class="cn-more" data-g="${L.of[p.i]}">Show ${esc(gr.name)}</button><a class="cn-more" href="${esc(p.href)}">Full profile</a></div>`;
      } else if (q) {
        const inn = D.pairs.filter(([a, b]) => L.of[a] === st.grp && L.of[b] === st.grp).sort((a, b) => b[2] - a[2])[0];
        card.innerHTML = `<header>${img(q.m[0], 62)}<div><h3>${st.by === 'teams' && ps[q.m[0]].ts ? `<a href="#/team/${esc(ps[q.m[0]].ts)}">${esc(q.name)}</a>` : esc(q.name)}</h3><small>${q.m.length} player${q.m.length === 1 ? '' : 's'}</small></div><button data-x aria-label="Close">×</button></header>
          ${inn ? `<p class="cn-duo">Closest pair: <button data-p="${inn[0]}">${esc(ps[inn[0]].n)}</button> and <button data-p="${inn[1]}">${esc(ps[inn[1]].n)}</button>, ${inn[2]} game${inn[2] === 1 ? '' : 's'} together</p>` : ''}
          <h4>Most connected</h4><div class="cn-list">${q.m.slice(0, 12).map((i) => row(i, ps[i].links.length, `${levelName(ps[i].level)} · ${ps[i].g} games`)).join('')}</div>`;
      }
      else if (st.list) {
        card.innerHTML = `<header><div><h3>Most connected</h3><small>How many different people they've been on a ranked team with</small></div><button data-x aria-label="Close">×</button></header>
          <div class="cn-list cn-rank">${linked.slice(0, 25).map((x) => `<div><i>${x.place}</i>${row(x.i, x.links.length, `${x.g} games · ${from(x)}`)}</div>`).join('')}</div>`;
      }
      card.scrollTop = 0; if (opt.onPick) opt.onPick(p ? p.s : '');
      if (was !== card.hidden || W <= 760) resize(); wake();
    }
    const pick = (i, fly = true) => { st.sel = i; st.grp = -1; st.list = false; if (i >= 0 && fly) flyTo([L.P[i * 3], L.P[i * 3 + 1], L.P[i * 3 + 2]], Math.max(st.zoom, 1)); show(); };
    const mostConnected = () => { st.sel = st.grp = -1; st.list = true; if (st.size === 'links') show(); else regroup(st.by, 'links'); const i = linked[0].i * 3; flyTo([L.P[i], L.P[i + 1], L.P[i + 2]], 1); };
    const pickGroup = (k) => { st.sel = -1; st.grp = k; st.list = false; const q = L.groups[k], y = clamp(q.y, -.9, .9); flyTo(st.by === 'rank' ? [0, y, Math.sqrt(1 - y * y)] : q.c, Math.max(st.zoom, 1.15)); show(); };
    function regroup(by, size) { const from = L; st.by = by; st.size = size; L = layout(by, size); st.grp = -1; st.morph = { from, t0: performance.now(), ms: calm ? 1 : 1400 }; opts(); show(); if (by === 'rank') { st.fly = null; const up = rot([0, 1, 0]); if (up[1] < .55) flyTo([.2, .62, .76]); } else if (st.sel >= 0) flyTo([L.P[st.sel * 3], L.P[st.sel * 3 + 1], L.P[st.sel * 3 + 2]]); wake(); }
    function opts() { root.querySelectorAll('.cn-seg').forEach((s) => s.querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', b.dataset.v === st[s.dataset.opt]))); $('[data-spin]').setAttribute('aria-pressed', st.spin); sub.textContent = `${n} players · ${D.games} ranked games · ${L.groups.length} ${st.by === 'rank' ? 'levels' : st.by}`; }

    const at = (e) => { const b = cv.getBoundingClientRect(); return [e.clientX - b.left, e.clientY - b.top]; };
    const hit = (x, y) => { let bestI = -1, bd = 1e9; for (const [X, Y, r, i] of spots) { const d = Math.hypot(X - x, Y - y); if (d < Math.max(r, 7) + 3 && d - r < bd) { bd = d - r; bestI = i; } } return bestI; };
    const land = (x, y) => { const R = R0 * st.zoom, X = (x - cx) / R, Y = -(y - cy) / R, q = X * X + Y * Y; if (q > 1) return -1; const Z = Math.sqrt(1 - q), m = st.R, v = [m[0] * X + m[3] * Y + m[6] * Z, m[1] * X + m[4] * Y + m[7] * Z, m[2] * X + m[5] * Y + m[8] * Z]; let b = -1, bd = -2; for (let i = 0; i < n; i++) { const d = (v[0] * L.P[i * 3] + v[1] * L.P[i * 3 + 1] + v[2] * L.P[i * 3 + 2]) / Math.cos(L.want[i] * .92); if (d > bd) { bd = d; b = i; } } return b < 0 ? -1 : L.of[b]; };
    const ptr = new Map(); let moved = 0, pinch = 0;
    cv.addEventListener('pointerdown', (e) => { cv.setPointerCapture(e.pointerId); ptr.set(e.pointerId, at(e)); moved = 0; st.held = true; st.fly = null; st.vx = st.vy = 0; pinch = 0; wake(); });
    cv.addEventListener('pointermove', (e) => { const p = at(e), o = ptr.get(e.pointerId);
      if (!o) { const h = hit(...p); if (h !== st.hover) { st.hover = h; wake(); } cv.style.cursor = h >= 0 || (st.labels || []).some((b) => p[0] > b[0] && p[0] < b[2] && p[1] > b[1] && p[1] < b[3]) ? 'pointer' : 'grab'; return; }
      ptr.set(e.pointerId, p); if (ptr.size === 2) { const [a, b] = [...ptr.values()], d = Math.hypot(a[0] - b[0], a[1] - b[1]); if (pinch) st.zoom = clamp(st.zoom * d / pinch, .7, 6); pinch = d; moved = 99; return; }
      const k = 1 / (R0 * st.zoom), dx = (p[0] - o[0]) * k, dy = (p[1] - o[1]) * k; moved += Math.hypot(p[0] - o[0], p[1] - o[1]); if (moved > 4) { drag(dx, dy); st.vx = dx * .7 + st.vx * .3; st.vy = dy * .7 + st.vy * .3; cv.style.cursor = 'grabbing'; } });
    const up = (e) => { const p = ptr.get(e.pointerId); ptr.delete(e.pointerId); if (ptr.size) { pinch = 0; return; } st.held = false; if (!p || e.type === 'pointercancel') return;
      if (moved < 5) { st.vx = st.vy = 0; const lb = (st.labels || []).find((b) => p[0] > b[0] && p[0] < b[2] && p[1] > b[1] && p[1] < b[3]); if (lb) { if (lb[4] < 0) pick(-1 - lb[4]); else pickGroup(lb[4]); } else { const i = hit(...p); if (i >= 0) pick(i); else { const k = land(...p); if (k < 0 || st.sel >= 0 || st.grp >= 0) { st.sel = st.grp = -1; show(); } else pickGroup(k); } } } wake(); };
    cv.addEventListener('pointerup', up); cv.addEventListener('pointercancel', up); cv.addEventListener('pointerleave', () => { if (st.hover >= 0) { st.hover = -1; wake(); } });
    cv.addEventListener('wheel', (e) => { e.preventDefault(); st.fly = null; st.zoom = clamp(st.zoom * Math.exp(-e.deltaY * .0013), .7, 6); wake(); }, { passive: false });
    root.addEventListener('click', (e) => { const b = e.target.closest('button'); if (!b) return; const d = b.dataset;
      if (d.p !== undefined) pick(+d.p); else if (d.g !== undefined) pickGroup(+d.g); else if ('x' in d) { st.sel = st.grp = -1; st.list = false; show(); } else if ('most' in d) { if (st.list) { st.list = false; show(); } else mostConnected(); } else if (d.z) { st.fly = { ax: 0, ay: 1, a: 0, z0: st.zoom, z1: clamp(st.zoom * d.z, .7, 6), t0: performance.now(), ms: 260, done: 0 }; wake(); }
      else if ('spin' in d) { st.spin = !st.spin; opts(); wake(); } else if (d.v) { const o = b.parentElement.dataset.opt; if (o === 'size' && d.v === 'links') mostConnected(); else if (st[o] !== d.v) { if (o === 'size') st.list = false; regroup(o === 'by' ? d.v : st.by, o === 'size' ? d.v : st.size); } } });
    const box = $('input'), hits = $('.cn-hits'); const key = (s) => s.toLowerCase().replace(/[^\p{L}\p{N}]/gu, '');
    box.addEventListener('input', () => { const q = key(box.value); const f = q ? ps.filter((p) => key(p.n).includes(q)).sort((a, b) => key(b.n).startsWith(q) - key(a.n).startsWith(q) || b.p - a.p).slice(0, 7) : []; hits.hidden = !f.length; hits.innerHTML = f.map((p) => row(p.i, p.links.length, from(p))).join(''); });
    box.addEventListener('keydown', (e) => { if (e.key === 'Enter') hits.querySelector('button')?.click(); }); hits.addEventListener('click', () => { hits.hidden = true; box.value = ''; box.blur(); });

    const load = (src, done) => { const im = new Image(); im.onload = () => { if (st.alive) { done(im); wake(); } }; im.src = src; };
    const round = (w, h, spots, im) => { const c = document.createElement('canvas'); c.width = w; c.height = h; const x = c.getContext('2d'); x.beginPath(); for (const [X, Y, r] of spots) { x.moveTo(X + r, Y); x.arc(X, Y, r, 0, TAU); } x.clip(); x.drawImage(im, 0, 0, w, h); return c; };
    if (sheet.src) load(sheet.src, (im) => { faces = round(im.width, im.height, ps.filter((p) => p.at >= 0).map((p) => [(p.at % sheet.cols + .5) * C, (Math.floor(p.at / sheet.cols) + .5) * C, C / 2]), im); });
    ps.forEach((p) => { if (p.f && p.at < 0) load(p.f, (im) => { p.own = round(C, C, [[C / 2, C / 2, C / 2]], im); }); });
    drag(.35, .3); opts(); resize(); const ro = new ResizeObserver(() => { if (cv.isConnected) resize(); else { st.alive = false; ro.disconnect(); } }); ro.observe(root);
    const start = ps.find((p) => p.s === opt.start); if (start) pick(start.i);
    return { st, draw: () => draw(performance.now()), layout: () => L, players: ps };
  };
})();
