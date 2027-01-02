"""Check short set chains against explicit left-to-right SQL evaluation."""

from itertools import product

import polars as pl
from polars.testing import assert_frame_equal


def compare(ctx, selects, by_name=False):
    count = 0
    for choices in product((False, True), repeat=len(selects) - 1):
        query = reference = selects[0]
        for i, (all_rows, operand) in enumerate(zip(choices, selects[1:], strict=True)):
            op = "UNION ALL" if all_rows else ("UNION DISTINCT" if i % 2 else "UNION")
            if by_name:
                op += " BY NAME"
            query += f" {op} {operand}"
            reference = f"({reference}) {op} {operand}"
        try:
            assert_frame_equal(
                ctx.execute(query, eager=True),
                ctx.execute(reference, eager=True),
                check_row_order=False,
            )
        except Exception:
            print(query, reference, sep="\n")
            raise
        count += 1
    return count


def main():
    zones = [
        "Asia/Tokyo",
        "Asia/Tokyo",
        "America/New_York",
        "Europe/Paris",
        "UTC",
        "Asia/Tokyo",
    ]
    tables = {}
    for i, zone in enumerate(zones):
        tables[f"t{i}"] = pl.DataFrame(
            {f"ts{i}": [0, 0, 1, i, None]}, schema={f"ts{i}": pl.Datetime("ms", zone)}
        )
        tables[f"f{i}"] = pl.DataFrame(
            {f"i{i}": [i % 2, 1, None, 1], f"j{i}": [2, None, 3, None]}
        )
    ctx = pl.SQLContext(**tables)
    positional = [
        [f"SELECT * FROM f{i}" for i in range(6)],
        [f"SELECT * FROM t{i}" for i in range(6)],
        [
            f"SELECT {x} AS x{i}"
            for i, x in enumerate(
                ["1", "1", "CAST(1.5 AS DECIMAL(38, 1))", "2", "2", "'end'"]
            )
        ],
        [
            f"SELECT {x} AS x{i}"
            for i, x in enumerate(
                [
                    "CAST(9007199254740993 AS BIGINT)",
                    "2",
                    "CAST(2 AS DOUBLE)",
                    "2",
                    "NULL",
                    "'end'",
                ]
            )
        ],
        [
            "SELECT 1 AS x",
            "(SELECT 2 AS x UNION ALL SELECT 1 ORDER BY x LIMIT 1)",
            "SELECT 1",
            "SELECT 1",
            "SELECT 2",
            "SELECT 1",
        ],
    ]
    named = [
        [
            "1 AS x, 2 AS y",
            "2 AS y, 1 AS x",
            "NULL AS x, 5 AS z",
            "1 AS x, 2 AS y",
            "5 AS z",
            "1 AS x, 2 AS y",
        ],
        [
            "CAST(1.5 AS DECIMAL(38,1)) AS x",
            "1 AS y",
            "2 AS x",
            "2 AS x",
            "'end' AS x",
            "1 AS y",
        ],
        ["1 AS x", "2 AS y", "NULL AS y, 1 AS x", "2 AS y", "1 AS x", "1 AS x"],
    ]
    total = sum(compare(ctx, row) for row in positional)
    assert total == 160
    print(total, "positional comparisons passed")
    total = sum(
        compare(ctx, ["SELECT " + x for x in row], by_name=True) for row in named
    )
    assert total == 96
    print(total, "short BY NAME comparisons passed")
    for first, second in [("UNION ALL", "UNION"), ("UNION", "UNION ALL")]:
        query = f"SELECT 1 AS a {first} SELECT 2,3 {second} SELECT * FROM missing_table"
        try:
            ctx.execute(query, eager=True)
        except pl.exceptions.SQLInterfaceError as exc:
            assert "equal number" in str(exc), str(exc)
        else:
            raise AssertionError(query)
    print("Both error-order checks passed")


if __name__ == "__main__":
    main()
