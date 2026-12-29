"""Build source files that do not expose test labels or query-candidate pairing.

The original A mapping and B merged workbook remain untouched for evaluation.
Only the sanitized copies are exposed through ``source_tools``.
"""
from __future__ import annotations

import csv
import json
import random
import sys
from collections import Counter
from pathlib import Path
from typing import Any

try:
    import openpyxl
except ImportError:
    sys.path.append(
        r"C:\Users\liuming\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\Lib\site-packages"
    )
    import openpyxl

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUT = PROJECT_ROOT / "数据" / "protocol_safe"
OUT.mkdir(parents=True, exist_ok=True)

A_MANIFEST = PROJECT_ROOT / "code/split_manifest_full/split_manifest.json"
B_MANIFEST = PROJECT_ROOT / "code/b_assets_v1/split_manifest.json"
A_MAP = PROJECT_ROOT / "数据/A_mission_匹配映射_v2.csv"
B_XLSX = PROJECT_ROOT / "数据/B_mission_房屋数据合并表格_修复ID.xlsx"
SEED = 20261228


def _a_splits():
    manifest = json.loads(A_MANIFEST.read_text(encoding="utf-8"))
    sm = manifest["seed_manifests"]["13"]
    return sm["query_splits"], sm["candidate_splits"]


def _build_a_mapping() -> None:
    qsplit, csplit = _a_splits()
    out = OUT / "A_mapping_train_validation.csv"
    with A_MAP.open("r", encoding="utf-8-sig", newline="") as src:
        reader = csv.DictReader(src)
        columns = reader.fieldnames or []
        rows = []
        for row in reader:
            qid = str(row.get("sql_village_id", "")).strip()
            cid = str(row.get("csv_yuyue_id", "")).strip()
            if qsplit.get(qid) == "test" or csplit.get(cid) == "test":
                continue
            rows.append(row)
    with out.open("w", encoding="utf-8-sig", newline="") as dst:
        writer = csv.DictWriter(dst, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)
    print(f"A mapping safe rows={len(rows)} -> {out}")


def _xlsx_rows():
    wb = openpyxl.load_workbook(B_XLSX, read_only=True, data_only=True)
    try:
        ws = wb[wb.sheetnames[0]]
        it = ws.iter_rows(values_only=True)
        header = [str(v) if v is not None else "" for v in next(it)]
        for values in it:
            yield header, dict(zip(header, values))
    finally:
        wb.close()


def _value(v: Any) -> Any:
    if v is None:
        return ""
    if hasattr(v, "isoformat"):
        return v.isoformat(sep=" ")
    return v


def _candidate_id(v: Any) -> str:
    if v is None:
        return ""
    try:
        f = float(v)
        if f == f and f not in (float("inf"), float("-inf")):
            return format(f, ".16g")
    except Exception:
        pass
    return str(v).strip()


def _build_b_side_tables() -> None:
    generated = False
    query_rows = []
    candidate_rows = []
    query_columns: list[str] = []
    candidate_columns: list[str] = []
    seen_queries: Counter = Counter()
    for header, row in _xlsx_rows():
        if not generated:
            query_columns = ["tbbm"] + [c for c in header if c.startswith("征收处_")]
            candidate_columns = [
                c for c in header
                if not c.startswith("征收处_") and c not in {"tbbm", "xh"}
            ]
            generated = True
        q = {c: _value(row.get(c)) for c in query_columns}
        c = {c: _value(row.get(c)) for c in candidate_columns}
        c["id"] = _candidate_id(row.get("id"))
        base_qid = str(row.get("tbbm", "")).strip()
        seen_queries[base_qid] += 1
        qid = base_qid if seen_queries[base_qid] == 1 else f"{base_qid}#{seen_queries[base_qid]}"
        q["tbbm"] = qid
        if "征收处_填报编码" in q:
            q["征收处_填报编码"] = qid
        query_rows.append(q)
        candidate_rows.append(c)
        if (row.get("tbbm") is None) or (row.get("id") is None):
            raise RuntimeError("missing B identifier")
    if not generated:
        raise RuntimeError("empty B source")
    rng = random.Random(SEED)
    rng.shuffle(query_rows)
    rng.shuffle(candidate_rows)
    for name, columns, rows in [
        ("B_query_records.csv", query_columns, query_rows),
        ("B_candidate_records.csv", candidate_columns, candidate_rows),
    ]:
        out = OUT / name
        with out.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=columns)
            writer.writeheader()
            writer.writerows(rows)
        print(f"{name} rows={len(rows)} cols={len(columns)} -> {out}")
    print("B query IDs unique", len({str(r["tbbm"]) for r in query_rows}) == len(query_rows))
    print("B candidate IDs unique", len({str(r["id"]) for r in candidate_rows}) == len(candidate_rows))


def _verify() -> None:
    qsplit = json.loads(B_MANIFEST.read_text(encoding="utf-8"))["query_splits"]
    csplit = json.loads(B_MANIFEST.read_text(encoding="utf-8"))["candidate_splits"]
    with (OUT / "B_query_records.csv").open(encoding="utf-8-sig", newline="") as f:
        qrows = list(csv.DictReader(f))
    with (OUT / "B_candidate_records.csv").open(encoding="utf-8-sig", newline="") as f:
        crows = list(csv.DictReader(f))
    qids = {str(r["tbbm"]) for r in qrows}
    cids = {str(r["id"]) for r in crows}
    print("B query ids match manifest", qids == set(qsplit))
    print("B candidate ids match manifest", cids == set(csplit))
    print("B query table link cols", "id" in qrows[0], "tbbm" in qrows[0])
    print("B candidate table link cols", "tbbm" in crows[0], "id" in crows[0])
    print("B tables have label col", any("label" in k.lower() for k in qrows[0]), any("label" in k.lower() for k in crows[0]))
    with (OUT / "A_mapping_train_validation.csv").open(encoding="utf-8-sig", newline="") as f:
        mrows = list(csv.DictReader(f))
    qs, cs = _a_splits()
    print("A safe mapping test query rows", sum(1 for r in mrows if qs.get(r["sql_village_id"]) == "test"))
    print("A safe mapping test candidate rows", sum(1 for r in mrows if cs.get(r["csv_yuyue_id"]) == "test"))


if __name__ == "__main__":
    _build_a_mapping()
    _build_b_side_tables()
    _verify()
