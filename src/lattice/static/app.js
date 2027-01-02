// Lattice UI: browse a namespace's entities, review suggestions, see the graph. Built with DOM calls (no HTML
// strings): names and attributes come from clients and could hold anything.
"use strict";

const $ = (id) => document.getElementById(id);
const st = { cfg: null, nss: [], ns: "", info: null, onto: {}, route: "entities", kind: null, q: "", offset: 0 };
const ONTO = () => st.onto || {};
const PAGE = 100;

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

// ---------------------------------------------------------------- API
function headers(write) {
  const hd = write ? { "Content-Type": "application/json" } : {};
  const tok = localStorage.getItem("lattice-token");
  if (tok) hd.Authorization = "Bearer " + tok;
  return hd;
}

async function api(path, opts) {
  opts = opts || {};
  const write = opts.method && opts.method !== "GET";
  let r = await fetch(path, { method: opts.method || "GET", headers: headers(write), body: opts.body ? JSON.stringify(opts.body) : undefined });
  // Where people sign in at the gateway, its answer says where. Else this page asks for a token.
  const signIn = r.status === 401 && r.headers.get("X-Sign-In");
  if (signIn) {
    location.assign(signIn + "?next=" + encodeURIComponent(location.pathname + location.search + location.hash));
    throw new Error("Signing in…");
  }
  if (r.status === 401) {
    const tok = prompt("This Lattice needs its API token for that. Token:");
    if (!tok) throw new Error("No token");
    localStorage.setItem("lattice-token", tok);
    r = await fetch(path, { method: opts.method || "GET", headers: headers(write), body: opts.body ? JSON.stringify(opts.body) : undefined });
  }
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || `${r.status}`);
  return j;
}
const nsp = (p) => `/api/ns/${encodeURIComponent(st.ns)}${p}`;

async function act(path, body, method, ok) {
  try {
    const j = await api(nsp(path), { method: method || "POST", body });
    if (ok) toast(ok);
    await refreshInfo();
    return j;
  } catch (e) { toast(e.message, true); return null; }
}

// ---------------------------------------------------------------- frame
function go(route) { location.hash = route; }

function parseHash() {
  const raw = decodeURIComponent(location.hash.slice(1));
  st.route = raw || "entities";
}

function places() {
  const nav = $("places");
  nav.replaceChildren(h("a", { href: "/web", class: "on", "aria-current": "page" }, st.cfg.title || "Lattice"),
    ...(st.cfg.nav || []).map((n) => h("a", { href: n.url }, n.label)));
  const who = $("who");
  if (!st.cfg.auth) { who.hidden = true; return; }
  who.hidden = false;
  const token = h("button", { class: "b", onclick: st.you ? () => { localStorage.removeItem("lattice-token"); location.reload(); } : askToken },
    st.you ? "Forget token" : "Use a token");
  who.replaceChildren(...(st.you ? [h("span", { class: "muted" }, st.you.name)] : []), ...(st.you && st.you.signed_in ? [] : [token]));
}

function askToken() {
  const tok = prompt("API token for this Lattice (kept in this browser only):");
  if (!tok) return;
  localStorage.setItem("lattice-token", tok.trim());
  location.reload();
}

function nsPicker() {
  const sel = $("ns");
  sel.replaceChildren(...st.nss.map((n) => h("option", { value: n.name, selected: n.name === st.ns }, `${n.label} (${n.entities})`)));
  sel.onchange = async () => { st.ns = sel.value; localStorage.setItem("lattice-ns", st.ns); st.kind = null; st.q = ""; st.offset = 0; await refreshInfo(); go("entities"); render(); };
  sel.parentElement.hidden = st.nss.length < 1;
}

async function refreshInfo() {
  if (!st.ns) return;
  st.info = await api(nsp(""));
  st.onto = st.info.ontology || {};
  status();
  tabs();
}

