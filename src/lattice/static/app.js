// Lattice UI. Everything is built with DOM calls (no HTML strings): names come from HA and could hold anything.
"use strict";

let S = null, tab = "map", picked = null, filter = "", house = localStorage.getItem("lattice-site") || "";
const pending = {};   // choices made in a form but not yet saved, by thing: kept when the page redraws
const $ = (id) => document.getElementById(id);

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat()) if (k !== null && k !== undefined && k !== false) el.append(k instanceof Node ? k : String(k));
  return el;
}

function toast(msg, err) {
  const t = $("toast");
  t.textContent = msg;
  t.className = "toast" + (err ? " err" : "");
  t.hidden = false;
  clearTimeout(toast.t);
  toast.t = setTimeout(() => { t.hidden = true; }, err ? 6000 : 2500);
}

async function load() {
  const r = await fetch("/api/state");
  const first = !S;
  S = await r.json();
  if (first) { route(); header(); }
  render();
}

// the header's links to the places around it (config ui.nav), with Lattice itself as the current one
function header() {
  const nav = $("places");
  if (!nav) return;
  nav.replaceChildren(h("a", { href: "/", class: "on", "aria-current": "page" }, C().title || "Lattice"),
    ...(C().nav || []).map((n) => h("a", { href: n.url }, n.label)));
}

async function act(body, ok) {
  const r = await fetch("/api/action", { method: "POST", headers: { "Content-Type": "application/json", "X-Lattice": "1" }, body: JSON.stringify(body) });
  const j = await r.json();
  if (!r.ok) { toast(j.error || "That didn't work", true); return false; }
  S = j;
  render();
  if (ok) toast(ok);
  return true;
}

const byId = () => Object.fromEntries(S.things.map((t) => [t.id, t]));
// the sites, their Home Assistant and Proxmox links, and the page's own links: from the server's config
const C = () => (S && S.config) || { sites: {}, default_site: "home", nav: [] };
const DEF = () => C().default_site;
const SITE_KEYS = () => Object.keys(C().sites);
const MULTI = () => SITE_KEYS().length > 1;
const siteLabel = (k) => k === "shared" ? (MULTI() ? "All sites" : "Shared") : ((C().sites[k] || {}).label || k);
const haOf = (site) => (C().sites[site] || C().sites[DEF()] || {}).ha || "";
const out = (href, text, title) => href ? h("a", { href, target: "_blank", rel: "noopener", title: title || null }, text) : h("span", {}, text);
const thingUrl = (t) => C().thing_link ? C().thing_link.replace("{label}", encodeURIComponent(t.label)).replace("{id}", encodeURIComponent(t.id)) : "";
const siteOfKey = (k) => { const head = (k || "").split(":")[0]; return (k || "").includes(":") && C().sites[head] ? head : DEF(); };
function memberUrl(m) {
  if (m.source === "ha_device") return haOf(m.site) ? `${haOf(m.site)}/config/devices/device/${m.key}` : "";
  const PVE = (C().sites[m.site] || {}).proxmox;
  if (!PVE) return "";
  const type = (m.integration || "").split(" ")[1], vmid = (m.model || "").replace("vmid ", "");
  return type === "node" ? `${PVE}/#v1:0:=node%2F${m.key}` : vmid ? `${PVE}/#v1:0:=${type}%2F${vmid}` : PVE;
}
const memberRef = (m) => m.ref || (m.source === "ha_device" ? "ha:" : "proxmox:") + m.key;
// the site filter (Map and Things): a site shows its own things and the shared ones. Hidden with one site.
const inHouse = (t) => !house || !C().sites[house] || (t.site || DEF()) === house || t.site === "shared";
function houseSelect() {
  if (!MULTI()) return null;
  const sel = h("select", { title: "Which site" }, h("option", { value: "" }, "All sites"),
    SITE_KEYS().map((k) => h("option", { value: k, selected: house === k ? true : null }, siteLabel(k))));
  sel.addEventListener("change", () => { house = sel.value; localStorage.setItem("lattice-site", house); render(); });
  return sel;
}

