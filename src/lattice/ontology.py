"""The ontology: what a namespace's clients tell Lattice about their data. Lattice ships none of its own.

Every key is optional. An empty ontology is valid: records of any kind, identifiers of any scheme (matched
exactly) and relations of any type are all accepted. Declaring things adds labels for the UI, rules for matching
and survivorship, and, with ``strict: true``, a check on what clients write.

    strict: false                       # true: reject kinds, relation types and schemes that aren't declared
    kinds:                              # what entities can be
      person: {label: Person, description: ..., color: "#5b8fe0"}
      pump:   {label: Pump, class: equipment}             # place, equipment, reading or group: the same in every namespace
      sensor: {label: Sensor, class: reading}
      line:
        sorts:                          # told apart by what their attributes say: the first that fits names and colors it
          - {label: Water line, color: "#2f8fe0", where: {service: [water]}}
      door:
        implements:                     # the interfaces things of this kind have: a list, or each with its own terms
          lockable:
            where: {domain: [lock]}     # only things whose attributes say one of these
            signals:
              battery: {relation: part_of, where: {measures: [battery]}}  # given by the thing that is part_of this one
    interfaces:                         # what a thing reports and can be told to do, whatever its kind
      lockable:
        label: Can be locked
        signals:
          locked:  {label: Lock, values: {locked: Locked, unlocked: Unlocked}}
          battery: {label: Battery, unit: "%"}
        verbs:
          lock:   {label: Lock}
          unlock: {label: Unlock}
    relations:                          # how entities connect
      works_at: {label: Works at, from: [person], to: [organization], dated: true}
      installed_at: {label: Installed at, dated: true, history: true}   # a load ends what it no longer has, and keeps it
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
        contains: false                 # what is under a thing here isn't in it: optional, true unless it says so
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

An interface is an abstract shape: the signals a thing with it has and the verbs it takes. A kind says which it
``implements``, for all its things or only for those whose attributes match ``where``. A signal is the thing's own value
unless the kind says which related thing gives it. A client that goes by the interface works with a kind it has never
seen. Lattice names signals and verbs and finds the things; it holds no value and runs no verb.

A relation type can say ``part: true``: the thing it points from is a part of the thing it points at (a light of a
router), so when a person retires the whole, its parts are retired with it. ``part: [entity]`` says so only for things of
those kinds, for a type that also holds more than parts (a room part_of a floor).

A relation type can say ``history: true``, for a source that sends only what is so now. When its full load no longer has
such a relation, the relation ends and stays, instead of being deleted. A new one with no start date, on a thing the source
already had one for, starts that day. So a swapped pump and the place it was in both keep what was so when.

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
        "sources", "hierarchies", "interfaces"}
INTERFACE_KEYS = {"label", "description", "signals", "verbs"}
SIGNAL_KEYS = {"label", "description", "unit", "values"}
VERB_KEYS = {"label", "description"}
IMPLEMENTS_KEYS = {"where", "signals"}
SORT_KEYS = {"label", "color", "where"}
BINDING_KEYS = {"relation", "where"}
HIERARCHY_KEYS = {"label", "description", "relations", "relation", "direction", "single_parent", "contains",
                  "max_depth", "kinds", "where"}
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
    for section in ("kinds", "relations", "identifiers", "fields", "sources", "hierarchies", "interfaces"):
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
        errs += _validate_sorts(f"kinds.{name}.sorts", spec.get("sorts") if isinstance(spec, dict) else None)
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
        if spec.get("history") is not None and not isinstance(spec["history"], bool):
            errs.append(f"relations.{name}.history: true or false (whether a load ends what it no longer has, instead of deleting it)")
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
    errs += _validate_interfaces(o)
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


def _validate_where(at: str, where, whose: str) -> list[str]:
    if where is None:
        return []
    if not isinstance(where, dict):
        return [f"{at}.where: a mapping of {whose} attribute to the values that count"]
    errs = []
    for attr, values in where.items():
        if not isinstance(attr, str) or not attr or any(c in attr for c in '"\\\0'):
            errs.append(f"{at}.where: an attribute's name is text without a double quote or a backslash")
        if not isinstance(values, list) or not values or not all(isinstance(v, (str, int, float)) for v in values):
            errs.append(f"{at}.where.{attr}: the values that count (a list of text, numbers, true or false)")
        elif any(isinstance(v, int) and not -2 ** 63 <= v < 2 ** 63 for v in values):
            errs.append(f"{at}.where.{attr}: a whole number has to fit in 64 bits")
    return errs


def _validate_sorts(at: str, sorts) -> list[str]:
    if sorts is None:
        return []
    if not isinstance(sorts, list) or not all(isinstance(s, dict) for s in sorts):
        return [f"{at}: a list, each with label, color and where"]
    errs = []
    for i, s in enumerate(sorts):
        errs += [f"{at}[{i}]: unknown key {k}" for k in s if k not in SORT_KEYS]
        if not isinstance(s.get("label"), str) or not s["label"]:
            errs.append(f"{at}[{i}].label: what things of this sort are called")
        if not isinstance(s.get("color", ""), str):
            errs.append(f"{at}[{i}].color: a color, as text")
        if not s.get("where"):
            errs.append(f"{at}[{i}].where: the attributes that make a thing one of this sort")
        errs += _validate_where(f"{at}[{i}]", s.get("where"), "the thing's")
    return errs


def _said(v):
    """an attribute's own value: a detail can carry its unit, as {value, unit}"""
    return v.get("value") if isinstance(v, dict) else v


