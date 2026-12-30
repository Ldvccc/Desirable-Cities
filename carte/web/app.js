"use strict";
const D = window.DATA;
const FAMILIES = {
  N: { name: "Natural", hint: "climate, water, relief, plants", colour: "#20ca65" },
  C: { name: "Cultural", hint: "history, heritage, social life", colour: "#2867f4" },
  B: { name: "Constructural", hint: "buildings, streets, transport", colour: "#f44335" },
  E: { name: "Emotions", hint: "what people feel", colour: "#ef32b6" },
  A: { name: "Actions", hint: "what people do", colour: "#f9c700" },
  R: { name: "Reflections", hint: "ideas: what people think", colour: "#11cfdf" },
};
const CODES = Object.keys(FAMILIES);
// Links: sentences where a response is tied to an environment ("NxE")
const CELLS = ["N", "C", "B"].flatMap(e => ["E", "A", "R"].map(r => `${e}x${r}`));
for (const c of CELLS) FAMILIES[c] = { name: `${FAMILIES[c[0]].name} × ${FAMILIES[c[2]].name}`, colour: FAMILIES[c[2]].colour, link: true,
  hint: `sentences linking ${FAMILIES[c[0]].name.toLowerCase()} places to ${FAMILIES[c[2]].name.toLowerCase()}` };
const KEYS = [...CODES, ...CELLS];
const CLIMATE = "Climate sections and standard sentences excluded; other standard paragraphs remain, compare regions with caution";
const GROUPS = { "Environment": "NCB", "People’s responses": "EAR" };
const MODES = {
  rate: { label: "Per 100 sentences", note: "Keywords per 100 sentences, to compare places of different sizes.", unit: "keywords per 100 sentences" },
  diff: { label: "Gap to French average", note: "Keywords per 100 sentences, compared with the average of all communes shown.", unit: "gap to the French average" },
  total: { label: "Total", note: "Number of coded keywords. Places with more communes or longer articles have more.", unit: "keywords" },
};
const SIZES = ["Under 500", "500–1,999", "2,000–9,999", "10,000–49,999", "50,000 and more", "Unknown population"];
const sizeOf = pop => pop == null ? 5 : [500, 2000, 10000, 50000].filter(x => pop >= x).length;
const SHORT = 20; // under this number of sentences, a commune has no reliable rate
const $ = s => document.querySelector(s);
// region and dept: the place shown; commune: the commune selected in it
const state = { family: "C", mode: "rate", size: null, region: null, dept: null, commune: null, word: null, split: "dept" }; // split: how France is divided // word: index in D.words

function el(tag, props = {}, ...kids) {
  const e = tag.startsWith("svg:") ? document.createElementNS("http://www.w3.org/2000/svg", tag.slice(4)) : document.createElement(tag);
  for (const [k, v] of Object.entries(props)) k.startsWith("on") ? e.addEventListener(k.slice(2), v) : e.setAttribute(k, v);
  e.append(...kids.filter(k => k != null));
  return e;
}
const int = n => n.toLocaleString("en-GB");
const plural = (n, w) => `${int(n)} ${w}${n === 1 ? "" : "s"}`;

/* ---------- places and their totals ---------- */
const place = (level, code, name, parent, [d, x, y]) => ({ level, code, name, parent, d, x, y, sum: null });
const france = { level: "france", code: "", name: "France", sum: null };
const regions = new Map(D.regions.map(([c, n, ...s]) => [c, place("region", c, n, null, s)]));
const depts = new Map(D.depts.map(([c, n, r, ...s]) => [c, place("dept", c, n, r, s)]));
const rows = D.communes.map(([code, name, dept, pop, sentences, ...n]) => ({ code, name, dept, pop, size: sizeOf(pop), sentences, n }));
const rowOf = new Map(rows.map(r => [r.code, r]));
const empty = () => ({ communes: 0, sentences: 0, n: KEYS.map(() => 0) });
function add(sum, r) { sum.communes++; sum.sentences += r.sentences; r.n.forEach((v, i) => { sum.n[i] += v; }); }
function aggregate() {
  for (const p of [france, ...regions.values(), ...depts.values()]) p.sum = empty();
  for (const r of rows) {
    if (state.size != null && r.size !== state.size) continue;
    const d = depts.get(r.dept);
    add(d.sum, r); add(regions.get(d.parent).sum, r); add(france.sum, r);
  }
}
function communeOf(code, dept, [name, ...s]) {
  const r = rowOf.get(code), p = place("commune", code, r?.name ?? name, dept, s);
  p.row = r; p.sum = empty();
  if (r && (state.size == null || r.size === state.size)) add(p.sum, r);
  return p;
}
const rate = (sum, i) => sum.sentences ? 100 * sum.n[i] / sum.sentences : null; // sum.n.word: mentions of the chosen word
/** Value of a place on the map, or null when there is nothing reliable to show. */
const measure = () => state.word == null ? KEYS.indexOf(state.family) : "word";
function value(p, i = measure(), mode = state.mode) {
  if (!p.sum.communes) return null;
  if (mode === "total") return p.sum.n[i];
  if (p.level === "commune" && p.sum.sentences < SHORT) return null;
  const v = rate(p.sum, i);
  if (mode === "rate") return v;
  const ref = rate(france.sum, i);
  return ref ? 100 * (v / ref - 1) : null;
}
const signed = v => { const r = Math.round(v); return `${r > 0 ? "+" : r < 0 ? "−" : ""}${int(Math.abs(r))}%`; };
const dec = v => v.toFixed(v > 0 && v < .1 ? 3 : v > 0 && v < 1 ? 2 : 1); // emotions are rare: 0.13, not 0.1
const fmt = (v, mode = state.mode) => v == null ? "–" : mode === "total" ? int(v) : mode === "rate" ? dec(v) : signed(v);
const why = p => !p.sum.communes ? (state.size == null || (p.row === undefined && p.level === "commune") ? "No data" : "No commune of this size") : p.level === "commune" && p.sum.sentences < SHORT ? `Article under ${SHORT} sentences` : "None in France";
const about = p => p.level === "commune" ? `${p.row ? (p.row.pop == null ? "Unknown population" : plural(p.row.pop, "inhabitant")) + ", " + plural(p.row.sentences, "sentence") : "No data"}`
  : p.sum.communes ? `${plural(p.sum.communes, "commune")}, ${plural(p.sum.sentences, "sentence")}` : why(p);

