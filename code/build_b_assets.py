# -*- coding: utf-8 -*-
"""构建任务 B 的实验资产：gold / split / 16 维成对特征。

用法：py code/build_b_assets.py
输出：code/b_assets_v1/
  b_records.tsv / split_manifest.json / pairs_train.csv / pairs_validation.csv /
  pairs_test.csv / feature_manifest.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "code"))

from er.b_data import ASSET_DIR, build_pairs, build_records, build_split, read_workbook  # noqa: E402


def main() -> None:
    rows = read_workbook()
    queries, candidates, gold, stats = build_records(rows)
    print("[assets] records", json.dumps(stats, ensure_ascii=False), flush=True)
    split = build_split(queries, candidates, gold, ASSET_DIR)
    print("[assets] split", json.dumps(split["counts"], ensure_ascii=False), flush=True)
    pairs = build_pairs(queries, candidates, gold, split, ASSET_DIR)
    print("[assets] pairs", json.dumps(pairs["split_files"], ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