// deeplinks: #suggestions, #things, #things/<id>, #issues, #model, #find/<name> (a thing by its name, from a dashboard)
function route() {
  const [t, ...rest] = decodeURIComponent(location.hash.slice(1)).split("/");
  const arg = rest.join("/");
  if (t === "find" && S) {
    // a Grafana variable that allows several reads {Name} or {A,B}: open the first that matches
    const names = /^\{.*\}$/.test(arg) ? arg.slice(1, -1).split(",") : [arg];
    const low = (s) => (s || "").trim().toLowerCase();
    const match = (n) => S.things.find((x) => low(x.label) === low(n)) || S.things.find((x) => x.members.some((m) => low(m.name) === low(n)));
    const hit = names.map(match).find(Boolean);
    tab = "things"; picked = hit ? hit.id : null; filter = hit ? "" : names[0];
    history.replaceState(null, "", hit ? "#things/" + hit.id : "#things");
  } else if (["map", "suggestions", "things", "issues", "model"].includes(t)) {
    tab = t; if (t === "things") picked = arg || picked;
  }
}
function go(t, id) {
  tab = t; if (id !== undefined) picked = id;
  history.replaceState(null, "", "#" + t + (t === "things" && picked ? "/" + picked : ""));
  render();
}
window.addEventListener("hashchange", () => { route(); render(); });
const ref = (t) => t.id;   // the server turns d:/pve: ids into ha:/proxmox: references

function statusBar() {
  const st = S.status, el = $("status");
  el.replaceChildren();
  const pill = (label, v) => el.append(h("span", { class: "pill " + (/^ok/.test(v || "") ? "ok" : /^(off|not read yet|not yet)/.test(v || "") ? "off" : "bad"), title: v || "" }, label + ": " + (v || "").replace(/^ok: /, "")));
  const sites = st.sites || {};
  for (const site of Object.keys(sites)) {
    const s = sites[site], pre = MULTI() ? siteLabel(site) + " " : "";
    pill(pre + "HA", s.ha);
    if (s.proxmox !== "off") pill(pre + "Proxmox", s.proxmox);
  }
  pill("InfluxDB", st.published);
  if (st.last_run) el.append(h("span", { class: "muted" }, "updated " + new Date(st.last_run * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })));
  el.append(h("button", { class: "b", onclick: () => act({ action: "refresh" }, "Read the sources again") }, "Refresh now"));
}

function tabs() {
  const issues = S.unresolved.length + S.renamed.length + S.renames.length;
  const list = [["map", "Map", null], ["suggestions", "Suggestions", S.suggestions.length], ["things", "Things", S.things.length],
                ["issues", "Issues", issues], ["model", "Model", null]];
  $("tabs").replaceChildren(...list.map(([k, label, n]) => h("button", { class: tab === k ? "on" : "", onclick: () => go(k) },
    label, n !== null ? h("span", { class: "n" }, n) : null)));
}

function thingName(t) {
  return [t.label, h("span", { class: "kind" }, t.kind)];
}

function suggestionsView() {
  const T = byId();
  if (!S.suggestions.length) return h("div", { class: "card empty" }, "No suggestions: nothing else looks like the same thing.");
  return h("div", {},
    h("p", { class: "muted" }, "Pairs that look like one real thing. “Same thing” joins them everywhere (the map shows one node, its page shows both). “Different” stops the suggestion, and splits a pair that only shares a name."),
    S.suggestions.map((s) => h("div", { class: "card sugg" },
      h("div", { class: "pair" }, h("a", { href: "#things/" + s.a_id }, ...thingName(T[s.a_id] || { label: s.a_label, kind: s.a_kind })), h("span", { class: "x" }, "⟷"),
        h("a", { href: "#things/" + s.b_id }, ...thingName(T[s.b_id] || { label: s.b_label, kind: s.b_kind })), h("span", { class: "score" }, Math.round(s.score * 100) + "%")),
      h("div", { class: "actions" },
        h("button", { class: "b primary", onclick: () => act({ action: "alias", a: s.a_id, b: s.b_id }, `Joined ${s.a_label} and ${s.b_label}`) }, "Same thing"),
        h("button", { class: "b", onclick: () => act({ action: "not_alias", a: s.a_id, b: s.b_id }, "Won't suggest that again") }, "Different")),
      h("div", { class: "reasons" }, s.reasons.join(" · ")))));
}

