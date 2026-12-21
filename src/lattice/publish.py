"""Lattice's events on Relay: what other pieces follow to keep their Lattice ids current.

The ``event`` and ``queue_change`` tables are append-only and numbered, so they are Lattice's outbox: a change and
its event are written in the same transaction, and this publisher sends the events in order through Relay's HTTP API
(``POST /api/publish``), remembering the last number sent per namespace in ``relay_cursor``. If Relay is down,
nothing is lost: the next pass starts where the last one stopped. Delivery is at least once; each message carries
its ``namespace`` and ``seq``, so a consumer can drop a repeat.

=====================  =====================================  ============================================
Lattice                Kind on Relay                          ``entities``
=====================  =====================================  ============================================
``mint``               ``lattice.entity.minted``              the new id
``merge``              ``lattice.entity.merged``              the id merged away, then the one kept
``split``              ``lattice.entity.split``               the id split, then the new ids
``retire``             ``lattice.entity.retired``             the retired id
review pair opened     ``lattice.review.added``               both sides
review pair closed     ``lattice.review.closed``              both sides (with why: joined, kept_apart...)
=====================  =====================================  ============================================

The subject's site is the Relay node's site (``lattice.lake.entity.merged``); the namespace is in the payload. Lattice
reads none of the other pieces: it only tells them.

Configured under ``relay:`` in Lattice's config::

    relay:
      url: http://relay:8096
      token_env: RELAY_TOKEN
      namespaces: [home]          # default: every namespace
      every: 2                    # seconds between passes
"""
from __future__ import annotations

import logging
import os
import threading
from dataclasses import dataclass, field
from datetime import UTC

log = logging.getLogger("lattice.publish")

KINDS = {"mint": "lattice.entity.minted", "merge": "lattice.entity.merged", "split": "lattice.entity.split",
         "retire": "lattice.entity.retired"}
REVIEW = {"open": "lattice.review.added", "close": "lattice.review.closed"}
CURSOR_DDL = "CREATE TABLE IF NOT EXISTS relay_cursor (ns TEXT, stream TEXT, seq INTEGER, PRIMARY KEY (ns, stream))"
_ID = "lt-"


@dataclass
class RelayConfig:
    url: str = ""
    token_env: str = "RELAY_TOKEN"
    namespaces: list = field(default_factory=list)
    every: float = 2.0
    batch: int = 200

    @property
    def token(self) -> str:
        return os.environ.get(self.token_env, "")


def _ids(v) -> list[str]:
    """every entity id in an event's detail, in the order they appear"""
    if isinstance(v, str):
        return [v] if v.startswith(_ID) else []
    if isinstance(v, dict):
        return [i for x in v.values() for i in _ids(x)]
    if isinstance(v, list):
        return [i for x in v for i in _ids(x)]
    return []


def entity_message(ns: str, ev: dict) -> dict:
    """one Lattice event as a publish request for Relay"""
    detail = {k: v for k, v in ev.items() if k not in ("seq", "at", "type", "id")}
    ids = list(dict.fromkeys([ev["id"], *_ids(detail)]))
    return {"kind": KINDS[ev["type"]], "service": "lattice", "entities": ids,
            "time": _iso(ev["at"]), "data": {"namespace": ns, "seq": ev["seq"], "type": ev["type"], "id": ev["id"], **detail}}


def review_message(ns: str, ch: dict) -> dict:
    data = {"namespace": ns, "seq": ch["seq"], "change": ch["change"], "a": ch["a"], "b": ch["b"], "key": ch["key"],
            "score": ch.get("score")}
    data.update({k: v for k, v in ch.items() if k in ("kind", "a_name", "b_name", "reason")})
    return {"kind": REVIEW[ch["change"]], "service": "lattice", "time": _iso(ch["at"]), "data": data,
            "entities": [x for x in (ch["a"], ch["b"]) if isinstance(x, str) and x.startswith(_ID)]}


def _iso(t: float) -> str:
    from datetime import datetime

    return datetime.fromtimestamp(t, tz=UTC).isoformat()


class Publisher:
    """Sends a store's events to Relay. ``publish_once()`` makes one pass; ``start()`` runs passes in a thread."""

    def __init__(self, store, cfg: RelayConfig, session=None):
        import requests

        self.store, self.cfg = store, cfg
        self.session = session or requests.Session()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.sent = 0
        self.error: str | None = None
        with store.lock:
            store.db.execute(CURSOR_DDL)
            store.db.commit()

    def _cursor(self, ns: str, stream: str) -> int:
        r = self.store.q("SELECT seq FROM relay_cursor WHERE ns=? AND stream=?", ns, stream)
        return int(r[0]["seq"]) if r else 0

    def _advance(self, ns: str, stream: str, seq: int) -> None:
        with self.store.lock:
            self.store.db.execute("INSERT OR REPLACE INTO relay_cursor (ns, stream, seq) VALUES (?,?,?)", (ns, stream, seq))
            self.store.db.commit()

    def _post(self, msg: dict) -> None:
        headers = {"Authorization": f"Bearer {self.cfg.token}"} if self.cfg.token else {}
        r = self.session.post(f"{self.cfg.url.rstrip('/')}/api/publish", json=msg, headers=headers, timeout=10)
        if r.status_code >= 400:
            raise RuntimeError(f"relay refused {msg['kind']}: {r.status_code} {r.text[:200]}")

    def namespaces(self) -> list[str]:
        return list(self.cfg.namespaces) or [n["name"] for n in self.store.namespaces()]

    def publish_once(self) -> int:
        """Send everything new, oldest first, stopping at the first failure. Returns how many were sent."""
        n = 0
        for ns in self.namespaces():
            for stream, read, build in (("event", self.store.events, entity_message),
                                        ("review", self.store.queue_changes, review_message)):
                with self.store.lock:
                    rows = read(ns, since=self._cursor(ns, stream), limit=self.cfg.batch)
                for row in rows:
                    if stream == "event" and row.get("type") not in KINDS:
                        self._advance(ns, stream, row["seq"])
                        continue
                    self._post(build(ns, row))
                    self._advance(ns, stream, row["seq"])
                    n += 1
        self.sent += n
        return n

    def start(self) -> None:
        def body():
            while not self._stop.is_set():
                try:
                    self.publish_once()
                    self.error = None
                except Exception as e:  # Relay down: try again next pass, from the same place
                    if self.error != str(e):
                        log.warning("publishing to relay: %s", e)
                    self.error = str(e)
                self._stop.wait(self.cfg.every)

        self._thread = threading.Thread(target=body, name="lattice-publish", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def status(self) -> dict:
        return {"relay": self.cfg.url, "sent": self.sent, "error": self.error,
                "cursors": {ns: {s: self._cursor(ns, s) for s in ("event", "review")} for ns in self.namespaces()}}