function status() {
  const i = st.info;
  if (!i) { $("status").replaceChildren(); return; }
  const pill = (cls, text) => h("span", { class: "pill " + cls }, text);
  $("status").replaceChildren(
    pill("ok", `${i.entities} entities`), pill("off", `${i.records} records`), pill("off", `${i.relations} relations`),
    ...i.sources.map((s) => pill("off", `${s.source}: ${s.records}`)),
    ...(i.issues ? [pill("bad", `${i.issues} issues`)] : []));
}

const TABS = [["entities", "Entities"], ["graph", "Graph"], ["suggestions", "Suggestions"], ["issues", "Issues"],
  ["ontology", "Ontology"], ["events", "History"]];

function tabs() {
  const cur = st.route.split("/")[0] === "e" ? "entities" : st.route.split("/")[0];
  const n = { suggestions: st.info && st.info.suggestions, issues: st.info && st.info.issues };
  $("tabs").replaceChildren(...TABS.map(([k, label]) => h("button", { class: cur === k ? "on" : "", onclick: () => go(k) },
    label, n[k] ? h("span", { class: "n" }, n[k]) : null)));
}

async function render() {
  parseHash();
  tabs();
  const main = $("main");
  if (!st.ns && st.cfg.protect_reads && !st.you) {
    main.replaceChildren(h("div", { class: "card empty" }, h("p", {}, "This Lattice needs a token to read."),
      h("button", { class: "b primary", onclick: askToken }, "Use a token")));
    return;
  }
  if (!st.ns) {
    main.replaceChildren(h("div", { class: "card empty" }, h("p", {}, "No namespaces yet."),
      h("p", {}, "A client creates one when it first writes: ", h("code", {}, "POST /api/ns/<name>/records"), ". See the docs for the API.")));
    return;
  }
  const [head, ...rest] = st.route.split("/");
  try {
    if (head === "e" && rest.length) await entityPage(main, rest.join("/"));
    else if (head === "graph") await graphPage(main);
    else if (head === "suggestions") await suggestionsPage(main);
    else if (head === "issues") await issuesPage(main);
    else if (head === "ontology") await ontologyPage(main);
    else if (head === "events") await eventsPage(main);
    else await entitiesPage(main);
  } catch (e) {
    main.replaceChildren(h("div", { class: "card empty" }, e.message));
  }
}

// ---------------------------------------------------------------- pieces
function kindLabel(kind) {
  const k = (ONTO().kinds || {})[kind];
  return (k && k.label) || kind || "no kind";
}

function kindChip(kind) {
  return h("span", { class: "chip" }, h("span", { class: "kdot", style: `background:${kindColor(kind)}` }), kindLabel(kind));
}

function entLink(id, name) {
  return h("a", { href: "#e/" + id }, name || id);
}

function fmt(v) {
  if (v === null || v === undefined) return "";
  return typeof v === "object" ? JSON.stringify(v) : String(v);
}

function when(t) {
  return t ? new Date(t * 1000).toLocaleString() : "";
}

