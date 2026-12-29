"""Tool schemas and dispatcher for the tool-using Code-AutoML agents."""
from __future__ import annotations

import json
from typing import Any

from llm_work import protocol_tools, source_tools

MAX_RESULT_CHARS = 18000


def _schema(name: str, description: str, properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {
        "type": "function",
        "name": name,
        "description": description,
        "parameters": {
            "type": "object",
            "properties": properties,
            "required": required,
            "additionalProperties": False,
        },
    }


def _str(desc: str) -> dict[str, Any]:
    return {"type": "string", "description": desc}


def _int(desc: str) -> dict[str, Any]:
    return {"type": "integer", "description": desc}


TOOL_SCHEMAS: list[dict[str, Any]] = [
    _schema("list_source_files", "List the sanitized source files open for a task.", {"task": _str("A or B")}, ["task"]),
    _schema(
        "inspect_source_file",
        "Inspect an open source file: columns, a few rows/lines and size metadata.",
        {"task": _str("A or B"), "path": _str("Open source path"), "sheet": _str("Optional Excel sheet"), "n_rows": _int("Preview rows 0..50")},
        ["task", "path"],
    ),
    _schema(
        "read_source_rows",
        "Read a bounded page of rows from an open CSV/XLSX source file.",
        {
            "task": _str("A or B"), "path": _str("Open source path"),
            "offset": _int("Zero-based row offset"), "limit": _int("Rows 1..1000000"),
            "columns": {"type": "array", "items": {"type": "string"}, "description": "Optional column subset"},
            "sheet": _str("Optional Excel sheet"),
        },
        ["task", "path"],
    ),
    _schema(
        "read_source_text",
        "Read a bounded page of lines from an open SQL/text source file.",
        {"task": _str("A or B"), "path": _str("Open source path"), "offset": _int("Line offset"), "limit": _int("Lines 1..1000000")},
        ["task", "path"],
    ),
    _schema("get_task_info", "Return task/split/mask metadata without Full Model features.", {"task": _str("A or B")}, ["task"]),
    _schema(
        "get_split_queries",
        "Return query IDs in a split, paginated.",
        {"task": _str("A or B"), "split": _str("train, validation or test"), "offset": _int("Offset"), "limit": _int("Max 5000")},
        ["task", "split"],
    ),
    _schema(
        "get_candidate_pool",
        "Return candidate IDs in one query's evaluation pool, paginated.",
        {"task": _str("A or B"), "query_id": _str("Query ID"), "offset": _int("Offset"), "limit": _int("Max 5000")},
        ["task", "query_id"],
    ),
    _schema(
        "get_train_pairs",
        "Return labeled training pairs (query_id, candidate_id, label) without features, paginated.",
        {"task": _str("A or B"), "offset": _int("Offset"), "limit": _int("Max 1000")},
        ["task"],
    ),
    _schema(
        "get_gold_candidates",
        "Return gold candidate IDs for a query in train/validation; test gold is hidden and raises a PermissionError.",
        {"task": _str("A or B"), "split": _str("train, validation or test"), "query_id": _str("Query ID")},
        ["task", "split", "query_id"],
    ),
    _schema(
        "get_masks",
        "Return the query/candidate IDs masked at a rho setting (name-feature masking protocol).",
        {"task": _str("A or B"), "rho": {"type": "number", "description": "0, 0.3, 0.6 or 1.0"}},
        ["task", "rho"],
    ),
]


def _json_safe(value: Any) -> Any:
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(v) for v in value]
    return str(value)


def dispatch_tool(name: str, args: dict[str, Any] | None, max_result_chars: int = MAX_RESULT_CHARS) -> str:
    args = dict(args or {})
    funcs = {
        "list_source_files": source_tools.list_source_files,
        "inspect_source_file": source_tools.inspect_source_file,
        "read_source_rows": source_tools.read_source_rows,
        "read_source_text": source_tools.read_source_text,
        "get_task_info": protocol_tools.get_task_info,
        "get_split_queries": protocol_tools.get_split_queries,
        "get_candidate_pool": protocol_tools.get_candidate_pool,
        "get_train_pairs": protocol_tools.get_train_pairs,
        "get_gold_candidates": protocol_tools.get_gold_candidates,
        "get_masks": protocol_tools.get_masks,
    }
    if name not in funcs:
        return json.dumps({"error": f"unknown tool: {name}"}, ensure_ascii=False)
    try:
        result = funcs[name](**args)
        text = json.dumps(_json_safe(result), ensure_ascii=False)
        if len(text) > max_result_chars:
            text = text[:max_result_chars] + f"\n...[truncated; full length {len(text)}]"
        return text
    except Exception as exc:
        return json.dumps({"error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False)
