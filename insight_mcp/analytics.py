from decimal import Decimal, DecimalException

from insight_mcp.models import Analysis, ChartPreference, ChartSpec, NumericSummary, QueryResult


def number(value: object) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = Decimal(str(value))
    except DecimalException:
        return None
    return parsed if parsed.is_finite() and -1000 <= parsed.adjusted() <= 1000 else None


def analyze(result: QueryResult, preference: ChartPreference = "auto") -> Analysis:
    columns = result.columns
    if len({column.name for column in columns}) != len(columns):
        raise ValueError("Result column names must be unique.")
    if any(len(row) != len(columns) for row in result.rows):
        raise ValueError("Each result row must match the column list.")

    numeric: list[NumericSummary] = []
    numeric_values: dict[int, list[Decimal | None]] = {}
    for index, column in enumerate(columns):
        if column.kind != "number":
            continue
        parsed = [number(row[index]) for row in result.rows]
        values = [value for value in parsed if value is not None]
        if values:
            numeric_values[index] = parsed
            numeric.append(
                NumericSummary(
                    column=column.name,
                    minimum=str(min(values)),
                    maximum=str(max(values)),
                    mean=str(sum(values) / len(values)),
                    non_null=len(values),
                )
            )

    chart = _suggest_chart(result, numeric_values, preference)
    return Analysis(row_count=len(result.rows), numeric=numeric, chart=chart)


def _suggest_chart(
    result: QueryResult,
    numeric: dict[int, list[Decimal | None]],
    preference: ChartPreference,
) -> ChartSpec | None:
    if preference == "table" or not result.rows:
        return None

    pairs = (
        (kind, x_index, y_index)
        for kind, x_types in (
            ("line", {"temporal", "number"} if preference == "line" else {"temporal"}),
            ("bar", {"text", "boolean", "temporal"}),
            ("scatter", {"number"}),
        )
        if preference in ("auto", kind)
        for x_index, x in enumerate(result.columns)
        if x.kind in x_types
        for y_index in numeric
        if x_index != y_index and (x.kind != "number" or x_index in numeric)
    )
    for kind, x_index, y_index in pairs:
        x_column = result.columns[x_index]
        xs = (
            numeric[x_index] if x_column.kind == "number" else [row[x_index] for row in result.rows]
        )
        present = [x for x, y in zip(xs, numeric[y_index]) if x is not None and y is not None]
        if kind == "bar" and not 1 <= len(present) <= 50:
            continue
        if kind in ("line", "scatter") and len(present) < 2:
            continue
        if kind != "scatter" and len(set(present)) != len(present):
            continue
        return ChartSpec(kind=kind, x=x_column.name, y=result.columns[y_index].name)
    return None