// ---------------------------------------------------------------- entities
async function entitiesPage(main) {
  const params = new URLSearchParams({ limit: PAGE, offset: st.offset });
  if (st.kind !== null) params.set("kind", st.kind);
  if (st.q) params.set("q", st.q);
  const [res, report] = await Promise.all([api(nsp("/entities?" + params)), api(nsp("/ontology/report"))]);
  const kinds = Object.entries(report.kinds);
  const search = h("input", { type: "search", placeholder: "Search names, keys, identifiers, attributes", value: st.q });
  let timer = null;
  search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => { st.q = search.value; st.offset = 0; render(); }, 250); });
  const chips = h("div", { class: "chips" },
    h("button", { class: "chip" + (st.kind === null ? " on" : ""), onclick: () => { st.kind = null; st.offset = 0; render(); } }, "All"),
    ...kinds.map(([k, v]) => h("button", { class: "chip" + (st.kind === k ? " on" : ""), onclick: () => { st.kind = k; st.offset = 0; render(); } },
      h("span", { class: "kdot", style: `background:${kindColor(k)}` }), `${kindLabel(k)} ${v.entities}`)));
  const rows = res.entities.map((e) => h("tr", { class: "click", onclick: () => go("e/" + e.id) },
    h("td", {}, entLink(e.id, e.name || "(no name)"), e.conflicts.length ? h("span", { class: "conflict", title: "Sources disagree on: " + e.conflicts.join(", ") }, " ●") : null),
    h("td", {}, kindLabel(e.kind)), h("td", {}, e.sources.join(", ")), h("td", {}, e.records), h("td", { class: "id" }, e.id)));
  const pager = h("div", { class: "pager" },
    `${res.total ? st.offset + 1 : 0}–${Math.min(st.offset + PAGE, res.total)} of ${res.total}`,
    h("button", { class: "b", disabled: st.offset === 0, onclick: () => { st.offset = Math.max(0, st.offset - PAGE); render(); } }, "Previous"),
    h("button", { class: "b", disabled: st.offset + PAGE >= res.total, onclick: () => { st.offset += PAGE; render(); } }, "Next"));
  main.replaceChildren(
    h("div", { class: "toolbar" }, search), chips,
    h("div", { class: "card", style: "margin-top:12px;padding:6px 8px" },
      res.entities.length ? h("table", {}, h("thead", {}, h("tr", {}, ...["Name", "Kind", "Sources", "Records", "Id"].map((x) => h("th", {}, x)))), h("tbody", {}, rows))
        : h("p", { class: "empty" }, st.q || st.kind !== null ? "Nothing matches." : "No entities yet: no client has written records here.")),
    pager);
  if (st.q) { search.focus(); search.setSelectionRange(st.q.length, st.q.length); }
}