/* ---------- département files: commune shapes and words ---------- */
const loading = new Map();
function loadDept(code) {
  if (window.DEPT?.[code]) return Promise.resolve(window.DEPT[code]);
  if (!loading.has(code)) loading.set(code, new Promise((ok, fail) => {
    const s = el("script", { src: `data/dept_${code}.js`, onload: () => ok(window.DEPT[code]), onerror: () => { loading.delete(code); s.remove(); fail(new Error(`data/dept_${code}.js is missing`)); } });
    document.head.append(s);
  }));
  return loading.get(code);
}
const current = () => state.dept ? depts.get(state.dept) : state.region ? regions.get(state.region) : france;
let units = []; // the places coloured on the map
function listUnits() {
  if (state.dept) return Object.entries(window.DEPT[state.dept].shapes).map(([c, s]) => communeOf(c, state.dept, s));
  if (state.region) return [...depts.values()].filter(d => d.parent === state.region);
  return [...(state.split === "dept" ? depts : regions).values()];
}
let step = 0;
const failed = e => { $("#legend").textContent = `Could not open this place: ${e.message}.`; };
async function go(p) {
  const mine = ++step;
  if (p.level === "commune") { state.commune = state.commune === p.code ? null : p.code; return render(); }
  const next = { region: p.level === "region" ? p.code : p.level === "dept" ? p.parent : null, dept: p.level === "dept" ? p.code : null };
  if (p.level === "region") { // a region with one département opens it directly
    const only = [...depts.values()].filter(d => d.parent === p.code);
    if (only.length === 1) next.dept = only[0].code;
  }
  try { if (next.dept) await loadDept(next.dept); } catch (e) { return failed(e); }
  if (mine !== step) return;
  Object.assign(state, next, { commune: null });
  $("#tip").hidden = true;
  render();
}

async function goCommune(code) {
  const r = rowOf.get(code);
  if (state.size != null && r.size !== state.size) { state.size = null; $("#size").value = ""; aggregate(); }
  await go(depts.get(r.dept));
  if (state.dept !== r.dept) return; // another place was opened meanwhile
  state.commune = code; render(true);
  const on = $("#ranking .on");
  if (on) $("#ranking").scrollTop = on.offsetTop - $("#ranking").offsetTop - 100;
}
/** Colour the map by one word, or by the whole family again (null). */
function pickWord(w) {
  step++;
  state.word = w;
  state.overlay = null;
  if (w != null) state.family = D.words[w][0];
  render();
}
function pickFamily(c) {
  step++; state.word = null;
  if (state.overlay && !FAMILIES[c].link) { // overlay: add or remove one layer, at least one stays
    const rest = state.overlay.filter(x => x !== c);
    state.overlay = rest.length === state.overlay.length ? [...rest, c] : rest.length ? rest : [c];
    state.family = state.overlay.at(-1);
  } else { state.overlay = null; state.family = c; }
  render();
}
function setOverlay(codes) { step++; state.word = null; state.overlay = codes; if (codes) state.family = codes.at(-1); render(); }
function toggleOverlay() {
  const c = FAMILIES[state.family].link ? state.family[0] : state.family;
  if (state.overlay) setOverlay(null);
  else setOverlay("NCB".includes(c) ? ["A", c] : ["B", c]); // one environment and one response to begin with
}
/** Mentions of the chosen word in a place, by commune size. */
function mentions(p) {
  const out = SIZES.map(() => 0), find = l => { for (let i = 0; i < l.length; i += 2) if (l[i] === state.word) return l[i + 1]; return 0; };
  if (p.level === "commune") { if (p.row) out[p.row.size] = find(window.DEPT[p.parent].words[p.code] || []); }
  else for (const lists of p === france ? Object.values(D.regionWords) : [p.level === "dept" ? D.deptWords[p.code] : D.regionWords[p.code]]) for (const [k, l] of Object.entries(lists)) out[k] += find(l);
  return out;
}
function countWord() {
  if (state.word != null) for (const p of new Set([france, current(), ...units])) p.sum.n.word = mentions(p).reduce((s, n, k) => s + (state.size == null || state.size === k ? n : 0), 0);
}

/* ---------- colour ---------- */
const rgb = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const lum = c => c.map(v => (v /= 255) <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4).reduce((s, v, i) => s + v * [.2126, .7152, .0722][i], 0);
const str = c => `rgb(${c.join(",")})`;
let scale;
/** Range of the colours. One extreme place would leave all the others pale: beyond the 95th percentile, the colour stays at its strongest. */
function range(v, mode) {
  const max = Math.max(0, ...v), p95 = [...v].sort((a, b) => a - b)[Math.floor(.95 * (v.length - 1))], cap = v.length >= 20 && p95 > 0 && max > 1.5 * p95, hi = cap ? p95 : max;
  const lo = mode === "total" || !v.length ? 0 : Math.min(...v);
  return { lo, hi, cap, t: x => hi > lo ? Math.min(1, (x - lo) / (hi - lo)) : x ? 1 : 0 };
}
/* Overlay: each family is a transparent sheet, as in the logo. Order from rear to front, position in the logo (x, y, width, height). */
const SHEETS = { N: [22, 22, 342, 380], E: [250, 22, 228, 456], C: [22, 174, 342, 304], A: [250, 174, 228, 304], R: [250, 326, 228, 152], B: [22, 326, 342, 152] };
const sheet = t => .5 * (.12 + .88 * t); // opacity: 50 % where the family is strongest, as in the logo
const blend = list => list.reduce((c, [code, t]) => rgb(FAMILIES[code].colour).map((f, i) => c[i] + (f - c[i]) * sheet(t)), [255, 255, 255]).map(Math.round);
/** The chosen families, rear to front, each with its own scale: emotions are rare, buildings are everywhere. */
function layers() {
  const mode = state.mode === "total" ? "total" : "rate";
  return Object.keys(SHEETS).filter(c => state.overlay.includes(c)).map(code => {
    const i = KEYS.indexOf(code), r = range(units.map(p => value(p, i, mode)).filter(v => v != null), mode), ref = rate(france.sum, i);
    const show = x => fmt(state.mode === "diff" ? ref ? 100 * (x / ref - 1) : null : x);
    return { code, i, name: FAMILIES[code].name, from: show(r.lo), to: `${r.cap ? "≥ " : ""}${show(r.hi)}`, t: p => r.t(value(p, i, mode) ?? r.lo) };
  });
}
/** Key of the mixed colours: a square for two families, the sheets of the logo for the others. */
function mixKey(over, more = {}) {
  const box = el("svg:svg", { viewBox: "0 0 500 500", ...more }), cell = (x, y, w, h, c) => box.append(el("svg:rect", { x, y, width: w, height: h, fill: str(c) }));
  if (over.length === 2) for (let x = 0; x < 5; x++) for (let y = 0; y < 5; y++) cell(x * 100, 400 - y * 100, 101, 101, blend([[over[0].code, x / 4], [over[1].code, y / 4]]));
  else {
    cell(0, 0, 500, 500, [255, 255, 255]);
    const inside = ([x, y, w, h], a, b) => a >= x && a < x + w && b >= y && b < y + h, xs = [22, 250, 364, 478], ys = [22, 174, 326, 402, 478];
    for (let i = 0; i < 3; i++) for (let j = 0; j < 4; j++) cell(xs[i], ys[j], xs[i + 1] - xs[i], ys[j + 1] - ys[j], blend(over.filter(l => inside(SHEETS[l.code], xs[i], ys[j])).map(l => [l.code, 1])));
  }
  box.append(el("svg:rect", { x: 5, y: 5, width: 490, height: 490, fill: "none", stroke: css("--ink"), "stroke-width": 10 }));
  return box;
}
function makeScale() {
  const v = units.map(p => value(p)).filter(x => x != null), surface = rgb(css("--surface")), family = rgb(FAMILIES[state.family].colour), less = rgb(css("--less"));
  const mix = (to, k, from = surface) => from.map((s, i) => Math.round(s + (to[i] - s) * k));
  if (state.mode === "diff") { // family colour = more than France, grey = less; same strength on both sides
    const top = Math.min(100, Math.max(5, ...v.map(Math.abs))), at = t => mix(t < 0 ? less : family, Math.min(1, Math.abs(t)), rgb(css("--mid")));
    return { lo: `${v.some(x => x < -top) ? "≤ " : ""}${signed(-top)}`, hi: `${v.some(x => x > top) ? "≥ " : ""}${signed(top)}`, of: x => at(x / top), stops: [-1, 0, 1].map(at) };
  }
  const { lo, hi, cap, t: part } = range(v, state.mode), at = t => mix(family, .14 + .86 * t);
  return { top: hi, lo: fmt(lo), hi: `${cap ? "≥ " : ""}${fmt(hi)}`, of: x => at(part(x)), stops: [0, 1].map(at) };
}
const dark = "#15181a", ink = c => { const l = lum(c); return (l + .05) / (lum(rgb(dark)) + .05) > 1.05 / (l + .05) ? dark : "#ffffff"; };

