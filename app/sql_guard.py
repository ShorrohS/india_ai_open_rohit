"""
Step 6A: Three-Layer Read-Only SQL Safety Guard.

Layer 1: Regex check on the user's question (blocks obvious write requests immediately).
Layer 2: SQL validation (uses sqlglot AST parser when installed, plus strict tokenizer check).
Layer 3: SQLite kernel lock (mode=ro URI + set_authorizer allowing ONLY SELECT/READ/FUNCTION).
"""

import re
import sqlite3
import time
from pathlib import Path

# Optional AST parser (installed in Docker / requirements.txt).
try:
    import sqlglot
    from sqlglot import exp
except ImportError:
    sqlglot = None
    exp = None

WRITE_QUESTION_PATTERN = re.compile(
    r"\b(delete|drop|truncate|update|insert|alter|create|replace|merge|grant|revoke|"
    r"modify|remove|erase|wipe|overwrite|reset|purge|edit the table|change the data|"
    r"add a row|add a column|set\s+\w+\s*=)\b",
    re.IGNORECASE,
)

FORBIDDEN_SQL_PATTERN = re.compile(
    r"\b(insert|update|delete|drop|alter|create|truncate|replace|merge|grant|revoke|"
    r"attach|detach|pragma|vacuum|reindex|load_extension)\b",
    re.IGNORECASE,
)

# Only these real warehouse tables may be queried (blocks literal SELECT 'trivia' and sqlite_master).
ALLOWED_TABLES = {
    "dim_restaurants",
    "dim_campaigns",
    "dim_calendar",
    "fct_orders",
    "fct_ad_clicks",
    "fct_ad_impressions",
    "fct_sessions",
    "fct_attribution",
    "mart_restaurant_week",
    "dq_summary",
}

# SQLite authorizer codes allowed for strictly read-only queries.
ALLOWED_SQLITE_ACTIONS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_FUNCTION,
}
# SQLITE_RECURSIVE may exist on newer Python/SQLite builds (for WITH RECURSIVE).
if hasattr(sqlite3, "SQLITE_RECURSIVE"):
    ALLOWED_SQLITE_ACTIONS.add(sqlite3.SQLITE_RECURSIVE)


def is_write_request(question: str) -> bool:
    """Return True if the user is trying to modify, delete, or alter data."""
    return bool(WRITE_QUESTION_PATTERN.search(question))


def strip_sql_comments_and_strings(sql: str) -> str:
    """Remove comments and quoted text so keyword checks don't false-trigger on string values."""
    no_block = re.sub(r"/\*.*?\*/", " ", sql, flags=re.DOTALL)
    no_line = re.sub(r"--[^\n]*", " ", no_block)
    no_str = re.sub(r"'(?:''|[^'])*'", "''", no_line)
    return no_str.strip()


def validate_readonly_sql(raw_sql: str) -> tuple[bool, str]:
    """
    Ensure raw_sql is ONE safe read-only SELECT / WITH statement.
    Returns (True, clean_sql) or (False, error_message).
    """
    if not raw_sql or not raw_sql.strip():
        return False, "Empty SQL statement."

    cleaned = raw_sql.strip().rstrip(";").strip()
    skeleton = strip_sql_comments_and_strings(cleaned)

    # Reject multiple statements (e.g., "SELECT 1; DROP TABLE fct_orders").
    if ";" in skeleton:
        return False, "Only a single SQL statement is allowed."

    # Must start with SELECT or WITH.
    if not re.match(r"^(SELECT|WITH)\b", skeleton, flags=re.IGNORECASE):
        return False, "Only SELECT or WITH read-only queries are allowed."

    if FORBIDDEN_SQL_PATTERN.search(skeleton):
        return False, "Forbidden write/admin SQL keyword detected."

    # Reject literal-only queries with no warehouse table (e.g. SELECT 'Shah Rukh Khan...' AS description)
    table_refs = re.findall(r"\b(?:from|join)\s+([a-zA-Z_][a-zA-Z0-9_]*)", skeleton, flags=re.IGNORECASE)
    if not table_refs:
        return False, "Query must read from a Tomato Ads warehouse table (literal-only SELECT is blocked)."

    # If sqlglot is available, also verify the full parsed AST tree AND table allowlist.
    if sqlglot is not None and exp is not None:
        try:
            statements = sqlglot.parse(cleaned, read="sqlite")
        except Exception as exc:
            return False, f"SQL syntax error: {exc}"
        if len(statements) != 1 or statements[0] is None:
            return False, "Expected exactly one SQL statement."
        stmt = statements[0]
        if not isinstance(stmt, (exp.Select, exp.Union, exp.Subquery)):
            return False, f"Blocked non-SELECT statement type: {type(stmt).__name__}"
        for bad_node in (exp.Insert, exp.Update, exp.Delete, exp.Drop, exp.Create, exp.Alter, exp.Command):
            if stmt.find(bad_node) is not None:
                return False, f"Blocked forbidden SQL node: {bad_node.__name__}"
        cte_names = {cte.alias_or_name.lower() for cte in stmt.find_all(exp.CTE) if cte.alias_or_name}
        real_tables = {t.name.lower() for t in stmt.find_all(exp.Table) if t.name}
        non_cte = real_tables - cte_names
        if not non_cte:
            return False, "Query must reference at least one Tomato Ads warehouse table."
        disallowed = non_cte - ALLOWED_TABLES
        if disallowed:
            return False, f"Blocked access to non-warehouse table(s): {sorted(disallowed)}"
    else:
        # Fallback check when sqlglot is absent: confirm at least one allowed table appears.
        if not any(t.lower() in ALLOWED_TABLES for t in table_refs):
            return False, "Query must reference at least one Tomato Ads warehouse table."

    return True, cleaned


def _readonly_authorizer(action, arg1, arg2, db_name, trigger_name):
    """Kernel-level SQLite callback that denies every non-read operation."""
    return sqlite3.SQLITE_OK if action in ALLOWED_SQLITE_ACTIONS else sqlite3.SQLITE_DENY


def execute_readonly_query(db_path: Path, sql: str, timeout_sec: float = 12.0, max_rows: int = 200):
    """
    Validate and execute a single read-only SQL query against SQLite.
    Returns (columns, rows, safe_sql).
    """
    ok, result = validate_readonly_sql(sql)
    if not ok:
        raise ValueError(result)

    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True, timeout=timeout_sec)
    try:
        conn.set_authorizer(_readonly_authorizer)
        deadline = time.monotonic() + timeout_sec

        def check_timeout():
            return 1 if time.monotonic() > deadline else 0

        # Abort runaway queries after timeout_sec.
        conn.set_progress_handler(check_timeout, 10_000)
        cur = conn.execute(result)
        cols = [d[0] for d in cur.description] if cur.description else []
        rows = cur.fetchmany(max_rows)
        return cols, rows, result
    finally:
        conn.close()
