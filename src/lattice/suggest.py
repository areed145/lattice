"""Alias suggestions: pairs of things that are probably one real-world thing, with the evidence.

Signals, strongest first: the same MAC address, the same IP address, names that match once spacing, punctuation and
common words are ignored, one name inside the other, and names that are merely close. A pair the owner rejected
(model not_aliases) is never suggested again, nor a pair from two sites (one site's Living Room and another's are not one).
"""
from __future__ import annotations

import difflib
import re

from . import resolve as R
from .resolve import key

NOISE = {"ping", "status", "the", "device", "host", "server", "node", "ct", "vm", "lxc", "qemu", "proxmox", "pve"}


def tokens(s):
    return [t for t in re.findall(r"[a-z0-9]+", (s or "").lower()) if t not in NOISE]


def member_ref(m):
    """a member's model ref: "ha:<id>", "ha:cabin:<id>", "proxmox:<host>"..."""
    return m.get("ref") or ("ha:" if m["source"] == "ha_device" else "proxmox:") + m["key"]


def thing_ref(t):
    """the reference the model stores for a thing: its own id, else its oldest HA device, else its Proxmox name"""
    if not t["id"].startswith(("d:", "pve:")):
        return t["id"]
    return member_ref(t["members"][0])


def lonely(t):
    return not any(m["source"] == "ha_device" for m in t["members"])


def suggest(things, devices_by_ref, model, limit=60, edges=()):
    rejected = {frozenset(p) for p in model.get("not_aliases") or []}
    linked = {frozenset((e["s"], e["t"])) for e in edges}   # connected to each other: two things, by definition
    info = []
    for t in things:
        macs, ips = set(), set()
        for m in t["members"]:
            d = devices_by_ref.get(member_ref(m)) if m["source"] == "ha_device" else None
            if d:
                macs |= set(d.macs)
                ips |= set(d.ips)
        info.append((t, thing_ref(t), macs, ips, key(" ".join(tokens(t["label"]))), {m["name"] for m in t["members"]}))
    out = []
    for i, (a, ra, ma, ia, ka, na) in enumerate(info):
        for b, rb, mb, ib, kb, nb in info[i + 1:]:
            if frozenset((ra, rb)) in rejected or frozenset((a["id"], b["id"])) in linked:
                continue
            if "shared" not in (a.get("site"), b.get("site")) and a.get("site", R.DEFAULT) != b.get("site", R.DEFAULT):
                continue                      # two sites: alike names, never one thing
            if a["kind"] == "service" and b["kind"] == "service":
                continue                      # weather, translate, speedtest: names alike by design
            reasons, score = [], 0.0
            if ma & mb:
                reasons.append("same MAC address " + ", ".join(sorted(ma & mb)))
                score = max(score, 0.95)
            if ia & ib:
                reasons.append("same IP address " + ", ".join(sorted(ia & ib)))
                score = max(score, 0.9)
            if ka and ka == kb:
                words = set(re.findall("[a-z0-9]+", a["label"].lower())) | set(re.findall("[a-z0-9]+", b["label"].lower()))
                skipped = ", ".join(sorted(NOISE & words)) or "punctuation"
                reasons.append(f"same name, ignoring {skipped}")
                score = max(score, 0.85)
            elif ka and kb and min(len(ka), len(kb)) >= 4 and (ka in kb or kb in ka) and (lonely(a) or lonely(b)):
                # only where one side has no HA device yet (a Proxmox guest, a hand-made node): "Home" sits inside
                # lots of names, but "influx" inside "InfluxDB" is the guest and its HA device
                reasons.append(f"“{a['label']}” and “{b['label']}”: one name contains the other")
                score = max(score, 0.7)
            else:
                r = difflib.SequenceMatcher(None, ka, kb).ratio() if ka and kb else 0
                if r >= 0.9 and abs(len(ka) - len(kb)) <= 3:   # typos and spacing, not "Room" vs "Room Door"
                    reasons.append(f"similar names ({r:.0%})")
                    score = max(score, r * 0.75)
            if not reasons:
                continue
            # a Proxmox guest and an HA device for the same server: the usual case, so a little more likely
            if (a["id"].startswith("pve:")) != (b["id"].startswith("pve:")):
                score = min(1.0, score + 0.05)
            out.append({"a": ra, "b": rb, "a_label": a["label"], "b_label": b["label"], "a_id": a["id"], "b_id": b["id"],
                        "a_kind": a["kind"], "b_kind": b["kind"], "score": round(score, 2), "reasons": reasons})
    out.sort(key=lambda s: -s["score"])
    return out[:limit]
