"""Static/data checks for the clean tool protocol. No model training is run."""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from llm_work import protocol_tools, source_tools

A_MANIFEST = ROOT / "code/split_manifest_full/split_manifest.json"
B_MANIFEST = ROOT / "code/b_assets_v1/split_manifest.json"
SAFE = ROOT / "数据/protocol_safe"


def _rows(path: Path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def main() -> None:
    a = json.loads(A_MANIFEST.read_text(encoding="utf-8"))["seed_manifests"]["13"]
    b = json.loads(B_MANIFEST.read_text(encoding="utf-8"))
    a_qtest = {q for q, s in a["query_splits"].items() if s == "test"}
    a_ctest = {q for q, s in a["candidate_splits"].items() if s == "test"}
    b_qtest = [q for q, s in b["query_splits"].items() if s == "test"]
    b_qval = [q for q, s in b["query_splits"].items() if s == "validation"]

    # 1. source allowlists expose no raw labels/pair workbook.
    assert set(source_tools.list_source_files("A")["files"]) == {
        "数据/protocol_safe/A_mapping_train_validation.csv",
        "数据/A_房屋交易中心_合并数据.csv",
        "数据/A_物业处_的目标输出数据：小区基础信息数据.sql",
    }
    assert set(source_tools.list_source_files("B")["files"]) == {
        "数据/protocol_safe/B_query_records.csv",
        "数据/protocol_safe/B_candidate_records.csv",
    }
    for task, path in [
        ("A", "数据/A_mission_匹配映射_v2.csv"),
        ("B", "数据/B_mission_房屋数据合并表格_修复ID.xlsx"),
    ]:
        try:
            source_tools.read_source_rows(task, path, limit=1)
            raise AssertionError(f"raw labeled source is still readable: {path}")
        except PermissionError:
            pass

    # 2. Test gold is rejected; validation gold remains available.
    for task, qid in [("A", next(iter(a_qtest))), ("B", b_qtest[0])]:
        try:
            protocol_tools.get_gold_candidates(task, "test", qid)
            raise AssertionError(f"test gold is still readable for {task}")
        except PermissionError:
            pass
    if b_qval:
        protocol_tools.get_gold_candidates("B", "validation", b_qval[0])

    # 3. A mapping contains only train/validation rows.
    a_rows = _rows(SAFE / "A_mapping_train_validation.csv")
    assert all(r["sql_village_id"] not in a_qtest for r in a_rows)
    assert all(r["csv_yuyue_id"] not in a_ctest for r in a_rows)

    # 4. B side tables are unpaired, unlabeled, and cover the manifest IDs.
    qrows = _rows(SAFE / "B_query_records.csv")
    crows = _rows(SAFE / "B_candidate_records.csv")
    assert len(qrows) == len(crows) == 28101
    assert {r["tbbm"] for r in qrows} == set(b["query_splits"])
    assert {r["id"] for r in crows} == set(b["candidate_splits"])
    assert "tbbm" not in crows[0] and "id" not in qrows[0]
    assert not any("label" in k.lower() for k in qrows[0])
    assert not any("label" in k.lower() for k in crows[0])

    # 5. Protocol metadata still resolves.
    print("A safe mapping rows:", len(a_rows))
    print("B query/candidate rows:", len(qrows), len(crows))
    print("test gold: hidden; validation gold: available")
    print("clean protocol checks: OK")


if __name__ == "__main__":
    main()