function entityList(t, m) {
  // the HA device's entities: short name, value now, a link to its history in HA
  const es = (t.entity_list || []).filter((e) => e.device === m.key);
  if (!es.length) return null;
  return h("table", { class: "ents" }, es.map((e) => h("tr", {},
    h("td", {}, out(`${haOf(m.site)}/history?entity_id=${encodeURIComponent(e.entity_id)}`, e.short, "History in Home Assistant")),
    h("td", { class: "val" }, e.state === null || e.state === undefined ? "" : String(e.state)),
    h("td", { class: "muted" }, e.entity_id, e.former.length ? " (was " + e.former.join(", ") + ")" : ""))));
}

function attachedEntities(t) {
  // HA entities on no device (YAML template and ping sensors) attached to this thing
  const mine = (t.entity_list || []).filter((e) => e.device === "");
  const pick = h("input", { list: "loose-" + t.id, placeholder: "Attach an entity on no device: sensor.…", size: 34 });
  // another site's are named "<site>:sensor.…": each site can have a sensor with one id
  const opts = h("datalist", { id: "loose-" + t.id }, (S.loose || []).map((e) => h("option", { value: e.key || e.entity_id }, e.name)));
  return h("details", { class: "dev", open: mine.length ? true : null },
    h("summary", {}, "Entities on no device", h("span", { class: "src" }, ` · ${mine.length} attached`)),
    mine.length ? h("table", { class: "ents" }, mine.map((e) => h("tr", {},
      h("td", {}, out(haOf(siteOfKey(e.key)) && `${haOf(siteOfKey(e.key))}/history?entity_id=${encodeURIComponent(e.entity_id)}`, e.name, "History in Home Assistant")),
      h("td", { class: "val" }, e.state === null || e.state === undefined ? "" : String(e.state)),
      h("td", { class: "muted" }, e.key || e.entity_id),
      h("td", {}, h("button", { class: "link", onclick: () => act({ action: "detach", entity: e.key || e.entity_id }, "Detached") }, "remove"))))) : null,
    h("div", { class: "form" }, pick, opts,
      h("button", { class: "b", onclick: () => pick.value && act({ action: "attach", thing: t.id, entity: pick.value.trim() }, "Attached") }, "Attach")));
}

function members(t) {
  return h("div", { class: "chips" }, t.members.map((m) => h("span", { class: "chip" },
    out(memberUrl(m), m.name, m.source === "ha_device" ? "Open in Home Assistant" : "Open in Proxmox"), h("span", { class: "src" }, m.integration || m.source),
    t.members.length > 1 && m.source === "ha_device"
      ? h("button", { class: "link", title: "Not the same thing", onclick: () => act({ action: "not_alias", a: memberRef(m), b: t.id }, `Split ${m.name} off`) }, "split")
      : null,
    // part of this thing, but not how it connects (HA's mount of a share, a HomeKit bridge entry): no link of its own
    m.source === "ha_device" ? (isQuiet(memberRef(m))
      ? h("button", { class: "link", title: "It adds no connection of its own; click to let it", onclick: () => act({ action: "unquiet", device: memberRef(m) }, `${m.name} connects again`) }, "silent")
      : t.members.length > 1 ? h("button", { class: "link muted-link", title: "Part of this thing, but not how it connects: it adds no connection of its own",
          onclick: () => act({ action: "quiet", device: memberRef(m) }, `${m.name} adds no connection now`) }, "mute") : null) : null)));
}

