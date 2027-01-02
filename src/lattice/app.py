"""Lattice's HTTP API and page.

Clients (a sync job for a CRM, an asset register's rebuild, a script) push records and relations into a namespace; Lattice
resolves the records into entities and serves the graph back. See docs/reference/api.md for every route.
"""
from __future__ import annotations

import html
import json
import logging
import os
import sys
import time

import uvicorn
import yaml
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import (
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
)
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import __version__, cards, config, formats
from .console import print_banner
from .geometry import site_map as read_map
from .id_token import ProviderDown, SignInError
from .signin import People
from .store import QUEUE_MAX, Invalid, NotFound, Store

log = logging.getLogger("lattice")
HERE = os.path.dirname(os.path.abspath(__file__))
WRITE = {"POST", "PUT", "PATCH", "DELETE"}


def _int(request, name, default, lo=0, hi=10 ** 6):
    try:
        return max(lo, min(hi, int(request.query_params.get(name, default))))
    except ValueError:
        raise Invalid(f"{name}: a whole number")


def _flag(request, name, default=True):
    v = request.query_params.get(name)
    return default if v is None else v.lower() not in ("0", "false", "no", "off")


class Forbidden(Exception):
    """somebody let in asked for what they may not do"""


def said_by(request, given) -> str:
    """the name to record; somebody who signed in can't act as anyone else"""
    given = str(given or "")
    person = request.state.who.person
    if person and given.strip() not in ("", person):
        raise Forbidden(f"you signed in as {person}, so you can't act as {given}")
    return person or given


def _body(request) -> dict:
    """the request's body as a mapping (read before the handler ran: see create_app's handler)"""
    raw = request.state.raw
    if not raw:
        return {}
    ctype = request.headers.get("content-type", "")
    try:
        doc = yaml.safe_load(raw) if "yaml" in ctype else json.loads(raw)
    except (ValueError, yaml.YAMLError) as e:
        raise Invalid(f"the body isn't valid {'YAML' if 'yaml' in ctype else 'JSON'}: {e}")
    return doc if doc is not None else {}


def _serve_console(app: Starlette, cfg: config.Config) -> bool:
    """Serve the terminal console at /, reading this service over its own API. False when it is off."""
    if not cfg.console.on:
        return False
    from .terminal import mount
    from .tui import MOVED, TABS
    host = {"0.0.0.0": "127.0.0.1", "::": "::1"}.get(cfg.host, cfg.host)
    url = f"http://{f'[{host}]' if ':' in host else host}:{cfg.port}"
    mount(app, piece="lattice", command=[sys.executable, "-m", "lattice", "--url", url, "--by", "console"],
          env={"LATTICE_TOKEN": cfg.token} if cfg.token else {}, token=cfg.token or None, sign_in=cfg.console.sign_in,
          tabs=[*TABS, *MOVED], limit=cfg.console.limit)
    return True


