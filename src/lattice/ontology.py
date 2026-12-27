"""The ontology: what a namespace's clients tell Lattice about their data. Lattice ships none of its own.

Every key is optional. An empty ontology is valid: records of any kind, identifiers of any scheme (matched
exactly) and relations of any type are all accepted. Declaring things adds labels for the UI, rules for matching
and survivorship, and, with ``strict: true``, a check on what clients write.

    strict: false                       # true: reject kinds, relation types and schemes that aren't declared
    kinds:                              # what entities can be
      person: {label: Person, description: ..., color: "#5b8fe0"}
      pump:   {label: Pump, class: equipment}             # place, equipment, reading or group: the same in every namespace
    relations:                          # how entities connect
      works_at: {label: Works at, from: [person], to: [organization], dated: true}
      powered_by: {label: Powered by, impact: upstream}   # a failure of what it points at reaches this one
    identifiers:                        # how records name the thing they describe
      serial: {match: exact, normalize: [trim, upper], unique: true}
      name:   {match: suggest, normalize: [lower, alnum]}
      label:  {match: similar, threshold: 0.9}
      phone:  {match: lookup}
    fields:                             # which source wins for an attribute
      manufacturer: {priority: [sap, maximo, jde]}
      log_entry: {conflicts: false}     # sources may differ here without it being listed as a conflict
    source_priority: [sap, maximo, jde] # the default order for every field (and for name and kind)
    sources:                            # what one source's records may say
      maximo:
        values:                         # its words for a field's values, mapped to the register's
          status: {OPERATING: active, DECOMMISSIONED: decommissioned}
      ner: {identity_only: true}        # it links records to things; its values never reach the golden record
    hierarchies:                        # relation types that form trees, and the rules each tree keeps
      physical:
        label: Physical
        relations: [part_of]            # child -> parent (direction: down for parent -> child)
        single_parent: true             # the default: a thing sits in one place in this tree
        max_depth: 8                    # optional: no deeper than this below a root
        kinds:                          # rules per kind
          tag:    {parents: [system, tag], required: true}   # a tag sits under a system or a tag, always
          system: {parents: [facility]}
      network:
        relations: [connects_to, runs_on]
        where: {connection: [ethernet, wi-fi, runs on]}      # only relations whose attributes say one of these
    scoring:                            # how suggestions are scored (see scoring.py)
      model: probabilistic              # rules (the default) or probabilistic: one match probability per pair
      suggest_above: 0.05               # leave out pairs less likely than this
      auto_join: 0.99                   # join pairs at least this likely, as a decision anyone can undo (off by default)

Identifier match modes:
  exact    records with the same value are one entity (the default for a scheme nobody declared)
  suggest  records with the same value are listed as a suggestion, for a person or a client to decide
  similar  records whose values are close (difflib ratio >= threshold, default 0.88) are suggested
  lookup   never matched; only used to find an entity (GET /lookup?scheme=phone&value=...)

Two records only match on an identifier when their entities' kinds agree (or one has none yet), unless the scheme
says ``across_kinds: true``. Kinds are compared across each whole entity, so a record with no kind can't bridge two
kinds; such a join is refused and listed as an issue. A ``unique`` scheme can't hold two different values in one entity: a match that would
put two serial numbers in one entity is refused and listed as an issue.

A relation type can say which way a failure travels along it: ``impact: upstream`` when the thing it points at (the
``to`` end) is upstream (a freezer powered_by a panel), ``impact: downstream`` when it is downstream (a well flows_to a
separator). Without ``impact`` a relation carries none. Lattice only serves the walk (``/entities/<id>/impact``); what
a client makes of it (a knock-on alarm, a case's impact) is the client's.

A kind can say which ``class`` it is: a place, equipment, a reading or a group. Clients that serve many namespaces go by
the class, so they need not know any namespace's kinds. Lattice checks the word, serves it and lists by it, and nothing else.

A relation type can say ``part: true``: the thing it points from is a part of the thing it points at (a light of a
router), so when a person retires the whole, its parts are retired with it. ``part: [entity]`` says so only for things of
those kinds, for a type that also holds more than parts (a room part_of a floor).

A relation type can also say ``hierarchy: true``: a tree of that one type, named after it, with no rules but no
cycles and one parent each. A hierarchy's rules are checked, not enforced: what breaks one (two parents, a missing
or wrong parent, a cycle, too deep) is listed as an issue for the source that sent it to fix.
"""
from __future__ import annotations