async function entityPage(main, id) {
  const e = await api(nsp("/entities/" + encodeURIComponent(id)));
  if (e.id !== id) history.replaceState(null, "", "#e/" + e.id);
  const link = (st.cfg.entity_links || {})[st.ns];
  const out = link ? h("a", { href: link.url.replace("{id}", encodeURIComponent(e.id)).replace("{name}", encodeURIComponent(e.name)).replace("{kind}", encodeURIComponent(e.kind)) }, link.label || "Open") : null;

  const nameIn = h("input", { value: e.name, "aria-label": "Name", size: 30 });
  const rename = h("form", { class: "form", onsubmit: async (ev) => { ev.preventDefault();
    const v = nameIn.value.trim();
    if (await act(`/entities/${e.id}/overrides`, { fields: { name: v || null } }, "PUT", v ? "Renamed" : "Name back to the sources'")) render(); } },
  nameIn, h("button", { class: "b", type: "submit" }, "Set name"),
  e.overrides.name ? h("span", { class: "muted" }, "Set here; clear it to use the sources' name again.") : null);

  // attributes, with each source's value where they disagree
  const attrs = Object.entries(e.attributes);
  const conflicts = e.conflicts || {};
  const attrRows = attrs.map(([k, v]) => h("tr", {}, h("td", {}, k), h("td", {}, fmt(v),
    e.overrides[k] ? h("span", { class: "srcvals" }, " (set here)") : null,
    conflicts[k] ? h("div", { class: "srcvals" }, conflicts[k].map((c) => `${c.source}: ${fmt(c.value)}`).join(" · ")) : null)));

  const members = e.members.map((r) => h("details", { class: "dev" },
    h("summary", {}, r.name || r.key, " ", h("span", { class: "src" }, `${r.source} · ${r.key}${r.kind ? " · " + r.kind : ""}`)),
    h("dl", { class: "kv" },
      h("dt", {}, "Reference"), h("dd", {}, h("code", {}, r.ref)),
      h("dt", {}, "Identifiers"), h("dd", {}, r.identifiers.map(([s, v]) => h("code", { style: "margin-right:4px" }, `${s}=${v}`))),
      h("dt", {}, "Observed"), h("dd", {}, r.observed_at || ""),
      ...Object.entries(r.attributes).flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, fmt(v))])),
    e.members.length > 1 ? h("div", { class: "form" }, h("button", { class: "b danger", onclick: async () => {
      const res = await act(`/entities/${e.id}/split`, { record: r.ref, why: "split in the UI" }, "POST");
      if (!res) return;
      toast(res.rest.length > 1 ? `Split off. Only it held the rest together: they are now ${res.rest.length} things` : "Split off");
      render();
    } }, "Not this thing: split it off")) : null));

  const rels = e.relations.map((r) => {
    const outward = r.from_entity === e.id;
    const other = outward ? r.to_entity : r.from_entity;
    const otherName = outward ? r.to_name : r.from_name;
    const rt = (ONTO().relations || {})[r.type];
    return h("tr", {}, h("td", {}, outward ? "→" : "←"), h("td", {}, (rt && rt.label) || r.type),
      h("td", {}, other ? entLink(other, otherName) : h("span", { class: "muted" }, `${outward ? r.to : r.from} (not found)`)),
      h("td", { class: "muted" }, [r.source, r.valid_from || r.valid_to ? `${r.valid_from || "…"} to ${r.valid_to || "now"}` : "",
        r.confidence !== null && r.confidence !== undefined ? `confidence ${r.confidence}` : ""].filter(Boolean).join(" · ")));
  });

  const mini = h("div", { class: "mini" });
  main.replaceChildren(
    h("p", {}, h("button", { class: "link", onclick: () => history.length > 1 ? history.back() : go("entities") }, "← Back")),
    h("div", { class: "card" },
      h("div", { class: "ehead" }, h("h2", {}, e.name || "(no name)"), kindChip(e.kind), h("span", { class: "id" }, e.id), out),
      e.requested ? h("p", { class: "muted" }, `${e.requested} was merged into this entity.`) : null,
      e.interfaces.length ? h("p", { class: "muted" }, "Has ", e.interfaces.join(", ")) : null,
      e.former_ids.length ? h("p", { class: "muted" }, "Earlier ids: ", e.former_ids.join(", ")) : null,
      rename),
    h("div", { class: "cols" },
      h("div", { class: "card" }, h("h3", {}, "Attributes"),
        attrRows.length ? h("table", { class: "ents" }, h("tbody", {}, attrRows)) : h("p", { class: "muted" }, "None.")),
      h("div", { class: "card" }, h("h3", {}, `Relations (${e.relations_total})`),
        rels.length ? h("table", { class: "ents" }, h("tbody", {}, rels)) : h("p", { class: "muted" }, "None."), mini)),
    h("div", { class: "card" }, h("h3", {}, `Records (${e.members.length})`), members));
  if (e.relations.length) {
    const n = await api(nsp(`/entities/${e.id}/neighbors?depth=1`));
    drawMap(mini, { focus: e.id, height: 280, nodes: n.entities, edges: n.relations.map((r) => ({ s: r.from_entity, t: r.to_entity, type: r.type })) });
  } else mini.remove();
}

// ---------------------------------------------------------------- graph
async function graphPage(main) {
  const params = new URLSearchParams();
  if (st.kind !== null) params.set("kind", st.kind);
  const g = await api(nsp("/graph?" + params));
  const host = h("div", { class: "card mapbox" });
  const find = h("input", { type: "search", placeholder: "Find in the graph" });
  const kinds = [...new Set(g.entities.map((e) => e.kind))].sort();
  main.replaceChildren(
    h("div", { class: "toolbar" }, find, h("button", { class: "b", onclick: () => m.relayout() }, "Lay out again"),
      h("span", { class: "muted" }, `${g.entities.length} entities, ${g.relations.length} relations`)),
    host,
    h("div", { class: "legend" }, ...kinds.map((k) => h("span", {}, h("span", { class: "kdot", style: `background:${kindColor(k)}` }), kindLabel(k)))));
  const m = drawMap(host, { ns: st.ns, nodes: g.entities, edges: g.relations.map((r) => ({ s: r.from_entity, t: r.to_entity, type: r.type })) });
  find.addEventListener("input", () => m.setQuery(find.value));
}

