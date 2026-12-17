"""Lattice's settings: where it keeps its data, who may write, and what its page links to.

Settings come from a YAML file ($LATTICE_CONFIG, default /etc/lattice/config.yaml). Secrets never go in that file:
it names the environment variable that holds the API token (auth.token_env), which comes from an env file or the
environment. Without a config file, the environment alone: LATTICE_DATA_DIR, PORT, LATTICE_TOKEN.

Nothing here is about any domain. Namespaces and their ontologies are created by clients over the API, or listed
here with an ontology file kept in Git, which is applied at start-up.

See docs/getting-started/configuration.md for every key.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

import yaml

DEFAULT_PATH = "/etc/lattice/config.yaml"
KEYS = {"data_dir", "host", "port", "auth", "ui", "namespaces"}


@dataclass
class UI:
    title: str = "Lattice"
    nav: list = field(default_factory=list)       # [{label, url}] pills in the header
    default_namespace: str = ""                   # the namespace the page opens on ("" -> the first)
    entity_links: dict = field(default_factory=dict)   # {namespace: {label, url}}: "{id}", "{name}", "{kind}" filled in


@dataclass
class Config:
    data_dir: str = "/var/lib/lattice"
    host: str = "0.0.0.0"
    port: int = 8095
    token_env: str = "LATTICE_TOKEN"
    protect_reads: bool = False                   # true: reads need the token too
    ui: UI = field(default_factory=UI)
    namespaces: dict = field(default_factory=dict)  # {name: {ontology_file}}

    @property
    def token(self) -> str:
        return os.environ.get(self.token_env, "")

    @property
    def db_path(self) -> str:
        return os.path.join(self.data_dir, "lattice.db")

    def public(self) -> dict:
        """what the page needs to know (no secrets)"""
        return {"title": self.ui.title, "nav": self.ui.nav, "default_namespace": self.ui.default_namespace,
                "entity_links": self.ui.entity_links, "auth": bool(self.token)}


def _env(name, default=""):
    return os.environ.get(name, default)


def from_env() -> Config:
    return Config(data_dir=_env("LATTICE_DATA_DIR", "/var/lib/lattice"), port=int(_env("PORT", "8095")))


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
    if errs:
        raise ValueError("; ".join(errs))
    return Config(data_dir=d.get("data_dir") or _env("LATTICE_DATA_DIR", "/var/lib/lattice"),
                  host=d.get("host") or "0.0.0.0", port=int(d.get("port") or _env("PORT", "8095")),
                  token_env=auth.get("token_env") or "LATTICE_TOKEN", protect_reads=bool(auth.get("protect_reads")),
                  ui=UI(title=ui.get("title") or "Lattice", nav=nav, default_namespace=ui.get("default_namespace") or "",
                        entity_links=links),
                  namespaces=nss)


def load(path: str | None = None) -> Config:
    path = path or _env("LATTICE_CONFIG", DEFAULT_PATH)
    if not os.path.exists(path):
        return from_env()
    with open(path) as f:
        return parse(yaml.safe_load(f) or {})