function isQuiet(ref) {
  const r = (S.model.devices || {})[ref];
  return Array.isArray(r) && r[0] === null && r[1] === null;
}

function connections(t) {
  const T = byId(), model = new Set(S.model_links.map((l) => [l.s, l.t, l.conn].join("|")));
  const rows = S.edges.filter((e) => e.s === t.id || e.t === t.id).map((e) => {
    const other = T[e.s === t.id ? e.t : e.s] || { label: "?", id: "" }, up = e.s === t.id;
    const inModel = e.rule || model.has([e.s, e.t, e.conn].join("|")) || model.has([e.t, e.s, e.conn].join("|"));
    return h("tr", {},
      h("td", {}, up ? "connects to" : "has"), h("td", {}, h("a", { href: "#things/" + other.id }, other.label)),
      h("td", {}, e.conn), h("td", { class: "muted" }, e.why),
      h("td", {}, inModel ? h("button", { class: "link", onclick: () => act({ action: "unlink", a: e.s, b: e.t, conn: e.conn }, "Connection removed") }, "remove") : null));
  });
  return rows.length ? h("table", {}, h("tr", {}, h("th", {}, ""), h("th", {}, "Thing"), h("th", {}, "Connection"), h("th", {}, "From"), h("th", {}, "")), rows)
                     : h("p", { class: "muted" }, "No connections.");
}

function picker(placeholder, onpick, exclude, current) {
  const opts = S.things.filter((x) => x.id !== exclude).sort((a, b) => a.label.localeCompare(b.label));
  const sel = h("select", {}, h("option", { value: "" }, placeholder),
    opts.map((x) => h("option", { value: x.id, selected: x.id === current ? true : null }, `${x.label} (${x.kind})`)));
  sel.addEventListener("change", () => onpick(sel.value));
  return sel;
}

function detail(t) {
  if (!t) return h("div", { class: "card empty" }, "Pick a thing on the left.");
  const conns = Array.from(new Set(S.edges.map((e) => e.conn))).sort();
  const p = pending[t.id] || (pending[t.id] = {});
  const conn = h("input", { list: "conns", placeholder: "ethernet, wi-fi, USB…", size: 16 });
  const mt = S.model.things.find((x) => x.id === t.id);
  return h("div", {},
    h("div", { class: "card" },
      h("h2", {}, t.label, h("span", { class: "kind" }, `${t.kind}${MULTI() ? " · " + siteLabel(t.site || DEF()) : ""} · ${t.area}${t.floor ? ` (${t.floor})` : ""} · ${t.status}`)),
      h("div", { class: "chips links" }, thingUrl(t) ? out(thingUrl(t), (C().thing_link_label || "Dashboard") + " ↗") : null,
        ...t.members.map((m) => out(memberUrl(m), (m.source === "ha_device" ? "HA: " : "Proxmox: ") + m.name + " ↗")),
        h("a", { href: "#things/" + t.id, title: "Link to this thing here" }, "link")),
      h("div", { class: "muted" }, `${t.integration}${t.model ? " · " + t.manufacturer + " " + t.model : ""} · ${t.entities} entities${t.unavailable ? ", " + t.unavailable + " unavailable" : ""}`),
      (() => { const box = h("div", { class: "mini" }); setTimeout(() => drawMap(box, { focus: t.id, height: 300 }), 0); return box; })(),
      editForm(t),
      topoForm(t),
      h("h3", {}, "Is"), members(t), attachedEntities(t),
      t.members.filter((m) => m.source === "ha_device").map((m) => {
        const tbl = entityList(t, m);
        return tbl ? h("details", { class: "dev", open: t.members.length <= 3 ? true : null },
          h("summary", {}, m.name, h("span", { class: "src" }, ` ${m.integration} · ${(t.entity_list || []).filter((e) => e.device === m.key).length} entities`)), tbl) : null;
      }),
      h("div", { class: "form" }, picker("Same thing as…", (v) => { p.alias = v; }, t.id, p.alias),
        h("button", { class: "b primary", onclick: async () => {
          if (!p.alias) return toast("Pick the thing it's the same as first", true);
          const other = byId()[p.alias];
          if (await act({ action: "alias", a: t.id, b: p.alias }, `Joined with ${other ? other.label : "it"}`)) delete p.alias;
        } }, "Join")),
      h("h3", {}, "Connections"), connections(t),
      h("datalist", { id: "conns" }, conns.map((c) => h("option", { value: c }))),
      h("div", { class: "form" }, h("span", { class: "muted", title: "For an HA device this replaces how it connects now" }, "Connects up to"), picker("…", (v) => { p.to = v; }, t.id, p.to), conn,
        h("button", { class: "b", onclick: async () => {
          if (!p.to || !conn.value.trim()) return toast("Pick what it connects to, and how", true);
          if (await act({ action: "link", a: t.id, b: p.to, conn: conn.value }, "Connection set")) delete p.to;
        } }, "Add")),
      mt ? thingForm(mt) : null,
      null));
}

