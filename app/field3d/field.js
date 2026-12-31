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
  const hemi = new T.HemisphereLight(0xcfe0ff, 0x24402a, 1.5); scene.add(hemi);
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
  let crowd = null, heads = null, few = false; const cheer = { value: 0 }, clock = { value: 0 }, wave = { value: 0 }, waveOn = { value: 0 };
  function paintCrowd(tp) {
    for (const c of [crowd, heads]) if (c) { scene.remove(c); c.dispose(); c.geometry.dispose(); c.material.dispose(); }
    const seats = [], rows = 22, add = (x, y, z) => { if (Math.random() < .97) seats.push([x + (Math.random() - .5) * .3, y, z + (Math.random() - .5) * .3]); };
    for (let r = 0; r < rows; r++) {
      const y = 2.4 + r * .95 + (r > 11 ? 2.5 : 0), o = 35 + r * 1.25 + (r > 11 ? 2 : 0);
      for (let x = -62; x <= 62; x += .82) { add(x, y, -o); add(x, y, o + 6); }
      for (let z = -32; z <= 32; z += .82) { add(-70 - r * 1.25 - (r > 11 ? 2 : 0), y, z); add(70 + r * 1.25 + (r > 11 ? 2 : 0), y, z); }
    }
    // everybody sways a little, jumps for a score, and stands up when the wave comes round
    const mat = () => { const m = new T.MeshLambertMaterial(); m.onBeforeCompile = s => { Object.assign(s.uniforms, { uC: cheer, uT: clock, uW: wave, uO: waveOn }); s.vertexShader = "uniform float uC, uT, uW, uO;\n" + s.vertexShader.replace("#include <begin_vertex>", "#include <begin_vertex>\n float sx = instanceMatrix[3][0], sz = instanceMatrix[3][2], ph = sx * 1.7 + sz * 2.3, wa = mod(atan(sz, sx) - uW + 9.42478, 6.28319) - 3.14159; transformed.y += abs(sin(uT * 7. + ph)) * uC * .75 + sin(uT * 1.3 + ph) * .05 + exp(-wa * wa * 9.) * uO * 1.15;"); }; return m; };
    crowd = new T.InstancedMesh(new T.CylinderGeometry(.22, .33, 1, 6, 1).translate(0, -.02, 0), mat(), seats.length); heads = new T.InstancedMesh(new T.SphereGeometry(.21, 5, 4).translate(0, .66, 0), mat(), seats.length);
    const m = new T.Matrix4(), tones = ["#8d5a3a", "#5d3a26", "#c58c63", "#74482e", "#e0ac82", "#e8bd98"].map(hex), cs = [tp.home.color, tp.home.color, tp.home.color, tp.home.second, tp.home.second, "#d9d9d4", "#3a3f4c", "#59606e", tp.away.color].map(hex);
    seats.forEach((s, i) => { m.setPosition(...s); crowd.setMatrixAt(i, m); crowd.setColorAt(i, cs[Math.floor(Math.random() * cs.length)].clone().multiplyScalar(.45 + Math.random() * .4)); heads.setMatrixAt(i, m); heads.setColorAt(i, (Math.random() < .3 ? cs[i % cs.length] : tones[i % 6]).clone().multiplyScalar(.6 + Math.random() * .25)); });
    crowd.frustumCulled = heads.frustumCulled = false; heads.visible = !few; scene.add(crowd, heads);
  }
  { const grey = new T.MeshLambertMaterial({ color: 0x1b2130 });
    const deck = (w, d, x, y, z, rx, rz) => { const m = new T.Mesh(new T.BoxGeometry(w, .5, d), grey); m.position.set(x, y, z); m.rotation.set(rx, 0, rz); scene.add(m); };
    deck(150, 38, 0, 12.4, -50, .69, 0); deck(150, 38, 0, 12.4, 56, -.69, 0); deck(38, 74, -84.5, 12.4, 0, 0, -.69); deck(38, 74, 84.5, 12.4, 0, 0, .69);
    const cv = document.createElement("canvas"); cv.width = cv.height = 64; const g = cv.getContext("2d"), gr = g.createRadialGradient(32, 32, 1, 32, 32, 32); gr.addColorStop(0, "rgba(255,255,255,1)"); gr.addColorStop(.25, "rgba(225,235,255,.5)"); gr.addColorStop(1, "rgba(200,220,255,0)"); g.fillStyle = gr; g.fillRect(0, 0, 64, 64);
    var glowMap = new T.CanvasTexture(cv), glows = [];
    for (const [x, z] of [[-74, -66], [-26, -72], [26, -72], [74, -66], [-74, 72], [74, 72]]) {
      const p = new T.Mesh(new T.CylinderGeometry(.5, .7, 44, 6), grey); p.position.set(x, 22, z); scene.add(p);
      const s = new T.Sprite(new T.SpriteMaterial({ map: glowMap, blending: T.AdditiveBlending, depthWrite: false, fog: false })); s.position.set(x, 45, z); s.scale.set(26, 15, 1); scene.add(s); glows.push(s);
    } }
  // ---- the building: boards around the field, the big screens, pylons, the first-down sticks ----
  const canvas = (w, h) => { const c = document.createElement("canvas"); c.width = w; c.height = h; const t = new T.CanvasTexture(c); t.colorSpace = T.SRGBColorSpace; return [c.getContext("2d"), t, w, h]; };
  const ribbon = canvas(2048, 64), screen = canvas(1024, 512); ribbon[1].wrapS = 1000;                   // (three.js: repeat)
  ribbon[1].repeat.x = 2;
  { const m = new T.MeshBasicMaterial({ map: ribbon[1], fog: false }), put = (w, x, z, ry) => { const q = new T.Mesh(new T.PlaneGeometry(w, 1.5), m); q.position.set(x, 1.25, z); q.rotation.y = ry; scene.add(q); }; put(138, 0, -33.6, 0); put(138, 0, 39.4, Math.PI); put(73, -69, 3, Math.PI / 2); put(73, 69, 3, -Math.PI / 2);
    const f = new T.MeshLambertMaterial({ color: 0x14171f }), sm = new T.MeshBasicMaterial({ map: screen[1], fog: false }), big = (x, y, z, ry, w) => { const g = new T.Group(), a = new T.Mesh(new T.PlaneGeometry(w, w / 2), sm), b = new T.Mesh(new T.BoxGeometry(w + 1.6, w / 2 + 1.6, .8), f); b.position.z = -.5; g.add(a, b); for (const k of [-.36, .36]) { const leg = new T.Mesh(new T.CylinderGeometry(.45, .45, 26, 6), f); leg.position.set(w * k, -w / 4 - 13, -1); g.add(leg); } g.position.set(x, y, z); g.rotation.y = ry; scene.add(g); };
    big(-103, 37, 3, Math.PI / 2, 40); big(103, 37, 3, -Math.PI / 2, 40); big(0, 35.5, -71, 0, 34);
    const or = new T.MeshLambertMaterial({ color: 0xff6a13, emissive: 0x401500 }); for (const x of [-60, -50, 50, 60]) for (const z of [-26.9, 26.9]) { const q = new T.Mesh(new T.BoxGeometry(.18, .5, .18), or); q.position.set(x, .25, z); scene.add(q); }
    const pad = new T.MeshLambertMaterial({ color: 0xffffff }); var pads = [-1, 1].map(k => { const q = new T.Mesh(new T.CylinderGeometry(.36, .36, 2.1, 12), pad.clone()); q.position.set(k * 61.5, 1.05, 0); scene.add(q); return q; });
    var sticks = [0, 1, 2].map(i => { const g = new T.Group(), q = new T.Mesh(new T.CylinderGeometry(.05, .05, 2.4, 6), or), h = new T.Mesh(i ? new T.CylinderGeometry(.24, .24, .06, 14) : new T.BoxGeometry(.5, .62, .06), i ? or : new T.MeshLambertMaterial({ color: 0x15161a })); q.position.y = 1.2; h.position.y = 2.45; if (i) h.rotation.x = Math.PI / 2; g.add(q, h); g.visible = false; scene.add(g); return g; }); }
  let screenKey = "";
  function showScreen(l1, l2, color) {
    S.screen = [l1, l2, color];
    const t = S.tape; if (!t) return; const [h, a] = S.shown, k = [t.key, h, a, l1, l2, S.lit].join("|"), to = JSON.parse(S.lit || "null"); if (k === screenKey) return; screenKey = k; const [g, tx, w, H2] = screen; g.fillStyle = "#05070d"; g.fillRect(0, 0, w, H2);
    [[t.away, a, 0], [t.home, h, w / 2]].forEach(([q, v, x]) => { g.fillStyle = q.color; g.fillRect(x, 0, w / 2, 300); text(g, q.abbr, x + 135, 150, 118, q.ink, 0, "900"); text(g, String(v), x + 390, 158, 190, q.ink, 0, "900"); if (to) for (let i = 0; i < 3; i++) { g.globalAlpha = i < to[x ? 0 : 1] ? 1 : .22; g.fillStyle = q.ink === "#FFFFFF" ? "#ffd84d" : q.ink; g.fillRect(x + 48 + i * 62, 238, 50, 16); g.globalAlpha = 1; } });
    if (color) { g.fillStyle = color; g.fillRect(0, 300, w, 212); } const fit = (q, y, max) => { let z = max; g.font = `900 ${z}px "Arial Black", "Segoe UI", sans-serif`; while (z > 24 && g.measureText(q).width > w * .94) { z -= 4; g.font = `900 ${z}px "Arial Black", "Segoe UI", sans-serif`; } text(g, q, w / 2, y, z, "#fff", 0, "900"); };
    fit(l1 || "", l2 ? 372 : 406, 104); if (l2) fit(l2, 460, 60); tx.needsUpdate = true;
  }
  function board2(msg, t) { const [g, tx, w, h] = ribbon; g.fillStyle = t.color; g.fillRect(0, 0, w, h); g.fillStyle = t.second; g.fillRect(0, 0, w, 5); g.fillRect(0, h - 5, w, 5); const n = 4; for (let i = 0; i < n; i++) text(g, msg, (i + .5) * w / n, h / 2 + 2, Math.min(38, 760 / msg.length), t.ink, 0, "900"); tx.needsUpdate = true; }
  function arena(tp) {
    board2(`${tp.home.city} ${tp.home.name}`.toUpperCase(), tp.home); pads.forEach((q, i) => q.material.color.set((i ? tp.away : tp.home).color)); screenKey = "";
    const [g, tx, w, h] = canvas(512, 328); g.fillStyle = tp.home.color; g.fillRect(0, 0, w, h); g.fillStyle = tp.home.second; g.fillRect(0, 0, w, 26); g.fillRect(0, h - 26, w, 26); text(g, tp.home.abbr, w / 2, h / 2 + 6, 190, tp.home.ink, 0, "900"); if (bigFlag.material.map) bigFlag.material.map.dispose(); bigFlag.material.map = tx; bigFlag.material.needsUpdate = true;
  }
  // ---- the sky: by the hour of the kickoff, or whatever you pick. Rain and snow fall around the camera ----
  const SKIES = ["Auto", "Day", "Sunset", "Night", "Rain", "Snow"], LOOKS = { Day: [0x8fc1ec, 1.9, 0xfffbe9, 3.1, [38, 60, 26], 0, .95], Sunset: [0xc9744f, 1.45, 0xffb36b, 3.0, [-58, 26, 20], .55, 1.02], Night: [0x070b18, 1.5, 0xfff6e6, 2.5, [24, 62, 30], 1, 1.15], Rain: [0x3c4654, 1.7, 0xdfe8f4, 1.3, [10, 66, 20], .8, 1.05], Snow: [0x98a5b5, 2.0, 0xf2f6ff, 1.6, [14, 64, 22], .7, .98] };
  const FALL = 1500, fp = new Float32Array(FALL * 6), fg = new T.BufferGeometry(); fg.setAttribute("position", new T.BufferAttribute(fp, 3)); for (let i = 0; i < FALL; i++) fp.set([(Math.random() - .5) * 90, Math.random() * 40, (Math.random() - .5) * 90], i * 6);
  const rain = new T.LineSegments(fg, new T.LineBasicMaterial({ color: 0xbcd0e6, transparent: true, opacity: .42, fog: false })), sg2 = new T.BufferGeometry(), sp2 = new Float32Array(FALL * 3); sg2.setAttribute("position", new T.BufferAttribute(sp2, 3)); for (let i = 0; i < FALL; i++) sp2.set([(Math.random() - .5) * 90, Math.random() * 40, (Math.random() - .5) * 90], i * 3);
  const flakes = new T.Points(sg2, new T.PointsMaterial({ size: .42, map: glowMap, color: 0xffffff, transparent: true, depthWrite: false, fog: false })); rain.frustumCulled = flakes.frustumCulled = false; rain.visible = flakes.visible = false; scene.add(rain, flakes);
  const snowOn = canvas(1024, 512); { const [g, , w, h] = snowOn; for (let i = 0; i < 2600; i++) { const q = 6 + Math.random() * 30, x = Math.random() * w, y = Math.random() * h, gr = g.createRadialGradient(x, y, 0, x, y, q); gr.addColorStop(0, "rgba(255,255,255,.16)"); gr.addColorStop(1, "rgba(255,255,255,0)"); g.fillStyle = gr; g.fillRect(x - q, y - q, 2 * q, 2 * q); } }
  const cover = new T.Mesh(new T.PlaneGeometry(132, 66), new T.MeshLambertMaterial({ map: snowOn[1], transparent: true, opacity: .62, depthWrite: false })); cover.rotation.x = -Math.PI / 2; cover.position.y = .015; cover.visible = false; scene.add(cover);
  let sunAt = [24, 62, 30];
  function setSky(name) {
    const real = name === "Auto" ? (S.tape && S.tape.sky) || "Night" : name, [bg, hi, sc, si, at, gw, ex] = LOOKS[real] || LOOKS.Night; scene.background.set(bg); scene.fog.color.set(bg); scene.fog.near = real === "Snow" ? 60 : 120; scene.fog.far = real === "Snow" ? 210 : 330;
    hemi.intensity = hi; sun.color.set(sc); sun.intensity = si; sunAt = at; gl.toneMappingExposure = ex; for (const q of glows) q.material.opacity = gw; rain.visible = real === "Rain"; flakes.visible = cover.visible = real === "Snow"; turf.material.roughness = real === "Rain" ? .55 : 1;
  }
  function weather(dt, c) {
    if (rain.visible) { for (let i = 0; i < FALL; i++) { const j = i * 6; let x = fp[j] + 2 * dt, y = fp[j + 1] - 34 * dt, z = fp[j + 2]; if (y < 0) { x = (Math.random() - .5) * 90; y = 40; z = (Math.random() - .5) * 90; } fp[j] = x; fp[j + 1] = y; fp[j + 2] = z; fp[j + 3] = x - .06; fp[j + 4] = y + 1.05; fp[j + 5] = z; } fg.attributes.position.needsUpdate = true; rain.position.set(c.x, 0, c.z); }
    if (flakes.visible) { for (let i = 0; i < FALL; i++) { const j = i * 3; sp2[j + 1] -= (2.6 + (i % 7) * .3) * dt; sp2[j] += Math.sin(clock.value + i) * .8 * dt + .5 * dt; if (sp2[j + 1] < 0) { sp2[j + 1] = 40; sp2[j] = (Math.random() - .5) * 90; } } sg2.attributes.position.needsUpdate = true; flakes.position.set(c.x, 0, c.z); }
  }

  // ---- players, officials and the people on the sidelines ----
  // Every figure is a small skeleton (hips, knees, shoulders, elbows, neck). The parts hang on it and are drawn as
  // instances: one draw call per kind of part for everybody together, so a full stadium stays light on the computer.
  const merge = list => {                                                // several shapes -> one, each moved into place
    const pos = [], nor = [], uv = []; for (const [g0, x = 0, y = 0, z = 0, rx = 0, ry = 0, rz = 0, sx = 1, sy = 1, sz = 1] of list) {
      const g = g0.clone().toNonIndexed(); g.scale(sx, sy, sz); g.rotateX(rx); g.rotateY(ry); g.rotateZ(rz); g.translate(x, y, z); pos.push(...g.attributes.position.array); nor.push(...g.attributes.normal.array); uv.push(...g.attributes.uv.array); }
    const o = new T.BufferGeometry(); o.setAttribute("position", new T.Float32BufferAttribute(pos, 3)); o.setAttribute("normal", new T.Float32BufferAttribute(nor, 3)); o.setAttribute("uv", new T.Float32BufferAttribute(uv, 2)); return o;
  };
  const Ball = (q, w = 10, h = 8) => new T.SphereGeometry(q, w, h), Cap = (q, l, w = 9) => new T.CapsuleGeometry(q, l, 3, w), Cyl = (a, b, l, w = 12) => new T.CylinderGeometry(a, b, l, w), Box = (x, y, z) => new T.BoxGeometry(x, y, z), Ring = (q, t, a = 7) => new T.TorusGeometry(q, t, 5, 14, a), H = Math.PI / 2;
  // a smooth tube through rings [height, half width, half depth, forward]: bodies and limbs without seams
  const Loft = (rings, seg = 14, closed = true) => {
    const pos = [], uv = [], ix = [], n = rings.length; rings.forEach(([y, a, b = a, z = 0], k) => { for (let i = 0; i < seg; i++) { const t = i / seg * Math.PI * 2; pos.push(Math.sin(t) * a, y, Math.cos(t) * b + z); uv.push(i / seg, k / (n - 1)); } });
    const up = rings[0][0] < rings[n - 1][0]; for (let k = 0; k < n - 1; k++) for (let i = 0; i < seg; i++) { const a = k * seg + i, b = k * seg + (i + 1) % seg, c = a + seg, d = b + seg; up ? ix.push(a, b, d, a, d, c) : ix.push(a, d, b, a, c, d); }
    if (closed) for (const [k, flip] of [[0, up], [n - 1, !up]]) { const q = pos.length / 3; pos.push(0, rings[k][0], rings[k][3] || 0); uv.push(0, 0); for (let i = 0; i < seg; i++) { const a = k * seg + i, b = k * seg + (i + 1) % seg; flip ? ix.push(q, b, a) : ix.push(q, a, b); } }
    const g = new T.BufferGeometry(); g.setAttribute("position", new T.Float32BufferAttribute(pos, 3)); g.setAttribute("uv", new T.Float32BufferAttribute(uv, 2)); g.setIndex(ix); g.computeVertexNormals(); return g;
  };
  // a band painted on such a tube, between two angles (0 = front): stripes that follow the body
  const Strip = (rings, mid, half, out = .004, cols = 2) => {
    const pos = [], uv = [], ix = [], n = rings.length, m = cols + 1; rings.forEach(([y, a, b = a, z = 0], k) => { for (let i = 0; i < m; i++) { const t = mid - half + 2 * half * i / cols; pos.push(Math.sin(t) * (a + out), y, Math.cos(t) * (b + out) + z); uv.push(i / cols, k / (n - 1)); } });
    const up = rings[0][0] < rings[n - 1][0]; for (let k = 0; k < n - 1; k++) for (let i = 0; i < cols; i++) { const a = k * m + i, b = a + 1, c = a + m, d = b + m; up ? ix.push(a, b, d, a, d, c) : ix.push(a, d, b, a, c, d); }
    const g = new T.BufferGeometry(); g.setAttribute("position", new T.Float32BufferAttribute(pos, 3)); g.setAttribute("uv", new T.Float32BufferAttribute(uv, 2)); g.setIndex(ix); g.computeVertexNormals(); return g;
  };
  const JERSEY = [[.09, .272, .222], [.14, .28, .226], [.26, .278, .216], [.4, .302, .226, .006], [.54, .345, .248, .01], [.65, .4, .258, .004], [.74, .452, .252, -.004], [.81, .44, .226, -.01], [.865, .345, .186, -.012], [.905, .2, .145, -.01], [.93, .13, .12, -.004]];
  const SHIRT = [[.09, .262, .215], [.2, .262, .21], [.4, .285, .215], [.6, .325, .222], [.74, .345, .21], [.82, .28, .18], [.88, .15, .13], [.92, .1, .1]], LEG = [[.03, .145, .155], [-.1, .152, .163, .006], [-.24, .134, .146, .008], [-.36, .12, .128, .004], [-.43, .118, .123]];
  // a flat picture (a number, a name) bent round the jersey: w x h at height y, on the chest or on the back
  const Card = (w, h, y0, back) => {
    const pos = [], uv = [], ix = [], C = 10, R = 4, ring = y => { let k = 0; while (k < JERSEY.length - 2 && JERSEY[k + 1][0] < y) k++; const p = JERSEY[k], q = JERSEY[k + 1], s = (y - p[0]) / (q[0] - p[0]); return [1, 2, 3].map(i => lerp(p[i] || 0, q[i] || 0, s)); };
    for (let r = 0; r <= R; r++) for (let c = 0; c <= C; c++) { const x = (c / C - .5) * w, y = y0 + (r / R - .5) * h, [a, b, z] = ring(y), q = b * Math.sqrt(Math.max(.05, 1 - (x / a) ** 2)) + .007; pos.push(back ? -x : x, y, back ? z - q : z + q); uv.push(c / C, r / R); }
    for (let r = 0; r < R; r++) for (let c = 0; c < C; c++) { const a = r * (C + 1) + c; ix.push(a, a + 1, a + C + 2, a, a + C + 2, a + C + 1); }
    const g = new T.BufferGeometry(); g.setAttribute("position", new T.Float32BufferAttribute(pos, 3)); g.setAttribute("uv", new T.Float32BufferAttribute(uv, 2)); g.setIndex(ix); g.computeVertexNormals(); return g;
  };
  const THIGH = .43, SHIN = .43, UPPER = .3;
  const PLAYER = 1, REF = 2, STAFF = 4, ALL = 7;
  // [shape, joint, color, who wears it]
  const PARTS = [
    [Loft(JERSEY, 20), "chest", "jersey", PLAYER],
    [Loft(SHIRT, 18), "chest", "jersey", REF | STAFF],
    [merge(Array.from({ length: 14 }, (_, i) => [Strip(SHIRT.slice(0, 6), (i + .5) * Math.PI / 7, .115)])), "chest", "dark", REF],
    [merge([[Ring(.128, .03), 0, .925, 0, H]]), "chest", "trim", PLAYER],
    [merge([[Loft([[.17, .245, .195], [.1, .262, .21], [0, .272, .22, -.012], [-.08, .262, .205, -.012], [-.15, .2, .16, -.004]], 16), 0, 0, 0], [Ball(.135), -.105, -.02, -.1], [Ball(.135), .105, -.02, -.1]]), "hips", "pants", ALL],
    [merge([[Ball(.15), 0, -.02, 0], [Loft(LEG, 14), 0, 0, 0]]), ["thighL", "thighR"], "pants", ALL],
    [merge([[Ball(.1, 12, 8), 0, 0, .004], [Loft([[.02, .097, .1], [-.075, .097, .1]], 12), 0, 0, 0]]), ["shinL", "shinR"], "pants", ALL],
    [Strip(LEG, Math.PI / 2, .3), "thighR", "trim", PLAYER], [Strip(LEG, -Math.PI / 2, .3), "thighL", "trim", PLAYER],
    [Loft([[-.05, .086, .09], [-.13, .097, .107, -.012], [-.22, .092, .1, -.014], [-.33, .068, .073, -.004], [-.41, .06, .066]], 12), ["shinL", "shinR"], "sock", ALL],
    [merge([[Ball(.082, 12, 8), 0, -.4, 0, 0, 0, 0, .95, .8, 1.1], [Ball(.088, 12, 8), 0, -.417, .12, 0, 0, 0, .95, .58, 1.5], [Box(.145, .028, .32), 0, -.452, .075]]), ["shinL", "shinR"], "shoe", ALL],
    [merge([[Ball(.168, 14, 10), 0, -.015, 0, 0, 0, 0, 1, 1, 1.12], [Loft([[-.02, .158, .176], [-.09, .142, .15], [-.15, .126, .13], [-.21, .114, .118]], 12), 0, 0, 0]]), ["armL", "armR"], "jersey", PLAYER],
    [merge([[Ball(.125, 12, 8), 0, -.01, 0], [Loft([[-.02, .118], [-.2, .102]], 12), 0, 0, 0]]), ["armL", "armR"], "jersey", REF | STAFF],
    [Loft([[-.185, .124, .127], [-.225, .121, .124]], 12), ["armL", "armR"], "trim", PLAYER],
    [Loft([[-.16, .09], [-.24, .088], [-.31, .086]], 12), ["armL", "armR"], "skin", ALL],
    [merge([[Ball(.074, 12, 8), 0, 0, 0], [Loft([[.0, .07], [-.07, .08], [-.15, .073], [-.26, .052]], 12), 0, 0, 0]]), ["foreL", "foreR"], "skin", ALL],
    [Loft([[-.205, .068], [-.245, .063]], 12), ["foreL", "foreR"], "trim", PLAYER],
    [merge([[Ball(.076), 0, -.305, .008, 0, 0, 0, .78, 1.2, 1], [Ball(.032, 7, 5), 0, -.285, .07, 0, 0, 0, .9, 1.4, .9]]), ["foreL", "foreR"], "glove", ALL],
    [merge([[Ball(.168, 14, 12), 0, .0, .058, 0, 0, 0, .95, 1.1, 1], [Ball(.1, 10, 8), 0, -.105, .1], [Ball(.026, 7, 5), 0, -.005, .226], [Loft([[-.3, .115], [-.1, .092]], 12), 0, 0, 0]]), "head", "skin", ALL],
    [merge([[Ball(.021, 7, 5), -.062, .038, .208], [Ball(.021, 7, 5), .062, .038, .208]]), "head", "dark", ALL],
    [merge([[new T.SphereGeometry(.258, 22, 15, 0, 6.2832, 0, 2.0), 0, .02, -.02, -.42, 0, 0, .95, 1, 1.08], [Ball(.1, 12, 8), -.186, -.1, .01, 0, 0, 0, .5, 1.25, 1.15], [Ball(.1, 12, 8), .186, -.1, .01, 0, 0, 0, .5, 1.25, 1.15]]), "head", "helmet", PLAYER],
    [merge([[Ring(.262, .026, 2.5), 0, .02, -.02, 0, -H]]).rotateX(-.2), "head", "trim", PLAYER],
    [merge([[Ring(.205, .015, Math.PI), 0, -.065, .072, H], [Ring(.21, .015, Math.PI), 0, -.125, .066, H], [Ring(.2, .015, Math.PI), 0, -.185, .056, H], [Box(.018, .15, .018), -.052, -.125, .268], [Box(.018, .15, .018), .052, -.125, .268]]), "head", "mask", PLAYER],
    [merge([[Ball(.2, 14, 7), 0, .08, .0, 0, 0, 0, .95, .8, 1.02], [Cyl(.15, .15, .02), 0, .09, .16, .12]]), "head", "cap", REF | STAFF],
    [merge([[Ring(.19, .018, Math.PI), 0, .05, 0], [Ball(.055), .19, .02, 0], [Box(.015, .015, .16), .16, -.08, .1, 0, -.4]]), "head", "dark", STAFF],
  ];
  // builds: how wide, how deep, how thick the limbs, how tall. Everybody is a football player, but a guard is no receiver
  const BIG = [1.13, 1.32, 1.22, 1.05], EDGE = [1.09, 1.12, 1.13, 1.05], SOLID = [1.06, 1.06, 1.08, 1.02], STOCKY = [1.05, 1.1, 1.14, .95], LEAN = [.92, .9, .89, .98], PLAIN = [1, 1, 1, 1], SLIM = [.92, .92, .92, .97];
  const BUILD = { C: BIG, LG: BIG, RG: BIG, LT: BIG, RT: BIG, OL: BIG, DT: BIG, DL: BIG, DE: EDGE, TE: SOLID, LB: SOLID, RB: STOCKY, QB: PLAIN, S: [.97, .96, .96, .99], WL: LEAN, SL: LEAN, WR: LEAN, CB: LEAN, NB: LEAN, GN: LEAN, KR: LEAN, PR: LEAN, K: SLIM, P: SLIM, H: SLIM, PP: SOLID, KC: SOLID, KB: SOLID };
  const JOINTS = { hips: [null, 0, 0, 0], chest: ["hips", 0, .06, 0], head: ["chest", 0, 1.16, .03], armL: ["chest", -.4, .765, 0], armR: ["chest", .4, .765, 0], foreL: ["armL", 0, -UPPER, 0], foreR: ["armR", 0, -UPPER, 0], thighL: ["hips", -.14, 0, 0], thighR: ["hips", .14, 0, 0], shinL: ["thighL", 0, -THIGH, 0], shinR: ["thighR", 0, -THIGH, 0] };
  const SIDE = 17, FIGS = 22 + 7 + 2 * SIDE + 1, SCALE = 1.2, figs = [];
  for (let i = 0; i < FIGS; i++) {
    const f = { root: new T.Object3D(), j: {}, ph: Math.random() * 6, yaw: 0, fall: 0, lean: 0, last: null, kind: i < 22 ? PLAYER : i < 29 ? REF : PLAYER, col: {}, no: 0, pose: null, i, b: PLAIN.slice(), want: PLAIN, bank: 0 }; f.root.scale.setScalar(SCALE);
    for (const [k, [p0, x, y, z]] of Object.entries(JOINTS)) { const o = new T.Object3D(); o.position.set(x, y, z); (p0 ? f.j[p0] : f.root).add(o); f.j[k] = o; } figs.push(f);
  }
  const squad = { h: figs.slice(0, 11), a: figs.slice(11, 22) }, crew = figs.slice(22, 29), bench = { h: figs.slice(29, 29 + SIDE), a: figs.slice(29 + SIDE, 29 + 2 * SIDE) }, runner = figs[FIGS - 1];
  const shiny = new T.MeshStandardMaterial({ roughness: .22, metalness: .1, side: T.DoubleSide }), cloth = new T.MeshStandardMaterial({ roughness: .82 }), Zero = new T.Matrix4().makeScale(0, 0, 0);
  const meshes = PARTS.map(([geo, joint, color, who]) => { const js = [].concat(joint), m = new T.InstancedMesh(geo, color === "helmet" || color === "mask" ? shiny : cloth, FIGS * js.length); m.castShadow = true; m.frustumCulled = false; m.instanceMatrix.setUsage(T.DynamicDrawUsage); scene.add(m); return { m, js, color, who, cls: js[0] === "chest" || js[0] === "hips" ? 0 : js[0] === "head" ? 2 : 1 }; });
  // jersey numbers: a sheet with 0 to 99, each player shows his cell on the chest and on the back
  const numC = document.createElement("canvas"); numC.width = numC.height = 1024;
  { const g = numC.getContext("2d"); g.textAlign = "center"; g.textBaseline = "middle"; g.font = "900 74px 'Arial Black', 'Segoe UI', sans-serif"; g.fillStyle = "#fff"; for (let n = 0; n < 100; n++) g.fillText(String(n), (n % 10) * 102.4 + 51.2, Math.floor(n / 10) * 102.4 + 54, 88); }
  const numT = new T.CanvasTexture(numC); numT.colorSpace = T.SRGBColorSpace; numT.anisotropy = 4;
  const numG = merge([[Card(.42, .4, .53)], [Card(.44, .42, .47, true)]]), numOff = new T.InstancedBufferAttribute(new Float32Array(FIGS * 2), 2); numG.setAttribute("nOff", numOff);
  const numM = new T.MeshLambertMaterial({ map: numT, transparent: true, alphaTest: .35, polygonOffset: true, polygonOffsetFactor: -2 });
  numM.onBeforeCompile = q => { q.vertexShader = "attribute vec2 nOff;\n" + q.vertexShader.replace("#include <uv_vertex>", "#include <uv_vertex>\n vMapUv = uv * .1 + nOff;"); };
  const nums = new T.InstancedMesh(numG, numM, FIGS); nums.frustumCulled = false; nums.instanceMatrix.setUsage(T.DynamicDrawUsage); scene.add(nums);
  const paint = f => { for (const { m, js, color } of meshes) js.forEach((_, k) => m.setColorAt(f.i * js.length + k, f.col[color] || WHITE)); nums.setColorAt(f.i, f.col.number || WHITE); };
  const WHITE = new T.Color("#ffffff"), SKIN = ["#8d5a3a", "#5d3a26", "#c58c63", "#74482e", "#e0ac82", "#4a2e20"].map(hex);
  const setNo = (f, n) => { n = clamp(n | 0, 0, 99); if (f.no === n) return; f.no = n; numOff.setXY(f.i, (n % 10) / 10, .9 - Math.floor(n / 10) / 10); numOff.needsUpdate = true; };
  function dress(tp) {
    const wear = (f, c) => { f.col = Object.fromEntries(Object.entries(c).map(([k, v]) => [k, v.isColor ? v : hex(v)])); paint(f); };
    // the visitors' numbers are their color on white: when that is too pale to read, their other one, or black
    const light = c => { const q = hex(c); return .2126 * q.r + .7152 * q.g + .0722 * q.b; }, ink = t => [t.color, t.second].find(c => .95 / (light(c) + .05) >= 3) || "#15161a";
    const kit = (t, home, i) => ({ jersey: home ? t.color : "#f3f3f0", pants: home ? (t.second === "#FFFFFF" ? "#e8e8e4" : t.second) : t.color, trim: home ? t.second : t.second === "#FFFFFF" ? "#b9bec6" : t.second, sock: home ? t.color : "#f3f3f0", helmet: t.color, mask: t.second, number: home ? (t.ink === "#FFFFFF" ? "#ffffff" : "#15161a") : ink(t), skin: SKIN[(i * 7 + (home ? 0 : 3)) % SKIN.length], glove: i % 3 ? "#f1f1ee" : "#1a1b20", shoe: i % 2 ? "#f1f1ee" : "#1a1b20", dark: "#17181c", cap: t.color });
    for (const k of ["h", "a"]) {
      const t = k === "h" ? tp.home : tp.away; squad[k].forEach((f, i) => wear(f, kit(t, k === "h", i)));
      bench[k].forEach((f, i) => { const c = kit(t, k === "h", i + 11); f.kind = i % 6 === 2 ? STAFF : PLAYER; if (f.kind === STAFF) Object.assign(c, { jersey: i % 4 ? t.color : "#26282e", pants: "#2b2d33", sock: "#2b2d33", glove: c.skin, shoe: "#1a1b20" }); wear(f, c); setNo(f, (i * 37 + 11) % 99 + 1); f.want = f.kind === STAFF ? [1.02, 1.16, .98, .99] : [BIG, LEAN, SOLID, BIG, STOCKY, EDGE, LEAN][i % 7]; f.b = f.want.slice(); });
    }
    crew.forEach((f, i) => wear(f, { jersey: "#f4f4f1", dark: "#17181c", pants: "#17181c", sock: "#17181c", shoe: "#17181c", cap: i ? "#17181c" : "#f4f4f1", skin: SKIN[(i * 5 + 2) % 6], glove: SKIN[(i * 5 + 2) % 6] }));
    runner.kind = STAFF; wear(runner, { ...kit(tp.home, true, 4), pants: "#f1f1ee", sock: "#f1f1ee", glove: SKIN[2], cap: tp.home.second }); for (const { m } of meshes) m.instanceColor.needsUpdate = true; nums.instanceColor.needsUpdate = true; arena(tp);
  }
  // who is on the field: the real number of anybody the play names, and numbers that fit the position for the others
  const RANGE = { QB: [1, 19], RB: [20, 39], K: [1, 9], P: [1, 9], H: [1, 9], KR: [10, 39], PR: [10, 39], TE: [80, 89], WL: [10, 18], SL: [11, 19], WR: [80, 88], C: [50, 79], LG: [60, 79], RG: [60, 79], LT: [70, 79], RT: [70, 79], OL: [50, 79], DE: [90, 99], DT: [90, 99], DL: [90, 99], LB: [40, 59], CB: [20, 39], NB: [20, 39], S: [20, 49] };
  const GROUP = { K: "K", P: "P", H: "P", KR: "WR", PR: "WR", TE: "TE", WL: "WR", SL: "WR", WR: "WR", C: "OL", LG: "OL", RG: "OL", LT: "OL", RT: "OL", OL: "OL", DE: "DL", DT: "DL", DL: "DL", LB: "LB", CB: "DB", NB: "DB", S: "DB", QB: "QB", RB: "RB", KC: "LB", KB: "LB", GN: "DB", PP: "LB" };
  function number(sc) {
    for (const k of ["h", "a"]) {
      const book = (S.tape.numbers || {})[k] || {}, used = new Set(), names = book.names || {}, mem = S.men[k], here = new Set(sc.actors[k].map(a => a.name).filter(Boolean));
      // whoever played a position last keeps it (his name and number stay on), until the play names somebody else there
      sc.actors[k].forEach(a => { a.plate = a.plate || a.name || null; const m = mem[a.role]; if (!a.plate && m && !here.has(m.plate) && a.no == null) { a.plate = m.plate; a.no = m.no; } if (a.name && names[a.name] != null) a.no = names[a.name]; if (a.no != null) used.add(a.no); });
      sc.actors[k].forEach((a, i) => { if (a.no == null) { const pool = (book.pos || {})[GROUP[a.role]] || [], [lo, hi] = RANGE[a.role] || [20, 59]; let n = null; for (let q = 0; q < pool.length && n == null; q++) if (!used.has(pool[(i + q) % pool.length])) n = pool[(i + q) % pool.length]; for (let q = 0; n == null; q++) if (!used.has(lo + (i * 7 + q) % (hi - lo + 1)) || q > 60) n = lo + (i * 7 + q) % (hi - lo + 1); a.no = n; used.add(n); } setNo(squad[k][i], a.no); });
    }
  }
  const settleIn = sc => { number(sc); namePlates(sc); for (const k of ["h", "a"]) sc.actors[k].forEach(a => { if (a.plate && /^(QB|RB|TE|WL|SL|WR|K|P)$/.test(a.role)) S.men[k][a.role] = { plate: a.plate, no: a.no }; }); };
  const ease = (a, b, dt, k = 12) => a + (b - a) * Math.min(1, dt * k);
  // one figure at one moment. st: {x, z, yaw, pose: {p, t}, carrying, idle}
  function poseFigure(f, st, t, dt) {
    if (st.snap) { f.v = 0; f.bank = 0; f.y0 = null; f.last = null; }
    const q = f.last || st, v = dt > 0 ? Math.min(Math.hypot(st.x - q.x, st.z - q.z) / dt, 13) : f.v || 0, p = st.pose && st.pose.p, u = st.pose ? t - st.pose.t : 0, J = f.j;
    f.v = dt > 0 ? ease(v, f.v == null ? v : f.v, 1, .5) : v; f.last = { x: st.x, z: st.z }; f.ph += f.v * dt * 1.42; const sw = Math.min(1, f.v / 5.5), jog = Math.min(1, f.v / 2), c = Math.cos(f.ph), n = Math.sin(f.ph), idle = Math.sin(clock.value * 1.6 + f.i * 1.7) * .03 * (1 - sw);
    const down = p === "down" || p === "tackle"; f.fall += ((down ? 1 : 0) - f.fall) * Math.min(1, dt * 9);
    // legs: the thigh swings, the knee bends while the leg comes forward. Negative = forward for hips and shoulders
    const A = .25 * jog + .62 * sw, K = .3 * jog + 1.05 * sw; let tl = -n * A - .1 * jog, tr = n * A - .1 * jog, kl = .12 * jog + K * Math.max(0, c), kr = .12 * jog + K * Math.max(0, -c);
    let al = n * .95 * sw + idle, ar = -n * .95 * sw - idle, el = -.25 - 1.25 * sw, er = el, ol = -.1, or = .1, lean = .07 + .24 * sw + idle * .5, hop = 0, spin = 0, twist = n * .16 * sw, tip = -lean * .75;
    const still = 1 - jog, legs = (a, b, d, e) => { tl = tl * jog + a * still; kl = kl * jog + b * still; tr = tr * jog + d * still; kr = kr * jog + e * still; };
    if (p === "crouch") { legs(-1.2, 1.75, -.75, 1.55); lean = .92; tip = -.72; al = -.62; el = -.55; ar = -.98; er = 0; }
    else if (p === "ready") { legs(-.5, .85, -.5, .85); lean = .42; al = ar = -.35; el = er = -.55; tip = -.3; }
    else if (p === "knee") { legs(-1.45, 1.5, .1, 1.5); lean = .15; al = ar = -.7; el = er = -.8; }
    else if (p === "block") { legs(-.55, .75, .15, .45); lean = .3; al = ar = -1.3 + Math.sin(t * 7 + f.i) * .08; el = er = -.5; ol = .12; or = -.12; tip = -.2; }
    else if (p === "catch") { al = ar = -2.45; el = er = -.35; ol = .16; or = -.16; lean = .02; tip = -.45; }
    else if (p === "shove") { const g = clamp(u / .16, 0, 1); legs(-.6, .7, .3, .3); lean = .35; al = ar = -1.35; el = er = lerp(-1.9, -.1, g); ol = .1; or = -.1; }
    else if (p === "stumble") { lean = .62; al = -.4 + Math.sin(t * 13) * .7; ar = -.4 - Math.sin(t * 13) * .7; el = er = -.5; ol = -.7; or = .7; }
    else if (p === "wrap") { legs(-.6, .9, .1, .7); lean = .5; al = ar = -1.25; el = er = -.95; ol = .35; or = -.35; }
    else if (p === "throw") { const w = clamp(u / .45, 0, 1), g = clamp((u - .45) / .22, 0, 1); legs(-.35, .3, .3, .25); ar = -lerp(lerp(1.4, 2.6, w), .7, g); er = -lerp(lerp(1.5, 2.1, w), .15, g); or = lerp(.55, .1, g); al = -lerp(1.35, .3, g); el = -.3; twist = lerp(-.55, .45, g); lean = lerp(-.08, .3, g); }
    else if (p === "spike") { const w = clamp(u / .3, 0, 1), g = clamp((u - .3) / .12, 0, 1); ar = -lerp(3.0 * w, .5, g); er = -lerp(.9, .1, g); lean = lerp(-.1, .55, g); hop = .3 * Math.sin(Math.min(1, u / .45) * Math.PI); }
    else if (p === "kick") { const w = clamp(u / .42, 0, 1); tr = lerp(.85, -1.45, w); kr = lerp(1.35, .05, w); tl = .1; kl = .15; al = -.9; ar = .8; ol = -.6; or = .5; lean = lerp(.2, -.12, w); }
    else if (p === "cheer") { al = ar = -2.95; el = er = -.15; ol = .25; or = -.25; hop = Math.abs(Math.sin(t * 6.2 + f.i)) * .42; }
    else if (p === "spin") { al = ar = -1.57; ol = -1.3; or = 1.3; al = ar = 0; el = er = -.1; spin = u * 7; hop = Math.abs(Math.sin(u * 3.5)) * .12; }
    else if (p === "flex") { const g = .5 + .5 * Math.sin(t * 5 + f.i); al = ar = -.2; ol = -1.35; or = 1.35; el = er = -2.05 - g * .35; lean = -.05; legs(-.25, .4, .12, .3); }
    else if (p === "shuffle") { const g = Math.sin(t * 7); al = -.5 - g * .7; ar = -.5 + g * .7; el = er = -1.3; tl = -.35 - .3 * g; kl = .8 + .5 * g; tr = -.35 + .3 * g; kr = .8 - .5 * g; twist = g * .4; spin = Math.sin(t * 1.7) * .7; }
    else if (p === "signal") { al = ar = -3.08; el = er = 0; ol = .06; or = -.06; lean = 0; tip = 0; }
    else if (p === "nogood") { const g = Math.sin(t * 8) * .5; al = ar = -.75; el = er = -.1; ol = .3 + g; or = -.3 - g; }
    else if (p === "point") { ar = -clamp(u * 6, 0, 2.7); er = 0; }
    if (st.carrying && (!p || p === "down")) { ar = -.55; er = -1.75; or = -.18; }
    if (st.stiff && !down) { al = -1.45; el = -.12; ol = -.5; }                                // an arm out against the man who wants to tackle him
    if (down) { al = -2.5; ar = st.carrying ? -.55 : -2.3; el = -.3; er = st.carrying ? -1.75 : -.3; const g = f.fall; tl = lerp(tl, -.12, g); tr = lerp(tr, .22, g); kl = lerp(kl, .35, g); kr = lerp(kr, .75, g); tip = -.35; }
    const up = 1 - f.fall, foot = (a, b) => THIGH * Math.cos(a) + SHIN * Math.cos(a + b) + .055, high = Math.max(foot(tl, kl), foot(tr, kr));
    f.lean += (lean - f.lean) * Math.min(1, (dt || .016) * 12); if (st.snap) { f.lean = lean; f.fall = down ? 1 : 0; }
    // builds change smoothly between plays (that is another man coming on), and he leans into a turn
    for (let k = 0; k < 4; k++) f.b[k] = st.snap ? f.want[k] : ease(f.b[k], f.want[k], dt, 3); f.root.scale.setScalar(SCALE * f.b[3]); J.armL.position.x = -.4 * f.b[0]; J.armR.position.x = .4 * f.b[0]; J.thighL.position.x = -.14 * f.b[0]; J.thighR.position.x = .14 * f.b[0];
    const turn = dt > 0 && f.y0 != null ? Math.atan2(Math.sin(st.yaw - f.y0), Math.cos(st.yaw - f.y0)) / dt : 0; f.y0 = st.yaw; f.bank = ease(f.bank, down ? 0 : -clamp(turn * f.v * .012, -.26, .26), dt, 7); J.hips.rotation.z = f.bank;
    f.root.position.set(st.x, 0, st.z); f.root.rotation.y = st.yaw + spin; J.hips.position.y = high * up + .2 * f.fall + hop + Math.abs(c) * .05 * sw; J.hips.rotation.x = f.fall * 1.45; J.chest.rotation.set(f.lean * up, twist, 0); J.head.rotation.x = tip * up - .5 * f.fall;
    J.thighL.rotation.x = tl; J.thighR.rotation.x = tr; J.shinL.rotation.x = kl; J.shinR.rotation.x = kr; J.armL.rotation.set(al, 0, ol); J.armR.rotation.set(ar, 0, or); J.foreL.rotation.x = el; J.foreR.rotation.x = er; f.dirty = true;
  }
  // the name on the back of anybody the play names
  const tmpM = new T.Matrix4(), tmpV = new T.Vector3(), plates = Array.from({ length: 14 }, () => { const [g, t] = canvas(320, 64), q = new T.Mesh(Card(.56, .11, .735, true), new T.MeshLambertMaterial({ map: t, transparent: true, alphaTest: .3, polygonOffset: true, polygonOffsetFactor: -2 })); q.g = g; q.t = t; q.matrixAutoUpdate = false; q.frustumCulled = false; q.visible = false; scene.add(q); return q; });
  function namePlates(sc) {
    const who = []; for (const k of ["h", "a"]) sc.actors[k].forEach((a, i) => { squad[k][i].want = BUILD[a.role] || PLAIN; if (a.plate) who.push([squad[k][i], a.plate.toUpperCase()]); });
    plates.forEach((q, i) => { const [f, n] = who[i] || []; q.f = f || null; if (!f || q.n === n) { if (f) q.material.color.copy(f.col.number || WHITE); return; } q.n = n; q.g.clearRect(0, 0, 320, 64); q.g.fillStyle = "#fff"; q.g.textAlign = "center"; q.g.textBaseline = "middle"; q.g.font = "900 46px 'Arial Black', 'Segoe UI', sans-serif"; q.g.fillText(n, 160, 34, 306); q.t.needsUpdate = true; q.material.color.copy(f.col.number || WHITE); });
  }
  function drawFigures() {
    for (const f of figs) if (f.dirty) { f.root.updateMatrixWorld(true); f.dirty = false; const [w, d, l] = f.b; for (const { m, js, who, cls } of meshes) js.forEach((k, n) => m.setMatrixAt(f.i * js.length + n, who & f.kind && !f.off ? cls === 2 ? f.j[k].matrixWorld : tmpM.copy(f.j[k].matrixWorld).scale(cls ? tmpV.set(l, 1, l) : tmpV.set(w, 1, d)) : Zero)); nums.setMatrixAt(f.i, f.kind === PLAYER && !f.off ? tmpM.copy(f.j.chest.matrixWorld).scale(tmpV.set(w, 1, d)) : Zero); }
    for (const q of plates) { q.visible = !!q.f && !q.f.off; if (q.visible) q.matrix.copy(q.f.j.chest.matrixWorld).scale(tmpV.set(q.f.b[0], 1, q.f.b[1])); q.matrixWorldNeedsUpdate = true; }
    for (const { m } of meshes) m.instanceMatrix.needsUpdate = true; nums.instanceMatrix.needsUpdate = true;
  }
  // the benches: both teams watch from the sideline, turn to the ball and jump when their side scores
  const BENCH = Array.from({ length: SIDE }, (_, i) => [(i - (SIDE - 1) / 2) * 1.9 + (i % 3) * .3, 30 + (i % 3) * 1.15]);
  function sidelines(b, dt) {
    for (const k of ["h", "a"]) bench[k].forEach((f, i) => { if ((frames + i) % 3) return; const x = BENCH[i][0], z = BENCH[i][1] * (k === "h" ? -1 : 1) + (k === "h" ? 0 : 1.2), joy = S.joy && S.joy.k === k && clock.value < S.joy.until; poseFigure(f, { x, z, yaw: Math.atan2(b.x - x, b.z - z), pose: joy ? { p: i % 2 ? "cheer" : "flex", t: 0 } : f.kind === STAFF && i % 4 === 0 ? { p: "point", t: clock.value - .3 } : null }, clock.value, dt * 3); });
    // a home touchdown: somebody runs the big flag along the end line
    const fl = S.flagRun; runner.off = !fl; bigFlag.visible = !!fl; if (!fl) { runner.dirty = !runner.hid; runner.hid = true; return; } runner.hid = false; if (S.playing) fl.u += dt / 6.5; if (fl.u >= 1) { S.flagRun = null; return; }
    const z = lerp(-29, 29, fl.u), x = fl.x; poseFigure(runner, { x, z, yaw: 0, pose: { p: "signal", t: 0 } }, clock.value, dt); const s = x > 0 ? -1 : 1; bigFlag.rotation.y = s * H; bigFlag.position.set(x, 4.6, z - 1.9); const a = bigFlag.geometry.attributes.position; for (let i = 0; i < a.count; i++) a.setZ(i, Math.sin(a.getX(i) * 1.6 + clock.value * 9) * .28 * (1.8 + s * a.getX(i)) / 3.6); a.needsUpdate = true;
  }
  const bigFlag = new T.Mesh(new T.PlaneGeometry(3.6, 2.3, 12, 2), new T.MeshLambertMaterial({ side: T.DoubleSide })); bigFlag.rotation.y = H; bigFlag.visible = false; scene.add(bigFlag);
  const ball = new T.Group(); { const hide = new T.Mesh(new T.SphereGeometry(.2, 14, 10), new T.MeshStandardMaterial({ color: 0x8a4a22, roughness: .6, emissive: 0x2a1204 })), lace = new T.Mesh(merge([[Box(.03, .02, .17), 0, .195, 0], ...[-.06, 0, .06].map(z => [Box(.09, .02, .02), 0, .195, z]), [Ring(.135, .012), 0, 0, .14], [Ring(.135, .012), 0, 0, -.14]]), new T.MeshBasicMaterial({ color: 0xf2f2ee })); hide.castShadow = true; hide.scale.set(.9, .9, 1.6); lace.scale.set(.9, .9, 1.25); ball.add(hide, lace); ball.scale.setScalar(1.05); scene.add(ball); }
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
  const S = { men: { h: {}, a: {} }, swap: 0, joy: null, flagRun: null, waveT: 0, shake: 0, sky: 0, voice: false, replay: null, tape: null, key: null, list: [], n: -1, far: -1, sc: null, t: 0, playing: true, speed: 1, cam: 0, fired: 0, wait: false, yaw: 0, pitch: 0, zoom: 1, callit: false, hits: 0, tries: 0, streak: 0, asked: null, shown: [0, 0] };
  const CAMS = ["TV", "Behind", "Sky", "Sideline"];
  const team = k => k === "h" ? S.tape.home : S.tape.away;
  const store = { get(k) { try { return localStorage.getItem("gs_field_" + k); } catch { return null; } }, set(k, v) { try { localStorage.setItem("gs_field_" + k, v); } catch { /* private window */ } } };

  function open(tp) {
    const fresh = S.key !== tp.key;
    if (!fresh && tp.live && S.list.length && !(tp.plays || []).length) return;                        // a hiccup of the feed: what we have is still right
    S.tape = tp; if (fresh) { hush(); $("big").classList.remove("on"); }
    if (fresh) {
      if (turf.material.map) turf.material.map.dispose(); turf.material.map = paintField(tp); turf.material.needsUpdate = true; paintCrowd(tp); dress(tp); setSky(SKIES[S.sky]);
      for (const [k, q] of [["bA", tp.away], ["bH", tp.home]]) { $(k).style.setProperty("--i", q.ink); $(k).style.setProperty("--t", q.ink === "#FFFFFF" ? "#ffd84d" : q.ink); } $("bA").style.setProperty("--c", tp.away.color); $("bH").style.setProperty("--c", tp.home.color); $("bA").querySelector("b").textContent = tp.away.abbr; $("bH").querySelector("b").textContent = tp.home.abbr;
      Object.assign(S, { key: tp.key, lit: null, screen: null, n: -1, far: -1, sc: null, hits: 0, tries: 0, streak: 0, asked: null, wait: false, playing: true, replay: null, men: { h: {}, a: {} }, swap: 0, flagRun: null, joy: null, waveT: 0, shake: 0 }); $("cap").innerHTML = "";
    }
    const before = S.list, was = fresh ? null : before[S.n]; S.list = Plays.scenes(tp.plays || [], { h: tp.home.abbr, a: tp.away.abbr }, tp.numbers);
    if (was) {                                                         // the feed may have added, changed or taken back plays: find our place again
      const at = new Map(S.list.map((e, i) => [e.play.id, i])); let i = S.n; while (i >= 0 && !at.has(before[i].play.id)) i--;
      const same = i === S.n, n = i < 0 ? -1 : at.get(before[i].play.id), now = S.list[n]; if (S.far >= 0) S.far = Math.max(n - 1, Math.min(S.far + n - S.n, S.list.length - 1));
      S.n = n; if (!same) { S.replay = null; S.wait = n >= 0; if (n < 0) S.sc = null; }
      if (now && !S.replay && (S.wait || (same && S.said))) lights(now.play.to);
      if (now && S.wait) { board(now.hs, now.as); if (!same || now.hs !== was.hs || now.as !== was.as || now.play.td !== was.play.td) say("Changed by the officials: " + (now.play.text || "")); else if (!tp.live) $("cap").replaceChildren(); }
    }
    badge();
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
  function badge() { const tp = S.tape, b = $("badge"); if (S.replay) { b.textContent = "INSTANT REPLAY"; b.className = "slow"; return; } b.textContent = tp.live ? "● LIVE" : tp.mode === "sim" ? "SIMULATED GAME" : tp.mode === "live" ? (tp.final ? "FINAL" : "COMING UP") : "REPLAY"; b.className = tp.live ? "live" : ""; }
  // timeouts left, as three lights under each team: those of the play that is on (null: not known, no lights)
  // told: somebody has just taken one, so its light blinks before it goes out (not after a jump to another play)
  function lights(to, told) {
    const k = JSON.stringify(to || null); if (S.lit === k) return; S.lit = k;
    for (const [id, i] of [["bH", 0], ["bA", 1]]) { const el = $(id).querySelector(".to"), n = to ? to[i] : null, was = el.children.length === 3 && el.dataset.n !== "" ? +el.dataset.n : null; el.dataset.n = n == null ? "" : n; if (n == null) { el.replaceChildren(); el.title = ""; continue; }
      if (el.children.length !== 3) el.replaceChildren(...[0, 1, 2].map(() => document.createElement("u"))); [...el.children].forEach((u, j) => { u.className = j < n ? "on" : told && was === n + 1 && j === n ? "gone" : ""; }); el.title = `${n} timeout${n === 1 ? "" : "s"} left`; el.setAttribute("aria-label", el.title); }
    if (S.screen) showScreen(...S.screen);
  }
  function stage() { plates.forEach(q => q.f = null); $("head").style.left = "0"; const d = S.tape; for (const [k, s] of [["h", -1], ["a", 1]]) squad[k].forEach((f, i) => { f.last = null; f.want = [BIG, SOLID, LEAN, EDGE, PLAIN][i % 5]; poseFigure(f, { x: s * (4 + (i % 4) * 2.2), z: (i - 5) * 3, yaw: -s * H, pose: null, snap: true }, 0, .016); setNo(f, (i * 23 + 7) % 90 + 1); }); crew.forEach((f, i) => { f.last = null; poseFigure(f, { x: 0, z: (i - 3) * 2.4, yaw: 0, pose: null, snap: true }, 0, .016); }); ball.position.set(0, .15, 0); for (const k of ["bQ", "bC", "bD"]) $(k).textContent = ""; for (const k of ["bH", "bA"]) $(k).classList.remove("ball"); sticks.forEach(q => q.visible = false); trail.visible = false; los.visible = first.visible = ring.visible = tag.visible = false; board(0, 0, d); S.screen = null; lights(null); showScreen(d.live || d.final ? "" : "KICKOFF SOON", ""); }
  function board(h, a) {
    for (const [id, v, k] of [["bH", h, 0], ["bA", a, 1]]) { const el = $(id), em = el.querySelector("em"); if (S.shown[k] !== v) { em.textContent = v; if (v > S.shown[k]) { el.classList.remove("hit"); void el.offsetWidth; el.classList.add("hit"); } S.shown[k] = v; } }
  }
  const ORD = ["", "1st", "2nd", "3rd", "4th"], Q = q => q > 4 ? (q > 5 ? `${q - 4}OT` : "OT") : ORD[q] || "";
  function go(n, hard) {
    if (!S.list.length) return; n = clamp(n, 0, S.list.length - 1); const e = S.list[n], prev = !hard && S.sc && n === S.n + 1 ? Plays.leftAt(S.sc, S.sc.dur) : null;
    S.sc = Plays.build(e.play, prev); S.n = n; S.t = 0; S.fired = 0; S.asked = null; S.askedAt = -1; S.said = false; $("guess").hidden = true; trail.visible = false; flag.visible = false; tag.visible = false;
    if (S.sc.cut) { for (const k of ["h", "a"]) squad[k].forEach(f => { f.last = null; f.fresh = true; }); crew.forEach(f => { f.last = null; f.fresh = true; }); S.camCut = true; if (!calm) { $("fade").style.opacity = 1; setTimeout(() => $("fade").style.opacity = 0, 160); } }
    S.swap = S.sc.cut || S.sc.still || hard ? 0 : Math.max(.4, (S.sc.snap - .75) * .55); if (!S.swap) settleIn(S.sc);              // (nobody turns into somebody else while he is still on the ground)
    const p = e.play, b = n ? S.list[n - 1] : { hs: 0, as: 0 }; board(b.hs, b.as);
    $("bQ").textContent = Q(p.q); $("bC").textContent = p.clock || ""; $("bH").classList.toggle("ball", p.off === "h"); $("bA").classList.toggle("ball", p.off === "a");
    const goalTo = p.off && p.x0 != null && p.togo != null && p.togo >= (p.off === "h" ? 100 - p.x0 : p.x0), at = p.x0 == null ? "" : p.x0 === 50 ? "50" : (p.x0 < 50 ? S.tape.home.abbr : S.tape.away.abbr) + " " + Math.round(p.x0 < 50 ? p.x0 : 100 - p.x0);
    $("bD").textContent = p.down ? `${ORD[p.down]} & ${goalTo ? "goal" : p.togo} at ${at}` : e.try ? (p.kind === "field_goal" ? "Extra point" : "Two-point try") : p.kind === "kickoff" ? "Kickoff" : "";
    $("cap").innerHTML = ""; los.visible = !!(p.x0 != null && p.off); los.position.x = p.x0 - 50; first.visible = !!(p.down && p.togo && !goalTo); if (first.visible) first.position.x = p.x0 - 50 + (p.off === "h" ? 1 : -1) * p.togo;
    sticks.forEach((q, i) => { q.visible = i ? first.visible : los.visible && !!p.down; q.position.set(i === 2 ? first.position.x : i ? first.position.x - (p.off === "h" ? 1 : -1) * 10 : p.x0 - 50, 0, -27.7); });
    { const last = n ? S.list[n - 1].play : null, half = q => q <= 2 ? 1 : q <= 4 ? 2 : 3; S.screen = null; lights(last && half(last.q) === half(p.q) ? last.to : p.to); }
    showScreen($("bD").textContent || (p.kind === "timeout" ? "TIMEOUT" : Q(p.q) ? Q(p.q) + (p.q < 5 ? " QUARTER" : "") : ""), p.clock || ""); if (["timeout", "period"].includes(p.kind) && !S.replay) S.waveT = 4.4;
    S.drawn = -1; spoil(); keep(); head(); buttons();
  }
  // the announcer: the computer's own voice reads the plays, with names the way people say them
  const hush = () => { if (window.speechSynthesis) speechSynthesis.cancel(); }, talking = () => S.voice && window.speechSynthesis && speechSynthesis.speaking;
  function speak(txt, small) {                                         // small: a timeout or the like, not worth interrupting himself for
    if (!S.voice || !window.speechSynthesis || S.speed > 2 || (small && speechSynthesis.speaking)) return; const c = { [S.tape.home.abbr]: S.tape.home.name, [S.tape.away.abbr]: S.tape.away.name };
    txt = txt.replace(/\.? *PENALTY on.*$/s, ". Flag on the play.").replace(/\b[A-Z][a-zA-Z]{0,2}\.\s?(?=[A-Z])/g, "").replace(/\b(to|at) ([A-Z]{2,3}) (\d+)/g, (m, w, a, n) => c[a] ? `${w} the ${c[a]} ${n}` : m).replace(/\b[A-Z]{2,3}-/g, "").replace(/\b([A-Z]{2,3})\b/g, (m, a) => c[a] || m).replace(/\bob\b/g, "out of bounds").replace(/\bfor -(\d+)/g, "for a loss of $1").replace(/\bis GOOD\b/g, "is good!").replace(/TOUCHDOWN/g, "touchdown!").replace(/[A-Z]{4,}/g, m => m.toLowerCase());
    speechSynthesis.cancel(); const u = new SpeechSynthesisUtterance(txt.slice(0, 260)); u.rate = S.speed > 1 ? 1.5 : 1.12; speechSynthesis.speak(u);
  }
  function say(txt) { const s = document.createElement("span"); s.textContent = txt.replace(/\bob\b/g, "out of bounds"); $("cap").replaceChildren(s); requestAnimationFrame(() => s.classList.add("on")); }
  function big(txt, small, color) { const b = $("big"); b.style.setProperty("--c", color || "#000"); b.children[0].textContent = txt; b.children[1].textContent = small || ""; b.classList.remove("on"); void b.offsetWidth; b.classList.add("on"); }
  function event(ev) {
    const e = S.list[S.n], p = e.play, joy = (k, sec) => S.joy = { k, until: clock.value + sec };
    if (ev.e === "tackle") { thud(p.kind === "sack" ? .55 : .35); whistle(); S.shake = p.kind === "sack" ? .8 : .3; if (p.kind === "sack") { showScreen("SACK!", "", team(p.off === "h" ? "a" : "h").color); joy(p.off === "h" ? "a" : "h", 2.5); } }
    if (ev.e === "out") { whistle(); roar(.2, .6); }
    if (ev.e === "kick") thud(.5);
    if (ev.e === "catch") roar(p.x1 != null && Math.abs(p.x1 - p.x0) > 19 ? .5 : .24, 1);
    if (ev.e === "pick") { big("INTERCEPTED", team(p.off === "h" ? "a" : "h").name + " ball", team(p.off === "h" ? "a" : "h").color); roar(.55, 2); showScreen("INTERCEPTION", "", team(p.off === "h" ? "a" : "h").color); joy(p.off === "h" ? "a" : "h", 3.5); }
    if (ev.e === "loose") { big(ev.blocked ? "BLOCKED" : "FUMBLE", "", "#7a4b00"); roar(.5, 1.6); }
    if (ev.e === "flag") { flag.visible = true; flag.position.set(ev.x, .2, ev.z); whistle(); }
    if (ev.e === "good" || ev.e === "nogood") { board(e.hs, e.as); if (e.try) { if (ev.e === "nogood") big("NO GOOD", "", "#555"); } else ev.e === "good" ? (big("IT'S GOOD", p.who ? `${p.who}, ${(/(\d+)[- ]yard field goal/i.exec(p.text || "") || [0, Math.round((p.off === "h" ? 100 - p.x0 : p.x0) + 18)])[1]} yards` : "", team(p.off).color), showScreen("IT'S GOOD!", "", team(p.off).color), joy(p.off, 3), cheering(p.off, .7)) : big("NO GOOD", "", "#555"); }
    if (ev.e === "safety") { big("SAFETY", "", "#7a0000"); board(e.hs, e.as); }
    if (ev.e === "td") {
      const t = team(p.td); board(e.hs, e.as); big(e.try ? "TWO POINTS" : "TOUCHDOWN", `${t.city} ${t.name}`, t.color); cheering(p.td, 1); joy(p.td, 6); showScreen(e.try ? "TWO POINTS!" : "TOUCHDOWN!", t.name.toUpperCase(), t.color); if (!S.replay) speak(e.try ? "Two points!" : `Touchdown, ${t.name}!`);
      if (p.td === "h" && !e.try) S.flagRun = { u: 0, x: ev.x > 0 ? 63.6 : -63.6 };
      const e0 = S.key; if (!calm) for (let i = 0; i < (e.try ? 2 : 6); i++) setTimeout(() => S.key === e0 && burst(clamp(ev.x + (Math.random() - .5) * 46, -66, 66), 15 + Math.random() * 13, (Math.random() - .6) * 46, [t.color, t.second, "#ffffff"]), i * 260);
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
    if (!S.asked) return; const kick = ["punt", "field_goal"].includes(p.kind), ans = p.down === 4 ? (kick ? "kick" : "go") : Plays.how(p) === "run" ? "run" : "pass", ok = ans === S.asked || (p.down !== 4 && /aborted/i.test(Plays.words(p))); S.asked = null;
    S.tries++; S.hits += ok; S.streak = ok ? S.streak + 1 : 0; return ok ? (S.streak > 2 ? `✔ ${S.streak} in a row! ` : "✔ Called it. ") : "✘ Fooled you. ";
  }

  // ---- cameras ----
  const eye = new T.Vector3(0, 30, 60), look = new T.Vector3(), wantE = new T.Vector3(), wantL = new T.Vector3();
  function camera(b, dt) {
    const sc = S.sc, p = sc ? sc.play : {}, d = sc ? sc.d : 1, mode = CAMS[S.cam], tall = innerWidth / Math.max(1, $("stage").clientHeight) < 1, far = (tall ? 1.35 : 1) * S.zoom;
    let bx = b.x, bz = b.z; const td = sc && p.td && S.t > sc.over - 2.4 && sc.carrier;
    if (S.replay && sc) { const a = -.9 + (S.t - sc.snap) * .13, up = Math.max(0, b.y - 4), q = 13 * far + up * 1.1; wantL.set(bx, 1.4 + up * .62, bz); wantE.set(bx + Math.sin(a) * q * d, 5.4 + up * .25, bz + Math.cos(a) * q); }
    else if (mode === "TV" && td) { const q = sc.carrier.at(S.t), a = (S.t - sc.over) * .28, s = p.td === "h" ? 1 : -1; wantL.set(q.x, 3.7, q.z); const ex = q.x + s * Math.cos(a) * 12 * far, over = Math.max(0, Math.abs(ex) - 59); wantE.set(clamp(ex, -59, 59), 3.2, q.z + Math.sin(a) * 9 * far + 2 + (q.z > 0 ? -1 : 1) * over * .9); }     // (not through the goal post)
    else if (mode === "TV" && sc && p.kind === "field_goal") { wantL.set(d * 60, 4.5, 0); wantE.set(sc.x0 - d * 24 * far, 9, 7); }
    else if (mode === "TV" && sc && p.kind === "kickoff" && S.t < sc.snap + 2) { wantL.set(sc.x0 + d * 12, 1.5, 0); wantE.set(sc.x0 - d * 27 * far, 12.5, 8); }
    else if (mode === "Behind") { const s = sc && sc.switchAt && S.t > sc.switchAt && !["pass", "fumble"].includes(p.kind) ? -d : d; wantL.set(bx + s * 11, 1, bz * .8); wantE.set(bx - s * 15 * far, 7.5 * far, bz * .75); }
    else if (mode === "Sky") { wantL.set(bx, 0, bz * .4); wantE.set(bx, 62 * far, bz * .4 + 17); }
    else if (mode === "Sideline") { wantL.set(bx + d * 2, 1.4, bz); wantE.set(bx - d * 5, 2.6, 27.5 * Math.sqrt(far)); }
    else { const u = b.fly ? 1.12 : 1, edge = Math.max(0, bz - 13); wantL.set(clamp(bx + d * 3, -54, 54), 1, bz * .35 - 1 + edge * .65); wantE.set(clamp(bx * .93, -48, 48), 16.5 * far * u + edge * .35, 37 * far * u + edge * .75); }
    if (S.yaw || S.pitch) { wantE.sub(wantL); const r = wantE.length(), a = Math.atan2(wantE.x, wantE.z) + S.yaw, e = clamp(Math.asin(wantE.y / r) + S.pitch, .06, 1.5); wantE.set(Math.sin(a) * Math.cos(e) * r, Math.sin(e) * r, Math.cos(a) * Math.cos(e) * r).add(wantL); }
    const k = S.camCut ? 1 : 1 - Math.exp(-dt * 3.2); S.camCut = false; eye.lerp(wantE, k); look.lerp(wantL, S.camCut ? 1 : Math.min(1, k * 1.5)); cam.position.copy(eye); cam.lookAt(look);
    sun.position.set(look.x + sunAt[0], sunAt[1], look.z + sunAt[2]); sun.target.position.set(look.x, 0, look.z);
  }

  // ---- every frame ----
  let last = 0, slow = 0, frames = 0;
  function draw(now) {
    requestAnimationFrame(draw); const real = Math.min(.1, (now - last) / 1000 || .016); last = now; if (document.hidden) return;
    frames++; if (frames > 20 && frames < 400) { slow = slow * .95 + real * .05; if (slow > .045 && gl.shadowMap.enabled) { gl.shadowMap.enabled = sun.castShadow = false; scene.traverse(o => { if (o.material) o.material.needsUpdate = true; }); slow = .02; } else if (slow > .045 && ratio > 1) { ratio = 1; gl.setPixelRatio(1); size(); slow = .02; } else if (slow > .07 && heads && heads.visible) { heads.visible = false; few = true; slow = .02; } }
    clock.value += real; cheer.value = Math.max(0, cheer.value - real * .22);
    const sc = S.sc; let b = { x: 0, y: .15, z: 0 };
    if (sc && S.list[S.n]) {
      let dt = S.playing && !S.wait ? real * (S.replay ? .42 : S.speed) : 0; const e = S.list[S.n], p = e.play;
      // ask before anybody lines up: a punt formation would give the answer away
      const asking = S.callit && callable(p) && S.t < sc.snap && !S.asked && S.askedAt !== S.n; if (asking) { if ($("guess").hidden) ask(p); dt = 0; S.t = 0; }
      if (S.asked) S.askedAt = S.n; $("fade").classList.toggle("hold", asking && sc.cut && p.down === 4);
      S.t += dt; const t = Math.min(S.t, sc.dur);
      while (S.fired < sc.events.length && sc.events.sort((x, y) => x.t - y.t)[S.fired].t <= t) event(sc.events[S.fired++]);
      if (!S.said && t > (p.off && p.x0 != null && sc.events.length ? Math.max(sc.snap, sc.over - 1.1) : .15)) { S.said = true; spoil(); board(e.hs, e.as); lights(p.to, true); { const j = judge(p) || ""; say(j + (p.text || "")); if (!S.replay && p.text && !(p.td && sc.events.some(q => q.e === "td"))) speak(p.text, !p.off || e.try); } if (p.kind === "period" || p.kind === "end") big(p.kind === "end" ? "FINAL" : p.text && p.text.length < 26 ? p.text.toUpperCase() : "END OF THE QUARTER", `${S.tape.away.name} ${e.as}, ${S.tape.home.name} ${e.hs}`); }
      if (S.swap && t >= S.swap) { S.swap = 0; settleIn(sc); }
      b = Plays.ballAt(sc, t); const swap = sc.switchAt && t >= sc.switchAt;
      const hit = sc.events.find(q => q.e === "tackle"), show = (f, a) => { const q = a.at(t), e = a.poseNow(t); poseFigure(f, { x: q.x, z: q.z, yaw: q.yaw, pose: e && e.p ? e : null, carrying: b.held === a, stiff: hit && b.held === a && a !== sc.passer && t > hit.t - .55 && t < hit.t, snap: f.fresh }, t, dt); f.fresh = false; };
      for (const k of ["h", "a"]) sc.actors[k].forEach((a, i) => show(squad[k][i], a)); sc.refs.forEach((a, i) => show(crew[i], a));
      const c = b.held && t > sc.snap + .3 ? b.held : null; ring.visible = !!c && t < sc.over; if (c) { const q = c.at(t); ring.position.set(q.x, .06, q.z); }
      const n = c && (c.name || null) && (c !== sc.passer || !swap) ? c : !asking && t < sc.snap && sc.kicker && sc.kicker.name ? sc.kicker : null; if (n) { const q = n.at(t); setTag(n.name, team(n.team)); const s = clamp(Math.hypot(eye.x - q.x, eye.y - 2, eye.z - q.z) / 34, .3, 1.9); tag.position.set(q.x, 2.95 + s * .5, q.z); tag.scale.set(6.4 * s, 1.2 * s, 1); } tag.visible = !!n;
      if (b.fly && b.fly.h > .35) { const pts = [], f = b.fly; for (let i = 0; i <= 22; i++) { const s = b.s * i / 22; pts.push(f.from[0] + (f.to[0] - f.from[0]) * s, f.from[1] + (f.to[1] - f.from[1]) * s + 4 * f.h * s * (1 - s), f.from[2] + (f.to[2] - f.from[2]) * s); } trail.geometry.setAttribute("position", new T.Float32BufferAttribute(pts, 3)); trail.visible = true; } else trail.visible = false;
      ball.position.set(b.x, b.y, b.z);
      if (b.held) { const k = b.held.team, f = squad[k][sc.actors[k].indexOf(b.held)]; if (f) { f.root.updateMatrixWorld(true); const th = b.held.poseAt(t) === "throw"; ball.position.set(th ? 0 : .06, th ? -.36 : -.2, th ? .04 : .13).applyMatrix4(f.j.foreR.matrixWorld); ball.rotation.set(th ? -.5 : .5, f.root.rotation.y, 0); } }
      else if (b.fly) { ball.rotation.set(b.fly.spin ? (sc.kicker ? -t * 13 : -.4 + b.s * .8) : t * 9, Math.atan2(b.fly.to[0] - b.fly.from[0], b.fly.to[2] - b.fly.from[2]), 0); }
      if (S.t >= sc.dur && dt && !S.replay && S.speed <= 1 && talking() && (S.breath = (S.breath || 0) + real) < 2.2) S.t = sc.dur;      // let him finish
      else if (S.t >= sc.dur && dt) { S.breath = 0; if (S.replay) { S.replay = null; badge(); } if (S.n < S.list.length - 1) go(S.n + 1); else if (!S.wait) { S.wait = true; if (S.tape.live) say("Waiting for the next play…"); buttons(); } }
      if (frames % 6 === 0) head();
    }
    for (const f of figs) if (f !== runner) { const l = f.last, off = !!(S.replay && l && Math.hypot(l.x - eye.x, l.z - eye.z) < 5.2); if (off !== !!f.off) { f.off = off; f.dirty = true; } }     // (nobody walks through the replay camera)
    sidelines(b, real * (S.playing ? 1 : 0) || real * .4); drawFigures(); weather(real, look); ribbon[1].offset.x = (clock.value * .012) % 1;
    if (S.waveT > 0) { S.waveT -= real; wave.value += real * 1.5; waveOn.value = Math.min(1, waveOn.value + real * 2); } else waveOn.value = Math.max(0, waveOn.value - real);
    if (S.shake > 0) S.shake = Math.max(0, S.shake - real * 2.2);
    stepSparks(real); camera(b, real); if (S.shake > 0 && !calm) { cam.position.x += (Math.random() - .5) * S.shake * .35; cam.position.y += (Math.random() - .5) * S.shake * .35; }
    gl.render(scene, cam);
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
  function buttons() { const done = S.wait && !S.tape.live; $("play").textContent = done ? "↺" : S.playing && !S.wait ? "⏸" : S.wait ? "⏸" : "▶"; $("speed").textContent = S.speed + "×"; $("score").textContent = behind() ? "Go live" : "Next score"; $("cam").textContent = "Camera: " + CAMS[S.cam]; $("callit").classList.toggle("on", S.callit); $("sky").textContent = "Sky: " + SKIES[S.sky]; $("voice").classList.toggle("on", S.voice); $("again").disabled = S.n < 0; }
  const behind = () => S.tape && S.tape.live && S.n < S.list.length - 2;
  const jump = n => { S.wait = false; if (S.replay) { S.replay = null; badge(); } hush(); S.flagRun = null; $("big").classList.remove("on"); go(n, true); buttons(); };
  $("play").onclick = () => { if (S.wait) return S.tape.live ? 0 : (S.playing = true, jump(0)); S.playing = !S.playing; if (!S.playing) hush(); buttons(); };
  $("prev").onclick = () => jump(S.t > 2.5 ? S.n : S.n - 1); $("next").onclick = () => S.n < S.list.length - 1 && jump(S.n + 1);
  $("score").onclick = () => { if (behind()) { S.playing = true; return jump(S.list.length - 1); } for (let i = S.n + 1; i < S.list.length; i++) { const a = S.list[i], b = S.list[i - 1]; if (!a.try && (a.hs !== b.hs || a.as !== b.as)) { S.playing = true; return jump(i); } } say(S.tape.live ? "No later score yet" : "No more scores in this game"); };
  $("speed").onclick = () => { S.speed = { 1: 2, 2: 4, 4: .5, .5: 1 }[S.speed]; buttons(); };
  $("cam").onclick = () => { S.cam = (S.cam + 1) % CAMS.length; S.yaw = S.pitch = 0; S.zoom = 1; store.set("cam", S.cam); buttons(); };
  $("sky").onclick = () => { S.sky = (S.sky + 1) % SKIES.length; store.set("sky", S.sky); setSky(SKIES[S.sky]); buttons(); };
  $("voice").onclick = () => { S.voice = !S.voice; if (window.speechSynthesis) speechSynthesis.cancel(); if (S.voice) speak(`${S.tape ? S.tape.away.name + " at " + S.tape.home.name + ". " : ""}Let's go!`); buttons(); }; if (!window.speechSynthesis) $("voice").hidden = true;
  // instant replay: the play that is on, or the last one while the next lines up, slowly and from close by
  $("again").onclick = () => { if (S.n < 0 || !S.sc) return; let n = !S.replay && S.n > 0 && S.t < S.sc.snap + .4 && !S.wait ? S.n - 1 : S.n; while (n >= 0 && !S.list[n].play.off) n--; if (n < 0) return; const guess = n === S.n && !S.said ? S.asked : null; jump(n); S.asked = guess; S.replay = true; S.playing = true; S.askedAt = n; S.t = Math.max(0, S.sc.snap - .35); badge(); buttons(); };
  $("callit").onclick = () => { S.callit = !S.callit; $("guess").hidden = true; buttons(); }; $("snd").onclick = () => soundOn(!snd.on);
  $("full").onclick = () => { if (document.fullscreenElement) document.exitFullscreen(); else document.documentElement.requestFullscreen?.().catch(() => { $("full").hidden = true; }); };
  if (!document.fullscreenEnabled) $("full").hidden = true;
  addEventListener("keydown", e => { const k = { " ": "play", ArrowLeft: "prev", ArrowRight: "next", c: "cam", f: "full", s: "score", r: "again" }[e.key]; if (k && !(e.key === " " && e.target.tagName === "BUTTON")) { e.preventDefault(); $(k).click(); } });
  $("ctl").addEventListener("click", e => { if (e.detail && e.target.blur) e.target.blur(); });          // the space bar stays "pause", whatever was clicked last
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
  S.cam = +(store.get("cam") || 0) % CAMS.length || 0; S.sky = +(store.get("sky") || 0) % SKIES.length || 0; setSky(SKIES[S.sky]); buttons(); send("streamlit:componentReady", { apiVersion: 1 }); size(); requestAnimationFrame(draw);
  window.__field = { S, go: n => jump(n), seek: t => { S.t = t; }, squad, cam, gl };                              // for the tests
})();
