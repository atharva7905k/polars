"""Run with a source build of Polars. Linux: set ulimit -s 8192 in the shell.

python check_union_chains.py                  # required positional matrix
python check_union_chains.py --baseline 800   # report the known upstream crash
python check_union_chains.py --by-name 8 800  # strict, separate BY NAME diagnostic
"""

import argparse
import subprocess
import sys
from collections import Counter

import polars as pl

OPS = {
    "all": ("UNION ALL", "UNION ALL"),
    "distinct": ("UNION", "UNION"),
    "distinct-first": ("UNION", "UNION ALL"),
    "all-first": ("UNION ALL", "UNION"),
}


def query(n, mode, by_name):
    parts = ["SELECT 0 AS x"]
    expected = Counter([0])
    suffix = " BY NAME" if by_name else ""
    for i in range(1, n):
        op = OPS[mode][(i - 1) % 2]
        parts.append(f"{op}{suffix} SELECT {i % 7} AS x")
        # Duplicates added after the last DISTINCT must survive.
        expected[i % 7] += 1
        if op == "UNION":
            expected = Counter(dict.fromkeys(expected, 1))

    print("execute", flush=True)
    lf = pl.SQLContext().execute(" ".join(parts), eager=False)
    print("collect_schema", flush=True)
    lf.collect_schema()
    print("collect", flush=True)
    df = lf.collect()
    got = Counter(df["x"].to_list())
    if df.columns != ["x"] or got != expected:
        raise AssertionError((df.columns, got, expected))
    print(f"verified {df.height} rows", flush=True)


def check_casts():
    ctx = pl.SQLContext()
    sql = """
        SELECT CAST(1.5 AS DECIMAL(38, 1)) AS x
        UNION ALL SELECT 2 UNION SELECT 2
        UNION ALL SELECT CAST('end' AS VARCHAR) ORDER BY x
    """
    if ctx.execute(sql, eager=True)["x"].to_list() != ["1.5", "2.0", "end"]:
        raise AssertionError("Intermediate decimal cast lost")
    sql = """
        SELECT CAST('-0.0' AS DOUBLE) AS x
        UNION DISTINCT SELECT CAST('0.0' AS DOUBLE)
        UNION ALL SELECT CAST('0.0' AS DOUBLE)
        UNION ALL SELECT 'end' ORDER BY x
    """
    # Either zero may survive DISTINCT. The trailing ALL adds another zero.
    rows = ctx.execute(sql, eager=True)["x"].to_list()
    if rows not in (["-0.0", "0.0", "end"], ["0.0", "0.0", "end"]):
        raise AssertionError(rows)
    print("PASS decimal widening and signed zeros", flush=True)


def run(args):
    print("Polars", pl.__version__, pl.__file__, flush=True)
    if not args.by_name:
        check_casts()
    failed = False
    for n in args.sizes:
        for mode in OPS:
            cmd = [sys.executable, __file__, "--case", mode, str(n)]
            if args.by_name:
                cmd.append("--by-name")
            print(n, mode, end=" ", flush=True)
            try:
                p = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
            except subprocess.TimeoutExpired:
                print("TIMEOUT", flush=True)
                failed = True
                continue
            last = p.stdout.strip().splitlines()[-1:] or ["startup"]
            if p.returncode == 0 and last[0].startswith("verified "):
                print("PASS", last[0], flush=True)
            elif (
                (args.baseline or args.observe_named)
                and n == 800
                and mode.endswith("-first")
                and p.returncode in (-11, -6)
                and last[0] in ("execute", "collect_schema", "collect")
            ):
                print("CRASH", p.returncode, last[0], "(diagnostic only)", flush=True)
            else:
                print("FAIL", p.returncode, last[0], p.stderr[-1500:], flush=True)
                failed = True
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sizes", nargs="*", type=int, default=[8, 800, 3000, 10000])
    parser.add_argument("--case", choices=OPS, help=argparse.SUPPRESS)
    parser.add_argument("--by-name", action="store_true")
    parser.add_argument(
        "--baseline", action="store_true", help="Observe unpatched main"
    )
    parser.add_argument("--observe-named", action="store_true", help="Probe BY NAME")
    args = parser.parse_args()
    if min(args.sizes) < 2 or (args.observe_named and not args.by_name):
        parser.error(
            "Use at least two branches and specify --by-name for --observe-named"
        )
    if args.case:
        query(args.sizes[0], args.case, args.by_name)
    else:
        sys.exit(run(args))
