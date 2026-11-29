"""Three-way runner: bin_main / bin_pr / DuckDB over cases.json.

Usage: python run_deep.py run   (executes everything, writes out/)
       python run_deep.py classify
"""
import csv
import json
import os
import subprocess
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

W = os.environ.get("MX_DIR", "/tmp/mx3")
OUT = f"{W}/out"
RUNS = int(os.environ.get("MX_RUNS", "5"))
BINS = ["main", "pr"]

T = [(1, 1), (2, 2), (3, 1), (4, 0), (None, 0)]
I = [(1, 10), (2, 20), (2, None), (3, 30), (None, 5), (7, 70)]
U = [(10,), (20,), (None,)]
DATASETS = {"d1": (T, I, U), "d2": (T, [], U), "d3": (T, I, [])}


def lit(v):
    return "NULL" if v is None else str(v)


def setup_sql(ds):
    t, i, u = DATASETS[ds]
    s = ["CREATE TABLE t (a INT, k INT);", "CREATE TABLE i (a INT, b INT);", "CREATE TABLE u (c INT);"]
    for name, rows in (("t", t), ("i", i), ("u", u)):
        if rows:
            vals = ",".join("(" + ",".join(lit(v) for v in r) + ")" for r in rows)
            s.append(f"INSERT INTO {name} VALUES {vals};")
    return s


CASES = "cases_supported.json"


def cases():
    return json.load(open(f"{W}/{CASES}"))


def run_df(job):
    b, ds, r = job
    path = f"{OUT}/{b}_{ds}_{r}.sql"
    lines = setup_sql(ds)
    for c in cases():
        lines.append(f"SELECT 'Q{c['id']}' AS qmark;")
        lines.append(c["sql"] + ";")
    open(path, "w").write("\n".join(lines) + "\n")
    with open(f"{OUT}/{b}_{ds}_{r}.out", "w") as f:
        subprocess.run([f"{W}/bin_{b}", "-q", "--format", "csv", "-f", path],
                       stdout=f, stderr=subprocess.STDOUT, check=False)
    return job


def parse_df(path):
    res = {}
    cur = None
    buf = []
    lines = open(path).read().split("\n")
    k = 0

    def flush():
        if cur is not None:
            res[cur] = interpret(buf)

    while k < len(lines):
        if lines[k] == "qmark" and k + 1 < len(lines) and lines[k + 1].startswith("Q") and lines[k + 1][1:].isdigit():
            flush()
            cur = int(lines[k + 1][1:])
            buf = []
            k += 2
            continue
        buf.append(lines[k])
        k += 1
    flush()
    return res


def interpret(buf):
    buf = [x for x in buf if x != ""] if buf and buf[0] in ("ra", "ra,rv") else [x for x in buf if x.strip()]
    if not buf:
        return ("rows", ())
    if buf[0] in ("ra", "ra,rv"):
        return ("rows", tuple(sorted(",".join(r) for r in csv.reader(buf[1:]))))
    return ("err", " | ".join(buf)[:400])


