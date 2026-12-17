"""Probabilistic match scoring (Fellegi-Sunter), for the pairs rules alone can't settle.

The rules in the ontology score each piece of weak evidence on its own: a shared ``suggest`` value is 0.9, a close
``similar`` one 0.6 to 0.9, whatever else the two sides have. With ``scoring: {model: probabilistic}``, a pair is
scored on all its evidence at once instead, for and against: a similar name, plus the same phone, plus a different
asset tag.

For each identifier scheme, two sides either agree (they share a normalized value), are close (``similar``
schemes only: the best pair of values is at least as alike as the threshold), or disagree (both have values and
none match). A side with no value for a scheme gives no evidence either way.

Each level has two probabilities: m, how often it happens when the two sides are the same thing, and u, how often
it happens when they aren't. u comes from comparing random pairs of entities in the namespace, so agreeing on a
rare value counts for more than agreeing on a common one. m starts from a fixed belief and learns from the "same"
decisions people make. A level's weight is log2(m / u): positive is evidence for, negative against. The weights
and the prior add up to the pair's match probability.

Nothing here reaches outside the namespace, and nothing is trained ahead of time: the model is fitted again each
time the namespace resolves, so it follows the data and the decisions.
"""
from __future__ import annotations

import difflib
import math
import random

LEVELS = ("agree", "close", "disagree")
ITERATIONS = 25
RANDOM_PAIRS = 4000
FLOOR = 1e-4


def compare(a: dict, b: dict, onto, shared: dict | None = None) -> dict:
    """two sides' identifiers, {scheme: {normalized values}} -> {scheme: level} for every scheme both have.
    shared, when given, gets the values the two sides agree on, per scheme."""
    out = {}
    for s in a.keys() & b.keys():
        va, vb = a[s], b[s]
        if not va or not vb:
            continue
        if va & vb:
            out[s] = "agree"
            if shared is not None:
                shared[s] = va & vb
            continue
        sc = onto.scheme(s)
        if sc["match"] == "similar":
            th = float(sc.get("threshold") or 0.88)
            if _best_ratio(va, vb) >= th:
                out[s] = "close"
                continue
        out[s] = "disagree"
    return out


def _best_ratio(va, vb) -> float:
    best = 0.0
    for x in list(va)[:20]:
        sm = difflib.SequenceMatcher(None, "", x)
        for y in list(vb)[:20]:
            sm.set_seq1(y)
            if sm.real_quick_ratio() <= best or sm.quick_ratio() <= best:
                continue
            best = max(best, sm.ratio())
    return best


def _freqs(vectors) -> dict:
    """{scheme: {level: share}} from comparison vectors, with add-one smoothing"""
    counts: dict = {}
    for v in vectors:
        w = 1.0
        for s, lvl in v.items():
            counts.setdefault(s, {k: 0.0 for k in LEVELS})[lvl] += w
    out = {}
    for s, c in counts.items():
        total = sum(c.values()) + len(LEVELS)
        out[s] = {k: max(FLOOR, (c[k] + 1) / total) for k in LEVELS}
    return out


START_M = {"agree": 0.9, "close": 0.06, "disagree": 0.04}
PSEUDO = 5.0          # how many decisions' worth the start of m counts for


def fit(candidates: list[dict], randoms: list[dict], labeled: list[tuple[dict, bool]]) -> dict:
    """Fit the model.

    u, how often each level happens between two things that aren't the same, comes from random pairs: they almost
    never are. m, how often it happens between two that are, starts from a fixed belief (matches mostly agree) and
    moves toward what people's "same" decisions show, so the model learns from review. Fitting m without labels
    (by expectation-maximization over the candidates) is unstable on the pairs suggestions are made of, which were
    picked because they agree on something. The prior, the share of candidates that match, is then fitted by
    expectation-maximization with m and u held, and decisions count as known answers.

    candidates: comparison vectors of the pairs to score; randoms: of random pairs; labeled: (vector, same).
    -> the model"""
    u = _freqs(randoms)
    schemes = {s for v in candidates for s in v} | {s for v, _ in labeled for s in v} | set(u)
    for s in schemes:
        u.setdefault(s, {"agree": 0.01, "close": 0.01, "disagree": 0.98})
    seen: dict = {}
    for v, same in labeled:
        if same:
            for s, lvl in v.items():
                seen.setdefault(s, {k: 0.0 for k in LEVELS})[lvl] += 1
    m = {}
    for s in schemes:
        c = seen.get(s, {k: 0.0 for k in LEVELS})
        n = sum(c.values())
        m[s] = {k: max(FLOOR, (c[k] + PSEUDO * START_M[k]) / (n + PSEUDO)) for k in LEVELS}
    prior = 0.1
    fixed = [1.0 if same else 0.0 for _, same in labeled]
    for _ in range(ITERATIONS if candidates else 0):
        post = [_posterior(v, m, u, prior) for v in candidates] + fixed
        prior = min(0.99, max(0.001, sum(post) / len(post)))
    return {"prior": prior, "m": m, "u": u, "pairs": len(candidates), "labeled": len(labeled), "random_pairs": len(randoms),
            "levels": {s: sorted({lvl for v in candidates + randoms + [x for x, _ in labeled] for t, lvl in v.items() if t == s},
                                 key=LEVELS.index) for s in schemes}}


