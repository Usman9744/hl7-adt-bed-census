"""Print the results of every query in sql/ as text tables.

Usage:
    python -m hl7adt.report --db data/census.db
"""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"


def run_query(conn: sqlite3.Connection, name: str) -> tuple[list[str], list[tuple]]:
    cursor = conn.execute((SQL_DIR / f"{name}.sql").read_text(encoding="utf-8"))
    return [d[0] for d in cursor.description], cursor.fetchall()


def format_table(columns: list[str], rows: list[tuple]) -> str:
    cells = [columns] + [["" if v is None else str(v) for v in row] for row in rows]
    widths = [max(len(r[i]) for r in cells) for i in range(len(columns))]
    lines = ["  ".join(c.ljust(w) for c, w in zip(row, widths)) for row in cells]
    lines.insert(1, "  ".join("-" * w for w in widths))
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", type=Path, default=Path("data/census.db"))
    args = parser.parse_args()
    with sqlite3.connect(args.db) as conn:
        for path in sorted(SQL_DIR.glob("*.sql")):
            print(f"\n## {path.stem}\n")
            print(format_table(*run_query(conn, path.stem)))


if __name__ == "__main__":
    main()