/* ---------- map ---------- */
function lines(name) {
  const out = [""];
  for (const w of name.split(/(?<=[- ])/)) {
    if (out.at(-1) && (out.at(-1) + w).trim().length > 15) out.push("");
    out[out.length - 1] += w;
  }
  return out.map(s => s.trim());
}
const boxes = new Map(D.boxes.map(b => [b.code, b]));
let drawn = null, unit = 1; // unit: one label pixel in map coordinates
const nodes = new Map();
const tag = () => `${state.region}/${state.dept}/${state.split}`;
const PARIS = ["75", "92", "93", "94"], INSET = { x: 172, y: 655, w: 172, h: 215 }; // too small on the map of France: drawn again, larger
function drawMap() {
  const svg = $("#map"), here = current();
  drawn = tag(); nodes.clear();
  const pattern = el("svg:pattern", { id: "none", patternUnits: "userSpaceOnUse", width: 6, height: 6 }, el("svg:rect", { id: "none-bg", width: 6, height: 6 }), el("svg:path", { id: "none-line", d: "M0,0V6", "stroke-width": 2 }));
  svg.replaceChildren(el("svg:defs", {}, pattern));
  const line = { "vector-effect": "non-scaling-stroke", "stroke-linejoin": "round" };
  if (here === france) for (const b of D.boxes) svg.append(el("svg:rect", { class: "box", x: b.x, y: b.y, width: b.w, height: b.h, rx: 6, fill: "none" }));
  else {
    const around = state.dept ? [...depts.values()].filter(p => p.code !== state.dept) : [...regions.values()].filter(p => p.code !== state.region);
    for (const p of around) {
      const main = state.dept ? p.parent : p.code;
      if (boxes.has(main) || boxes.has(state.region)) continue; // overseas boxes have no neighbours
      svg.append(el("svg:path", { class: "bg", d: p.d, "stroke-width": 1, ...line, onclick: () => go(p) }, el("svg:title", {}, `Go to ${p.name}`)));
    }
  }
  const many = units.length > 110, byDept = here === france && state.split === "dept";
  for (const p of units) {
    const path = el("svg:path", {
      class: "u", d: p.d, "stroke-width": many ? .6 : byDept ? .8 : 1.5, ...line, role: "button", ...(many ? {} : { tabindex: 0 }), onclick: () => go(p),
      onkeydown: e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(p); } },
      onpointermove: e => tip(p.code, e), onpointerleave: () => { $("#tip").hidden = true; },
    });
    svg.append(path);
    nodes.set(p.code, { path });
  }
  if (byDept) {
    for (const r of regions.values()) svg.append(el("svg:path", { class: "edge", d: r.d, fill: "none", "stroke-width": 1.6, ...line }));
    const b = PARIS.map(c => nodes.get(c).path.getBBox()), x0 = Math.min(...b.map(r => r.x)), y0 = Math.min(...b.map(r => r.y));
    const w = Math.max(...b.map(r => r.x + r.width)) - x0, h = Math.max(...b.map(r => r.y + r.height)) - y0, k = Math.min((INSET.w - 16) / w, (INSET.h - 46) / h);
    const dx = INSET.x + (INSET.w - k * w) / 2 - k * x0, dy = INSET.y + 8 + (INSET.h - 46 - k * h) / 2 - k * y0;
    svg.append(el("svg:rect", { class: "box", x: INSET.x, y: INSET.y, width: INSET.w, height: INSET.h, rx: 6, fill: "none" }));
    for (const c of PARIS) {
      const s = nodes.get(c), p = depts.get(c);
      s.twin = el("svg:path", { class: "u", d: p.d, transform: `translate(${dx},${dy}) scale(${k})`, "stroke-width": 1.2, ...line, onclick: () => go(p), onpointermove: e => tip(c, e), onpointerleave: () => { $("#tip").hidden = true; } });
      s.at = [dx + k * p.x + (c === "92" ? 6 : 0), dy + k * p.y + (c === "92" ? 38 : 0)]; // 92 surrounds Paris: label in its south
      svg.append(s.twin);
    }
  }
  // Frame: France, or the current place with a margin, always in the proportions of the full map.
  let view = [0, 0, D.width, D.height];
  if (here !== france) {
    const b = units.map(p => nodes.get(p.code).path.getBBox());
    const x0 = Math.min(...b.map(r => r.x)), y0 = Math.min(...b.map(r => r.y)), w = Math.max(...b.map(r => r.x + r.width)) - x0, h = Math.max(...b.map(r => r.y + r.height)) - y0;
    const vw = Math.max(w, h * D.width / D.height) * 1.08, vh = vw * D.height / D.width;
    view = [x0 + w / 2 - vw / 2, y0 + h / 2 - vh / 2, vw, vh];
  }
  svg.setAttribute("viewBox", view.map(v => v.toFixed(3)).join(" "));
  unit = view[2] / D.width;
  pattern.setAttribute("patternTransform", `scale(${unit}) rotate(45)`);
  drawLabels();
}
function drawLabels() {
  const svg = $("#map"), text = (x, y, size, bold, ...kids) => el("svg:text", { x, y, "font-size": size * unit, "font-weight": bold ? 700 : 400, "text-anchor": "middle" }, ...kids);
  const labelled = units.length <= 110 ? units : units.filter(p => p.sum.communes).length <= 12 ? units.filter(p => p.sum.communes) : [];
  if (current() === france && state.split === "dept") { // 101 places: values only, where they fit; names in the tooltip and the ranking
    for (const p of units) {
      const s = nodes.get(p.code), b = boxes.get(p.parent), box = s.path.getBBox();
      if (b) { s.v = text(b.x + b.w / 2, b.y + b.h - 26, 21, true); s.n = text(b.x + b.w / 2, b.y + b.h - 9, 13, false, p.name); s.out = true; }
      else if (s.at) s.v = text(s.at[0], s.at[1] + 5, 14, true);
      else if (box.width > 36 && box.height > 20) s.v = text(p.x, p.y + 5, 14, true);
      svg.append(...[s.v, s.n].filter(Boolean));
    }
    return svg.append(el("svg:text", { class: "free", x: INSET.x + INSET.w / 2, y: INSET.y + INSET.h - 11, "font-size": 13, "text-anchor": "middle" }, "Paris and its suburbs"));
  }
  for (const p of labelled) {
    const s = nodes.get(p.code), b = p.level === "region" ? boxes.get(p.code) : null, names = b ? [p.name] : lines(p.name);
    const box = s.path.getBBox(), w = box.width / unit, h = box.height / unit, commune = p.level === "commune";
    const nameFits = b || commune && units.length > 110 || w > 7.2 * Math.max(...names.map(n => n.length)) - 8 && h > 34 + 14 * names.length;
    if (!nameFits && (w < 44 || h < 24)) continue; // too small: the tooltip and the ranking have it
    const x = b ? b.x + b.w / 2 : p.x, y = b ? b.y + b.h - 26 : p.y + (nameFits ? -(names.length - 1) * 7 : 7) * unit;
    s.v = text(x, y, 21, true);
    if (nameFits) s.n = text(x, y, 13, false, ...names.map((t, i) => el("svg:tspan", { x, y: y + (17 + i * 14) * unit }, t)));
    // Small communes: the label spills over its neighbours, so it needs the page ink and a halo.
    s.out = !!b || commune && (w < 90 || h < 50);
    svg.append(...[s.v, s.n].filter(Boolean));
  }
}
function paint() {
  const svg = $("#map"), inks = [css("--ink"), css("--page")];
  scale = makeScale();
  const over = state.overlay && layers();
  $("#none-bg").setAttribute("fill", css("--nodata")); $("#none-line").setAttribute("stroke", css("--hatch"));
  for (const b of svg.querySelectorAll(".box")) b.setAttribute("stroke", css("--line"));
  for (const b of svg.querySelectorAll(".edge")) b.setAttribute("stroke", css("--page"));
  for (const b of svg.querySelectorAll(".free")) b.setAttribute("fill", inks[0]);
  for (const b of svg.querySelectorAll(".bg")) { b.setAttribute("fill", css("--page")); b.setAttribute("stroke", css("--hatch")); }
  for (const p of units) {
    const s = nodes.get(p.code), v = value(p), c = over ? p.sum.communes && !(p.level === "commune" && p.sum.sentences < SHORT) ? blend(over.map(l => [l.code, l.t(p)])) : null : v == null ? null : scale.of(v), on = state.commune === p.code;
    s.path.setAttribute("fill", c ? str(c) : "url(#none)");
    s.path.setAttribute("stroke", css(over ? "--hatch" : "--page"));
    if (s.twin) for (const a of ["fill", "stroke"]) s.twin.setAttribute(a, s.path.getAttribute(a));
    s.path.setAttribute("aria-label", `${p.name}: ${over && c ? over.map(l => `${l.name} ${fmt(value(p, l.i))}`).join(", ") : v == null ? why(p) : fmt(v)}`);
    s.path.classList.toggle("on", on);
    if (on) [...nodes.values()].at(-1).path.after(s.path); // outline above the neighbours
    if (!s.v) continue;
    // Word on the map of départements: only label the places that count; the tooltip and the ranking have every value.
    const faint = state.word != null && p.level === "dept" && current() === france && !s.out && state.mode !== "diff" && v < .1 * scale.top;
    s.v.textContent = faint || over && c ? "" : fmt(v); // several families: no single value
    for (const t of [s.v, s.n].filter(Boolean)) {
      t.setAttribute("fill", s.out || !c ? inks[0] : ink(c));
      if (!c || s.out) { t.setAttribute("stroke", inks[1]); t.setAttribute("stroke-width", 3 * unit); t.setAttribute("paint-order", "stroke"); }
      else t.removeAttribute("stroke");
    }
  }
  const f = FAMILIES[state.family];
  const ramp = stops => el("span", { class: "ramp", style: `background:linear-gradient(90deg,${stops.map(str)})` });
  $("#map-wrap").classList.toggle("over", !!over);
  $("#legend").replaceChildren(el("b", {}, mapTitle()), ...(over ? [el("div", { class: "mix" }, mixKey(over, { role: "img", "aria-label": "How the colours mix" }),
    el("div", {}, over.length === 2 ? el("p", { class: "note" }, `Square: more ${over[0].name.toLowerCase()} to the right, more ${over[1].name.toLowerCase()} upwards.`) : over.length > 2 ? el("p", { class: "note" }, "Square: how the colours mix where each family is at its strongest, as in the logo.") : null,
      el("div", { class: "layers" }, ...over.map(l => el("span", {}, l.name, el("small", {}, l.from), ramp([blend([[l.code, 0]]), blend([[l.code, 1]])]), el("small", {}, l.to))))))] : [scale.lo, ramp(scale.stops), scale.hi]),
    ...(hatched() ? [el("span", { class: "none" }), hatched()] : []));
  document.documentElement.style.setProperty("--f", f.colour);
}
/** What the hatched areas mean on the current map; empty when there are none. */
function hatched() {
  const none = units.filter(p => value(p) == null), short = none.some(p => p.sum.communes), other = none.some(p => !p.sum.communes);
  return [short && `under ${SHORT} sentences`, other && (state.size == null ? "no data" : state.dept ? "another commune size" : "no commune of this size")].filter(Boolean).join(", or ").replace(/^./, c => c.toUpperCase());
}
const link = () => !!FAMILIES[state.family].link;
const nameOf = p => p.level === "dept" ? `${p.name} (${p.code})` : p.name;
const title = () => state.word != null ? `“${D.words[state.word][1]}”: ${MODES[state.mode].unit.replace("keywords", "mentions")}` : `${FAMILIES[state.family].name}: ${link() ? MODES[state.mode].unit.replace("keywords", "sentences") : MODES[state.mode].unit}`;
/** Title of the map: the word, the family or the overlay. */
const mapTitle = () => state.overlay ? `Overlay of ${state.overlay.length === 1 ? "1 family" : `${state.overlay.length} families`}: ${MODES[state.mode].unit}` : title();
function tip(code, e) {
  const p = units.find(u => u.code === code);
  if (!p) return;
  const t = $("#tip"), box = $("#map-wrap").getBoundingClientRect(), v = value(p);
  const many = state.overlay && v != null;
  t.replaceChildren(...[v == null || many ? null : el("b", {}, fmt(v)), many ? el("strong", {}, nameOf(p)) : nameOf(p), ...(many ? layers().map(l => el("span", { class: "line" }, sw(l.code), l.name, el("em", {}, fmt(value(p, l.i))))) : []), el("span", {}, about(p)), v == null && p.sum.communes ? el("span", {}, why(p)) : null].filter(Boolean));
  t.hidden = false;
  t.style.left = Math.min(e.clientX - box.left + 14, box.width - t.offsetWidth - 6) + "px";
  t.style.top = Math.min(e.clientY - box.top + 14, box.height - t.offsetHeight - 6) + "px";
}

