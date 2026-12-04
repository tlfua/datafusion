"""main(ablation) / PR / DuckDB comparison for apache/datafusion#26695."""
import itertools, json, os, subprocess, sys
import duckdb

PR, ABL = sys.argv[1], sys.argv[2]

DATASETS = {
    "D1": (["(1)", "(2)", "(-1)"], ["(1, 10)"]),
    "D2": (["(1)", "(2)", "(-1)", "(NULL)"], ["(1, NULL)", "(1, 5)", "(NULL, 3)", "(2, 7)"]),
    "D3": (["(1)", "(-1)"], []),
}
AGGS = ["count(*)", "count(t2.b)", "sum(t2.b)", "max(t2.b)"]
BODIES = {
    "having_outer_only": "SELECT {A} FROM t2 WHERE t2.a = t1.a HAVING t1.a > 0",
    "having_outer_only_or": "SELECT {A} FROM t2 WHERE t2.a = t1.a HAVING t1.a > 0 OR t1.a IS NULL",
    "having_outer_not_corr": "SELECT {A} FROM t2 WHERE t2.a = t1.a HAVING t1.a = 2",
    "filter_above": "SELECT 1 FROM (SELECT {A} AS n FROM t2 WHERE t2.a = t1.a) WHERE t1.a > 0",
    "filter_above_aliased": "SELECT 1 FROM (SELECT {A} AS n FROM t2 WHERE t2.a = t1.a) AS s WHERE t1.a > 0",
    "having_agg_and_outer": "SELECT {A} FROM t2 WHERE t2.a = t1.a HAVING {A} IS NOT NULL AND t1.a > 0",
    "filter_above_agg_and_outer": "SELECT 1 FROM (SELECT {A} AS n FROM t2 WHERE t2.a = t1.a) AS s WHERE n IS NOT NULL AND t1.a > 0",
    "having_mixed_expr": "SELECT {A} FROM t2 WHERE t2.a = t1.a HAVING coalesce({A}, 0) + t1.a > 1",
    "filter_above_mixed_expr": "SELECT 1 FROM (SELECT {A} AS n FROM t2 WHERE t2.a = t1.a) AS s WHERE coalesce(n, 0) + t1.a > 1",
    "where_outer_only": "SELECT {A} FROM t2 WHERE t2.a = t1.a AND t1.a > 0",
    "having_agg_only": "SELECT {A} FROM t2 WHERE t2.a = t1.a HAVING {A} > 0",
    "none": "SELECT {A} FROM t2 WHERE t2.a = t1.a",
    "grouped_having_outer": "SELECT {A} FROM t2 WHERE t2.a = t1.a GROUP BY t2.a HAVING t1.a > 0",
    "nested_false_on_empty_and_outer": "SELECT 1 FROM (SELECT {A} AS n FROM t2 WHERE t2.a = t1.a HAVING count(*) >= 0) AS s WHERE n > 0 AND t1.a > 0",
    "nested_true_on_empty_and_outer": "SELECT 1 FROM (SELECT {A} AS n FROM t2 WHERE t2.a = t1.a HAVING count(*) >= 0) AS s WHERE n IS NULL OR n >= 0 AND t1.a > 0",
    "nested_null_on_empty_and_outer": "SELECT 1 FROM (SELECT {A} AS n FROM t2 WHERE t2.a = t1.a HAVING count(*) >= 0) AS s WHERE n + 1 > 0 AND t1.a > 0",
    "having_count_true_and_outer": "SELECT {A} FROM t2 WHERE t2.a = t1.a HAVING count(*) >= 0 AND t1.a > 0",
    "having_count_false_and_outer": "SELECT {A} FROM t2 WHERE t2.a = t1.a HAVING count(*) > 0 AND t1.a > 0",
    "uncorrelated_agg_having_outer": "SELECT {A} FROM t2 HAVING t1.a > 0",
}
WRAPS = {
    "exists": "SELECT a FROM t1 WHERE EXISTS ({Q})",
    "not_exists": "SELECT a FROM t1 WHERE NOT EXISTS ({Q})",
    "exists_or": "SELECT a FROM t1 WHERE EXISTS ({Q}) OR a = 2",
    "not_exists_or": "SELECT a FROM t1 WHERE NOT EXISTS ({Q}) OR a = 2",
    "exists_select": "SELECT a, EXISTS ({Q}) AS e FROM t1",
}

