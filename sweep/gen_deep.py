"""Generate >2-layer correlated subquery cases (supported shapes only).

Every query outputs columns ra[, rv]. Writes cases.json.
Shapes:
  S1 deep wrapper chain (3-5 layers) between the correlated aggregate and the subquery
  S2 stacked joins (2-3 joins) inside the chain
  S3 nested subqueries, 3-4 levels, each correlating only to its immediate outer query
  S4 two correlated deep subqueries in one query
"""
import json
import os
import random

rnd = random.Random(27691)

AGGS = {
    "count": ("count(*)", False),
    "count_b": ("count(i.b)", False),
    "sum": ("sum(i.b)", False),
    "max": ("max(i.b)", False),
    "gby": ("count(*)", True),
    "noagg": ("i.b", None),
}

ROW_SAFE = ["proj", "filter", "alias", "sort", "distinct", "window", "limit", "join_left_eq", "join_inner_eq"]
ROW_ANY = ROW_SAFE + ["join_cross", "join_inner", "join_left", "join_right", "join_full", "join_swapped"]


def core(agg):
    expr, gb = AGGS[agg]
    sql = f"SELECT {expr} AS v FROM i WHERE i.a = t.a"
    if gb:
        sql += " GROUP BY i.b"
    return sql


def wrap(x, w, n):
    a = f"w{n}"
    u = f"u{n}"
    return {
        "proj": f"SELECT {a}.v + 0 AS v FROM ({x}) {a}",
        "filter": f"SELECT {a}.v FROM ({x}) {a} WHERE {a}.v IS NULL OR {a}.v >= 1",
        "alias": f"SELECT {a}.v FROM ({x}) {a}",
        "sort": f"SELECT {a}.v FROM ({x}) {a} ORDER BY {a}.v",
        "distinct": f"SELECT DISTINCT {a}.v FROM ({x}) {a}",
        "window": f"SELECT sum({a}.v) OVER () AS v FROM ({x}) {a}",
        "limit": f"SELECT {a}.v FROM ({x}) {a} LIMIT 10",
        "join_left_eq": f"SELECT {a}.v FROM ({x}) {a} LEFT JOIN u {u} ON {u}.c = {a}.v",
        "join_inner_eq": f"SELECT {a}.v FROM ({x}) {a} JOIN u {u} ON {u}.c = {a}.v * 10",
        "join_cross": f"SELECT {a}.v FROM ({x}) {a} CROSS JOIN u {u}",
        "join_inner": f"SELECT {a}.v FROM ({x}) {a} JOIN u {u} ON {u}.c >= {a}.v",
        "join_left": f"SELECT {a}.v FROM ({x}) {a} LEFT JOIN u {u} ON {u}.c > {a}.v",
        "join_right": f"SELECT {a}.v FROM ({x}) {a} RIGHT JOIN u {u} ON {u}.c > {a}.v",
        "join_full": f"SELECT {a}.v FROM ({x}) {a} FULL JOIN u {u} ON {u}.c = {a}.v * 10",
        "join_swapped": f"SELECT {a}.v FROM u {u} JOIN ({x}) {a} ON {u}.c >= {a}.v",
    }[w]


def chain(agg, ws):
    x = core(agg)
    for n, w in enumerate(ws):
        x = wrap(x, w, n)
    return x


def outer(kind, sub):
    if kind == "exists":
        return f"SELECT t.a AS ra FROM t WHERE EXISTS (SELECT 1 FROM ({sub}) s)"
    if kind == "not_exists":
        return f"SELECT t.a AS ra FROM t WHERE NOT EXISTS (SELECT 1 FROM ({sub}) s)"
    if kind == "in":
        return f"SELECT t.a AS ra FROM t WHERE t.k IN (SELECT s.v FROM ({sub}) s)"
    if kind == "not_in":
        return f"SELECT t.a AS ra FROM t WHERE t.k NOT IN (SELECT s.v FROM ({sub}) s)"
    if kind == "scalar_where":
        return f"SELECT t.a AS ra FROM t WHERE t.k < ({sub})"
    if kind == "scalar_sel":
        return f"SELECT t.a AS ra, ({sub}) AS rv FROM t"
    raise ValueError(kind)


SET_KINDS = ["exists", "not_exists", "in", "not_in"]
SCALAR_KINDS = ["scalar_where", "scalar_sel"]
cases = []


def add(shape, desc, sql):
    cases.append({"id": len(cases), "shape": shape, "desc": desc, "sql": sql})


def sample_chain(kind, agg, depth, joins_min=0):
    scalar = kind in SCALAR_KINDS
    pool = ROW_SAFE if scalar else ROW_ANY
    while True:
        ws = [rnd.choice(pool) for _ in range(depth)]
        if sum(w.startswith("join") for w in ws) >= joins_min:
            return ws


seen = set()


def emit(shape, kind, agg, ws):
    key = (kind, agg, tuple(ws))
    if key in seen:
        return
    seen.add(key)
    add(shape, f"{kind}|{agg}|{'>'.join(ws)}", outer(kind, chain(agg, ws)))


