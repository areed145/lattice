"""Lattice's settings: the sites it reads, where it publishes, and what its page links to.

Settings come from a YAML file ($LATTICE_CONFIG, default /etc/lattice/config.yaml). Secrets never go in that file:
it names the environment variables that hold them (token_env), and those come from an env file or the environment.

Without a config file Lattice runs one site, read from the environment alone:
  HA_URL, HA_TOKEN           the Home Assistant to read
  INFLUX_URL, INFLUX_ORG, INFLUX_TOKEN, INFLUX_BUCKET, PROXMOX_BUCKET
  LATTICE_SITE               what to call that site (default "home")

See docs/getting-started/configuration.md for every key.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

import yaml

DEFAULT_PATH = "/etc/lattice/config.yaml"
SHARED = "shared"          # the site of things in no one site: the internet, a tailnet, cloud services


@dataclass
class Site:
    key: str
    label: str
    ha_url: str = ""               # where Lattice reads Home Assistant from
    ha_token_env: str = "HA_TOKEN"
    ha_link: str = ""              # where the page links to for this site's HA (defaults to ha_url)
    proxmox_bucket: str = ""       # the InfluxDB bucket Proxmox writes this site's metrics to ("" for none)
    proxmox_link: str = ""         # this site's Proxmox web UI, for the page's links

    @property
    def ha_token(self) -> str:
        return os.environ.get(self.ha_token_env, "")


@dataclass
class Influx:
    url: str = ""
    org: str = ""
    token_env: str = "INFLUX_TOKEN"
    bucket: str = ""               # where the graph is written ("" to not publish)

    @property
    def token(self) -> str:
        return os.environ.get(self.token_env, "")


@dataclass
class UI:
    title: str = "Lattice"
    nav: list = field(default_factory=list)       # [{label, url}] pills in the header
    thing_link: str = ""                          # a per-thing page elsewhere, "{label}" filled in (a Grafana dashboard)
    thing_link_label: str = "Dashboard"


@dataclass
class Config:
    default_site: str
    sites: dict
    influx: Influx
    ui: UI
    data_dir: str = "/var/lib/lattice"
    port: int = 8095
    refresh_seconds: int = 600

    @property
    def site_keys(self) -> list[str]:
        return list(self.sites)

    def public(self) -> dict:
        """what the page needs to know (no secrets)"""
        return {"title": self.ui.title, "default_site": self.default_site, "nav": self.ui.nav,
                "thing_link": self.ui.thing_link, "thing_link_label": self.ui.thing_link_label,
                "sites": {k: {"label": s.label, "ha": s.ha_link or s.ha_url, "proxmox": s.proxmox_link} for k, s in self.sites.items()}}


def _env(name, default=""):
    return os.environ.get(name, default)


def from_env() -> Config:
    key = _env("LATTICE_SITE", "home")
    site = Site(key=key, label=key.replace("_", " ").title(), ha_url=_env("HA_URL"), ha_token_env="HA_TOKEN",
                proxmox_bucket=_env("PROXMOX_BUCKET"))
    return Config(default_site=key, sites={key: site},
                  influx=Influx(url=_env("INFLUX_URL"), org=_env("INFLUX_ORG"), bucket=_env("INFLUX_BUCKET")),
                  ui=UI(), data_dir=_env("LATTICE_DATA_DIR", _env("DATA_DIR", "/var/lib/lattice")),
                  port=int(_env("PORT", "8095")), refresh_seconds=int(_env("REFRESH_SECONDS", "600")))


def parse(d: dict) -> Config:
    """a config file's contents -> Config. Raises ValueError with every problem found."""
    errs = []
    sites_in = d.get("sites") or {}
    if not isinstance(sites_in, dict) or not sites_in:
        errs.append("sites: at least one site is needed")
        sites_in = {}
    sites = {}
    for k, v in sites_in.items():
        v = v or {}
        if k == SHARED or not str(k).replace("_", "").isalnum() or not str(k)[:1].isalpha() or str(k) != str(k).lower():
            errs.append(f"sites.{k}: a site key is lowercase letters, digits or _, starts with a letter, and isn't '{SHARED}'")
            continue
        ha, px = v.get("home_assistant") or {}, v.get("proxmox") or {}
        sites[k] = Site(key=k, label=v.get("label") or k.replace("_", " ").title(),
                        ha_url=(ha.get("url") or "").rstrip("/"), ha_token_env=ha.get("token_env") or f"{k.upper()}_HA_TOKEN",
                        ha_link=(ha.get("link") or "").rstrip("/"),
                        proxmox_bucket=px.get("bucket") or "", proxmox_link=(px.get("link") or "").rstrip("/"))
    default = d.get("default_site") or next(iter(sites), "home")
    if sites and default not in sites:
        errs.append(f"default_site: {default} is not one of the sites")
    inf = d.get("influxdb") or {}
    ui = d.get("ui") or {}
    nav = ui.get("nav") or []
    if not isinstance(nav, list) or not all(isinstance(n, dict) and n.get("label") and n.get("url") for n in nav):
        errs.append("ui.nav: each is {label, url}")
        nav = []
    unknown = set(d) - {"default_site", "sites", "influxdb", "ui", "data_dir", "port", "refresh_seconds"}
    errs += [f"unknown key {k}" for k in sorted(unknown)]
    if errs:
        raise ValueError("; ".join(errs))
    return Config(default_site=default, sites=sites,
                  influx=Influx(url=(inf.get("url") or "").rstrip("/"), org=inf.get("org") or "",
                                token_env=inf.get("token_env") or "INFLUX_TOKEN", bucket=inf.get("bucket") or ""),
                  ui=UI(title=ui.get("title") or "Lattice", nav=nav, thing_link=ui.get("thing_link") or "",
                        thing_link_label=ui.get("thing_link_label") or "Dashboard"),
                  data_dir=d.get("data_dir") or _env("LATTICE_DATA_DIR", "/var/lib/lattice"),
                  port=int(d.get("port") or _env("PORT", "8095")),
                  refresh_seconds=int(d.get("refresh_seconds") or 600))


def load(path: str | None = None) -> Config:
    path = path or _env("LATTICE_CONFIG", DEFAULT_PATH)
    if not os.path.exists(path):
        return from_env()
    with open(path) as f:
        return parse(yaml.safe_load(f) or {})