def _fits(attributes: dict, where: dict) -> bool:
    return all(not isinstance(v := _said(attributes.get(a)), (list, dict)) and v in values for a, values in where.items())


def _mapping(v) -> dict:
    return v if isinstance(v, dict) else {}


def _validate_interfaces(o: dict) -> list[str]:
    errs: list[str] = []
    declared = _mapping(o.get("interfaces"))
    for name, spec in declared.items():
        if not isinstance(name, str):                                  # yaml reads a bare on, off, yes or no as true or false
            errs.append(f"interfaces.{name}: a name is text (quote on, off, yes and no)")
        if not isinstance(spec, dict):
            continue
        at = f"interfaces.{name}"
        errs += [f"{at}: unknown key {k}" for k in spec if k not in INTERFACE_KEYS]
        for part, keys in (("signals", SIGNAL_KEYS), ("verbs", VERB_KEYS)):
            named = spec.get(part)
            if named is None:
                continue
            if not isinstance(named, dict):
                errs.append(f"{at}.{part}: a mapping of name to settings")
                continue
            for n, v in named.items():
                if not isinstance(n, str) or not NAME.match(n):
                    errs.append(f"{at}.{part}.{n}: a name is letters, digits, _, . or -, starting with a letter (quote on, off, yes and no)")
                if v is not None and not isinstance(v, dict):
                    errs.append(f"{at}.{part}.{n}: settings are a mapping")
                    continue
                errs += [f"{at}.{part}.{n}: unknown key {k}" for k in v or {} if k not in keys]
                values = (v or {}).get("values") if part == "signals" else None
                if values is not None and not (isinstance(values, dict) and all(isinstance(k, str) and isinstance(w, str) for k, w in values.items())):
                    errs.append(f"{at}.{part}.{n}.values: a mapping of each value to its label, both text (quote on, off, yes and no)")
    rels = _mapping(o.get("relations"))
    for kind, spec in _mapping(o.get("kinds")).items():
        has = spec.get("implements") if isinstance(spec, dict) else None
        if has is None:
            continue
        at = f"kinds.{kind}.implements"
        if isinstance(has, list) and all(isinstance(i, str) for i in has):
            has = dict.fromkeys(has)
        if not isinstance(has, dict):
            errs.append(f"{at}: a list of interfaces, or a mapping of interface to where and signals")
            continue
        for name, terms in has.items():
            if name not in declared:
                errs.append(f"{at}.{name}: no such interface" + (f" (there are: {', '.join(map(str, declared))})" if declared else ": declare it under interfaces"))
                continue
            if terms is None:
                continue
            if not isinstance(terms, dict):
                errs.append(f"{at}.{name}: a mapping with where and signals")
                continue
            errs += [f"{at}.{name}: unknown key {k}" for k in terms if k not in IMPLEMENTS_KEYS]
            errs += _validate_where(f"{at}.{name}", terms.get("where"), "the thing's")
            signals = terms.get("signals")
            if signals is not None and not isinstance(signals, dict):
                errs.append(f"{at}.{name}.signals: a mapping of signal to the thing that gives it")
                continue
            known = _mapping(_mapping(declared[name]).get("signals"))
            for signal, by in (signals or {}).items():
                here = f"{at}.{name}.signals.{signal}"
                if signal not in known:
                    errs.append(f"{here}: {name} has no such signal")
                if not isinstance(by, dict) or not isinstance(by.get("relation"), str):
                    errs.append(f"{here}: a mapping with relation, the type that goes from the thing that gives it to this one, and where")
                    continue
                errs += [f"{here}: unknown key {k}" for k in by if k not in BINDING_KEYS]
                if o.get("strict") and by["relation"] not in rels:
                    errs.append(f"{here}.relation: relation type {by['relation']} is not in the ontology")
                errs += _validate_where(here, by.get("where"), "that thing's")
    return errs