/* ---------- words ---------- */
function tally(lists) {
  const n = new Map();
  for (const l of lists) for (let i = 0; i < l.length; i += 2) if (D.words[l[i]][0] === state.family) n.set(l[i], (n.get(l[i]) || 0) + l[i + 1]);
  return n;
}
const sizes = o => Object.entries(o || {}).filter(([k]) => state.size == null || +k === state.size).map(([, l]) => l);
function wordsOf(p) {
  if (p.level === "commune") return tally(p.sum.communes ? [window.DEPT[p.parent].words[p.code] || []] : []);
  if (p.level === "dept") return tally(Object.entries(window.DEPT[p.code].words).filter(([c]) => state.size == null || rowOf.get(c).size === state.size).map(([, l]) => l));
  if (p.level === "region") return tally(sizes(D.regionWords[p.code]));
  return tally(Object.values(D.regionWords).flatMap(sizes));
}
/** The same word at family level: links have their own entries. */
const familyWord = w => { const [c, word, type] = D.words[w], f = type === "rep" ? c.at(-1) : c[0]; return D.words.findIndex(x => x[0] === f && x[1] === word); };
function drawWhere() {
  const host = $("#where");
  host.hidden = state.word == null || state.size != null; // these lists cover all sizes
  if (host.hidden) return;
  const total = state.mode === "total", list = D.wordPlaces[state.word][total ? 1 : 2];
  const items = list.map(([code, n]) => { const r = rowOf.get(code), v = total ? n : 100 * n / r.sentences;
    return [`${r.name} (${r.dept})`, v, total ? int(n) : `${dec(v)} (${plural(n, "mention")})`, state.commune === code, () => goCommune(code)]; });
  const box = el("div", { class: "rank" });
  bars(box, items);
  host.replaceChildren(el("h2", {}, `Communes where “${D.words[state.word][1]}” appears most`), el("p", { class: "note" }, total ? "Number of mentions." : `Mentions per 100 sentences. At least 3 mentions and ${SHORT} sentences.`),
    items.length ? box : el("p", { class: "note" }, "No commune has 3 mentions."));
}
function drawWords(p) {
  const n = wordsOf(p), response = "EAR".includes(state.family.at(-1));
  const list = items => items.length ? el("ol", {}, ...items.map(([w, t]) => el("li", {}, el("button", { type: "button", class: "word", lang: "fr", title: "Show this word on the map", onclick: () => pickWord(familyWord(w)) }, D.words[w][1]), el("span", {}, t)))) : el("p", { class: "note" }, "None stands out.");
  const top = keep => [...n].filter(([w]) => keep(D.words[w])).sort((a, b) => b[1] - a[1]).slice(0, 10).map(([w, k]) => [w, int(k)]);
  const column = (name, items) => el("div", {}, el("h3", {}, name), list(items));
  let columns;
  if (link()) columns = [column("Place words", top(w => w[2] === "env")), column("Response words", top(w => w[2] === "rep"))];
  else {
    columns = [column("Most frequent", top(() => true))];
    if (p !== france) { // typical words: clearly more frequent here than expected from the French rate
      const all = wordsOf(france);
      columns.push(column("Typical: more than in France", [...n].map(([w, k]) => ({ w, k, e: all.get(w) * p.sum.sentences / france.sum.sentences }))
        .filter(o => o.k >= 3 && o.k > 1.2 * o.e).sort((a, b) => (b.k - b.e) / Math.sqrt(b.e) - (a.k - a.e) / Math.sqrt(a.e)).slice(0, 10).map(o => [o.w, `× ${(o.k / o.e).toFixed(1)}`])));
    }
  }
  $("#words").replaceChildren(el("h2", {}, `${FAMILIES[state.family].name} words`), n.size ? el("div", { class: "two" }, ...columns) : el("p", { class: "note" }, "No word."),
    ...(response && n.size ? [el("p", { class: "note" }, "Read with care: the algorithm codes every response word, even when nobody feels, does or thinks anything. “Travaux” (building works) counts as an action.")] : []));
}