import re

CLASSES = ("place", "equipment", "reading", "group")
MATCH_MODES = ("exact", "suggest", "similar", "lookup")
NORMALIZERS = ("trim", "lower", "upper", "alnum", "collapse", "digits")
NAME = re.compile(r"^[A-Za-z][\w.-]{0,63}$")
KEYS = {"strict", "kinds", "relations", "identifiers", "fields", "source_priority", "label", "description", "scoring",
        "sources", "hierarchies"}
HIERARCHY_KEYS = {"label", "description", "relations", "relation", "direction", "single_parent", "max_depth", "kinds", "where"}
HIERARCHY_KIND_KEYS = {"parents", "required"}
IMPACTS = ("upstream", "downstream")
SOURCE_KEYS = {"identity_only", "values"}
SCORING_MODELS = ("rules", "probabilistic")
DEFAULT_SCORING = {"model": "rules", "suggest_above": 0.05, "auto_join": None}
DEFAULT_SCHEME = {"match": "exact", "normalize": ["trim"], "unique": False, "across_kinds": False}


def validate(o) -> list[str]:
    """-> every problem with an ontology document (empty when it's fine)"""
    if o is None:
        return []
    if not isinstance(o, dict):
        return ["the ontology must be a mapping"]
    errs = [f"unknown key {k}" for k in o if k not in KEYS]
    for section in ("kinds", "relations", "identifiers", "fields", "sources", "hierarchies"):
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
    kinds = o.get("kinds")
    for name, spec in kinds.items() if isinstance(kinds, dict) else ():
        if isinstance(spec, dict) and spec.get("class") is not None and spec["class"] not in CLASSES:
            errs.append(f"kinds.{name}.class: one of {', '.join(CLASSES)}")
    sections = {k: (o.get(k) if isinstance(o.get(k), dict) else {}) for k in ("relations", "identifiers", "fields")}
    for name, spec in sections["relations"].items():
        spec = spec if isinstance(spec, dict) else {}
        for end in ("from", "to"):
            if spec.get(end) is not None and not isinstance(spec[end], list):
                errs.append(f"relations.{name}.{end}: a list of kinds")
        part = spec.get("part")
        if part is not None and not isinstance(part, bool) and not (isinstance(part, list) and all(isinstance(k, str) for k in part)):
            errs.append(f"relations.{name}.part: true or false (whether what it points from is a part of what it points at), or the list of kinds that are")
        elif isinstance(part, list) and isinstance(spec.get("from"), list) and spec["from"] and (never := [k for k in part if k not in spec["from"]]):
            errs.append(f"relations.{name}.part: {', '.join(never)} can't be at its from end")
        if spec.get("impact") is not None and spec["impact"] not in IMPACTS:
            errs.append(f"relations.{name}.impact: upstream or downstream (which side the thing it points at is on)")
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
        if isinstance(spec, dict) and spec.get("conflicts") is not None and not isinstance(spec["conflicts"], bool):
            errs.append(f"fields.{name}.conflicts: true or false")
    for name, spec in (o.get("sources") if isinstance(o.get("sources"), dict) else {}).items():
        if not isinstance(spec, dict):
            continue
        errs += [f"sources.{name}: unknown key {k}" for k in spec if k not in SOURCE_KEYS]
        if spec.get("identity_only") is not None and not isinstance(spec["identity_only"], bool):
            errs.append(f"sources.{name}.identity_only: true or false")
        vals = spec.get("values")
        if vals is not None:
            if not isinstance(vals, dict) or not all(isinstance(m, dict) for m in vals.values()):
                errs.append(f"sources.{name}.values: a mapping of field to {{source value: value}}")
    errs += _validate_hierarchies(o)
    if o.get("source_priority") is not None and not isinstance(o["source_priority"], list):
        errs.append("source_priority: a list of sources")
    sc = o.get("scoring")
    if sc is not None:
        if not isinstance(sc, dict):
            errs.append("scoring: a mapping")
        else:
            errs += [f"scoring: unknown key {k}" for k in sc if k not in DEFAULT_SCORING]
            if sc.get("model", "rules") not in SCORING_MODELS:
                errs.append(f"scoring.model: one of {', '.join(SCORING_MODELS)}")
            v = sc.get("suggest_above")
            if v is not None and not (isinstance(v, (int, float)) and 0 <= v < 1):
                errs.append("scoring.suggest_above: a probability from 0, below 1")
            v = sc.get("auto_join")
            if v is not None and not (isinstance(v, (int, float)) and 0.5 < v < 1):
                errs.append("scoring.auto_join: a probability above 0.5 and below 1 (or leave it out)")
            if v is not None and sc.get("model", "rules") != "probabilistic":
                errs.append("scoring.auto_join: needs model: probabilistic")
    return errs


