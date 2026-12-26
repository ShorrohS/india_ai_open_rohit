"""
Step 4: Run all 15 business-question SQL files (sql/q01.sql .. q15.sql)
against tomato.db in read-only mode and generate reports/answers_table.md.

Usage:
  python etl/run_questions.py
"""

import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "tomato.db"
SQL_DIR = ROOT / "sql"
OUT_MD = ROOT / "reports" / "answers_table.md"

QUESTION_TITLES = {
    "q01.sql": "Q1. What was total GMV over the six months?",
    "q02.sql": "Q2. How many restaurants ran Boost at least once?",
    "q03.sql": "Q3. What is the overall CTR of Boost?",
    "q04.sql": "Q4. What share of Boost clicks led to an order?",
    "q05.sql": "Q5. What was total ad spend?",
    "q06.sql": "Q6. What is the ROAS of Boost the way sales measures it?",
    "q07.sql": "Q7. Which city has the highest CTR?",
    "q08.sql": "Q8. Which cuisine converts clicks to orders best?",
    "q09.sql": "Q9. After launch, is average order value different at Boost restaurants?",
    "q10.sql": "Q10. Which week had the lowest GMV in Kolkata, and by how much did it fall?",
    "q11.sql": "Q11. What share of orders were cancelled, and what share failed at payment?",
    "q12.sql": "Q12. Which restaurant spent the most on Boost, and how much?",
    "q13.sql": "Q13. What share of all ad spend comes from the top 10% of advertisers?",
    "q14.sql": "Q14. How did all-India GMV change in week 21 compared with week 20?",
    "q15.sql": "Q15. How many distinct customers clicked an ad and then ordered from that restaurant?",
}


def to_markdown_table(cols: list[str], rows: list[tuple]) -> str:
    """Turn SQL columns + rows into a clean Markdown table."""
    header = "| " + " | ".join(cols) + " |"
    sep = "| " + " | ".join("---" for _ in cols) + " |"
    body = ["| " + " | ".join(str(v) for v in row) + " |" for row in rows]
    return "\n".join([header, sep, *body])


def main() -> None:
    conn = sqlite3.connect(f"file:{DB_PATH.as_posix()}?mode=ro", uri=True)
    OUT_MD.parent.mkdir(parents=True, exist_ok=True)

    sections = [
        "# Tomato Ads — 15 Business Questions (Auto-Generated from SQL)",
        "",
        "Every number below is produced directly by running `sql/q01.sql`–`sql/q15.sql` against `data/tomato.db`.",
        "",
    ]

    sql_files = sorted(SQL_DIR.glob("q*.sql"))
    for sql_file in sql_files:
        title = QUESTION_TITLES.get(sql_file.name, sql_file.name)
        query = sql_file.read_text(encoding="utf-8")
        cur = conn.execute(query)
        cols = [d[0] for d in cur.description]
        rows = cur.fetchall()

        print(f"\n=== {title} ===")
        print(cols)
        for r in rows[:5]:
            print(" ", r)

        sections.append(f"## {title}")
        sections.append(f"Query: `sql/{sql_file.name}`\n")
        sections.append(to_markdown_table(cols, rows))
        sections.append("")

    conn.close()
    OUT_MD.write_text("\n".join(sections), encoding="utf-8")
    print(f"\nSaved Markdown report to: {OUT_MD}")


if __name__ == "__main__":
    main()