// ---------------------------------------------------------------- review
async function suggestionsPage(main) {
  const { suggestions } = await api(nsp("/suggestions?limit=200"));
  const decide = (s, same) => async () => {
    if (await act("/decisions", { a: s.a, b: s.b, same, why: "suggestion" }, "POST", same ? "Joined" : "Kept apart")) render();
  };
  main.replaceChildren(
    h("p", { class: "muted" }, "Pairs that may be one thing: they share an identifier the ontology marks ", h("code", {}, "suggest"),
      ", or have close ", h("code", {}, "similar"), " ones. A decision is kept on the records, so it holds after either side changes."),
    ...(suggestions.length ? suggestions.map((s) => h("div", { class: "card sugg" },
      h("div", { class: "pair" }, entLink(s.a, s.a_name), h("span", { class: "kind" }, kindLabel(s.a_kind)), h("span", { class: "x" }, "and"),
        entLink(s.b, s.b_name), h("span", { class: "kind" }, kindLabel(s.b_kind)), h("span", { class: "score" }, Math.round(s.score * 100) + "%")),
      h("div", { class: "reasons" }, s.reasons.map((r) => r.match === "same" ? `same ${r.identifier}: ${r.value}` : `close ${r.identifier}: ${r.value.join(" / ")} (${r.ratio})`).join(" · ")),
      s.evidence ? h("div", { class: "reasons", title: "Match weights from the probabilistic model: positive is evidence for, negative against" },
        s.evidence.map((e) => `${e.identifier} ${e.level} ${e.weight > 0 ? "+" : ""}${e.weight.toFixed(1)}`).join(" · ")) : null,
      h("div", { class: "actions" }, h("button", { class: "b primary", onclick: decide(s, true) }, "Same thing"),
        h("button", { class: "b", onclick: decide(s, false) }, "Different"))))
      : [h("div", { class: "card empty" }, "No suggestions.")]),
    await decisionsCard());
}

// a split is stored as one decision for each record it is about: one row, which one Undo takes back
function splitRows(ds) {
  const splits = {};
  return ds.filter((d) => {
    if (d.split == null) return true;
    if (splits[d.split]) { splits[d.split].more += 1; return false; }
    splits[d.split] = Object.assign(d, { id: d.split, more: 0 });
    return true;
  });
}

async function decisionsCard() {
  const decisions = splitRows((await api(nsp("/decisions"))).decisions);
  if (!decisions.length) return h("span");
  return h("div", { class: "card" }, h("h3", {}, `Decisions (${decisions.length})`),
    h("table", { class: "ents" }, h("tbody", {}, decisions.slice().reverse().map((d) => h("tr", {},
      h("td", {}, d.split != null ? "Split off" : d.same ? "Same" : "Different"), h("td", {}, h("code", {}, d.a), " ", d.a_entity ? entLink(d.a_entity, "open") : ""),
      h("td", {}, h("code", {}, d.b), " ", d.b_entity ? entLink(d.b_entity, "open") : "", d.more ? ` and ${d.more} more` : ""),
      h("td", { class: "muted" }, [d.by, d.why, when(d.at)].filter(Boolean).join(" · ")),
      h("td", {}, h("button", { class: "link", onclick: async () => { if (await act(`/decisions/${d.id}`, null, "DELETE", "Decision undone")) render(); } }, "Undo")))))));
}

async function issuesPage(main) {
  const { issues } = await api(nsp("/issues"));
  const row = (i) => i.type === "refused"
    ? h("tr", {}, h("td", {}, "Not joined"), h("td", {}, h("code", {}, i.a), " and ", h("code", {}, i.b), ` share ${i.identifier[0]} ${i.identifier[1]}`), h("td", { class: "muted" }, i.why))
    : h("tr", {}, h("td", {}, "Relation end not found"), h("td", {}, h("code", {}, i.ref)), h("td", { class: "muted" }, `${i.rel_type} (relation ${i.relation})`));
  main.replaceChildren(issues.length
    ? h("div", { class: "card" }, h("table", { class: "ents" }, h("tbody", {}, issues.map(row))))
    : h("div", { class: "card empty" }, "No issues."));
}

