from typing import Literal

from pydantic import BaseModel, Field

Cell = str | int | float | bool | None
ChartKind = Literal["bar", "line", "scatter"]
ChartPreference = Literal["auto", "table", "bar", "line", "scatter"]


class Column(BaseModel):
    name: str
    type: str
    description: str = ""


class ForeignKey(BaseModel):
    columns: list[str]
    references_table: str
    references_columns: list[str]


class Table(BaseModel):
    name: str
    description: str = ""
    columns: list[Column] = Field(default_factory=list)
    foreign_keys: list[ForeignKey] = Field(default_factory=list)


class Catalog(BaseModel):
    schema_name: str
    tables: list[Table]
    business_context: str


class QueryColumn(BaseModel):
    name: str
    kind: Literal["number", "temporal", "boolean", "text"]


class QueryResult(BaseModel):
    columns: list[QueryColumn] = Field(min_length=1, max_length=100)
    rows: list[list[Cell]] = Field(max_length=1000)
    truncated: bool = False


class ChartSpec(BaseModel):
    kind: ChartKind
    x: str
    y: str


class NumericSummary(BaseModel):
    column: str
    minimum: str
    maximum: str
    mean: str
    non_null: int


class Analysis(BaseModel):
    row_count: int
    numeric: list[NumericSummary]
    chart: ChartSpec | None = None


class Turn(BaseModel):
    question: str = Field(max_length=1000)
    answer: str = Field(max_length=1500)


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    history: list[Turn] = Field(default_factory=list, max_length=4)


class AskResponse(BaseModel):
    status: Literal["answered", "clarification", "unavailable"]
    answer: str
    sql: str | None = None
    result: QueryResult | None = None
    analysis: Analysis | None = None
    catalog: Catalog | None = None
    tools_used: list[str] = Field(default_factory=list)


class QueryPlan(BaseModel):
    action: Literal["query", "schema", "clarify"]
    question: str = Field(min_length=1, max_length=1500)
    chart: ChartPreference = "auto"
    message: str = ""


class GeneratedSQL(BaseModel):
    sql: str = Field(min_length=1, max_length=12000)


class AnswerText(BaseModel):
    answer: str = Field(min_length=1, max_length=3000)