function topoForm(t) {
  // its box on a topology diagram (published as topo_x, topo_y, topo_w, topo_h): position and size in % of the panel, and the HA sensor that colors it
  const b = t.topo || {}, f = {};
  const num = (k, label) => h("label", {}, label, f[k] = h("input", { type: "number", step: "0.5", value: b[k] ?? "", size: 4, style: null }));
  const status = h("input", { value: b.status || "", placeholder: "status_… (text up/down)", size: 22 });
  return h("details", { class: "dev", open: t.topo ? true : null },
    h("summary", {}, "On the Topology page", h("span", { class: "src" }, t.topo ? ` · box at ${b.x}%, ${b.y}%` : " · not shown")),
    h("div", { class: "form" }, num("x", "Left %"), num("y", "Top %"), num("w", "Width %"), num("h", "Height %"), h("label", {}, "Status sensor", status),
      h("button", { class: "b", onclick: () => act({ action: "topo", thing: t.id, box: { x: f.x.value || 50, y: f.y.value || 88, w: f.w.value || 10, h: f.h.value || 8, status: status.value.trim() } }, "Placed on Topology") }, t.topo ? "Save" : "Show on Topology"),
      t.topo ? h("button", { class: "link", onclick: () => act({ action: "topo", thing: t.id, box: null }, "Removed from Topology") }, "remove") : null));
}

function editForm(t) {
  // what a thing is called and is, everywhere Lattice's graph is read. Blank: what HA says.
  const names = Array.from(new Set([t.label, ...t.members.map((m) => m.name)]));
  const areas = Array.from(new Set(S.things.map((x) => x.area).filter((a) => a && a !== "(no area)"))).sort();
  const ov = (S.model.overrides || {}), mt = S.model.things.find((x) => x.id === t.id);
  const mine = mt || Object.entries(ov).find(([k]) => t.members.some((m) => k === memberRef(m)))?.[1] || {};
  const name = h("input", { value: t.label, list: "names-" + t.id, size: 26 });
  const kind = h("select", {}, h("option", { value: "" }, `automatic (${t.kind})`),
    ["infrastructure", "hub", "device", "service"].map((k) => h("option", { value: k, selected: mine.kind === k ? true : null }, k)));
  const area = h("input", { value: mine.area || "", list: "areas", size: 16, placeholder: t.area });
  // which site: a hand-made thing's own; for the rest, the site its HA or Proxmox is in unless set here
  const site = h("select", {}, h("option", { value: "" }, mt ? `${siteLabel(DEF())} (default)` : `automatic (${siteLabel(t.site || DEF())})`),
    [...SITE_KEYS(), "shared"].map((k) => h("option", { value: k, selected: mine.site === k ? true : null }, siteLabel(k))));
  return h("div", {},
    h("h3", {}, "Name and type"),
    h("div", { class: "form" },
      h("label", {}, "Display name", name), h("label", {}, "Type", kind), h("label", {}, "Area", area), h("label", {}, "Site", site),
      h("datalist", { id: "names-" + t.id }, names.map((n) => h("option", { value: n }))),
      h("datalist", { id: "areas" }, areas.map((n) => h("option", { value: n }))),
      h("button", { class: "b primary", onclick: async () => {
        const before = S.things.length;
        if (!(await act({ action: "edit", thing: t.id, name: name.value, kind: kind.value, area: area.value, site: site.value }))) return;
        // the same name as another thing makes them one: follow it to the joined thing
        const joined = S.things.length < before && S.things.find((x) => x.label === name.value.trim());
        if (joined) { toast(`Same name as another thing: joined them as ${joined.label}`); go("things", joined.id); } else toast("Saved");
      } }, "Save"),
      !mt ? h("button", { class: "link", title: "Back to what HA or Proxmox says", onclick: () => act({ action: "edit", thing: t.id }, "Back to HA's name and type") }, "reset") : null),
    names.length > 1 ? h("div", { class: "chips" }, h("span", { class: "muted" }, "Names it has:"),
      names.map((n) => h("button", { class: "b", onclick: () => { name.value = n; } }, n))) : null);
}

