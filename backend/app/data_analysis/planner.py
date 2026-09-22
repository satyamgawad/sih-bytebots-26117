"""Compile a limited natural-language request into explicit, validated data steps."""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class DataPlan:
    filters: list[tuple[str, str, str]] = field(default_factory=list)
    sort: tuple[str, bool] | None = None
    metrics: list[tuple[str, str]] = field(default_factory=list)
    group: str | None = None
    grade_order: bool = False
    steps: list[str] = field(default_factory=list)


def compile_plan(service, data, question: str) -> DataPlan:
    from app.data_analysis.service import SpreadsheetAnalysisError

    q = question.casefold().replace("–", "-").replace("—", "-")
    if re.search(r"\bor\b", q):
        raise SpreadsheetAnalysisError("Combine conditions with 'and'. Alternative ('or') filters are not supported yet.")
    if re.search(r"\b(not|except|exclude|excluding|top|bottom|median|correlation|predict|join|merge)\b", q):
        raise SpreadsheetAnalysisError("This request contains an unsupported operation. Use explicit equality/range filters, one sort column, count, average, total, minimum, or maximum.")
    if re.search(r"\b(male|men)\b", q) and re.search(r"\b(female|women)\b", q):
        raise SpreadsheetAnalysisError("Choose one gender filter, or omit it to include all genders.")
    plan = DataPlan()
    header_patterns = {h: r"\b" + r"[\s_]+".join(map(re.escape, service._normalise(h).split())) + r"\b" for h in data.headers}
    mentions = sorted((m.start(), m.end(), h) for h, pattern in header_patterns.items() for m in re.finditer(pattern, q))
    # Prefer the full column name when headings overlap (Age vs Average Age).
    mentions = [m for m in mentions if not any(n[0] <= m[0] and n[1] >= m[1] and n != m for n in mentions)]
    compare = {"greater than": ">", "more than": ">", "over": ">", "above": ">", "at least": ">=", "less than": "<", "below": "<", "under": "<", "at most": "<=", "equal to": "=", ">=": ">=", "<=": "<=", ">": ">", "<": "<", "=": "="}
    number = r"(-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)"
    comparison_pattern = r"(?<!\w)(" + "|".join(re.escape(x) for x in compare) + r")\s*" + number
    for match in re.finditer(comparison_pattern, q):
        previous = [m for m in mentions if m[1] <= match.start()]
        if not previous:
            raise SpreadsheetAnalysisError("Name the column for each numeric filter, for example 'age greater than 25'.")
        plan.filters.append((previous[-1][2], compare[match[1]], match[2]))
    for start, end, header in mentions:
        tail = q[end:]
        between = re.match(r"\s*(?:is\s+)?between\s+" + number + r"\s+and\s+" + number, tail)
        if between:
            plan.filters.extend([(header, ">=", between[1]), (header, "<=", between[2])])
        equality = re.match(r"\s*(?:is|equals|equal to|=)\s*[\"']?(.+?)(?=[\"']|,|\.|\band\b|\bthen\b|\bsort\b|$)", tail)
        if equality and not re.match(r"(?:greater|less|more|at|between|over|under|below|above)\b", equality[1]):
            value = equality[1].strip()
            plan.filters.append((header, "=", value))
    age = next((h for h in data.headers if service._normalise(h) == "age"), None)
    age_range = re.search(r"\b(?:aged?|ages)\s+" + number + r"\s*-\s*" + number, q)
    if age_range and age:
        plan.filters.extend([(age, ">=", age_range[1]), (age, "<=", age_range[2])])
    gender = next((h for h in data.headers if service._normalise(h) in {"gender", "sex"}), None)
    if gender:
        if re.search(r"\b(female|women)\b", q):
            plan.filters.append((gender, "=", "female"))
        elif re.search(r"\b(male|men)\b", q):
            plan.filters.append((gender, "=", "male"))
    city = next((h for h in data.headers if service._normalise(h) == "city"), None)
    if city:
        for value in {row.get(city, "") for row in data.rows} - {""}:
            if re.search(r"\b(?:from|in|belonging to)\s+" + re.escape(value.casefold()) + r"\b", q):
                plan.filters.append((city, "=", value))
    plan.filters = list(dict.fromkeys(plan.filters))
    direction = re.search(r"\b(descending|ascending|highest to lowest|lowest to highest|high to low|low to high|best first|worst first)\b", q)
    sort_clause = re.search(r"\b(?:sort(?:ed)?|arrange(?:d)?|order(?:ed)?)\b(.+?)(?:,|\bthen\b|\band (?:show|calculate|prepare|export)\b|$)", q)
    if direction or sort_clause:
        sort_text = sort_clause[1] if sort_clause else q
        column = service._find_header(data.headers, sort_text)
        if not column:
            raise SpreadsheetAnalysisError("Specify the column to sort and its direction.")
        sort_headers = [h for h, pattern in header_patterns.items() if re.search(pattern, sort_text)]
        if len(sort_headers) > 1:
            raise SpreadsheetAnalysisError("Sort by one column at a time in this prototype.")
        if not direction:
            raise SpreadsheetAnalysisError("Specify ascending or descending order (or 'best first' for grades).")
        plan.sort = (column, direction[1] in {"descending", "highest to lowest", "high to low", "worst first"})
        plan.grade_order = direction[1] in {"best first", "worst first"}
        if plan.grade_order and "grade" not in service._normalise(column):
            raise SpreadsheetAnalysisError("Use ascending or descending for this column; best/worst first is for letter grades.")
    metric_names = {"average": "average", "mean": "average", "sum": "total", "total": "total", "minimum": "minimum", "maximum": "maximum", "count": "count"}
    for match in re.finditer(r"\b(average|mean|sum|total|minimum|maximum|count)\b", q):
        operation = metric_names[match[1]]
        following = q[match.end():].split(",")[0].split(" and ")[0].split(" then ")[0]
        column = service._requested_numeric_header(data, following)
        if operation == "count":
            plan.metrics.append(("count", "Rows"))
        elif column:
            plan.metrics.append((operation, column))
        else:
            raise SpreadsheetAnalysisError(f"Name the numeric column for {operation}.")
    if re.search(r"\b(?:how many|number of)\b", q):
        plan.metrics.append(("count", "Rows"))
    plan.metrics = list(dict.fromkeys(plan.metrics))
    # Grouping belongs to a metric clause, never to 'sort by'.
    group_match = re.search(r"\b(?:average|mean|sum|total|minimum|maximum|count|group)\b[^,;]*?\bby\s+(.+?)(?:,|\band\b|\bthen\b|$)", q)
    if group_match and not re.search(r"\b(?:sort|arrange|order)\b", group_match[0]):
        plan.group = service._find_header(data.headers, group_match[1])
        if not plan.group:
            raise SpreadsheetAnalysisError("The grouping column was not found. Use its exact heading.")
    if re.search(r"\b(where|filter|between|aged|only|greater|less)\b", q) and not plan.filters:
        raise SpreadsheetAnalysisError("I could not interpret the filter. Try 'Age greater than 25 and Age less than 50 and Gender is Male'.")
    for h, op, value in plan.filters:
        plan.steps.append(f"Filter {h} {op} {value}")
    if plan.sort:
        h, desc = plan.sort
        label = "worst grade first" if desc and plan.grade_order else "best grade first" if plan.grade_order else "descending" if desc else "ascending"
        plan.steps.append(f"Sort {h}: {label}")
    for op, h in plan.metrics:
        plan.steps.append(f"Calculate {op} {h}" + (f" grouped by {plan.group}" if plan.group else ""))
    if not plan.steps:
        if not re.search(r"\b(overview|describe|summary|summarize|columns|show|list|display)\b", q):
            raise SpreadsheetAnalysisError("Try a filter, sort, count, average, total, or 'show rows'. This prototype does not yet support that data operation.")
        plan.steps.append("Show spreadsheet rows" if re.search(r"\b(rows|records|data|members|students)\b", q) else "Inspect spreadsheet columns")
    return plan