/* ---------- side panels ---------- */
const sw = c => el("span", { class: "sw", style: `background:${FAMILIES[c].colour}` });
function drawControls() {
  $("#overlay").addEventListener("click", toggleOverlay);
  $("#overlay-all").addEventListener("click", () => setOverlay([...Object.keys(SHEETS).filter(c => c !== state.family), state.family].filter(c => SHEETS[c])));
  for (const [g, codes] of Object.entries(GROUPS)) {
    $("#families").append(el("p", { class: "group" }, g));
    for (const c of codes) $("#families").append(el("button", { type: "button", "data-f": c, onclick: () => pickFamily(c) }, sw(c), el("span", {}, FAMILIES[c].name)));
  }
  $("#families").append(el("p", { class: "group" }, "Links: sentences joining both"), el("div", { class: "grid" }, el("span"),
    ...GROUPS["People’s responses"].split("").map(r => el("span", { class: "head" }, FAMILIES[r].name)),
    ...["N", "C", "B"].flatMap(e => [el("span", { class: "side" }, FAMILIES[e].name), ...["E", "A", "R"].map(r => { const c = `${e}x${r}`;
      return el("button", { type: "button", "data-f": c, title: FAMILIES[c].name, style: `--c:${FAMILIES[c].colour}`, onclick: () => pickFamily(c) }); })])));
  for (const [m, o] of Object.entries(MODES)) $("#modes").append(el("button", { type: "button", "data-mode": m, onclick: () => { state.mode = m; render(); } }, o.label));
  const n = SIZES.map((_, i) => rows.filter(r => r.size === i).length);
  $("#size").append(el("option", { value: "" }, "All sizes"), ...SIZES.map((s, i) => n[i] ? el("option", { value: i }, `${s} (${int(n[i])})`) : null).filter(Boolean));
  $("#size").addEventListener("change", e => { state.size = e.target.value === "" ? null : +e.target.value; aggregate(); render(true); });
  for (const b of document.querySelectorAll("[data-split]")) b.addEventListener("click", () => { state.split = b.dataset.split; $("#tip").hidden = true; render(); });
  for (const b of document.querySelectorAll("[data-export]")) b.addEventListener("click", () => save(b.dataset.export));
}
function drawDetail(p) {
  const back = $("#crumbs"), here = current(), trail = [france, state.region && regions.get(state.region), state.dept && depts.get(state.dept)].filter(Boolean)
    .filter((q, i, a) => !(q.level === "region" && a[2]?.name === q.name));
  back.replaceChildren(...trail.flatMap((q, i) => [i ? el("span", {}, "›") : null, q === here ? el("b", {}, q.name) : el("button", { type: "button", onclick: () => go(q) }, q.name)]).filter(Boolean));
  const head = [el("h2", {}, p.name), el("p", { class: "note" }, about(p))];
  if (!p.sum.communes) return $("#detail").replaceChildren(...head);
  $("#detail").replaceChildren(...head, el("table", {},
    el("thead", {}, el("tr", {}, ...["Family", "Keywords", "Per 100 sentences", p === france ? null : "France"].filter(Boolean).map(t => el("th", { scope: "col" }, t)))),
    el("tbody", {}, ...CODES.map((c, i) => el("tr", { class: c === state.family && state.word == null ? "cur" : "" }, el("td", {}, sw(c), FAMILIES[c].name), el("td", {}, int(p.sum.n[i])),
      el("td", {}, fmt(value(p, i, "rate"), "rate")), p === france ? null : el("td", {}, dec(rate(france.sum, i))))),
      ...(state.word == null ? [] : [el("tr", { class: "cur" }, el("td", {}, sw(state.family), `“${D.words[state.word][1]}”`), el("td", {}, int(p.sum.n.word)), el("td", {}, fmt(value(p, "word", "rate"), "rate")), p === france ? null : el("td", {}, dec(rate(france.sum, "word"))))]))),
  p.level === "commune" && p.sum.sentences < SHORT ? el("p", { class: "note" }, `Under ${SHORT} sentences: rates are not reliable, so they are not shown.`) : "");
}
function bars(host, items) { // items: [label, value, text, class, onclick]
  const max = Math.max(1e-9, ...items.map(i => Math.abs(i[1] ?? 0)));
  host.replaceChildren(...items.map(([label, v, text, on, click]) => el(click ? "button" : "div", { ...(click && { type: "button", onclick: click }), class: on ? "on" : "" },
    el("span", {}, label), el("span", {}, text), v == null ? null : el("i", { class: v < 0 ? "less" : "", style: `width:${100 * Math.abs(v) / max}%` }))));
}
function drawSizes(p) {
  const host = $("#sizes"), i = measure();
  host.hidden = p.level === "commune";
  if (host.hidden) return;
  const inside = r => p === france || (p.level === "dept" ? r.dept === p.code : depts.get(r.dept).parent === p.code);
  const sums = SIZES.map(empty);
  for (const r of rows) if (inside(r)) add(sums[r.size], r);
  if (i === "word") mentions(p).forEach((n, k) => { sums[k].n.word = n; });
  const box = el("div", { class: "rank" });
  bars(box, sums.map((s, k) => [`${SIZES[k]} (${plural(s.communes, "commune")})`, rate(s, i), s.sentences ? dec(rate(s, i)) : "–", state.size === k]).filter((_, k) => k < 5 || sums[k].communes));
  host.replaceChildren(el("h2", {}, `Villages and cities: ${i === "word" ? `“${D.words[state.word][1]}”` : FAMILIES[state.family].name.toLowerCase()}`), el("p", { class: "note" }, `${i === "word" ? "Mentions" : link() ? "Linked sentences" : "Keywords"} per 100 sentences, by number of inhabitants.`), box);
}
function drawRanking() {
  const sorted = units.map(p => [p, value(p)]).sort((a, b) => (b[1] ?? -Infinity) - (a[1] ?? -Infinity) || a[0].name.localeCompare(b[0].name, "fr"));
  const shown = state.dept ? sorted.filter(([, v]) => v != null) : sorted, hidden = sorted.length - shown.length;
  $("#rank-title").textContent = title();
  bars($("#ranking"), shown.map(([p, v]) => [nameOf(p), v, v == null ? "no data" : fmt(v), state.commune === p.code, () => go(p)]));
  $("#ranking").className = "rank";
  if (hidden) $("#ranking").append(el("p", { class: "note" }, `${plural(hidden, "commune")} not listed: ${hatched().toLowerCase()}.`));
}
/** redraw: rebuild the shapes even if the place has not changed. */
function render(redraw = false) {
  if (redraw || drawn !== tag()) { units = listUnits(); drawMap(); }
  for (const b of document.querySelectorAll("[data-f]")) b.setAttribute("aria-pressed", state.overlay ? state.overlay.includes(b.dataset.f) : b.dataset.f === state.family);
  $("#overlay").setAttribute("aria-pressed", !!state.overlay); $("#overlay-all").hidden = !state.overlay || state.overlay.length === 6;
  for (const b of document.querySelectorAll("[data-mode]")) b.setAttribute("aria-pressed", b.dataset.mode === state.mode);
  countWord();
  $("#split").hidden = current() !== france;
  for (const b of document.querySelectorAll("[data-split]")) b.setAttribute("aria-pressed", b.dataset.split === state.split);
  $("#mode-note").textContent = state.word != null ? MODES[state.mode].note.replace("coded keywords", "mentions of this word").replace("Keywords", "Mentions") : link() ? MODES[state.mode].note.replace("coded keywords", "linked sentences").replace("Keywords", "Linked sentences") : MODES[state.mode].note;
  $("#hint").textContent = state.family === "N" ? CLIMATE + "." : `${FAMILIES[state.family].name}: ${FAMILIES[state.family].hint}.`;
  if (state.overlay) $("#hint").textContent = `Click families to add or remove their colour. The lists on the right show ${FAMILIES[state.family].name.toLowerCase()}, the last one chosen.${state.overlay.includes("N") ? ` Natural: ${CLIMATE.toLowerCase()}.` : ""}`;
  const p = units.find(u => u.level === "commune" && u.code === state.commune) || current();
  if (state.word != null) {
    const [c, word] = D.words[state.word], n = D.wordPlaces[state.word][0], share = n / rows.length;
    $("#hint").replaceChildren(`“${word}” (${FAMILIES[c].name}) is in ${int(n)} of ${int(rows.length)} communes.${share > .9 ? " Almost every article has it: probably a standard paragraph." : ""}`,
      el("button", { type: "button", onclick: () => pickWord(null) }, `Back to all ${FAMILIES[c].name} words`));
  }
  for (const c of CELLS) { // the grid shows the place described on the right
    const mode = p === france && state.mode === "diff" ? "rate" : state.mode; // France has no gap to itself
    const v = value(p, KEYS.indexOf(c), mode), b = $(`[data-f=${c}]`);
    b.textContent = fmt(v, mode); b.setAttribute("aria-label", `${FAMILIES[c].name}, ${p.name}: ${fmt(v, mode)}`);
  }
  paint(); drawDetail(p); drawWhere(); drawWords(p); drawSizes(p); drawRanking();
}