def _posterior(v: dict, m: dict, u: dict, prior: float) -> float:
    return 1 / (1 + 2 ** -(_log_odds(prior) + sum(_weight(m, u, s, lvl) for s, lvl in v.items())))


def _log_odds(p: float) -> float:
    return math.log2(p / (1 - p))


def _weight(m: dict, u: dict, s: str, lvl: str) -> float:
    if s not in m or s not in u:
        return 0.0
    return math.log2(m[s][lvl] / u[s][lvl])


def term_frequencies(sides: list[dict]) -> dict:
    """{scheme: {value: share of the sides with that scheme that hold the value}}"""
    counts: dict = {}
    for side in sides:
        for s, vals in side.items():
            c = counts.setdefault(s, {"": 0})
            c[""] += 1
            for v in vals:
                c[v] = c.get(v, 0) + 1
    return {s: {v: n / c[""] for v, n in c.items() if v} for s, c in counts.items()}


def score(model: dict, v: dict, shared: dict | None = None) -> tuple[float, list[dict]]:
    """a comparison vector -> (match probability, [{identifier, level, weight}] strongest first).

    Agreeing on a value is weighed by how common that value is: two records sharing a birth date that a third of
    the namespace has prove less than two sharing one nobody else has. With shared (from compare) and the model's
    term frequencies, u for an agreement is the share of entities holding the rarest shared value, in place of the
    scheme's average."""
    tf = model.get("tf") or {}
    parts = []
    for s, lvl in v.items():
        w = _weight(model["m"], model["u"], s, lvl)
        if lvl == "agree" and shared and s in shared and s in tf:
            p = min((tf[s].get(x, 0.0) for x in shared[s]), default=0.0)
            if p > 0:
                w = math.log2(model["m"][s]["agree"] / max(FLOOR, p))
        parts.append({"identifier": s, "level": lvl, "weight": round(w, 2)})
    total = _log_odds(model["prior"]) + sum(p["weight"] for p in parts)
    p = 1 / (1 + 2 ** -max(-60.0, min(60.0, total)))
    return p, sorted(parts, key=lambda x: -abs(x["weight"]))


def random_pairs(ids: list[str], kinds: dict, n: int = RANDOM_PAIRS, seed: int = 7) -> list[tuple[str, str]]:
    """up to n random pairs of different entities whose kinds agree (one with no kind agrees with any)"""
    if len(ids) < 2:
        return []
    rng = random.Random(seed)              # the same data gives the same model
    out, tries = [], 0
    while len(out) < n and tries < n * 5:
        tries += 1
        a, b = rng.sample(ids, 2)
        ka, kb = kinds.get(a) or "", kinds.get(b) or ""
        if ka and kb and ka != kb:
            continue
        out.append((a, b))
    return out


def weights_table(model: dict) -> list[dict]:
    """the fitted model as rows, for people: each scheme and level with m, u and the weight"""
    rows = []
    for s in sorted(model["m"]):
        for lvl in model.get("levels", {}).get(s) or LEVELS:
            m, u = model["m"][s][lvl], model["u"][s][lvl]
            rows.append({"identifier": s, "level": lvl, "m": round(m, 4), "u": round(u, 4), "weight": round(math.log2(m / u), 2)})
    return rows