// ---------------------------------------------------------------- ontology and history
async function ontologyPage(main) {
  const rep = await api(nsp("/ontology/report"));
  const table = (title, obj, cols) => h("div", { class: "card" }, h("h3", {}, title),
    Object.keys(obj).length ? h("table", { class: "ents" }, h("thead", {}, h("tr", {}, ...cols.map((c) => h("th", {}, c[0])))),
      h("tbody", {}, Object.entries(obj).map(([k, v]) => h("tr", {}, h("td", {}, k), ...cols.slice(1).map((c) => h("td", {}, c[1](v))))))) : h("p", { class: "muted" }, "None in use."));
  const yes = (v) => v.declared ? "declared" : h("span", { class: "conflict" }, "not declared");
  const text = await fetch(nsp("/ontology?format=yaml"), { headers: headers(false) }).then((r) => r.text());
  const ed = h("textarea", { rows: 16, spellcheck: "false" }, text);
  main.replaceChildren(
    h("p", { class: "muted" }, "Lattice has no ontology of its own. This namespace's clients declare their kinds, relation types and identifiers; anything in use but not declared is listed here."),
    h("div", { class: "cols" },
      table("Kinds", rep.kinds, [["Kind"], ["Entities", (v) => v.entities], ["", yes]]),
      table("Relation types", rep.relations, [["Type"], ["Relations", (v) => v.relations], ["", yes]])),
    table("Identifier schemes", rep.identifiers, [["Scheme"], ["Records", (v) => v.records], ["Match", (v) => v.match], ["", yes]]),
    h("div", { class: "card" }, h("h3", {}, "Ontology (YAML)"), ed,
      h("div", { class: "form" },
      h("button", { class: "b primary", onclick: async () => {
        const tok = localStorage.getItem("lattice-token");
        const r = await fetch(nsp("/ontology"), { method: "PUT", headers: { "Content-Type": "application/yaml", ...(tok ? { Authorization: "Bearer " + tok } : {}) }, body: ed.value });
        const j = await r.json().catch(() => ({}));
        if (!r.ok) { toast(j.error || "That didn't work", true); return; }
        toast("Ontology saved; the namespace was resolved again");
        await refreshInfo(); render();
      } }, "Save and resolve again"))));
}

async function eventsPage(main) {
  const { events } = await api(nsp("/events?limit=1000"));
  const what = (e) => e.type === "mint" ? (e.returned ? "is back" : "new entity") : e.type === "merge" ? h("span", {}, "merged into ", entLink(e.into, e.into))
    : e.type === "split" ? `split off from ${(e.from || []).join(", ")}` : "retired: its records are gone";
  main.replaceChildren(events.length
    ? h("div", { class: "card" }, h("table", { class: "ents" }, h("tbody", {}, events.slice().reverse().slice(0, 500).map((e) => h("tr", {},
      h("td", { class: "muted" }, when(e.at)), h("td", {}, e.type === "retire" ? h("span", { class: "id" }, e.id) : entLink(e.id, e.id)), h("td", {}, what(e)))))))
    : h("div", { class: "card empty" }, "No history yet."));
}

// ---------------------------------------------------------------- start
async function start() {
  const root = await api("/api/");
  st.cfg = root.config;
  st.you = root.you && root.you.name ? root.you : null;
  st.nss = root.namespaces;
  if (localStorage.getItem("lattice-token") && st.cfg.auth && !st.you) toast("The saved token isn't valid here: use another", true);
  const saved = localStorage.getItem("lattice-ns");
  const names = st.nss.map((n) => n.name);
  st.ns = names.includes(saved) ? saved : names.includes(st.cfg.default_namespace) ? st.cfg.default_namespace : names[0] || "";
  places();
  nsPicker();
  await refreshInfo();
  render();
}

window.addEventListener("hashchange", render);
start().catch((e) => { $("main").replaceChildren(h("div", { class: "card empty" }, "Couldn't reach the API: " + e.message)); });

// Only a Lattice that serves the terminal console answers here with anything else than 404
fetch("/terminal/session").then((r) => { $("terminal").hidden = r.status === 404; }).catch(() => {});
