"""Execute only the approved steps produced by the spreadsheet planner."""

import operator
import re
from collections import defaultdict

from app.data_analysis.planner import compile_plan


def execute(service, document_id, filename, data, question):
    from app.data_analysis.service import SpreadsheetAnalysisError, SpreadsheetAnalysisResult

    plan = compile_plan(service, data, question)
    rows = list(data.rows)
    for header, comparator, expected in plan.filters:
        numeric = service._number(expected)

        def matches(row):
            value = row.get(header, "")
            if comparator == "=" and numeric is None:
                aliases = {"m": "male", "f": "female"} if service._normalise(header) in {"gender", "sex"} else {}
                return aliases.get(value.casefold(), value.casefold()) == aliases.get(expected.casefold(), expected.casefold())
            actual = service._number(value)
            if actual is None or numeric is None:
                return False
            return {"=": operator.eq, ">": operator.gt, ">=": operator.ge, "<": operator.lt, "<=": operator.le}[comparator](actual, numeric)

        rows = [row for row in rows if matches(row)]
    if plan.sort:
        header, descending = plan.sort
        if plan.grade_order:
            ranks = {grade: i for i, grade in enumerate(["A+", "A", "A-", "B+", "B", "B-", "C+", "C", "C-", "D+", "D", "D-", "E", "F"])}
            unknown = {r.get(header, "").strip().upper() for r in rows} - set(ranks) - {""}
            if unknown:
                raise SpreadsheetAnalysisError("Unknown grade labels. Use alphabetical ascending/descending or normalize the grades.")
            populated = [r for r in rows if r.get(header, "").strip()]
            blanks = [r for r in rows if not r.get(header, "").strip()]
            rows = sorted(populated, key=lambda r: ranks[r[header].strip().upper()], reverse=descending) + blanks
        else:
            rows = service._sort_rows(rows, header, descending)
    statistics = {"Matching rows": str(len(rows))}
    for op, header in plan.metrics:
        if op == "count":
            statistics["Count"] = str(len(rows))
        else:
            values = [v for r in rows if (v := service._number(r.get(header, ""))) is not None]
            statistics[f"{op.title()} {header}"] = service._format_number(service._aggregate(values, op)) if values else "No numeric values"
            statistics[f"Numeric values for {header}"] = str(len(values))
    operation = "filter" if plan.filters else "sort" if plan.sort else "overview"
    headers = data.headers
    result_rows = [[row.get(h, "") for h in headers] for row in rows]
    if plan.group and plan.metrics:
        grouped = defaultdict(list)
        for row in rows:
            grouped[row.get(plan.group, "") or "(blank)"].append(row)
        headers = [plan.group] + [("Count" if op == "count" else f"{op.title()} {h}") for op, h in plan.metrics]
        result_rows = []
        for group, members in sorted(grouped.items()):
            values_row = [group]
            for op, h in plan.metrics:
                values = [v for r in members if (v := service._number(r.get(h, ""))) is not None]
                values_row.append(str(len(members)) if op == "count" else service._format_number(service._aggregate(values, op)) if values else "")
            result_rows.append(values_row)
        if plan.sort:
            column, desc = plan.sort
            index = 0 if column == plan.group else next((i for i, (_, h) in enumerate(plan.metrics, 1) if h == column), None)
            if index is None:
                raise SpreadsheetAnalysisError("Sort grouped results by the grouping column or the calculated metric.")
            result_rows.sort(key=lambda row: row[index].casefold() if index == 0 else service._number(row[index]) or 0, reverse=desc)
        operation = "grouped_aggregate"
    elif plan.metrics and not plan.filters and not plan.sort:
        headers = ["Metric", "Value"]
        result_rows = [["Rows" if op == "count" else f"{op.title()} {h}", statistics["Count" if op == "count" else f"{op.title()} {h}"]] for op, h in plan.metrics]
        operation = "count" if all(op == "count" for op, _ in plan.metrics) else "aggregate"
    elif plan.steps == ["Inspect spreadsheet columns"]:
        headers = ["Column", "Type", "Non-empty", "Example"]
        result_rows = []
        for h in data.headers:
            nonempty = [r[h] for r in rows if r.get(h, "")]
            result_rows.append([h, "Number" if nonempty and all(service._number(v) is not None for v in nonempty) else "Text", str(len(nonempty)), nonempty[0] if nonempty else ""])
    summary = "; ".join(plan.steps) + "."
    if plan.sort and not plan.grade_order:
        summary += " " + ("descending order" if plan.sort[1] else "ascending order")
        if "grade" in service._normalise(plan.sort[0]):
            summary += " (alphabetical; use best first for academic ranking)"
    result = service._result(document_id, filename, data, operation, summary, headers, result_rows, len(data.rows), len(result_rows) > service._MAX_RESULT_ROWS)
    answer = result.answer + "\n\n" + "; ".join(f"{k}: {v}" for k, v in statistics.items())
    return SpreadsheetAnalysisResult(**{**result.__dict__, "answer": answer, "steps": plan.steps, "statistics": statistics})
