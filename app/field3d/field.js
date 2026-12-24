/* The 3D field: draws the scenes of plays.js in a night stadium, with a scoreboard, cameras, sound and a timeline.
   Talks to the page (app/pages/watch.py) through Streamlit's component messages; needs nothing from the internet. */
"use strict";
(() => {
  const $ = id => document.getElementById(id), T = THREE, clamp = (v, a, b) => Math.max(a, Math.min(b, v)), lerp = (a, b, s) => a + (b - a) * s;
  const send = (type, extra) => parent.postMessage({ isStreamlitMessage: true, type, ...extra }, "*");
  const note = t => { const x = document.createElement("span"); x.textContent = t; $("msg").replaceChildren(x); };
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  let gl;
  try { gl = new T.WebGLRenderer({ canvas: $("c"), antialias: true, powerPreference: "high-performance" }); }
  catch (e) {
    note("This window cannot show 3D graphics. Updating the graphics driver usually fixes it.");
    send("streamlit:componentReady", { apiVersion: 1 }); send("streamlit:setFrameHeight", { height: 220 }); return;
  }
  gl.toneMapping = T.ACESFilmicToneMapping; gl.toneMappingExposure = 1.15; gl.shadowMap.enabled = true; gl.shadowMap.type = T.PCFSoftShadowMap;
  let ratio = Math.min(devicePixelRatio || 1, 2); gl.setPixelRatio(ratio);
  const scene = new T.Scene(); scene.background = new T.Color(0x070b18); scene.fog = new T.Fog(0x070b18, 120, 330);
  const cam = new T.PerspectiveCamera(38, 16 / 9, .3, 600);

  // ---- light ----
  scene.add(new T.HemisphereLight(0xcfe0ff, 0x24402a, 1.5));
  const sun = new T.DirectionalLight(0xfff6e6, 2.5); sun.castShadow = true; sun.shadow.mapSize.set(2048, 2048);
  Object.assign(sun.shadow.camera, { left: -42, right: 42, top: 34, bottom: -34, near: 10, far: 150 }); sun.shadow.bias = -.0006; scene.add(sun, sun.target);

  // ---- grass, lines, numbers: painted once per game ----
  const hex = c => new T.Color(c);
  function text(g, s, x, y, size, color, rot = 0, font = "800") { g.save(); g.translate(x, y); g.rotate(rot); g.fillStyle = color; g.font = `${font} ${size}px "Arial Black", "Segoe UI", system-ui, sans-serif`; g.textAlign = "center"; g.textBaseline = "middle"; g.fillText(s, 0, 0); g.restore(); }
  function paintField(tp) {
    const k = 16, w = 132 * k, h = 66 * k, c = document.createElement("canvas"); c.width = w; c.height = h;
    const g = c.getContext("2d"), X = y => (y + 16) * k, Z = z => (z + 33) * k, top = Z(-26.65), bot = Z(26.65);
    g.fillStyle = "#1f5a2c"; g.fillRect(0, 0, w, h);
    for (let i = -2; i < 22; i++) { g.fillStyle = i % 2 ? "#2b7a3b" : "#256d34"; g.fillRect(X(i * 5), top, 5 * k, bot - top); }
    for (let i = 0; i < 26000; i++) { g.fillStyle = Math.random() > .5 ? "rgba(255,255,255,.035)" : "rgba(0,0,0,.05)"; g.fillRect(Math.random() * w, Math.random() * h, 2, 3); }
    const ez = (x, t) => { g.fillStyle = t.color; g.fillRect(X(x), top, 10 * k, bot - top); text(g, t.name.toUpperCase(), X(x + 5), Z(0), Math.min(7.2 * k, 44 * k / Math.max(4, t.name.length) * 1.25), t.ink, x < 0 ? -Math.PI / 2 : Math.PI / 2, "900"); };
    ez(-10, tp.home); ez(100, tp.away);
    g.fillStyle = "#f4f4f0"; const L = (x, z, a, b) => g.fillRect(x, z, a, b);
    for (let y = 0; y <= 100; y += 5) L(X(y) - 1.5, top, y % 100 ? 3 : 7, bot - top);
    for (let y = 1; y < 100; y++) if (y % 5) for (const z of [-26, -3.1, 2.4, 25.3]) L(X(y) - 1, Z(z), 2.4, .7 * k);
    g.lineWidth = 1.6 * k; g.strokeStyle = "#f4f4f0"; g.strokeRect(X(-10.8), Z(-27.5), 121.6 * k, 55 * k);
    for (let y = 10; y <= 90; y += 10) { const n = String(y > 50 ? 100 - y : y).split("").join("  "); text(g, n, X(y), Z(17.6), 2.6 * k, "#f4f4f0"); text(g, n, X(y), Z(-17.6), 2.6 * k, "#f4f4f0", Math.PI); }
    g.globalAlpha = .9; g.strokeStyle = "#f4f4f0"; g.lineWidth = 3; g.beginPath(); g.arc(X(50), Z(0), 5.4 * k, 0, 7); g.stroke(); g.globalAlpha = 1;   // GridSim's own mark at midfield
    text(g, "GRID", X(50), Z(-1.3), 2.7 * k, "#f4f4f0", 0, "900"); text(g, "SIM", X(50), Z(1.6), 2.7 * k, "#f4f4f0", 0, "900");
    const tx = new T.CanvasTexture(c); tx.colorSpace = T.SRGBColorSpace; tx.anisotropy = 8; return tx;
  }
  const turf = new T.Mesh(new T.PlaneGeometry(132, 66), new T.MeshStandardMaterial({ roughness: 1 })); turf.rotation.x = -Math.PI / 2; turf.receiveShadow = true; scene.add(turf);
  const apron = new T.Mesh(new T.PlaneGeometry(400, 400), new T.MeshLambertMaterial({ color: 0x10141d })); apron.rotation.x = -Math.PI / 2; apron.position.y = -.05; scene.add(apron);
  const strip = c => { const m = new T.Mesh(new T.PlaneGeometry(.35, 53.3), new T.MeshBasicMaterial({ color: c, transparent: true, opacity: .85, depthWrite: false })); m.rotation.x = -Math.PI / 2; m.position.y = .03; scene.add(m); return m; };
  const los = strip(0x3f8cff), first = strip(0xffd21f);

  // ---- goal posts, stands, lights ----
  const gold = new T.MeshStandardMaterial({ color: 0xffd42a, roughness: .4, emissive: 0x6b5200 });
  const bar = (r, l, x, y, z, rx) => { const m = new T.Mesh(new T.CylinderGeometry(r, r, l, 8), gold); m.position.set(x, y, z); if (rx) m.rotation.x = Math.PI / 2; m.castShadow = true; scene.add(m); };
  for (const s of [-1, 1]) { bar(.16, 3.4, s * 61.5, 1.7, 0); const a = new T.Mesh(new T.CylinderGeometry(.14, .14, 1.6, 8), gold); a.position.set(s * 60.75, 3.35, 0); a.rotation.z = Math.PI / 2; scene.add(a); bar(.11, 6.17, s * 60, 3.33, 0, true); bar(.08, 9, s * 60, 7.8, -3.08); bar(.08, 9, s * 60, 7.8, 3.08); }
  let crowd = null; const cheer = { value: 0 }, clock = { value: 0 };
  function paintCrowd(tp) {
    if (crowd) { scene.remove(crowd); crowd.dispose(); }
    const seats = [], rows = 22, add = (x, y, z) => { if (Math.random() < .97) seats.push([x + (Math.random() - .5) * .3, y, z + (Math.random() - .5) * .3]); };
    for (let r = 0; r < rows; r++) {
      const y = 2.4 + r * .95 + (r > 11 ? 2.5 : 0), o = 35 + r * 1.25 + (r > 11 ? 2 : 0);
      for (let x = -62; x <= 62; x += .82) { add(x, y, -o); add(x, y, o + 6); }
      for (let z = -32; z <= 32; z += .82) { add(-70 - r * 1.25 - (r > 11 ? 2 : 0), y, z); add(70 + r * 1.25 + (r > 11 ? 2 : 0), y, z); }
    }
    const mat = new T.MeshLambertMaterial();
    mat.onBeforeCompile = s => { s.uniforms.uC = cheer; s.uniforms.uT = clock; s.vertexShader = "uniform float uC; uniform float uT;\n" + s.vertexShader.replace("#include <begin_vertex>", "#include <begin_vertex>\n float ph = instanceMatrix[3][0] * 1.7 + instanceMatrix[3][2] * 2.3; transformed.y += abs(sin(uT * 7. + ph)) * uC * .75 + sin(uT * 1.3 + ph) * .05;"); };
    crowd = new T.InstancedMesh(new T.BoxGeometry(.62, 1.05, .5), mat, seats.length);
    const m = new T.Matrix4(), cs = [tp.home.color, tp.home.color, tp.home.color, tp.home.second, tp.home.second, "#d9d9d4", "#3a3f4c", "#59606e", tp.away.color].map(hex);
    seats.forEach((s, i) => { m.setPosition(...s); crowd.setMatrixAt(i, m); crowd.setColorAt(i, cs[Math.floor(Math.random() * cs.length)].clone().multiplyScalar(.45 + Math.random() * .4)); });
    crowd.frustumCulled = false; scene.add(crowd);
  }
  { const grey = new T.MeshLambertMaterial({ color: 0x1b2130 });
    const deck = (w, d, x, y, z, rx, rz) => { const m = new T.Mesh(new T.BoxGeometry(w, .5, d), grey); m.position.set(x, y, z); m.rotation.set(rx, 0, rz); scene.add(m); };
    deck(150, 38, 0, 12.4, -50, .69, 0); deck(150, 38, 0, 12.4, 56, -.69, 0); deck(38, 74, -84.5, 12.4, 0, 0, -.69); deck(38, 74, 84.5, 12.4, 0, 0, .69);
    const cv = document.createElement("canvas"); cv.width = cv.height = 64; const g = cv.getContext("2d"), gr = g.createRadialGradient(32, 32, 1, 32, 32, 32); gr.addColorStop(0, "rgba(255,255,255,1)"); gr.addColorStop(.25, "rgba(225,235,255,.5)"); gr.addColorStop(1, "rgba(200,220,255,0)"); g.fillStyle = gr; g.fillRect(0, 0, 64, 64);
    var glowMap = new T.CanvasTexture(cv);
    for (const [x, z] of [[-74, -66], [-26, -72], [26, -72], [74, -66], [-74, 72], [74, 72]]) {
      const p = new T.Mesh(new T.CylinderGeometry(.5, .7, 44, 6), grey); p.position.set(x, 22, z); scene.add(p);
      const s = new T.Sprite(new T.SpriteMaterial({ map: glowMap, blending: T.AdditiveBlending, depthWrite: false, fog: false })); s.position.set(x, 45, z); s.scale.set(26, 15, 1); scene.add(s);
    } }

  // ---- players ----
  const G = { torso: new T.CapsuleGeometry(.33, .5, 4, 10), pads: new T.CapsuleGeometry(.25, .56, 5, 12), hip: new T.SphereGeometry(.345, 14, 10), head: new T.SphereGeometry(.25, 14, 12), mask: new T.TorusGeometry(.17, .035, 6, 10, Math.PI), stripe: new T.TorusGeometry(.245, .03, 6, 18, Math.PI),
    leg: new T.CapsuleGeometry(.13, .56, 3, 8), arm: new T.CapsuleGeometry(.09, .46, 3, 8), shoe: new T.BoxGeometry(.17, .11, .34) };
  G.pads.rotateZ(Math.PI / 2); G.stripe.rotateY(Math.PI / 2); G.leg.translate(0, -.4, 0); G.arm.translate(0, -.3, 0); G.shoe.translate(0, -.82, .06);
  function figure() {
    const f = { root: new T.Group(), body: new T.Group(), m: {} }, mk = (k, mat, p, x, y, z) => { const o = new T.Mesh(G[k], mat); o.position.set(x, y, z); o.castShadow = true; p.add(o); return o; };
    for (const k of ["jersey", "pants", "helmet", "trim", "skin", "dark"]) f.m[k] = new T.MeshStandardMaterial({ roughness: k === "helmet" ? .25 : .8 });
    f.m.dark.color.set(0x17181c); f.root.add(f.body); f.body.position.y = .95;
    f.up = new T.Group(); f.body.add(f.up);
    mk("torso", f.m.jersey, f.up, 0, .5, 0); mk("pads", f.m.jersey, f.up, 0, .83, 0); mk("hip", f.m.pants, f.body, 0, .05, 0);
    f.head = new T.Group(); f.head.position.set(0, 1.22, .04); f.up.add(f.head); mk("head", f.m.helmet, f.head, 0, 0, 0); mk("stripe", f.m.trim, f.head, 0, .015, 0); const mm = mk("mask", f.m.trim, f.head, 0, -.07, .1); mm.rotation.x = Math.PI / 2;
    f.legs = [-.17, .17].map(x => { const o = new T.Group(); o.position.set(x, 0, 0); f.body.add(o); mk("leg", f.m.pants, o, 0, 0, 0); mk("shoe", f.m.dark, o, 0, 0, 0); return o; });
    f.arms = [-.5, .5].map(x => { const o = new T.Group(); o.position.set(x, .86, 0); f.up.add(o); mk("arm", f.m.skin, o, 0, 0, 0); return o; });
    f.ph = Math.random() * 6; f.yaw = 0; f.fall = 0; f.lean = 0; f.last = null; f.root.scale.setScalar(1.28); scene.add(f.root); return f;
  }
  const squad = { h: Array.from({ length: 11 }, figure), a: Array.from({ length: 11 }, figure) }, SKIN = ["#8d5a3a", "#5d3a26", "#c58c63", "#74482e", "#e0ac82", "#4a2e20"];
  function dress(tp) {
    for (const [k, t] of [["h", tp.home], ["a", tp.away]]) squad[k].forEach((f, i) => {
      f.m.jersey.color.set(k === "h" ? t.color : "#f1f1ee"); f.m.pants.color.set(k === "h" ? (t.second === "#FFFFFF" ? "#e8e8e4" : t.second) : t.color);
      f.m.helmet.color.set(t.color); f.m.trim.color.set(t.second); f.m.skin.color.set(SKIN[(i * 7 + (k === "h" ? 0 : 3)) % SKIN.length]);
    });
  }
  function poseFigure(f, a, t, dt, face, carrying) {
    const p = a.at(t), q = f.last || p, vx = dt > 0 ? (p.x - q.x) / dt : 0, vz = dt > 0 ? (p.z - q.z) / dt : 0, v = Math.min(Math.hypot(vx, vz), 14), pose = a.poseAt(t);
    f.last = { x: p.x, z: p.z }; f.root.position.set(p.x, 0, p.z);
    const back = v > .6 && (pose === "throw" || pose === "block"), want = v > .8 && !back && pose !== "cheer" ? Math.atan2(vx, vz) : face, e = Math.atan2(Math.sin(want - f.yaw), Math.cos(want - f.yaw));
    f.yaw += e * Math.min(1, dt * 10); f.ph += v * dt * 1.55; const sw = Math.min(1, v / 6), s = Math.sin(f.ph);
    const down = pose === "down" || pose === "tackle", low = pose === "crouch" ? 1 : pose === "ready" ? .35 : pose === "block" ? .3 : 0;
    f.fall += ((down ? 1 : 0) - f.fall) * Math.min(1, dt * 9); f.lean += ((pose === "crouch" ? 1.05 : low * .9 + sw * .28) - f.lean) * Math.min(1, dt * 9);
    f.root.rotation.set(0, f.yaw, 0); f.body.rotation.x = f.fall * 1.42; f.up.rotation.x = f.lean * (1 - f.fall); f.head.rotation.x = -f.lean * .75;
    let y = .95 - low * .18 - f.fall * .68 + Math.abs(s) * .05 * sw, l = s * .95 * sw, r = -l, la = [-l * .9, 0], ra = [l * .9, 0];
    if (pose === "crouch") { l = -.75; r = .35; la = [-.5, 0]; ra = [-1.05, 0]; }
    if (pose === "knee") { y = .55; l = -1.5; r = .9; la = ra = [-.9, 0]; }
    if (pose === "block") { la = [-1.45, .15]; ra = [-1.45, -.15]; }
    if (pose === "catch") { la = [-2.5, .2]; ra = [-2.5, -.2]; }
    if (pose === "throw") { ra = [-2.7 + Math.sin(t * 9) * .5, -.3]; la = [-1.2, .3]; }
    if (pose === "kick") { r = -1.5; l = .35; la = [.6, -.6]; ra = [-.8, .6]; }
    if (pose === "tackle") { la = [-2.4, .3]; ra = [-2.4, -.3]; }
    if (pose === "cheer") { y += Math.abs(Math.sin(t * 6 + f.ph)) * .5; la = [-2.9, -.35]; ra = [-2.9, .35]; l = r = 0; }
    if (carrying && !pose) ra = [-.95, .35];
    f.body.position.y = y; f.legs[0].rotation.x = l; f.legs[1].rotation.x = r; f.arms[0].rotation.set(la[0], 0, -.12 + la[1]); f.arms[1].rotation.set(ra[0], 0, .12 + ra[1]);
  }
  const ball = new T.Mesh(new T.SphereGeometry(.2, 14, 10), new T.MeshStandardMaterial({ color: 0x8a4a22, roughness: .6, emissive: 0x2a1204 })); ball.scale.set(.95, .95, 1.65); ball.castShadow = true; scene.add(ball);
  const trail = new T.Line(new T.BufferGeometry(), new T.LineBasicMaterial({ color: 0xffffff, transparent: true, opacity: .55 })); trail.frustumCulled = false; scene.add(trail);
  const ring = new T.Mesh(new T.TorusGeometry(.85, .07, 6, 28), new T.MeshBasicMaterial({ color: 0xffd21f })); ring.rotation.x = Math.PI / 2; ring.position.y = .06; scene.add(ring);
  const flag = new T.Mesh(new T.SphereGeometry(.22, 6, 5), new T.MeshBasicMaterial({ color: 0xffe600 })); flag.visible = false; scene.add(flag);
  // a name over the player with the ball
  const tagC = document.createElement("canvas"); tagC.width = 512; tagC.height = 96; const tagT = new T.CanvasTexture(tagC); tagT.colorSpace = T.SRGBColorSpace;
  const tag = new T.Sprite(new T.SpriteMaterial({ map: tagT, depthTest: false, transparent: true })); tag.visible = false; scene.add(tag); let tagName = null;
  function setTag(n, team) {
    if (n === tagName) return; tagName = n; if (!n) return; const g = tagC.getContext("2d"); g.clearRect(0, 0, 512, 96); g.font = "700 50px 'Segoe UI', system-ui, sans-serif";
    const w = Math.min(500, g.measureText(n).width + 44), x = 256 - w / 2; g.fillStyle = "rgba(8,10,18,.82)"; g.beginPath(); g.roundRect(x, 10, w, 74, 16); g.fill(); g.fillStyle = team.color; g.fillRect(x + 14, 76, w - 28, 6); g.fillStyle = "#fff"; g.textAlign = "center"; g.textBaseline = "middle"; g.fillText(n, 256, 46, 470); tagT.needsUpdate = true;
  }
  // fireworks and confetti: one pool of points
  const N = 900, sp = { p: new Float32Array(N * 3), v: new Float32Array(N * 3), c: new Float32Array(N * 3), life: new Float32Array(N), i: 0 };
  const sg = new T.BufferGeometry(); sg.setAttribute("position", new T.BufferAttribute(sp.p, 3)); sg.setAttribute("color", new T.BufferAttribute(sp.c, 3)); sp.p.fill(-99);
  const sparks = new T.Points(sg, new T.PointsMaterial({ size: 1.1, map: glowMap, vertexColors: true, transparent: true, blending: T.AdditiveBlending, depthWrite: false, fog: false })); sparks.frustumCulled = false; scene.add(sparks);
  function burst(x, y, z, colors, n = 110, pow = 13) { const cs = colors.map(hex); for (let k = 0; k < n; k++) { const i = sp.i = (sp.i + 1) % N, a = Math.random() * 6.28, b = Math.acos(2 * Math.random() - 1), v = pow * (.5 + Math.random() * .5), c = cs[k % cs.length]; sp.p.set([x, y, z], i * 3); sp.v.set([Math.sin(b) * Math.cos(a) * v, Math.cos(b) * v, Math.sin(b) * Math.sin(a) * v], i * 3); sp.c.set([c.r + .15, c.g + .15, c.b + .15], i * 3); sp.life[i] = 1.3 + Math.random() * .7; } }
  function stepSparks(dt) { for (let i = 0; i < N; i++) if (sp.life[i] > 0) { sp.life[i] -= dt; const j = i * 3; if (sp.life[i] <= 0) { sp.p[j + 1] = -99; continue; } sp.v[j + 1] -= 7 * dt; for (let c = 0; c < 3; c++) { sp.v[j + c] *= 1 - .9 * dt; sp.p[j + c] += sp.v[j + c] * dt; sp.c[j + c] *= 1 - .55 * dt; } } sg.attributes.position.needsUpdate = sg.attributes.color.needsUpdate = true; }

  // ---- sound: made here, no recordings ----
  const snd = { on: false, ctx: null };
  function soundOn(on) {
    snd.on = on; $("snd").textContent = on ? "🔊" : "🔇"; $("snd").classList.toggle("on", on);
    if (on && !snd.ctx) {
      const c = snd.ctx = new AudioContext(), b = c.createBuffer(1, c.sampleRate * 4, c.sampleRate), d = b.getChannelData(0); let l = 0;
      for (let i = 0; i < d.length; i++) { l = (l + .035 * (Math.random() * 2 - 1)) / 1.02; d[i] = l * 3; }
      const s = c.createBufferSource(); s.buffer = b; s.loop = true; const f = c.createBiquadFilter(); f.type = "bandpass"; f.frequency.value = 620; f.Q.value = .4; snd.g = c.createGain(); snd.g.gain.value = .12; s.connect(f).connect(snd.g).connect(c.destination); s.start();
    }
    if (snd.ctx) on ? snd.ctx.resume() : snd.ctx.suspend();
  }
  const roar = (lvl, sec) => { if (!snd.on) return; const g = snd.g.gain, n = snd.ctx.currentTime; g.cancelScheduledValues(n); g.setTargetAtTime(lvl, n, .15); g.setTargetAtTime(.12, n + sec, 1.1); };
  function whistle() { if (!snd.on) return; const c = snd.ctx, n = c.currentTime, g = c.createGain(); g.gain.setValueAtTime(0, n); g.gain.linearRampToValueAtTime(.05, n + .02); g.gain.setValueAtTime(.05, n + .28); g.gain.linearRampToValueAtTime(0, n + .36); g.connect(c.destination); for (const f of [2900, 3070]) { const o = c.createOscillator(); o.type = "triangle"; o.frequency.value = f; o.connect(g); o.start(n); o.stop(n + .4); } }
  function thud(v = .3) { if (!snd.on) return; const c = snd.ctx, n = c.currentTime, o = c.createOscillator(), g = c.createGain(); o.frequency.setValueAtTime(130, n); o.frequency.exponentialRampToValueAtTime(42, n + .13); g.gain.setValueAtTime(v, n); g.gain.exponentialRampToValueAtTime(.001, n + .2); o.connect(g).connect(c.destination); o.start(n); o.stop(n + .22); }

  // ---- the show ----
  const S = { tape: null, key: null, list: [], n: -1, far: -1, sc: null, t: 0, playing: true, speed: 1, cam: 0, fired: 0, wait: false, yaw: 0, pitch: 0, zoom: 1, callit: false, hits: 0, tries: 0, streak: 0, asked: null, shown: [0, 0] };
  const CAMS = ["TV", "Behind", "Sky", "Sideline"];
  const team = k => k === "h" ? S.tape.home : S.tape.away;
  const store = { get(k) { try { return localStorage.getItem("gs_field_" + k); } catch { return null; } }, set(k, v) { try { localStorage.setItem("gs_field_" + k, v); } catch { /* private window */ } } };

  function open(tp) {
    const fresh = S.key !== tp.key; S.tape = tp;
    if (fresh) {
      if (turf.material.map) turf.material.map.dispose(); turf.material.map = paintField(tp); turf.material.needsUpdate = true; paintCrowd(tp); dress(tp);
      $("bA").style.setProperty("--i", tp.away.ink); $("bH").style.setProperty("--i", tp.home.ink); $("bA").style.setProperty("--c", tp.away.color); $("bH").style.setProperty("--c", tp.home.color); $("bA").querySelector("b").textContent = tp.away.abbr; $("bH").querySelector("b").textContent = tp.home.abbr;
      Object.assign(S, { key: tp.key, n: -1, far: -1, sc: null, hits: 0, tries: 0, streak: 0, asked: null, wait: false, playing: true }); $("cap").innerHTML = "";
    }
    const before = S.list, was = fresh ? null : before[S.n]; S.list = Plays.scenes(tp.plays || [], { h: tp.home.abbr, a: tp.away.abbr });
    if (was) {                                                         // the feed may have added, changed or taken back plays: find our place again
      const at = new Map(S.list.map((e, i) => [e.play.id, i])); let i = S.n; while (i >= 0 && !at.has(before[i].play.id)) i--;
      const same = i === S.n, n = i < 0 ? -1 : at.get(before[i].play.id), now = S.list[n]; if (S.far >= 0) S.far = Math.max(n - 1, Math.min(S.far + n - S.n, S.list.length - 1));
      S.n = n; if (!same) { S.wait = true; if (n < 0) S.sc = null; }
      if (now && S.wait) { board(now.hs, now.as); if (!same || now.hs !== was.hs || now.as !== was.as || now.play.td !== was.play.td) say("Changed by the officials: " + (now.play.text || "")); else if (!tp.live) $("cap").replaceChildren(); }
    }
    const b = $("badge"); b.textContent = tp.live ? "● LIVE" : tp.mode === "sim" ? "SIMULATED GAME" : tp.mode === "live" ? (tp.final ? "FINAL" : "COMING UP") : "REPLAY"; b.className = tp.live ? "live" : "";
    timeline();
    if (!S.list.length) { note(tp.empty || "No plays yet. They show up here as soon as the game kicks off."); stage(null); return; }
    $("msg").textContent = "";
    if (S.n < 0) go(tp.live ? Math.max(0, S.list.length - 2) : recall(), true);      // (also when the page was open before kickoff)
    else if (S.wait && S.n < S.list.length - 1) { S.wait = false; go(S.n + 1); }
  }
  // where you were in the last few games, for when you leave the page and come back (forgotten when the window closes)
  const places = () => { try { return JSON.parse(sessionStorage.getItem("gs_places") || "{}"); } catch { return {}; } };
  function keep() { if (!S.tape || S.tape.live || S.n < 0) return; try { const p = places(); delete p[S.key]; p[S.key] = [S.n, S.far]; for (const k of Object.keys(p).slice(0, -8)) delete p[k]; sessionStorage.setItem("gs_places", JSON.stringify(p)); } catch { /* private window */ } }
  function recall() { const p = places()[S.key]; if (!p || p[0] >= S.list.length - 1) return 0; S.far = Math.min(p[1], S.list.length - 1); return p[0]; }
  function stage() { const d = S.tape; for (const [k, s] of [["h", -1], ["a", 1]]) squad[k].forEach((f, i) => f.root.position.set(s * (4 + (i % 4) * 2), 0, (i - 5) * 3)); ball.position.set(0, .15, 0); los.visible = first.visible = ring.visible = tag.visible = false; board(0, 0, d); }
  function board(h, a) {
    for (const [id, v, k] of [["bH", h, 0], ["bA", a, 1]]) { const el = $(id), em = el.querySelector("em"); if (S.shown[k] !== v) { em.textContent = v; if (v > S.shown[k]) { el.classList.remove("hit"); void el.offsetWidth; el.classList.add("hit"); } S.shown[k] = v; } }
  }
  const ORD = ["", "1st", "2nd", "3rd", "4th"], Q = q => q > 4 ? (q > 5 ? `${q - 4}OT` : "OT") : ORD[q] || "";
  function go(n, hard) {
    if (!S.list.length) return; n = clamp(n, 0, S.list.length - 1); const e = S.list[n], prev = !hard && S.sc && n === S.n + 1 ? Plays.leftAt(S.sc, S.sc.dur) : null;
    S.sc = Plays.build(e.play, prev); S.n = n; S.t = 0; S.fired = 0; S.asked = null; S.askedAt = -1; S.said = false; $("guess").hidden = true; trail.visible = false; flag.visible = false; tag.visible = false;
    if (S.sc.cut) { for (const k of ["h", "a"]) squad[k].forEach(f => { f.last = null; f.fall = 0; }); S.camCut = true; if (!calm) { $("fade").style.opacity = 1; setTimeout(() => $("fade").style.opacity = 0, 160); } }
    const p = e.play, b = n ? S.list[n - 1] : { hs: 0, as: 0 }; board(b.hs, b.as);
    $("bQ").textContent = Q(p.q); $("bC").textContent = p.clock || ""; $("bH").classList.toggle("ball", p.off === "h"); $("bA").classList.toggle("ball", p.off === "a");
    const goalTo = p.off && p.x0 != null && p.togo != null && p.togo >= (p.off === "h" ? 100 - p.x0 : p.x0), at = p.x0 == null ? "" : p.x0 === 50 ? "50" : (p.x0 < 50 ? S.tape.home.abbr : S.tape.away.abbr) + " " + Math.round(p.x0 < 50 ? p.x0 : 100 - p.x0);
    $("bD").textContent = p.down ? `${ORD[p.down]} & ${goalTo ? "goal" : p.togo} at ${at}` : e.try ? (p.kind === "field_goal" ? "Extra point" : "Two-point try") : p.kind === "kickoff" ? "Kickoff" : "";
    $("cap").innerHTML = ""; los.visible = !!(p.x0 != null && p.off); los.position.x = p.x0 - 50; first.visible = !!(p.down && p.togo && !goalTo); if (first.visible) first.position.x = p.x0 - 50 + (p.off === "h" ? 1 : -1) * p.togo;
    S.drawn = -1; spoil(); keep(); head(); buttons();
  }
  function say(txt) { const s = document.createElement("span"); s.textContent = txt; $("cap").replaceChildren(s); requestAnimationFrame(() => s.classList.add("on")); }
  function big(txt, small, color) { const b = $("big"); b.style.setProperty("--c", color || "#000"); b.children[0].textContent = txt; b.children[1].textContent = small || ""; b.classList.remove("on"); void b.offsetWidth; b.classList.add("on"); }
  function event(ev) {
    const e = S.list[S.n], p = e.play, home = k => k === "h";
    if (ev.e === "tackle") { thud(.35); whistle(); }
    if (ev.e === "kick") thud(.5);
    if (ev.e === "catch") roar(p.x1 != null && Math.abs(p.x1 - p.x0) > 19 ? .5 : .24, 1);
    if (ev.e === "pick") { big("INTERCEPTED", team(p.off === "h" ? "a" : "h").name + " ball", team(p.off === "h" ? "a" : "h").color); roar(.55, 2); }
    if (ev.e === "loose") { big(/block/i.test(p.text || "") ? "BLOCKED" : "FUMBLE", "", "#7a4b00"); roar(.5, 1.6); }
    if (ev.e === "flag") { flag.visible = true; flag.position.set(ev.x, .2, ev.z); whistle(); }
    if (ev.e === "good" || ev.e === "nogood") { board(e.hs, e.as); if (e.try) { if (ev.e === "nogood") big("NO GOOD", "", "#555"); } else ev.e === "good" ? (big("IT'S GOOD", p.who ? `${p.who}, ${Math.round((p.off === "h" ? 100 - p.x0 : p.x0) + 17)} yards` : "", team(p.off).color), cheering(p.off, .7)) : big("NO GOOD", "", "#555"); }
    if (ev.e === "safety") { big("SAFETY", "", "#7a0000"); board(e.hs, e.as); }
    if (ev.e === "td") {
      const t = team(p.td); board(e.hs, e.as); big(e.try ? "TWO POINTS" : "TOUCHDOWN", `${t.city} ${t.name}`, t.color); cheering(p.td, 1);
      if (!calm) for (let i = 0; i < (e.try ? 2 : 6); i++) setTimeout(() => burst(clamp(ev.x + (Math.random() - .5) * 46, -66, 66), 15 + Math.random() * 13, (Math.random() - .6) * 46, [t.color, t.second, "#ffffff"]), i * 260);
    }
  }
  function cheering(k, v) { cheer.value = Math.max(cheer.value, k === "h" ? v : v * .25); roar(k === "h" ? .95 : .4, 2.6); }

  // guess run or pass
  const callable = p => p.down && (["run", "pass", "incomplete", "sack", "interception", "fumble"].includes(p.kind) || (p.down === 4 && ["punt", "field_goal"].includes(p.kind)));
  function ask(p) {
    const g = $("guess"), last = p.down === 4, opts = last ? [["Go for it", "go"], ["Kick", "kick"]] : [["Run", "run"], ["Pass", "pass"]]; g.replaceChildren();
    opts.forEach(([l, v]) => { const b = document.createElement("button"); b.textContent = l; b.onclick = () => { S.asked = v; g.hidden = true; }; g.append(b); }); const s = document.createElement("span"); s.textContent = S.tries ? `${S.hits}/${S.tries}` : last ? "4th down!" : "Your call"; g.append(s); g.hidden = false;
  }
  function judge(p) {
    if (!S.asked) return; const kick = ["punt", "field_goal"].includes(p.kind), ans = p.down === 4 ? (kick ? "kick" : "go") : Plays.how(p) === "run" ? "run" : "pass", ok = ans === S.asked || (p.down !== 4 && /aborted/i.test(p.text || "")); S.asked = null;
    S.tries++; S.hits += ok; S.streak = ok ? S.streak + 1 : 0; return ok ? (S.streak > 2 ? `✔ ${S.streak} in a row! ` : "✔ Called it. ") : "✘ Fooled you. ";
  }

  // ---- cameras ----
  const eye = new T.Vector3(0, 30, 60), look = new T.Vector3(), wantE = new T.Vector3(), wantL = new T.Vector3();
  function camera(b, dt) {
    const sc = S.sc, p = sc ? sc.play : {}, d = sc ? sc.d : 1, mode = CAMS[S.cam], tall = innerWidth / Math.max(1, $("stage").clientHeight) < 1, far = (tall ? 1.35 : 1) * S.zoom;
    let bx = b.x, bz = b.z; const td = sc && p.td && S.t > sc.over - 2.4 && sc.carrier;
    if (mode === "TV" && td) { const q = sc.carrier.at(S.t), a = (S.t - sc.over) * .28, s = p.td === "h" ? 1 : -1; wantL.set(q.x, 3.7, q.z); wantE.set(q.x + s * Math.cos(a) * 12 * far, 3.2, q.z + Math.sin(a) * 9 * far + 2); }
    else if (mode === "TV" && sc && p.kind === "field_goal") { wantL.set(d * 60, 4.5, 0); wantE.set(sc.x0 - d * 24 * far, 9, 7); }
    else if (mode === "TV" && sc && p.kind === "kickoff" && S.t < sc.snap + 2) { wantL.set(sc.x0 + d * 26, 2, 0); wantE.set(sc.x0 - d * 20 * far, 12, 9); }
    else if (mode === "Behind") { const s = sc && sc.switchAt && S.t > sc.switchAt && !["pass", "fumble"].includes(p.kind) ? -d : d; wantL.set(bx + s * 11, 1, bz * .8); wantE.set(bx - s * 15 * far, 7.5 * far, bz * .75); }
    else if (mode === "Sky") { wantL.set(bx, 0, bz * .4); wantE.set(bx, 62 * far, bz * .4 + 17); }
    else if (mode === "Sideline") { wantL.set(bx + d * 2, 1.4, bz); wantE.set(bx - d * 5, 2.6, 27.5 * Math.sqrt(far)); }
    else { const u = b.fly ? 1.12 : 1; wantL.set(clamp(bx + d * 3, -54, 54), 1, bz * .35 - 1); wantE.set(clamp(bx * .93, -48, 48), 16.5 * far * u, 37 * far * u); }
    if (S.yaw || S.pitch) { wantE.sub(wantL); const r = wantE.length(), a = Math.atan2(wantE.x, wantE.z) + S.yaw, e = clamp(Math.asin(wantE.y / r) + S.pitch, .06, 1.5); wantE.set(Math.sin(a) * Math.cos(e) * r, Math.sin(e) * r, Math.cos(a) * Math.cos(e) * r).add(wantL); }
    const k = S.camCut ? 1 : 1 - Math.exp(-dt * 3.2); S.camCut = false; eye.lerp(wantE, k); look.lerp(wantL, S.camCut ? 1 : Math.min(1, k * 1.5)); cam.position.copy(eye); cam.lookAt(look);
    sun.position.set(look.x + 24, 62, look.z + 30); sun.target.position.set(look.x, 0, look.z);
  }

  // ---- every frame ----
  let last = 0, slow = 0, frames = 0;
  function draw(now) {
    requestAnimationFrame(draw); const real = Math.min(.1, (now - last) / 1000 || .016); last = now; if (document.hidden) return;
    frames++; if (frames > 20 && frames < 400) { slow = slow * .95 + real * .05; if (slow > .045 && gl.shadowMap.enabled) { gl.shadowMap.enabled = sun.castShadow = false; scene.traverse(o => { if (o.material) o.material.needsUpdate = true; }); slow = .02; } else if (slow > .045 && ratio > 1) { ratio = 1; gl.setPixelRatio(1); size(); slow = .02; } }
    clock.value += real; cheer.value = Math.max(0, cheer.value - real * .22);
    const sc = S.sc; let b = { x: 0, y: .15, z: 0 };
    if (sc && S.list[S.n]) {
      let dt = S.playing && !S.wait ? real * S.speed : 0; const e = S.list[S.n], p = e.play;
      // ask before anybody lines up: a punt formation would give the answer away
      const asking = S.callit && callable(p) && S.t < sc.snap && !S.asked && S.askedAt !== S.n; if (asking) { if ($("guess").hidden) ask(p); dt = 0; S.t = 0; }
      if (S.asked) S.askedAt = S.n; $("fade").classList.toggle("hold", asking && sc.cut && p.down === 4);
      S.t += dt; const t = Math.min(S.t, sc.dur);
      while (S.fired < sc.events.length && sc.events.sort((x, y) => x.t - y.t)[S.fired].t <= t) event(sc.events[S.fired++]);
      if (!S.said && t > (p.off && p.x0 != null && sc.events.length ? Math.max(sc.snap, sc.over - 1.1) : .15)) { S.said = true; spoil(); board(e.hs, e.as); say((judge(p) || "") + (p.text || "")); if (p.kind === "period" || p.kind === "end") big(p.kind === "end" ? "FINAL" : p.text && p.text.length < 26 ? p.text.toUpperCase() : "END OF THE QUARTER", `${S.tape.away.name} ${e.as}, ${S.tape.home.name} ${e.hs}`); }
      b = Plays.ballAt(sc, t); const swap = sc.switchAt && t >= sc.switchAt;
      for (const k of ["h", "a"]) sc.actors[k].forEach((a, i) => poseFigure(squad[k][i], a, t, dt || (S.playing ? 0 : 0), (k === (p.off || "h") ? sc.d : -sc.d) > 0 ? Math.PI / 2 : -Math.PI / 2, b.held === a));
      const c = b.held && t > sc.snap + .3 ? b.held : null; ring.visible = !!c && t < sc.over; if (c) { const q = c.at(t); ring.position.set(q.x, .06, q.z); }
      const n = c && (c.name || null) && (c !== sc.passer || !swap) ? c : !asking && t < sc.snap && sc.kicker && sc.kicker.name ? sc.kicker : null; if (n) { const q = n.at(t); setTag(n.name, team(n.team)); const s = clamp(eye.distanceTo(look) / 34, .5, 1.9); tag.position.set(q.x, 3.5 + s * .5, q.z); tag.scale.set(6.4 * s, 1.2 * s, 1); } tag.visible = !!n;
      if (b.fly && b.fly.h > .35) { const pts = [], f = b.fly; for (let i = 0; i <= 22; i++) { const s = b.s * i / 22; pts.push(f.from[0] + (f.to[0] - f.from[0]) * s, f.from[1] + (f.to[1] - f.from[1]) * s + 4 * f.h * s * (1 - s), f.from[2] + (f.to[2] - f.from[2]) * s); } trail.geometry.setAttribute("position", new T.Float32BufferAttribute(pts, 3)); trail.visible = true; } else trail.visible = false;
      ball.position.set(b.x, b.y, b.z);
      if (b.held) { const k = b.held.team, f = squad[k][sc.actors[k].indexOf(b.held)]; if (f) { const h = f.fall > .5 ? .45 : 1.62, th = b.held.poseAt(t) === "throw"; ball.position.set(b.x + Math.cos(f.yaw) * .42 + Math.sin(f.yaw) * (th ? 0 : .3), th ? 2.9 : h, b.z - Math.sin(f.yaw) * .42 + Math.cos(f.yaw) * (th ? 0 : .3)); ball.rotation.set(0, f.yaw, 0); } }
      else if (b.fly) { ball.rotation.set(b.fly.spin ? (sc.kicker ? -t * 13 : -.4 + b.s * .8) : t * 9, Math.atan2(b.fly.to[0] - b.fly.from[0], b.fly.to[2] - b.fly.from[2]), 0); }
      if (S.t >= sc.dur && dt) { if (S.n < S.list.length - 1) go(S.n + 1); else if (!S.wait) { S.wait = true; if (S.tape.live) say("Waiting for the next play…"); buttons(); } }
      if (frames % 6 === 0) head();
    }
    stepSparks(real); camera(b, real); gl.render(scene, cam);
  }

  // ---- timeline: the home team's win chance through the game, scores as dots ----
  function timeline() {
    const L = S.list, n = Math.max(1, L.length), c = S.tape, wp = $("wp"); let lastW = .5, d = "", marks = ""; const X = i => 1000 * (i + .5) / n;
    L.forEach((e, i) => { if (e.play.wp != null) lastW = e.play.wp; d += `${i ? "L" : "M"}${X(i).toFixed(1)} ${(100 - 100 * lastW).toFixed(1)}`; const b = i ? L[i - 1] : { hs: 0, as: 0 }, up = e.hs > b.hs ? "home" : e.as > b.as ? "away" : null; if (up && !e.try) marks += `<i style="left:${100 * (i + .5) / n}%;top:${up === "home" ? 4 : 28}px;background:${c[up].color}" title="${c[up].abbr}"></i>`; });
    wp.innerHTML = L.length ? `<rect width="1000" height="100" fill="${c.home.color}" opacity=".55"/><path d="M0 0${d.replace("M", "L")}L1000 ${(100 - 100 * lastW).toFixed(1)}L1000 0Z" fill="${c.away.color}" opacity=".9"/><path d="${d}" fill="none" stroke="#fff" stroke-width="1.6" vector-effect="non-scaling-stroke"/><path d="M0 50H1000" stroke="#fff" stroke-dasharray="4 6" opacity=".35" vector-effect="non-scaling-stroke"/>` : "";
    $("marks").innerHTML = marks; S.drawn = -1; spoil();
  }
  function spoil() {                                                   // what has not been watched yet stays hidden: no spoilers
    const n = Math.max(1, S.list.length), now = S.said ? S.n : S.n - 1; if (now > S.far) S.far = now; const k = S.far + 1, key = k + "/" + now; if (S.drawn === key) return; S.drawn = key; const s = 100 * (1 - k / n); $("wp").style.clipPath = `inset(0 ${s}% 0 0)`;
    for (const m of $("marks").children) m.style.visibility = parseFloat(m.style.left) <= 100 - s ? "visible" : "hidden";
    let w = null; for (let i = Math.min(now, n - 1); i >= 0 && w == null; i--) if (S.list[i]) w = S.list[i].play.wp;
    const h = w == null || w >= .5; document.querySelector("#tl .l").textContent = w == null ? "" : `Win chance: ${(h ? S.tape.home : S.tape.away).abbr} ${Math.round(100 * (h ? w : 1 - w))}%`;
  }
  const head = () => { const n = Math.max(1, S.list.length); $("head").style.left = 100 * (S.n + .5 + clamp(S.sc ? S.t / S.sc.dur - .5 : 0, -.5, .5) * .98) / n + "%"; };
  function buttons() { const done = S.wait && !S.tape.live; $("play").textContent = done ? "↺" : S.playing && !S.wait ? "⏸" : S.wait ? "⏸" : "▶"; $("speed").textContent = S.speed + "×"; $("score").textContent = behind() ? "Go live" : "Next score"; $("cam").textContent = "Camera: " + CAMS[S.cam]; $("callit").classList.toggle("on", S.callit); }
  const behind = () => S.tape && S.tape.live && S.n < S.list.length - 2;
  const jump = n => { S.wait = false; $("big").classList.remove("on"); go(n, true); buttons(); };
  $("play").onclick = () => { if (S.wait) return S.tape.live ? 0 : (S.playing = true, jump(0)); S.playing = !S.playing; buttons(); };
  $("prev").onclick = () => jump(S.t > 2.5 ? S.n : S.n - 1); $("next").onclick = () => S.n < S.list.length - 1 && jump(S.n + 1);
  $("score").onclick = () => { if (behind()) { S.playing = true; return jump(S.list.length - 1); } for (let i = S.n + 1; i < S.list.length; i++) { const a = S.list[i], b = S.list[i - 1]; if (!a.try && (a.hs !== b.hs || a.as !== b.as)) { S.playing = true; return jump(i); } } say(S.tape.live ? "No later score yet" : "No more scores in this game"); };
  $("speed").onclick = () => { S.speed = { 1: 2, 2: 4, 4: .5, .5: 1 }[S.speed]; buttons(); };
  $("cam").onclick = () => { S.cam = (S.cam + 1) % CAMS.length; S.yaw = S.pitch = 0; S.zoom = 1; store.set("cam", S.cam); buttons(); };
  $("callit").onclick = () => { S.callit = !S.callit; $("guess").hidden = true; buttons(); }; $("snd").onclick = () => soundOn(!snd.on);
  $("full").onclick = () => { if (document.fullscreenElement) document.exitFullscreen(); else document.documentElement.requestFullscreen?.().catch(() => { $("full").hidden = true; }); };
  if (!document.fullscreenEnabled) $("full").hidden = true;
  addEventListener("keydown", e => { const k = { " ": "play", ArrowLeft: "prev", ArrowRight: "next", c: "cam", f: "full", s: "score" }[e.key]; if (k && !(e.key === " " && e.target.tagName === "BUTTON")) { e.preventDefault(); $(k).click(); } });
  { const tl = $("tl"), to = e => { const r = tl.getBoundingClientRect(), n = Math.floor(clamp((e.clientX - r.left) / r.width, 0, .9999) * S.list.length); if (n !== S.n) jump(n); }; let on = false;
    tl.onpointerdown = e => { on = true; tl.setPointerCapture(e.pointerId); to(e); }; tl.onpointermove = e => on && to(e); tl.onpointerup = tl.onpointercancel = () => on = false; }
  { const c = $("c"); let q = null; c.onpointerdown = e => { q = [e.clientX, e.clientY]; c.setPointerCapture(e.pointerId); }; c.onpointermove = e => { if (!q) return; S.yaw -= (e.clientX - q[0]) * .006; S.pitch = clamp(S.pitch + (e.clientY - q[1]) * .004, -1.2, 1.2); q = [e.clientX, e.clientY]; }; c.onpointerup = c.onpointercancel = () => q = null;
    c.ondblclick = () => { S.yaw = S.pitch = 0; S.zoom = 1; }; c.addEventListener("wheel", e => { if (!document.fullscreenElement && !e.ctrlKey) return; e.preventDefault(); S.zoom = clamp(S.zoom * (1 + e.deltaY * .001), .45, 2); }, { passive: false }); }

  let hgt = 0;
  function size() {
    const w = $("stage").clientWidth, h = $("stage").clientHeight; if (w && h) { gl.setSize(w, h, false); cam.aspect = w / h; cam.fov = w / h < 1 ? 52 : 38; cam.updateProjectionMatrix(); }
    if (!document.fullscreenElement) { const want = Math.round(clamp(innerWidth * .54, 420, 700) + 100); if (Math.abs(want - hgt) > 4) { hgt = want; send("streamlit:setFrameHeight", { height: want }); } }
  }
  new ResizeObserver(size).observe($("stage")); addEventListener("resize", size);
  addEventListener("message", e => { const m = e.data; if (!m || m.type !== "streamlit:render" || !m.args || !m.args.tape) return; try { open(m.args.tape); buttons(); } catch (err) { console.error(err); note("This game could not be shown (" + err.message + ")."); } });
  S.cam = +(store.get("cam") || 0) % CAMS.length || 0; buttons(); send("streamlit:componentReady", { apiVersion: 1 }); size(); requestAnimationFrame(draw);
  window.__field = { S, go: n => jump(n), seek: t => { S.t = t; }, squad, cam, gl };                              // for the tests
})();
