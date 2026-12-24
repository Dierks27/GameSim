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
  const OFF = [["QB", -5, 0], ["RB", -5.6, 2.6], ["C", -.6, 0], ["LG", -.8, -1.7], ["RG", -.8, 1.7], ["LT", -1.1, -3.5], ["RT", -1.1, 3.5],
    ["TE", -1, 5.4], ["WL", -.8, -19], ["SL", -1.6, -10.5], ["WR", -.8, 19]];
  const DEF = [["DE", 1, -4.6], ["DT", .9, -1.3], ["DT", .9, 1.4], ["DE", 1, 4.8], ["LB", 4.6, -2.8], ["LB", 4.6, 3], ["CB", 6, -18.5],
    ["CB", 6, 18.5], ["NB", 5, -10], ["S", 13, -7], ["S", 13, 8]];
  const KO_KICK = [["K", -7, 0]].concat([-22, -17, -12, -7, -2.5, 2.5, 7, 12, 17, 22].map(v => ["KC", 25, v]));
  const KO_REC = [["KR", 62, -5], ["KR", 60, 9]].concat([-20, -14, -8, -3, 3, 8, 14, 20, -11].map((v, i) => ["KB", i < 7 ? 30 : 34, v]));
  const PUNT = [["P", -14, 0], ["PP", -6, 1.5]].concat([0, -1.6, 1.6, -3.2, 3.2, -5, 5, -20, 20].map((v, i) => [i > 6 ? "GN" : "OL", -.8, v]));
  const PUNT_D = [["PR", 45, 0]].concat([-5.5, -3.5, -1.2, 1.2, 3.5, 5.5].map(v => ["DL", .9, v]), [["LB", 7, -3], ["LB", 7, 4], ["CB", 3, -20], ["CB", 3, 20]]);
  const FG = [["H", -7, .4], ["K", -9.4, -2.6]].concat([0, -1.4, 1.4, -2.8, 2.8, -4.2, 4.2, -5.6, 5.6].map(v => ["OL", -.6, v]));
  const FG_D = [-6.6, -5, -3.4, -2, -.7, .7, 2, 3.4, 5, 6.6].map(v => ["DL", .8, v]).concat([["S", 9, 0]]);

  // ---- tracks: way points over time, joined smoothly and never overshooting ----
  class Actor {
    constructor(role, x, z) { this.role = role; this.k = [{ t: 0, x, z }]; this.poses = []; this.name = null; }
    to(t, x, z) { const l = this.k[this.k.length - 1]; this.k.push({ t: Math.max(t, l.t + .05), x: clamp(x, -63, 63), z: clamp(z, -W - 1.5, W + 1.5) }); return this; }
    hold(t) { const l = this.k[this.k.length - 1]; if (t > l.t) this.k.push({ t, x: l.x, z: l.z }); return this; }
    pose(t, p) { this.poses.push({ t, p }); return this; }
    at(t) {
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
    poseAt(t) { let r = null; for (const p of this.poses) if (p.t <= t) r = p.p; else break; return r; }
    end() { return this.k[this.k.length - 1]; }
  }

  // who took part, from the tape's short line ("Mahomes to Kelce", "Jones sacks DeVito", "Reed picks off Cousins", ...)
  function people(p) {
    const w = p.who || ""; let m;
    if ((m = /^(.+?) (?:sacks|picks off) (.+)$/.exec(w))) return { by: m[1], qb: m[2] };
    if ((m = /^(.+?) fumbles, (.+?) recovers?$/.exec(w))) return { man: m[1], by: m[2] };
    if ((m = /^(.+?) to (.+)$/.exec(w))) return { qb: m[1], man: m[2] };
    return /^[A-Z]{2,3}$/.test(w) ? {} : { man: w || null, qb: w || null };          // (a team's letters: nobody in particular)
  }
  // how a play that ended in a fumble had started
  function how(p) {
    const t = p.text || ""; if (p.kind !== "fumble") return p.kind;
    if (/sacked|aborted/i.test(t)) return "sack"; if (/\bpass\b/i.test(t)) return "pass";
    return p.xc != null && p.x0 != null && (p.xc - p.x0) * (p.off === "h" ? 1 : -1) < -3 ? "sack" : "run";
  }
  // the team that ends up with a loose ball
  function recovers(p, abbr) {
    if (p.td) return p.td; const o = p.off || "h", d = o === "h" ? "a" : "h", t = p.text || "", kick = ["punt", "kickoff", "field_goal"].includes(p.kind);
    const m = [...t.matchAll(/recovered by ([A-Z]{2,3})\b/gi)].pop(), who = m && abbr && (m[1] === abbr.h ? "h" : m[1] === abbr.a ? "a" : null);
    return who || (/MUFFS catch, and recovers/.test(t) ? d : kick ? (p.turnover ? o : d) : p.turnover ? d : o);
  }

  /* prev: {h: [[x, z] * 11], a: [...]} where everybody was left, or null for a cut */
  function build(play, prev) {
    const r = rng(play.id), off = play.off || "h", dfn = off === "h" ? "a" : "h", d = off === "h" ? 1 : -1;
    const X = y => y - 50, kind = play.kind;
    const still = ["timeout", "period", "end", "note", "penalty"].includes(kind) || play.x0 == null;
    const x0 = X(play.x0 == null ? 50 : play.x0), xEnd = X(play.x1 == null ? (play.x0 == null ? 50 : play.x0) : play.x1);
    const start = how(play), P = people(play), xc = play.xc == null ? null : X(play.xc), side = play.side || 0;
    const kicking = kind === "kickoff" ? [KO_KICK, KO_REC] : kind === "punt" ? [PUNT, PUNT_D] : kind === "field_goal" ? [FG, FG_D] : [OFF, DEF];
    const zb = kicking[0] === OFF ? [-3, 0, 3][Math.floor(r() * 3)] : 0;
    const px = u => x0 + d * u, pz = v => zb + d * v;
    let far = 0, n = 0;
    const place = (form, team) => form.map(([role, u, v], i) => {
      const fx = clamp(px(u), -59, 59), fz = clamp(pz(v), -W + .5, W - .5), p = prev && prev[team] && prev[team][i];
      if (p) { far += Math.hypot(p[0] - fx, p[1] - fz); n++; }
      const a = new Actor(role, p ? p[0] : fx, p ? p[1] : fz); a.fx = fx; a.fz = fz; a.team = team; return a;
    });
    const O = place(kicking[0], off), D = place(kicking[1], dfn), all = O.concat(D);
    const cut = !prev || n < 22 || far / 22 > 15;
    const set = still && prev ? .1 : cut ? .7 : clamp(far / 22 / 6, 1, 2.2), S = set + (still ? 0 : .75);   // S = the snap
    for (const a of all) {
      if (cut) a.k = [{ t: 0, x: a.fx, z: a.fz }]; else if (!still || !prev) a.to(set * (.8 + .2 * r()), a.fx, a.fz);
      if (!still) { a.hold(S); if (/^(C|LG|RG|LT|RT|OL|DE|DT|DL)$/.test(a.role)) a.pose(set * .95, "crouch"); else a.pose(set * .95, "ready"); a.pose(S, null); }
    }
    const by = role => O.find(a => a.role === role) || O[0];
    const ball = [], sc = { play, actors: { [off]: O, [dfn]: D }, ball, snap: S, d, x0, cut, events: [], carrier: null };
    const held = (t0, a) => ball.push({ t: t0, held: a });
    const fly = (t0, t1, from, to, h, spin) => ball.push({ t: t0, t1, from, to, h, spin });
    const lie = (t0, x, z) => ball.push({ t: t0, at: [x, .15, z] });
    const near = (list, x, z, t, skip = []) => list.filter(a => !skip.includes(a)).map(a => { const p = a.at(t); return [Math.hypot(p.x - x, p.z - z), a]; }).sort((p, q) => p[0] - q[0]).map(p => p[1]);
    const zlim = z => clamp(z, -W + 1.2, W - 1.2);

    // the carrier runs from where he is at t0 to (x, z); dir = the way his team attacks. Returns when he gets there.
    const carry = (a, t0, x, z, dir, chasers, friends, td) => {
      const p = a.at(t0), dist = Math.abs(x - p.x), tx = td ? x + dir * 4.5 : x; z = zlim(z);
      const t1 = t0 + Math.max(.55, (dist + Math.abs(z - p.z) * .55) / 8.3) + (td ? .5 : 0);
      a.hold(t0); const bends = dist > 9 ? Math.min(4, Math.floor(dist / 9)) : 0;
      for (let i = 1; i <= bends; i++) { const s = i / (bends + 1); a.to(t0 + (t1 - t0) * s, p.x + (tx - p.x) * s, zlim(p.z + (z - p.z) * s + (r() - .5) * 5)); }
      a.to(t1, tx, z);
      const order = near(chasers, x, z, t0);
      order.forEach((c, i) => {
        const q = c.at(t0); c.hold(t0);
        if (!td && i < 3) {
          const ang = r() * 6.3, dt = i * .14; c.to(t0 + (t1 - t0) * .55, q.x + (x - q.x) * .5, q.z + (z - q.z) * .55 + (r() - .5) * 2);
          c.to(t1 + dt, x + Math.cos(ang) * .75 + dir * .5, z + Math.sin(ang) * .75); if (i < 2) c.pose(t1 + dt - .12, "tackle");
        } else { const s = td ? (i < 3 ? .93 : .5 + .35 * r()) : .3 + .4 * r(); c.to(t1 + (td ? .2 : 0), q.x + (x - q.x) * s, q.z + (z - q.z) * s * .8 + (r() - .5) * 3); }
      });
      for (const f of friends) if (f !== a) { const q = f.at(t0); f.hold(t0); const s = .2 + .5 * r(); f.to(t1 + .2, q.x + (x - q.x) * s, q.z + (z - q.z) * s * .5); }
      sc.events.push({ t: t1, e: td ? "td" : "tackle", x: tx, z });
      if (td) {
        a.pose(t1 + .15, "cheer"); near(friends, tx, z, t1, [a]).slice(0, 4).forEach((f, i) => { const g = i * 1.57 + .6; f.to(t1 + 1.1 + .15 * i, tx + Math.cos(g) * 1.7, z + Math.sin(g) * 1.7); f.pose(t1 + 1.2 + .15 * i, "cheer"); });
      } else a.pose(t1, "down");
      return t1;
    };
    // linemen: the pocket on a pass, a push on a run
    const line = (push, until) => {
      const ol = O.filter(a => /^(C|LG|RG|LT|RT|OL)$/.test(a.role) || (push > 0 && a.role === "TE")), dl = D.filter(a => /^(DE|DT|DL)$/.test(a.role));
      ol.forEach((a, i) => { const e = a.at(S); a.pose(S + .1, "block"); a.to(S + .7, e.x + d * (push > 0 ? .5 : -1.1), e.z); a.to(until, e.x + d * (push + (r() - .5)), e.z + (r() - .5) * 1.4); });
      dl.forEach((a, i) => { const e = a.at(S); a.pose(S + .1, "block"); a.to(S + .7, e.x + d * (push > 0 ? .2 : -.9), e.z); a.to(until, e.x + d * (push - .2 + (r() - .5)), e.z + (r() - .5) * 1.6); });
    };
    let end = S + 1;                                                     // when the play is over

    if (still) {
      end = kind === "penalty" ? 2.6 : kind === "timeout" ? 1.8 : kind === "note" ? 1.6 : 3;
      lie(0, x0, zb);
      if (kind === "penalty") sc.events.push({ t: .5, e: "flag", x: x0 + d * (2 + 4 * r()), z: zb + (r() - .5) * 14 });
    } else if (kind === "run" || kind === "kneel" || start === "run") {
      const qb = by("QB"), rb = by("RB"), q = qb.at(S), sneak = kind === "kneel";
      lie(0, x0, zb); fly(S, S + .28, [x0, .4, zb], [q.x, 1.1, q.z], .3, 0); held(S + .28, qb);
      if (sneak) { qb.to(S + .8, q.x - d * .6, q.z); qb.pose(S + .8, "knee"); end = S + 1.4; sc.carrier = qb; }
      else {
        const hole = pz(side * (1.5 + 5.5 * r())), t1 = S + .75;
        line(1.4, S + 1.9); rb.to(t1, x0 - d * 4.6, zb + d * .9); qb.to(t1, x0 - d * 4.4, zb); qb.to(t1 + 1.4, x0 - d * 7, zb - d * 3 * (side || 1));
        for (const a of O) if (/^(WL|SL|WR)$/.test(a.role)) a.to(S + 1.6, a.fx + d * 5, a.fz * .93);
        for (const a of D) if (/^(LB|S|CB|NB)$/.test(a.role)) { const p = a.at(S); a.to(S + .55, p.x + d * .4, p.z); a.to(S + 1.35, p.x - d * (a.role === "LB" ? 2 : .5), p.z + (hole - p.z) * (a.role === "LB" ? .6 : .2)); }
        held(t1, rb); sc.carrier = rb;
        rb.name = P.man || null; const drop = kind === "fumble", xr = drop && xc != null ? xc : xEnd, behind = (xr - x0) * d < 1.2, t2 = behind ? t1 + .05 : S + 1.45;
        if (!behind) rb.to(t2, x0 + d * .4, hole); 
        const td = !drop && play.td === off, t = carry(rb, t2, xr, hole + d * side * 4 * r() + (r() - .5) * 5, d, D, O.filter(a => a !== qb), td);
        end = drop ? loose(t, xr, rb.at(t).z) : t + (td ? 2.6 : .9);
      }
    } else if (["pass", "incomplete", "interception", "sack", "spike", "fumble"].includes(kind)) {
      const qb = by("QB"), q = qb.at(S);
      lie(0, x0, zb); fly(S, S + .3, [x0, .4, zb], [q.x, 1.2, q.z], .3, 0); held(S + .3, qb); sc.carrier = qb;
      if (kind === "spike") { qb.to(S + .5, q.x, q.z); fly(S + .55, S + .8, [q.x, 1.8, q.z], [q.x + d * 1.2, .15, q.z], .1, 1); lie(S + .8, q.x + d * 1.2, q.z); end = S + 1.4; }
      else {
        const cx = xc == null ? xEnd : xc, depth = (cx - x0) * d;
        const tT = S + clamp(1.5 + depth * .045, 1.35, 2.9), rush = tT + .9;
        line(-2.6, rush); qb.to(S + 1.1, x0 - d * 7.6, zb); 
        const cands = O.filter(a => /^(WL|SL|WR|TE|RB)$/.test(a.role)), cz = zlim(pz(side ? side * (6 + 13 * r()) : (r() - .5) * 8));
        const cover = { WL: 6, SL: 8, WR: 7, TE: 5, RB: 4 };
        const routes = who => { for (const a of cands) {
          if (a === who) continue; const deep = 6 + 13 * r(), cutz = (r() - .5) * 14, s = a.role === "RB" ? .35 : 1;
          a.to(S + 1.3, a.fx + d * deep * .7 * s, a.fz + (r() - .5) * 2); a.to(tT + 1, a.fx + d * deep * s, zlim(a.fz + cutz));
          const c = D[cover[a.role]]; if (c) { c.to(S + 1.3, a.fx + d * (deep * .7 * s + 2.6), a.fz * .97); c.to(tT + 1, a.fx + d * (deep * s + 1.8), zlim(a.fz + cutz * .8)); } }
          for (const c of [D[9], D[10]]) { const p = c.at(S); c.to(tT, p.x + d * 4, p.z * .9); } };
        qb.name = P.qb || null;
        if (start === "sack") {
          qb.name = P.qb || P.man || null; routes(null); const lost = clamp(xEnd, Math.min(x0 - d * 8, x0 + d * 3), Math.max(x0 - d * 8, x0 + d * 3)), sx = kind === "sack" ? xEnd : xc == null ? lost : xc, sz = zb + (r() - .5) * 6, t = S + 2.5;
          qb.to(S + 1.9, x0 - d * 7.8, zb + (r() - .5) * 3); qb.to(t, sx, sz); qb.pose(t, "down");
          near(D, sx, sz, S + 1).slice(0, 2).forEach((c, i) => { c.k = c.k.filter(k => k.t <= S + .75); c.to(t + i * .15, sx + d * .8, sz + (i ? .7 : -.4)); c.pose(t + i * .15 - .15, "tackle"); });
          sc.events.push({ t, e: "tackle", x: sx, z: sz }); end = t + 1;
          if (kind === "fumble") end = loose(t, sx, sz);
        } else {
          const want = depth < 3 ? ["RB", "SL", "TE"] : depth > 18 ? ["WL", "WR", "SL"] : ["SL", "TE", "WL", "WR"];
          const tgt = cands.filter(a => want.includes(a.role)).sort((a, b) => Math.abs(a.fz - cz) - Math.abs(b.fz - cz))[0];
          routes(tgt); const f = qb.at(tT), dist = Math.hypot(cx - f.x, cz - f.z), tC = tT + clamp(dist / 23, .35, 2.4), hgt = clamp(dist * dist / 130, .4, 9);
          const legal = clamp(cx, -59, 59), brk = clamp(depth * .65, -2, 40);
          tgt.to(S + (tC - S) * .62, tgt.fx + d * Math.max(brk, .5), tgt.fz + (cz - tgt.fz) * .3); tgt.to(tC, legal, cz);
          const db = D[cover[tgt.role]] || D[4], p = db.at(S); db.to(S + (tC - S) * .62, p.x + d * Math.max(brk - 3, 0), p.z + (cz - p.z) * .4);
          qb.pose(tT - .45, "throw"); qb.pose(tT + .35, null); qb.hold(tT + .3);
          sc.passer = qb; const to = kind === "fumble" ? (/ to (?:[A-Z][A-Za-z]{0,2}\.\s?)?([A-Z][\w'’-]+)/.exec(play.text || "") || [])[1] : P.man !== P.qb ? P.man : null; tgt.name = to || null; if (kind === "fumble") qb.name = null;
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
            const t = inEz ? (tgt.pose(tC + .4, "cheer"), sc.events.push({ t: tC + .2, e: "td", x: legal, z: cz }), tC + .3)
              : carry(tgt, tC + .1, fx, zlim(cz + (Math.abs(fx - legal) < 2 ? 0 : -cz * .3 + (r() - .5) * 9)), d, D, O.filter(a => a !== qb), td);
            end = drop ? loose(t, fx, tgt.at(t).z) : t + (td ? 2.6 : .9);
          }
        }
      }
    } else if (kind === "punt" || kind === "kickoff") {
      const k = kind === "punt" ? by("P") : by("K"), kx = k.fx, land = xc == null ? xEnd : xc, touch = /touchback/i.test(play.text || ""), oob = /out of bounds/i.test(play.text || "") && Math.abs(land - xEnd) < 6;
      const lz = oob ? (side || 1) * d * (W + .8) : zlim((side || (r() - .5) * 2) * 9), blocked = kind === "punt" && /block/i.test(play.text || "");
      let tK;
      if (kind === "punt") { lie(0, x0, zb); fly(S, S + .6, [x0, .4, zb], [kx, 1, k.fz], .5, 1); held(S + .6, k); tK = S + 1.25; k.to(tK, kx + d * 2, k.fz); }
      else { lie(0, x0, 0); tK = S + .9; k.to(tK, x0 - d * .4, -.3); }
      k.pose(tK - .2, "kick"); k.pose(tK + .35, null); const from = kind === "punt" ? [kx + d * 2.6, 1, k.fz] : [x0, .2, 0];
      sc.events.push({ t: tK, e: "kick" }); sc.kicker = k; k.name = P.man || null;
      if (blocked) { fly(tK, tK + .5, from, [from[0] - d * 3, .2, from[2] + 2], 1.6, 0); end = loose(tK + .5, from[0] - d * 3, from[2] + 2); }
      else {
        const ret = D[0], dist = Math.abs(land - from[0]), tC = tK + clamp(dist / 20, .8, 3.2);
        fly(tK, tC, from, [land, oob ? .2 : 1.6, lz], clamp(dist / 2.8, 2, 22), 1);
        O.forEach(a => { if (a === k) { a.to(tC, a.at(tK).x + d * 8, 0); return; } const p = a.at(S); a.hold(kind === "punt" && a.role !== "GN" ? tK : (kind === "punt" ? S : tC - .2)); a.to(tC + .2, p.x + d * (kind === "punt" ? (a.role === "GN" ? Math.min(dist * .82, 34) : 13) : 3), p.z * .85); });
        D.forEach(a => { if (a === ret) return; const p = a.at(S); a.hold(tK); if (kind === "punt") a.to(tC + .2, p.x + d * 10 * r(), p.z * .9); else a.hold(tC); });
        ret.k = ret.k.filter(q => q.t <= S); ret.to(Math.max(tC - .4, S + .3), clamp(land, -59, 59), clamp(lz, -W, W));
        if (oob) { lie(tC, land, lz); sc.events.push({ t: tC, e: "miss" }); end = tC + 1; sc.watch = ret; }
        else if (/onside/i.test(play.text || "") || (play.turnover && (!/FUMBLES/.test(play.text || "") || /MUFFS/.test(play.text || "")))) end = loose(tC, land, lz);
        else {
          held(tC, ret); ret.pose(tC - .35, "catch"); ret.pose(tC + .15, null); sc.carrier = ret; sc.switchAt = tC;
          const stay = touch || /fair catch/i.test(play.text || "") || Math.abs(xEnd - land) < 1, td = play.td === dfn;
          if (play.turnover) { const xf = clamp(land - d * 15, -48, 48), t = carry(ret, tC + .1, xf, zlim(lz + (r() - .5) * 12), -d, O.filter(a => a !== k), D, false); end = loose(t, xf, ret.at(t).z); }
          else if (stay) { ret.hold(tC + .2); ret.pose(tC + .5, touch ? "knee" : null); end = tC + 1.3; }
          else end = carry(ret, tC + .1, xEnd, zlim(lz + (r() - .5) * 22), -d, O.filter(a => a !== k), D, td) + (td ? 2.6 : 1);
        }
      }
    } else if (kind === "field_goal") {
      const h = by("H"), k = by("K"), spot = [x0 - d * 7, .15, zb], t0 = S + .55, tK = S + 1.15, goal = d * 60;
      lie(0, x0, zb); fly(S, t0 - .1, [x0, .4, zb], [spot[0], .8, zb], .2, 1); ball.push({ t: t0 - .1, at: [spot[0], .3, zb] }); h.pose(S, "knee");
      k.hold(S + .55).to(tK, spot[0] - d * .5, zb - d * .3); k.pose(tK - .2, "kick"); k.pose(tK + .4, null); line(.2, tK + .8);
      sc.events.push({ t: tK, e: "kick" }); sc.kicker = k; k.name = P.man || null; sc.goal = goal;
      if (!play.good && /block/i.test(play.text || "")) { fly(tK, tK + .45, spot, [x0 + d * 1, .2, zb + 3], 2, 0); end = loose(tK + .45, x0 + d, zb + 3); }
      else {
        const dist = Math.abs(goal - spot[0]), t = tK + clamp(dist / 24, 1.1, 2.7), wide = (r() > .5 ? 1 : -1) * (4.6 + 3 * r()), short = /short/i.test(play.text || "");
        if (!play.good && short) { fly(tK, t, spot, [goal - d * 3, .2, 1.5], dist / 4, 1); lie(t, goal - d * 3, 1.5); }
        else { fly(tK, t, spot, [goal, play.good ? 6.5 : 6, play.good ? (r() - .5) * 3 : wide], dist / 5, 1); const l = ball[ball.length - 1].to; fly(t, t + .8, l, [goal + d * 8, 1, l[2] * 1.4], 1, 1); lie(t + .8, goal + d * 8, l[2] * 1.4); }
        sc.events.push({ t, e: play.good ? "good" : "nogood" }); end = t + 1.6;
      }
    }
    // a ball on the ground: two players dive, the recovering team may run with it
    function loose(t, x, z) {
      const mine = (play.rec || recovers(play)) === off, team = mine ? O : D, other = mine ? D : O, dir = mine ? d : -d, bx = clamp(x + (r() - .5) * 5, -59, 59), bz = zlim(z + (r() - .5) * 6), tR = t + .95;
      fly(t, t + .45, [x, 1, z], [bx * .6 + x * .4, .15, bz * .6 + z * .4], .9, 0); fly(t + .45, tR, [bx * .6 + x * .4, .15, bz * .6 + z * .4], [bx, .2, bz], .5, 0);
      sc.events.push({ t, e: "loose" });
      const w = near(team, bx, bz, t, [sc.carrier])[0] || team[1], l = near(other, bx, bz, t, [sc.carrier])[0];
      w.hold(t).to(tR, bx, bz); if (l) { l.hold(t).to(tR + .15, bx + 1, bz + .6); l.pose(tR, "tackle"); }
      held(tR, w); sc.carrier = w; sc.switchAt = tR; w.name = kind === "fumble" ? P.by || null : null;
      const td = play.td === (mine ? off : dfn);
      if (Math.abs(xEnd - bx) < 1.5 && !td) { w.pose(tR, "down"); return tR + 1.2; }
      return carry(w, tR + .1, xEnd, zlim(bz + (r() - .5) * 8), dir, other, team, td) + (td ? 2.6 : 1);
    }
    if (play.safety) sc.events.push({ t: end - .6, e: "safety" });
    if (kind === "kneel" && sc.carrier) sc.carrier.name = P.man || null;
    sc.over = end; sc.dur = end + (still ? .2 : .55); all.forEach(a => a.hold(sc.dur));
    ball.sort((a, b) => a.t - b.t);
    return sc;
  }

  function ballAt(sc, t) {
    let b = sc.ball[0]; for (const q of sc.ball) if (q.t <= t) b = q; else break;
    if (!b) return { x: 0, y: .15, z: 0 };
    if (b.held) { const p = b.held.at(t); return { x: p.x, y: 1.15, z: p.z, held: b.held }; }
    if (b.at) return { x: b.at[0], y: b.at[1], z: b.at[2] };
    const s = clamp((t - b.t) / (b.t1 - b.t), 0, 1), f = b.from, g = b.to;
    return { x: f[0] + (g[0] - f[0]) * s, y: f[1] + (g[1] - f[1]) * s + 4 * b.h * s * (1 - s), z: f[2] + (g[2] - f[2]) * s, fly: b, s };
  }
  const leftAt = (sc, t) => { const o = {}; for (const k of ["h", "a"]) o[k] = sc.actors[k].map(a => { const p = a.at(t); return [p.x, p.z]; }); return o; };

  /* The tape as scenes: a touchdown is followed by its try. Each: {play, i (index in the tape), hs, as (score once it is over), try} */
  function scenes(plays, abbr) {
    const out = [];
    plays.forEach((p, i) => {
      p = { ...p, rec: recovers(p, abbr) };
      if (!p.td || !p.xp) { out.push({ play: p, i, hs: p.hs, as: p.as }); return; }
      const add = p.xp === "good" ? 1 : p.xp === "two" ? 2 : 0, h = p.td === "h";
      out.push({ play: p, i, hs: p.hs - (h ? add : 0), as: p.as - (h ? 0 : add) });
      const two = p.xp.startsWith("two"), y = two ? 98 : 85, at = v => h ? v : 100 - v, ok = add > 0;
      out.push({ i, hs: p.hs, as: p.as, try: true, play: { id: p.id + "x", q: p.q, clock: p.clock, off: p.td, kind: two ? "pass" : "field_goal", x0: at(y), x1: at(two ? (ok ? 100 : 98) : y),
        xc: two ? at(ok ? 102 : 101) : null, side: two ? 1 : 0, down: null, togo: null, good: ok, td: two && ok ? p.td : null, safety: false, turnover: false, xp: null, who: null, wp: p.wp, hs: p.hs, as: p.as,
        text: two ? (ok ? "Two-point try is good" : "Two-point try fails") : (ok ? "Extra point is good" : "Extra point is no good") } });
      if (two && !ok) out[out.length - 1].play.kind = "incomplete";
    });
    return out;
  }
  return { build, ballAt, leftAt, scenes, how, W };
})();
if (typeof module !== "undefined") module.exports = Plays;
