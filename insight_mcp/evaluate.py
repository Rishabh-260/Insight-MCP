import argparse
import json
import re
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal, DecimalException

import httpx

from insight_mcp.config import get_api_url
from insight_mcp.demo import PROMPTS
from insight_mcp.models import AskResponse, Cell, QueryResult


@dataclass(frozen=True)
class Case:
    question: str
    rows: tuple[tuple[Cell, ...], ...]
    facts: tuple[tuple[str, ...], ...]
    ordered: bool = True


NUMBER = {
    n: rf"(?<![\d.,])(?:{n:,}|{n})(?:\.0+)?(?!\d|[.,]\d)"
    for n in (18593, 22993, 25460, 33477, 30705, 626, 55, 39, 129487)
}

# Independently specified result and fact fixtures for the versioned demo seed.
CASES = (
    Case(
        PROMPTS["monthly"],
        (
            ("2025-01", 18593),
            ("2025-02", 21025),
            ("2025-03", 23914),
            ("2025-04", 17502),
            ("2025-05", 25460),
            ("2025-06", 22993),
        ),
        (
            (r"\b(?:jan(?:uary)?|2025-01)\b", NUMBER[18593]),
            (r"\b(?:jun(?:e)?|2025-06)\b", NUMBER[22993]),
            (r"\b(?:may|2025-05)\b", NUMBER[25460]),
        ),
    ),
    Case(
        PROMPTS["regions"],
        (
            ("South", 33477),
            ("East", 32085),
            ("West", 32041),
            ("North", 31884),
        ),
        ((r"\bsouth\b", NUMBER[33477]),),
    ),
    Case(
        PROMPTS["products"],
        (
            ("Floor lamp", 30705),
            ("Monitor stand", 24702),
            ("Table lamp", 20709),
            ("Task lamp", 13611),
            ("Desk mat", 11136),
        ),
        ((r"\bfloor lamp\b", NUMBER[30705]),),
    ),
    Case(
        PROMPTS["statuses"],
        (
            ("completed", 626),
            ("cancelled", 55),
            ("returned", 39),
        ),
        (
            (r"\bcompleted\b", NUMBER[626]),
            (r"\bcancell?ed\b", NUMBER[55]),
            (r"\breturned\b", NUMBER[39]),
        ),
        ordered=False,
    ),
    Case(PROMPTS["total"], ((129487,),), ((NUMBER[129487],),)),
)


def compare_rows(case: Case, result: QueryResult) -> bool:
    if result.truncated or len(case.rows) != len(result.rows):
        return False
    row_types = case.rows[0]

    def normalize(row: list[Cell] | tuple[Cell, ...]) -> tuple:
        return tuple(
            Decimal(str(value))
            if isinstance(expected, int)
            else (
                str(value)[:7]
                if isinstance(expected, str) and re.fullmatch(r"\d{4}-\d{2}", expected)
                else str(value).casefold().strip()
            )
            for expected, value in zip(row_types, row, strict=True)
        )

    try:
        actual = [normalize(row) for row in result.rows]
        expected = [normalize(row) for row in case.rows]
    except (DecimalException, ValueError):
        return False
    return actual == expected if case.ordered else Counter(actual) == Counter(expected)


def check_facts(case: Case, answer: str) -> bool:
    def has_fact(parts: tuple[str, ...]) -> bool:
        patterns = [r".{0,50}?".join(parts), r".{0,50}?".join(reversed(parts))]
        return any(
            re.search(pattern, answer, flags=re.IGNORECASE | re.DOTALL) for pattern in patterns
        )

    return all(has_fact(fact) for fact in case.facts)


def evaluate(api_url: str) -> dict:
    outcomes = []
    with httpx.Client(base_url=api_url, timeout=150, trust_env=False) as client:
        health = client.get("/health")
        health.raise_for_status()
        for case in CASES:
            try:
                response = client.post("/ask", json={"question": case.question})
                answer = AskResponse.model_validate_json(response.content)
                outcomes.append(
                    {
                        "question": case.question,
                        "sql_correct": bool(
                            answer.sql and answer.result and compare_rows(case, answer.result)
                        ),
                        "response_correct": answer.status == "answered"
                        and check_facts(case, answer.answer),
                        "answer": answer.answer,
                    }
                )
            except (httpx.HTTPError, ValueError) as exc:
                outcomes.append(
                    {
                        "question": case.question,
                        "sql_correct": False,
                        "response_correct": False,
                        "error": type(exc).__name__,
                    }
                )
    return {
        "mode": health.json()["mode"],
        "cases": outcomes,
        "sql_execution_accuracy": sum(row["sql_correct"] for row in outcomes) / len(outcomes),
        "response_fact_accuracy": sum(row["response_correct"] for row in outcomes) / len(outcomes),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Evaluate Insight MCP on the seeded retail dataset."
    )
    parser.add_argument("--api-url", default=get_api_url())
    args = parser.parse_args()
    try:
        report = evaluate(args.api_url)
    except (httpx.HTTPError, ValueError) as exc:
        parser.exit(
            2, f"The analytics API or demo database is unavailable ({type(exc).__name__}).\n"
        )
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return int(report["sql_execution_accuracy"] < 1 or report["response_fact_accuracy"] < 1)


if __name__ == "__main__":
    raise SystemExit(main())
