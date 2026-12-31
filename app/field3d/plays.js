/* How a play looks on the field. Turns one play of a "game tape" (gridsim/watch.py) into a scene: where all 22 players
   and the ball are at every moment. The tape says where the ball was snapped, caught and stopped; everything else (who
   lines up where, routes, blocks, pursuit) is staged here, always the same way for the same play.
   World: x = yard line - 50 (the home team attacks +x), z = across the field, + is the home team's right. Times in seconds. */
"use strict";
const Plays = (() => {
  const W = 26.65, clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  function rng(id) {                                                    // the same play always gets the same dice
    let h = 2166136261;
    for (const c of String(id)) h = Math.imul(h ^ c.charCodeAt(0), 16777619);
    return () => { h += 0x6D2B79F5; let t = Math.imul(h ^ (h >>> 15), 1 | h); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  }
  // u = yards past the line of scrimmage, v = yards to the offense's right
  // (linemen stand 2 yards apart and the two lines 2.4: closer, and these broad fellows stand inside each other)
  const OFF = [["QB", -5.4, 0], ["RB", -5.8, 2.8], ["C", -1.1, 0], ["LG", -1.25, -2], ["RG", -1.25, 2], ["LT", -1.5, -4], ["RT", -1.5, 4],
    ["TE", -1.4, 6.1], ["WL", -1, -19.5], ["SL", -1.8, -11.5], ["WR", -1, 19.5]];
  const DEF = [["DE", 1.4, -4.6], ["DT", 1.3, -1.5], ["DT", 1.3, 1.7], ["DE", 1.4, 5], ["LB", 5, -2.8], ["LB", 5, 3.2], ["CB", 6, -18.7],
    ["CB", 6, 18.7], ["NB", 5.2, -10.6], ["S", 13, -7], ["S", 13, 8]];
  const BLOCKS = { LT: 0, LG: 1, RG: 2, RT: 3 };                          // which defensive lineman each of them takes
  const KO_KICK = [["K", -7, 0]].concat([-22, -17, -12, -7, -2.5, 2.5, 7, 12, 17, 22].map(v => ["KC", 25, v]));
  const KO_REC = [["KR", 62, -5], ["KR", 60, 9]].concat([-20, -14, -8, -3, 3, 8, 14, 20, -11].map((v, i) => ["KB", i < 7 ? 30 : 34, v]));
  const PUNT = [["P", -14, 0], ["PP", -6, 2]].concat([0, -1.9, 1.9, -3.8, 3.8, -5.7, 5.7, -20, 20].map((v, i) => [i > 6 ? "GN" : "OL", -1.2, v]));
  const PUNT_D = [["PR", 45, 0]].concat([-5.2, -3, -1, 1, 3, 5.2].map(v => ["DL", 1.3, v]), [["LB", 7, -3], ["LB", 7, 4], ["CB", 3, -20], ["CB", 3, 20]]);
  const FG = [["H", -7, .4], ["K", -9.4, -2.6]].concat([0, -1.8, 1.8, -3.6, 3.6, -5.4, 5.4, -7.2, 7.2].map(v => ["OL", -1.1, v]));
  const FG_D = [-8.4, -6.5, -4.6, -2.7, -.9, .9, 2.7, 4.6, 6.5, 8.4].map(v => ["DL", 1.3, v]).concat([["S", 9, 0]]);
  // the officials: referee, umpire, back judge on the field, the others along the sidelines
  const REFS = [["R", -13, 6], ["U", -11, -8], ["BJ", 27, 1], ["LJ", .3, -28.2], ["DJ", .3, 28.2], ["FJ", 20, -28.2], ["SJ", 20, 28.2]];
  const LINE = /^(C|LG|RG|LT|RT|OL|DE|DT|DL)$/;

  // ---- tracks: way points over time, joined smoothly and never overshooting ----
  class Actor {
    constructor(role, x, z) { this.role = role; this.baked = null; this.team = null; this.k = [{ t: 0, x, z }]; this.poses = []; this.name = null; }
    to(t, x, z) { const l = this.k[this.k.length - 1]; this.k.push({ t: Math.max(t, l.t + .05), x: clamp(x, -63, 63), z: clamp(z, -W - 1.5, W + 1.5) }); return this; }
    hold(t) { const l = this.k[this.k.length - 1]; if (t > l.t) this.k.push({ t, x: l.x, z: l.z }); return this; }
    stop(t) {                                                            // whatever he was going to do after t, he does something else now
      const p = this.raw(t); this.k = this.k.filter(k => k.t < t - .01); this.k.push({ t, x: p.x, z: p.z }); this.poses = this.poses.filter(q => q.t <= t); return this;
    }
    pose(t, p, yaw) { this.poses.push({ t, p, yaw }); return this; }
    at(t) {                                                              // where he really is: after everybody got room (settle)
      const b = this.baked; if (!b) return this.raw(t); const f = clamp(t * FPS, 0, b.length - 1), i = Math.min(Math.floor(f), b.length - 2), s = f - i, p = b[i], q = b[i + 1];
      if (!q) return p; const dy = Math.atan2(Math.sin(q.yaw - p.yaw), Math.cos(q.yaw - p.yaw)); return { x: p.x + (q.x - p.x) * s, z: p.z + (q.z - p.z) * s, yaw: p.yaw + dy * s };
    }
    raw(t) {
      const k = this.k; if (t <= k[0].t) return k[0]; const n = k.length; if (t >= k[n - 1].t) return k[n - 1];
      let i = 0; while (t > k[i + 1].t) i++;
      const a = k[i], b = k[i + 1], h = b.t - a.t, s = (t - a.t) / h, s2 = s * s, s3 = s2 * s;
      const f = c => a[c] * (2 * s3 - 3 * s2 + 1) + b[c] * (3 * s2 - 2 * s3) + h * (this.m(i, c) * (s3 - 2 * s2 + s) + this.m(i + 1, c) * (s3 - s2));
      return { x: f("x"), z: f("z") };
    }
    m(i, c) {
      const k = this.k; if (i === 0 || i === k.length - 1) return 0;
      const p = (k[i][c] - k[i - 1][c]) / (k[i].t - k[i - 1].t), q = (k[i + 1][c] - k[i][c]) / (k[i + 1].t - k[i].t);
      return p * q <= 0 ? 0 : 2 * p * q / (p + q);
    }
    poseAt(t) { const e = this.poseNow(t); return e ? e.p : null; }
    poseNow(t) { let r = null; for (const p of this.poses) if (p.t <= t) r = p; else break; return r; }
    // nobody outruns himself: a way point that could only be reached at more than `top` yards a second moves closer
    human(top) {
      const k = this.k; for (let i = 1; i < k.length; i++) { const a = k[i - 1], b = k[i], q = Math.hypot(b.x - a.x, b.z - a.z), max = top * (b.t - a.t); if (q > max) k[i] = { t: b.t, x: a.x + (b.x - a.x) * max / q, z: a.z + (b.z - a.z) * max / q }; }
    }
    end() { return this.k[this.k.length - 1]; }
  }

  /* Everybody gets room: the staged tracks are gone through 20 times a second, and whoever would stand inside somebody
     else is moved aside, smoothly. Whoever has the ball (sc.stars) keeps his line, the others go around him. A man on the
     ground takes more room than one on his feet. Also decides which way everybody looks. */
  const FPS = 20, ROOM = a => /^(C|LG|RG|LT|RT|OL|DT|DL)$/.test(a.role) ? .84 : a.role === "DE" ? .8 : .74, LONG = 1.05;      // (a guard is wider than a receiver)
  function settle(sc) {
    const A = sc.actors.h.concat(sc.actors.a), R = sc.refs, all = A.concat(R), n = all.length, N = Math.ceil(sc.dur * FPS) + 2, dt = 1 / FPS, still = sc.still;
    const ox = new Float64Array(n), oz = new Float64Array(n), fall = new Float64Array(n), yaw = all.map((a, i) => sc.yaw0 && sc.yaw0[i] != null && !sc.cut ? sc.yaw0[i] : a.face), out = all.map(() => []);
    const room = all.map(ROOM), X = new Float64Array(n), Z = new Float64Array(n), bx = new Float64Array(n), bz = new Float64Array(n); let first = true;
    for (let f = 0; f < N; f++) {
      const t = f * dt, live = t >= sc.snap, keep = Math.exp(-dt * (live ? 1.6 : 3)), px = ox.slice(), pz = oz.slice();
      const poses = all.map(a => a.poseNow(t)), w = all.map((a, i) => i >= A.length ? 2.5 : live && sc.stars.has(a) ? .03 : poses[i] && poses[i].p === "block" ? .7 : 1);
      for (let i = 0; i < n; i++) { const p = all[i].raw(t); bx[i] = p.x; bz[i] = p.z; ox[i] *= keep; oz[i] *= keep; X[i] = p.x + ox[i]; Z[i] = p.z + oz[i]; const down = poses[i] && (poses[i].p === "down" || poses[i].p === "tackle"); fall[i] += ((down ? 1 : 0) - fall[i]) * Math.min(1, dt * 9); }
      for (let it = 0; it < 14; it++) for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++) {
        const dx0 = X[j] - X[i], dz0 = Z[j] - Z[i]; if (Math.abs(dx0) > 4 || Math.abs(dz0) > 4) continue;
        const li = fall[i] > .3, lj = fall[j] > .3, need = room[i] + room[j] - (li && lj ? .45 : li || lj ? .3 : 0); let bestD = 9, bdx = 0, bdz = 0;
        for (let a = li ? -1 : 0; a <= (li ? 1 : 0); a++) for (let b = lj ? -1 : 0; b <= (lj ? 1 : 0); b++) {
          const dx = dx0 + b * LONG * fall[j] * Math.sin(yaw[j]) - a * LONG * fall[i] * Math.sin(yaw[i]), dz = dz0 + b * LONG * fall[j] * Math.cos(yaw[j]) - a * LONG * fall[i] * Math.cos(yaw[i]), q = Math.hypot(dx, dz);
          if (q < bestD) { bestD = q; bdx = dx; bdz = dz; }
        }
        if (bestD >= need) continue; if (bestD < .02) { const g = i * 2.4 + j; bdx = Math.cos(g) * .02; bdz = Math.sin(g) * .02; bestD = .02; }
        const push = (need - bestD) * .55 / bestD, wi = w[i] / (w[i] + w[j]), wj = 1 - wi;
        X[i] -= bdx * push * wi; Z[i] -= bdz * push * wi; X[j] += bdx * push * wj; Z[j] += bdz * push * wj;
      }
      const b = f && !still ? sc.ball.length ? ballAt(sc, t, true) : null : null, slow = first ? 99 : .5;                // (nobody is moved aside faster than he could step)
      for (let i = 0; i < n; i++) {
        let dx = X[i] - bx[i] - px[i], dz = Z[i] - bz[i] - pz[i]; const q = Math.hypot(dx, dz); if (q > slow) { dx *= slow / q; dz *= slow / q; }
        ox[i] = px[i] + dx; oz[i] = pz[i] + dz; const x = bx[i] + ox[i], z = clamp(bz[i] + oz[i], -W - 2.4, W + 2.4), l = out[i][f - 1], p = poses[i], k = p && p.p;
        const vx = l ? (x - l.x) * FPS : 0, vz = l ? (z - l.z) * FPS : 0, v = Math.hypot(vx, vz); let want = all[i].face;
        if (p && p.yaw != null) want = p.yaw; else if (k === "crouch" || k === "ready" || k === "knee" && !live || still) want = all[i].face;
        else if (k === "block" || k === "throw") want = all[i].face; else if (k === "down" || k === "tackle") want = yaw[i];
        else if (v > 1.3 && i < A.length) want = Math.atan2(vx, vz); else if (live && b) want = Math.atan2(b.x - x, b.z - z);
        yaw[i] += Math.atan2(Math.sin(want - yaw[i]), Math.cos(want - yaw[i])) * Math.min(1, dt * (i < A.length ? 9 : 5)); out[i].push({ x, z, yaw: yaw[i] });
      }
      first = false;
    }
    all.forEach((a, i) => a.baked = out[i]);
  }

  // who took part, from the tape's short line ("Mahomes to Kelce", "Jones sacks DeVito", "Reed picks off Cousins", ...)
  function people(p) {
    const w = p.who || ""; let m;
    if ((m = /^(.+?) (?:sacks|picks off) (.+)$/.exec(w))) return { by: m[1], qb: m[2] };
    if ((m = /^(.+?) fumbles, (.+?) recovers?$/.exec(w))) return { man: m[1], by: m[2] };
    if ((m = /^(.+?) to (.+)$/.exec(w))) return { qb: m[1], man: m[2] };
    return /^[A-Z]{2,3}$/.test(w) ? {} : { man: w || null, qb: w || null };          // (a team's letters: nobody in particular)
  }
  // The sentence about the play itself. What follows it can use the same words for something else: "PENALTY on WAS, Illegal
  // Block Above the Waist" is no blocked punt, "Fair Catch Interference" no fair catch, "extra point is BLOCKED" no blocked kick
  const words = p => (p.text || "").replace(/\s*\bpenalty on\b[^]*$/i, "").replace(/(\btouchdown\b)[^]*$/i, "$1");
  const isBlocked = p => (p.kind === "punt" || (p.kind === "field_goal" && !p.good)) && /\bblocked\b/i.test(words(p));
  // did it end at the sideline? "ran" (stepped out by himself), "pushed" (by the other side) or null
  const outOf = p => { const m = [...words(p).matchAll(/\b(ran|pushed|sacked) (?:ob|out of bounds)\b/gi)].pop(); return m ? (m[1].toLowerCase() === "ran" ? "ran" : "pushed") : null; };
  // how a play that ended in a fumble had started
  function how(p) {
    const t = words(p); if (p.kind !== "fumble") return p.kind;
    if (/sacked|aborted/i.test(t)) return "sack"; if (/\bpass\b/i.test(t)) return "pass";
    return p.xc != null && p.x0 != null && (p.xc - p.x0) * (p.off === "h" ? 1 : -1) < -3 ? "sack" : "run";
  }
  // the team that ends up with a loose ball
  function recovers(p, abbr) {
    if (p.td) return p.td; const o = p.off || "h", d = o === "h" ? "a" : "h", t = words(p), kick = ["punt", "kickoff", "field_goal"].includes(p.kind);
    const m = [...t.matchAll(/recovered by ([A-Z]{2,3})\b/gi)].pop(), who = m && abbr && (m[1] === abbr.h ? "h" : m[1] === abbr.a ? "a" : null);
    return who || (/MUFFS catch, and recovers/.test(t) ? d : kick ? (p.turnover ? o : d) : p.turnover ? d : o);
  }

  /* prev: {h: [[x, z] * 11], a: [...]} where everybody was left, or null for a cut */
  function build(play, prev) {
    const r = rng(play.id), off = play.off || (prev && prev.off) || "h", dfn = off === "h" ? "a" : "h", d = off === "h" ? 1 : -1;
    const X = y => y - 50, kind = play.kind;
    const still = ["timeout", "period", "end", "note", "penalty"].includes(kind) || play.x0 == null;
    const x0 = X(play.x0 == null ? 50 : play.x0), xEnd = X(play.x1 == null ? (play.x0 == null ? 50 : play.x0) : play.x1);
    const txt = words(play), out = outOf(play), start = how(play), P = people(play), xc = play.xc == null ? null : X(play.xc), side = play.side || 0;
    const kicking = kind === "kickoff" ? [KO_KICK, KO_REC] : kind === "punt" ? [PUNT, PUNT_D] : kind === "field_goal" ? [FG, FG_D] : [OFF, DEF];
    // the ball is put down where the last play ended, but never outside the hash marks; after an incomplete pass, where it was
    const h0 = [-3, 0, 3][Math.floor(r() * 3)], was = prev && prev.ball, zb = kicking[0] === OFF ? (was ? (prev.zb != null ? prev.zb : clamp(was[1], -3, 3)) : h0) : 0;
    const px = u => x0 + d * u, pz = v => zb + d * v;
    let far = 0, n = 0, most = 0;
    const place = (form, team) => form.map(([role, u, v], i) => {
      if (still && prev && prev[team] && prev[team][i]) { const [x, z] = prev[team][i], a = new Actor(role, x, z); a.fx = x; a.fz = z; a.team = team; a.face = (team === off ? d : -d) * Math.PI / 2; n++; if (prev.cast) [a.role, a.plate, a.no] = prev.cast[team][i]; return a; }   // a timeout: they stay where and who they are
      if (kind === "kneel" && role === "QB") u = -2.8;
      const fx = clamp(px(u), -59, 59), fz = clamp(pz(v), -W + .5, W - .5), p = prev && prev[team] && prev[team][i];
      if (p) { const q = Math.hypot(p[0] - fx, p[1] - fz); far += q; most = Math.max(most, q); n++; }
      const a = new Actor(role, p ? p[0] : fx, p ? p[1] : fz); a.fx = fx; a.fz = fz; a.team = team; a.face = (team === off ? d : -d) * Math.PI / 2; return a;
    });
    const O = place(kicking[0], off), D = place(kicking[1], dfn), all = O.concat(D);
    const cut = !prev || n < 22 || (!still && (far / 22 > 15 || most > 42));
    const set = still && prev ? .1 : cut ? .7 : clamp(Math.max(far / 22 / 6, most / 8.5), 1, 4), S = set + (still ? 0 : .75);   // S = the snap
    for (const a of all) {
      if (cut) a.k = [{ t: 0, x: a.fx, z: a.fz }]; else if (!still || !prev) a.to(set * (.9 + .1 * r()), a.fx, a.fz);
      if (!still) { a.hold(S); if (LINE.test(a.role)) a.pose(set * .95, "crouch"); else a.pose(set * .95, "ready"); a.pose(S, null); }
    }
    const by = role => O.find(a => a.role === role) || O[0];
    const ball = [], sc = { play, actors: { [off]: O, [dfn]: D }, ball, snap: S, d, off, x0, zb, cut, still, events: [], carrier: null, stars: new Set(), refs: [] };
    const held = (t0, a) => { sc.stars.add(a); ball.push({ t: t0, held: a }); };
    const fly = (t0, t1, from, to, h, spin) => ball.push({ t: t0, t1, from, to, h, spin });
    const lie = (t0, x, z) => ball.push({ t: t0, at: [x, .15, z] });
    // between two plays the ball does not jump to its new place: it lies where it was, then an official tosses it over
    const bring = (x, z) => {
      if (cut || !was || Math.hypot(was[0] - x, was[1] - z) < .6) return lie(0, x, z); const q = Math.hypot(was[0] - x, was[1] - z), a = set * .3, b = Math.min(set * .92, a + clamp(q / 14, .35, 1.3));
      lie(0, was[0], was[1]); fly(a, b, [was[0], .3, was[1]], [x, .15, z], clamp(q / 9, .4, 2.6), 0); lie(b, x, z);
    };
    const near = (list, x, z, t, skip = []) => list.filter(a => !skip.includes(a)).map(a => { const p = a.at(t); return [Math.hypot(p.x - x, p.z - z), a]; }).sort((p, q) => p[0] - q[0]).map(p => p[1]);
    const zlim = z => clamp(z, -W + 1.2, W - 1.2);

    // the carrier runs from where he is at t0 to (x, z); dir = the way his team attacks. Returns when he gets there.
    const mayFumble = kind === "fumble" || ((kind === "punt" || kind === "kickoff") && play.turnover);
    let picked = false;                                                  // a loose ball has been picked up: from here on it is the last run
    const carry = (a, t0, x, z, dir, chasers, friends, td) => {
      const p = a.at(t0), dist = Math.abs(x - p.x), tx = td ? x + dir * 4.5 : x, ob = !td && out && (!mayFumble || picked) ? out : null, sl = Math.abs(p.z) > 3 ? Math.sign(p.z) : Math.sign(side * d) || (r() > .5 ? 1 : -1);
      z = ob ? sl * (W + .2) : zlim(z);
      const t1 = t0 + Math.max(.55, ob ? Math.hypot(dist, z - p.z) / 8.4 : (dist + Math.abs(z - p.z) * .55) / 8.3) + (td ? .5 : 0);
      a.stop(t0); if (a.poseAt(t0) === "catch") a.pose(t0 + .05, null); const bends = dist > 9 ? Math.min(4, Math.floor(dist / 9)) : 0;
      for (let i = 1; i <= bends; i++) { const s = i / (bends + 1); a.to(t0 + (t1 - t0) * s, p.x + (tx - p.x) * s, zlim(p.z + (z - p.z) * s + (r() - .5) * 5)); }
      a.to(t1, tx, z);
      const go = a.team === off ? d * Math.PI / 2 : -d * Math.PI / 2, order = near(chasers, x, z, t0);
      // the others come closer, but stay out of the pile: nobody gets nearer than `room`
      const come = (c, q, s, room, t) => { const ex = q.x - tx, ez = q.z - z, l = Math.hypot(ex, ez) || 1, g = Math.max(room, l * (1 - s)), k = l <= room ? 1 : g / l; c.to(t, tx + ex * k, z + ez * k); };
      order.forEach((c, i) => {
        const q = c.at(t0); c.stop(t0);
        if (ob) {                                                        // one runs along with him and shoves him over the line, or pulls up
          if (i) return come(c, q, .35 + .45 * r(), 3 + i * .5, t1); const shove = ob === "pushed"; c.to(t0 + (t1 - t0) * .6, q.x + (x - q.x) * .6, q.z + (z - q.z) * .6);
          c.to(t1, x - dir * (shove ? .3 : 1.6), z - sl * (shove ? 1.45 : 3)); if (shove) { c.pose(t1 - .16, "shove", sl > 0 ? 0 : Math.PI); c.pose(t1 + .5, null); } return;
        }
        if (!td && i < 2) {                                              // one brings him down, one wraps him up from the other side
          c.fast = true; const sd = q.z >= z ? 1 : -1, zs = i ? -near.side : near.side = sd, dt = i * .16; c.to(t0 + (t1 - t0) * .55, q.x + (x - q.x) * .5, q.z + (z - q.z) * .55 + (r() - .5) * 2);
          c.to(t1 + dt, x - dir * (i ? -.9 : .35), z + zs * (i ? 1.5 : 1.2)); c.pose(t1 + dt - .14, i ? "wrap" : "tackle", i ? null : go);
        } else come(c, q, td ? (i < 3 ? .9 : .5 + .35 * r()) : .35 + .45 * r(), td ? 4 + i * .8 : 2.9 + i * .45, t1 + (td ? .2 : 0));
      });
      let m = 0; for (const f of friends) if (f !== a) { const q = f.at(t0); f.stop(t0); come(f, q, .2 + .5 * r(), 3.4 + .5 * m++, t1 + .2); }
      sc.events.push({ t: t1, e: td ? "td" : ob ? "out" : "tackle", x: tx, z });
      if (ob) { if (ob === "pushed") { a.pose(t1, "stumble"); a.pose(t1 + .55, null); } a.to(t1 + .45, x + dir * .5, sl * (W + 1.4)); return t1 + .35; }
      if (td) {
        party(a, t1, tx, z, dir, friends);
      } else a.pose(t1, "down", go);
      return t1;
    };
    // a touchdown: he spikes the ball and dances, four of his friends come running
    const party = (a, t, x, z, dir, friends) => {
      const dance = ["cheer", "spin", "flex", "shuffle"][Math.floor(r() * 4)], g0 = r() * 6; a.pose(t + .25, "spike", -dir * Math.PI / 2);
      ball.push({ t: t + .62, t1: t + .8, from: [x, 2, z], to: [x + dir * 1.1, .2, z + .5], h: .05, spin: 1 }, { t: t + .8, t1: t + 1.7, from: [x + dir * 1.1, .2, z + .5], to: [x + dir * 4.5, .2, z + 2.4], h: 2.2, spin: 0 }, { t: t + 1.7, at: [x + dir * 4.5, .15, z + 2.4] });
      a.pose(t + 1, dance, -dir * Math.PI / 2); near(friends, x, z, t, [a]).slice(0, 4).forEach((f, i) => { const g = i * 1.57 + g0; f.to(t + 1.1 + .15 * i, x + Math.cos(g) * 2.3, z + Math.sin(g) * 2.3); f.pose(t + 1.2 + .15 * i, i % 2 ? "cheer" : "flex"); });
    };
    // linemen: every blocker squares up with his man, chest to chest; the pocket gives ground on a pass, a run pushes forward
    const line = (push, until) => {
      const ol = O.filter(a => /^(C|LG|RG|LT|RT|OL)$/.test(a.role) || (push > 0 && a.role === "TE")), dl = D.filter(a => /^(DE|DT|DL)$/.test(a.role));
      const pair = new Map(); ol.forEach((a, i) => { const k = a.role === "OL" ? null : BLOCKS[a.role]; if (k != null && dl[k]) pair.set(a, dl[k]); });
      if (!pair.size) { const free = dl.slice(); for (const a of ol) { free.sort((p, q) => Math.abs(p.fz - a.fz) - Math.abs(q.fz - a.fz)); if (free.length && Math.abs(free[0].fz - a.fz) < 1.6) pair.set(a, free.shift()); } }
      const gap = 1.7, busy = new Set(pair.values());
      for (const a of ol) {
        const m = pair.get(a), wob = (r() - .5) * .7, drift = (r() - .5) * 1.1; a.pose(S + .1, "block");
        const x1 = a.fx + d * (push > 0 ? .35 : -.5), z1 = m ? (a.fz + m.fz) / 2 : a.fz, x2 = a.fx + d * (push + wob), z2 = z1 + drift;
        a.to(S + .55, x1, z1); a.to(until, x2, z2); if (m) { m.pose(S + .1, "block"); m.to(S + .55, x1 + d * gap, z1); m.to(until, x2 + d * gap, z2); }
      }
      for (const a of dl) if (!busy.has(a)) { a.pose(S + .1, "block"); a.to(S + .6, a.fx - d * .3, a.fz); a.to(until, a.fx + d * (push > 0 ? .4 : -1.4), a.fz + (r() - .5)); }
    };
    let end = S + 1;                                                     // when the play is over

    if (still) {
      end = kind === "penalty" ? 2.6 : kind === "timeout" ? 1.8 : kind === "note" ? 1.6 : 3;
      lie(0, x0, zb);
      if (was) ball[0].at = [was[0], .15, was[1]];
      if (kind === "penalty") sc.events.push({ t: .5, e: "flag", x: x0 + d * (2 + 4 * r()), z: zb + (r() - .5) * 14 });
    } else if (kind === "run" || kind === "kneel" || start === "run") {
      const qb = by("QB"), rb = by("RB"), q = qb.at(S), sneak = kind === "kneel";
      bring(x0, zb); fly(S, S + .28, [x0, .4, zb], [q.x, 1.1, q.z], .3, 0); held(S + .28, qb);
      if (play.qbRun) {                                                  // the quarterback keeps it: he looks for somebody, then he goes. A sneak goes at once
        const quick = Math.abs(xEnd - x0) < 2.6 && !/scramble/i.test(txt), go = S + (quick ? .4 : 1.25); line(quick ? 1.2 : -1.4, go + .7); qb.name = P.man || null; sc.carrier = qb; if (!quick) qb.to(go, x0 - d * 7, zb - d * (side || 1) * .8);
        for (const a of O) if (/^(WL|SL|WR|TE|RB)$/.test(a.role)) { const s = a.role === "RB" ? 3 : 7 + 6 * r(); a.to(go + .8, a.fx + d * s, a.fz * .92); const c = D[{ WL: 6, SL: 8, WR: 7, TE: 5, RB: 4 }[a.role]]; if (c) c.to(go + .8, a.fx + d * (s + 2.4), a.fz * .92); }
        const td = play.td === off, t = carry(qb, go, xEnd, quick ? zb + (r() - .5) * 2 : pz(side * (5 + 9 * r()) || (r() - .5) * 8), d, D, O.filter(a => a !== qb), td); end = t + (td ? 2.6 : .9);
      } else if (sneak) { qb.to(S + .8, q.x - d * .6, q.z); qb.pose(S + .8, "knee"); end = S + 1.4; sc.carrier = qb; }
      else {
        const hole = pz(side * (1.5 + 5.5 * r())), t1 = S + .75;
        line(1.4, S + 1.9); rb.to(t1, x0 - d * 4.7, zb + d * 1.5); qb.to(t1, x0 - d * 4.7, zb); qb.to(t1 + 1.4, x0 - d * 7, zb - d * 3 * (side || 1));
        for (const a of O) if (/^(WL|SL|WR)$/.test(a.role)) a.to(S + 1.6, a.fx + d * 5, a.fz * .93);
        for (const a of D) if (/^(LB|S|CB|NB)$/.test(a.role)) { const p = a.at(S); a.to(S + .55, p.x + d * .4, p.z); a.to(S + 1.35, p.x - d * (a.role === "LB" ? 2 : .5), p.z + (hole - p.z) * (a.role === "LB" ? .6 : .2)); }
        fly(t1, t1 + .16, [x0 - d * 4.7, 1.1, zb], [x0 - d * 4.4, 1.1, zb + d * 1.3], 0, 0); held(t1 + .16, rb); sc.carrier = rb;
        rb.name = P.man || null; const drop = kind === "fumble", xr = drop && xc != null ? xc : xEnd, behind = (xr - x0) * d < 1.2, t2 = behind ? t1 + .05 : S + 1.45;
        if (!behind) rb.to(t2, x0 + d * .4, hole); 
        const td = !drop && play.td === off, t = carry(rb, t2, xr, hole + d * side * 4 * r() + (r() - .5) * 5, d, D, O.filter(a => a !== qb), td);
        end = drop ? loose(t, xr, rb.at(t).z) : t + (td ? 2.6 : .9);
      }
    } else if (["pass", "incomplete", "interception", "sack", "spike", "fumble"].includes(kind)) {
      const qb = by("QB"), q = qb.at(S);
      bring(x0, zb); fly(S, S + .3, [x0, .4, zb], [q.x, 1.2, q.z], .3, 0); held(S + .3, qb); sc.carrier = qb;
      if (kind === "spike") { qb.to(S + .5, q.x, q.z); fly(S + .55, S + .8, [q.x, 1.8, q.z], [q.x + d * 1.2, .15, q.z], .1, 1); lie(S + .8, q.x + d * 1.2, q.z); end = S + 1.4; }
      else {
        const cx = xc == null ? xEnd : xc, depth = (cx - x0) * d;
        const tT = S + clamp(1.5 + depth * .045, 1.35, 2.9), rush = tT + .9;
        line(-2.6, rush); qb.to(S + 1.1, x0 - d * 7.6, zb); 
        const cands = O.filter(a => /^(WL|SL|WR|TE|RB)$/.test(a.role)), cz = zlim(pz(out && kind === "pass" ? (side || (r() > .5 ? 1 : -1)) * (13 + 9 * r()) : side ? side * (6 + 13 * r()) : (r() - .5) * 8));
        const cover = { WL: 6, SL: 8, WR: 7, TE: 5, RB: 4 };
        const routes = who => { for (const a of cands) {
          if (a === who) continue; const deep = 6 + 13 * r(), cutz = (r() - .5) * 14, s = a.role === "RB" ? .35 : 1;
          a.to(S + 1.3, a.fx + d * deep * .7 * s, a.fz + (r() - .5) * 2); a.to(tT + 1, a.fx + d * deep * s, zlim(a.fz + cutz));
          const c = D[cover[a.role]]; if (c) { c.to(S + 1.3, a.fx + d * (deep * .7 * s + 2.6), a.fz * .97); c.to(tT + 1, a.fx + d * (deep * s + 1.8), zlim(a.fz + cutz * .8)); } }
          for (const c of [D[9], D[10]]) { const p = c.at(S); c.to(tT, p.x + d * 4, p.z * .9); } };
        qb.name = P.qb || null;
        if (start === "sack") {
          qb.name = P.qb || P.man || null; routes(null); const lost = clamp(xEnd, Math.min(x0 - d * 8, x0 + d * 3), Math.max(x0 - d * 8, x0 + d * 3)), sx = kind === "sack" ? xEnd : xc == null ? lost : xc, sz = zb + (r() - .5) * 6, t = S + 1.9 + Math.max(.6, Math.abs(sx - (x0 - d * 7.8)) / 7.5);
          qb.to(S + 1.9, x0 - d * 7.8, zb + (r() - .5) * 3); qb.to(t, sx, sz); qb.pose(t, "down", -d * Math.PI / 2);
          near(D, sx, sz, S + 1).slice(0, 2).forEach((c, i) => { const sd = c.at(S + 1).z >= sz ? 1 : -1, zs = i ? -near.side : near.side = sd; c.k = c.k.filter(k => k.t <= S + .75); c.to(S + 1.6, x0 - d * 2.5, zb + zs * 6.5); c.to(t + i * .15, sx + d * (i ? .9 : .3), sz + zs * (i ? 1.5 : 1.2)); c.pose(S + 1.1, null); c.pose(t + i * .15 - .15, i ? "wrap" : "tackle", i ? null : -d * Math.PI / 2); });
          if (out && kind === "sack") { qb.stop(S + 1.9); end = carry(qb, S + 1.9, sx, 0, d, D, O.filter(a => a !== qb), false) + .9; }
          else { sc.events.push({ t, e: "tackle", x: sx, z: sz }); end = t + 1; }
          if (kind === "fumble") end = loose(t, sx, sz);
        } else {
          const want = depth < 3 ? ["RB", "SL", "TE"] : depth > 18 ? ["WL", "WR", "SL"] : ["SL", "TE", "WL", "WR"];
          const tgt = cands.filter(a => want.includes(a.role)).sort((a, b) => Math.abs(a.fz - cz) - Math.abs(b.fz - cz))[0];
          routes(tgt); const f = qb.at(tT), dist = Math.hypot(cx - f.x, cz - f.z), tC = tT + clamp(dist / 23, .35, 2.4), hgt = clamp(dist * dist / 130, .4, 9);
          const legal = clamp(cx, -59, 59), brk = clamp(depth * .65, -2, 40);
          tgt.to(S + (tC - S) * .62, tgt.fx + d * Math.max(brk, .5), tgt.fz + (cz - tgt.fz) * .3); tgt.to(tC, legal, cz);
          const db = D[cover[tgt.role]] || D[4], p = db.at(S); db.to(S + (tC - S) * .62, p.x + d * Math.max(brk - 3, 0), p.z + (cz - p.z) * .4);
          qb.pose(tT - .45, "throw"); qb.pose(tT + .35, null); qb.hold(tT + .3);
          sc.passer = qb; const to = kind === "fumble" ? (/ to (?:[A-Z][A-Za-z]{0,2}\.\s?)?([A-Z][\w'’-]+)/.exec(txt) || [])[1] : P.man !== P.qb ? P.man : null; tgt.name = to || null; if (kind === "fumble") qb.name = null;
          if (kind === "interception") {
            db.to(tC, legal, cz); tgt.k.pop(); tgt.to(tC, legal - d * 1.6, zlim(cz + 1.2)); fly(tT, tC, [f.x, 2, f.z], [legal, 1.7, cz], hgt, 1); held(tC, db); db.pose(tC - .3, "catch"); db.pose(tC + .15, null);
            sc.events.push({ t: tC, e: "pick" }); sc.carrier = db; sc.switchAt = tC; tgt.name = null; db.name = P.by || null;
            const td = play.td === dfn, stay = Math.abs(xEnd - legal) < 1, t = carry(db, tC + .1, xEnd, stay ? cz : zlim(cz * .5 + (r() - .5) * 20), -d, O.filter(a => a !== qb), D, td);
            end = t + (td ? 2.6 : 1.1);
          } else if (kind === "incomplete") {
            db.to(tC, legal + d * .3, zlim(cz + .8)); const ox = legal + d * (1 + 1.5 * r()), oz = cz + (r() - .5) * 3;
            fly(tT, tC, [f.x, 2, f.z], [ox, 1.3, oz], hgt, 1); fly(tC, tC + .5, [ox, 1.3, oz], [ox + d * 2.6, .15, oz + 1], .5, 0); lie(tC + .5, ox + d * 2.6, oz + 1);
            tgt.pose(tC - .35, "catch"); tgt.pose(tC + .3, null); sc.events.push({ t: tC, e: "miss" }); end = tC + 1; sc.carrier = null; sc.watch = tgt;
          } else {
            db.to(tC + .1, legal + d * .5, zlim(cz + (r() > .5 ? 1.7 : -1.7))); fly(tT, tC, [f.x, 2, f.z], [legal, 1.7, cz], hgt, 1); held(tC, tgt);
            tgt.pose(tC - .3, "catch"); tgt.pose(tC + .15, null); sc.events.push({ t: tC, e: "catch" }); sc.carrier = tgt; sc.switchAt = tC;
            const td = play.td === off, drop = kind === "fumble", fx = drop ? cx : xEnd, inEz = td && depth > 0 && Math.abs(legal) > 50;
            const t = inEz ? (party(tgt, tC + .3, legal, cz, d, O.filter(a => a !== qb)), sc.events.push({ t: tC + .2, e: "td", x: legal, z: cz }), tC + .3)
              : carry(tgt, tC + .1, fx, zlim(cz + (Math.abs(fx - legal) < 2 ? 0 : -cz * .3 + (r() - .5) * 9)), d, D, O.filter(a => a !== qb), td);
            end = drop ? loose(t, fx, tgt.at(t).z) : t + (td ? 2.6 : .9);
          }
        }
      }
    } else if (kind === "punt" || kind === "kickoff") {
      const k = kind === "punt" ? by("P") : by("K"), kx = k.fx, land = xc == null ? xEnd : xc, touch = /touchback/i.test(txt), oob = /out of bounds/i.test(txt) && Math.abs(land - xEnd) < 6;
      const lz = oob ? (side || 1) * d * (W + .8) : zlim((side || (r() - .5) * 2) * 9), blocked = isBlocked(play);
      let tK;
      if (kind === "punt") { bring(x0, zb); fly(S, S + .6, [x0, .4, zb], [kx, 1, k.fz], .5, 1); held(S + .6, k); tK = S + 1.25; k.to(tK, kx + d * 2, k.fz); }
      else { bring(x0, 0); tK = S + .9; k.to(tK, x0 - d * .4, -.3); }
      k.pose(tK - .2, "kick"); k.pose(tK + .35, null); const from = kind === "punt" ? [kx + d * 2.6, 1, k.fz] : [x0, .2, 0];
      sc.events.push({ t: tK, e: "kick" }); sc.kicker = k; sc.stars.add(k); O.forEach(a => { if (a.role === "GN") a.fast = true; }); k.name = P.man || null;
      if (blocked) { fly(tK, tK + .5, from, [from[0] - d * 3, .2, from[2] + 2], 1.6, 0); end = loose(tK + .5, from[0] - d * 3, from[2] + 2); }
      else {
        const ret = D[0], dist = Math.abs(land - from[0]), tC = tK + (kind === "punt" ? clamp(dist / 14.5, .8, 4.3) : clamp(dist / 20, .8, 3.2));
        fly(tK, tC, from, [land, oob ? .2 : 1.6, lz], clamp(dist / (kind === "punt" ? 2.4 : 2.8), 2, 26), 1);
        O.forEach(a => { if (a === k) { a.to(tC, a.at(tK).x + d * 8, 0); return; } const p = a.at(S); a.hold(kind === "punt" && a.role !== "GN" ? tK : (kind === "punt" ? S : tC - .2)); a.to(tC + .2, p.x + d * (kind === "punt" ? (a.role === "GN" ? dist * .95 : dist * (.45 + .3 * r())) : 3), kind === "punt" && a.role === "GN" ? lz + Math.sign(p.z) * 3.5 : p.z * .85); });
        D.forEach(a => { if (a === ret) return; const p = a.at(S); a.hold(tK); if (kind === "punt") a.to(tC + .2, p.x + d * 10 * r(), p.z * .9); else a.hold(tC); });
        ret.k = ret.k.filter(q => q.t <= S); if (!/onside/i.test(txt)) ret.to(Math.max(tC - .4, S + .3), clamp(land, -59, 59), clamp(lz, -W, W));
        if (oob) { lie(tC, land, lz); sc.events.push({ t: tC, e: "miss" }); end = tC + 1; sc.watch = ret; }
        else if (/onside/i.test(txt) || (play.turnover && (!/FUMBLES/.test(txt) || /MUFFS/.test(txt)))) end = loose(tC, land, lz);
        else {
          held(tC, ret); ret.pose(tC - .35, "catch"); ret.pose(tC + .15, null); sc.carrier = ret; sc.switchAt = tC;
          const stay = touch || /fair catch/i.test(txt) || (!out && Math.abs(xEnd - land) < 1), td = play.td === dfn;
          if (play.turnover) { const xf = clamp(land - d * 15, -48, 48), t = carry(ret, tC + .1, xf, zlim(lz + (r() - .5) * 12), -d, O.filter(a => a !== k), D, false); end = loose(t, xf, ret.at(t).z); }
          else if (stay) { ret.hold(tC + .2); ret.pose(tC + .5, touch ? "knee" : null); end = tC + 1.3; }
          else end = carry(ret, tC + .1, xEnd, zlim(lz + (r() - .5) * 22), -d, O.filter(a => a !== k), D, td) + (td ? 2.6 : 1);
        }
      }
    } else if (kind === "field_goal") {
      const h = by("H"), k = by("K"), spot = [x0 - d * 7, .15, zb], t0 = S + .55, tK = S + 1.15, goal = d * 60;
      bring(x0, zb); fly(S, t0 - .1, [x0, .4, zb], [spot[0], .8, zb], .2, 1); ball.push({ t: t0 - .1, at: [spot[0], .3, zb] }); h.pose(S, "knee");
      k.hold(S + .55).to(tK, spot[0] - d * .5, zb - d * .3); k.pose(tK - .2, "kick"); k.pose(tK + .4, null); line(.2, tK + .8);
      sc.events.push({ t: tK, e: "kick" }); sc.kicker = k; sc.stars.add(k).add(h); k.name = P.man || null; sc.goal = goal;
      if (isBlocked(play)) { fly(tK, tK + .45, spot, [x0 + d * 1, .2, zb + 3], 2, 0); end = loose(tK + .45, x0 + d, zb + 3); }
      else {
        const dist = Math.abs(goal - spot[0]), t = tK + clamp(dist / 24, 1.1, 2.7), wide = (r() > .5 ? 1 : -1) * (4.6 + 3 * r()), short = /short/i.test(txt);
        if (!play.good && short) { fly(tK, t, spot, [goal - d * 3, .2, 1.5], dist / 4, 1); lie(t, goal - d * 3, 1.5); }
        else { fly(tK, t, spot, [goal, play.good ? 6.5 : 6, play.good ? (r() - .5) * 3 : wide], dist / 5, 1); const l = ball[ball.length - 1].to; fly(t, t + .8, l, [goal + d * 8, 1, l[2] * 1.4], 1, 1); lie(t + .8, goal + d * 8, l[2] * 1.4); }
        sc.events.push({ t, e: play.good ? "good" : "nogood" }); end = t + 1.6;
      }
    }
    // the officials keep up with the play; both arms go up for a score, and the flag comes from one of them
    function officials() {
      const off1 = sc.events.find(e => e.e === "out"), boo = sc.events.find(e => e.e === "nogood"), yes = sc.events.find(e => e.e === "td" || e.e === "good"), kick = kind === "kickoff" || kind === "punt";
      REFS.forEach(([role, u, v], i) => {
        const fx = clamp(px(kind === "field_goal" && role === "BJ" ? 200 : kick && role === "BJ" ? 66 : kick && i > 4 ? 40 : u), -61, 61), fz = kind === "field_goal" && role === "BJ" ? 5 : v, p = prev && prev.r && !cut ? prev.r[i] : null, a = new Actor(role, p ? p[0] : fx, p ? p[1] : fz);
        a.team = "r"; a.face = Math.atan2(x0 - fx, -fz) || 0; if (!still || !prev) a.to(set, fx, fz);
        if (!still) { a.hold(S + .6); const e = ballAt(sc, end, true), far = Math.max(0, Math.abs(e.x - fx) - (role === "BJ" ? 9 : 5)) * Math.sign(e.x - fx); a.to(end, clamp(fx + far, -61, 61), fz); if (yes && yes.t < end) a.pose(Math.max(yes.t + .3, S + 1), "signal"); else if (off1 && Math.abs(fz) > 26 && Math.sign(fz) === Math.sign(off1.z)) a.pose(off1.t + .2, "signal"); else if (boo) a.pose(boo.t + .3, "nogood"); }
        else if (kind === "penalty" && !i) { a.pose(.2, "point"); a.pose(1.8, null); }
        a.hold(sc.dur); sc.refs.push(a);
      });
    }
    // a ball on the ground: two players dive, the recovering team may run with it
    function loose(t, x, z) {
      const mine = (play.rec || recovers(play)) === off, team = mine ? O : D, other = mine ? D : O, dir = mine ? d : -d, bx = clamp(x + (r() - .5) * 5, -59, 59), bz = zlim(z + (r() - .5) * 6);
      const w = near(team, bx, bz, t, [sc.carrier])[0] || team[1], l = near(other, bx, bz, t, [sc.carrier])[0], wp = w.at(t), tR = t + Math.max(.95, Math.hypot(wp.x - bx, wp.z - bz) / 8.5);
      fly(t, t + .45, [x, 1, z], [bx * .6 + x * .4, .15, bz * .6 + z * .4], .9, 0); fly(t + .45, tR, [bx * .6 + x * .4, .15, bz * .6 + z * .4], [bx, .2, bz], .5, 0);
      sc.events.push({ t, e: "loose", blocked: isBlocked(play) });
      picked = true; w.stop(t).to(tR, bx, bz); if (l) { const zs = l.at(t).z >= bz ? 1 : -1; l.stop(t).to(tR + .1, bx, bz + zs * 1.25); l.pose(tR - .05, "tackle", dir * Math.PI / 2); }
      held(tR, w); sc.carrier = w; sc.switchAt = tR; w.name = kind === "fumble" ? P.by || null : null;
      const td = play.td === (mine ? off : dfn);
      if (Math.abs(xEnd - bx) < 1.5 && !td) { w.pose(tR - .1, "down", dir * Math.PI / 2); return tR + 1.2; }
      return carry(w, tR + .1, xEnd, zlim(bz + (r() - .5) * 8), dir, other, team, td) + (td ? 2.6 : 1);
    }
    if (play.safety) sc.events.push({ t: end - .6, e: "safety" });
    if (kind === "kneel" && sc.carrier) sc.carrier.name = P.man || null;
    sc.over = end; sc.dur = end + (still ? .2 : .55); all.forEach(a => a.hold(sc.dur));
    ball.sort((a, b) => a.t - b.t);
    for (const a of all) a.human(sc.stars.has(a) || a.fast ? 13 : 9.4);
    officials(); for (const a of sc.refs) a.human(9); sc.yaw0 = prev && prev.yaw ? [...prev.yaw.h, ...prev.yaw.a, ...prev.yaw.r] : null; settle(sc);
    return sc;
  }

  function ballAt(sc, t, raw) {
    let b = sc.ball[0]; for (const q of sc.ball) if (q.t <= t) b = q; else break;
    if (!b) return { x: 0, y: .15, z: 0 };
    if (b.held) { const p = raw ? b.held.raw(t) : b.held.at(t); return { x: p.x, y: 1.15, z: p.z, held: b.held }; }
    if (b.at) return { x: b.at[0], y: b.at[1], z: b.at[2] };
    const s = clamp((t - b.t) / (b.t1 - b.t), 0, 1), f = b.from, g = b.to;
    return { x: f[0] + (g[0] - f[0]) * s, y: f[1] + (g[1] - f[1]) * s + 4 * b.h * s * (1 - s), z: f[2] + (g[2] - f[2]) * s, fly: b, s };
  }
  const leftAt = (sc, t) => { const b = ballAt(sc, t), o = { off: sc.off, cast: { h: sc.actors.h.map(a => [a.role, a.plate, a.no]), a: sc.actors.a.map(a => [a.role, a.plate, a.no]) }, yaw: {}, ball: [clamp(b.x, -70, 70), clamp(b.z, -W - 2, W + 2)], zb: sc.still || sc.play.kind === "incomplete" || sc.play.kind === "spike" ? sc.zb : null }; for (const [k, l] of [["h", sc.actors.h], ["a", sc.actors.a], ["r", sc.refs]]) { const p = l.map(a => a.at(t)); o[k] = p.map(q => [q.x, q.z]); o.yaw[k] = p.map(q => q.yaw); } return o; };

  /* The tape as scenes: a touchdown is followed by its try. Each: {play, i (index in the tape), hs, as (score once it is over), try} */
  function scenes(plays, abbr, numbers) {
    const out = [], isQB = (team, name) => { const b = numbers && numbers[team], n = b && b.names && b.names[name]; return n != null && ((b.pos || {}).QB || []).includes(n); };
    plays.forEach((p, i) => {
      p = { ...p, rec: recovers(p, abbr), qbRun: p.kind === "run" && !!p.off && (/\bscrambles?\b/i.test(words(p)) || isQB(p.off, p.who)) };
      if (!p.td || !p.xp) { out.push({ play: p, i, hs: p.hs, as: p.as }); return; }
      const add = p.xp === "good" ? 1 : p.xp === "two" ? 2 : 0, h = p.td === "h";
      out.push({ play: p, i, hs: p.hs - (h ? add : 0), as: p.as - (h ? 0 : add) });
      const two = p.xp.startsWith("two"), y = two ? 98 : 85, at = v => h ? v : 100 - v, ok = add > 0;
      out.push({ i, hs: p.hs, as: p.as, try: true, play: { id: p.id + "x", q: p.q, clock: p.clock, off: p.td, kind: two ? "pass" : "field_goal", x0: at(y), x1: at(two ? (ok ? 100 : 98) : y),
        xc: two ? at(ok ? 102 : 101) : null, side: two ? 1 : 0, down: null, togo: null, good: ok, td: two && ok ? p.td : null, safety: false, turnover: false, xp: null, who: null, wp: p.wp, to: p.to, hs: p.hs, as: p.as,
        text: two ? (ok ? "Two-point try is good" : "Two-point try fails") : (ok ? "Extra point is good" : "Extra point is no good") } });
      if (two && !ok) out[out.length - 1].play.kind = "incomplete";
    });
    return out;
  }
  return { build, ballAt, leftAt, scenes, how, words, outOf, W };
})();
if (typeof module !== "undefined") module.exports = Plays;