function thingForm(mt) {
  const f = {};
  const field = (k, label, v) => h("label", {}, label, f[k] = h("input", { value: v || "", size: k === "id" ? 10 : 18, disabled: k === "id" && mt.id ? true : null }));
  const mem = h("textarea", { placeholder: "@HA device name, ha:<device id>, proxmox:<host> (another site's: @site:Name, ha:site:<id>, proxmox:site:<host>), one per line" }, (mt.members || []).join("\n"));
  return h("div", {},
    h("h3", {}, mt.id ? "Also is (in the model)" : "New thing"),
    mt.id ? null : h("div", { class: "form" }, field("id", "Id", mt.id), field("label", "Name", mt.label), field("area", "Area", mt.area), field("kind", "Type", mt.kind),
      h("label", {}, "Site", f.site = h("select", {}, [...SITE_KEYS(), "shared"].map((k) => h("option", { value: k, selected: (house || DEF()) === k ? true : null }, siteLabel(k)))))),
    h("label", { class: "muted" }, "Also is (beyond HA devices named like it)"), mem,
    h("div", { class: "form" },
      h("button", { class: "b primary", onclick: () => act({ action: "thing", thing: mt.id
        ? Object.assign({}, mt, { members: mem.value.split("\n").map((x) => x.trim()).filter(Boolean) })
        : { id: f.id.value.trim(), label: f.label.value.trim(), area: f.area.value.trim(), kind: f.kind.value.trim(), site: f.site.value === DEF() ? "" : f.site.value,
            members: mem.value.split("\n").map((x) => x.trim()).filter(Boolean) } }, "Saved") }, mt.id ? "Save members" : "Add"),
      mt.id ? h("button", { class: "b danger", onclick: () => confirm(`Delete ${mt.label} from the model?`) && act({ action: "delete_thing", a: mt.id }, "Deleted") }, "Delete") : null));
}

