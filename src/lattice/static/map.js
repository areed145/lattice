// Network diagrams: the whole namespace (Graph tab) and one entity's neighbours (its page).
// Canvas, a small force layout, pan/zoom/drag; a click on a node opens that entity (#e/<id>).
// Nodes are {id, name, kind}; edges are {s, t, type}. Colors come from the ontology's kinds, else from a palette.
"use strict";

const MAP = { pos: {}, view: null, ns: "" };
const PALETTE = ["#5b8fe0", "#9b7bf7", "#84ae03", "#c99207", "#05addb", "#e4659b", "#ef8b36", "#4fb39c", "#8aa6c4", "#b77fd1"];

function css(v) { return getComputedStyle(document.documentElement).getPropertyValue(v).trim(); }

function kindColor(kind) {
  const k = (typeof ONTO === "function" ? ONTO().kinds || {} : {})[kind];
  if (k && k.color) return k.color;
  let h = 0;
  for (const c of kind || "") h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return kind ? PALETTE[h % PALETTE.length] : css("--muted") || "#888";
}

function mapPositions(ns) {
  if (MAP.ns !== ns) {
    MAP.ns = ns; MAP.view = null;
    try { MAP.pos = JSON.parse(localStorage.getItem("lattice-map-" + ns) || "{}"); } catch (e) { MAP.pos = {}; }
  }
}

function layout(nodes, edges, W, H, ticks) {
  const by = Object.fromEntries(nodes.map((n) => [n.id, n]));
  const es = edges.map((e) => [by[e.s], by[e.t]]).filter((e) => e[0] && e[1]);
  for (let k = 0; k < ticks; k++) {
    const a = 1 - k / ticks;
    for (let i = 0; i < nodes.length; i++) for (let j = i + 1; j < nodes.length; j++) {
      const p = nodes[i], q = nodes[j];
      let dx = q.x - p.x, dy = q.y - p.y; const d2 = dx * dx + dy * dy || 1, d = Math.sqrt(d2), f = 2600 * a / d2;
      dx /= d; dy /= d;
      if (!p.fixed) { p.vx -= dx * f; p.vy -= dy * f; }
      if (!q.fixed) { q.vx += dx * f; q.vy += dy * f; }
    }
    for (const [s, t] of es) {
      const L = 90;
      const dx = t.x - s.x, dy = t.y - s.y, d = Math.sqrt(dx * dx + dy * dy) || 1, f = (d - L) * 0.05 * a;
      if (!s.fixed) { s.vx += dx / d * f; s.vy += dy / d * f; }
      if (!t.fixed) { t.vx -= dx / d * f; t.vy -= dy / d * f; }
    }
    for (const n of nodes) {
      if (n.fixed) continue;
      n.vx += (W / 2 - n.x) * 0.006 * a; n.vy += (H / 2 - n.y) * 0.006 * a;
      n.x += Math.max(-20, Math.min(20, n.vx)); n.y += Math.max(-20, Math.min(20, n.vy)); n.vx *= 0.6; n.vy *= 0.6;
    }
  }
}

