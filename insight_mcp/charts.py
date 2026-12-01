from html import escape

import plotly.graph_objects as go

from insight_mcp.analytics import number
from insight_mcp.models import ChartSpec, QueryResult

GREEN = "#277351"


def make_chart(result: QueryResult, chart: ChartSpec) -> go.Figure | None:
    indices = {column.name: i for i, column in enumerate(result.columns)}
    if chart.x not in indices or chart.y not in indices:
        return None
    x_index, y_index = indices[chart.x], indices[chart.y]
    x_kind = result.columns[x_index].kind
    pairs = []
    for row in result.rows:
        x, y = row[x_index], number(row[y_index])
        if x_kind == "number":
            x = number(x)
        if x is not None and y is not None and abs(y) <= 1e100:
            if x_kind == "number" and abs(x) > 1e100:
                continue
            pairs.append((float(x) if x_kind == "number" else escape(str(x)), float(y)))
    if not pairs:
        return None
    if chart.kind == "line":
        pairs.sort(key=lambda point: point[0])
    xs, ys = map(list, zip(*pairs))

    if chart.kind == "bar":
        trace = go.Bar(x=xs, y=ys, marker_color=GREEN, marker_cornerradius=5)
    else:
        trace = go.Scatter(
            x=xs,
            y=ys,
            mode="lines+markers" if chart.kind == "line" else "markers",
            line={"color": GREEN, "width": 3},
            marker={"color": GREEN, "size": 8},
        )

    figure = go.Figure(trace)
    figure.update_layout(
        height=330,
        margin={"l": 16, "r": 22, "t": 18, "b": 24},
        showlegend=False,
        font={"family": "Arial, sans-serif", "color": "#30493e", "size": 13},
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        hovermode="closest",
        xaxis={
            "title": escape(chart.x.replace("_", " ").capitalize()),
            "showgrid": False,
            "automargin": True,
        },
        yaxis={
            "title": escape(chart.y.replace("_", " ").capitalize()),
            "gridcolor": "#dce6dc",
            "automargin": True,
            "separatethousands": True,
        },
    )
    if chart.kind == "bar":
        figure.update_xaxes(type="category", categoryorder="array", categoryarray=xs)
    return figure
