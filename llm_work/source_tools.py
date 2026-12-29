"""Read-only access tools for the source files opened to the LLM agents.

The clean protocol exposes sanitized views only: the A mapping contains no
test-side pairs, and task B is split into separate query and candidate tables
with no query-candidate pairing column. Test labels are never exposed here.
"""
from __future__ import annotations

import csv
import itertools
import json
from datetime import date, datetime
from pathlib import Path
from typing import Any, Iterable

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MAX_ROWS = 1000000

ALLOWED = {
    "A": [
        "数据/protocol_safe/A_mapping_train_validation.csv",
        "数据/A_房屋交易中心_合并数据.csv",
        "数据/A_物业处_的目标输出数据：小区基础信息数据.sql",
    ],
    "B": [
        "数据/protocol_safe/B_query_records.csv",
        "数据/protocol_safe/B_candidate_records.csv",
    ],
}


def _json_value(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat(sep=" ")
    if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
        return None
    return value


def _allowed_files(task: str) -> list[str]:
    task = str(task).upper()
    if task not in ALLOWED:
        raise ValueError("task must be 'A' or 'B'")
    return list(ALLOWED[task])


def _resolve(task: str, path: str) -> Path:
    task = str(task).upper()
    if task not in ALLOWED:
        raise ValueError("task must be 'A' or 'B'")
    raw = Path(str(path))
    resolved = (raw if raw.is_absolute() else PROJECT_ROOT / raw).resolve()
    allowed = {(PROJECT_ROOT / item).resolve() for item in ALLOWED[task]}
    if resolved not in allowed:
        raise PermissionError(
            f"path is not in the open-source allowlist for task {task}: {path}"
        )
    if not resolved.exists():
        raise FileNotFoundError(resolved)
    return resolved


def _file_kind(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return "csv"
    if suffix == ".sql":
        return "sql"
    if suffix in {".xlsx", ".xlsm"}:
        return "xlsx"
    return "text"


def _require_openpyxl():
    try:
        import openpyxl  # type: ignore
    except ImportError:
        # Local harness fallback: the bundled runtime already provides openpyxl.
        import sys
        fallback = Path(
            r"C:\Users\liuming\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\Lib\site-packages"
        )
        if fallback.exists() and str(fallback) not in sys.path:
            sys.path.append(str(fallback))
        try:
            import openpyxl  # type: ignore
        except ImportError as exc:
            raise RuntimeError(
                "openpyxl is not installed; install it with: python -m pip install openpyxl"
            ) from exc
    return openpyxl


def _xlsx_rows(path: Path, sheet: str | None, offset: int, limit: int, columns: list[str] | None):
    openpyxl = _require_openpyxl()
    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        if sheet is None:
            worksheet = workbook[workbook.sheetnames[0]]
        else:
            if sheet not in workbook.sheetnames:
                raise KeyError(f"sheet not found: {sheet}; available: {workbook.sheetnames}")
            worksheet = workbook[sheet]
        rows = worksheet.iter_rows(values_only=True)
        header = next(rows, None)
        if header is None:
            return [], [], 0, worksheet.title
        header = [str(value) if value is not None else "" for value in header]
        selected = header if columns is None else columns
        missing = [column for column in selected if column not in header]
        if missing:
            raise KeyError(f"columns not found: {missing}")
        indexes = [header.index(column) for column in selected]
        result = []
        for row in itertools.islice(rows, offset, offset + limit):
            result.append({column: _json_value(row[index]) for column, index in zip(selected, indexes)})
        return header, result, worksheet.max_row, worksheet.title
    finally:
        workbook.close()


def list_source_files(task: str) -> dict[str, Any]:
    """List the sanitized source files that are open for this task.

    Args:
        task: "A" or "B".
    """
    return {"task": str(task).upper(), "files": _allowed_files(task)}


def inspect_source_file(
    task: str,
    path: str,
    sheet: str | None = None,
    n_rows: int = 5,
) -> dict[str, Any]:
    """Inspect an opened source file: columns, a few rows, and size metadata.

    Args:
        task: "A" or "B".
        path: Path relative to the project root, exactly as listed by list_source_files.
        sheet: Optional Excel sheet name.
        n_rows: Number of preview rows (0..50).
    """
    n_rows = max(0, min(int(n_rows), 50))
    resolved = _resolve(task, path)
    kind = _file_kind(resolved)
    if kind == "xlsx":
        header, rows, max_row, sheet_name = _xlsx_rows(resolved, sheet, 0, n_rows, None)
        return {
            "path": str(path), "kind": kind, "sheet": sheet_name,
            "columns": header, "preview_rows": rows, "max_row": max_row,
        }
    if kind == "csv":
        with resolved.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.reader(handle)
            header = next(reader, [])
            rows = []
            for row in itertools.islice(reader, n_rows):
                rows.append({column: _json_value(value) for column, value in zip(header, row)})
        return {
            "path": str(path), "kind": kind, "columns": header,
            "preview_rows": rows, "bytes": resolved.stat().st_size,
        }
    # SQL or other text: show the first non-empty lines.
    text_lines = []
    with resolved.open("r", encoding="utf-8-sig", errors="replace") as handle:
        for line in itertools.islice(handle, n_rows):
            text_lines.append(line.rstrip("\r\n"))
    return {
        "path": str(path), "kind": kind, "bytes": resolved.stat().st_size,
        "preview_lines": text_lines,
    }


def read_source_rows(
    task: str,
    path: str,
    offset: int = 0,
    limit: int = 20,
    columns: list[str] | None = None,
    sheet: str | None = None,
) -> dict[str, Any]:
    """Read a bounded page of rows from an opened CSV/XLSX source file.

    Args:
        task: "A" or "B".
        path: Open source file path.
        offset: Zero-based data-row offset.
        limit: Number of rows (1..200).
        columns: Optional subset of column names.
        sheet: Optional Excel sheet name.
    """
    offset = max(0, int(offset))
    limit = max(1, min(int(limit), MAX_ROWS))
    resolved = _resolve(task, path)
    kind = _file_kind(resolved)
    if kind == "xlsx":
        header, rows, max_row, sheet_name = _xlsx_rows(
            resolved, sheet, offset, limit, list(columns) if columns else None
        )
        return {
            "path": str(path), "kind": kind, "sheet": sheet_name, "columns": header,
            "offset": offset, "rows": rows, "max_row": max_row,
        }
    if kind == "csv":
        with resolved.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.reader(handle)
            header = next(reader, [])
            selected = header if columns is None else list(columns)
            missing = [column for column in selected if column not in header]
            if missing:
                raise KeyError(f"columns not found: {missing}")
            indexes = [header.index(column) for column in selected]
            rows = []
            for row in itertools.islice(reader, offset, offset + limit):
                rows.append({column: _json_value(row[index]) for column, index in zip(selected, indexes)})
        return {
            "path": str(path), "kind": kind, "columns": header,
            "offset": offset, "rows": rows,
        }
    raise ValueError("read_source_rows supports CSV/XLSX; use read_source_text for SQL")


def read_source_text(
    task: str,
    path: str,
    offset: int = 0,
    limit: int = 100,
) -> dict[str, Any]:
    """Read a bounded page of lines from an opened SQL/text source file."""
    offset = max(0, int(offset))
    limit = max(1, min(int(limit), MAX_ROWS))
    resolved = _resolve(task, path)
    if _file_kind(resolved) == "xlsx":
        raise ValueError("read_source_text does not support XLSX; use inspect_source_file/read_source_rows")
    lines = []
    with resolved.open("r", encoding="utf-8-sig", errors="replace") as handle:
        for line in itertools.islice(handle, offset, offset + limit):
            lines.append(line.rstrip("\r\n"))
    return {"path": str(path), "offset": offset, "lines": lines}
