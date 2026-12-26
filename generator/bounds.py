"""Exact, conservative intervals for specializations seen in the catalogue."""
from collections import defaultdict

import re

from .common import digest, encode

IMPLIES = {
    "finite-field": ["field"],
    "field": ["integral-domain"],
    "integral-domain": ["commutative-unital-ring", "nonzero-ring"],
    "commutative-unital-ring": ["ring"],
}


def domain_facts(domains):
    for d in domains.values():
        facts = {d["type"]}
        for t, implied in IMPLIES.items():
            if t in facts:
                facts.update(implied)
        char = d.get("characteristic")
        classes = {d["id"]}
        for key, other in domains.items():
            if other["kind"] != "class":
                continue
            if "field" in facts and (
                (other["slug"] == f"fields-characteristic-{char}" and type(char) is int)
                or (other["slug"] == "infinite-fields" and char == 0)
                or (other["slug"] == "ordered-fields" and d["slug"] in ("real-numbers", "rational-numbers"))
                or (other["slug"] == "finite-fields-odd-characteristic" and
                    "finite-field" in facts and type(char) is int and char > 2)
            ):
                classes.add(key)
        d["_meta"].update(facts=sorted(facts), belongs_to=sorted(classes))


def instance(mid, values):
    if not values:
        return mid
    if all(re.fullmatch("[A-Za-z]+", k) and type(v) is int for k, v in values.items()):
        return mid + "".join(f"__{k}{values[k]}" for k in sorted(values))
    return mid + "__x-" + digest(encode(values))


def holds(test, base, fixed, domain):
    var, op = test["parameter"], test["predicate"]
    val = test.get("value")
    if var == base:
        char = domain.get("characteristic")
        if op in domain["_meta"]["facts"]:
            return True
        if op == "equals-domain":
            return domain["kind"] == "individual" and test["domain"] == domain["id"]
        if op == "in-domain":
            return test.get("domain") in domain["_meta"]["belongs_to"]
        if type(char) is not int or type(val) is not int:
            return False
        if op == "invertible" and "field" in domain["_meta"]["facts"]:
            return bool(val % char if char else val)
        return {"characteristic-equal": char == val, "characteristic-not-equal": char != val}.get(op, False)
    n = fixed.get(var)
    if type(n) is not int:
        return False
    if op in ("positive", "nonzero"):
        return n > 0 if op == "positive" else n != 0
    if type(val) is not int:
        return False
    return {"equal": n == val, "not-equal": n != val, "at-least": n >= val,
            "at-most": n <= val, "greater-than": n > val, "less-than": n < val}.get(op, False)


def scalar(x):
    if x is None:
        return None
    return x.numerator if x.denominator == 1 else {"expression": str(x)}


def intervals(mapping, domains, instances, number):
    base = mapping.get("base_ring")
    params = mapping["parameters"]
    groups = defaultdict(list)
    for fixed in instances:
        # Additional scalar parameters need their own binding and inference rules.
        if not base or set(fixed) != set(params) - {base} or any(type(v) is not int for v in fixed.values()):
            continue
        for r in mapping["_meta"]["results"]:
            if "asymptotic" in r or r["relation"] not in ("lower-bound", "upper-bound", "exact"):
                continue
            if not all(fixed.get(k) == v for k, v in r.get("parameters", {}).items()):
                continue
            try:
                value = number(r.get("value"), params, fixed)
            except (ArithmeticError, ValueError):
                continue
            if value is None:
                continue
            for key, d in domains.items():
                if params[base]["type"] not in d["_meta"]["facts"]:
                    continue
                if "domain" in r and r["domain"] not in d["_meta"]["belongs_to"]:
                    continue
                if not all(holds(t, base, fixed, d) for t in r.get("assumptions", [])):
                    continue
                scope = {k: r[k] for k in ("measure", "model", "constraints") if k in r}
                scope.update(domain=key, parameters=fixed, instance=instance(mapping["id"], fixed))
                groups[encode(scope)].append((r["id"], value, r["relation"], scope))
    out = []
    for k in sorted(groups):
        rows = groups[k]
        item = dict(rows[0][-1])
        for side, choose, skip in (("lower", max, "upper-bound"), ("upper", min, "lower-bound")):
            best = choose((v for _, v, rel, _ in rows if rel != skip), default=None)
            item[side] = scalar(best)
            item[side + "_results"] = sorted(i for i, v, rel, _ in rows if v == best and rel != skip)
        lo, hi = item["lower"], item["upper"]
        item["exact"] = lo if lo == hi else None
        item["conflict"] = (lo is not None and hi is not None and
                            max(v for _, v, rel, _ in rows if rel != "upper-bound") >
                            min(v for _, v, rel, _ in rows if rel != "lower-bound"))
        out.append(item)
    return out