function thingsView() {
  const T = byId(), q = filter.toLowerCase();
  const shown = S.things.filter((t) => inHouse(t) && (!q || (t.label + " " + t.kind + " " + t.area + " " + (t.floor || "") + " " + t.integration + " " + t.members.map((m) => m.name).join(" ")).toLowerCase().includes(q)));
  const search = h("input", { placeholder: "Filter: name, area, floor, integration…", value: filter, size: 28 });
  search.addEventListener("input", () => { filter = search.value; const c = document.activeElement === search; render(); if (c) { const s = $("main").querySelector("input"); s.focus(); s.setSelectionRange(s.value.length, s.value.length); } });
  return h("div", {},
    h("div", { class: "form" }, search, houseSelect(), h("button", { class: "b", onclick: () => go("things", "__new") }, "New thing"),
      h("span", { class: "muted" }, `${shown.length} of ${S.things.length}`)),
    h("div", { class: "grid" },
      h("div", { class: "card list" }, shown.map((t) => h("div", { class: "row" + (t.id === picked ? " on" : ""), onclick: () => go("things", t.id) },
        h("span", {}, t.label), h("span", { class: "meta" }, `${!house && MULTI() && t.site && t.site !== DEF() ? siteLabel(t.site) + " · " : ""}${t.kind}${t.members.length > 1 ? " · " + t.members.length + " in one" : ""}`)))),
      picked === "__new" ? h("div", { class: "card" }, thingForm({ id: "", label: "", members: [] })) : detail(T[picked])));
}

function issuesView() {
  const sec = (title, note, rows) => h("div", { class: "card" }, h("h2", {}, title), h("p", { class: "muted" }, note),
    rows.length ? h("table", {}, rows) : h("p", { class: "muted" }, "None."));
  return h("div", {},
    sec("Rules that name nothing", "A reference in the model that matches no HA device, Proxmox guest or thing. Fix it in the model, or join it to what it means.",
      S.unresolved.map((u) => h("tr", {}, h("td", {}, u.ref), h("td", { class: "muted" }, u.where)))),
    sec("Devices renamed in HA", "A rule names the device by its old name; it still applies (the service remembers which device it meant), but the model should say the new name.",
      S.renamed.map((u) => h("tr", {}, h("td", {}, u.ref), h("td", {}, "→ " + u.now)))),
    sec("Entity ids renamed in HA", "InfluxDB keeps the history under the old id. Lattice publishes both ids for the thing, so a dashboard can read the history as one.",
      S.renames.map((u) => h("tr", {}, h("td", {}, u.from), h("td", {}, "→ " + u.to), h("td", { class: "muted" }, new Date(u.when * 1000).toLocaleDateString())))));
}

function mapView() {
  const host = h("div", { class: "card mapbox" });
  const search = h("input", { placeholder: "Find: name or area", size: 22 });
  let m = null;
  search.addEventListener("input", () => m && m.setQuery(search.value));
  const legend = h("div", { class: "legend" }, Object.entries(KIND_COLOR).map(([k, c]) => h("span", {}, h("i", { class: "dot " + k }), k)),
    h("span", { class: "muted" }, "· dashed: logical (runs on, tailnet), radio · red ring: offline"));
  const svc = h("input", { type: "checkbox", checked: MAP.services ? true : null });
  svc.addEventListener("change", () => { MAP.services = svc.checked; m = drawMap(host, {}); });
  setTimeout(() => { m = drawMap(host, {}); }, 0);   // after it's in the page, so it knows its width
  return h("div", {},
    h("div", { class: "form maptools" }, search, houseSelect(), h("label", { class: "check" }, svc, "HA services"), h("button", { class: "b", onclick: () => m && m.relayout() }, "Re-layout"),
      h("span", { class: "muted" }, "Click a thing to open it · drag to move · scroll to zoom")),
    host, legend);
}

function modelView() {
  const pre = h("pre", {}, "Loading…");
  fetch("/api/model.yaml").then((r) => r.text()).then((t) => { pre.textContent = t; });
  return h("div", {}, h("p", { class: "muted" }, "The model as saved on CT 111. The runner copies it into the homelab repo (entities/model.yaml) every hour."), pre);
}

function render() {
  if (!S) return;
  statusBar();
  tabs();
  const v = { map: mapView, suggestions: suggestionsView, things: thingsView, issues: issuesView, model: modelView }[tab]();
  $("main").replaceChildren(v);
}

load();
// refresh every minute, but not while a thing is open on the Things tab (it would throw away what you're doing there)
setInterval(() => { if (!document.hidden && !(tab === "things" && picked) && !document.activeElement.matches("input, textarea, select")) load(); }, 60000);
