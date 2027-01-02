"""Lattice's settings: where it keeps its data, who may write, and what its page links to.

Settings come from a YAML file ($LATTICE_CONFIG, default /etc/lattice/config.yaml). Secrets never go in that file:
it names the environment variables that hold the tokens, which come from an env file or the environment.

Tokens: auth.token_env names the admin token (every namespace, read and write). auth.clients gives each project its
own token, scoped to the namespaces it lists (names or patterns such as "fuzer-*") with read or write access, so one
Lattice can serve several projects without one reaching another's data. Without a config file, the environment alone: LATTICE_DATA_DIR, PORT, LATTICE_TOKEN.

Nothing here is about any domain. Namespaces and their ontologies are created by clients over the API, or listed
here with an ontology file kept in Git, which is applied at start-up.

See docs/reference/configuration.md for every key.
"""
from __future__ import annotations

import fnmatch
import os
import re
from dataclasses import dataclass, field

import yaml

DEFAULT_PATH = "/etc/lattice/config.yaml"
KEYS = {"data_dir", "host", "port", "auth", "ui", "namespaces", "relay", "console", "sign_in"}


@dataclass
class UI:
    title: str = "Lattice"
    nav: list = field(default_factory=list)       # [{label, url}] pills in the header
    default_namespace: str = ""                   # the namespace the page opens on ("" -> the first)
    entity_links: dict = field(default_factory=dict)   # {namespace: {label, url}}: "{id}", "{name}", "{kind}" filled in


@dataclass
class Console:
    """how the terminal console is served in the browser, at /"""
    on: bool = True             # off: / is the web page
    sign_in: bool = True        # ask a browser for the admin token first, when there is one
    limit: int = 8              # how many can be open at once: each is a process of its own


ACCESS = ("read", "write")


@dataclass
class Client:
    name: str
    token_env: str
    namespaces: list            # names or fnmatch patterns
    access: str = "write"       # read | write

    @property
    def token(self) -> str:
        return os.environ.get(self.token_env, "")

    def covers(self, ns: str) -> bool:
        return any(fnmatch.fnmatchcase(ns, p) for p in self.namespaces)


RIGHTS = ("edit",)


@dataclass
class SignIn:
    """the OpenID Connect provider that people sign in with; Badge's door at the gateway passes their token on"""
    issuer: str
    audience: list              # the client ids whose tokens count: the one Ops OS has there
    roles: dict = field(default_factory=dict)   # {group: [edit]}; whoever is in no such group only reads
    name_claim: str = "preferred_username"
    roles_claim: str = "groups"
    timeout: float = 5.0


@dataclass
class Who:
    """who a request is: the admin, one client, a person who signed in, or nobody (no or unknown token)"""
    admin: bool = False
    client: Client | None = None
    person: str = ""
    edits: bool = False         # the person may change something

    @property
    def known(self) -> bool:
        return bool(self.admin or self.client or self.person)

    @property
    def name(self) -> str:
        return "admin" if self.admin else self.client.name if self.client else self.person

    def can(self, ns: str, need: str) -> bool:
        if self.admin:
            return True
        if self.person:
            return need == "read" or self.edits
        if not self.client or not self.client.covers(ns):
            return False
        return need == "read" or self.client.access == "write"


@dataclass
class Config:
    data_dir: str = "/var/lib/lattice"
    host: str = "0.0.0.0"
    port: int = 8095
    token_env: str = "LATTICE_TOKEN"
    protect_reads: bool | None = None             # true: reads need a token too (default: true when clients are set)
    clients: list = field(default_factory=list)   # [Client]
    ui: UI = field(default_factory=UI)
    namespaces: dict = field(default_factory=dict)  # {name: {ontology_file}}
    relay: dict = field(default_factory=dict)       # {url, token_env, namespaces, every}: publish events on Relay
    console: Console = field(default_factory=Console)
    sign_in: SignIn | None = None                   # let people in by their own sign-in, beside the tokens

    @property
    def token(self) -> str:
        return os.environ.get(self.token_env, "")

    @property
    def auth_on(self) -> bool:
        return bool(self.token or any(c.token for c in self.clients))

    @property
    def reads_protected(self) -> bool:
        return self.protect_reads if self.protect_reads is not None else bool(self.clients or self.sign_in)

    def who(self, header: str) -> Who:
        """an Authorization header -> who sent it"""
        import secrets
        got = header[7:] if header.startswith("Bearer ") else ""
        if not got:
            return Who()
        if self.token and secrets.compare_digest(got, self.token):
            return Who(admin=True)
        for c in self.clients:
            if c.token and secrets.compare_digest(got, c.token):
                return Who(client=c)
        return Who()

    def can(self, who: Who, ns: str, need: str) -> bool:
        """may this caller do this to that namespace?"""
        if not self.auth_on:
            return True
        if need == "read" and not self.reads_protected:
            return True
        return who.can(ns, need)

    @property
    def db_path(self) -> str:
        return os.path.join(self.data_dir, "lattice.db")

    def public(self) -> dict:
        """what the page needs to know (no secrets)"""
        return {"title": self.ui.title, "nav": self.ui.nav, "default_namespace": self.ui.default_namespace,
                "entity_links": self.ui.entity_links, "auth": self.auth_on, "protect_reads": self.auth_on and self.reads_protected}


