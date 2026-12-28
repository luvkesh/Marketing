/* Acted scenes for the films (owner, 2026-12-27: "There are no visuals and motion graphics to
 * support the video and the stories. There should be high quality motion graphics please").
 *
 * A `story` scene is a small stage: a place, the people and things in it, a camera, light, and
 * the few words that belong on screen. The people and things are pictures cut out of their
 * background (assets/story); they walk in, turn, hop, shake and leave, throw a shadow on the
 * floor and mirror in it. Coins, arrows, sparks, steam and flying cards are drawn here.
 *
 * Everything is a function of the scene's second t, like the other templates (motion.js). The
 * stage is one canvas; the words are HTML above it. Only the stage has a camera: words never
 * grow, drift or shake once they have arrived.
 *
 * Every moment in the data has been turned into seconds by mosvideo/motion.py (`t`, `out`), so
 * the sound track knows the same moments.
 */
(() => {
  const M = window.M;
  const { T, el, anim, tick, esc, accent, clamp, ease, out3, spring } = M;
  const TAU = Math.PI * 2;
  const mix = (a, b, k) => a + (b - a) * k;
  // The same "random" numbers in every run: a film drawn twice is the same film.
  const rnd = (n) => { const x = Math.sin(n * 127.1 + 311.7) * 43758.5453; return x - Math.floor(x); };

  // What each place does to those who stand in it: the colour its light puts on them (top, foot),
  // how much its floor mirrors, and how dark its edges are.
  const PLACES = {
    airport: { tint: ["rgba(255,150,60,.10)", "rgba(4,24,28,.50)"], gloss: 0.16, edge: 0.55 },
    tribunal: { tint: ["rgba(255,190,90,.10)", "rgba(10,16,10,.42)"], gloss: 0.14, edge: 0.5 },
    "night-desk": { tint: ["rgba(255,180,90,.10)", "rgba(6,20,26,.35)"], gloss: 0, edge: 0.5 },
    shop: { tint: ["rgba(255,200,120,.12)", "rgba(70,40,10,.18)"], gloss: 0, edge: 0.32 },
    stage: { tint: ["rgba(255,220,150,.05)", "rgba(2,16,10,.38)"], gloss: 0.15, edge: 0.45 },
    road: { tint: ["rgba(255,200,120,.08)", "rgba(20,30,10,.20)"], gloss: 0, edge: 0.3 },
  };

  // Other ways for a verdict or a label to land than the crooked stamp (`style:` on a stamp), so
  // that 48 lessons do not all end their scenes alike. Their look is here and not in motion.css:
  // that file is in the fingerprint of every film, and only acted scenes use these.
  const LOOK = document.createElement("style");
  LOOK.textContent = `
  .hud.board { display: flex; flex-wrap: wrap; justify-content: center; gap: .2em .42em; padding: .3em .36em; border-radius: .22em; font-size: 84px; line-height: 1; font-weight: 700; text-transform: uppercase; color: #ffe9b8; background: linear-gradient(180deg, #1d2421, #0a0f0d 60%, #131a17); border: 2px solid rgba(255, 233, 184, .2); box-shadow: 0 24px 60px rgba(0, 0, 0, .5), inset 0 2px 0 rgba(255, 255, 255, .1); }
  .hud.board.good { color: #62f2b2; }
  .hud.board.bad { color: #ff8672; }
  .hud.board .word { display: inline-flex; gap: .05em; }
  .hud.board .flap { position: relative; display: inline-flex; align-items: center; justify-content: center; min-width: .84em; height: 1.34em; padding: 0 .05em; border-radius: .1em; background: linear-gradient(180deg, #333c38 0 49%, #06090800 49% 51%, #272f2b 51%); box-shadow: 0 .03em .06em rgba(0, 0, 0, .6); }
  .hud.board .flap::after { content: ""; position: absolute; left: 0; right: 0; top: calc(50% - 1px); height: 3px; background: rgba(4, 8, 6, .72); }
  .hud.board .flap b { font-weight: inherit; white-space: nowrap; }
  /* A Hindi word stands on one tile and takes less room than letters set apart: larger letters. */
  :lang(hi) .hud.board .word { font-size: 1.36em; }
  :lang(hi) .hud.board .flap { padding: 0 .22em; height: 1.6em; }
  .hud.luggage { font-size: 74px; line-height: 1.12; font-weight: 800; letter-spacing: -.005em; text-align: center; text-wrap: balance; transform-origin: 50% -.9em; filter: drop-shadow(0 18px 26px rgba(0, 0, 0, .45)); color: #3b2a10; --paper: linear-gradient(165deg, #fbeecb, #e9cf97); --line: rgba(90, 62, 20, .5); }
  .hud.luggage.good { color: #effff6; --paper: linear-gradient(165deg, #1d8a5b, #0b5a39); --line: rgba(239, 255, 246, .5); }
  .hud.luggage.bad { color: #fff3ee; --paper: linear-gradient(165deg, #d0453a, #9c1f18); --line: rgba(255, 243, 238, .5); }
  .hud.luggage .paper { display: block; position: relative; padding: .86em .62em .42em; background: var(--paper); clip-path: polygon(.72em 0, calc(100% - .72em) 0, 100% .72em, 100% 100%, 0 100%, 0 .72em); }
  .hud.luggage .paper::before { content: ""; position: absolute; left: 50%; top: .26em; width: .36em; height: .36em; margin-left: -.18em; border-radius: 50%; background: #0a1a13; box-shadow: 0 0 0 .07em #d8b25a; }
  .hud.luggage .paper::after { content: ""; position: absolute; left: .26em; right: .26em; bottom: .2em; border-bottom: 3px dashed var(--line); }
  .hud.luggage .string { position: absolute; left: 50%; bottom: calc(100% - .5em); width: .5em; height: 1.5em; margin-left: -.25em; overflow: visible; }
  .hud.ribbon { font-size: 78px; line-height: 1; font-weight: 800; letter-spacing: -.01em; white-space: nowrap; color: #effff6; --satin: linear-gradient(180deg, #2fae77, #0f7a4c 45%, #0a5c39); --fold: #07412a; }
  .hud.ribbon.bad { color: #fff3ee; --satin: linear-gradient(180deg, #e0564a, #b52a20 45%, #8f1b13); --fold: #5f0f0a; }
  .hud.ribbon.gold { color: #2c2006; --satin: linear-gradient(180deg, #ffe9ad, #eabf5a 45%, #cf9a34); --fold: #8a6218; }
  .hud.ribbon .satin { display: block; position: relative; z-index: 1; padding: .34em .62em .4em; background: var(--satin); box-shadow: 0 16px 34px rgba(0, 0, 0, .4), inset 0 2px 0 rgba(255, 255, 255, .28); }
  .hud.ribbon i { position: absolute; top: .3em; width: 1.1em; height: 100%; background: var(--fold); }
  .hud.ribbon i.l { left: -.72em; clip-path: polygon(0 0, 100% 0, 100% 100%, 0 100%, 34% 50%); }
  .hud.ribbon i.r { right: -.72em; clip-path: polygon(0 0, 100% 0, 66% 50%, 100% 100%, 0 100%); }
  :lang(hi) .hud.ribbon .satin { line-height: 1.3; padding: .16em .62em .2em; }
  :lang(hi) .hud.luggage { line-height: 1.3; }
  /* The soft shade behind words that stand on a light picture (function legible). */
  .pool { position: absolute; margin: -24px -34px; padding: 24px 34px; border-radius: 70px; background: rgba(2, 12, 8, var(--need)); filter: blur(38px); }`;
  document.head.appendChild(LOOK);
  const GLYPHS = "ACEFHKLNPRSTXZ0234567";
  const LANDS = {
    // A departures board: each letter turns over twice and stops. In Hindi a whole word turns.
    board: (w, t, box, lang) => {
      const parts = w.text.split(/\s+/), e = anim(box(`board ${w.tone ?? "bad"}`, parts.map((p) => `<span class="word">${(lang === "hi" ? [p] : [...p]).map((c) => `<span class="flap"><b>${esc(c)}</b></span>`).join("")}</span>`).join("")), t, "rise", 0.4);
      const flaps = [...e.querySelectorAll(".flap")].map((f) => { f.style.width = `${f.getBoundingClientRect().width}px`; f.style.boxSizing = "border-box"; return f.firstChild; });
      const said = flaps.map((b) => b.textContent), step = Math.min(0.05, 0.8 / flaps.length);
      tick((x) => flaps.forEach((b, i) => {
        const k = (x - t - 0.16 - i * step) / 0.09, turn = Math.floor(k), last = turn >= 2;
        b.textContent = last || lang === "hi" ? said[i] : GLYPHS[Math.floor(rnd(i * 7 + turn + 3) * GLYPHS.length)];
        b.style.opacity = k < 0 || (lang === "hi" && !last) ? "0" : "1";
        b.style.transform = k >= 3 || k < 0 ? "none" : `scaleY(${0.15 + 0.85 * clamp((k - turn) * 1.5)})`;
      }), t, t + 0.16 + flaps.length * step + 0.3);
      return e;
    },
    // A luggage tag on its string: it drops in, swings once past its place and hangs still.
    luggage: (w, t, box) => {
      const e = box(`luggage ${w.tone ?? "bad"}`, `<svg class="string" viewBox="0 0 10 30" preserveAspectRatio="none"><path d="M5 30 C -2 18, 12 14, 5 0" fill="none" stroke="#e3c078" stroke-width="1.6"/></svg><span class="paper">${esc(w.text)}</span>`);
      const rot = w.rot ?? 0;
      e.style.willChange = "transform";
      tick((x) => { const u = Math.max(0, x - t), left = 1 - ease(u / 0.95); e.style.opacity = `${clamp(u * 9)}`; e.style.transform = u >= 0.95 ? `rotate(${rot}deg)` : `translateY(${(-0.7 * (1 - out3(u / 0.3))).toFixed(4)}em) rotate(${rot - 24 * left * Math.cos(u * 7)}deg)`; }, t, t + 1);
      return e;
    },
    // A satin ribbon that unrolls from its middle.
    ribbon: (w, t, box) => {
      const e = box(`ribbon ${w.tone ?? "bad"}`, `<i class="l"></i><i class="r"></i><span class="satin">${esc(w.text)}</span>`);
      if (w.rot) e.style.transform = `rotate(${w.rot}deg)`;
      tick((x) => { const k = ease((x - t) / 0.45), side = `calc(${(50 * (1 - k)).toFixed(3)}% - ${k.toFixed(3)}em)`; e.style.opacity = x < t ? "0" : "1"; e.style.clipPath = k >= 1 ? "none" : `inset(-1em ${side})`; }, t, t + 0.5);
      return e;
    },
  };

  T.story = (d) => {
    const { S, W, H, SHAPE, root, page } = M.now();
    const U = Math.min(W, H) / 100; // sizes are in hundredths of the frame's short side
    const px = window.devicePixelRatio || 1;
    // A part may stand elsewhere in a narrow film: `tall: {x: 40}` beside its own numbers.
    const pick = (o) => ({ ...o, ...(o[SHAPE] ?? (SHAPE !== "wide" ? o.narrow : null) ?? {}) });
    const place = PLACES[d.set] ?? { tint: null, gloss: 0, edge: 0.4 };
    page.classList.add("story");

    const cv = document.createElement("canvas");
    cv.width = W * px; cv.height = H * px; cv.className = "world";
    root.insertBefore(cv, page);
    const g = cv.getContext("2d", { alpha: false });
    g.imageSmoothingQuality = "high";
    const busy = (a, b) => tick(() => {}, a, b);

    // ---------- pictures ----------
    const pictures = {};
    const load = (name) => {
      if (!pictures[name]) { const i = new Image(); i.src = S.art[name]; pictures[name] = { img: i }; }
      return pictures[name];
    };
    const canvas = (w, h) => { const c = document.createElement("canvas"); c.width = Math.max(1, Math.round(w)); c.height = Math.max(1, Math.round(h)); return c; };
    // A picture in the light of its place, and the same picture in shadow: made once.
    const lit = (name) => {
      const p = load(name);
      if (p.lit) return p;
      const { naturalWidth: w, naturalHeight: h } = p.img;
      const paint = (fill) => { const c = canvas(w, h), k = c.getContext("2d"); k.drawImage(p.img, 0, 0); k.globalCompositeOperation = "source-atop"; for (const f of fill) { k.fillStyle = f(k); k.fillRect(0, 0, w, h); } return c; };
      const tint = (k) => { const s = k.createLinearGradient(0, 0, 0, h); s.addColorStop(0, place.tint[0]); s.addColorStop(0.45, "rgba(0,0,0,0)"); s.addColorStop(1, place.tint[1]); return s; };
      p.lit = paint(place.tint ? [tint] : []);
      p.dark = paint([() => "rgba(3,14,10,.78)"]);
      p.w = w; p.h = h;
      p.head = crown(p.img);
      return p;
    };
    /** Where the head is in a picture of somebody (or the heads of a group), in parts of it: as
     * wide as the top of the picture is, and about as high as it is wide. */
    const crown = (img) => {
      const n = 96, k = canvas(n, n).getContext("2d", { willReadFrequently: true });
      k.drawImage(img, 0, 0, n, n);
      const px4 = k.getImageData(0, 0, n, n).data, solid = (x, y) => px4[(y * n + x) * 4 + 3] > 128, all = [...Array(n).keys()];
      const top = Math.max(0, all.findIndex((y) => all.filter((x) => solid(x, y)).length > 2)), deep = Math.round((n - top) * 0.16), rows = all.slice(top, top + deep);
      const cols = all.filter((x) => rows.filter((y) => solid(x, y)).length > deep * 0.45);
      // Whether the picture is there at (u, v), and how much of its frame it fills.
      const on = (u, v) => u >= 0 && u < 1 && v >= 0 && v < 1 && solid((u * n) | 0, (v * n) | 0), share = all.reduce((sum, y) => sum + all.filter((x) => solid(x, y)).length, 0) / (n * n);
      if (!cols.length) return { x0: 0.35, x1: 0.65, y0: 0, y1: 0.2, on, share };
      const x0 = cols[0] / n, x1 = (cols[cols.length - 1] + 1) / n, y0 = top / n, high = ((x1 - x0) * img.naturalWidth) / img.naturalHeight;
      return { x0, x1, y0, y1: y0 + Math.min(0.42, Math.max(0.13, high)), on, share };
    };
    if (d.set) load(`set-${d.set}`);

    // ---------- the camera ----------
    const shots = (d.camera ?? []).map(pick);
    const roams = shots.some((s) => s.on_set);
    const quakes = (d.fx ?? []).filter((f) => f.fx === "quake" || f.quake);
    shots.forEach((s, i) => { if (i) busy(s.t, s.t + (s.dur ?? 1.4)); });
    function camera(t) {
      // A shot with `on_set` looks at a point of the picture itself, so a long pan works in every shape.
      const seen = shots.map((s) => (s.on_set ? { ...s, x: 50 + ((inSet(s.x, 0)[0] / W) * 100 - 50) / SET, y: 50 + ((inSet(0, s.y)[1] / H) * 100 - 50) / SET } : s));
      let c = { x: 50, y: 50, zoom: 1, ...(seen[0] ?? {}) };
      for (const s of seen.slice(1)) {
        const k = ease((t - s.t) / (s.dur ?? 1.4));
        if (k > 0) c = { x: mix(c.x, s.x ?? c.x, k), y: mix(c.y, s.y ?? c.y, k), zoom: mix(c.zoom, s.zoom ?? c.zoom, k) };
      }
      // Never quite still: a slow push in of the picture, which has no words in it.
      c.zoom *= 1 + (d.drift ?? 0.035) * ease(t / Math.max(1, S.dur));
      let dx = 0, dy = 0;
      for (const q of quakes) {
        const u = t - q.t, a = (q.quake ?? q.amt ?? 1) * 1.1 * U;
        if (u > 0 && u < 0.6) { const f = Math.exp(-u * 8); dx += a * f * Math.sin(u * 62); dy += a * f * Math.cos(u * 71); }
      }
      return { x: (c.x / 100) * W, y: (c.y / 100) * H, z: c.zoom, dx, dy };
    }
    quakes.forEach((q) => busy(q.t, q.t + 0.6));
    // Where a point of the stage is on screen. `depth` under 1 is further away and moves less.
    const onto = (c, x, y, depth = 1) => {
      const z = 1 + (c.z - 1) * depth, cx = W / 2 + (c.x - W / 2) * depth, cy = H / 2 + (c.y - H / 2) * depth;
      // The camera never looks past the edge of the picture.
      const b = roams ? setBox() : { x: 0, y: 0, w: W, h: H }, hw = W / 2 / z, hh = H / 2 / z;
      const ex = clamp(cx, b.x + hw, b.x + b.w - hw), ey = clamp(cy, b.y + hh, b.y + b.h - hh);
      return [W / 2 + (x - ex) * z + c.dx * depth, H / 2 + (y - ey) * z + c.dy * depth, z];
    };

    // Where the picture of the place lies. A thing with `on_set` counts its x, y and h in
    // hundredths of that picture, so it stays on its desk or board in every shape of film.
    const SET = 0.86;
    let box = null;
    const setBox = () => {
      if (box) return box;
      const { img } = load(`set-${d.set}`), at = pick({ x: 50, y: 60, ...(d.set_at ?? {}) });
      const k = Math.max(W / img.naturalWidth, H / img.naturalHeight) * (at.zoom ?? 1.02), w = img.naturalWidth * k, h = img.naturalHeight * k;
      return (box = { img, x: -(w - W) * (at.x / 100), y: -(h - H) * (at.y / 100), w, h });
    };
    const inSet = (x, y) => { const b = setBox(); return [b.x + (x / 100) * b.w, b.y + (y / 100) * b.h]; };
    function drawSet(c) {
      if (!d.set) { g.fillStyle = "#04140d"; g.fillRect(0, 0, W, H); return; }
      const b = setBox(), [x, y, z] = onto(c, b.x, b.y, SET);
      g.drawImage(b.img, x, y, b.w * z, b.h * z);
    }

    // ---------- light ----------
    const glowSprite = (() => { const c = canvas(256, 256), k = c.getContext("2d"), s = k.createRadialGradient(128, 128, 0, 128, 128, 128); s.addColorStop(0, "rgba(255,214,128,1)"); s.addColorStop(0.35, "rgba(255,196,92,.42)"); s.addColorStop(1, "rgba(255,180,60,0)"); k.fillStyle = s; k.fillRect(0, 0, 256, 256); return c; })();
    const shadowSprite = (() => { const c = canvas(256, 64), k = c.getContext("2d"); k.scale(1, 0.25); const s = k.createRadialGradient(128, 128, 0, 128, 128, 128); s.addColorStop(0, "rgba(0,0,0,.85)"); s.addColorStop(0.5, "rgba(0,0,0,.45)"); s.addColorStop(1, "rgba(0,0,0,0)"); k.fillStyle = s; k.fillRect(0, 0, 256, 256); return c; })();
    const add = (sprite, x, y, w, h, a) => { if (a <= 0) return; g.save(); g.globalCompositeOperation = "lighter"; g.globalAlpha = Math.min(1, a); g.drawImage(sprite, x - w / 2, y - h / 2, w, h); g.restore(); };

    // ---------- the cast ----------
    // How a thing comes in: what is added to its own place while k goes from 0 to 1.
    const ENTER = {
      fade: { dur: 0.7, f: (k) => ({ a: ease(k) }) },
      rise: { dur: 0.8, f: (k) => ({ a: clamp(k * 2.5), y: (1 - spring(k)) * 26 * U }) },
      left: { dur: 0.9, f: (k) => ({ a: clamp(k * 4), x: -(1 - out3(k)) * 60 * U, rot: (1 - out3(k)) * -4 }) },
      right: { dur: 0.9, f: (k) => ({ a: clamp(k * 4), x: (1 - out3(k)) * 60 * U, rot: (1 - out3(k)) * 4 }) },
      pop: { dur: 0.7, f: (k) => ({ a: clamp(k * 4), s: 0.4 + 0.6 * spring(k) }) },
      // Falls in, lands, and gives a little.
      drop: { dur: 0.75, f: (k) => { const land = 0.55; if (k < land) return { a: clamp(k * 6), y: -Math.pow(1 - Math.pow(k / land, 2), 1) * 90 * U, sy: 1.04, sx: 0.98 }; const u = (k - land) / (1 - land); return { a: 1, sy: 1 - 0.13 * Math.exp(-5 * u) * Math.cos(9 * u), sx: 1 + 0.09 * Math.exp(-5 * u) * Math.cos(9 * u) }; } },
    };
    const cast = (d.cast ?? []).map((raw, i) => {
      const a = { idle: "breathe", ...pick(raw), i };
      const acts = (a.acts ?? []).map(pick);
      [a.art, ...acts.map((x) => x.art)].filter(Boolean).forEach(load);
      const enter = ENTER[a.enter ?? "rise"] ?? ENTER.rise;
      a.t = a.t ?? -9;
      if (a.t > -1) busy(a.t, a.t + enter.dur);
      acts.forEach((x) => busy(x.t, x.t + (x.dur ?? DUR[x.do] ?? 0.6)));
      return { ...a, acts, how: enter };
    });
    function stateOf(a, t) {
      if (t < a.t) return null;
      const X = (v) => (a.on_set ? inSet(v, 0)[0] : (v / 100) * W), Y = (v) => (a.on_set ? inSet(0, v)[1] : (v / 100) * H), HI = (v) => (a.on_set ? (v / 100) * setBox().h : v * U);
      const s = { x: X(a.x), y: Y(a.y), h: HI(a.h), rot: a.rot ?? 0, a: a.alpha ?? 1, sx: 1, sy: 1, lift: 0, art: a.art, dark: 0, glow: 0 };
      const e = a.how.f(clamp((t - a.t) / a.how.dur));
      s.a *= e.a ?? 1; s.x += e.x ?? 0; s.rot += e.rot ?? 0; s.sx *= (e.sx ?? 1) * (e.s ?? 1); s.sy *= (e.sy ?? 1) * (e.s ?? 1);
      if (e.y) { if (e.y < 0) s.lift = -e.y; s.y += e.y; }
      for (const x of a.acts) {
        const u = t - x.t;
        if (u <= 0) continue;
        const dur = x.dur ?? DUR[x.do] ?? 0.6, k = clamp(u / dur), end = u >= dur;
        switch (x.do) {
          case "move": { const m = ease(k); if (x.x != null) s.x = mix(s.x, X(x.x), m); if (x.y != null) s.y = mix(s.y, Y(x.y), m); if (x.h != null) s.h = mix(s.h, HI(x.h), m); if (x.steps && !end) { const st = Math.abs(Math.sin(k * Math.PI * x.steps)); s.lift += st * 1.6 * U; s.y -= st * 1.6 * U; s.rot += Math.sin(k * TAU * x.steps * 0.5) * 2; } break; }
          case "hop": if (!end) { const v = 4 * k * (1 - k); s.lift += v * (x.amt ?? 6) * U; s.y -= v * (x.amt ?? 6) * U; s.sy *= 1 + 0.06 * Math.sin(k * Math.PI) - 0.08 * (k > 0.9 ? 1 : 0); } break;
          case "shake": if (!end) s.x += Math.sin(u * 46) * (1 - k) * (x.amt ?? 1.2) * U; break;
          case "tilt": s.rot = mix(s.rot, x.rot, out3(k)); break;
          case "swing": { // up, and down hard on its mark
            const up = 0.62; s.rot += k < up ? mix(0, x.back ?? 26, ease(k / up)) : mix(x.back ?? 26, x.rot ?? -8, Math.pow((k - up) / (1 - up), 2)); if (end) s.rot += (x.rot ?? -8) * (Math.exp(-(u - dur) * 6) - 1) * 0.6; break; }
          case "swap": { if (u > 0) s.art = x.art; const p = 1 - Math.exp(-7 * (u / dur)) * Math.cos(10 * (u / dur)); if (u < dur * 2) { s.sy *= mix(0.86, 1, p); s.sx *= mix(1.1, 1, p); } break; }
          case "flip": s.sx *= end ? (x.keep ? -1 : 1) : Math.cos(k * Math.PI * (x.turns ?? 2)); break;
          case "dim": s.dark = mix(s.dark, x.to ?? 1, ease(k)); break;
          case "light": s.dark = mix(s.dark, 0, ease(k)); break;
          case "glow": s.glow = mix(s.glow, x.to ?? 1, ease(k)); break;
          case "strain": s.sy *= 1 - 0.05 * ease(k) + 0.012 * Math.sin(u * 40) * (end ? 0 : 1); s.sx *= 1 + 0.03 * ease(k); s.x += end ? 0 : Math.sin(u * 52) * 0.35 * U; break;
          case "leave": { const m = Math.pow(k, 2); s.a *= 1 - ease(k); s.x += (x.to === "left" ? -1 : x.to === "right" ? 1 : 0) * m * 70 * U; if (x.to === "up") s.y -= m * 60 * U; if (x.to === "down") s.y += m * 40 * U; break; }
        }
      }
      // Alive while nothing happens: a breath, or a slow float.
      const w = t * 1.5 + a.i * 2.1;
      if (a.idle === "breathe") { s.sy *= 1 + 0.006 * Math.sin(w); s.rot += 0.35 * Math.sin(w * 0.53 + 1); }
      if (a.idle === "float") { const f = Math.sin(w * 0.9) * 0.7 * U; s.y += f - 0.7 * U; s.lift += 1.2 * U; s.rot += 0.8 * Math.sin(w * 0.6); }
      return s.a > 0.002 ? s : null;
    }
    function drawCast(c, t, a) {
      const s = stateOf(a, t);
      if (!s) return;
      const p = lit(s.art), depth = a.depth ?? (a.on_set ? SET : 1);
      const h = s.h, w = (h * p.w) / p.h;
      const [x, y, z] = onto(c, s.x, s.y, depth);
      const pivot = a.pivot ?? [0.5, 1]; // where it turns: its feet
      if (s.glow > 0) add(glowSprite, x, y - h * z * 0.5, h * z * 1.9, h * z * 1.9, s.glow * 0.75);
      if (a.shadow !== false && !a.pivot) {
        const [fx, fy] = onto(c, s.x, s.y + s.lift, depth);
        const far = clamp(1 - s.lift / (34 * U), 0.15, 1);
        g.globalAlpha = s.a * 0.62 * far;
        const sw = w * z * (a.shadow ?? 0.92) * mix(1.25, 1, far);
        g.drawImage(shadowSprite, fx - sw / 2, fy - sw * 0.085, sw, sw * 0.17);
        g.globalAlpha = 1;
        if (place.gloss && depth === 1 && a.mirror !== false) {
          // Its image in the polished floor, fading out.
          g.save(); g.globalAlpha = s.a * place.gloss; g.translate(fx, fy + s.lift * z); g.scale(z * s.sx, -z * s.sy); g.drawImage(p.lit, -w / 2, -h, w, h); g.restore();
        }
      }
      g.save();
      // Stands behind something in the picture (a desk): seen only above that line.
      if (a.behind != null) { const [, by] = onto(c, ...inSet(0, a.behind), SET); g.beginPath(); g.rect(0, 0, W, by); g.clip(); }
      g.translate(x + w * z * (pivot[0] - 0.5), y - h * z * (1 - pivot[1]));
      g.rotate((s.rot * Math.PI) / 180);
      g.scale(z * s.sx * (a.flip ? -1 : 1), z * s.sy);
      const put = (img, al) => { if (al > 0.004) { g.globalAlpha = al; g.drawImage(img, -w * pivot[0], -h * pivot[1], w, h); } };
      put(p.lit, s.a);
      put(p.dark, s.a * s.dark);
      g.restore();
    }

    /** How wide and high the words themselves are: a line's box is as wide as it may get, and a
     * crooked stamp reaches a little higher than its box. */
    M.ink = (e) => {
      const each = [...e.querySelectorAll(":scope > .w")], h = e.offsetHeight;
      const w = each.length ? Math.max(...each.map((p) => p.offsetLeft + p.offsetWidth)) - Math.min(...each.map((p) => p.offsetLeft)) : e.offsetWidth;
      const turn = Math.abs(Math.sin((Number(e.dataset.rot ?? 0) * Math.PI) / 180));
      return [w, h + turn * w * 0.5];
    };
    /** Where the heads are at `t`, for the check that no words stand on one (motion.mjs). */
    const THINGS = /^(icon-|set-|director-chair|gavel|stamp|tea|target|weight|minibus|laptop|phone|billboard|chest|scales|brake)/;
    M.heads = (t) => cast.flatMap((a) => {
      const s = stateOf(a, t);
      if (!s || s.a < 0.5 || THINGS.test(s.art)) return [];
      const p = lit(s.art), [x, y, z] = onto(camera(t), s.x, s.y, a.depth ?? (a.on_set ? SET : 1)), h = s.h * z * s.sy, w = (h * p.w) / p.h;
      const [l, r] = s.sx < 0 ? [1 - p.head.x1, 1 - p.head.x0] : [p.head.x0, p.head.x1];
      return [{ who: s.art, left: x + (l - 0.5) * w, right: x + (r - 0.5) * w, top: y - h * (1 - p.head.y0), bottom: y - h * (1 - p.head.y1) }];
    });
    /** Every picture on the stage at `t`, and whether it is there at a point of its frame. */
    M.pictures = (t) => cast.flatMap((a) => {
      const s = stateOf(a, t);
      if (!s || s.a < 0.5 || s.dark > 0.8 || /^set-/.test(s.art)) return [];
      const c = camera(t), p = lit(s.art), [x, y, z] = onto(c, s.x, s.y, a.depth ?? (a.on_set ? SET : 1)), h = s.h * z * Math.abs(s.sy), w = (h * p.w) / p.h;
      const floor = a.behind != null ? onto(c, ...inSet(0, a.behind), SET)[1] : H;
      const turned = s.sx < 0 !== !!a.flip, top = y - h;
      return [{ who: s.art, left: x - w / 2, top, w, h, share: p.head.share, on: (u, v) => top + v * h < floor && p.head.on(turned ? 1 - u : u, v) }];
    });

    // ---------- effects ----------
    const fxs = (d.fx ?? []).map(pick);
    fxs.forEach((f) => [f.post?.art, f.post?.with].filter(Boolean).forEach(load));
    let onSet = false; // while an effect with `on_set` is drawn
    const P = (at) => (onSet ? inSet(...at) : [(at[0] / 100) * W, (at[1] / 100) * H]);
    const coin = (() => { // a gold coin, drawn once
      const c = canvas(128, 128), k = c.getContext("2d");
      const s = k.createRadialGradient(46, 40, 6, 64, 64, 62); s.addColorStop(0, "#fff3c4"); s.addColorStop(0.45, "#f6c453"); s.addColorStop(1, "#b9791a");
      k.fillStyle = "#9a6312"; k.beginPath(); k.arc(64, 64, 62, 0, TAU); k.fill();
      k.fillStyle = s; k.beginPath(); k.arc(64, 64, 57, 0, TAU); k.fill();
      k.strokeStyle = "rgba(140,86,12,.55)"; k.lineWidth = 5; k.beginPath(); k.arc(64, 64, 43, 0, TAU); k.stroke();
      k.fillStyle = "rgba(140,86,12,.62)"; k.beginPath(); for (let i = 0; i < 10; i++) { const r = i % 2 ? 12 : 27, an = -Math.PI / 2 + (i * Math.PI) / 5; k.lineTo(64 + r * Math.cos(an), 64 + r * Math.sin(an)); } k.fill();
      return c;
    })();
    const pin = (() => { // a dressmaker's pin with a gold head, drawn once
      const c = canvas(128, 128), k = c.getContext("2d"), s = k.createLinearGradient(58, 0, 70, 0);
      s.addColorStop(0, "#8d9a9c"); s.addColorStop(0.45, "#ffffff"); s.addColorStop(1, "#7d8a8c");
      k.fillStyle = s; k.beginPath(); k.moveTo(60, 22); k.lineTo(68, 22); k.lineTo(66, 104); k.lineTo(64, 126); k.lineTo(62, 104); k.fill();
      const b = k.createRadialGradient(59, 12, 1, 64, 16, 15); b.addColorStop(0, "#fff3c4"); b.addColorStop(0.5, "#f6c453"); b.addColorStop(1, "#9a6312");
      k.fillStyle = b; k.beginPath(); k.arc(64, 16, 14, 0, TAU); k.fill();
      return c;
    })();
    // Small posts, as the AI team makes them: a picture, a line, two words. No real text.
    const posts = Array.from({ length: 8 }, (_, i) => {
      const c = canvas(240, 300), k = c.getContext("2d");
      const skies = [["#1c6b8c", "#ffc27a"], ["#0e5b43", "#ffe2a0"], ["#6b3b7a", "#ff9e7a"], ["#0b4f6c", "#8fe0d0"], ["#8a4b1f", "#ffd59a"], ["#1b4a8f", "#f7b0a0"], ["#2f6a46", "#f4e2a8"], ["#7a2f3f", "#ffc18a"]][i];
      const round = (x, y, w, h, r) => { k.beginPath(); k.roundRect(x, y, w, h, r); };
      k.fillStyle = "#fbfaf4"; round(0, 0, 240, 300, 20); k.fill(); k.save(); round(10, 10, 220, 190, 14); k.clip();
      const s = k.createLinearGradient(0, 10, 0, 200); s.addColorStop(0, skies[0]); s.addColorStop(0.75, skies[1]); k.fillStyle = s; k.fillRect(0, 0, 240, 210);
      k.fillStyle = "rgba(255,248,220,.95)"; k.beginPath(); k.arc(60 + ((i * 37) % 120), 92, 17, 0, TAU); k.fill();
      if (i % 2) { k.fillStyle = "rgba(10,50,40,.75)"; k.beginPath(); k.moveTo(0, 200); k.lineTo(0, 150); k.quadraticCurveTo(60, 100, 120, 150); k.quadraticCurveTo(180, 110, 240, 160); k.lineTo(240, 210); k.fill(); }
      else { k.fillStyle = "rgba(20,110,130,.8)"; k.fillRect(0, 140, 240, 70); k.fillStyle = "#f2d6a2"; k.beginPath(); k.moveTo(0, 210); k.lineTo(0, 176); k.quadraticCurveTo(120, 160, 240, 188); k.lineTo(240, 210); k.fill(); }
      k.restore(); k.fillStyle = "#0b5a37"; round(18, 218, 150 + ((i * 23) % 50), 14, 7); k.fill(); k.fillStyle = "#b9c2ba"; round(18, 244, 196, 10, 5); k.fill(); round(18, 264, 120 + ((i * 31) % 60), 10, 5); k.fill();
      return c;
    });
    // The post that is chosen: a real picture and a few words that can be read.
    const thePost = (f) => {
      if (f.made) return f.made;
      const c = canvas(960, 1200), k = c.getContext("2d"), { img } = load(f.post.art), r = Math.max(880 / img.naturalWidth, 720 / img.naturalHeight), w = img.naturalWidth * r, h = img.naturalHeight * r;
      k.fillStyle = "#fbfaf4"; k.beginPath(); k.roundRect(0, 0, 960, 1200, 80); k.fill();
      k.save(); k.beginPath(); k.roundRect(40, 40, 880, 720, 56); k.clip(); k.drawImage(img, 40 - (w - 880) * ((f.post.x ?? 50) / 100), 40 - (h - 720) * ((f.post.y ?? 50) / 100), w, h); k.restore();
      if (f.post.with) { const { img: i } = load(f.post.with), hh = 560, ww = (hh * i.naturalWidth) / i.naturalHeight; k.drawImage(i, 480 - ww / 2, 752 - hh, ww, hh); }
      // A line too long for the post goes on two lines; past that its letters get smaller. They are never squeezed.
      const write = (size) => { k.font = `750 ${size}px ${getComputedStyle(root).fontFamily}`; return size; }, wide = (l) => k.measureText(l).width;
      let size = write(f.post.size ?? 92), lines = String(f.post.text).split("\n");
      if (lines.length === 1 && wide(lines[0]) > 832) {
        const parts = lines[0].split(" "), cuts = parts.slice(1).map((_, i) => [parts.slice(0, i + 1).join(" "), parts.slice(i + 1).join(" ")]);
        lines = cuts.sort((p, q) => Math.max(...p.map(wide)) - Math.max(...q.map(wide)))[0] ?? lines;
      }
      size = write(Math.min(size, Math.floor((size * 832) / Math.max(...lines.map(wide)))));
      k.fillStyle = "#0b4a30"; k.textBaseline = "top";
      lines.forEach((l, i) => k.fillText(l, 64, 822 + i * size * 1.24));
      k.fillStyle = "#e9a92e"; k.beginPath(); k.roundRect(64, 1090, 250, 44, 22); k.fill(); k.fillStyle = "#cfd8d1"; k.beginPath(); k.roundRect(340, 1090, 380, 44, 22); k.fill();
      return (f.made = c);
    };
    // Giant words behind the people (paint, `style: wall`): `at` is their middle in the frame, `w`
    // how much of its width they may fill, `size` how tall their letters may be at most.
    const wall = (f, t) => {
      if (!f.made) {
        const lines = f.text.split("\n"), font = (n) => `800 ${n}px ${getComputedStyle(root).fontFamily}`, m = canvas(8, 8).getContext("2d");
        m.font = font(100);
        const wide = Math.max(...lines.map((l) => m.measureText(l).width)), size = Math.min((((f.w ?? 88) / 100) * W * 100) / wide, (f.size ?? 34) * U), lead = size * (S.lang === "hi" ? 1.3 : 1.02);
        const w = (wide * size) / 100 + size * 0.3, h = lead * lines.length + size * 0.3, q = canvas(Math.ceil(w * px), Math.ceil(h * px)), k = q.getContext("2d");
        k.scale(px, px); k.font = font(size); k.textAlign = "center"; k.textBaseline = "middle"; if ("letterSpacing" in k && S.lang !== "hi") k.letterSpacing = `${-0.03 * size}px`;
        const [a, b] = { good: ["#7ff5c3", "#1fa56d"], bad: ["#ff9a86", "#c8362a"], white: ["#ffffff", "#cfe3d8"] }[f.tone] ?? ["#fff0c4", "#e2aa3e"];
        k.shadowColor = "rgba(0,10,6,.6)"; k.shadowBlur = size * 0.12 * px; k.shadowOffsetY = size * 0.03 * px;
        lines.forEach((l, i) => { const y = size * 0.15 + lead * (i + 0.54), ink = k.createLinearGradient(0, y - size * 0.42, 0, y + size * 0.42); ink.addColorStop(0, a); ink.addColorStop(1, b); k.fillStyle = ink; k.fillText(l, w / 2, y); });
        f.made = q; f.box = [w, h];
      }
      const [w, h] = f.box, k = out3((t - f.t) / 0.6), x = Math.round((f.at[0] / 100) * W - w / 2), y = Math.round((f.at[1] / 100) * H - h / 2);
      const there = 1 - ease((t - (f.out ?? 1e9)) / 0.3);
      // The place steps back a little, so the words and the people stand out without a shade.
      g.fillStyle = `rgba(2,12,8,${(f.dim ?? 0.45) * ease((t - f.t) / 0.4) * there})`; g.fillRect(0, 0, W, H);
      g.save(); g.globalAlpha = there; g.beginPath(); g.rect(x, y, w, h); g.clip(); g.drawImage(f.made, x, k >= 1 ? y : y + (1 - k) * h, w, h); g.restore();
    };
    /** The place of post `i` on its wall. Each leans a little there, but the gaps are even
     * (owner, 2026-12-27: "here the spacing is inconsistent"), and a last row that is not full
     * stands in the middle. */
    // A big wall picks the number of cards in a row itself: the one that makes the cards largest
    // with the same air on all sides, a full last row before a short one. A few cards keep `cols`.
    const grid = (f) => {
      const n = f.n ?? 60, [a, b, w, h] = f.wall ?? [6, 8, 88, 56], wide = (w / 100) * W, high = (h / 100) * H;
      const size = (c) => Math.min((wide / c) * 0.8, (high / Math.ceil(n / c)) * 0.62), given = f.cols ?? (SHAPE === "tall" ? 6 : SHAPE === "square" ? 8 : 12);
      const worth = (c) => size(c) * (n % c ? 0.9 : 1), cols = n > 12 ? [...Array(n).keys()].map((c) => c + 1).reduce((p, c) => (worth(c) > worth(p) + 0.01 ? c : p), 1) : given;
      const rows = Math.ceil(n / cols), s = size(cols), most = n > 12 ? [1.6 * s, 1.85 * s] : [1e9, 1e9];
      return { cols, rows, size: s, dx: Math.min(wide / cols, most[0]), dy: Math.min(high / rows, most[1]), x: (a / 100) * W + wide / 2, y: (b / 100) * H + high / 2, short: (rows * cols - n) / 2 };
    };
    const onWall = (f, i) => {
      const m = (f.grid ??= grid(f)), row = Math.floor(i / m.cols);
      return { x: m.x + ((i % m.cols) + (row === m.rows - 1 ? m.short : 0) - (m.cols - 1) / 2) * m.dx, y: m.y + (row - (m.rows - 1) / 2) * m.dy, size: m.size };
    };
    const FX = {
      // Words painted on something in the picture, as with a brush, from left to right.
      // `style: wall`: giant words that rise behind the people and stand still in the picture.
      paint: { dur: (f) => (f.dur ?? 1.4) + 0.1, f: (f, t, c) => {
        if (f.style === "wall") return wall(f, t);
        if (!f.made) {
          const q = canvas(2400, 420), k = q.getContext("2d"); k.font = `${f.weight ?? 780} 260px ${getComputedStyle(root).fontFamily}`; k.textAlign = "center"; k.textBaseline = "middle"; k.fillStyle = f.color ?? "#0b4a30"; k.fillText(f.text, 1200, 218, 2340); f.wide = Math.min(2340, k.measureText(f.text).width); f.made = q;
        }
        const k = ease((t - f.t) / (f.dur ?? 1.4)), w = (f.w / 100) * setBox().w, u = w / f.wide, [x, y, z] = onto(c, ...inSet(...f.at), SET), full = 2400 * u * z, high = 420 * u * z, seen = (1200 - f.wide / 2 + f.wide * k) / 2400;
        f.sign = { who: `the sign "${f.text}"`, left: x - (f.wide * u * z) / 2, top: y - 130 * u * z, w: f.wide * u * z, h: 260 * u * z, share: 1, on: (p, q) => p >= 0 && p <= 1 && q >= 0 && q <= 1 };
        g.save(); g.globalAlpha = 1 - ease((t - (f.out ?? 1e9)) / 0.4); g.beginPath(); g.rect(x - full / 2, y - high / 2, full * seen, high); g.clip(); g.drawImage(f.made, x - full / 2, y - high / 2, full, high); g.restore();
      } },
      // A lamp that comes on.
      lamp: { dur: () => 0.5, f: (f, t, c) => { const k = clamp((t - f.t) / 0.12) * (0.75 + 0.25 * Math.cos(Math.min(t - f.t, 0.4) * 40)) * (1 - ease((t - (f.out ?? 1e9)) / 0.4)), [x, y, z] = onto(c, ...P(f.at), onSet ? SET : 1), r = (f.size ?? 24) * U * z; add(glowSprite, x, y, r * 2, r * 2, k * (f.amt ?? 0.8)); } },
      // Money that changes hands: coins thrown in arcs from one place to another (`style: pin`: pins).
      coins: { dur: (f) => (f.dur ?? 1.6) + 0.9, f: (f, t, c) => {
        const n = f.n ?? 16, dur = f.dur ?? 1.6, [x0, y0] = P(f.from), [x1, y1] = P(f.to);
        for (let i = 0; i < n; i++) {
          const k = (t - f.t - (i / n) * dur) / 0.85;
          if (k <= 0 || k >= 1) continue;
          const sx = x1 + (rnd(i) - 0.5) * 9 * U, sy = y1 + (rnd(i + 9) - 0.5) * 7 * U;
          const [x, y, z] = onto(c, mix(x0, sx, k), mix(y0, sy, k) - 4 * k * (1 - k) * (f.arc ?? 26) * U * (0.8 + 0.4 * rnd(i + 5)));
          const r = (f.size ?? 3.4) * U * z, turn = Math.cos(k * 9 + i);
          g.save(); g.translate(x, y); g.rotate(rnd(i + 3) * 0.8 - 0.4); g.globalAlpha = clamp(k * 10) * clamp((1 - k) * 9); if (f.style === "pin") { g.rotate(k * 7 + i); g.drawImage(pin, -r, -r, 2 * r, 2 * r); } else { g.scale(Math.max(0.16, Math.abs(turn)), 1); g.drawImage(coin, -r, -r, 2 * r, 2 * r); } g.restore();
        }
      } },
      // Gold sparks from one point: something has landed, or been decided.
      burst: { dur: () => 1.1, f: (f, t, c) => {
        const u = t - f.t, [x, y, z] = onto(c, ...P(f.at)), n = f.n ?? 26, R = (f.size ?? 24) * U * z;
        if (u < 0.5) add(glowSprite, x, y, R * 2.4 * out3(u / 0.4), R * 2.4 * out3(u / 0.4), (1 - u / 0.5) * 0.9);
        for (let i = 0; i < n; i++) { const an = (i / n) * TAU + rnd(i) * 0.5, k = out3(u / (0.6 + 0.5 * rnd(i + 4))), rr = R * (0.55 + 0.7 * rnd(i + 7)) * k, a = 1 - k; if (a <= 0.01) continue;
          g.save(); g.globalAlpha = a; g.translate(x + Math.cos(an) * rr, y + Math.sin(an) * rr + u * u * 20 * U); g.rotate(an); g.fillStyle = f.color ?? (i % 3 ? "#ffd98a" : "#fff6dc"); const l = (1.8 - k) * 1.1 * U * z; g.fillRect(-l, -0.18 * U * z, 2 * l, 0.36 * U * z); g.restore(); }
      } },
      // Dust pushed out along the floor by something heavy.
      dust: { dur: () => 1.0, f: (f, t, c) => {
        const u = t - f.t, [x, y, z] = onto(c, ...P(f.at)), R = (f.size ?? 30) * U * z;
        for (let i = 0; i < 18; i++) { const an = (i / 18) * TAU, k = out3(u / 0.95), r = (1.6 + 2.6 * rnd(i)) * U * z * (0.6 + k); g.globalAlpha = 0.62 * (1 - k); const dx = x + Math.cos(an) * R * k * (0.7 + 0.5 * rnd(i + 2)), dy = y + Math.sin(an) * R * 0.22 * k - k * 1.5 * U; g.drawImage(puffSprite, dx - r * 2.1, dy - r * 1.4, r * 4.2, r * 2.8); }
        g.globalAlpha = 1;
      } },
      confetti: { dur: () => 2.6, f: (f, t, c) => {
        const u = t - f.t, [x0, y0] = P(f.at), n = f.n ?? 70, col = ["#f1b94a", "#ffd98a", "#2aa56f", "#8ef0bf", "#ff8f6b", "#fff6dc"];
        for (let i = 0; i < n; i++) { const an = -Math.PI / 2 + (rnd(i) - 0.5) * 2.4, v = (55 + 70 * rnd(i + 3)) * U, drag = (1 - Math.exp(-2.2 * u)) / 2.2; const [x, y, z] = onto(c, x0 + Math.cos(an) * v * drag, y0 + Math.sin(an) * v * drag * 1.25 + 22 * u * u * U);
          g.save(); g.globalAlpha = clamp((2.6 - u) / 0.7); g.translate(x, y); g.rotate(u * 5 * (rnd(i + 8) - 0.5) + i); g.scale(1, Math.cos(u * 9 + i)); g.fillStyle = col[i % col.length]; g.fillRect(-0.7 * U * z, -0.45 * U * z, 1.4 * U * z, 0.9 * U * z); g.restore(); }
      } },
      // Steam over a hot drink: slow and soft, so it is calm time for the filmer.
      steam: { dur: () => 0, f: (f, t, c) => {
        const [x, y, z] = onto(c, ...P(f.at), f.depth ?? 1), a = (f.amt ?? 1) * ease((t - f.t) / 1.2) * (1 - ease((t - (f.out ?? 1e9)) / 1.5));
        if (a <= 0) return;
        for (let i = 0; i < 7; i++) { const k = ((t * 0.16 + i / 7) % 1), r = (1.6 + 5.5 * k) * U * z; add(steamSprite, x + Math.sin(k * 5 + i * 1.7) * 2.2 * U * z, y - k * 21 * U * z, r * 2, r * 2.8, a * 0.62 * Math.sin(k * Math.PI)); }
      } },
      // A light that picks one thing out while the rest of the stage goes dark.
      spot: { dur: () => 0.8, f: (f, t, c) => {
        const k = ease((t - f.t) / 0.7) * (1 - ease((t - (f.out ?? 1e9)) / 0.6));
        if (k <= 0) return;
        const [x, y, z] = onto(c, ...P(f.at)), r = (f.size ?? 34) * U * z, s = g.createRadialGradient(x, y, r * 0.5, x, y, r * 1.7);
        s.addColorStop(0, "rgba(1,8,6,0)"); s.addColorStop(1, `rgba(1,8,6,${0.78 * k})`); g.fillStyle = s; g.fillRect(0, 0, W, H);
        add(glowSprite, x, y, r * 2.6, r * 2.6, 0.18 * k);
      } },
      // An arrow that flies to its mark and stays in it, trembling for a moment.
      arrow: { dur: () => 0.9, f: (f, t, c) => {
        const u = t - f.t, k = Math.pow(clamp(u / 0.32), 1.4), [x0, y0] = P(f.from), [x1, y1] = P(f.to), bow = (q) => [mix(x0, x1, q), mix(y0, y1, q) - 4 * q * (1 - q) * (f.arc ?? 8) * U];
        const [ax, ay] = bow(k), [bx, by] = bow(Math.max(0, k - 0.02));
        const [x, y, z] = onto(c, ax, ay), L = (f.size ?? 17) * U * z, end = k >= 1 ? Math.sin((u - 0.32) * 70) * Math.exp(-(u - 0.32) * 7) * 0.09 : 0;
        const an = (k >= 1 ? Math.atan2(...((p, q) => [q[1] - p[1], q[0] - p[0]])(bow(0.97), bow(1))) : Math.atan2(ay - by, ax - bx || 1e-6)) + end;
        g.save(); g.globalAlpha = 1 - ease((t - (f.out ?? 1e9)) / 0.4); g.translate(x, y); g.rotate(an); const w = 0.075 * L;
        g.shadowColor = "rgba(0,0,0,.4)"; g.shadowBlur = 10 * px; g.shadowOffsetY = 6 * px;
        const s = g.createLinearGradient(0, -w * 0.3, 0, w * 0.3); s.addColorStop(0, "#ffe2a0"); s.addColorStop(1, "#b9791a"); g.fillStyle = s; g.fillRect(-L, -w * 0.18, L * 0.96, w * 0.36);
        g.shadowColor = "transparent";
        g.fillStyle = f.feather ?? "#f7ecd0"; for (const q of [-1, 1]) { g.beginPath(); g.moveTo(-L, 0); g.lineTo(-L * 1.05, q * w * 1.0); g.lineTo(-L * 0.85, q * w * 1.0); g.lineTo(-L * 0.76, 0); g.fill(); }
        if (k < 1) { g.fillStyle = "#f6c453"; g.beginPath(); g.moveTo(0, 0); g.lineTo(-L * 0.1, -w * 0.5); g.lineTo(-L * 0.1, w * 0.5); g.fill(); }
        g.restore();
      } },
      // A flood of small posts from one place, each to its own place on a wall in the air.
      // Behind the cast unless `over`; the chosen one always comes to the front.
      posts: { split: true, dur: (f) => (f.dur ?? 2.6) + 1, f: (f, t, c, pass) => {
        const n = f.n ?? 60, dur = f.dur ?? 2.6, [x0, y0] = P(f.from), pick1 = f.keep ?? -1;
        const out = f.out ?? 1e9, chosen = f.choose ?? 1e9;
        const order = [...Array(n).keys()].sort((p, q) => (p === pick1) - (q === pick1));
        for (const i of order) {
          const k = (t - f.t - (i / n) * dur) / 0.9;
          if (k <= 0) continue;
          const front = f.over || (i === pick1 && t > chosen);
          if (front !== (pass === "chosen")) continue;
          const e = out3(k), odd = (rnd(i) - 0.5) * 0.35;
          let { x, y, size } = onWall(f, i), al = clamp(k * 5), rot = odd * 0.5, turn = 1;
          y += Math.sin(t * 0.9 + i) * 0.35 * U * clamp(k - 1);
          x = mix(x0, x, e); y = mix(y0, y, e) - 4 * e * (1 - e) * 16 * U * (0.4 + rnd(i + 2)); size *= mix(0.3, 1, e); turn = k < 1 ? Math.cos((1 - e) * 5) : 1; rot += (1 - e) * 2 * odd * 6;
          let gold = 0;
          if (t > chosen) {
            const q = ease((t - chosen) / 0.9);
            if (i === pick1) { gold = q; const [mx, my] = P(f.hold ?? [50, 42]); x = mix(x, mx, q); y = mix(y, my, q); size = mix(size, (f.big ?? 26) * U, q); rot = mix(rot, 0, q); }
            else { al *= 1 - 0.86 * q; y += q * q * (4 + 10 * rnd(i + 6)) * U; }
          }
          if (t > out && i !== pick1) al *= 1 - ease((t - out) / 0.5);
          if (t > (f.gone ?? 1e9)) al *= 1 - ease((t - f.gone) / 0.5);
          for (const [from, to] of f.leaves?.get(i) ?? []) al *= 1 - ease((t - from) / 0.4) * (1 - ease((t - to) / 0.5));
          if (al <= 0.01) continue;
          const [sx, sy, z] = onto(c, x, y, 0.95), pw = size * z, ph = pw * 1.25;
          if (gold) add(glowSprite, sx, sy, pw * 3.2, pw * 3.2, gold * 0.7);
          g.save(); g.translate(sx, sy); g.rotate(rot); g.scale(turn || 0.02, 1); g.globalAlpha = al;
          if (size > 5 * U || gold) { g.shadowColor = "rgba(0,0,0,.45)"; g.shadowBlur = 24 * px; g.shadowOffsetY = 12 * px; }
          g.drawImage(i === pick1 && f.post ? thePost(f) : posts[i % posts.length], -pw / 2, -ph / 2, pw, ph); g.restore();
          if (gold > 0.02) { g.save(); g.translate(sx, sy); g.globalAlpha = gold * al; g.strokeStyle = "#f6c453"; g.lineWidth = 0.7 * U; g.beginPath(); g.roundRect(-pw / 2 - 0.6 * U, -ph / 2 - 0.6 * U, pw + 1.2 * U, ph + 1.2 * U, 2.4 * U); g.stroke(); g.restore(); }
        }
      } },
      // A path of light from one thing to another.
      beam: { dur: (f) => (f.dur ?? 0.8) + 0.2, f: (f, t, c) => {
        const k = ease((t - f.t) / (f.dur ?? 0.8)), al = 1 - ease((t - (f.out ?? 1e9)) / 0.5);
        if (al <= 0) return;
        const pts = f.path.map((p) => onto(c, ...P(p)).slice(0, 2)), line = new Path2D(); line.moveTo(...pts[0]);
        for (let i = 1; i < pts.length; i++) { const q = pts[i], r = pts[i + 1] ?? q, m = [(q[0] + r[0]) / 2, (q[1] + r[1]) / 2]; if (i < pts.length - 1) line.quadraticCurveTo(q[0], q[1], m[0], m[1]); else line.lineTo(...q); }
        const len = pts.reduce((n, q, i) => n + (i ? Math.hypot(q[0] - pts[i - 1][0], q[1] - pts[i - 1][1]) : 0), 0);
        g.save(); g.lineCap = "round"; g.setLineDash([len * k, len * 2]);
        for (const [w, a, col] of [[2.6, 0.22, "#ffc95e"], [0.8, 0.95, "#ffe3a0"]]) { g.lineWidth = w * U; g.globalAlpha = a * al; g.strokeStyle = col; g.stroke(line); }
        g.restore();
      } },
      // A clock of so many hours that empties, or fills with parts: `steps: [{t, to}]` of the whole.
      dial: { dur: () => 0.7, f: (f, t, c) => {
        const k = spring((t - f.t) / 0.7) * (1 - ease((t - (f.out ?? 1e9)) / 0.4)), [x, y, z] = onto(c, ...P(f.at)), r = (f.size ?? 22) * U * z * k;
        if (r <= 1) return;
        let v = f.from ?? 1; for (const s of f.steps ?? []) v = mix(v, s.to, ease((t - s.t) / (s.dur ?? 1)));
        const parts = f.parts ?? 1, col = f.color ?? "#f1b94a", a0 = -Math.PI / 2;
        g.save(); g.globalAlpha = clamp((t - f.t) * 5); g.shadowColor = "rgba(0,0,0,.5)"; g.shadowBlur = 40 * px; g.shadowOffsetY = 18 * px;
        g.fillStyle = "#0c2f22"; g.beginPath(); g.arc(x, y, r, 0, TAU); g.fill(); g.shadowColor = "transparent";
        const rim = g.createLinearGradient(x - r, y - r, x + r, y + r); rim.addColorStop(0, "#ffe7ae"); rim.addColorStop(0.5, "#c98f2b"); rim.addColorStop(1, "#ffe0a0"); g.strokeStyle = rim; g.lineWidth = r * 0.075; g.beginPath(); g.arc(x, y, r, 0, TAU); g.stroke();
        const gap = parts > 1 ? 0.018 : 0;
        // What is still empty is seen too: twelve free seats, not a dark disc.
        for (let i = 0; i < parts; i++) { g.strokeStyle = "rgba(255,240,205,.14)"; g.lineWidth = r * 0.3; g.beginPath(); g.arc(x, y, r * 0.7, a0 + (i / parts + gap) * TAU, a0 + ((i + 1) / parts - gap) * TAU); g.stroke(); }
        for (let i = 0; i < parts; i++) { const from = i / parts, to = Math.min(v, (i + 1) / parts); if (to <= from) continue; g.strokeStyle = col; g.lineWidth = r * 0.3; g.beginPath(); g.arc(x, y, r * 0.7, a0 + (from + gap) * TAU, a0 + Math.max(from + gap, to - gap) * TAU); g.stroke(); }
        for (let i = 0; i < 12; i++) { const an = (i / 12) * TAU; g.strokeStyle = "rgba(255,240,205,.5)"; g.lineWidth = r * 0.018; g.beginPath(); g.moveTo(x + Math.cos(an) * r * 0.46, y + Math.sin(an) * r * 0.46); g.lineTo(x + Math.cos(an) * r * 0.5, y + Math.sin(an) * r * 0.5); g.stroke(); }
        g.restore();
      } },
      quake: { dur: () => 0.6, f: () => {} },
    };
    fxs.filter((f) => f.fx === "dial").forEach((f) => (f.steps ?? []).forEach((s) => busy(s.t, s.t + (s.dur ?? 1))));
    const puffSprite = (() => { const c = canvas(128, 128), k = c.getContext("2d"), s = k.createRadialGradient(64, 64, 0, 64, 64, 64); s.addColorStop(0, "rgba(233,220,192,.9)"); s.addColorStop(0.45, "rgba(233,220,192,.45)"); s.addColorStop(1, "rgba(233,220,192,0)"); k.fillStyle = s; k.fillRect(0, 0, 128, 128); return c; })();
    const steamSprite = (() => { const c = canvas(128, 128), k = c.getContext("2d"), s = k.createRadialGradient(64, 64, 0, 64, 64, 64); s.addColorStop(0, "rgba(255,248,235,.55)"); s.addColorStop(1, "rgba(255,248,235,0)"); k.fillStyle = s; k.fillRect(0, 0, 128, 128); return c; })();
    for (const f of fxs) { if (!FX[f.fx]) throw new Error(`no story effect ${f.fx}`); const dur = FX[f.fx].dur(f); if (dur) busy(f.t, f.t + dur); if (f.fx === "posts" && f.choose) busy(f.choose, f.choose + 1); if (f.out) busy(f.out, f.out + 0.6); if (f.gone) busy(f.gone, f.gone + 0.6); }

    /** The painted signs that can be read at `t`, once a frame is drawn: words on them make a mess of both. */
    M.signs = (t) => fxs.filter((f) => f.sign && t >= f.t && t < (f.out ?? 1e9)).map((f) => f.sign);

    // ---------- the picture as a whole ----------
    const shades = (d.shade ?? []).map(pick);
    function finish(t) {
      const s = g.createRadialGradient(W / 2, H * 0.48, Math.min(W, H) * 0.42, W / 2, H * 0.5, Math.hypot(W, H) * 0.56);
      s.addColorStop(0, "rgba(2,10,7,0)"); s.addColorStop(1, `rgba(2,10,7,${place.edge})`); g.fillStyle = s; g.fillRect(0, 0, W, H);
      // Behind words, the picture steps back.
      for (const q of shades) {
        const k = ease((t - (q.t ?? -9)) / 0.6) * (1 - ease((t - (q.out ?? 1e9)) / 0.5)) * (q.amt ?? 0.72);
        if (k <= 0) continue;
        const reach = (q.reach ?? 55) / 100, [x0, y0, x1, y1] = { left: [0, 0, W * reach, 0], right: [W, 0, W * (1 - reach), 0], top: [0, 0, 0, H * reach], bottom: [0, H, 0, H * (1 - reach)], all: [0, 0, 0, 0] }[q.side];
        if (q.side === "all") g.fillStyle = `rgba(2,12,8,${k})`;
        else { const l = g.createLinearGradient(x0, y0, x1, y1); l.addColorStop(0, `rgba(2,12,8,${k})`); l.addColorStop(0.55, `rgba(2,12,8,${k * 0.62})`); l.addColorStop(1, "rgba(2,12,8,0)"); g.fillStyle = l; }
        g.fillRect(0, 0, W, H);
      }
      // Dust in the light.
      for (let i = 0; i < 34; i++) { const x = ((rnd(i) * 1.2 + t * 0.006 * (0.4 + rnd(i + 1))) % 1.1) * W, y = ((rnd(i + 20) - t * 0.008 * (0.3 + rnd(i + 2)) + 2) % 1) * H, r = (0.18 + 0.5 * rnd(i + 3)) * U; add(glowSprite, x, y, r * 4, r * 4, 0.16 + 0.16 * Math.sin(t * 0.7 + i)); }
    }
    const late = cast.filter((a) => a.front), rest = cast.filter((a) => !a.front);
    M.draw = (t) => {
      g.setTransform(px, 0, 0, px, 0, 0); g.globalAlpha = 1;
      const c = camera(t);
      drawSet(c);
      const effects = (pass) => { for (const f of fxs) if (t >= f.t && ((FX[f.fx].split && (pass === "back" || pass === "chosen")) || (!FX[f.fx].split && (f.over ? "front" : f.under || f.style === "wall" ? "back" : "mid") === pass))) { onSet = !!f.on_set; FX[f.fx].f(f, t, c, pass); onSet = false; } };
      effects("back");
      for (const a of rest) drawCast(c, t, a);
      effects("mid");
      finish(t);
      effects("chosen");
      for (const a of late) drawCast(c, t, a);
      effects("front");
      g.globalAlpha = 1;
    };
    tick((t) => M.draw(t));
    // With the pictures there, it is known where everybody's head is.
    M.ready = () => Promise.all(Object.values(pictures).map((p) => p.img.decode())).then(() => { cast.forEach((a) => lit(a.art)); labelAside(said.filter(([w]) => w.x != null)); makeRoom(said.filter(([w]) => w.x != null && w.kind !== "sign" && !w.over)); breathe(said.filter(([w]) => w.x != null && !["sign", "stamp"].includes(w.kind) && !w.over)); sourceAside(said.filter(([w]) => w.x != null)); clearWalls(said.filter(([w]) => w.x != null && (w.kind !== "stamp" || w.style === "board") && w.kind !== "sign")); legible(said.filter(([w, e]) => w.x != null && /\b(big|count)\b/.test(e.className))); });

    // ---------- the words ----------
    if (d.tag) words({ kind: "tag", text: d.tag, t: 0.25 });
    const said = (d.words ?? []).map(pick).map((w) => [w, words(w)]);
    for (const [w, e] of said) if (w.over && e) e.dataset.over = "1";
    column(said.filter(([w]) => w.kind === "card" && w.x != null));
    if (d.source) M.source(d.source, 0.8);

    /** Cards that stand one under another keep the same space between them, whatever each one
     * holds: a card with a second line is taller, so places written for one line drift (owner,
     * 2026-12-27: "here the spacing is inconsistent"). The column stays where it was written. */
    function column(cards) {
      const meet = (a, b) => (a.t ?? 0) < (b.out ?? 1e9) && (b.t ?? 0) < (a.out ?? 1e9);
      // Cards side by side are as high as each other, so both columns keep the same places. A card
      // that stood in the same place earlier and has left does not count.
      for (const [w, e] of cards) {
        const row = cards.filter(([o]) => o !== w && o.y === w.y && o.size === w.size && meet(o, w));
        if (row.length) e.style.minHeight = `${Math.max(e.offsetHeight, ...row.map(([, o]) => o.offsetHeight))}px`;
      }
      const rows = cards.map(([w, e]) => ({ w, e, h: e.offsetHeight, y: (w.y / 100) * H })).sort((a, b) => a.y - b.y);
      const together = (a, b) => Math.abs(a.w.x - b.w.x) < 1.5 && meet(a.w, b.w);
      const near = (a, b) => b.y - b.h / 2 - (a.y + a.h / 2) < 0.115 * H;
      const cols = [];
      while (rows.length) {
        const col = [rows.shift()];
        for (let i = 0; i < rows.length; ) { const last = col[col.length - 1]; if (together(last, rows[i]) && near(last, rows[i])) col.push(...rows.splice(i, 1)); else i++; }
        if (col.length > 1) cols.push(col);
      }
      const done = []; // the longer columns, for the one beside them
      for (const col of cols.sort((a, b) => b.length - a.length)) {
        const beside = done.find((long) => col.every((c) => long.some((o) => o.w.y === c.w.y && meet(o.w, c.w))));
        done.push(col);
        if (beside) { for (const c of col) c.e.style.top = beside.find((o) => o.w.y === c.w.y).e.style.top; continue; }
        const top = col[0].y - col[0].h / 2, end = col[col.length - 1].y + col[col.length - 1].h / 2;
        const full = col.reduce((n, c) => n + c.h, 0), gap = Math.max(2 * U, (end - top - full) / (col.length - 1));
        let y = (top + end - full - gap * (col.length - 1)) / 2;
        for (const c of col) { c.e.style.top = `${Math.round((y + c.h / 2) * 10) / 10}px`; y += c.h + gap; }
      }
    }

    /** Where the words of a box are, without the air beside them. */
    const spot = (e) => { const w = e.offsetWidth, h = e.offsetHeight, [ix, iy] = M.ink(e), at = e.dataset.at, x = parseFloat(e.style.left) - (at.includes("left") ? 0 : at.includes("right") ? w : w / 2), y = parseFloat(e.style.top) - (at.includes("top") ? 0 : at.includes("bottom") ? h : h / 2); return { left: x + (w - ix) / 2, right: x + (w + ix) / 2, top: y + (h - iy) / 2, bottom: y + (h + iy) / 2, over: (w - ix) / 2 }; };

    /** The scene's label stands at the top left, or at the top right when somebody's head (or
     * any other picture) is under it there and the right is free: in a close-up it lay across
     * a character's hat. */
    function labelAside(all) {
      const tag = root.querySelector(".hud.tag");
      if (!tag) return;
      const w = tag.offsetWidth, h = tag.offsetHeight, top = tag.offsetTop, left = tag.offsetLeft, right = W - left - w;
      const covers = (x, t) => M.pictures(t).some((p) => {
        let hit = 0;
        for (let i = 0; i < 16; i++) for (let j = 0; j < 4; j++) hit += p.on((x + ((i + 0.5) / 16) * w - p.left) / p.w, (top + ((j + 0.5) / 4) * h - p.top) / p.h) ? 1 : 0;
        return hit > 1;
      });
      const covered = (x) => { let n = 0; for (let t = 0.5; t < S.dur; t += 0.25) n += covers(x, t) ? 0.25 : 0; return n; };
      const written = all.map(([, e]) => spot(e)).some((b) => b.right > right - U && b.left < right + w + U && b.bottom > top - U && b.top < top + h + U);
      if (covered(left) >= 0.5 && !written && covered(right) < 0.5) tag.style.left = `${right}px`;
    }

    /** The source stands where the frame has it, or somewhere else on the same line when
     * somebody's shoes (or any other picture) are under it there: a name printed on a shoe looks
     * like a mistake. The other end and the middle come first, then the widest free place. */
    function sourceAside(all) {
      const line = root.querySelector(".source"), print = line && document.createRange();
      if (!print || SHAPE === "tall") return;
      print.selectNodeContents(line);
      const { left, width: w, top, height: h } = print.getBoundingClientRect(), edge = Math.min(left, W - left - w);
      if (h > 1.8 * parseFloat(getComputedStyle(line).fontSize) || edge < 0) return;
      // How much of the time each place along the line has a picture (1) or words (more) on it.
      const N = 160, over = new Float32Array(N), seen = [];
      for (let t = 1; t < S.dur; t += 0.3) seen.push(M.pictures(t));
      for (const ps of seen) for (let i = 0; i < N; i++) for (let j = 0; j < 3; j++) {
        const px = ((i + 0.5) / N) * W, py = top + ((j + 0.5) / 3) * h;
        if (ps.some((p) => p.on((px - p.left) / p.w, (py - p.top) / p.h))) over[i] += 1 / (3 * seen.length);
      }
      for (const [, e] of all) {
        const b = spot(e);
        if (b.bottom > top - U && b.top < top + h + U) for (let i = Math.max(0, Math.floor((b.left / W) * N)); i < Math.min(N, (b.right / W) * N); i++) over[i] += 9;
      }
      const covered = (x) => { const a = Math.max(0, Math.floor(((x - U) / W) * N)), b = Math.min(N, Math.ceil(((x + w + U) / W) * N)); let n = 0; for (let i = a; i < b; i++) n += over[i]; return n / (b - a); };
      const now = covered(left), go = (x) => { line.style.cssText += `left: ${Math.round(x)}px; right: auto; width: max-content;`; };
      if (now < 0.03) return;
      const known = [W - edge - w, edge, (W - w) / 2].find((x) => covered(x) < 0.03);
      if (known != null) return go(known);
      const at = [];
      for (let x = edge; x <= W - edge - w; x += U) at.push([x, covered(x)]);
      const least = Math.min(...at.map(([, c]) => c));
      if (least > 0.6 * now) return;
      let best = [], run = [];
      for (const [x, c] of at) { run = c <= least + 0.01 ? [...run, x] : []; if (run.length > best.length) best = run; }
      go((best[0] + best[best.length - 1]) / 2);
    }

    /** Words keep off people's faces and off each other (owner, 2026-12-27: a card stood on a
     * character's cap). Words that stand together move together, once and for as long as they
     * are there: to the nearest place that is free the whole time, if there is one. `over: true`
     * leaves words where they are written. */
    function makeRoom(all) {
      const [lo, hi] = { tall: [226, 336] }[SHAPE] ?? [H * 0.05, H * 0.05], side = W * 0.035;
      const cross = (a, b) => Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left)) * Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top));
      const area = (a) => (a.right - a.left) * (a.bottom - a.top);
      const rest = all.map(([w, e]) => ({ e, row: w.kind === "card" ? w.y : null, box: spot(e), from: (w.t ?? 0.3) + 0.35, to: Math.min(w.out ?? 1e9, S.dur) - 0.05 }));
      const during = (a, b) => a.from < b.to && b.from < a.to;
      const close = (a, b) => during(a, b) && Math.min(a.box.right, b.box.right) > Math.max(a.box.left, b.box.left) && Math.max(a.box.top, b.box.top) - Math.min(a.box.bottom, b.box.bottom) < 0.07 * H;
      const pair = (a, b) => a.row != null && a.row === b.row && during(a, b); // two cards side by side
      const groups = [];
      for (const w of rest) {
        const mine = groups.filter((g) => g.some((o) => close(o, w) || pair(o, w)));
        groups.push([w, ...mine.flat()]);
        for (const g of mine) groups.splice(groups.indexOf(g), 1);
      }
      const tag = root.querySelector(".hud.tag"), label = tag && { left: tag.offsetLeft, right: tag.offsetLeft + tag.offsetWidth + U, top: tag.offsetTop, bottom: tag.offsetTop + tag.offsetHeight + U };
      // Whoever is just coming in, going out or on the way somewhere does not count.
      const standing = (t) => { const next = M.heads(t + 0.15); return M.heads(t).filter((h) => next.some((n) => n.who === h.who && Math.abs(n.left - h.left) + Math.abs(n.top - h.top) < 0.012 * H)); };
      for (const g of groups) {
        const faces = g.flatMap((w) => { const out = []; for (let t = w.from; t <= w.to; t += 0.4) out.push(...standing(t).map((h) => ({ w, h }))); return out; });
        const others = rest.filter((o) => !g.includes(o)).flatMap((o) => g.filter((w) => during(w, o)).map((w) => ({ w, h: o.box })));
        const cost = (dx, dy) => {
          const at = (w) => ({ left: w.box.left + dx, right: w.box.right + dx, top: w.box.top + dy, bottom: w.box.bottom + dy, over: w.box.over });
          let bad = 0;
          for (const { w, h } of faces) bad = Math.max(bad, cross(at(w), h) / area(h) - 0.06);
          for (const { w, h } of others) bad = Math.max(bad, (2 * cross(at(w), h)) / Math.min(area(h), area(w.box)));
          for (const w of g) {
            const b = at(w);
            if (label && cross(b, label) > 0) bad = Math.max(bad, 0.3 + cross(b, label) / area(label));
            // Never further out of the frame than it was written.
            if ((dy < 0 && b.top < lo) || (dy > 0 && b.bottom > H - hi) || (dx < 0 && b.left - b.over < side) || (dx > 0 && b.right + b.over > W - side)) return 1e9;
          }
          return Math.max(0, bad);
        };
        const now = cost(0, 0);
        if (now < 0.08) continue;
        let best = [now * 4, 0, 0];
        for (let dy = -24; dy <= 24; dy++) for (let dx = -20; dx <= 20; dx += 2) {
          const c = cost((dx / 100) * W, (dy / 100) * H) * 4 + (Math.abs(dy) + Math.abs(dx) * 1.2) / 100;
          if (c < best[0]) best = [c, (dx / 100) * W, (dy / 100) * H];
        }
        for (const w of g) {
          w.e.style.left = `${Math.round(parseFloat(w.e.style.left) + best[1])}px`; w.e.style.top = `${Math.round((parseFloat(w.e.style.top) + best[2]) * 10) / 10}px`;
          w.box = spot(w.e);
        }
      }
    }

    /** Between words that stand one above the other there is always a little air, whatever they
     * say in either language: places written for one line left a number's label touching the
     * next card. What is too close moves apart, half each way, and words side by side go
     * together. The scene's label stays where it is. */
    function breathe(all) {
      const [lo, hi] = { tall: [226, 336] }[SHAPE] ?? [H * 0.045, H * 0.045], AIR = 1.9 * U;
      const tag = root.querySelector(".hud.tag");
      const items = all.map(([w, e]) => ({ e, box: spot(e), dy: 0, from: (w.t ?? 0.3) + 0.35, to: Math.min(w.out ?? 1e9, S.dur) - 0.05 }));
      if (tag) items.push({ box: { left: tag.offsetLeft, right: tag.offsetLeft + tag.offsetWidth, top: tag.offsetTop, bottom: tag.offsetTop + tag.offsetHeight }, dy: 0, from: 0, to: 1e9 });
      const during = (a, b) => a.from < b.to && b.from < a.to;
      const rows = [];
      for (const m of items) {
        const row = rows.find((r) => r.every((o) => o.e && m.e) && r.some((o) => during(o, m) && Math.abs(o.box.top - m.box.top) < 2));
        if (row) row.push(m); else rows.push([m]);
      }
      const onFace = (m, dy) => { let n = 0; for (let t = m.from; t <= m.to; t += 0.6) for (const h of M.heads(t)) n = Math.max(n, Math.min(m.box.right, h.right) - Math.max(m.box.left, h.left) > 0 ? Math.min(m.box.bottom + dy, h.bottom) - Math.max(m.box.top + dy, h.top) : 0); return n; };
      const may = (row, dy) => row.every((m) => m.e && m.box.top + m.dy + dy >= Math.min(lo, m.box.top) && m.box.bottom + m.dy + dy <= Math.max(H - hi, m.box.bottom) && Math.abs(m.dy + dy) < 0.06 * H && onFace(m, m.dy + dy) <= Math.max(2, onFace(m, 0)));
      for (let round = 0; round < 40; round++) {
        let still = true;
        for (const up of rows) for (const low of rows) {
          if (up === low) continue;
          let need = 0;
          for (const a of up) for (const b of low) {
            const gap = b.box.top + b.dy - (a.box.bottom + a.dy);
            if (during(a, b) && Math.min(a.box.right, b.box.right) - Math.max(a.box.left, b.box.left) > 4 && gap > -2.6 * U && gap < AIR - 0.5 && a.box.top + a.dy < b.box.top + b.dy) need = Math.max(need, AIR - gap);
          }
          if (!need) continue;
          const u = may(up, -need / 2), d = may(low, need / 2);
          if (u && d) { for (const m of up) m.dy -= need / 2; for (const m of low) m.dy += need / 2; still = false; }
          else if (may(low, need)) { for (const m of low) m.dy += need; still = false; }
          else if (may(up, -need)) { for (const m of up) m.dy -= need; still = false; }
        }
        if (still) break;
      }
      for (const m of items) if (Math.abs(m.dy) > 0.5) m.e.style.top = `${Math.round((parseFloat(m.e.style.top) + m.dy) * 10) / 10}px`;
    }

    /** A wall of many posts makes way for words: those that would lie under them go just before
     * the words come, and come back after them. A stamp or a label is put on the posts on
     * purpose. */
    function clearWalls(all) {
      const tag = root.querySelector(".hud.tag");
      const boxes = all.map(([w, e]) => ({ ...spot(e), from: w.t ?? 0.3, to: w.out ?? 1e9 }));
      if (tag) boxes.push({ left: tag.offsetLeft, right: tag.offsetLeft + tag.offsetWidth, top: tag.offsetTop, bottom: tag.offsetTop + tag.offsetHeight, from: 0, to: 1e9 });
      for (const f of fxs.filter((q) => q.fx === "posts" && !q.over && (q.n ?? 60) > 12)) {
        f.leaves = new Map(); // post -> while which words are there
        const start = f.t + (f.dur ?? 2.6) * 0.5, end = Math.min(f.gone ?? 1e9, f.out ?? 1e9, f.choose ?? 1e9, S.dur);
        for (let i = 0; i < (f.n ?? 60); i++) {
          if (i === f.keep) continue;
          const at = onWall(f, i);
          for (const b of boxes) for (let t = Math.max(start, b.from); t < Math.min(end, b.to); t += 0.5) {
            const [x, y, z] = onto(camera(t), at.x, at.y, 0.95), r = at.size * z * 0.5 + 0.6 * U;
            if (x + r > b.left && x - r < b.right && y + r * 1.25 > b.top && y - r * 1.25 < b.bottom) { f.leaves.set(i, [...(f.leaves.get(i) ?? []), [b.from - 0.35, b.to]]); break; }
          }
        }
      }
    }

    /** Words that stand straight on the picture, with no card behind them, get a soft shade of
     * their own where the picture is light: "10% off 30 bookings" could hardly be read in front
     * of a bank's bright windows. It is as strong as the lightest place under them needs, and
     * nothing at all where the picture is dark. */
    function legible(all) {
      const N = 8, small = canvas(W / N, H / N), k = small.getContext("2d", { willReadFrequently: true });
      const line = (v) => (v <= 10 ? v / 3295 : Math.pow((v / 255 + 0.055) / 1.055, 2.4));
      const sourced = root.querySelector(".source"), print = sourced && document.createRange();
      if (print) print.selectNodeContents(sourced);
      const mine = [...all, ...(print ? [[{ t: 0.9 }, null]] : [])].map(([w, e]) => { const from = (w.t ?? 0.3) + 0.5, to = Math.max(from, Math.min(w.out ?? 1e9, S.dur) - 0.3); return { t: w.t ?? 0.3, out: w.out ?? 1e9, box: e ? spot(e) : print.getBoundingClientRect(), at: Array.from({ length: Math.floor((to - from) / 1.2) + 2 }, (_, i) => Math.min(to, from + i * 1.2)), light: 0 }; });
      const behind = (b) => { // the light of each place about a word wide; one lamp among them does not count
        const x0 = clamp(b.left / W) * small.width, x1 = clamp(b.right / W) * small.width, y0 = clamp(b.top / H) * small.height, y1 = clamp(b.bottom / H) * small.height;
        const nx = Math.max(1, Math.round((x1 - x0) / ((9 * U) / N))), ny = Math.max(1, Math.round((y1 - y0) / ((6 * U) / N))), out = [];
        for (let i = 0; i < nx; i++) for (let j = 0; j < ny; j++) {
          const w = Math.max(1, Math.floor((x1 - x0) / nx)), h = Math.max(1, Math.floor((y1 - y0) / ny)), d = k.getImageData(Math.floor(x0 + (i * (x1 - x0)) / nx), Math.floor(y0 + (j * (y1 - y0)) / ny), w, h).data;
          let sum = 0; for (let q = 0; q < d.length; q += 4) sum += 0.2126 * line(d[q]) + 0.7152 * line(d[q + 1]) + 0.0722 * line(d[q + 2]);
          out.push(sum / (d.length / 4));
        }
        out.sort((p, q) => q - p);
        return out[Math.floor(out.length * 0.12)];
      };
      for (const t of [...new Set(mine.flatMap((m) => m.at))].sort((p, q) => p - q)) {
        M.draw(t); k.drawImage(cv, 0, 0, small.width, small.height);
        for (const m of mine) if (m.at.includes(t)) m.light = Math.max(m.light, behind(m.box));
      }
      for (const m of mine) {
        const need = clamp(1 - Math.pow(0.1 / Math.max(0.1, m.light), 1 / 2.2), 0, 0.62);
        if (need < 0.06) continue;
        // Under all the words, not only its own: two numbers one above the other do not shade each other.
        const pool = document.createElement("i"), b = m.box, first = root.querySelector(".hud");
        pool.className = "pool"; pool.style.cssText = `left: ${b.left}px; top: ${b.top}px; width: ${b.right - b.left}px; height: ${b.bottom - b.top}px; --need: ${need.toFixed(3)}`;
        first.parentNode.insertBefore(pool, first);
        tick((x) => { pool.style.opacity = `${clamp((x - m.t) / 0.45) * (1 - clamp((x - m.out + 0.22) / 0.22))}`; }, m.t, m.t + 0.5);
      }
    }

    function words(w) {
      const t = w.t ?? 0.3;
      let e;
      const box = (cls, html, at = "center") => {
        const b = el("div", `hud ${cls}${w.style && !LANDS[w.style] ? ` ${w.style}` : ""}`, html);
        if (w.w) b.style.width = `${w.w * U}px`;
        if (w.size) b.style.fontSize = `${w.size * U}px`;
        if (w.x != null) { b.style.left = `${(w.x / 100) * W}px`; b.style.top = `${(w.y / 100) * H}px`; b.dataset.at = w.at ?? at; }
        return b;
      };
      if (w.kind === "tag") e = anim(box("tag", esc(w.text)), t, "rise", 0.6);
      else if (w.kind === "bubble") {
        // Said by someone: the bubble pops up, waits a breath with three dots, then the words
        // are typed. They stand where they will stay from the first letter on.
        const chars = [...w.text], hold = w.dots ?? 0.5, dur = Math.min(w.dur ?? 1.6, chars.length * 0.045);
        const marked = accent(w.text, w.accent);
        e = anim(box(`bubble ${w.side ?? "left"}`, `<span class="said">${marked}</span><span class="dots3"><i></i><i></i><i></i></span>`), t, "pop", 0.5);
        const said = e.querySelector(".said"), dots = e.querySelector(".dots3");
        const letters = [];
        const walk = (n) => { for (const c of [...n.childNodes]) { if (c.nodeType === 3) { const f = document.createDocumentFragment(); for (const part of c.textContent.match(/\s+|\S+/g) ?? []) { const s = document.createElement("span"); s.textContent = part; f.appendChild(s); letters.push([s, part.length]); } n.replaceChild(f, c); } else walk(c); } };
        walk(said);
        const total = letters.reduce((n, [, l]) => n + l, 0);
        tick((x) => {
          const n = clamp((x - t - hold) / dur) * total;
          let at = 0;
          for (const [s, l] of letters) { s.style.opacity = at < n ? "1" : "0"; at += l; }
          dots.style.opacity = x < t + hold ? "1" : "0";
          [...dots.children].forEach((i, k) => (i.style.opacity = `${0.35 + 0.65 * clamp(Math.sin((x - t) * 9 - k * 0.9))}`));
        }, t, t + hold + dur + 0.05);
      } else if (w.kind === "stamp" && LANDS[w.style]) e = LANDS[w.style](w, t, box, S.lang);
      else if (w.kind === "stamp") {
        // Slammed on, a little crooked: big and light, then hard and small.
        e = box(`stamp ${w.tone ?? "bad"}`, esc(w.text));
        const rot = (e.dataset.rot = w.rot ?? -9);
        e.style.willChange = "transform";
        tick((x) => { const k = clamp((x - t) / 0.2); e.style.opacity = `${x < t ? 0 : clamp(k * 3)}`; e.style.transform = `rotate(${rot}deg) scale(${mix(2.3, 1, Math.pow(k, 2))})`; }, t, t + 0.25);
      } else if (w.kind === "count") {
        e = anim(box("count", `<b></b>${w.label ? `<span>${accent(w.label, w.accent)}</span>` : ""}`), t, "pop", 0.6);
        const b = e.querySelector("b"), dur = w.dur ?? 1.4, put = (v) => (b.textContent = `${w.prefix ?? ""}${M.fmt(v, w.decimals ?? 0, S.lang)}${w.suffix ?? ""}`);
        put(w.to); b.style.minWidth = `${Math.ceil(b.getBoundingClientRect().width)}px`;
        tick((x) => put(mix(w.from ?? 0, w.to, out3((x - t) / dur))), t, t + dur);
      } else if (w.kind === "card") {
        e = anim(box("scard glass", `${w.icon ? `<img class="ico" src="${S.icons[w.icon]}" alt="">` : ""}<span><b>${accent(w.text, w.accent)}</b>${w.note ? `<small>${esc(w.note)}</small>` : ""}</span>`), t, w.fx ?? "pop", 0.6);
      } else if (w.kind === "sign") {
        // Painted on something in the picture (a shop's board): moves with it, so only for a still camera.
        e = anim(box("sign", accent(w.text, w.accent)), t, "fade", 0.5);
      } else {
        // Big words, one after another as they are said.
        const parts = M.words(accent(w.text, w.accent));
        e = box(`big ${w.kind ?? "line"}`, "", w.at ?? "center");
        parts.forEach((p, k) => anim(el("span", "w", p + " ", e), t + k * 0.06, "word", 0.45));
      }
      M.after((x) => { e.style.visibility = x < t ? "hidden" : "visible"; });
      if (w.out != null) {
        busy(w.out - 0.24, w.out + 0.05); // gone by then, so the next words never meet them
        e.dataset.out = w.out;
        const hide = (x) => { const k = clamp((x - w.out + 0.22) / 0.22); if (k > 0) { e.style.opacity = `${(1 - k) * (e.dataset.on ?? 1)}`; if (k >= 1) e.style.visibility = "hidden"; } };
        M.after(hide);
      }
      e.dataset.t = t;
      return e;
    }
  };
  const DUR = { move: 1.1, hop: 0.5, shake: 0.5, tilt: 0.5, swing: 0.75, swap: 0.35, flip: 0.7, dim: 0.5, light: 0.5, glow: 0.6, strain: 1.6, leave: 0.6 };
})();