/* ---------- export: always on a light background, for the paper ---------- */
function picture() {
  const root = document.documentElement;
  root.classList.add("light"); paint();
  const map = $("#map").cloneNode(true), W = D.width, over = state.overlay && layers(), top = 70 + (over ? 8 + 24 * Math.ceil(over.length / 3) : 0), H = D.height + top + 30, here = current();
  const t = (x, y, size, s, more = {}) => el("svg:text", { x, y, "font-size": size, fill: css("--ink"), ...more }, s);
  for (const e of map.querySelectorAll(".bg title")) e.remove();
  for (const e of map.querySelectorAll("*")) for (const a of ["class", "role", "tabindex", "aria-label"]) e.removeAttribute(a);
  for (const [k, v] of Object.entries({ x: 0, y: top, width: W, height: D.height })) map.setAttribute(k, v);
  for (const a of ["id", "role", "aria-label"]) map.removeAttribute(a);
  const gradient = (id, colours) => el("svg:linearGradient", { id }, ...colours.map((c, i, a) => el("svg:stop", { offset: i / (a.length - 1), "stop-color": str(c) })));
  const key = over ? [mixKey(over, { x: W - 66, y: 8, width: 56, height: 56 }), ...(over.length === 2 ? [t(W - 74, 20, 12, `${over[0].name} →`, { "text-anchor": "end" }), t(W - 74, 35, 12, `${over[1].name} ↑`, { "text-anchor": "end" })] : []),
    ...over.flatMap((l, k) => { const x = 14 + 350 * (k % 3), y = 84 + 24 * Math.floor(k / 3);
      return [t(x, y, 14, l.name, { "font-weight": 700 }), t(x + 162, y, 13, l.from, { "text-anchor": "end" }), el("svg:rect", { x: x + 168, y: y - 11, width: 90, height: 12, fill: `url(#ramp-${l.code})` }), t(x + 264, y, 13, l.to)]; })]
    : [el("svg:rect", { x: W - 250, y: 16, width: 160, height: 13, fill: "url(#ramp)" }), t(W - 256, 28, 14, scale.lo, { "text-anchor": "end" }), t(W - 84, 28, 14, scale.hi)];
  const svg = el("svg:svg", { xmlns: "http://www.w3.org/2000/svg", viewBox: `0 0 ${W} ${H}`, width: W, height: H, "font-family": "'Segoe UI', Arial, sans-serif" },
    el("svg:defs", {}, ...(over ? over.map(l => gradient(`ramp-${l.code}`, [blend([[l.code, 0]]), blend([[l.code, 1]])])) : [gradient("ramp", scale.stops)])),
    el("svg:rect", { width: W, height: H, fill: "#ffffff" }),
    t(14, 28, 21, `${here.name}, ${mapTitle()}`, { "font-weight": 700 }),
    t(14, 50, 14, `${plural(here.sum.communes, "commune")}${state.size == null ? "" : `, ${SIZES[state.size].toLowerCase()}${state.size < 5 ? " inhabitants" : ""}`}. ${hatched() ? `Hatched: ${hatched().toLowerCase()}. ` : ""}${(over ? state.overlay.includes("N") : state.family === "N" && state.word == null) ? CLIMATE : "Climate sections and standard sentences excluded"}.`),
    ...key, map,
    t(14, H - 10, 12, "Text: French Wikipedia. Boundaries: Etalab, IGN Admin Express 2026. Framework: J. Villar, Desirable Cities, 2025."));
  root.classList.remove("light"); paint();
  return { W, H, text: new XMLSerializer().serializeToString(svg) };
}
async function save(kind) {
  const { W, H, text } = picture(), name = `desirable-cities_${current().name}_${state.overlay ? `overlay-${Object.keys(SHEETS).filter(c => state.overlay.includes(c)).join("")}` : FAMILIES[state.family].name}${state.word == null ? "" : `_${D.words[state.word][1]}`}_${state.mode}`.normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[^\w-]+/g, "-");
  let blob = new Blob([text], { type: "image/svg+xml" });
  if (kind === "png") {
    const img = new Image();
    img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(text);
    await img.decode();
    const c = el("canvas", { width: W * 3, height: H * 3 });
    c.getContext("2d").drawImage(img, 0, 0, W * 3, H * 3);
    blob = await new Promise(ok => c.toBlob(ok, "image/png"));
  }
  const url = URL.createObjectURL(blob);
  el("a", { href: url, download: `${name}.${kind}` }).click();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}