def _validate_hierarchies(o: dict) -> list[str]:
    errs = []
    rels = o.get("relations") if isinstance(o.get("relations"), dict) else {}
    for name, spec in rels.items():
        if isinstance(spec, dict) and spec.get("hierarchy") is not None and not isinstance(spec["hierarchy"], bool):
            errs.append(f"relations.{name}.hierarchy: true or false")
    hs = o.get("hierarchies")
    if not isinstance(hs, dict):
        return errs
    for name, spec in hs.items():
        if not isinstance(spec, dict):
            continue
        at = f"hierarchies.{name}"
        errs += [f"{at}: unknown key {k}" for k in spec if k not in HIERARCHY_KEYS]
        types = spec.get("relations", spec.get("relation"))
        types = [types] if isinstance(types, str) else types
        if not types or not isinstance(types, list) or not all(isinstance(t, str) and NAME.match(t) for t in types):
            errs.append(f"{at}.relations: the relation types that make the tree (a list, or relation: one type)")
        if spec.get("direction", "up") not in ("up", "down"):
            errs.append(f"{at}.direction: up (the relation goes from child to parent, the default) or down")
        if spec.get("single_parent") is not None and not isinstance(spec["single_parent"], bool):
            errs.append(f"{at}.single_parent: true or false")
        md = spec.get("max_depth")
        if md is not None and not (isinstance(md, int) and not isinstance(md, bool) and md >= 1):
            errs.append(f"{at}.max_depth: a whole number, 1 or more")
        where = spec.get("where")
        if where is not None and not isinstance(where, dict):
            errs.append(f"{at}.where: a mapping of a relation's attribute to the values that count")
        for attr, values in (where if isinstance(where, dict) else {}).items():
            if not isinstance(attr, str) or not attr or '"' in attr:
                errs.append(f"{at}.where: an attribute's name is text without a double quote")
            if not isinstance(values, list) or not values or not all(isinstance(v, (str, int, float)) for v in values):
                errs.append(f"{at}.where.{attr}: the values that count (a list of text, numbers, true or false)")
        ks = spec.get("kinds")
        if ks is not None and not isinstance(ks, dict):
            errs.append(f"{at}.kinds: a mapping of kind to its rules")
            continue
        for k, rule in (ks or {}).items():
            if rule is None:
                continue
            if not isinstance(rule, dict):
                errs.append(f"{at}.kinds.{k}: a mapping with parents and required")
                continue
            errs += [f"{at}.kinds.{k}: unknown key {x}" for x in rule if x not in HIERARCHY_KIND_KEYS]
            if rule.get("parents") is not None and not (isinstance(rule["parents"], list) and all(isinstance(x, str) for x in rule["parents"])):
                errs.append(f"{at}.kinds.{k}.parents: a list of kinds")
            if rule.get("required") is not None and not isinstance(rule["required"], bool):
                errs.append(f"{at}.kinds.{k}.required: true or false")
    return errs


