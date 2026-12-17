"""The ontology: what a namespace's clients tell Lattice about their data. Lattice ships none of its own.

Every key is optional. An empty ontology is valid: records of any kind, identifiers of any scheme (matched
exactly) and relations of any type are all accepted. Declaring things adds labels for the UI, rules for matching
and survivorship, and, with ``strict: true``, a check on what clients write.

    strict: false                       # true: reject kinds, relation types and schemes that aren't declared
    kinds:                              # what entities can be
      device: {label: Device, description: ..., color: "#5b8fe0"}
    relations:                          # how entities connect
      connects_to: {label: Connects to, from: [device], to: [device, network], dated: false}
    identifiers:                        # how records name the thing they describe
      serial: {match: exact, normalize: [trim, upper], unique: true}
      name:   {match: suggest, normalize: [lower, alnum]}
      label:  {match: similar, threshold: 0.9}
      ip:     {match: lookup}
    fields:                             # which source wins for an attribute
      manufacturer: {priority: [sap, maximo, jde]}
    source_priority: [sap, maximo, jde] # the default order for every field (and for name and kind)

Identifier match modes:
  exact    records with the same value are one entity (the default for a scheme nobody declared)
  suggest  records with the same value are listed as a suggestion, for a person or a client to decide
  similar  records whose values are close (difflib ratio >= threshold, default 0.88) are suggested
  lookup   never matched; only used to find an entity (GET /resolve?scheme=ip&value=...)

Two records only match on an identifier when their kinds agree (or one has none), unless the scheme says
``across_kinds: true``. A ``unique`` scheme can't hold two different values in one entity: a match that would
put two serial numbers in one entity is refused and listed as an issue.
"""
from __future__ import annotations

import re

MATCH_MODES = ("exact", "suggest", "similar", "lookup")
NORMALIZERS = ("trim", "lower", "upper", "alnum", "collapse", "digits")
NAME = re.compile(r"^[A-Za-z][\w.-]{0,63}$")
KEYS = {"strict", "kinds", "relations", "identifiers", "fields", "source_priority", "label", "description"}
DEFAULT_SCHEME = {"match": "exact", "normalize": ["trim"], "unique": False, "across_kinds": False}


def validate(o) -> list[str]:
    """-> every problem with an ontology document (empty when it's fine)"""
    if o is None:
        return []
    if not isinstance(o, dict):
        return ["the ontology must be a mapping"]
    errs = [f"unknown key {k}" for k in o if k not in KEYS]
    for section in ("kinds", "relations", "identifiers", "fields"):
        v = o.get(section)
        if v is None:
            continue
        if not isinstance(v, dict):
            errs.append(f"{section}: a mapping of name to settings")
            continue
        for name, spec in v.items():
            if not NAME.match(str(name)):
                errs.append(f"{section}.{name}: a name is letters, digits, _, . or -, starting with a letter")
            if spec is not None and not isinstance(spec, dict):
                errs.append(f"{section}.{name}: settings are a mapping")
    sections = {k: (o.get(k) if isinstance(o.get(k), dict) else {}) for k in ("relations", "identifiers", "fields")}
    for name, spec in sections["relations"].items():
        spec = spec if isinstance(spec, dict) else {}
        for end in ("from", "to"):
            if spec.get(end) is not None and not isinstance(spec[end], list):
                errs.append(f"relations.{name}.{end}: a list of kinds")
    for name, spec in sections["identifiers"].items():
        spec = spec if isinstance(spec, dict) else {}
        if spec.get("match", "exact") not in MATCH_MODES:
            errs.append(f"identifiers.{name}.match: one of {', '.join(MATCH_MODES)}")
        for n in spec.get("normalize") or []:
            if n not in NORMALIZERS and not (isinstance(n, list) and len(n) == 2 and all(isinstance(x, str) for x in n)):
                errs.append(f"identifiers.{name}.normalize: each is one of {', '.join(NORMALIZERS)} or [pattern, replacement]")
            elif isinstance(n, list):
                try:
                    re.compile(n[0])
                except re.error as e:
                    errs.append(f"identifiers.{name}.normalize: bad pattern {n[0]!r}: {e}")
        t = spec.get("threshold")
        if t is not None and not (isinstance(t, (int, float)) and 0 < t <= 1):
            errs.append(f"identifiers.{name}.threshold: a number above 0, up to 1")
    for name, spec in sections["fields"].items():
        if isinstance(spec, dict) and spec.get("priority") is not None and not isinstance(spec["priority"], list):
            errs.append(f"fields.{name}.priority: a list of sources")
    if o.get("source_priority") is not None and not isinstance(o["source_priority"], list):
        errs.append("source_priority: a list of sources")
    return errs


class Ontology:
    """A validated ontology, with the lookups the engine needs."""

    def __init__(self, doc: dict | None = None):
        doc = doc or {}
        errs = validate(doc)
        if errs:
            raise ValueError("; ".join(errs))
        self.doc = doc
        self.strict = bool(doc.get("strict"))
        self.kinds = {k: v or {} for k, v in (doc.get("kinds") or {}).items()}
        self.relations = {k: v or {} for k, v in (doc.get("relations") or {}).items()}
        self.identifiers = {k: {**DEFAULT_SCHEME, **(v or {})} for k, v in (doc.get("identifiers") or {}).items()}
        self.fields = {k: v or {} for k, v in (doc.get("fields") or {}).items()}
        self.source_priority = list(doc.get("source_priority") or [])

    def scheme(self, name: str) -> dict:
        return self.identifiers.get(name) or DEFAULT_SCHEME

    def normalize(self, scheme: str, value) -> str:
        v = str(value)
        for n in self.scheme(scheme).get("normalize") or []:
            if isinstance(n, list):
                v = re.sub(n[0], n[1], v)
            elif n == "trim":
                v = v.strip()
            elif n == "lower":
                v = v.lower()
            elif n == "upper":
                v = v.upper()
            elif n == "alnum":
                v = re.sub(r"[^0-9A-Za-z]+", "", v)
            elif n == "collapse":
                v = re.sub(r"\s+", " ", v).strip()
            elif n == "digits":
                v = re.sub(r"\D+", "", v)
        return v

    def priority(self, field: str) -> list[str]:
        """the sources, best first, for one field ("name" and "kind" included)"""
        return list((self.fields.get(field) or {}).get("priority") or self.source_priority)

    def check_record(self, kind: str, schemes) -> list[str]:
        if not self.strict:
            return []
        errs = []
        if kind and kind not in self.kinds:
            errs.append(f"kind {kind} is not in the ontology")
        errs += [f"identifier scheme {s} is not in the ontology" for s in schemes if s not in self.identifiers]
        return errs

    def check_relation(self, rtype: str) -> list[str]:
        if self.strict and rtype not in self.relations:
            return [f"relation type {rtype} is not in the ontology"]
        return []

    def allows(self, rtype: str, from_kind: str, to_kind: str) -> bool:
        """whether a relation of this type may join these kinds (undeclared types and unlisted ends allow anything)"""
        spec = self.relations.get(rtype)
        if not spec:
            return True
        ok_from = not spec.get("from") or from_kind in spec["from"]
        ok_to = not spec.get("to") or to_kind in spec["to"]
        return ok_from and ok_to