def _env(name, default=""):
    return os.environ.get(name, default)


def _console(d, errs: list) -> Console:
    """the console section, with $LATTICE_CONSOLE_SIGN_IN over its sign_in"""
    want = "console: {on: true or false, sign_in: true or false, limit: 1 or more}"
    d = {} if d is None else d
    if not isinstance(d, dict) or set(d) - {"on", "sign_in", "limit"} \
            or not all(isinstance(d.get(k, True), bool) for k in ("on", "sign_in")) \
            or type(d.get("limit", 1)) is not int or d.get("limit", 1) < 1:
        errs.append(want)
        d = {}
    con = Console(**d)
    env = _env("LATTICE_CONSOLE_SIGN_IN").strip().lower()
    if env in ("true", "false"):
        con.sign_in = env == "true"
    elif env:
        errs.append("$LATTICE_CONSOLE_SIGN_IN: true or false")
    return con


def _sign_in(d, errs: list) -> SignIn | None:
    if d is None:
        return None
    ok = (isinstance(d, dict) and not set(d) - {"issuer", "audience", "roles", "name_claim", "roles_claim", "timeout"}
          and isinstance(d.get("issuer"), str) and d["issuer"]
          and isinstance(d.get("audience"), list) and d["audience"] and all(isinstance(a, str) and a for a in d["audience"])
          and isinstance(d.get("roles", {}), dict)
          and all(isinstance(v, list) and all(r in RIGHTS for r in v) for v in d.get("roles", {}).values())
          and all(isinstance(d.get(k, "x"), str) and d.get(k, "x") for k in ("name_claim", "roles_claim"))
          and type(d.get("timeout", 5)) in (int, float) and d.get("timeout", 5) > 0)
    if not ok:
        errs.append("sign_in: {issuer, audience: [client id], roles: {group: [edit]}, name_claim, roles_claim, timeout}")
        return None
    audience = []
    for a in d["audience"]:
        ref = re.fullmatch(r"\$\{(\w+)\}", a)            # "${NAME}" is read from the environment
        audience.append(os.environ.get(ref[1], "") if ref else a)
        if not audience[-1]:
            errs.append(f"sign_in.audience: {a} isn't set")
    return SignIn(**d | {"audience": audience, "roles": {str(g): v for g, v in d.get("roles", {}).items()}})


def from_env() -> Config:
    errs: list = []
    con = _console(None, errs)
    if errs:
        raise ValueError("; ".join(errs))
    return Config(data_dir=_env("LATTICE_DATA_DIR", "/var/lib/lattice"), port=int(_env("PORT", "8095")), console=con)