def setup(ds):
    t1, t2 = DATASETS[ds]
    s = ["CREATE TABLE t1(a INT)", "CREATE TABLE t2(a INT, b INT)"]
    if t1: s.append("INSERT INTO t1 VALUES " + ", ".join(t1))
    if t2: s.append("INSERT INTO t2 VALUES " + ", ".join(t2))
    return s

def norm(v):
    if v is None: return "NULL"
    if isinstance(v, bool): return "true" if v else "false"
    return str(v)

def duck(ds, q):
    con = duckdb.connect()
    try:
        for s in setup(ds): con.execute(s)
        return "OK", sorted("|".join(norm(v) for v in r) for r in con.execute(q).fetchall())
    except Exception as e:
        return "ERR", str(e).splitlines()[0][:150]

def df(binary, ds, q):
    cmds = []
    for s in setup(ds): cmds += ["-c", s + ";"]
    cmds += ["-c", "SELECT 'MARK' AS m;", "-c", q + ";"]
    p = subprocess.run([binary, "-q", "--format", "tsv", *cmds], capture_output=True, text=True, timeout=120)
    out = p.stdout.splitlines()
    err = (p.stderr.strip() or "").splitlines()
    if "MARK" not in out:
        return "ERR", "setup failed: " + " ".join(err)[:200]
    rest = out[out.index("MARK") + 1:]
    errline = next((l for l in err + rest if l.startswith("Error") or "Error" in l[:40]), None)
    if errline:
        return "ERR", errline[:200]
    rows = [r for r in rest[1:] if r.strip() != ""]  # drop header
    return "OK", sorted("|".join("NULL" if c == "" else c for c in r.split("\t")) for r in rows)

from concurrent.futures import ThreadPoolExecutor

def run(case):
    ds, (bn, body), agg, (wn, wrap) = case
    q = wrap.replace("{Q}", body.replace("{A}", agg)) + " ORDER BY a"
    d, p, a = duck(ds, q), df(PR, ds, q), df(ABL, ds, q)
    ok = lambda r: d[0] == "OK" and r == d
    if d[0] != "OK": cls = "oracle_unknown"
    elif ok(p) and ok(a): cls = "correct_both"
    elif ok(p): cls = "fixed_correct"
    elif p[0] == "ERR" and ok(a): cls = "REGRESSION_now_errors"
    elif p[0] == "ERR" and a[0] == "ERR": cls = "error_both"
    elif p[0] == "ERR": cls = "now_errors_was_wrong"
    elif ok(a): cls = "REGRESSION_wrong"
    elif p == a: cls = "WRONG_unchanged"
    else: cls = "WRONG_changed"
    return dict(ds=ds, body=bn, agg=agg, wrap=wn, cls=cls, q=q, duck=d, pr=p, abl=a)

cases = list(itertools.product(DATASETS, BODIES.items(), AGGS, WRAPS.items()))
with ThreadPoolExecutor(4) as ex:
    results = list(ex.map(run, cases))

from collections import Counter
c = Counter(r["cls"] for r in results)
lines = [f"# 26695 matrix: {len(results)} queries", "", "| class | count |", "|---|---|"]
lines += [f"| {k} | {v} |" for k, v in sorted(c.items())]
by = Counter((r["body"], r["cls"]) for r in results)
lines += ["", "| body | class | count |", "|---|---|---|"] + [f"| {b} | {k} | {v} |" for (b, k), v in sorted(by.items())]
lines += ["", "## Non-trivial rows (not correct_both / now_errors_was_wrong)", ""]
for r in results:
    if r["cls"] not in ("correct_both", "now_errors_was_wrong"):
        lines.append(f"- **{r['cls']}** [{r['ds']}] `{r['q']}`  duck={r['duck']} pr={r['pr']} abl={r['abl']}")
report = "\n".join(lines)
print(report)
open("matrix_report.md", "w").write(report)
json.dump(results, open("matrix_results.json", "w"), indent=1)
with open(os.environ.get("GITHUB_STEP_SUMMARY", "/dev/null"), "a") as f: f.write(report + "\n")