def _hierarchies(doc: dict) -> dict[str, dict]:
    """every hierarchy, with its defaults filled in: {name: {label, description, relations, direction,
    single_parent, max_depth, kinds, where}}"""
    out = {}
    for name, spec in (doc.get("relations") or {}).items():
        if (spec or {}).get("hierarchy"):
            out[name] = {"label": (spec or {}).get("label") or name, "description": "", "relations": [name],
                         "direction": "up", "single_parent": True, "max_depth": None, "kinds": {}, "where": {}}
    for name, spec in (doc.get("hierarchies") or {}).items():
        spec = spec or {}
        types = spec.get("relations", spec.get("relation"))
        out[name] = {"label": spec.get("label") or name, "description": spec.get("description") or "",
                     "relations": [types] if isinstance(types, str) else list(types),
                     "direction": spec.get("direction", "up"), "single_parent": spec.get("single_parent", True),
                     "max_depth": spec.get("max_depth"), "where": {a: list(v) for a, v in (spec.get("where") or {}).items()},
                     "kinds": {k: {"parents": list((r or {}).get("parents") or []), "required": bool((r or {}).get("required"))}
                               for k, r in (spec.get("kinds") or {}).items()}}
    return out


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
        self.sources = {k: v or {} for k, v in (doc.get("sources") or {}).items()}
        self.scoring = {**DEFAULT_SCORING, **(doc.get("scoring") or {})}
        self.hierarchies = _hierarchies(doc)

    def hierarchy(self, name: str | None = None) -> tuple[str, dict]:
        """a hierarchy by name, or the only one there is -> (name, spec); KeyError says what's there"""
        if name:
            if name not in self.hierarchies:
                raise KeyError(f"no hierarchy {name}" + (f" (there are: {', '.join(self.hierarchies)})" if self.hierarchies else
                                                          ": the ontology declares none"))
            return name, self.hierarchies[name]
        if len(self.hierarchies) == 1:
            return next(iter(self.hierarchies.items()))
        raise KeyError("which hierarchy? " + (f"There are: {', '.join(self.hierarchies)}" if self.hierarchies else
                                               "The ontology declares none: add hierarchies (or name a relation type)"))

    def class_of(self, kind: str | None) -> str | None:
        """the class a kind declares, or None"""
        return self.kinds.get(kind or "", {}).get("class")

    def kinds_of(self, cls: str) -> list[str]:
        """the kinds that declare a class"""
        return [k for k, v in self.kinds.items() if v.get("class") == cls]

    def impact_types(self) -> dict[str, str]:
        """the relation types a failure travels along, and which side the thing each points at is on"""
        return {k: v["impact"] for k, v in self.relations.items() if v.get("impact")}

    def part_types(self) -> dict[str, list[str] | None]:
        """the relation types that say one thing is a part of another, and goes when that goes -> the kinds that are, None for any"""
        return {k: v["part"] if isinstance(v["part"], list) else None for k, v in self.relations.items() if v.get("part")}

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

    def identity_only(self, source: str) -> bool:
        """whether a source only links records to things: its names, kinds and attributes are used only where no
        other source gives one, and never listed as conflicts"""
        return bool((self.sources.get(source) or {}).get("identity_only"))

    def map_value(self, source: str, field: str, value):
        """a source's value for a field, in the register's words (sources.<source>.values.<field>)"""
        m = ((self.sources.get(source) or {}).get("values") or {}).get(field)
        if not m or isinstance(value, (list, dict)):
            return value
        return m.get(value, m.get(str(value), value)) if value is not None else value

    def mutes(self, field: str) -> bool:
        """whether sources may disagree on a field without it being listed as a conflict"""
        return (self.fields.get(field) or {}).get("conflicts") is False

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