def create_app(cfg: config.Config | None = None, store: Store | None = None, ask_provider=None) -> Starlette:
    """``ask_provider`` reads an address of the sign-in provider; tests give their own"""
    cfg = cfg or config.load()
    people = People(cfg.sign_in, ask_provider) if cfg.sign_in else None
    strangers: dict = {}                          # who read without a token, and when that was last said
    S = store or Store(cfg.db_path)
    for ns, spec in cfg.namespaces.items():       # ontologies kept in Git, applied at start
        S.ensure_ns(ns)
        path = spec.get("ontology_file")
        if path:
            with open(path) as f:
                doc = yaml.safe_load(f) or {}
            if json.dumps(doc, default=str) != json.dumps(S.ontology(ns).doc, default=str):     # another order is a change too
                S.set_ontology(ns, doc)
                log.info("namespace %s: ontology from %s", ns, path)

    def handler(fn):
        def call(request, ns):
            with S.lock:                    # one at a time: the store's connection and caches are shared
                return fn(request, ns)

        async def run(request: Request):
            try:
                request.state.raw = await request.body()
                # the store's work runs in a worker thread, so a long write never stops the event loop: the page,
                # /healthz and new connections are served while it runs
                out = await run_in_threadpool(call, request, request.path_params.get("ns"))
            except NotFound as e:
                return JSONResponse({"error": str(e)}, status_code=404)
            except Forbidden as e:
                return JSONResponse({"error": str(e)}, status_code=403)
            except (Invalid, ValueError) as e:
                return JSONResponse({"error": str(e)}, status_code=400)
            return out if isinstance(out, Response) else JSONResponse(out)
        return run

    def known(ns):
        S.ensure_ns(ns, create=False)
        return ns

    # ------------------------------------------------------------------ service
    async def healthz(request):
        await run_in_threadpool(S.ping)
        return PlainTextResponse("ok")

    def api_root(request, _):
        who = request.state.who
        nss = [n for n in S.namespaces() if cfg.can(who, n["name"], "read")]
        return {"name": "lattice", "version": __version__, "config": cfg.public(), "namespaces": nss,
                "you": {"name": who.name, "admin": who.admin} | ({"signed_in": True} if who.person else {}) if cfg.auth_on else None}

    def things_cards(request, _):
        ref = request.query_params.get("entity")
        if not ref:
            raise Invalid("entity: the id of a thing")
        mine = [n["name"] for n in S.namespaces() if cfg.can(request.state.who, n["name"], "read")]
        if not mine and cfg.auth_on and not request.state.who.known:
            return JSONResponse({"error": "this needs an API token (Authorization: Bearer ...)"}, status_code=401)
        ns = next((n for n in mine if S.follow(n, ref)), None)
        return {"cards": cards.about(S, ns, ref) if ns else []}

    def namespace(request, ns):
        if request.method == "PUT":
            S.ensure_ns(ns)
            doc = _body(request)
            if "ontology" in doc:
                S.set_ontology(ns, doc["ontology"])
        known(ns)
        return {"name": ns, "ontology": S.ontology(ns).doc, "sources": S.sources(ns),
                "entities": S.entities(ns, limit=0)["total"], "records": S.records(ns, limit=0)["total"],
                "relations": S.relations(ns, limit=0)["total"], "suggestions": S.queue(ns, limit=0)["open"],
                "issues": len(S.issues(ns))}

    def ontology(request, ns):
        if request.method == "PUT":
            return S.set_ontology(ns, _body(request))
        known(ns)
        if request.query_params.get("format") == "yaml":
            return PlainTextResponse(yaml.safe_dump(S.ontology(ns).doc, sort_keys=False, allow_unicode=True), media_type="application/yaml")
        return S.ontology(ns).doc

    def ontology_report(request, ns):
        return S.ontology_report(known(ns))

    def interfaces(request, ns):
        return {"interfaces": S.interfaces(known(ns), limit=_int(request, "limit", 500, hi=100000))}

    # ------------------------------------------------------------------ records
    def records(request, ns):
        if request.method == "POST":
            b = _body(request)
            recs = b if isinstance(b, list) else b.get("records")
            if not isinstance(recs, list):
                raise Invalid("records: a list")
            src = None if isinstance(b, list) else b.get("source")
            rep = False if isinstance(b, list) else bool(b.get("replace"))
            return S.put_records(ns, recs, source=src, replace=rep, resolve=_flag(request, "resolve"))
        known(ns)
        return S.records(ns, source=request.query_params.get("source"), limit=_int(request, "limit", 500), offset=_int(request, "offset", 0))

    def record(request, ns):
        src, key = request.path_params["source"], request.path_params["key"]
        if request.method == "DELETE":
            return S.delete_record(known(ns), src, key, resolve=_flag(request, "resolve"))
        return S.get_record(known(ns), src, key)

    def sources(request, ns):
        return S.sources(known(ns))

    def resolve(request, ns):
        b = _body(request)
        note = b.get("cause") if isinstance(b, dict) else None
        return S.resolve(known(ns), cause={"what": "resolve", **({"note": str(note)} if note else {})}, full=True)

    def sync(request, ns):
        b = _body(request)
        if not isinstance(b, dict):
            raise Invalid("a mapping: {sources: [{source, records, relations}], dry_run, force, min_ratio}")
        ratio = b.get("min_ratio", 0.5)
        if not isinstance(ratio, (int, float)) or not 0 <= ratio <= 1:
            raise Invalid("min_ratio: a number from 0 to 1")
        return S.sync(ns, b.get("sources"), dry_run=bool(b.get("dry_run")), force=bool(b.get("force")), min_ratio=ratio)

    def lookup(request, ns):
        known(ns)
        if request.method == "POST":
            refs = (_body(request)).get("refs")
            if not isinstance(refs, list):
                raise Invalid("refs: a list of references")
            out = {}
            for r in refs:
                try:
                    hits = S.lookup(ns, r)
                except Invalid:
                    hits = []
                out[r if isinstance(r, str) else json.dumps(r, sort_keys=True)] = hits[0] if len(hits) == 1 else (hits or None)
            return {"entities": out}
        ref = request.query_params.get("ref")
        if not ref and request.query_params.get("scheme"):
            ref = f"{request.query_params['scheme']}={request.query_params.get('value', '')}"
        if not ref:
            raise Invalid("ref (or scheme and value) is needed")
        return {"ref": ref, "entities": S.lookup(ns, ref)}

    def match(request, ns):
        p = request.query_params
        if not p.get("text"):
            raise Invalid("text: the words to look for")
        found = S.match(known(ns), p["text"], scheme=p.get("scheme"), prefix=p.get("prefix", ""), classes=p.getlist("class"),
                        limit=_int(request, "limit", 5, hi=50))
        return {"text": p["text"], "things": found}

    # ------------------------------------------------------------------ entities
    def entities(request, ns):
        p = request.query_params
        return S.entities(known(ns), kind=p.get("kind"), cls=p.get("class"), interface=p.get("interface"), q=p.get("q"), source=p.get("source"),
                          limit=_int(request, "limit", 100, hi=100000), offset=_int(request, "offset", 0))

    def entity(request, ns):
        return S.entity(known(ns), request.path_params["id"], relations_limit=_int(request, "relations_limit", 100))

    def overrides(request, ns):
        b = _body(request)
        return S.set_overrides(known(ns), request.path_params["id"], b.get("fields", b), by=said_by(request, b.get("by")))

    def edits(request, ns):
        if request.method == "POST":
            b = _body(request)
            if not isinstance(b, dict):
                raise Invalid("a mapping: {changes: [...], by, why, dry_run}")
            return S.edits.make(known(ns), b.get("changes"), by=said_by(request, b.get("by")), why=str(b.get("why") or ""),
                                dry_run=bool(b.get("dry_run")))
        return S.edits.listed(known(ns), limit=_int(request, "limit", 100, hi=1000), offset=_int(request, "offset", 0))

    def edit(request, ns):
        return S.edits.undo(known(ns), int(request.path_params["id"]), by=said_by(request, request.query_params.get("by")))

    def retired(request, ns):
        return {"retired": S.edits.retired(known(ns))}

    def fields(request, ns):
        p = request.query_params
        return {"fields": S.edits.fields(known(ns), kind=p.get("kind"), rtype=p.get("relation"))}

    def neighbors(request, ns):
        p = request.query_params
        return S.neighbors(known(ns), request.path_params["id"], depth=_int(request, "depth", 1, 1, 6), rtype=p.get("type"),
                           direction=p.get("direction", "both"), at=p.get("at"))

    def impact(request, ns):
        p = request.query_params
        return S.impact(known(ns), request.path_params["id"], direction=p.get("direction", "downstream"),
                        depth=_int(request, "depth", 6, 1, 12), at=p.get("at"))

    # ------------------------------------------------------------------ hierarchies
    def hierarchies(request, ns):
        return {"hierarchies": S.hierarchies(known(ns))}

    def hierarchy_check(request, ns):
        return S.hierarchy_check(known(ns), request.path_params["name"], limit=_int(request, "limit", 500, hi=2000))

    def _hier(request):
        p = request.query_params
        name = request.path_params.get("name") or p.get("hierarchy")
        return {"hierarchy": None if name in (None, "", "-") else name, "types": p.get("type"), "at": p.get("at")}

    def tree(request, ns):
        p = request.query_params
        return S.tree(known(ns), request.path_params.get("id") or p.get("root"), depth=_int(request, "depth", 2, 0, 12),
                      limit=_int(request, "limit", 25, 1, 1000),
                      nodes=_int(request, "nodes", 100000, 1, 100000) if "nodes" in p else None, **_hier(request))

    def path(request, ns):
        ref = request.path_params.get("id") or request.query_params.get("ref")
        if not ref:
            raise Invalid("ref: the thing to find the place of")
        return S.path(known(ns), ref, **_hier(request))

    def site_map(request, ns):
        of = [i for x in request.query_params.getlist("of") for i in x.split(",") if i]
        if len(of) > 1000:
            raise Invalid("of: 1,000 things at most")
        return read_map(S, known(ns), of)

    # ------------------------------------------------------------------ relations and graph
    def relations(request, ns):
        if request.method == "POST":
            b = _body(request)
            rels = b if isinstance(b, list) else b.get("relations")
            if not isinstance(rels, list):
                raise Invalid("relations: a list")
            src = None if isinstance(b, list) else b.get("source")
            return S.put_relations(ns, rels, source=src, replace=False if isinstance(b, list) else bool(b.get("replace")))
        p = request.query_params
        return S.relations(known(ns), entity=p.get("entity"), rtype=p.get("type"), at=p.get("at"),
                           limit=_int(request, "limit", 1000, hi=10 ** 6), offset=_int(request, "offset", 0))

    def relation(request, ns):
        return S.delete_relation(known(ns), int(request.path_params["id"]))

    def graph(request, ns):
        p = request.query_params
        return S.graph(known(ns), kind=p.get("kind"), rtype=p.get("type"), at=p.get("at"))

    # ------------------------------------------------------------------ review
    def suggestions(request, ns):
        return {"suggestions": S.suggestions(known(ns), limit=_int(request, "limit", 100, hi=10000))}

    def queue(request, ns):
        p = request.query_params

        def num(k):
            try:
                return float(p[k]) if p.get(k) not in (None, "") else None
            except ValueError:
                raise Invalid(f"{k}: a number")
        return S.queue(known(ns), kind=p.get("kind"), source=p.get("source"), identifier=p.get("identifier"),
                       match=p.get("match"), band=p.get("band"), min_score=num("min_score"), max_score=num("max_score"),
                       sort=p.get("sort", "score"), limit=_int(request, "limit", 50, hi=QUEUE_MAX), offset=_int(request, "offset", 0))

    def queue_changes(request, ns):
        return {"changes": S.queue_changes(known(ns), since=_int(request, "since", 0, hi=10 ** 12),
                                           limit=_int(request, "limit", 500, hi=10000))}

    def scoring(request, ns):
        return S.scoring_model(known(ns))

    def decisions(request, ns):
        if request.method == "POST":
            b = _body(request)
            if isinstance(b, dict) and "decisions" in b:
                return S.decide_many(known(ns), b["decisions"], by=said_by(request, b.get("by")), why=str(b.get("why") or ""))
            if "same" not in b or not isinstance(b["same"], bool):
                raise Invalid("same: true (one thing) or false (never one thing)")
            return S.decide(known(ns), b.get("a"), b.get("b"), b["same"], by=said_by(request, b.get("by")), why=str(b.get("why") or ""))
        return {"decisions": S.decisions(known(ns))}

    def split(request, ns):
        b = _body(request)
        return S.split(known(ns), request.path_params["id"], b.get("record"), by=said_by(request, b.get("by")), why=str(b.get("why") or ""))

    def decision(request, ns):
        return S.undecide(known(ns), int(request.path_params["id"]))

    def issues(request, ns):
        types = [t for v in request.query_params.getlist("type") for t in v.split(",") if t] or None
        return {"issues": S.issues(known(ns), decided=_flag(request, "decided", False), types=types)}

    def events(request, ns):
        p = request.query_params
        types = [t for v in p.getlist("type") for t in v.split(",")] or None
        return {"events": S.events(known(ns), since=_int(request, "since", 0), limit=_int(request, "limit", 500, hi=10000),
                                   types=types, entity=p.get("entity"))}

    def export(request, ns):
        fmt = request.query_params.get("format", "json")
        if fmt == "json":
            return S.export(ns)
        if fmt not in formats.FORMATS:
            raise Invalid(f"format: one of {', '.join(formats.FORMATS)}")
        media, ext, _ = formats.FORMATS[fmt]
        name = f"{ns}-{fmt.split('.')[0]}.{ext}"
        return Response(formats.render(fmt, S, known(ns)), media_type=media,
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    def import_(request, ns):
        return S.import_(ns, _body(request))

    # ------------------------------------------------------------------ the page
    async def index(request):
        with open(os.path.join(HERE, "static", "index.html")) as f:
            page = f.read()
        v = str(int(max(os.path.getmtime(os.path.join(HERE, "static", n)) for n in ("app.js", "app.css"))))
        page = page.replace("{{title}}", html.escape(cfg.ui.title)).replace("{{v}}", v)
        return Response(page, media_type="text/html", headers={"Cache-Control": "no-cache"})

    def stranger(request):
        """say once an hour who reads without a token, so that they can be given one before reads are protected"""
        who = (request.client.host if request.client else "?", request.headers.get("user-agent", "?")[:80])
        now = time.monotonic()
        if who in strangers and now - strangers[who] < 3600:
            return
        if len(strangers) >= 1000:
            strangers.clear()
        strangers[who] = now
        log.warning("%s (%r) reads without a token: %s. auth.protect_reads would refuse that", *who, request.url.path)

    class Guard(BaseHTTPMiddleware):
        """Who may do what. With no token configured, anyone may. Otherwise each request's bearer token is the admin
        token (every namespace) or one client's (its namespaces, read or write). A write needs write access to its
        namespace; a read needs read access when reads are protected. A write's body must be JSON or YAML either way,
        so a form on another site can't post here."""

        async def dispatch(self, request: Request, call_next):
            path = request.url.path
            header = request.headers.get("authorization", "")
            who = cfg.who(header)
            token = header[7:].strip() if header.startswith("Bearer ") else ""
            if people and token and not who.known and path.startswith("/api"):
                try:                        # it may have to ask the provider for its keys
                    who = await run_in_threadpool(people.who, token)
                except SignInError as e:
                    return JSONResponse({"error": f"this sign-in was not accepted: {e}"}, status_code=401)
                except ProviderDown as e:
                    return JSONResponse({"error": f"can't check a sign-in: {e}"}, status_code=503)
            request.state.who = who
            if path.startswith("/api/ns/"):
                ns = path[len("/api/ns/"):].split("/", 1)[0]
                need = "write" if request.method in WRITE else "read"
                if not cfg.can(who, ns, need):
                    if who.person:
                        return JSONResponse({"error": f"{who.person} may only read: a change takes a group in sign_in.roles"},
                                            status_code=403)
                    if who.known:
                        return JSONResponse({"error": f"this token can't {need} namespace {ns}"}, status_code=403)
                    return JSONResponse({"error": "this needs an API token (Authorization: Bearer ...)"}, status_code=401)
                if need == "read" and cfg.auth_on and not who.known:
                    stranger(request)
            if path.startswith("/api/") and request.method in ("POST", "PUT", "PATCH"):
                ctype = request.headers.get("content-type", "")
                if request.headers.get("content-length", "0") != "0" and "json" not in ctype and "yaml" not in ctype:
                    return JSONResponse({"error": "send JSON (Content-Type: application/json) or YAML"}, status_code=415)
            return await call_next(request)

    N = "/api/ns/{ns}"
    h = handler
    routes = [
        Route("/web", index), Route("/healthz", healthz),
        Route("/api/", h(api_root)), Route("/api", h(api_root)),
        Route("/api/cards", h(things_cards)),
        Route(N, h(namespace), methods=["GET", "PUT"]),
        Route(N + "/ontology", h(ontology), methods=["GET", "PUT"]),
        Route(N + "/ontology/report", h(ontology_report)),
        Route(N + "/interfaces", h(interfaces)),
        Route(N + "/records", h(records), methods=["GET", "POST"]),
        Route(N + "/records/{source}/{key:path}", h(record), methods=["GET", "DELETE"]),
        Route(N + "/sources", h(sources)),
        Route(N + "/resolve", h(resolve), methods=["POST"]),
        Route(N + "/sync", h(sync), methods=["POST"]),
        Route(N + "/lookup", h(lookup), methods=["GET", "POST"]),
        Route(N + "/match", h(match)),
        Route(N + "/entities", h(entities)),
        Route(N + "/entities/{id}", h(entity)),
        Route(N + "/entities/{id}/overrides", h(overrides), methods=["PUT", "PATCH"]),
        Route(N + "/entities/{id}/split", h(split), methods=["POST"]),
        Route(N + "/entities/{id}/neighbors", h(neighbors)),
        Route(N + "/entities/{id}/impact", h(impact)),
        Route(N + "/entities/{id}/tree", h(tree)),
        Route(N + "/entities/{id}/path", h(path)),
        Route(N + "/edits", h(edits), methods=["GET", "POST"]),
        Route(N + "/edits/{id:int}", h(edit), methods=["DELETE"]),
        Route(N + "/retired", h(retired)),
        Route(N + "/fields", h(fields)),
        Route(N + "/hierarchies", h(hierarchies)),
        Route(N + "/hierarchies/{name}/check", h(hierarchy_check)),
        Route(N + "/hierarchies/{name}/tree", h(tree)),
        Route(N + "/hierarchies/{name}/path", h(path)),
        Route(N + "/map", h(site_map)),
        Route(N + "/review", h(queue)),
        Route(N + "/review/changes", h(queue_changes)),
        Route(N + "/relations", h(relations), methods=["GET", "POST"]),
        Route(N + "/relations/{id:int}", h(relation), methods=["DELETE"]),
        Route(N + "/graph", h(graph)),
        Route(N + "/suggestions", h(suggestions)),
        Route(N + "/scoring", h(scoring)),
        Route(N + "/decisions", h(decisions), methods=["GET", "POST"]),
        Route(N + "/decisions/{id:int}", h(decision), methods=["DELETE"]),
        Route(N + "/issues", h(issues)),
        Route(N + "/events", h(events)),
        Route(N + "/export", h(export)),
        Route(N + "/import", h(import_), methods=["POST"]),
        Mount("/static", StaticFiles(directory=os.path.join(HERE, "static")), name="static"),
    ]
    app = Starlette(routes=routes, middleware=[Middleware(Guard)])
    app.state.store, app.state.config = S, cfg
    if not _serve_console(app, cfg):
        app.router.routes.append(Route("/", lambda request: RedirectResponse("web")))
    return app


def main(config_path: str | None = None, host: str | None = None, port: int | None = None, data_dir: str | None = None):
    """Run the service. Arguments override the config file and the environment (``lattice serve --port ...``)."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    cfg = config.load(config_path)
    cfg.host = host or cfg.host
    cfg.port = port or cfg.port
    cfg.data_dir = data_dir or cfg.data_dir
    print_banner()
    log.info("lattice %s on :%s, data in %s%s", __version__, cfg.port, cfg.data_dir,
             "" if cfg.auth_on else f" (no ${cfg.token_env}: writes are open to anyone who can reach the port)")
    for c in cfg.clients:
        log.info("client %s: %s on %s%s", c.name, c.access, ", ".join(c.namespaces), "" if c.token else f" (no ${c.token_env} yet)")
    app = create_app(cfg)
    publisher = None
    if cfg.relay.get("url"):                      # Lattice's events on Relay (Ops OS): see lattice.publish
        from .publish import Publisher, RelayConfig

        publisher = Publisher(app.state.store, RelayConfig(**cfg.relay))
        publisher.start()
        log.info("publishing events to relay at %s", cfg.relay["url"])
    try:
        uvicorn.run(app, host=cfg.host, port=cfg.port, log_level="warning")
    finally:
        if publisher:
            publisher.stop()


if __name__ == "__main__":
    main()