def parse(d: dict) -> Config:
    """a config file's contents -> Config. Raises ValueError with every problem found."""
    errs = [f"unknown key {k}" for k in sorted(set(d) - KEYS)]
    ui = d.get("ui") or {}
    nav = ui.get("nav") or []
    if not isinstance(nav, list) or not all(isinstance(n, dict) and n.get("label") and n.get("url") for n in nav):
        errs.append("ui.nav: each is {label, url}")
        nav = []
    links = ui.get("entity_links") or {}
    if not isinstance(links, dict) or not all(isinstance(v, dict) and v.get("url") for v in links.values()):
        errs.append("ui.entity_links: {namespace: {label, url}}")
        links = {}
    nss = d.get("namespaces") or {}
    if not isinstance(nss, dict) or not all(isinstance(v, dict) and set(v) <= {"ontology_file"} for v in nss.values()):
        errs.append("namespaces: {name: {ontology_file}}")
        nss = {}
    auth = d.get("auth") or {}
    if not isinstance(auth, dict) or set(auth) - {"token_env", "protect_reads", "clients"}:
        errs.append("auth: {token_env, protect_reads, clients}")
        auth = {}
    clients = []
    cin = auth.get("clients") or {}
    if not isinstance(cin, dict):
        errs.append("auth.clients: {name: {token_env, namespaces, access}}")
        cin = {}
    envs = {auth.get("token_env") or "LATTICE_TOKEN"}
    for name, c in cin.items():
        c = c or {}
        where = f"auth.clients.{name}"
        if not isinstance(c, dict) or set(c) - {"token_env", "namespaces", "access"}:
            errs.append(f"{where}: {{token_env, namespaces, access}}")
            continue
        env = c.get("token_env") or f"LATTICE_{re.sub(r'[^A-Za-z0-9]', '_', str(name)).upper()}_TOKEN"
        nss_ = c.get("namespaces")
        if not isinstance(nss_, list) or not nss_ or not all(isinstance(x, str) and x for x in nss_):
            errs.append(f"{where}.namespaces: a list of namespace names or patterns (\"fuzer-*\")")
            continue
        access = c.get("access") or "write"
        if access not in ACCESS:
            errs.append(f"{where}.access: read or write")
            continue
        if env in envs:
            errs.append(f"{where}.token_env: {env} is already another token's")
            continue
        envs.add(env)
        clients.append(Client(name=str(name), token_env=env, namespaces=nss_, access=access))
    relay = d.get("relay") or {}
    if not isinstance(relay, dict) or set(relay) - {"url", "token_env", "namespaces", "every", "batch"} \
            or (relay and not relay.get("url")):
        errs.append("relay: {url, token_env, namespaces, every}")
        relay = {}
    con = _console(d.get("console"), errs)
    people = _sign_in(d.get("sign_in"), errs)
    if people and auth.get("protect_reads") is False:
        errs.append("sign_in with auth.protect_reads: false would let anybody read without signing in")
    if errs:
        raise ValueError("; ".join(errs))
    return Config(data_dir=d.get("data_dir") or _env("LATTICE_DATA_DIR", "/var/lib/lattice"),
                  host=d.get("host") or "0.0.0.0", port=int(d.get("port") or _env("PORT", "8095")),
                  token_env=auth.get("token_env") or "LATTICE_TOKEN",
                  protect_reads=None if auth.get("protect_reads") is None else bool(auth["protect_reads"]), clients=clients,
                  ui=UI(title=ui.get("title") or "Lattice", nav=nav, default_namespace=ui.get("default_namespace") or "",
                        entity_links=links),
                  namespaces=nss, relay=relay, console=con, sign_in=people)


def _check_tokens(cfg: Config) -> None:
    """A file that protects reads, lists clients or has a sign_in asks for a token. With every variable unset or empty, nothing would
    be checked and anyone could read and write, so that is an error. auth.token_env alone still runs open."""
    if cfg.auth_on or not (cfg.protect_reads or cfg.clients or cfg.sign_in):
        return
    asks = " and ".join(["auth.protect_reads"] * bool(cfg.protect_reads) + ["auth.clients"] * bool(cfg.clients)
                         + ["sign_in"] * bool(cfg.sign_in))
    names = ", ".join(f"${n}" for n in [cfg.token_env, *(c.token_env for c in cfg.clients)])
    raise ValueError(f"the config file sets {asks}, but no token is set, so anyone could read and write. "
                     f"Give one of these a value: {names}. To run open, remove {asks} from the file")


def load(path: str | None = None) -> Config:
    """The settings from the file at ``path`` (--config), else $LATTICE_CONFIG, else DEFAULT_PATH. A file named either
    way has to be there: ignoring a mistyped path would drop the tokens it asks for. Only the default may be missing."""
    named = "--config" if path is not None else "$LATTICE_CONFIG" if _env("LATTICE_CONFIG") else None
    if path is None:
        path = _env("LATTICE_CONFIG") or DEFAULT_PATH
    try:
        with open(path) as f:
            cfg = parse(yaml.safe_load(f) or {})
    except FileNotFoundError:
        if named:
            raise ValueError(f"{named} names a config file that isn't there: {path!r}. Correct the path, or leave "
                             f"{named} out to run without a file") from None
        return from_env()
    _check_tokens(cfg)
    return cfg
