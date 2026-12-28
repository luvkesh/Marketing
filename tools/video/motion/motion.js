/* Motion graphics for the explainer and Academy films (owner, 2026-12-21: "AutoGrow X
 * should only produce premium videos ... motion graphics, jaw dropping examples").
 *
 * One scene at a time: build(spec) lays the scene out once, then render(t) draws it at
 * second t, as a pure function of t, so the recorder can step the clock frame by frame.
 * Every element that moves has an entry time (`at`, seconds into the scene, usually the start
 * of the line it belongs to) and an effect; nothing depends on the wall clock.
 *
 * spec: { template, data (text already in the film's language), at: [line start times],
 *         dur (scene seconds), lang, icons: {name: data URL}, photos: {name: data URL},
 *         shape: "wide" (1920 x 1080, the default) | "tall" (1080 x 1920) | "square" (1080 x 1080) }
 *
 * Each shape is its own layout of the same scene (motion.css, `#stage.tall`, `#stage.square`),
 * not a crop: the tall one keeps clear of the top and bottom bands that social apps cover.
 */
(() => {
  const SIZES = { wide: [1920, 1080], tall: [1080, 1920], square: [1080, 1080] };
  let W = 1920, H = 1080, SHAPE = "wide";
  const root = document.getElementById("stage");
  const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
  const ease = (x) => { x = clamp(x); return x * x * (3 - 2 * x); };
  const out3 = (x) => 1 - Math.pow(1 - clamp(x), 3);
  // A soft spring: overshoots a little and settles (for things that pop in).
  const spring = (x) => { x = clamp(x); return 1 - Math.exp(-6 * x) * Math.cos(9 * x); };
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

  let S = null; // the spec
  const anims = []; // { el, at, fx, dur, ... }
  const tickers = []; // functions of t for anything else (counters, charts, camera)
  // When something on screen moves fast (an entrance, a count, a chart drawing itself). The
  // recorder films every frame of these and only some of the calm ones in between, where the
  // only movement is the slow light, which the film maker blends.
  const busy = [];
  const tick = (f, from, to) => { tickers.push(f); if (from != null) busy.push([from, to]); };

  const lineAt = (n, fallback = 0.4) => (n == null ? fallback : (S.at[n] ?? fallback) + 0.15);
  // Everything but the light stands on the page, which is moved to the middle of the frame once
  // the scene is laid out (`balance`).
  let page = root;
  const el = (tag, cls, html, parent = page) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (html != null) e.innerHTML = html;
    parent.appendChild(e);
    return e;
  };
  // What moves is drawn once and moved as a picture (will-change): drawn afresh at every step,
  // each letter would snap to its own nearest pixel, and the word would shake.
  const anim = (e, at, fx = "rise", dur = 0.7, extra = {}) => { e.style.willChange = "transform"; anims.push({ el: e, at, fx, dur, ...extra }); busy.push([at, at + dur]); return e; };
  // Gold for the words a line leans on: `accent` is a word or phrase inside the text.
  const accent = (text, word) => {
    const t = esc(text);
    if (!word) return t;
    const w = esc(word);
    const i = t.toLowerCase().indexOf(w.toLowerCase());
    return i < 0 ? t : `${t.slice(0, i)}<em>${t.slice(i, i + w.length)}</em>${t.slice(i + w.length)}`;
  };
  // Words for the one-by-one effect: a gold phrase of up to three words stays whole (a longer
  // one would leave the word before it alone on its line), and punctuation stays on the
  // word it follows (no "word ." gaps, no "-word" halves). Only plain spaces part words: a
  // non-breaking space (a name such as "AutoGrow\u00A0X") keeps its two halves on one line.
  const words = (html) => html.replace(/<em>(.*?)<\/em>/g, (m, t) => (t.split(" ").length > 3 ? t.split(" ").map((w) => `<em>${w}</em>`).join(" ") : m.replace(/ /g, "\u0001"))).split(/[ \t\r\n]+/)
    .filter(Boolean).map((w) => w.replace(/\u0001/g, " "));
  const icon = (name, cls = "ico") => (name && S.icons[name] ? `<img class="${cls}" src="${S.icons[name]}" alt="">` : "");
  const fmt = (v, decimals, lang) => v.toLocaleString(lang === "hi" ? "en-IN" : "en-IN", { minimumFractionDigits: decimals, maximumFractionDigits: decimals });

  // ---------- backdrop: deep green, two slow glows, a fine grain; the same in every scene ----------
  function backdrop() {
    const back = el("div", "back", null, root);
    el("div", "bg", null, back);
    const g1 = el("div", "glow g1", null, back), g2 = el("div", "glow g2", null, back);
    tick((t) => {
      // A slow push in, of the light alone. The words never take part: letters that grow by a
      // hair in every frame shake (owner, 2026-12-27: "the alphabets / letters in the text are
      // shaking. This is a serious bug!").
      back.style.transform = `scale(${1 + 0.05 * ease(t / Math.max(1, S.dur))})`;
      g1.style.transform = `translate(${Math.sin(t * 0.21) * 80}px, ${Math.cos(t * 0.17) * 50}px)`;
      g2.style.transform = `translate(${Math.cos(t * 0.19) * 90}px, ${Math.sin(t * 0.23) * 60}px)`;
    });
  }

  // A kicker (small caps line) and a headline, top left, for templates that have one.
  function heading(d, at = 0.3) {
    if (d.kicker) anim(el("div", "kicker", esc(d.kicker)), at, "rise", 0.6);
    if (d.title) anim(el("h1", "title", accent(d.title, d.accent)), at + 0.12, "rise", 0.8);
  }
  function source(text, at) {
    if (text) anim(el("div", "source", `${S.lang === "hi" ? "स्रोत" : "Source"}: ${esc(text)}`), at, "fade", 0.8);
  }

  // ---------- templates ----------
  const T = {};

  // Big words, one line at a time, the key phrase in gold (a hook, a rule to remember).
  T.kinetic = (d) => {
    const box = el("div", "kinetic");
    if (d.kicker) anim(el("div", "kicker", esc(d.kicker), box), 0.3, "rise");
    d.lines.forEach((l, i) => {
      const p = el("div", `kline${l.small ? " small" : ""}`, "", box);
      // Words come in one after another, like they are being said.
      const at = lineAt(l.line, 0.5 + i * 1.2);
      words(accent(l.text, l.accent)).forEach((w, k) => anim(el("span", "w", w + " ", p), at + k * 0.07, "word", 0.5));
    });
  };

  // One number that matters, counted up, with what it means and where it comes from.
  T.stat = (d) => {
    heading(d);
    const at = lineAt(d.line, 0.6);
    const big = el("div", "stat");
    const num = el("span", "num", "", big);
    // A unit written with a space before it (" seconds") keeps the space: at the edge of its
    // own box the page would drop it and show "19seconds".
    el("span", "unit", esc(d.suffix ?? "").replace(/^ /, "\u00A0"), big);
    if (d.prefix) big.insertBefore(el("span", "unit pre", esc(d.prefix).replace(/ $/, "\u00A0"), big), num);
    anim(big, at, "pop", 0.8);
    tick((t) => {
      const k = out3((t - at) / 1.6);
      num.textContent = fmt(d.value * k, d.decimals ?? 0, S.lang);
    }, at, at + 1.7);
    anim(el("div", "stat-label", accent(d.label, d.accent)), at + 0.5, "rise");
    if (d.bars) {
      const bars = el("div", "bars");
      // Shares of a whole ("76%", "~52%") are drawn against the whole: the longest bar
      // of all would say 100%. Small rates ("8%" and "12%") are drawn against each other, and so
      // is a change ("+35%").
      const most = Math.max(...d.bars.map((b) => b.value));
      const share = (b) => /^~?[\d.]+\s?%$/.test(b.text ?? `${b.value}${d.bar_suffix ?? ""}`);
      const max = most >= 30 && most <= 100 && d.bars.every(share) ? 100 : most;
      d.bars.forEach((b, i) => {
        const row = el("div", `bar${b.best ? " best" : ""}`, `<span class="bl">${esc(b.label)}</span>`, bars);
        const fill = el("span", "bf", "", row);
        const v = el("span", "bv", "", row);
        const bat = lineAt(b.line, at + 0.9 + i * 0.35);
        anim(row, bat, "rise", 0.6);
        tick((t) => {
          const k = out3((t - bat - 0.2) / 1.2);
          fill.style.width = `${(b.value / max) * 100 * k}%`;
          v.textContent = b.text != null ? (k > 0.6 ? b.text : "") : `${fmt(b.value * k, d.decimals ?? 0, S.lang)}${d.bar_suffix ?? ""}`;
        }, bat, bat + 1.5);
      });
    }
    source(d.source, at + 1.2);
  };

  // A line or bar chart drawn as it is spoken about, with one moment called out.
  T.chart = (d) => {
    heading(d);
    const at = lineAt(d.line, 0.8);
    const box = anim(el("div", "chart glass"), at, "rise", 0.8);
    const [w, h, pad] = { wide: [1600, 560, 70], tall: [880, 760, 56], square: [900, 600, 56] }[SHAPE];
    const ys = d.points.map((p) => p.y);
    const min = Math.min(0, ...ys);
    let max = Math.max(...ys) * 1.12;
    const bar = d.kind === "bar", bw = ((w - 2 * pad) / d.points.length) * 0.56;
    const X = (i) => pad + (bar ? ((i + 0.5) * (w - 2 * pad)) / d.points.length : (i * (w - 2 * pad)) / Math.max(1, d.points.length - 1));
    const Y = (v) => h - pad - ((v - min) / (max - min)) * (h - 2 * pad);
    // The callout stands beside its point where it hides no value, bar, dot or line; when there
    // is no such place the chart is drawn a little lower (it used to stand on the tallest bar's
    // own number).
    let call = null, spot = null;
    if (d.highlight) {
      call = el("div", "callout", esc(d.highlight.text), box);
      const cw = call.offsetWidth, ch = call.offsetHeight, hi = d.highlight.index, x = X(hi);
      const place = () => {
        const full = [];
        d.points.forEach((p, i) => {
          const y = Y(p.y), half = (String(p.label ?? p.y).length * 21) / 2;
          if (bar) full.push([X(i) - bw / 2, y, X(i) + bw / 2, h], [X(i) - half, y - 48, X(i) + half, y - 8]);
          else full.push([X(i) - 18, y - 18, X(i) + 18, y + 18]);
          if (!bar && i) for (let k = 1; k < 24; k++) { const lx = X(i - 1) + ((X(i) - X(i - 1)) * k) / 24, ly = Y(d.points[i - 1].y) + ((y - Y(d.points[i - 1].y)) * k) / 24; full.push([lx - 6, ly - 6, lx + 6, ly + 6]); }
        });
        if (d.unit) full.push([w - 36 - String(d.unit).length * 13, 10, w, 52]);
        const base = Y(d.points[hi].y) - (bar ? 48 : 18);
        let best = null;
        for (let up = 16; up <= 100; up += 14) for (let dx = -cw / 2; dx <= cw / 2; dx += cw / 20) {
          const l = x + dx - cw / 2, t = base - up - ch;
          if (l < 20 || l + cw > w - 20 || t < 10) continue;
          if (full.some(([a, b, c, e]) => l < c + 8 && l + cw > a - 8 && t < e && t + ch > b)) continue;
          const cost = Math.abs(dx) + up;
          if (!best || cost < best[0] - 0.5) best = [cost, l, t];
        }
        return best;
      };
      const top = max;
      for (const lower of [1, 1.12, 1.25, 1.4, 1.6]) { max = top * lower; spot = place(); if (spot) break; }
      if (!spot) { max = top; spot = [0, clamp(x - cw / 2, 20, w - cw - 20), clamp(Y(d.points[hi].y) - 150, 10, h - 200)]; }
      call.remove();
    }
    let svg = `<svg viewBox="0 0 ${w} ${h}" width="${w}" height="${h}"><defs><linearGradient id="area" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#e3aa3c" stop-opacity=".45"/><stop offset="1" stop-color="#e3aa3c" stop-opacity="0"/></linearGradient></defs>`;
    for (let g = 0; g <= 4; g++) svg += `<line class="grid" x1="${pad}" x2="${w - pad}" y1="${pad + (g * (h - 2 * pad)) / 4}" y2="${pad + (g * (h - 2 * pad)) / 4}"/>`;
    // Labels under the axis shrink when their slots are narrow (many points, or the tall film).
    const slot = (w - 2 * pad) / Math.max(1, d.kind === "bar" ? d.points.length : d.points.length - 1);
    const xl = Math.round(clamp(slot / (Math.max(...d.points.map((p) => String(p.x).length)) * 0.62), 15, SHAPE === "square" ? 24 : 28));
    d.points.forEach((p, i) => (svg += `<text class="xl" style="font-size:${xl}px" x="${X(i)}" y="${h - 22}">${esc(p.x)}</text>`));
    if (bar) {
      d.points.forEach((p, i) => {
        const cx = X(i);
        svg += `<rect class="cbar${d.highlight?.index === i ? " hi" : ""}" data-i="${i}" x="${cx - bw / 2}" width="${bw}" rx="14" y="${Y(0)}" height="0"/>`;
        svg += `<text class="cv" data-i="${i}" x="${cx}" y="${Y(p.y) - 16}">${esc(p.label ?? p.y)}</text>`;
      });
    } else {
      const path = d.points.map((p, i) => `${i ? "L" : "M"}${X(i)},${Y(p.y)}`).join(" ");
      svg += `<path class="area" d="${path} L${X(d.points.length - 1)},${Y(min)} L${X(0)},${Y(min)} Z"/>`;
      svg += `<path class="cline" d="${path}"/>`;
      d.points.forEach((p, i) => (svg += `<circle class="dot${d.highlight?.index === i ? " hi" : ""}" data-i="${i}" cx="${X(i)}" cy="${Y(p.y)}" r="9"/>`));
    }
    svg += "</svg>";
    box.innerHTML = svg + (d.unit ? `<div class="unit-l">${esc(d.unit)}</div>` : "");
    const s = box.querySelector("svg");
    const line = s.querySelector(".cline"), area = s.querySelector(".area");
    const len = line ? line.getTotalLength() : 0;
    if (line) line.style.strokeDasharray = `${len}`;
    tick((t) => {
      const k = out3((t - at - 0.3) / 2.2);
      if (line) { line.style.strokeDashoffset = `${len * (1 - k)}`; area.style.opacity = `${k}`; }
      s.querySelectorAll(".dot").forEach((c) => (c.style.opacity = `${k >= (Number(c.dataset.i) / Math.max(1, d.points.length - 1)) ? 1 : 0}`));
      s.querySelectorAll(".cbar").forEach((r) => {
        const i = Number(r.dataset.i), kk = out3((t - at - 0.3 - i * 0.18) / 1.0), p = d.points[i];
        r.setAttribute("y", `${Y(p.y * kk)}`); r.setAttribute("height", `${Y(0) - Y(p.y * kk)}`);
        s.querySelector(`.cv[data-i="${i}"]`).style.opacity = `${clamp((kk - 0.6) / 0.4)}`;
      });
    }, at + 0.2, at + 0.4 + Math.max(2.2, (d.points.length - 1) * 0.18 + 1.0));
    if (call) {
      box.append(call);
      call.style.left = `${spot[1]}px`;
      call.style.top = `${spot[2]}px`;
      anim(call, lineAt(d.highlight.line, at + 2.4), "pop", 0.7);
    }
    source(d.source, at + 1.4);
  };

  // Two versions side by side: the usual one dims and gets a cross, the better one lifts. With
  // `equal`, neither is wrong (two rules, two dates, two kinds of the same thing): no cross, no
  // tick, and both stay bright.
  T.compare = (d) => {
    heading(d);
    const row = el("div", "compare");
    const sides = [["left", d.left, lineAt(d.left.line, 0.7), d.equal ? "even" : "bad"], ["right", d.right, lineAt(d.right.line, 2.2), d.equal ? "even" : "good"]];
    const cards = sides.map(([cls, s, at, tone]) => {
      const c = anim(el("div", `side glass ${cls} ${tone}`, "", row), at, "rise", 0.8);
      el("div", "side-label", `${d.equal ? "" : `<span class="mark ${tone}"></span>`}${esc(s.label)}`, c);
      el("div", "side-text", accent(s.text, s.accent), c);
      if (s.note) el("div", "side-note", esc(s.note), c);
      return [c, at];
    });
    // Once the better version is shown, the usual one steps back.
    if (!d.equal) tick((t) => {
      const k = ease((t - cards[1][1] - 0.6) / 0.8);
      cards[0][0].style.filter = `saturate(${1 - 0.7 * k}) brightness(${1 - 0.25 * k})`;
      cards[1][0].style.boxShadow = `0 0 ${80 * k}px rgba(227,170,60,${0.35 * k}), 0 30px 80px rgba(0,0,0,.35)`;
    }, cards[1][1] + 0.5, cards[1][1] + 1.5);
    if (d.verdict) anim(el("div", "verdict", accent(d.verdict.text, d.verdict.accent)), lineAt(d.verdict.line, cards[1][1] + 1.6), "rise");
    source(d.source, cards[1][1] + 1);
  };

  // Steps that lead into each other: a path, a funnel, a routine.
  T.flow = (d) => {
    heading(d);
    const row = el("div", `flow n${d.steps.length}`);
    d.steps.forEach((s, i) => {
      const at = lineAt(s.line, 0.8 + i * 0.9);
      const c = anim(el("div", `step glass${s.best ? " best" : ""}`, "", row), at, "pop", 0.7);
      el("div", "step-n", d.numbers === false ? icon(s.icon, "ico big") : `${icon(s.icon, "ico")}<span>${i + 1}</span>`, c);
      el("div", "step-t", esc(s.title), c);
      if (s.note) el("div", "step-note", esc(s.note), c);
      if (s.value) el("div", "step-v", esc(s.value), c);
      if (i < d.steps.length - 1) {
        const a = el("div", "arrow", "", row);
        tick((t) => (a.style.setProperty("--k", `${out3((t - at - 0.3) / 0.6)}`)), at + 0.3, at + 0.95);
      }
    });
    source(d.source, 1.2);
  };

  // A checklist that ticks itself, with a picture per item (rules, routines, mistakes).
  T.checklist = (d) => {
    heading(d);
    const list = el("div", `checklist${d.items.length > 4 ? " dense" : ""}`);
    d.items.forEach((it, i) => {
      const at = lineAt(it.line, 0.8 + i * 0.8);
      const r = anim(el("div", `item glass ${it.tone ?? "do"}`, "", list), at, "slide", 0.7);
      el("div", "tick", it.tone === "dont" ? "✕" : "✓", r);
      el("div", "item-t", `${icon(it.icon, "ico")}<span>${accent(it.text, it.accent)}</span>`, r);
      anim(r.querySelector(".tick"), at + 0.35, "pop", 0.6);
    });
    source(d.source, 1);
  };

  // A quote from the platform itself, with its logo.
  T.quote = (d) => {
    const box = el("div", "quote");
    if (d.brand) anim(el("div", "q-logo", icon(`brand:${d.brand}`, "logo"), box), 0.3, "pop");
    const q = el("blockquote", "", "", box);
    const at = lineAt(d.line, 0.6);
    const ws = words(accent(d.text, d.accent));
    ws.forEach((w, k) => anim(el("span", "w", w + " ", q), at + k * 0.05, "word", 0.5));
    anim(el("div", "q-who", `<b>${esc(d.who)}</b> · ${esc(d.role)}`, box), at + ws.length * 0.05 + 0.2, "rise");
    source(d.source, at + ws.length * 0.05 + 0.6);
  };

  // What a template in a file of its own needs (story.js).
  const later = [];
  window.M = { T, el, anim, tick, esc, accent, words, fmt, source, clamp, ease, out3, spring,
    after: (f) => later.push(f), now: () => ({ S, W, H, SHAPE, root, page }) };

  // ---------- phone: what a real post, Reel, chat or search looks like ----------
  // A drawn scene, so a mock never needs a stock picture: layered light, haze and
  // silhouettes in the manner of a travel photo at golden hour.
  function photo(name) {
    if (name && S.photos[name]) return `<img class="ph" src="${S.photos[name]}" alt="">`;
    const id = `p${Math.random().toString(36).slice(2, 8)}`;
    const sky = {
      beach: ["#2b4f8f", "#f59e6b", "#ffd7a1"], hills: ["#3d5d8a", "#f0a77e", "#ffe2b8"],
      city: ["#1d1b4a", "#8d4f8f", "#ff9e7a"], desert: ["#4a3a7a", "#ff8f5c", "#ffd59a"],
    }[name] ?? ["#2b4f8f", "#f59e6b", "#ffd7a1"];
    const defs = `<defs>
      <linearGradient id="${id}s" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${sky[0]}"/><stop offset=".55" stop-color="${sky[1]}"/><stop offset=".8" stop-color="${sky[2]}"/></linearGradient>
      <radialGradient id="${id}g" cx=".62" cy=".42" r=".5"><stop offset="0" stop-color="#fff6dc" stop-opacity=".95"/><stop offset=".12" stop-color="#ffe3a6" stop-opacity=".7"/><stop offset="1" stop-color="#ffb070" stop-opacity="0"/></radialGradient>
      <linearGradient id="${id}w" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#f7b98a"/><stop offset=".18" stop-color="#3f8fb0"/><stop offset="1" stop-color="#0b3c5c"/></linearGradient>
      <linearGradient id="${id}h" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity=".0"/><stop offset="1" stop-color="#fff" stop-opacity=".35"/></linearGradient>
      <linearGradient id="${id}v" x1="0" y1="0" x2="0" y2="1"><stop offset=".55" stop-color="#000" stop-opacity="0"/><stop offset="1" stop-color="#000" stop-opacity=".45"/></linearGradient>
    </defs>`;
    const base = `<rect width="1080" height="1920" fill="url(#${id}s)"/><rect width="1080" height="1920" fill="url(#${id}g)"/>`;
    const layers = {
      beach: `<rect y="900" width="1080" height="1020" fill="url(#${id}w)"/>
        ${[0, 1, 2, 3, 4, 5, 6, 7].map((i) => `<rect x="${560 - i * 18}" y="${930 + i * 70}" width="${120 + i * 40}" height="6" rx="3" fill="#fff3d0" opacity="${0.7 - i * 0.07}"/>`).join("")}
        <path d="M0,1500 C260,1440 520,1520 1080,1460 L1080,1920 L0,1920 Z" fill="#f3d3a4"/>
        <path d="M0,1500 C260,1440 520,1520 1080,1460 L1080,1490 C600,1550 300,1480 0,1530 Z" fill="#fff" opacity=".55"/>
        <g fill="#1d2a24"><path d="M110,1520 C150,1200 190,980 230,860 L246,866 C214,990 180,1210 150,1520 Z"/>
        <path d="M238,862 c-120,-30 -220,20 -270,90 c90,-40 180,-50 270,-60 z M238,862 c40,-110 140,-160 250,-150 c-90,30 -170,80 -230,170 z M238,862 c110,-40 230,0 280,80 c-90,-30 -190,-40 -270,-40 z M238,862 c-60,-90 -170,-120 -260,-80 c100,10 180,40 250,100 z"/></g>
        <path d="M640,1380 l140,0 l-20,26 l-100,0 z" fill="#3b2a20"/><path d="M700,1300 l0,80" stroke="#3b2a20" stroke-width="6"/><path d="M704,1305 l50,60 l-50,0 z" fill="#f4efe4"/>`,
      hills: `<path d="M0,1020 C200,900 380,980 560,880 C740,780 900,900 1080,850 L1080,1920 L0,1920 Z" fill="#8fa7b8" opacity=".75"/>
        <path d="M0,1160 C220,1040 420,1140 640,1040 C820,960 960,1060 1080,1010 L1080,1920 L0,1920 Z" fill="#5f8a6c"/>
        <rect y="900" width="1080" height="400" fill="url(#${id}h)"/>
        <path d="M0,1330 C240,1240 520,1340 760,1250 C900,1200 1000,1240 1080,1220 L1080,1920 L0,1920 Z" fill="#2f6a46"/>
        ${Array.from({ length: 9 }, (_, i) => `<path d="M0,${1400 + i * 60} C300,${1370 + i * 60} 700,${1430 + i * 60} 1080,${1390 + i * 60}" stroke="#4f9a63" stroke-width="16" fill="none" opacity=".55"/>`).join("")}
        <path d="M0,1700 C300,1640 700,1720 1080,1660 L1080,1920 L0,1920 Z" fill="#1d4a30"/>`,
      city: `<g fill="#2a2350" opacity=".7">${Array.from({ length: 14 }, (_, i) => `<rect x="${i * 80 - 10}" y="${980 - ((i * 53) % 260)}" width="72" height="1000"/>`).join("")}</g>
        <g fill="#15122e">${Array.from({ length: 11 }, (_, i) => `<rect x="${i * 100 - 20}" y="${1120 - ((i * 97) % 330)}" width="92" height="900"/>`).join("")}</g>
        <g fill="#ffd98a" opacity=".85">${Array.from({ length: 70 }, (_, i) => `<rect x="${(i * 137) % 1060 + 10}" y="${1180 + ((i * 89) % 520)}" width="14" height="20"/>`).join("")}</g>
        <rect y="1720" width="1080" height="200" fill="#0b0a1c"/>`,
      desert: `<path d="M0,1080 C240,980 500,1080 760,990 C900,940 1000,980 1080,960 L1080,1920 L0,1920 Z" fill="#e7a067"/>
        <path d="M0,1260 C300,1150 620,1290 1080,1170 L1080,1920 L0,1920 Z" fill="#c97a45"/>
        <path d="M0,1500 C360,1390 700,1530 1080,1420 L1080,1920 L0,1920 Z" fill="#9c552c"/>
        <g fill="#2a1a14"><path d="M300,1330 q20,-40 60,-36 q30,-34 70,-8 q40,-6 40,30 l-20,10 l0,40 l-12,0 l0,-36 l-60,0 l0,36 l-12,0 l0,-36 q-30,0 -66,0 z"/><path d="M820,1250 l0,-120 l10,0 l0,120 z M800,1160 l50,0 l0,10 l-50,0 z"/></g>`,
    }[name] ?? "";
    return `<svg class="ph" viewBox="0 0 1080 1920" preserveAspectRatio="xMidYMid slice">${defs}${base}${layers}<rect width="1080" height="1920" fill="url(#${id}v)"/></svg>`;
  }
  T.phone = (d) => {
    heading(d);
    const brand = d.platform;
    const at = lineAt(d.line, 0.5);
    const ph = anim(el("div", `phone ${d.side === "left" ? "on-left" : "on-right"}`), at, "phone", 1.0, { base: { square: " scale(.88)", tall: " scale(1.1)" }[SHAPE] ?? "" });
    const scr = el("div", `screen ${d.format}`, "", ph);
    el("div", "notch", "", ph);
    const bar = (title) => el("div", "app-bar", `${icon(`brand:${brand}`, "app-logo")}<span>${esc(title ?? "")}</span>`, scr);
    if (d.format === "reel" || d.format === "story" || d.format === "short") {
      el("div", "media", photo(d.image), scr);
      if (d.format === "story") el("div", "story-bars", "<i></i><i></i><i></i>", scr);
      const ov = d.overlays ?? (d.overlay ? [{ text: d.overlay, line: d.line }] : []);
      ov.forEach((o, i) => {
        const o1 = el("div", `reel-text${o.big ? " big" : ""}`, accent(o.text, o.accent), scr);
        o1.style.top = `${o.top ?? 18 + i * 13}%`;
        anim(o1, lineAt(o.line, at + 0.8 + i * 1.2), "pop", 0.6);
      });
      el("div", "reel-side", `<span>♥<b>${esc(d.likes ?? "")}</b></span><span>💬<b>${esc(d.comments_count ?? "")}</b></span><span>➤<b>${esc(d.shares ?? "")}</b></span>`, scr);
      el("div", "reel-cap", `<b>${esc(d.handle)}</b> ${esc(d.caption ?? "")}`, scr);
      if (d.format === "reel" || d.format === "short") {
        const prog = el("div", "reel-prog", "<i></i>", scr);
        tick((t) => (prog.firstChild.style.width = `${clamp((t - at) / Math.max(4, S.dur - at)) * 100}%`));
      }
    } else if (d.format === "carousel" || d.format === "post") {
      bar(d.handle);
      const slides = d.slides ?? [{ image: d.image, text: d.overlay }];
      const track = el("div", "track", "", el("div", "frame", "", scr));
      slides.forEach((s) => el("div", "slide", `${photo(s.image)}${s.text ? `<div class="slide-text">${accent(s.text, s.accent)}</div>` : ""}`, track));
      if (slides.length > 1) {
        const dots = el("div", "dots", slides.map(() => "<i></i>").join(""), scr);
        const times = slides.map((s, i) => lineAt(s.line, at + 1 + i * 1.6));
        times.slice(1).forEach((ti) => busy.push([ti, ti + 0.6]));
        tick((t) => {
          let pos = 0;
          times.forEach((ti, i) => { if (i) pos += ease((t - ti) / 0.55); });
          track.style.transform = `translateX(${-pos * 100}%)`;
          [...dots.children].forEach((c, i) => c.classList.toggle("on", Math.round(pos) === i));
        });
      }
      if (d.platform === "linkedin") {
        // LinkedIn counts reactions and has Like, Comment, Repost, Send.
        el("div", "likes", esc(d.likes ? `👍❤️💡 ${d.likes}` : ""), scr);
        el("div", "actions li", "<span>👍 Like</span><span>💬 Comment</span><span>🔁 Repost</span><span>➤ Send</span>", scr);
      } else {
        el("div", "actions", "<span>♡</span><span>💬</span><span>➤</span><span class='save'>🔖</span>", scr);
        el("div", "likes", esc(d.likes ? `${d.likes} likes` : ""), scr);
      }
      el("div", "cap", `<b>${esc(d.handle)}</b> ${accent(d.caption ?? "", d.caption_accent)}`, scr);
    } else if (d.format === "chat") {
      bar(d.handle);
      const chat = el("div", "chat", "", scr);
      (d.messages ?? []).forEach((m, i) => {
        const b = el("div", `msg ${m.from === "us" ? "us" : "them"}`, `${esc(m.text)}${m.button ? `<span class="btn">${esc(m.button)}</span>` : ""}<small>${esc(m.time ?? "")}${m.from === "us" ? " ✓✓" : ""}</small>`, chat);
        anim(b, lineAt(m.line, at + 0.8 + i * 1.1), "pop", 0.55);
      });
    } else if (d.format === "search") {
      el("div", "search-box", `${icon("brand:google", "g")}<span class="q"></span>`, scr);
      const q = scr.querySelector(".q");
      tick((t) => {
        const n = Math.floor(clamp((t - at - 0.6) / 1.4) * d.query.length);
        q.textContent = d.query.slice(0, n) + (t < at + 2.2 && Math.floor(t * 2) % 2 ? "|" : "");
      }, at, at + 2.3);
      if (d.answer) anim(el("div", "ai-answer", `<b>AI Overview</b>${accent(d.answer, d.answer_accent)}`, scr), lineAt(d.answer_line, at + 2.4), "rise");
      (d.results ?? []).forEach((r, i) => {
        const e = el("div", `result${r.best ? " best" : ""}`, `<small>${esc(r.url)}</small><b>${esc(r.title)}</b><p>${esc(r.snippet ?? "")}</p>`, scr);
        anim(e, lineAt(r.line, at + 2.8 + i * 0.4), "rise", 0.6);
      });
    } else if (d.format === "inbox") {
      bar("Inbox");
      (d.emails ?? []).forEach((m, i) => {
        const e = el("div", `mail${m.best ? " best" : ""}`, `<b>${esc(m.from)}</b><span>${accent(m.subject, m.accent)}</span><p>${esc(m.preview ?? "")}</p>`, scr);
        anim(e, lineAt(m.line, at + 0.8 + i * 0.5), "slide", 0.6);
      });
    }
    // Callouts beside the phone, tied to lines: what to notice.
    const notes = el("div", `notes ${d.side === "left" ? "on-right" : "on-left"}`);
    (d.callouts ?? []).forEach((c, i) => {
      const n = el("div", "note glass", `${c.icon ? icon(c.icon, "ico") : `<span class="nn">${i + 1}</span>`}<span>${accent(c.text, c.accent)}</span>`, notes);
      anim(n, lineAt(c.line, at + 1.2 + i * 1.2), "slide", 0.7);
    });
    source(d.source, at + 1.5);
  };


  // ---------- fit: nothing may overlap or run off, in any language ----------
  // The body (cards, steps, items, notes) sits between the headline and the verdict or
  // source line; when its words don't fit, its parts shrink a little at a time.
  // The part of the frame a scene may stand in: all of it, but for the bands at the top and
  // bottom of the tall film that social apps cover with their own buttons.
  const FRAME = { wide: [0, 1080], tall: [220, 1590], square: [0, 1080] };
  // The least space a full scene keeps above and below; a scene with less in it has more, and
  // always the same on both sides.
  const LEAST = { wide: 84, tall: 14, square: 54 };
  // Between the headline and what stands under it, and between that and its last lines.
  const GAP = { wide: 60, tall: 60, square: 40 };
  function bottomOf(sel) {
    let b = 0;
    for (const e of root.querySelectorAll(sel)) b = Math.max(b, e.getBoundingClientRect().bottom);
    return b;
  }
  function topOf(sel) {
    let t = H;
    for (const e of root.querySelectorAll(sel)) t = Math.min(t, e.getBoundingClientRect().top);
    return t;
  }
  function spills(box, limit) {
    const lim = box.getBoundingClientRect();
    for (const e of box.querySelectorAll("*")) {
      if (e.closest(".arrow")) continue;
      const r = e.getBoundingClientRect();
      if (!r.width || !r.height) continue;
      if (r.bottom > limit + 1 || r.right > lim.right + 2 || r.left < lim.left - 2) return true;
      // A slanted accent at the end of a line overhangs by a few px, more in larger type: not a spill.
      if (e.matches(".step-t, .side-text, .item-t") && e.scrollWidth > e.clientWidth + Math.max(4, parseFloat(getComputedStyle(e).fontSize) * 0.16)) return true;
      const card = e.parentElement === box ? null : e.closest(".glass");
      if (card && box.contains(card)) {
        const c = card.getBoundingClientRect();
        if (r.bottom > c.bottom - 8 || r.right > c.right - 8) return true;
      }
    }
    return false;
  }
  // Text-only phone screens (search, inbox, chat) grow their content to fill the screen.
  function fillPhone() {
    const scr = root.querySelector(".screen");
    if (!scr || scr.querySelector("img.ph, .frame")) return;
    const s = scr.getBoundingClientRect();
    const kids = [...scr.children];
    const bottom = Math.max(...kids.map((k) => k.getBoundingClientRect().bottom));
    const used = bottom - s.top;
    const z = Math.min(1.45, (s.height * 0.86) / used);
    // Bigger text wraps more, so step back until it all fits with room to spare.
    const end = () => Math.max(...kids.map((k) => k.getBoundingClientRect().bottom)) - s.top;
    for (let zz = Math.floor(z * 100) / 100; zz > 1.04; zz = Math.round((zz - 0.05) * 100) / 100) {
      kids.forEach((k) => (k.style.zoom = `${zz}`));
      if (end() <= s.height * 0.9 && kids.every((k) => k.scrollWidth <= k.clientWidth + 1)) return;
    }
    kids.forEach((k) => (k.style.zoom = ""));
  }
  // Big words (a hook, a quote) get smaller, a step at a time, until they fit their box: a
  // long line never runs off the screen, in any shape or language.
  function shrinkWords(box, sel) {
    const parts = [...box.querySelectorAll(sel)];
    const sizes = parts.map((e) => parseFloat(getComputedStyle(e).fontSize));
    const over = () => {
      const b = box.getBoundingClientRect();
      let top = b.bottom, bottom = b.top;
      for (const c of box.children) { const r = c.getBoundingClientRect(); top = Math.min(top, r.top); bottom = Math.max(bottom, r.bottom); }
      return top < b.top - 1 || bottom > b.bottom + 1 || parts.some((e) => e.scrollWidth > e.clientWidth + 4);
    };
    for (let z = 1; z > 0.5 && over(); ) {
      z = Math.round((z - 0.05) * 100) / 100;
      parts.forEach((e, i) => (e.style.fontSize = `${sizes[i] * z}px`));
    }
  }
  // The page's margin, left and right, in each shape (motion.css).
  const MARGIN = { wide: 130, tall: 70, square: 60 };
  // A long kicker stays on its line and inside the margin by getting a little smaller. One
  // too long for that wraps inside the margin, where the layout check sees what it lies on.
  function fitKicker() {
    const k = root.querySelector(".kicker");
    if (!k || k.closest(".kinetic")) return;
    // Beside a phone it has the notes' width.
    const notes = SHAPE !== "tall" && root.querySelector(".notes");
    const room = notes ? notes.offsetWidth - 20 : W - MARGIN[SHAPE] - k.getBoundingClientRect().left;
    const full = parseFloat(getComputedStyle(k).fontSize);
    k.style.whiteSpace = "nowrap";
    let fs = full;
    while (k.getBoundingClientRect().width > room && fs > full * 0.72) { fs -= 0.5; k.style.fontSize = `${fs}px`; }
    if (k.getBoundingClientRect().width <= room) return;
    k.style.fontSize = "";
    k.style.whiteSpace = "";
    k.style.maxWidth = `${room}px`;
  }
  // The big number keeps clear of its bars (wide) or of the frame's edge (tall, square).
  function fitStat() {
    const stat = root.querySelector(".stat");
    if (!stat) return;
    const bars = root.querySelector(".bars");
    const edge = SHAPE === "wide" && bars ? bars.getBoundingClientRect().left - 50 : W - parseFloat(getComputedStyle(stat).left);
    const full = stat.querySelector(".num").textContent;
    // Measured at its final value: the count runs up to it.
    stat.querySelector(".num").textContent = fmt(S.data.value, S.data.decimals ?? 0, S.lang);
    let fs = parseFloat(getComputedStyle(stat).fontSize);
    while (stat.getBoundingClientRect().right > edge && fs > 110) { fs -= 10; stat.style.fontSize = `${fs}px`; }
    if (SHAPE !== "wide") {
      // Number, then what it means, then the bars: one under the other, each below the last.
      // When the stack would reach the source line, the number gives up some of its size.
      const label = root.querySelector(".stat-label");
      const src = root.querySelector(".source");
      const limit = src ? src.getBoundingClientRect().top - 18 : FRAME[SHAPE][1] - LEAST[SHAPE];
      let gap = SHAPE === "tall" ? 56 : 30;
      const stack = () => {
        label.style.top = `${stat.getBoundingClientRect().bottom + 20}px`;
        if (bars) bars.style.top = `${label.getBoundingClientRect().bottom + gap}px`;
        return (bars ?? label).getBoundingClientRect().bottom;
      };
      while (stack() > limit && fs > 110) { fs -= 12; stat.style.fontSize = `${fs}px`; gap = Math.max(18, gap - 6); }
    }
    stat.querySelector(".num").textContent = full;
  }
  // A bar's value counts up beside its label: its place is as wide as the final value from the
  // start, so the label never breaks onto a second line half way.
  function holdValues() {
    root.querySelectorAll(".bv").forEach((v, i) => {
      const b = S.data.bars[i];
      v.textContent = b.text ?? `${fmt(b.value, S.data.decimals ?? 0, S.lang)}${S.data.bar_suffix ?? ""}`;
      v.style.minWidth = `${Math.ceil(v.getBoundingClientRect().width)}px`;
    });
  }
  function fit() {
    if (root.querySelector(".story")) return fitStory();
    fillPhone();
    fitKicker();
    holdValues();
    const title = root.querySelector(".title");
    let [first, last] = [FRAME[SHAPE][0] + LEAST[SHAPE], FRAME[SHAPE][1] - LEAST[SHAPE]];
    const phone = root.querySelector(".phone");
    if (phone && SHAPE !== "tall") {
      // The phone in the middle of the frame, and what stands beside it no higher and no lower.
      const h = phone.offsetHeight * size(phone);
      phone.style.top = `${Math.round((H - h) / 2)}px`;
      [first, last] = [phone.offsetTop, phone.offsetTop + Math.round(h)];
    }
    const kicker = root.querySelector(".kicker");
    const alone = root.querySelector(".kinetic, .quote"); // they centre their own words
    if (kicker && !alone) kicker.style.top = `${first}px`;
    // A headline with no small line over it starts where that line would.
    if (title) title.style.top = `${kicker ? kicker.getBoundingClientRect().bottom + (SHAPE === "square" ? 14 : 22) : first}px`;
    const src = root.querySelector(".source"), verdict = root.querySelector(".verdict");
    if (src) src.style.bottom = `${H - last}px`;
    if (verdict) verdict.style.bottom = `${H - (src ? src.getBoundingClientRect().top - 26 : last)}px`;
    if (title) {
      let fs = parseFloat(getComputedStyle(title).fontSize);
      const lh = () => parseFloat(getComputedStyle(title).lineHeight) || fs * 1.12;
      // Two lines of headline in the wide and square films, three in the tall one.
      const lines = SHAPE === "tall" ? 3.2 : 2.2, least = SHAPE === "wide" ? 50 : 40;
      while (title.offsetHeight > lh() * lines && fs > least) { fs -= 4; title.style.fontSize = `${fs}px`; }
      // Charts and big numbers keep their place: the headline gets smaller instead.
      const fixed = root.querySelector(".chart, .stat");
      while (fixed && title.getBoundingClientRect().bottom > fixed.getBoundingClientRect().top - 30 && fs > least - 6) {
        fs -= 4;
        title.style.fontSize = `${fs}px`;
      }
    }
    fitStat();
    if (phone && SHAPE === "tall") {
      // The phone stands under the headline, the notes beside it.
      phone.style.top = `${bottomOf(".kicker, .title") + 44}px`;
      const notes = root.querySelector(".notes");
      if (notes) notes.style.top = `${phone.offsetTop + 70}px`;
    }
    for (const [box, sel] of [[".kinetic", ".kline"], [".quote", "blockquote"]]) {
      const b = root.querySelector(box);
      if (b) shrinkWords(b, sel);
    }
    const body = root.querySelector(".compare, .flow, .checklist, .notes");
    if (body) fitBody(body, last);
    balance();
  }
  // An acted scene's words are put where the script says, by their middle or by an edge. Their own
  // size counts, not the room they take up when tilted: a tilted ribbon stood higher than a
  // straight one beside it.
  function fitStory() {
    for (const e of root.querySelectorAll(".hud[data-at]")) {
      const w = e.offsetWidth, h = e.offsetHeight, at = e.dataset.at;
      const dx = at.includes("left") ? 0 : at.includes("right") ? w : w / 2;
      const dy = at.includes("top") ? 0 : at.includes("bottom") ? h : h / 2;
      e.style.left = `${Math.round(parseFloat(e.style.left) - dx)}px`;
      e.style.top = `${Math.round(parseFloat(e.style.top) - dy)}px`;
    }
  }
  function fitBody(body, last) {
    const head = bottomOf(".kicker, .title");
    const foot = topOf(".verdict, .source");
    const limit = foot < H ? foot - Math.min(36, GAP[SHAPE]) : last;
    if (head > 0 && !(body.matches(".notes") && SHAPE === "tall")) body.style.top = `${head + GAP[SHAPE]}px`;
    if (!body.matches(".notes")) {
      // Cards as tall as their words, never stretched to fill the frame; in the wide film a row
      // of cards has a least height, for a picture and a line to breathe in.
      body.style.bottom = "auto";
      const room = limit - body.getBoundingClientRect().top;
      const rows = Math.ceil(body.children.length / 2);
      const least = body.matches(".compare") ? 500 : body.matches(".flow") ? 420 : rows * (rows > 2 ? 190 : 236) + (rows - 1) * 34;
      if (SHAPE === "wide") body.style.minHeight = `${Math.min(room, least)}px`;
      if (body.getBoundingClientRect().height > room) body.style.bottom = `${H - limit}px`;
    }
    // Shrink what is inside each card, never the card: a zoomed card shrinks its own width too,
    // and long words wrap just the same.
    const parts = [...body.children].filter((c) => !c.classList.contains("arrow")).flatMap((c) => [...c.children]);
    for (let z = 1; z > 0.5 && spills(body, limit); ) {
      z = Math.round((z - 0.04) * 100) / 100;
      for (const c of parts) c.style.zoom = `${z}`;
    }
    // Smaller words leave room in a box that was as tall as could be: it comes up to them.
    if (body.style.minHeight === "" && !body.matches(".notes")) body.style.bottom = "auto";
  }

  // ---------- balance: as much space above a scene as below it ----------
  // Owner, 2026-12-27: "The videos have a lot of top margin and not enough bottom margin. Why
  // this imbalance?" The lines under a scene come up to it, and then all of it is moved to the
  // middle of the frame. Whole pixels only: letters stay sharp.
  // The phone keeps a size of its own in the narrow films (`base`), put on by the clock.
  const size = (e) => (e.matches(".phone") ? { square: 0.88, tall: 1.1 }[SHAPE] ?? 1 : 1);
  function balance() {
    const all = (sel) => [...root.querySelectorAll(sel)];
    const one = (sel) => root.querySelector(sel);
    const top = (e) => e.getBoundingClientRect().top, bottom = (e) => top(e) + e.getBoundingClientRect().height * size(e);
    const span = (list) => [Math.min(...list.map(top)), Math.max(...list.map(bottom))];
    // Letters start a little under the top of their line.
    const ink = (e) => (e && e.matches(".title, .kline, .kicker, blockquote") ? parseFloat(getComputedStyle(e).fontSize) * 0.16 : 0);
    const move = (e, by) => { e.style.top = `${Math.round(top(e) + by)}px`; e.style.bottom = "auto"; };
    const [lo, hi] = FRAME[SHAPE];
    const src = one(".source"), verdict = one(".verdict"), phone = one(".phone");
    const head = all(".kicker, .title").filter((e) => !e.closest(".kinetic"));

    if (phone && SHAPE !== "tall") {
      // The phone stands in the middle already (`fit`); so do the headline and the notes beside it.
      const [from, to] = span([phone]);
      const beside = [...head, ...all(".note")];
      if (!beside.length) return;
      const [a, b] = span(beside);
      const by = ((from + (src ? top(src) - 30 : to)) - (a + b)) / 2;
      for (const e of [...head, one(".notes")]) if (e) move(e, Math.max(by, from - a));
      return;
    }
    // What the scene is about, without its last lines.
    const main = one(".kinetic, .quote") ? [...one(".kinetic, .quote").children] : all(".chart, .stat, .stat-label, .bars, .compare, .flow, .checklist, .phone, .notes");
    const fixed = all(".chart, .stat, .stat-label, .bars");
    if (fixed.length && head.length) {
      const by = Math.max(...head.map(bottom)) + GAP[SHAPE] - span(fixed)[0];
      if (by < 0) fixed.forEach((e) => move(e, by));
    }
    let end = span(main)[1];
    for (const e of [verdict, src]) {
      if (!e) continue;
      move(e, end + (e === verdict ? GAP[SHAPE] * 0.8 : 34) - top(e));
      end = bottom(e);
    }
    const [a, b] = span([...head, ...main, ...[verdict, src].filter(Boolean)]);
    const starts = [...head, ...main].sort((x, y) => top(x) - top(y))[0];
    const by = Math.round((lo + hi - (a + ink(starts) + b)) / 2);
    page.style.top = `${by}px`;
    page.style.bottom = `${-by}px`;
  }

  // ---------- the clock ----------
  function apply(t) {
    for (const a of anims) {
      const k = (t - a.at) / a.dur;
      const e = a.el.style;
      const base = a.base ?? ""; // a size the element keeps while it moves (the square film's phone)
      if (k <= 0) { e.opacity = "0"; e.transform = (a.fx === "phone" ? "translateY(120px) rotate(4deg)" : "translateY(40px)") + base; continue; }
      const p = out3(k), s = spring(k);
      switch (a.fx) {
        case "fade": e.opacity = `${p}`; e.transform = base.trim() || "none"; break;
        case "pop": e.opacity = `${clamp(k * 2)}`; e.transform = `scale(${0.82 + 0.18 * s})${base}`; break;
        case "word": e.opacity = `${p}`; e.transform = `translateY(${(1 - p) * 28}px)`; e.filter = `blur(${(1 - p) * 8}px)`; break;
        case "slide": e.opacity = `${p}`; e.transform = `translateX(${(1 - p) * -60}px)${base}`; break;
        case "phone": e.opacity = `${clamp(k * 1.6)}`; e.transform = `translateY(${(1 - p) * 120}px) rotate(${(1 - p) * 4}deg)${base}`; break;
        default: e.opacity = `${p}`; e.transform = `translateY(${(1 - p) * 40}px)${base}`;
      }
    }
    for (const f of tickers) f(t);
    for (const f of later) f(t);
  }

  window.build = (spec) => {
    S = spec;
    SHAPE = SIZES[spec.shape] ? spec.shape : "wide";
    [W, H] = SIZES[SHAPE];
    for (const e of [document.documentElement, document.body]) { e.style.width = `${W}px`; e.style.height = `${H}px`; }
    root.innerHTML = "";
    root.style.transform = "";
    anims.length = 0;
    tickers.length = 0;
    busy.length = 0;
    later.length = 0;
    window.M.ready = null;
    document.documentElement.lang = spec.lang;
    root.className = `${SHAPE} t-${spec.template}${spec.data.side === "left" ? " left" : ""}`;
    backdrop();
    page = el("div", "page", null, root);
    if (!T[spec.template]) throw new Error(`no motion template ${spec.template}`);
    T[spec.template](spec.data);
    const go = () => { fit(); apply(0); return true; };
    // A story waits for its pictures: their sizes say where things stand.
    return window.M.ready ? window.M.ready().then(go) : go();
  };
  window.render = (t) => { apply(t); return true; };
  // The busy stretches, merged and in order: [[from, to], ...] in seconds.
  window.busy = () => {
    const out = [];
    for (const [a, b] of busy.map(([a, b]) => [Math.max(0, a), b]).sort((x, y) => x[0] - y[0])) {
      if (out.length && a <= out[out.length - 1][1] + 0.1) out[out.length - 1][1] = Math.max(out[out.length - 1][1], b);
      else out.push([a, b]);
    }
    return out;
  };
})();