def norm(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def run_duck():
    import duckdb
    res = {}
    for ds in DATASETS:
        con = duckdb.connect()
        for s in setup_sql(ds):
            con.execute(s)
        out = {}
        for c in cases():
            try:
                rows = con.execute(c["sql"]).fetchall()
                out[c["id"]] = ("rows", tuple(sorted(",".join(norm(v) for v in r) for r in rows)))
            except Exception as e:  # noqa: BLE001
                out[c["id"]] = ("err", str(e).split("\n")[0][:300])
        res[ds] = out
    json.dump({ds: {str(k): v for k, v in o.items()} for ds, o in res.items()}, open(f"{OUT}/duck.json", "w"))


def run_all():
    os.makedirs(OUT, exist_ok=True)
    jobs = [(b, ds, r) for b in BINS for ds in DATASETS for r in range(RUNS)]
    with ThreadPoolExecutor(int(os.environ.get("MX_JOBS", "6"))) as ex:
        fut = ex.submit(run_duck)
        for j in ex.map(run_df, jobs):
            print("done", j, flush=True)
        fut.result()
    print("duck done", flush=True)


def classify():
    cs = {c["id"]: c for c in cases()}
    duck = json.load(open(f"{OUT}/duck.json"))
    verdicts = Counter()
    by_shape = defaultdict(Counter)
    detail = []
    for ds in DATASETS:
        df = {b: [parse_df(f"{OUT}/{b}_{ds}_{r}.out") for r in range(RUNS)] for b in BINS}
        for cid, c in cs.items():
            outs = {b: [x.get(cid, ("err", "MISSING_OUTPUT")) for x in df[b]] for b in BINS}
            o = duck[ds][str(cid)]
            oracle = ("rows", tuple(o[1])) if o[0] == "rows" else None
            m_set = set(outs["main"])
            p_set = set(outs["pr"])
            m, p = outs["main"][0], outs["pr"][0]
            ok = lambda x: oracle is not None and x == oracle  # noqa: E731
            if len(m_set) > 1 or len(p_set) > 1:
                v = "FLAKY_" + ("both" if len(m_set) > 1 and len(p_set) > 1 else ("pr_only" if len(p_set) > 1 else "main_only"))
            elif oracle is None:
                v = "no_oracle_same" if m == p else "NO_ORACLE_DIFF"
            elif ok(m) and ok(p):
                v = "ok_both_correct"
            elif ok(m) and not ok(p):
                v = "REGRESSION"
            elif p[0] == "rows" and not ok(p) and p != m:
                v = "NEW_WRONG"
            elif p[0] == "rows" and not ok(p) and p == m:
                v = "preexisting_wrong_same"
            elif m[0] == "err" and ok(p):
                v = "fixed_err_to_correct"
            elif m[0] == "rows" and ok(p):
                v = "fixed_wrong_to_correct"
            elif m[0] == "err" and p[0] == "err":
                v = "both_error" if m == p else "both_error_diffmsg"
            elif m[0] == "rows" and p[0] == "err":
                v = "main_wrong_pr_error"
            else:
                v = "OTHER"
            verdicts[v] += 1
            by_shape[c["shape"]][v] += 1
            detail.append({"id": cid, "ds": ds, "shape": c["shape"], "desc": c["desc"], "verdict": v,
                           "main": [list(x) for x in outs["main"]], "pr": [list(x) for x in outs["pr"]],
                           "duck": o, "sql": c["sql"]})
    json.dump(detail, open(f"{OUT}/results.json", "w"), indent=1)
    print("TOTAL", sum(verdicts.values()))
    for k, n in verdicts.most_common():
        print(f"  {k}: {n}")
    for s in sorted(by_shape):
        print(s, dict(by_shape[s]))


def select():
    """Keep pool cases where main or PR returns rows on some dataset."""
    global CASES
    CASES = "cases.json"
    os.makedirs(f"{OUT}/select", exist_ok=True)
    pool = cases()

    def one(job):
        b, ds = job
        path = f"{OUT}/select/{b}_{ds}.sql"
        lines = setup_sql(ds)
        for c in pool:
            lines.append(f"SELECT 'Q{c['id']}' AS qmark;")
            lines.append(c["sql"] + ";")
        open(path, "w").write("\n".join(lines) + "\n")
        with open(f"{OUT}/select/{b}_{ds}.out", "w") as f:
            subprocess.run([f"{W}/bin_{b}", "-q", "--format", "csv", "-f", path],
                           stdout=f, stderr=subprocess.STDOUT, check=False)
        return parse_df(f"{OUT}/select/{b}_{ds}.out")

    jobs = [(b, ds) for b in BINS for ds in DATASETS]
    with ThreadPoolExecutor(int(os.environ.get("MX_JOBS", "6"))) as ex:
        res = list(ex.map(one, jobs))
    keep = [c for c in pool if any(r.get(c["id"], ("err",))[0] == "rows" for r in res)]
    for n, c in enumerate(keep):
        c["pool_id"] = c["id"]
        c["id"] = n
    json.dump(keep, open(f"{W}/cases_supported.json", "w"), indent=1)
    print("pool", len(pool), "supported", len(keep), Counter(c["shape"] for c in keep))


if __name__ == "__main__":
    {"select": select, "run": run_all, "classify": classify}[sys.argv[1]]()