/* ---------- search ---------- */
const plain = s => s.toLowerCase().replace(/œ/g, "oe").replace(/æ/g, "ae").normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[^a-z0-9°]+/g, " ").trim().replace(/\bst\b/g, "saint").replace(/\bste\b/g, "sainte");
let entries = null, results = [], chosen = 0;
function makeEntries() {
  const place = (p, note, weight) => ({ key: plain(p.name), code: p.level === "dept" ? p.code : null, name: p.name, note, weight, open: () => go(p) });
  entries = [
    ...[...regions.values()].map(p => place(p, "Region", 3e9)), ...[...depts.values()].filter(p => p.code !== "75").map(p => place(p, `Département ${p.code}`, 2e9)),
    ...rows.map(r => ({ key: plain(r.name), code: r.code, name: r.name, note: `${depts.get(r.dept).name} (${r.dept})`, weight: r.pop || 0, open: () => goCommune(r.code) })),
    ...D.words.flatMap(([c, word], w) => c.length > 1 ? [] : [{ key: plain(word), name: word, note: `${FAMILIES[c].name} word, ${int(D.wordPlaces[w][0])} communes`, weight: D.wordPlaces[w][0], family: c, open: () => pickWord(w) }]),
  ];
}
function find(text) {
  const q = plain(text), code = text.trim().toUpperCase(); // names, or département and INSEE codes
  if (!q) return [];
  const hits = [];
  for (const e of entries) {
    const at = e.key === q || e.code === code ? 0 : e.key.startsWith(q) ? 1 : (" " + e.key).includes(" " + q) ? 2 : q.length > 2 && e.key.includes(q) ? 3 : 9;
    if (at < 9) hits.push([at, e]);
  }
  hits.sort((a, b) => a[0] - b[0] || b[1].weight - a[1].weight);
  const places = hits.filter(([, e]) => !e.family).slice(0, 7), words = hits.filter(([, e]) => e.family).slice(0, 5);
  return (words[0] && (!places[0] || words[0][0] <= places[0][0]) ? [...words, ...places] : [...places, ...words]).map(([, e]) => e);
}
function showResults() {
  const box = $("#results"), q = $("#q"), open = document.activeElement === q && !!q.value.trim();
  box.hidden = !open; q.setAttribute("aria-expanded", open);
  if (!open) return q.removeAttribute("aria-activedescendant");
  box.replaceChildren(...results.map((e, i) => el("li", { id: `r${i}`, role: "option", "aria-selected": i === chosen, onpointerdown: ev => { ev.preventDefault(); choose(i); } },
    el("span", {}, e.family ? sw(e.family) : null, e.name), el("small", {}, e.note))));
  if (!results.length) box.replaceChildren(el("li", { role: "option", "aria-disabled": "true" }, "Nothing found. Words are the coded keywords, in French."));
  else { q.setAttribute("aria-activedescendant", `r${chosen}`); $(`#r${chosen}`).scrollIntoView({ block: "nearest" }); }
}
function choose(i) {
  const e = results[i];
  if (!e) return;
  $("#q").value = ""; results = []; $("#q").blur(); showResults(); show("map"); e.open();
}
$("#q").addEventListener("input", () => { if (!entries) makeEntries(); results = find($("#q").value); chosen = 0; showResults(); });
$("#q").addEventListener("focus", showResults);
$("#q").addEventListener("blur", showResults);
$("#q").addEventListener("keydown", e => {
  if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); if (results.length) { chosen = (chosen + (e.key === "ArrowDown" ? 1 : -1) + results.length) % results.length; showResults(); } }
  else if (e.key === "Enter") { e.preventDefault(); choose(chosen); }
  else if (e.key === "Escape") { $("#q").value = ""; results = []; showResults(); }
});