// opts: {focus: id} draws one thing and its neighbours in a ring; otherwise the whole graph
function drawMap(host, opts) {
  opts = opts || {};
  const W = host.clientWidth || 800, H = opts.height || Math.max(420, Math.round(window.innerHeight * 0.68));
  const cv = document.createElement("canvas"), dpr = window.devicePixelRatio || 1;
  cv.width = W * dpr; cv.height = H * dpr; cv.style.width = W + "px"; cv.style.height = H + "px"; cv.className = "map";
  host.replaceChildren(cv);
  const cx = cv.getContext("2d");
  // one line for each link, however many sources say it
  let things = opts.nodes, edges = [...new Map(opts.edges.map((e) => [`${e.s}|${e.t}|${e.type}`, e])).values()];
  if (!opts.focus) mapPositions(opts.ns || "");
  if (opts.focus) {
    const near = new Set([opts.focus]);
    edges.forEach((e) => { if (e.s === opts.focus) near.add(e.t); if (e.t === opts.focus) near.add(e.s); });
    things = things.filter((t) => near.has(t.id));
    edges = edges.filter((e) => near.has(e.s) && near.has(e.t));
  }
  const deg = {};
  edges.forEach((e) => { deg[e.s] = (deg[e.s] || 0) + 1; deg[e.t] = (deg[e.t] || 0) + 1; });
  const nodes = things.map((t) => ({ id: t.id, t, deg: deg[t.id] || 0, x: 0, y: 0, vx: 0, vy: 0 }));
  if (!nodes.length) { host.replaceChildren(Object.assign(document.createElement("p"), { className: "empty", textContent: "Nothing to draw yet." })); return { setQuery() {}, relayout() {} }; }
  if (opts.focus) {   // centre and a ring, upstream first
    const ups = new Set(edges.filter((e) => e.s === opts.focus).map((e) => e.t));
    const ring = nodes.filter((n) => n.id !== opts.focus).sort((a, b) => (ups.has(b.id) - ups.has(a.id)) || (a.t.name || a.id).localeCompare(b.t.name || b.id));
    nodes.forEach((n) => { if (n.id === opts.focus) { n.x = W / 2; n.y = H / 2; } });
    const R = Math.min(W, H) * 0.36;
    ring.forEach((n, i) => { const a = -Math.PI / 2 + i * 2 * Math.PI / Math.max(1, ring.length), r = ring.length > 14 && i % 2 ? R * 0.62 : R;
      n.x = W / 2 + Math.cos(a) * r * 1.3; n.y = H / 2 + Math.sin(a) * r; });
  } else {
    let fresh = 0;
    nodes.forEach((n, i) => { const p = MAP.pos[n.id]; if (p) { n.x = p.x; n.y = p.y; } else { fresh++; const a = i * 2.4; n.x = W / 2 + Math.cos(a) * (60 + i * 4); n.y = H / 2 + Math.sin(a) * (60 + i * 4); } });
    if (fresh) { nodes.forEach((n) => { n.fixed = !!MAP.pos[n.id] && fresh < nodes.length / 3; }); layout(nodes, edges, W, H, fresh === nodes.length ? 320 : 160); nodes.forEach((n) => { n.fixed = false; }); }
    nodes.forEach((n) => { MAP.pos[n.id] = { x: n.x, y: n.y }; });
  }
  const by = Object.fromEntries(nodes.map((n) => [n.id, n]));
  // fit
  const xs = nodes.map((n) => n.x), ys = nodes.map((n) => n.y);
  const x0 = Math.min(...xs) - 60, x1 = Math.max(...xs) + 60, y0 = Math.min(...ys) - 30, y1 = Math.max(...ys) + 30;
  let v = !opts.focus && MAP.view ? MAP.view : (() => { const k = Math.min(W / (x1 - x0 || 1), H / (y1 - y0 || 1), opts.focus ? 1.2 : 2); return { k, x: W / 2 - k * (x0 + x1) / 2, y: H / 2 - k * (y0 + y1) / 2 }; })();
  let hover = null, q = (opts.query || "").toLowerCase();
  const S2 = (n) => [n.x * v.k + v.x, n.y * v.k + v.y];

  function draw() {
    const ink = css("--ink") || "#222", muted = css("--muted") || "#888", line = css("--line") || "#ccc", bg = css("--card") || "#fff";
    cx.setTransform(dpr, 0, 0, dpr, 0, 0); cx.clearRect(0, 0, W, H);
    const near = new Set();
    const focus = hover || opts.focus;
    if (focus) { near.add(focus); edges.forEach((e) => { if (e.s === focus) near.add(e.t); if (e.t === focus) near.add(e.s); }); }
    for (const e of edges) {
      const a = by[e.s], b = by[e.t]; if (!a || !b) continue;
      const [ax, ay] = S2(a), [bx, by2] = S2(b), on = !focus || (near.has(e.s) && near.has(e.t));
      cx.globalAlpha = on ? 0.9 : 0.15; cx.strokeStyle = on && focus ? ink : line; cx.lineWidth = 1.4;
      cx.beginPath(); cx.moveTo(ax, ay); cx.lineTo(bx, by2); cx.stroke();
      if (focus && on && W > 500) { cx.setLineDash([]); cx.fillStyle = muted; cx.font = "10px -apple-system, sans-serif"; cx.textAlign = "center"; cx.fillText(e.type, (ax + bx) / 2, (ay + by2) / 2 - 3); }
    }
    cx.setLineDash([]);
    const placed = [];
    const order = nodes.slice().sort((a, b) => (near.has(b.id) - near.has(a.id)) || (b.deg - a.deg));
    for (const n of order) {
      const [x, y] = S2(n), t = n.t, r = (4.5 + Math.min(4, Math.sqrt(n.deg))) * (n.id === opts.focus ? 1.5 : 1) * Math.max(0.8, Math.min(1.5, v.k));
      const label = t.name || t.id, match = q && (label + " " + t.kind).toLowerCase().includes(q);
      cx.globalAlpha = (!focus || near.has(n.id)) && (!q || match) ? 1 : 0.2;
      cx.fillStyle = kindColor(t.kind);
      cx.beginPath(); cx.arc(x, y, r, 0, 2 * Math.PI); cx.fill();
      if (n.id === hover || n.id === opts.focus || match) { cx.strokeStyle = ink; cx.lineWidth = 2; cx.stroke(); }
      // labels: the important ones first, none on top of another
      const show = opts.focus || v.k > 1.4 || n.deg >= 3 || near.has(n.id) || match;
      if (!show) continue;
      cx.font = (n.id === hover || n.id === opts.focus ? "600 " : "") + "11px -apple-system, sans-serif";
      const w = cx.measureText(label).width, box = [x + r + 3, y - 7, w, 14];
      if (placed.some((p) => !(box[0] > p[0] + p[2] || box[0] + box[2] < p[0] || box[1] > p[1] + p[3] || box[1] + box[3] < p[1])) && n.id !== hover) continue;
      placed.push(box);
      cx.globalAlpha = Math.min(cx.globalAlpha, 1); cx.fillStyle = bg; cx.globalAlpha *= 0.75; cx.fillRect(box[0] - 2, box[1], w + 4, 14);
      cx.globalAlpha = (!focus || near.has(n.id)) && (!q || match) ? 1 : 0.25; cx.fillStyle = ink; cx.textAlign = "left"; cx.fillText(label, x + r + 3, y + 4);
    }
    cx.globalAlpha = 1;
  }

  function hit(px, py) {
    let best = null, bd = 14 * 14;
    for (const n of nodes) { const [x, y] = S2(n), d = (x - px) ** 2 + (y - py) ** 2; if (d < bd) { bd = d; best = n; } }
    return best;
  }
  let drag = null, moved = false;
  cv.addEventListener("pointerdown", (ev) => {
    const r = cv.getBoundingClientRect(), px = ev.clientX - r.left, py = ev.clientY - r.top, n = hit(px, py);
    drag = { n, px, py, vx: v.x, vy: v.y }; moved = false; cv.setPointerCapture(ev.pointerId);
  });
  cv.addEventListener("pointermove", (ev) => {
    const r = cv.getBoundingClientRect(), px = ev.clientX - r.left, py = ev.clientY - r.top;
    if (drag) {
      if (Math.abs(px - drag.px) + Math.abs(py - drag.py) > 3) moved = true;
      if (drag.n && moved) { drag.n.x = (px - v.x) / v.k; drag.n.y = (py - v.y) / v.k; if (!opts.focus) MAP.pos[drag.n.id] = { x: drag.n.x, y: drag.n.y }; }
      else if (!drag.n) { v.x = drag.vx + px - drag.px; v.y = drag.vy + py - drag.py; }
      draw(); return;
    }
    const n = hit(px, py), id = n ? n.id : null;
    if (id !== hover) { hover = id; cv.style.cursor = id ? "pointer" : "grab"; cv.title = n ? `${n.t.name || n.id} · ${n.t.kind || "no kind"} · ${n.deg} relation(s) (click to open)` : ""; draw(); }
  });
  cv.addEventListener("pointerup", () => {
    if (drag && drag.n && !moved && drag.n.id !== opts.focus) go("e/" + drag.n.id);
    if (drag && moved && !opts.focus) { try { localStorage.setItem("lattice-map-" + MAP.ns, JSON.stringify(MAP.pos)); } catch (e) { /* private mode */ } }
    drag = null;
  });
  cv.addEventListener("pointerleave", () => { if (!drag && hover) { hover = null; draw(); } });
  cv.addEventListener("wheel", (ev) => {
    ev.preventDefault();
    const r = cv.getBoundingClientRect(), px = ev.clientX - r.left, py = ev.clientY - r.top, f = Math.exp(-ev.deltaY * 0.0015);
    const k = Math.max(0.2, Math.min(6, v.k * f)); v.x = px - (px - v.x) * k / v.k; v.y = py - (py - v.y) * k / v.k; v.k = k;
    if (!opts.focus) MAP.view = v;
    draw();
  }, { passive: false });
  if (!opts.focus) MAP.view = v;
  draw();
  return { setQuery: (s) => { q = (s || "").toLowerCase(); draw(); },
           relayout: () => { MAP.pos = {}; MAP.view = null; try { localStorage.removeItem("lattice-map-" + MAP.ns); } catch (e) { /* */ } drawMap(host, opts); } };
}
