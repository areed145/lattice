// Network diagrams for the entity service: the whole graph (Map tab) and one thing's neighbours (its page).
// Canvas, a small force layout, pan/zoom/drag; a click on a node opens that thing (#things/<id>).
"use strict";

const MAP = { pos: {}, view: null, services: false };
try { MAP.pos = JSON.parse(localStorage.getItem("entities-map-pos") || "{}"); } catch (e) { MAP.pos = {}; }
const SOFTC = new Set(["runs on", "service", "integration", "cloud", "tailnet"]);
const KIND_COLOR = { infrastructure: "#05addb", hub: "#c99207", device: "#84ae03", service: "#935edf" };
const STATUS_RING = { offline: "#e43979", partial: "#ef5b36" };

function css(v) { return getComputedStyle(document.documentElement).getPropertyValue(v).trim(); }

function layout(nodes, edges, W, H, ticks) {
  const by = Object.fromEntries(nodes.map((n) => [n.id, n]));
  const es = edges.map((e) => [by[e.s], by[e.t], e.conn]).filter((e) => e[0] && e[1]);
  for (let k = 0; k < ticks; k++) {
    const a = 1 - k / ticks;
    for (let i = 0; i < nodes.length; i++) for (let j = i + 1; j < nodes.length; j++) {
      const p = nodes[i], q = nodes[j];
      let dx = q.x - p.x, dy = q.y - p.y; const d2 = dx * dx + dy * dy || 1, d = Math.sqrt(d2), f = 2600 * a / d2;
      dx /= d; dy /= d;
      if (!p.fixed) { p.vx -= dx * f; p.vy -= dy * f; }
      if (!q.fixed) { q.vx += dx * f; q.vy += dy * f; }
    }
    for (const [s, t, conn] of es) {
      const L = SOFTC.has(conn) ? 80 : /radio|built in/.test(conn) ? 55 : 100;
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
  let things = S.things, edges = S.edges;
  if (!opts.focus && !MAP.services) {   // HA's services (Sun, Backup, Version...) hidden unless asked for
    const keep = new Set(things.filter((t) => t.kind !== "service" || t.id === "proxmox").map((t) => t.id));
    things = things.filter((t) => keep.has(t.id));
    edges = edges.filter((e) => keep.has(e.s) && keep.has(e.t));
  }
  if (!opts.focus && typeof inHouse === "function" && house) {   // one site (and what all share)
    things = things.filter(inHouse);
    const keep = new Set(things.map((t) => t.id));
    edges = edges.filter((e) => keep.has(e.s) && keep.has(e.t));
  }
  if (opts.focus) {
    const near = new Set([opts.focus]);
    edges.forEach((e) => { if (e.s === opts.focus) near.add(e.t); if (e.t === opts.focus) near.add(e.s); });
    things = things.filter((t) => near.has(t.id));
    edges = edges.filter((e) => near.has(e.s) && near.has(e.t));
  }
  const nodes = things.map((t) => ({ id: t.id, t, x: 0, y: 0, vx: 0, vy: 0 }));
  if (opts.focus) {   // centre and a ring, upstream first
    const ups = new Set(edges.filter((e) => e.s === opts.focus).map((e) => e.t));
    const ring = nodes.filter((n) => n.id !== opts.focus).sort((a, b) => (ups.has(b.id) - ups.has(a.id)) || a.t.label.localeCompare(b.t.label));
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
      cx.globalAlpha = on ? 0.9 : 0.15; cx.strokeStyle = on && focus ? ink : line; cx.lineWidth = SOFTC.has(e.conn) ? 1 : 1.6;
      cx.setLineDash(SOFTC.has(e.conn) ? [3, 4] : /radio|built in/.test(e.conn) ? [6, 3] : []);
      cx.beginPath(); cx.moveTo(ax, ay); cx.lineTo(bx, by2); cx.stroke();
      if (focus && on && W > 500) { cx.setLineDash([]); cx.fillStyle = muted; cx.font = "10px -apple-system, sans-serif"; cx.textAlign = "center"; cx.fillText(e.conn, (ax + bx) / 2, (ay + by2) / 2 - 3); }
    }
    cx.setLineDash([]);
    const placed = [];
    const order = nodes.slice().sort((a, b) => (near.has(b.id) - near.has(a.id)) || (b.t.kind === "infrastructure") - (a.t.kind === "infrastructure"));
    for (const n of order) {
      const [x, y] = S2(n), t = n.t, r = (t.kind === "infrastructure" ? 8 : t.kind === "hub" ? 7 : t.kind === "service" ? 4.5 : 5.5) * (n.id === opts.focus ? 1.5 : 1) * Math.max(0.8, Math.min(1.5, v.k));
      const match = q && (t.label + " " + t.area).toLowerCase().includes(q);
      cx.globalAlpha = (!focus || near.has(n.id)) && (!q || match) ? 1 : 0.2;
      cx.fillStyle = KIND_COLOR[t.kind] || muted;
      cx.beginPath();
      if (t.kind === "infrastructure") cx.rect(x - r, y - r, 2 * r, 2 * r); else cx.arc(x, y, r, 0, 2 * Math.PI);
      cx.fill();
      if (STATUS_RING[t.status]) { cx.strokeStyle = STATUS_RING[t.status]; cx.lineWidth = 2; cx.stroke(); }
      if (n.id === hover || n.id === opts.focus || match) { cx.strokeStyle = ink; cx.lineWidth = 2; cx.stroke(); }
      // labels: the important ones first, none on top of another
      const show = opts.focus || v.k > 1.4 || t.kind === "infrastructure" || t.kind === "hub" || near.has(n.id) || match;
      if (!show) continue;
      cx.font = (n.id === hover || n.id === opts.focus ? "600 " : "") + "11px -apple-system, sans-serif";
      const w = cx.measureText(t.label).width, box = [x + r + 3, y - 7, w, 14];
      if (placed.some((p) => !(box[0] > p[0] + p[2] || box[0] + box[2] < p[0] || box[1] > p[1] + p[3] || box[1] + box[3] < p[1])) && n.id !== hover) continue;
      placed.push(box);
      cx.globalAlpha = Math.min(cx.globalAlpha, 1); cx.fillStyle = bg; cx.globalAlpha *= 0.75; cx.fillRect(box[0] - 2, box[1], w + 4, 14);
      cx.globalAlpha = (!focus || near.has(n.id)) && (!q || match) ? 1 : 0.25; cx.fillStyle = ink; cx.textAlign = "left"; cx.fillText(t.label, x + r + 3, y + 4);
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
    if (id !== hover) { hover = id; cv.style.cursor = id ? "pointer" : "grab"; cv.title = n ? `${n.t.label} · ${n.t.kind} · ${n.t.integration} · ${n.t.status} (click to open)` : ""; draw(); }
  });
  cv.addEventListener("pointerup", () => {
    if (drag && drag.n && !moved && drag.n.id !== opts.focus) go("things", drag.n.id);
    if (drag && moved && !opts.focus) { try { localStorage.setItem("entities-map-pos", JSON.stringify(MAP.pos)); } catch (e) { /* private mode */ } }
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
           relayout: () => { MAP.pos = {}; MAP.view = null; try { localStorage.removeItem("entities-map-pos"); } catch (e) { /* */ } drawMap(host, opts); } };
}