/* ---------- home page: the project, its families and keyword lists ---------- */
const MEANING = {
  N: "Seasons, weather, time of day, water, relief, plants and animals.",
  C: "History, heritage, traditions, events, food, religion, atmosphere and crowds.",
  B: "Buildings, streets, squares, parks, transport and infrastructure.",
  E: "What people feel in a place: pleasure, fear, pride, nostalgia.",
  A: "What people do in a place: walk, visit, swim, work, celebrate.",
  R: "What people think or say of a place: its reputation, nickname, symbols and debates.",
};
function drawHome() {
  const sum = empty();
  for (const r of rows) add(sum, r);
  const numbers = { communes: sum.communes, sentences: sum.sentences, keywords: CODES.reduce((s, _, i) => s + sum.n[i], 0) };
  for (const e of document.querySelectorAll("[data-n]")) e.textContent = int(numbers[e.dataset.n]);
  for (const [group, codes] of Object.entries(GROUPS)) {
    const column = el("div", {}, el("h4", {}, group));
    for (const c of codes) {
      const list = D.words.map((w, i) => [i, w]).filter(([, w]) => w[0] === c).map(([i, w]) => [i, w[1], D.wordPlaces[i][0]]).sort((a, b) => b[2] - a[2]);
      column.append(el("details", {}, el("summary", {}, sw(c), el("b", {}, FAMILIES[c].name), el("small", {}, plural(list.length, "keyword")), el("span", {}, MEANING[c])),
        el("div", { class: "chips" }, ...list.map(([i, word, n]) => el("button", { type: "button", title: `In ${plural(n, "commune")}: show on the map`, onclick: () => { show("map"); Object.assign(state, { region: null, dept: null, commune: null }); pickWord(i); } }, el("span", { lang: "fr" }, word), el("small", {}, int(n)))))));
    }
    $("#home-words").append(column);
  }
}
/** Small copy of the current map, on the home page. */
function drawPreview() {
  const copy = $("#map").cloneNode(true);
  for (const e of copy.querySelectorAll("title")) e.remove();
  for (const e of copy.querySelectorAll("*")) {
    for (const a of ["class", "role", "tabindex", "aria-label"]) e.removeAttribute(a);
    if (e.id) e.id += "-copy";
    if (e.getAttribute("fill") === "url(#none)") e.setAttribute("fill", "url(#none-copy)");
  }
  for (const a of ["id", "role", "aria-label"]) copy.removeAttribute(a);
  copy.setAttribute("aria-hidden", "true");
  $("#preview-map").replaceChildren(copy);
  $("#preview-title").textContent = `${current().name}, ${mapTitle()}. Click to explore.`;
}
/** Home page or map. The address keeps the choice (#map), so the Back button works. */
function display(view) {
  const map = view === "map";
  if (!map) drawPreview();
  $("main").hidden = $("#to-home").hidden = !map;
  $("#home").hidden = $("#to-map").hidden = map;
  if (view === "families") $("#home-families").scrollIntoView();
  else { $("#home").scrollTop = 0; scrollTo(0, 0); }
}
function show(view) {
  if (view === "map" ? location.hash !== "#map" : location.hash === "#map") history.pushState(null, "", view === "map" ? "#map" : "#");
  display(view);
}
for (const b of document.querySelectorAll("[data-view]")) b.addEventListener("click", () => show(b.dataset.view));
addEventListener("popstate", () => display(location.hash === "#map" ? "map" : "home"));

$("#sub").textContent = `Keywords in the Wikipedia articles of French communes · ${int(rows.length)} communes · climate sections and standard sentences excluded`;
drawControls(); aggregate(); render(); // the map is drawn first: its labels need its real size
drawHome(); display(location.hash === "#map" ? "map" : "home");
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => { render(); if (!$("#home").hidden) drawPreview(); });