# S1: deep wrappers, 3-5 layers
for kind in SET_KINDS + SCALAR_KINDS:
    aggs = [a for a in AGGS if not (kind in SCALAR_KINDS and AGGS[a][1] is not False)]
    for agg in aggs:
        for depth in (3, 4, 5):
            for _ in range(40):
                emit("S1", kind, agg, sample_chain(kind, agg, depth))

# S2: stacked joins (>=2 joins in the chain)
for kind in SET_KINDS + SCALAR_KINDS:
    aggs = [a for a in AGGS if not (kind in SCALAR_KINDS and AGGS[a][1] is not False)]
    for agg in aggs:
        for depth in (3, 4):
            for _ in range(40):
                emit("S2", kind, agg, sample_chain(kind, agg, depth, joins_min=2))

# S3: nested subqueries, each level correlates only to its immediate outer
# level tables: t -> i -> u -> i (alias i2); correlation column pairs
L2 = {  # predicate in i-level (outer=t)
    "exists": "EXISTS (SELECT 1 FROM i WHERE i.a = t.a AND {inner})",
    "not_exists": "NOT EXISTS (SELECT 1 FROM i WHERE i.a = t.a AND {inner})",
    "in": "t.k IN (SELECT count(*) FROM i WHERE i.a = t.a AND {inner})",
    "scalar": "t.k <= (SELECT count(*) FROM i WHERE i.a = t.a AND {inner})",
    "in_deriv": "t.k IN (SELECT w.v FROM (SELECT count(*) AS v FROM i WHERE i.a = t.a AND {inner}) w)",
}
L3 = {  # predicate in u-level (outer=i)
    "exists": "EXISTS (SELECT 1 FROM u WHERE u.c = i.b AND {inner})",
    "not_exists": "NOT EXISTS (SELECT 1 FROM u WHERE u.c = i.b AND {inner})",
    "in": "i.b IN (SELECT u.c FROM u WHERE u.c >= i.a AND {inner})",
    "scalar": "i.b >= (SELECT count(*) FROM u WHERE u.c > i.a AND {inner})",
    "scalar_deriv": "i.b >= (SELECT w.v FROM (SELECT sum(u.c) AS v FROM u WHERE u.c > i.a AND {inner}) w)",
}
L4 = {  # predicate in i2-level (outer=u)
    "true": "true",
    "exists": "EXISTS (SELECT 1 FROM i i2 WHERE i2.b = u.c)",
    "not_exists": "NOT EXISTS (SELECT 1 FROM i i2 WHERE i2.b = u.c)",
    "in": "u.c IN (SELECT i2.b FROM i i2 WHERE i2.a <= u.c)",
    "scalar": "u.c > (SELECT count(*) FROM i i2 WHERE i2.b < u.c)",
    "scalar_deriv": "u.c > (SELECT w.v FROM (SELECT max(i2.a) AS v FROM i i2 WHERE i2.b <= u.c) w)",
}
for k2, p2 in L2.items():
    for k3, p3 in L3.items():
        for k4, p4 in L4.items():
            pred = p2.format(inner=p3.format(inner=p4))
            depth = 3 if k4 == "true" else 4
            add("S3", f"L{depth}|{k2}>{k3}>{k4}", f"SELECT t.a AS ra FROM t WHERE {pred}")
            if k2 in ("scalar", "in_deriv"):
                add("S3", f"L{depth}sel|{k2}>{k3}>{k4}",
                    f"SELECT t.a AS ra, (SELECT count(*) FROM i WHERE i.a = t.a AND {p3.format(inner=p4)}) AS rv FROM t")

# S4: two correlated deep subqueries in one query
for _ in range(800):
    k1 = rnd.choice(SET_KINDS)
    k2 = rnd.choice(SET_KINDS + ["scalar_sel"])
    a1 = rnd.choice(list(AGGS))
    a2 = rnd.choice([a for a in AGGS if AGGS[a][1] is False]) if k2 == "scalar_sel" else rnd.choice(list(AGGS))
    w1 = sample_chain(k1, a1, rnd.choice((3, 4)))
    w2 = sample_chain(k2, a2, rnd.choice((3, 4)))
    q1 = outer(k1, chain(a1, w1))
    pred1 = q1.split(" WHERE ", 1)[1]
    sub2 = chain(a2, w2)
    if k2 == "scalar_sel":
        sql = f"SELECT t.a AS ra, ({sub2}) AS rv FROM t WHERE {pred1}"
    else:
        pred2 = outer(k2, sub2).split(" WHERE ", 1)[1]
        sql = f"SELECT t.a AS ra FROM t WHERE {pred1} AND {pred2}"
    add("S4", f"{k1}|{a1}|{'>'.join(w1)} + {k2}|{a2}|{'>'.join(w2)}", sql)

json.dump(cases, open(os.path.join(os.environ.get("MX_DIR", "/tmp/mx3"), "cases.json"), "w"), indent=1)
from collections import Counter
print(len(cases), Counter(c["shape"] for c in cases))
