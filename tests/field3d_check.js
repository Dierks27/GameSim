/* Run by tests/test_watch_page.py (node): every scene of a tape must be playable. Prints one JSON line. */
const fs = require("fs"), path = require("path"), P = require(path.join(__dirname, "..", "app", "field3d", "plays.js"));
const tape = JSON.parse(fs.readFileSync(process.argv[2], "utf8")), bad = [], say = (s, m) => bad.length < 20 && bad.push(`${s.play.id} ${s.play.kind}: ${m}`);
let prev = null, secs = 0, moments = 0, crowded = 0, inside = 0, fastest = 0; const S = P.scenes(tape.plays);
for (const s of S) {
  const sc = P.build(s.play, prev), n = sc.actors.h.length + sc.actors.a.length; secs += sc.dur;
  if (n !== 22) say(s, `${n} players`);
  if (!(sc.dur > .3 && sc.dur < 25)) say(s, `takes ${sc.dur} s`);
  let last = null;
  for (let t = 0; t <= sc.dur; t += .05) {
    const b = P.ballAt(sc, t);
    if (![b.x, b.y, b.z].every(Number.isFinite) || Math.abs(b.x) > 75 || b.y < -.1 || b.y > 45) { say(s, `ball at ${b.x},${b.y},${b.z}`); break; }
    if (last && t > sc.snap + .1 && Math.hypot(b.x - last.x, b.z - last.z) > 4.5) say(s, `ball jumps at ${t.toFixed(2)} (${last.x.toFixed(1)} to ${b.x.toFixed(1)})`);
    last = b;
    for (const k of ["h", "a"]) for (const a of sc.actors[k]) { const p = a.at(t); if (!Number.isFinite(p.x + p.z) || Math.abs(p.x) > 68 || Math.abs(p.z) > 30) { say(s, `${a.role} at ${p.x},${p.z}`); t = 99; break; } }
  }
  // everybody has room (a tackle is contact, not one man inside the other), and nobody is faster than people are
  const A = sc.actors.h.concat(sc.actors.a), was = []; if (sc.refs.length !== 7) say(s, `${sc.refs.length} officials`);
  for (let t = 0; t <= sc.dur; t += .05) {
    const q = A.map(a => a.at(t)); let near = 9; moments++; for (let i = 0; i < 22; i++) for (let j = i + 1; j < 22; j++) near = Math.min(near, Math.hypot(q[i].x - q[j].x, q[i].z - q[j].z));
    if (near < 1.1) crowded++; if (near < .75) inside++; if (t > .06) q.forEach((a, i) => { fastest = Math.max(fastest, Math.hypot(a.x - was[i].x, a.z - was[i].z) / .05); }); q.forEach((a, i) => was[i] = a);
  }
  const p = s.play, live = P.ballAt(sc, sc.over - .3);                 // the ball ends where the tape says it does
  if (p.off && p.x1 != null && ["run", "pass", "sack"].includes(p.kind) && !p.td && Math.abs(live.x + 50 - p.x1) > 1.6) say(s, `ends at ${(live.x + 50).toFixed(1)}, not ${p.x1}`);
  if (p.td && !s.try && !sc.events.some(e => e.e === "td")) say(s, "touchdown without a touchdown");
  prev = P.leftAt(sc, sc.dur);
}
console.log(JSON.stringify({ scenes: S.length, minutes: +(secs / 60).toFixed(1), crowded: +(100 * crowded / moments).toFixed(2), inside: +(100 * inside / moments).toFixed(2), fastest: +fastest.toFixed(1), bad }));
