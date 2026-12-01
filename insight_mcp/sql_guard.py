from pglast import ast, parse_sql
from pglast.parser import ParseError
from pglast.stream import IndentedStream

# Only built-in analytical functions are callable. PostgreSQL resolves them with
# search_path=pg_catalog, which the connection enforces before executing SQL.
FUNCTIONS = frozenset(
    """
    abs avg bool_and bool_or btrim cardinality ceil ceiling char_length concat
    concat_ws corr count covar_pop covar_samp cume_dist date_part date_trunc
    dense_rank exp extract first_value floor initcap lag last_value lead left length
    ln log lower ltrim make_date max min mod now nth_value ntile percent_rank
    percentile_cont percentile_disc position power rank regexp_replace replace
    right round row_number rtrim split_part sqrt stddev stddev_pop stddev_samp
    string_agg substr substring sum to_char to_date to_timestamp translate trunc
    upper variance var_pop var_samp width_bucket
""".split()
)

TYPES = frozenset(
    """
    bool bpchar char date decimal float4 float8 int2 int4 int8 interval numeric
    text time timestamp timestamptz timetz varchar
""".split()
)


class SQLRejected(ValueError):
    pass


def _builtin_name(parts: tuple[ast.String, ...]) -> str:
    names = tuple(part.sval for part in parts)
    if len(names) == 1 or (len(names) == 2 and names[0] == "pg_catalog"):
        return names[-1]
    raise SQLRejected("Only pg_catalog functions, operators and casts are supported.")


def validate_sql(sql: str, schema: str, tables: set[str]) -> str:
    if len(sql) > 12000:
        raise SQLRejected("SQL exceeds the length limit.")
    try:
        statements = parse_sql(sql)
    except ParseError as exc:
        raise SQLRejected("The SQL could not be parsed as PostgreSQL.") from exc
    if len(statements) != 1 or not isinstance(statements[0].stmt, ast.SelectStmt):
        raise SQLRejected("Submit a single SELECT query.")

    referenced_tables: set[str] = set()

    def visit(node: object, cte_names: frozenset[str], depth: int = 0) -> None:
        if depth > 100:
            raise SQLRejected("SQL nesting exceeds the limit.")
        if isinstance(node, tuple):
            for child in node:
                visit(child, cte_names, depth + 1)
            return
        if not isinstance(node, ast.Node):
            return

        if isinstance(node, ast.SelectStmt):
            if node.intoClause is not None or node.lockingClause:
                raise SQLRejected("SELECT INTO and row locks are not allowed.")
            if node.withClause is not None:
                if node.withClause.recursive:
                    raise SQLRejected("Recursive CTEs are not supported.")
                for cte in node.withClause.ctes:
                    if not isinstance(cte.ctequery, ast.SelectStmt):
                        raise SQLRejected("CTEs must contain SELECT queries.")
                    visit(cte.ctequery, cte_names, depth + 1)
                    cte_names = cte_names | {cte.ctename}
        elif isinstance(node, ast.RangeVar):
            if node.schemaname is None and node.catalogname is None and node.relname in cte_names:
                return
            if node.catalogname or node.schemaname != schema or node.relname not in tables:
                raise SQLRejected(f"Use only discovered, schema-qualified tables in {schema}.")
            referenced_tables.add(node.relname)
        elif isinstance(node, ast.FuncCall):
            if _builtin_name(node.funcname) not in FUNCTIONS:
                raise SQLRejected("Use supported built-in analytical functions only.")
        elif isinstance(node, ast.TypeName):
            if _builtin_name(node.names) not in TYPES:
                raise SQLRejected("Use a supported built-in PostgreSQL type for casts.")
        elif isinstance(node, ast.A_Expr) and node.name:
            _builtin_name(node.name)
        elif isinstance(node, ast.SortBy) and node.useOp:
            _builtin_name(node.useOp)
        elif isinstance(node, ast.SubLink) and node.operName:
            _builtin_name(node.operName)
        elif isinstance(
            node,
            (
                ast.RangeFunction,
                ast.RangeTableFunc,
                ast.RangeTableSample,
                ast.JsonTable,
                ast.ParamRef,
                ast.CollateClause,
                ast.XmlExpr,
            ),
        ):
            raise SQLRejected("This SQL expression is outside the supported analytics subset.")

        for field in node:
            if field != "withClause":
                visit(getattr(node, field), cte_names, depth + 1)

    statement = statements[0].stmt
    try:
        visit(statement, frozenset())
    except RecursionError as exc:
        raise SQLRejected("SQL nesting exceeds the limit.") from exc
    if not referenced_tables:
        raise SQLRejected("The query must read at least one discovered analytics table.")
    return IndentedStream()(statement)