def _implements(kind: dict) -> dict[str, dict]:
    """what a kind implements, with its terms filled in: {interface: {where, signals: {signal: {relation, where}}}}"""
    has = kind.get("implements") or {}
    return {name: {"where": dict((terms or {}).get("where") or {}),
                   "signals": {s: {"relation": by["relation"], "where": dict(by.get("where") or {})}
                               for s, by in ((terms or {}).get("signals") or {}).items()}}
            for name, terms in (dict.fromkeys(has) if isinstance(has, list) else has).items()}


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
        if spec.get("contains") is not None and not isinstance(spec["contains"], bool):
            errs.append(f"{at}.contains: true or false")
        md = spec.get("max_depth")
        if md is not None and not (isinstance(md, int) and not isinstance(md, bool) and md >= 1):
            errs.append(f"{at}.max_depth: a whole number, 1 or more")
        errs += _validate_where(at, spec.get("where"), "a relation's")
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
    single_parent, contains, max_depth, kinds, where}}"""
    out = {}
    for name, spec in (doc.get("relations") or {}).items():
        if (spec or {}).get("hierarchy"):
            out[name] = {"label": (spec or {}).get("label") or name, "description": "", "relations": [name],
                         "direction": "up", "single_parent": True, "contains": True, "max_depth": None,
                         "kinds": {}, "where": {}}
    for name, spec in (doc.get("hierarchies") or {}).items():
        spec = spec or {}
        types = spec.get("relations", spec.get("relation"))
        out[name] = {"label": spec.get("label") or name, "description": spec.get("description") or "",
                     "relations": [types] if isinstance(types, str) else list(types),
                     "direction": spec.get("direction", "up"), "single_parent": spec.get("single_parent", True),
                     "contains": spec.get("contains") is not False,
                     "max_depth": spec.get("max_depth"), "where": {a: list(v) for a, v in (spec.get("where") or {}).items()},
                     "kinds": {k: {"parents": list((r or {}).get("parents") or []), "required": bool((r or {}).get("required"))}
                               for k, r in (spec.get("kinds") or {}).items()}}
    return out


def _physical(hierarchies: dict[str, dict]) -> str | None:
    """The hierarchy that says what is part of what, such as equipment or location: the first one that contains and where a
    thing sits in one place, or else the first that contains. The others arrange the same things in another way, by route or flow."""
    there = [n for n, h in hierarchies.items() if h["contains"]]
    return next((n for n in there if hierarchies[n]["single_parent"]), there[0] if there else None)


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
        self.physical = _physical(self.hierarchies)
        self.interfaces = {k: {"label": (v or {}).get("label") or k, "description": (v or {}).get("description") or "",
                               **{part: {n: {"label": n, **(s or {})} for n, s in ((v or {}).get(part) or {}).items()} for part in ("signals", "verbs")}}
                           for k, v in (doc.get("interfaces") or {}).items()}
        self.implements = {k: has for k, v in self.kinds.items() if (has := _implements(v))}

    def hierarchy(self, name: str | None = None) -> tuple[str, dict]:
        """a hierarchy by name, or without one the physical one, or the only one there is -> (name, spec); KeyError says what's there"""
        if name:
            if name not in self.hierarchies:
                raise KeyError(f"no hierarchy {name}" + (f" (there are: {', '.join(self.hierarchies)})" if self.hierarchies else
                                                          ": the ontology declares none"))
            return name, self.hierarchies[name]
        if name := self.physical or (next(iter(self.hierarchies)) if len(self.hierarchies) == 1 else None):
            return name, self.hierarchies[name]
        raise KeyError("which hierarchy? " + (f"There are: {', '.join(self.hierarchies)}" if self.hierarchies else
                                               "The ontology declares none: add hierarchies (or name a relation type)"))

    def class_of(self, kind: str | None) -> str | None:
        """the class a kind declares, or None"""
        return self.kinds.get(kind or "", {}).get("class")

    def kinds_of(self, cls: str) -> list[str]:
        """the kinds that declare a class"""
        return [k for k, v in self.kinds.items() if v.get("class") == cls]

    def interfaces_of(self, kind: str | None, attributes: dict) -> list[str]:
        """the interfaces a thing of this kind with these attributes has"""
        return [name for name, terms in self.implements.get(kind or "", {}).items()
                if _fits(attributes, terms["where"])]

    def drawn_as(self, kind: str | None, attributes: dict) -> dict[str, str | None]:
        """what a thing is called and colored where things are drawn: {label, color} of the first of its kind's sorts that fits, or of its kind"""
        spec = self.kinds.get(kind or "", {})
        sort = next((s for s in spec.get("sorts") or [] if _fits(attributes, s["where"])), {})
        return {"label": sort.get("label") or spec.get("label") or kind, "color": sort.get("color") or spec.get("color")}

    def implementers(self, interface: str) -> dict[str, dict]:
        """the kinds that implement an interface -> on what terms: {kind: {where, signals}}"""
        return {k: has[interface] for k, has in self.implements.items() if interface in has}

    def impact_types(self) -> dict[str, str]:
        """the relation types a failure travels along, and which side the thing each points at is on"""
        return {k: v["impact"] for k, v in self.relations.items() if v.get("impact")}

    def part_types(self) -> dict[str, list[str] | None]:
        """the relation types that say one thing is a part of another, and goes when that goes -> the kinds that are, None for any"""
        return {k: v["part"] if isinstance(v["part"], list) else None for k, v in self.relations.items() if v.get("part")}

    def history_types(self) -> set[str]:
        """the relation types whose history is kept when a source sends only what is so now"""
        return {k for k, v in self.relations.items() if v.get("history")}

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
